"""The `lutin` command: the entry point and the dispatch from a command name to its function.

Each group of commands lives in its own submodule (`serve`, `update`, `models`, `settings`, `data`, `doctor`,
`server_commands`); the parser is in `arguments`. Every name other modules and tests use is re-exported here, so
`lutin.cli.NAME` keeps working. A name a function reads at call time is looked up in its own submodule: to replace it in
a test, patch that submodule (`cli.update`), not the package.
"""

import argparse
import os
import sys
from pathlib import Path

from .. import __version__, config, offline  # noqa: F401  (`cli.__version__` is read by tests)
from .arguments import COMMAND_ALIASES, HELP_GENERAL, parser, values  # noqa: F401
from .data import command_backup, command_export, command_import, command_log, command_restore, command_takeover
from .doctor import command_doctor, diagnostic, diagnostic_base  # noqa: F401
from .installation import context, ready_client  # noqa: F401
from .models import command_bench, command_bench_engines, command_colibri, command_models, command_trial_engine
from .serve import (  # noqa: F401
    NORMAL_EXITS,
    RESTART_CODE,
    command_autostart,
    command_serve,
    command_setup,
    command_tray,
    start_child,
    supervise,
)
from .server_commands import command_chat, command_devices, command_pin
from .settings import LANGUAGE_NAMES, command_language, command_mcp, command_offline, command_security, command_works  # noqa: F401
from .update import KEPT_PRE_UPDATE_BACKUPS, backup_before_update, command_update, detailed_update, update_lutin  # noqa: F401


def utf8():
    """Les consoles Windows ont souvent un jeu de caractères limité (cp1252/cp850) : sans ceci, un « ✔ » ferait planter la commande."""
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv=None):
    utf8()
    args = parser().parse_args(argv)
    os.environ["LUTIN_CONFIG"] = str(
        Path(config.folders()["config"]) / "config.json"
    )  # les gardes (mode hors ligne…) lisent la configuration de cette installation
    offline.install_net()  # the single net of the strict offline mode: no socket of this process reaches a public address while it is on
    commandes = {
        "setup": command_setup,
        "serve": command_serve,
        "update": command_update,
        "chat": command_chat,
        "modeles": command_models,
        "pin": command_pin,
        "appareils": command_devices,
        "securite": command_security,
        "langue": command_language,
        "importer": command_import,
        "reprendre": command_takeover,
        "hors-ligne": command_offline,
        "travaux": command_works,
        "journal": command_log,
        "bench": command_bench,
        "sauvegarde": command_backup,
        "restaurer": command_restore,
        "doctor": command_doctor,
        "exporter": command_export,
        "demarrage-auto": command_autostart,
        "zone": command_tray,
        "mcp": command_mcp,
        "essai-moteur": command_trial_engine,
        "bench-moteurs": command_bench_engines,
        "colibri": command_colibri,
    }
    try:
        if args.commande is None:
            return command_serve(argparse.Namespace(sans_navigateur=False))
        return (
            commandes[COMMAND_ALIASES.get(args.commande, args.commande)](args) or 0
        )  # le nom anglais ou l'ancien nom français : la même commande
    except KeyboardInterrupt:
        print()
        return 130


principal = (
    main  # the `lutin` console script of a version installed before 1.0 imports this name, until pip writes the new one
)
