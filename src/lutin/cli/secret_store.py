"""`lutin secrets`: the encrypted store of secrets (ADR 0061), its migration from 2.2 and the way back."""

import getpass
import sys
from pathlib import Path

from .. import client, sealed_store, secret_files, secret_migration
from ..i18n import t as _t
from .installation import context


def _status(folder: Path) -> int:
    store = secret_files.store(folder)
    view, plan = store.view(), secret_migration.preview(folder)
    print(_t("Coffre : {} (clé tenue par : {})").format(view["state"], view["kind"]))
    if store.explain():
        print("✘ " + store.explain())
    elif not view["protected"]:
        print(_t("  La clé est dans un fichier à côté du coffre : « lutin secrets password » la protège."))
    if view["in_use"]:
        print(_t("  {} secret(s) chiffré(s).").format(len(store.names())))
    for item in plan["files"]:
        print(_t("  {} : {} secret(s) non chiffré(s)").format(item["file"], item["secrets"]))
    for name in plan["unreadable"]:
        print(_t("  {} ne s'ouvre pas ici : à saisir à nouveau.").format(name))
    for item in secret_migration.backups(folder):
        print(_t("  sauvegarde : {}").format(item["name"]))
    return 0


def _agreed(args, question, read_input) -> bool:
    if args.oui or read_input(question).strip().lower() in ("o", "oui", "y", "yes"):
        return True
    print(_t("Rien n'a été changé."))
    return False


def command_secrets(args, read_input=input, read_password=getpass.getpass):
    """`lutin secrets [status|migrate|password|undo|restore FILE]`."""
    folders, _ = context()
    folder = Path(folders["donnees"])
    if args.action == "status":
        return _status(folder)
    if client.LocalClient(folder).is_available():
        print(_t("✘ Lutin tourne : arrête-le d'abord."), file=sys.stderr)
        return 1
    try:
        if args.action == "migrate":
            plan = secret_migration.preview(folder)
            if not plan["needed"]:
                print(_t("Aucun secret de la version précédente à chiffrer."))
                return 0
            question = _t(
                "Chiffrer {} secret(s) de {} fichier(s) ? Une sauvegarde chiffrée est faite d'abord. La 2.2 ne saura plus les lire, sauf après « lutin secrets undo ». [o/N] "
            ).format(plan["secrets"], len(plan["files"]))
            if _agreed(args, question, read_input):
                report = secret_migration.run(folder)
                print(_t("✔ {} secret(s) chiffré(s). Sauvegarde : {}").format(report["moved"], report["backup"]))
        elif args.action == "undo":
            question = _t("Réécrire les secrets en clair dans les fichiers de la 2.2 ? [o/N] ")
            if _agreed(args, question, read_input):
                done = secret_migration.undo(folder)
                print(_t("✔ {} secret(s) remis dans leurs fichiers.").format(done["restored"]))
        elif args.action == "restore":
            if not args.fichier:
                print(_t("✘ Donne le fichier à remettre (voir « lutin secrets »)."), file=sys.stderr)
                return 1
            path = Path(args.fichier)
            if not path.exists() and path.name == args.fichier:
                path = folder / "sauvegardes" / args.fichier
            question = _t("Remettre les fichiers de cette sauvegarde, en clair, à la place des actuels ? [o/N] ")
            if _agreed(args, question, read_input):
                done = secret_migration.restore(folder, path)
                print(_t("✔ {} fichier(s) remis.").format(len(done["files"])))
        elif args.action == "password":
            store = secret_files.store(folder)
            if not store.in_use() and secret_files.old_secrets(folder):
                print(_t("✘ Chiffre d'abord les secrets de la version précédente."), file=sys.stderr)
                return 1
            if store.state() == "locked" and not store.unlock(read_password(_t("Mot de passe actuel : "))):
                print(_t("✘ Ce mot de passe n'ouvre pas le coffre."), file=sys.stderr)
                return 1
            chosen = read_password(_t("Nouveau mot de passe (vide : la clé revient au système) : "))
            if chosen and read_password(_t("Encore une fois : ")) != chosen:
                print(_t("✘ Les deux saisies diffèrent."), file=sys.stderr)
                return 1
            store.set_password(chosen)
            print(_t("✔ Clé du coffre tenue par : {}").format(store.view()["kind"]))
    except (sealed_store.SealedError, OSError) as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    return 0
