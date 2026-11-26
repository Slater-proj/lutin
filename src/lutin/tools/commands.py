"""The command tool: which commands are safe reads (run without approval and without a shell), the approval rules,
and how a command is started in the project folder (cmd, PowerShell, network paths)."""

import os
import re
import shutil

from .. import core as _m
from .. import safe_commands as _safe
from ..i18n import t as _t
from . import process
from .approvals import refusal
from .paths import safe_path
from .reading import list_tool, read_tool


def build_outside_project(posix):
    """Ce qui sort du dossier de travail : lecteur Windows, chemin réseau, « .. », --output ; et, hors Windows, tout chemin absolu ou « ~ »."""
    return re.compile(r"[A-Za-z]:[\\/]|\\\\|\.\.|--output" + (r"|(?:^|[\s=:'\"])[/~]" if posix else ""), re.I)


RE_OUTSIDE_PROJECT = build_outside_project(os.name != "nt")


def _confined_path(chemin):
    """Le chemin résolu s'il reste dans le dossier de travail (et hors des données de Lutin), sinon None : la règle de `chemin_sur`, sans exception."""
    try:
        return safe_path(chemin)
    except _m.ToolError:
        return None


def read_plan(commande):
    """Comment lancer cette commande SANS accord et SANS shell, ou None si ce n'est pas une lecture sûre (voir lutin.safe_commands).
    Trois contrôles, tous nécessaires : la liste blanche, aucun chemin hors du projet, puis un validateur propre à chaque programme qui relit chaque argument."""
    commande = str(commande or "").strip()
    if not _m.READ_COMMANDS.match(commande) or RE_OUTSIDE_PROJECT.search(commande):
        return None
    return _safe.plan(
        commande, posix=os.name != "nt", confine=_confined_path, root=_m.ROOT, extra=_m.COMMANDS_WITHOUT_APPROVAL
    )


def safe_read_command(commande):
    """Une lecture simple (sans accord) : dans la liste blanche, sans chemin hors du projet (lecteur, réseau, « .. ») ni écriture déguisée (--output),
    et que Lutin sait lancer sans passer par un shell (aucune variable développée, aucune substitution, aucun enchaînement)."""
    return read_plan(commande) is not None


RE_UNC = re.compile(r"\\\\[^\s\\/\"'<>|:*?]+(?:\\[^\s\"'<>|:*?]+)+")


def repair_unc(commande, demande):
    """Un chemin réseau écrit par l'utilisateur (deux antislashs, le nom du serveur, le partage, le dossier) perd souvent un antislash en passant par le JSON d'un petit modèle : la commande arrive avec un seul antislash de tête et « le chemin est introuvable ».
    Si la demande de l'utilisateur contient ce chemin avec ses deux antislashs de tête, on les rend à la commande."""
    for unc in RE_UNC.findall(str(demande or "")):
        simple = unc[1:]
        commande = re.sub(r"(?<![\\\w:.])" + re.escape(simple), lambda _m_: unc, commande)
    return commande


def run_tool(commande, ctx, shell="cmd"):
    # Tolère les arguments arrivés sous forme de chaîne brute (certains modèles)
    if isinstance(commande, dict):
        commande = commande.get("commande", "")
    commande = str(commande or "").strip()
    demande = next(
        (
            str(m.get("content") or "")
            for m in reversed((ctx.get("conv") or {}).get("messages") or [])
            if m.get("role") == "user"
        ),
        "",
    )
    commande = repair_unc(commande, demande)
    if not commande:
        raise _m.ToolError(
            _t(
                "Commande vide (l'argument n'est pas arrivé). Réessaie avec l'outil « executer » en donnant la commande dans « commande »."
            )
        )
    if len(commande) > 1500:
        raise _m.ToolError(_t("Commande trop longue (max 1500 caractères)."))
    shell = (shell or "cmd").strip().lower()
    if shell not in ("cmd", "powershell"):
        raise _m.ToolError(_t("Shell inconnu « {} ». Utilise « cmd » (défaut) ou « powershell ».").format(shell))
    lecture = read_plan(commande) if shell == "cmd" else None
    from .. import approval_rules

    effet, origine = approval_rules.decide(
        commande, str((ctx.get("conv") or {}).get("id") or ""), _m.ROOT
    )  # refuser > demander > autoriser (voir approval_rules)
    if effet == "deny":
        return refusal(
            ctx,
            _t(
                "Refusé par une règle d'accord ({}) : la commande n'a pas été lancée. Ne la relance pas : propose autre chose ou explique ce que tu voulais faire."
            ).format(_t("la tienne") if origine == "yours" else _t("celle du projet")),
        )
    if effet in ("hardline", "ask"):
        lecture = None  # une commande que la liste ou une règle veut voir confirmée n'est jamais lancée comme une simple lecture
    if lecture is None:
        auto = effet == "allow" or (effet == "none" and bool(ctx.get("auto_commandes", False)))
        ctx["sujet_accord"] = {
            "commande": commande,
            "retenir": effet != "hardline",
            "raison": _t("Cette commande fait partie de celles qui demandent toujours ton accord.")
            if effet == "hardline"
            else _t("Une règle d'accord demande ta confirmation pour cette commande.")
            if effet == "ask"
            else "",
        }
        try:
            accepte = ctx["accord"](_t("Lancer une commande ({})").format(shell), commande, "", auto=auto)
        finally:
            ctx.pop("sujet_accord", None)
        if not accepte:
            return refusal(ctx, _t("Refusé par l'utilisateur : la commande n'a pas été lancée."))
    stop = ctx.get("stop")
    if (
        lecture is not None
    ):  # lecture sans accord : jamais de shell (rien ne peut être développé ni enchaîné après le contrôle)
        if lecture.kind == _safe.ECHO:
            return _t("Code de sortie {}.\n{}").format(0, lecture.text + "\n")
        if lecture.kind == _safe.LIST:
            return _t("Code de sortie {}.\n{}").format(0, list_tool(lecture.paths[0]))
        if lecture.kind == _safe.READ:
            part = (ctx.get("plafond_lecture") or 0) // len(
                lecture.paths
            ) or None  # la part de la fenêtre d'un résultat (ADR 0019), partagée entre les fichiers
            return _t("Code de sortie {}.\n{}").format(
                0,
                "\n\n".join(
                    read_tool(p, limite=part) if len(lecture.paths) == 1 else f"{p}\n\n{read_tool(p, limite=part)}"
                    for p in lecture.paths
                ),
            )
        try:
            code, sortie, raison = process.start_process(
                list(lecture.argv),
                False,
                str(_m.ROOT),
                stop,
                delai=_m.COMMAND_TIMEOUT_S,
                limite_ram=ctx.get("limite_ram", 0),
            )
        except OSError:
            raise _m.ToolError(_t("Programme introuvable : {}").format(lecture.argv[0]))
    elif shell == "powershell":
        exe_ps = "powershell" if os.name == "nt" else shutil.which("pwsh")
        if not exe_ps:
            raise _m.ToolError(_t("PowerShell n'est pas installé sur cette machine : utilise le shell par défaut."))
        # PowerShell gère les chemins UNC nativement via Set-Location.
        ps_cmd = "Set-Location -LiteralPath '{}'; {}".format(str(_m.ROOT).replace("'", "''"), commande)
        code, sortie, raison = process.start_process(
            [exe_ps, "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            False,
            None,
            stop,
            delai=_m.COMMAND_TIMEOUT_S,
            limite_ram=ctx.get("limite_ram", 0),
        )
    else:
        # CMD.EXE ne sait pas démarrer dans un chemin UNC (NAS) : il retombe sur C:\Windows.
        # pushd crée alors une lettre de lecteur temporaire, ce qui règle le problème. (Sous Linux / macOS, le shell par défaut est sh.)
        if os.name == "nt" and "\\" in str(_m.ROOT):
            code, sortie, raison = process.start_process(
                f'pushd "{_m.ROOT!s}" && {commande}',
                True,
                None,
                stop,
                delai=_m.COMMAND_TIMEOUT_S,
                limite_ram=ctx.get("limite_ram", 0),
            )
        else:
            code, sortie, raison = process.start_process(
                commande, True, str(_m.ROOT), stop, delai=_m.COMMAND_TIMEOUT_S, limite_ram=ctx.get("limite_ram", 0)
            )
    if raison == "stop":
        raise _m.TurnStopped()
    if raison == "delai":
        return _t("La commande a dépassé {} s et a été arrêtée (avec ses sous-processus).").format(_m.COMMAND_TIMEOUT_S)
    try:
        texte = sortie.decode("utf-8")
    except UnicodeDecodeError:
        texte = sortie.decode("cp850", "replace")
    # pendant un tour, la sortie est bornée à la part de la fenêtre d'un résultat par la boucle, qui garde le texte entier à l'archive (ADR 0019) :
    # la couper ici d'abord perdrait son milieu avant qu'il soit gardé ; seule une sortie démesurée l'est ici
    from .. import archive

    sortie_max = max(_m.OUTPUT_MAX, archive.RESULT_MAX) if ctx.get("plafond_resultat") else _m.OUTPUT_MAX
    if len(texte) > sortie_max:
        texte = (
            texte[: sortie_max // 2]
            + _t(
                "\n... (sortie coupée : {} caractères au milieu ; pour lire un fichier, utilise l'outil « lire » avec debut et fin, il donne les numéros de ligne et dit où reprendre) ...\n"
            ).format(len(texte) - sortie_max)
            + texte[-sortie_max // 2 :]
        )
    return _t("Code de sortie {}.\n{}").format(code, texte)
