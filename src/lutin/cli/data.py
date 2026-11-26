"""The user's data: action log, backup and restore, export to 0.x files, taking over another assistant or a Claude project."""

import os
import sys
import time
from pathlib import Path

from .. import client, config, claude_project, migrate, backup, workspaces
from ..i18n import t as _t
from .installation import context


def command_log(args):
    d, _ = context()
    f = Path(d["donnees"]) / "journal-actions.jsonl"
    try:
        lignes = f.read_text(encoding="utf-8").splitlines()[-max(1, args.n) :]
    except OSError:
        print(_t("Aucune action enregistrée pour le moment."))
        return 0
    import json

    for ligne in lignes:
        try:
            e = json.loads(ligne)
        except ValueError:
            continue
        print(
            _t("{} {:<18} {:<8} accord {:<6} par {:<10} {}").format(
                e["ts"].replace("T", " "), e["outil"], e["issue"][:8], e["accord"], e.get("qui") or "?", e["cible"]
            )
        )
    return 0


def command_backup(args):
    d, _ = context()
    destination = Path(args.fichier or "lutin-sauvegarde-{}.zip".format(time.strftime("%Y%m%d-%H%M%S")))
    try:
        r = backup.export(d, destination)
    except backup.BackupError as e:
        print("✘ " + str(e), file=sys.stderr)
        return 1
    print(
        _t("✔ {} : {} fichier(s), {:.1f} Mo avant compression.").format(
            destination, r["fichiers"], r["octets"] / 1024**2
        )
    )
    print(
        _t(
            "Contient tes conversations, réglages, journal et mémoire. Ne contient ni appareils connectés, ni jeton, ni fichiers de ton dossier de travail."
        )
    )
    return 0


def command_restore(args):
    d, _ = context()
    try:
        m = backup.verify(args.fichier)
    except backup.BackupError as e:
        print("✘ " + str(e), file=sys.stderr)
        return 1
    if not args.forcer and client.LocalClient(d["donnees"]).disponible():
        print(_t("✘ Lutin tourne : arrête-le avant de restaurer (ou --force)."), file=sys.stderr)
        return 1
    print(
        _t("Sauvegarde du {} (Lutin {}) : {} fichier(s).").format(
            m.get("date", "?"), m.get("lutin", "?"), len(m.get("fichiers", []))
        )
    )
    if not args.oui and input(
        _t(
            "Remplacer tes données actuelles par celles-ci ? L'état actuel est gardé dans un zip « avant-restauration ». [o/N] "
        )
    ).strip().lower() not in ("o", "oui", "y", "yes"):
        print(_t("Rien n'a été changé."))
        return 0
    r = backup.restore(d, args.fichier, d["cache"])
    print(_t("✔ {} fichier(s) restauré(s). État précédent : {}").format(r["fichiers"], r["secours"]))
    return 0


def command_takeover(args, entree=input):
    """Reprend les données d'un autre assistant, au choix. Rien n'est écrasé sans --overwrite ; l'état actuel de Lutin est gardé dans un zip avant."""
    d, cfg = context()
    try:
        with migrate.open_source(args.source, args.dossier_skills) as trouve:
            nombres = migrate.describe(trouve)
            lignes = [
                ("conversations", _t("Conversations : {}").format(nombres["conversations"])),
                ("memoire", _t("Mémoire : {}").format(", ".join(nombres["memoire"]) or "-")),
                (
                    "skills",
                    _t("Skills : {}").format(nombres["skills"])
                    + ((" (" + trouve["dossier_skills"] + ")") if trouve["dossier_skills"] else ""),
                ),
                ("reglages", _t("Réglages : {}").format(_t("oui") if nombres["reglages"] else _t("non"))),
            ]
            print(_t("Trouvé dans {} :").format(trouve["origine"]))
            for i, (_, texte) in enumerate(lignes, 1):
                print(f"  {i}. {texte}")
            choix = [k for k in migrate.CATEGORIES if getattr(args, k)] if not args.tout else list(migrate.CATEGORIES)
            if not choix:
                try:
                    reponse = entree(
                        _t("Que reprendre ? (numéros séparés par des virgules, Entrée = tout)") + " "
                    ).strip()
                except EOFError:
                    reponse = ""
                nums = {int(x) for x in reponse.replace(" ", ",").split(",") if x.isdigit()}
                choix = (
                    [lignes[i - 1][0] for i in sorted(nums) if 1 <= i <= len(lignes)]
                    if nums
                    else list(migrate.CATEGORIES)
                )
            actif = workspaces.by_id(cfg, args.cible) if args.cible else workspaces.active(cfg)
            if args.cible and not actif:
                raise ValueError(_t("Dossier de travail inconnu."))
            racine = actif["chemin"] if actif else cfg["emplacements"]["travail"]
            rapport = migrate.import_all(
                trouve,
                d,
                choix,
                racine_travail=racine,
                ecraser=args.ecraser,
                workspaces=[t["id"] for t in workspaces.entries(cfg)],
            )
    except ValueError as e:
        print("✘ " + str(e), file=sys.stderr)
        return 2
    for ligne in migrate.summary(rapport):
        print(ligne)
    return 0


def command_import(args, entree=input):
    """Reprend un projet Claude : ce que Lutin y trouve, puis « travailler dedans » ou « en faire une copie » (copie par défaut : l'original reste intact)."""
    d, cfg = context()
    source = Path(args.chemin).expanduser()
    if not source.is_dir():
        print("✘ " + _t("Ce dossier n'existe pas : {}").format(source), file=sys.stderr)
        return 2
    trouve = claude_project.detect(source)
    if claude_project.is_empty(trouve):
        print(
            "✘ "
            + _t(
                "Ni CLAUDE.md ni dossier .claude/ dans ce dossier : ce n'est pas un projet Claude (pour l'utiliser quand même : lutin workspaces add <dossier>)."
            ),
            file=sys.stderr,
        )
        return 2
    print(_t("Trouvé dans {} : {}").format(source, claude_project.summary(trouve)))
    mode = "ici" if args.ici else "copie" if args.copie else None
    if mode is None:
        print(
            _t(
                "  1. Faire une copie (l'original n'est jamais touché)  [conseillé]\n  2. Travailler dedans (les fichiers sont lus et modifiés sur place, avec ton accord)"
            )
        )
        try:
            reponse = entree(_t("Ton choix") + " [1] ").strip()
        except EOFError:
            reponse = ""
        mode = "ici" if reponse == "2" else "copie"
    try:
        if mode == "copie":
            destination = Path(args.vers).expanduser() if args.vers else Path.home() / "Lutin" / source.name
            cible = claude_project.copy(source, destination)
            print(_t("✔ Copie faite : {}").format(cible))
        else:
            cible = source.resolve()
        interdits = [d["config"], d["donnees"], d["memoire"], d["cache"]]
        t = workspaces.add(cfg, str(cible), args.nom or source.name, interdits)
        workspaces.choose(cfg, t["id"])
        config.save(d, cfg)
    except ValueError as e:
        print("✘ " + str(e), file=sys.stderr)
        return 2
    print(_t("✔ Dossier de travail « {} » : {}").format(t["nom"], t["chemin"]))
    print(_t("Il est maintenant le dossier actif. Si Lutin tourne, choisis-le dans la liste des dossiers de travail."))
    if mode == "ici":
        print(
            _t(
                "Attention : Lutin travaille dans ton dépôt lui-même. Il peut y lire et y modifier des fichiers (chaque modification demande ton accord, avec les différences, et peut être annulée). Pour revenir à ton ancien dossier de travail : lutin workspaces active <identifiant> (liste : lutin workspaces)."
            )
        )
    return 0


def command_export(args):
    """`lutin export --conversations [dossier]` (ADR 0017, item 6): the conversations of the database as the JSON files of 0.x, which `lutin restore`
    or a 0.x version read. Read-only: nothing is imported, migrated or changed, and it can run while Lutin runs."""
    if not args.conversations:
        print("✘ " + _t("Dis ce qu'il faut exporter : lutin export --conversations [dossier]"), file=sys.stderr)
        return 2
    d, _ = context()
    os.environ.setdefault("LUTIN_DONNEES", str(d["donnees"]))
    from .. import store

    destination = Path(args.dossier or "lutin-conversations-{}".format(time.strftime("%Y%m%d-%H%M%S")))
    if destination.exists() and any(destination.iterdir()):
        print("✘ " + _t("{} n'est pas vide : choisis un dossier vide ou nouveau.").format(destination), file=sys.stderr)
        return 1
    try:
        nombre = store.export_database(destination, Path(d["donnees"]) / "lutin.db")
    except (ValueError, OSError) as e:
        print("✘ " + str(e), file=sys.stderr)
        return 1
    print(
        _t("✔ {} conversation(s) écrite(s) dans {} (fichiers de la version 0.x : conversations/ et options/).").format(
            nombre, destination
        )
    )
    return 0
