"""The user's data: action log, backup and restore, export to 0.x files, takeover of another assistant or Claude project."""

import os
import sys
import time
from pathlib import Path

from .. import client, config, claude_project, migrate, backup, workspaces
from ..i18n import t as _t
from .installation import context


def command_log(args):
    """`lutin log`: print the last actions recorded in the action log."""
    folders, _ = context()
    log_file = Path(folders["donnees"]) / "journal-actions.jsonl"
    try:
        lines = log_file.read_text(encoding="utf-8").splitlines()[-max(1, args.n) :]
    except OSError:
        print(_t("Aucune action enregistrée pour le moment."))
        return 0
    import json

    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        print(
            _t("{} {:<18} {:<8} accord {:<6} par {:<10} {}").format(
                entry["ts"].replace("T", " "),
                entry["outil"],
                entry["issue"][:8],
                entry["accord"],
                entry.get("qui") or "?",
                entry["cible"],
            )
        )
    return 0


def command_backup(args):
    """`lutin backup`: export the user's data to a .zip file."""
    folders, _ = context()
    destination = Path(args.fichier or "lutin-sauvegarde-{}.zip".format(time.strftime("%Y%m%d-%H%M%S")))
    try:
        result = backup.export(folders, destination)
    except backup.BackupError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    print(
        _t("✔ {} : {} fichier(s), {:.1f} Mo avant compression.").format(
            destination, result["fichiers"], result["octets"] / 1024**2
        )
    )
    print(
        _t(
            "Contient tes conversations, réglages, journal et mémoire. Ne contient ni appareils connectés, ni jeton, ni fichiers de ton dossier de travail."
        )
    )
    return 0


def command_restore(args):
    """`lutin restore`: put a backup back, after confirmation, keeping the current state in a zip."""
    folders, _ = context()
    try:
        manifest = backup.verify(args.fichier)
    except backup.BackupError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    if not args.forcer and client.LocalClient(folders["donnees"]).is_available():
        print(_t("✘ Lutin tourne : arrête-le avant de restaurer (ou --force)."), file=sys.stderr)
        return 1
    print(
        _t("Sauvegarde du {} (Lutin {}) : {} fichier(s).").format(
            manifest.get("date", "?"), manifest.get("lutin", "?"), len(manifest.get("fichiers", []))
        )
    )
    if not args.oui and input(
        _t(
            "Remplacer tes données actuelles par celles-ci ? L'état actuel est gardé dans un zip « avant-restauration ». [o/N] "
        )
    ).strip().lower() not in ("o", "oui", "y", "yes"):
        print(_t("Rien n'a été changé."))
        return 0
    result = backup.restore(folders, args.fichier, folders["cache"])
    print(_t("✔ {} fichier(s) restauré(s). État précédent : {}").format(result["fichiers"], result["secours"]))
    if result["fichiers_bloques"]:
        print(
            _t("⚠ Pas remis, car ouvert dans un autre programme : {}. Ferme-le, puis recommence.").format(
                ", ".join(result["fichiers_bloques"])
            )
        )
    if result["acces_garde"]:
        print(
            _t(
                "Le niveau d'accès et l'administration à distance restent ceux de cette machine : la sauvegarde en avait d'autres."
            )
        )
    if result["memoires"]:
        print(_t("✔ {} mémoire(s) remise(s).").format(result["memoires"]))
    if result["memoires_probleme"]:
        print(_t("⚠ La mémoire de la sauvegarde n'a pas été remise : {}").format(result["memoires_probleme"]))
    if sum(result["travail"].values()):
        print(
            _t(
                "✔ {} tâche(s), mission(s), objectif(s) ou recette(s) remis, en pause : relance-les depuis leur écran."
            ).format(sum(result["travail"].values()))
        )
    if result["travail_probleme"]:
        print(_t("⚠ Une partie des tâches de la sauvegarde n'a pas été remise : {}").format(result["travail_probleme"]))
    return 0


def command_takeover(args, read_input=input):
    """`lutin migrate`: take over the data of another assistant, as chosen.

    Nothing is overwritten without --overwrite; the current state of Lutin is kept in a zip first.
    """
    folders, cfg = context()
    try:
        with migrate.open_source(args.source, args.dossier_skills) as found:
            counts = migrate.describe(found)
            rows = [
                ("conversations", _t("Conversations : {}").format(counts["conversations"])),
                ("memoire", _t("Mémoire : {}").format(", ".join(counts["memoire"]) or "-")),
                (
                    "skills",
                    _t("Skills : {}").format(counts["skills"])
                    + ((" (" + found["dossier_skills"] + ")") if found["dossier_skills"] else ""),
                ),
                ("reglages", _t("Réglages : {}").format(_t("oui") if counts["reglages"] else _t("non"))),
            ]
            print(_t("Trouvé dans {} :").format(found["origine"]))
            for i, (_, text) in enumerate(rows, 1):
                print(f"  {i}. {text}")
            chosen = [k for k in migrate.CATEGORIES if getattr(args, k)] if not args.tout else list(migrate.CATEGORIES)
            if not chosen:
                try:
                    answer = read_input(
                        _t("Que reprendre ? (numéros séparés par des virgules, Entrée = tout)") + " "
                    ).strip()
                except EOFError:
                    answer = ""
                numbers = {int(x) for x in answer.replace(" ", ",").split(",") if x.isdigit()}
                chosen = (
                    [rows[i - 1][0] for i in sorted(numbers) if 1 <= i <= len(rows)]
                    if numbers
                    else list(migrate.CATEGORIES)
                )
            active = workspaces.by_id(cfg, args.cible) if args.cible else workspaces.active(cfg)
            if args.cible and not active:
                raise ValueError(_t("Dossier de travail inconnu."))
            root = active["chemin"] if active else cfg["emplacements"]["travail"]
            report = migrate.import_all(
                found,
                folders,
                chosen,
                racine_travail=root,
                ecraser=args.ecraser,
                workspaces=[t["id"] for t in workspaces.entries(cfg)],
            )
    except ValueError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 2
    for line in migrate.summary(report):
        print(line)
    return 0


def command_import(args, read_input=input):
    """`lutin import-project`: take over a Claude project.

    Shows what Lutin finds there, then "work inside it" or "make a copy" (the copy is the default: the original stays
    intact).
    """
    folders, cfg = context()
    source = Path(args.chemin).expanduser()
    if not source.is_dir():
        print("✘ " + _t("Ce dossier n'existe pas : {}").format(source), file=sys.stderr)
        return 2
    found = claude_project.detect(source)
    if claude_project.is_empty(found):
        print(
            "✘ "
            + _t(
                "Ni CLAUDE.md ni dossier .claude/ dans ce dossier : ce n'est pas un projet Claude (pour l'utiliser quand même : lutin workspaces add <dossier>)."
            ),
            file=sys.stderr,
        )
        return 2
    print(_t("Trouvé dans {} : {}").format(source, claude_project.summary(found)))
    mode = "ici" if args.ici else "copie" if args.copie else None
    if mode is None:
        print(
            _t(
                "  1. Faire une copie (l'original n'est jamais touché)  [conseillé]\n  2. Travailler dedans (les fichiers sont lus et modifiés sur place, avec ton accord)"
            )
        )
        try:
            answer = read_input(_t("Ton choix") + " [1] ").strip()
        except EOFError:
            answer = ""
        mode = "ici" if answer == "2" else "copie"
    try:
        if mode == "copie":
            destination = Path(args.vers).expanduser() if args.vers else Path.home() / "Lutin" / source.name
            target = claude_project.copy(source, destination)
            print(_t("✔ Copie faite : {}").format(target))
        else:
            target = source.resolve()
        forbidden = [folders["config"], folders["donnees"], folders["memoire"], folders["cache"]]
        workspace = workspaces.add(cfg, str(target), args.nom or source.name, forbidden)
        workspaces.choose(cfg, workspace["id"])
        config.save(folders, cfg)
    except ValueError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 2
    print(_t("✔ Dossier de travail « {} » : {}").format(workspace["nom"], workspace["chemin"]))
    print(_t("Il est maintenant le dossier actif. Si Lutin tourne, choisis-le dans la liste des dossiers de travail."))
    if mode == "ici":
        print(
            _t(
                "Attention : Lutin travaille dans ton dépôt lui-même. Il peut y lire et y modifier des fichiers (chaque modification demande ton accord, avec les différences, et peut être annulée). Pour revenir à ton ancien dossier de travail : lutin workspaces active <identifiant> (liste : lutin workspaces)."
            )
        )
    return 0


def command_export(args):
    """`lutin export --conversations [folder]` (ADR 0017, item 6).

    Writes the conversations of the database as the JSON files of 0.x, which `lutin restore` or a 0.x version read.
    Read-only: nothing is imported, migrated or changed, and it can run while Lutin runs.
    """
    if not args.conversations:
        print("✘ " + _t("Dis ce qu'il faut exporter : lutin export --conversations [dossier]"), file=sys.stderr)
        return 2
    folders, _ = context()
    os.environ.setdefault("LUTIN_DONNEES", str(folders["donnees"]))
    from .. import store

    destination = Path(args.dossier or "lutin-conversations-{}".format(time.strftime("%Y%m%d-%H%M%S")))
    if destination.exists() and any(destination.iterdir()):
        print("✘ " + _t("{} n'est pas vide : choisis un dossier vide ou nouveau.").format(destination), file=sys.stderr)
        return 1
    try:
        count = store.export_database(destination, Path(folders["donnees"]) / "lutin.db")
    except (ValueError, OSError) as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    print(
        _t("✔ {} conversation(s) écrite(s) dans {} (fichiers de la version 0.x : conversations/ et options/).").format(
            count, destination
        )
    )
    return 0
