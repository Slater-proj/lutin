"""`lutin batch` (alias `lot`): a batch for scripts (ADR 0043), recorded in this installation's data and processed by the
Lutin that runs, as the background works are; `--wait` follows it until it ends."""

import os
import sys
import time

from ..i18n import t as _t

POLL_S = 2
STALLED_S = 60  # nothing done for this long: Lutin is probably not running
SLEEP = time.sleep  # between two looks (a test sets it)


def _line(view):
    return _t("{} : {} sur {} fait(s), {} en erreur").format(
        view["etat"], view["faits"], view["total"], view["erreurs"]
    )


def _installed_data():
    """Read and write the batches in the data folder of this installation, as the other commands do: without it, a batch
    went to the default folder of app_context (~/.lutin/donnees), where the running Lutin never looks."""
    from .installation import context

    folders, _ = context()
    os.environ.setdefault("LUTIN_DONNEES", str(folders["donnees"]))


def command_batch_status(args):
    """`lutin batch-status <id>`: where a batch is."""
    _installed_data()
    from .. import background_jobs

    try:
        view = background_jobs.progression(background_jobs.find(args.etat))
    except ValueError as missing:
        print("✘ " + str(missing), file=sys.stderr)
        return 1
    print(_line(view))
    if view["sortie"]:
        print(_t("Résultats : {}").format(view["sortie"]))
    return 0


def command_batch(args):
    """`lutin batch`: create a batch, and follow it with `--wait`."""
    from pathlib import Path

    _installed_data()

    from .. import batches

    def here(path):
        """A path of the command line is read from the terminal's folder."""
        return str(Path(path).resolve()) if path else path

    try:
        work = batches.create(
            args.nom or _t("Lot"),
            args.consigne,
            here(args.sortie),
            files=[here(f) for f in args.fichiers] if args.fichiers else None,
            folder=here(args.dossier),
            patterns=args.motifs,
            parallel=args.paralleles,
            per_minute=args.par_minute,
            answer_format="json" if args.json else "text",
            model=args.modele or "",
        )
    except ValueError as wrong:
        print("✘ " + str(wrong), file=sys.stderr)
        return 1
    print(_t("✔ Lot {} créé : résultats dans {}").format(work["id"], work["sortie"]))
    print(_t("Lutin le traite tant qu'il tourne (lutin serve). Suivi : lutin batch-status {}").format(work["id"]))
    return wait(work["id"]) if args.attendre else 0


def wait(ident, poll=POLL_S, stalled=STALLED_S, clock=time.monotonic, sleep=None):
    """Follow a batch until it ends: 0 when done, 1 when it failed, was paused or deleted."""
    from .. import background_jobs

    last, changed, warned = None, clock(), False
    while True:
        try:
            view = background_jobs.progression(background_jobs.find(ident))
        except ValueError as missing:
            print("✘ " + str(missing), file=sys.stderr)
            return 1
        line = _line(view)
        if line != last:
            print(line, flush=True)
            last, changed = line, clock()
        if view["etat"] == "termine":
            print(_t("Résultats : {}").format(view["sortie"]))
            return 0
        if view["etat"] in ("erreur", "pause"):
            if view["dernier_message"]:
                print("✘ " + view["dernier_message"], file=sys.stderr)
            return 1
        if not warned and clock() - changed >= stalled:
            print(_t("Rien n'avance : Lutin tourne-t-il (lutin serve) ?"), file=sys.stderr)
            warned = True
        (sleep or SLEEP)(poll)
