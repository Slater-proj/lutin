"""The command tool: how a command is started in the project folder (cmd, PowerShell, network paths) once
`command_safety` has decided (ADR 0033: hardline > deny > ask > allow > read-only plan > ask by default)."""

import os
import re
import shutil

from .. import app_context as _context
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import child_env, command_safety, docker_workspace, failures, model_trust, project_permissions, safe_commands
from ..command_safety import build_outside_project
from ..i18n import t as _t
from . import process, work_check
from .approvals import refusal
from .paths import safe_path
from .reading import list_tool, read_tool

RE_OUTSIDE_PROJECT = build_outside_project(os.name != "nt")


def _confined_path(path):
    """The resolved path if it stays in the working folder (and out of Lutin's data), else None.

    The rule of `safe_path`, without the exception.
    """
    try:
        return safe_path(path)
    except _m.ToolError:
        return None


def read_plan(commande):
    """How to run this command WITHOUT approval and WITHOUT a shell, or None when it is not a safe read.

    See lutin.command_safety.read_plan. Three checks, all needed: the allow-list, no path outside the project, then a
    validator specific to each program that re-reads every argument.
    """
    return command_safety.read_plan(
        commande,
        posix=os.name != "nt",
        confine=_confined_path,
        root=_context.root(),
        extra=_m.COMMANDS_WITHOUT_APPROVAL,
    )


def safe_read_command(commande):
    """A simple read (no approval): on the allow-list, no path outside the project (drive, network, "..") and no
    disguised write (--output), and one that Lutin can run without a shell (no variable expanded, no substitution, no
    chaining)."""
    return read_plan(commande) is not None


RE_UNC = re.compile(r"\\\\[^\s\\/\"'<>|:*?]+(?:\\[^\s\"'<>|:*?]+)+")


def repair_unc(commande, demande):
    """Give back the two leading backslashes of a network path that a small model's JSON dropped.

    A network path typed by the user (two backslashes, the server name, the share, the folder) often loses a backslash
    on its way through a small model's JSON: the command arrives with a single leading backslash and "the path cannot
    be found". When the user's request contains that path with its two leading backslashes, they are restored in the
    command.
    """
    for unc in RE_UNC.findall(str(demande or "")):
        single = unc[1:]
        commande = re.sub(r"(?<![\\\w:.])" + re.escape(single), lambda _match, unc=unc: unc, commande)
    return commande


class _Followed(Exception):
    """The command became a followed job (V2 X-3): its state."""

    def __init__(self, state):
        super().__init__(state["id"])
        self.state = state


def run_tool(commande, ctx, shell="cmd", follow=False):
    """Run a command in the project folder after the approval checks; return what the model reads.

    A safe read runs at once and without a shell; anything else asks the user (or follows an approval rule) first.
    `follow` (V2 X-3): once decided and approved, the command runs as a followed job and the model gets its number at
    once; a safe read is never a job (it is instant).
    """
    # Tolerate arguments that arrived as a raw string (some models)
    if isinstance(commande, dict):
        commande = commande.get("commande", "")
    commande = str(commande or "").strip()
    user_request = next(
        (
            str(m.get("content") or "")
            for m in reversed((ctx.get("conv") or {}).get("messages") or [])
            if m.get("role") == "user"
        ),
        "",
    )
    commande = repair_unc(commande, user_request)
    if not commande:
        raise _m.ToolError(
            _t(
                "Commande vide (l'argument n'est pas arrivé). Réessaie avec l'outil « executer » en donnant la commande dans « commande »."
            ),
            category=failures.VALIDATION,
        )
    if len(commande) > 1500:
        raise _m.ToolError(_t("Commande trop longue (max 1500 caractères)."), category=failures.VALIDATION)
    shell = (shell or "cmd").strip().lower()
    if shell not in ("cmd", "powershell"):
        raise _m.ToolError(
            _t("Shell inconnu « {} ». Utilise « cmd » (défaut) ou « powershell ».").format(shell),
            category=failures.VALIDATION,
        )
    # A folder the person made a Docker workspace (V2 X-2): its commands run in the container, after the same decision
    # and approval as anywhere else. What the container cannot do, or Docker not being usable, is said now, before an
    # approval is asked: nothing ever runs on the host in its place.
    workspace = docker_workspace.for_folder(_context.root())
    if workspace is not None:
        if shell == "powershell":
            raise _m.ToolError(
                _t("PowerShell n'existe pas dans l'espace Docker : utilise le shell par défaut (sh)."),
                category=failures.VALIDATION,
            )
        if follow:
            raise _m.ToolError(
                _t(
                    "Une tâche suivie ne tourne pas encore dans l'espace Docker : lance la commande sans « suivre » (elle est attendue)."
                ),
                category=failures.VALIDATION,
            )
        try:
            docker_workspace.require()
        except docker_workspace.DockerError as error:
            raise _m.ToolError(str(error), category=failures.DEPENDENCY) from None
    decision = command_safety.decide(
        commande,
        conversation=str((ctx.get("conv") or {}).get("id") or ""),
        root=_context.root(),
        shell=shell,
        confine=_confined_path,
        extra=_m.COMMANDS_WITHOUT_APPROVAL,
        granted=project_permissions.commands_for(ctx, _context.root()) if workspace is None else (),
    )
    effect, origin, plan = decision.effect, decision.reason, decision.plan
    if effect == command_safety.DENY:
        return refusal(
            ctx,
            _t(
                "Refusé par une règle d'accord ({}) : la commande n'a pas été lancée. Ne la relance pas : propose autre chose ou explique ce que tu voulais faire."
            ).format(_t("la tienne") if origin == "yours" else _t("celle du projet")),
            category=failures.SECURITY,
        )
    if plan is None or not model_trust.of_turn(ctx):
        # a command the list or a rule wants confirmed has no plan: it is asked, even with the automatic approval on. A model
        # that is not trusted asks for the reading ones too (ADR 0059)
        auto = effect == command_safety.ALLOW or (
            effect == command_safety.DEFAULT and bool(ctx.get("auto_commandes", False))
        )
        ctx["sujet_accord"] = {
            "commande": commande,
            "retenir": effect != command_safety.HARDLINE,
            "raison": _t("Cette commande fait partie de celles qui demandent toujours ton accord.")
            if effect == command_safety.HARDLINE
            else _t("Une règle d'accord demande ta confirmation pour cette commande.")
            if effect == command_safety.ASK
            else "",
        }
        if effect == command_safety.ALLOW and origin == project_permissions.SOURCE:
            ctx["accord_par"] = project_permissions.BY_PROJECT  # shown as « Autorisé par le projet » (ADR 0044)
        try:
            accepted = ctx["accord"](_t("Lancer une commande ({})").format(shell), commande, "", auto=auto)
        finally:
            ctx.pop("sujet_accord", None)
            ctx.pop("accord_par", None)
        if not accepted:
            work_check.refused(ctx)
            return refusal(ctx, _t("Refusé par l'utilisateur : la commande n'a pas été lancée."))
        if ctx.get("tour") is not None:
            # what it did is not undone with the turn's files: undoing says so (ADR 0030)
            ctx["tour"].setdefault("commandes", []).append(commande[:300])
    stop = ctx.get("stop")
    from .. import secret_vault

    # the secrets of the conversation's project, as environment variables; their values never reach the model (ADR 0046)
    secrets = secret_vault.for_turn(ctx)

    def launch(cmd, use_shell, cwd):
        """The one place this tool starts a process: a command in the Docker workspace, a followed job, or a command it
        waits for."""
        if workspace is not None:
            try:
                inside = docker_workspace.exec_plan(workspace, cmd, use_shell, secret_env=secrets)
            except docker_workspace.DockerError as error:
                raise _m.ToolError(str(error)) from None
            return process.start_process(
                inside.argv, False, None, stop, timeout=_m.COMMAND_TIMEOUT_S, env=inside.env, on_kill=inside.kill
            )
        from .. import process_limits

        # memory and process count (V2 EXECUTION-005), from the settings; the turn's own memory limit when it has one
        limits = process_limits.Limits.from_settings(memory=ctx.get("limite_ram"))
        if follow:
            from .. import followed_jobs

            try:
                raise _Followed(
                    followed_jobs.start(
                        cmd,
                        use_shell,
                        cwd,
                        conversation=str((ctx.get("conv") or {}).get("id") or ""),
                        limits=limits,
                        secret_env=secrets,
                    )
                )
            except followed_jobs.JobError as error:
                raise _m.ToolError(str(error), category=failures.classify(error)) from None
        result = process.start_process(
            cmd,
            use_shell,
            cwd,
            stop,
            timeout=_m.COMMAND_TIMEOUT_S,
            limits=limits,
            env=child_env.minimal(secrets) if secrets else None,
        )
        if result[2] == "limit":
            ctx["limite_atteinte"] = limits.hit()
        return result

    try:
        return _run_decided(commande, ctx, shell, plan, launch, contained=workspace is not None, secrets=secrets)
    except _Followed as followed:
        work_check.ran(ctx, commande)
        return _t(
            "Commande lancée en tâche suivie {} : elle tourne en arrière-plan, continue ton travail. Lis son état et la fin de sa sortie avec l'outil commande_suivie (action « etat »), arrête-la avec l'action « annuler »."
        ).format(followed.state["id"])


def _run_decided(commande, ctx, shell, plan, launch, contained=False, secrets=None):
    """Run a command already decided and approved (or a safe read), through `launch`. `contained`: in a Docker workspace,
    where the command is text for `sh` in the container's own folder (no PowerShell, no `pushd`). `secrets`: the values
    given to the command, replaced by their name in its output (ADR 0046)."""
    # a read without approval never uses a shell (nothing can be expanded or chained after the check)
    if plan is not None:
        if plan.kind == safe_commands.ECHO:
            return _t("Code de sortie {}.\n{}").format(0, plan.text + "\n")
        if plan.kind == safe_commands.LIST:
            return _t("Code de sortie {}.\n{}").format(0, list_tool(plan.paths[0]))
        if plan.kind == safe_commands.READ:
            # the share of a result's window (ADR 0019), split between the files
            part = (ctx.get("plafond_lecture") or 0) // len(plan.paths) or None
            return _t("Code de sortie {}.\n{}").format(
                0,
                "\n\n".join(
                    read_tool(p, limite=part) if len(plan.paths) == 1 else f"{p}\n\n{read_tool(p, limite=part)}"
                    for p in plan.paths
                ),
            )
        try:
            code, output, reason = launch(
                list(plan.argv),
                False,
                str(_context.root()),
            )
        except OSError:
            raise _m.ToolError(
                _t("Programme introuvable : {}").format(plan.argv[0]), category=failures.DEPENDENCY
            ) from None
    elif contained:
        code, output, reason = launch(commande, True, None)
    elif shell == "powershell":
        powershell_exe = "powershell" if os.name == "nt" else shutil.which("pwsh")
        if not powershell_exe:
            raise _m.ToolError(
                _t("PowerShell n'est pas installé sur cette machine : utilise le shell par défaut."),
                category=failures.DEPENDENCY,
            )
        # PowerShell handles UNC paths natively through Set-Location.
        powershell_command = "Set-Location -LiteralPath '{}'; {}".format(
            str(_context.root()).replace("'", "''"), commande
        )
        code, output, reason = launch(
            [powershell_exe, "-NoProfile", "-NonInteractive", "-Command", powershell_command],
            False,
            None,
        )
    else:
        # CMD.EXE cannot start in a UNC path (NAS): it falls back to C:\Windows. pushd then creates a temporary drive
        # letter, which solves the problem. (On Linux / macOS the default shell is sh.)
        if os.name == "nt" and "\\" in str(_context.root()):
            code, output, reason = launch(
                f'pushd "{_context.root()!s}" && {commande}',
                True,
                None,
            )
        else:
            code, output, reason = launch(
                commande,
                True,
                str(_context.root()),
            )
    if reason == "stop":
        raise _m.TurnStopped()
    if reason == "delai":
        work_check.ran(ctx, commande)
        ctx["failure_category"] = failures.TIMEOUT  # a result, not an error: its category for the event (RUNTIME-011)
        return _t("La commande a dépassé {} s et a été arrêtée (avec ses sous-processus).").format(_m.COMMAND_TIMEOUT_S)
    limit_note = ""
    if reason == "limit":
        # a limit of Lutin stopped it (V2 EXECUTION-005): said, with what it wrote so far
        ctx["failure_category"] = failures.PERMISSION
        limit_note = limit_message(ctx.pop("limite_atteinte", None)) + "\n"
    try:
        text = output.decode("utf-8")
    except UnicodeDecodeError:
        text = output.decode("cp850", "replace")
    if secrets:
        from .. import secret_vault

        text = secret_vault.mask(text, secrets)
    # During a turn the loop bounds the output to a result's share of the window and keeps the whole text in the
    # archive (ADR 0019): cutting it here first would lose its middle before it is kept, so only an oversized output
    # is cut here.
    from .. import archive

    max_output = max(_m.OUTPUT_MAX, archive.RESULT_MAX) if ctx.get("plafond_resultat") else _m.OUTPUT_MAX
    if len(text) > max_output:
        text = (
            text[: max_output // 2]
            + _t(
                "\n... (sortie coupée : {} caractères au milieu ; pour lire un fichier, utilise l'outil « lire » avec debut et fin, il donne les numéros de ligne et dit où reprendre) ...\n"
            ).format(len(text) - max_output)
            + text[-max_output // 2 :]
        )
    if plan is None:
        work_check.ran(ctx, commande, code, text)
    if limit_note:
        return limit_note + text
    return _t("Code de sortie {}.\n{}").format(code, text)


def limit_message(which):
    """What the model and the person read when a command hit a limit of Lutin (`which`: memory, processes or None)."""
    if which == "memory":
        return _t(
            "La commande a dépassé la limite de mémoire d'une commande (réglage « Limite de mémoire d'une commande ») et a été arrêtée avec ses sous-processus."
        )
    if which == "processes":
        return _t(
            "La commande a lancé plus de processus que la limite (réglage « Nombre de processus d'une commande ») et a été arrêtée avec ses sous-processus."
        )
    return _t("La commande a dépassé une limite de Lutin et a été arrêtée avec ses sous-processus.")
