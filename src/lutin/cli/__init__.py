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
from ..i18n import t as _t
from .arguments import COMMAND_ALIASES, HELP_COMMANDS, HELP_GENERAL, parser, values  # noqa: F401
from .batch import command_batch, command_batch_status
from .data import command_backup, command_export, command_import, command_log, command_restore, command_takeover
from .doctor import command_doctor, diagnostic, diagnostic_base, diagnostic_secrets, diagnostic_workspaces  # noqa: F401
from .installation import context, ready_client  # noqa: F401
from .observability import command_metrics, command_replay
from .models import command_bench, command_bench_engines, command_colibri, command_models, command_trial_engine
from .secret_store import command_secrets
from .serve import (  # noqa: F401
    NORMAL_EXITS,
    RESTART_CODE,
    command_autostart,
    command_open,
    command_serve,
    command_setup,
    command_tray,
    start_child,
    supervise,
)
from .server_commands import command_chat, command_devices, command_pin, command_run
from .settings import LANGUAGE_NAMES, command_language, command_mcp, command_offline, command_security, command_works  # noqa: F401
from .update import KEPT_PRE_UPDATE_BACKUPS, backup_before_update, command_update, detailed_update, update_lutin  # noqa: F401


def utf8():
    """Make stdout and stderr UTF-8.

    Windows consoles often use a limited character set (cp1252/cp850); without this, a "✔" would crash the command.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def config_note(environ, kept):
    """What to say when LUTIN_CONFIG was set by hand to another file than `kept`, the config.json of the configuration
    folder. LUTIN_CONFIG is Lutin's own: the command sets it for the guards and the programs it starts, so that they
    read the same file as the command. Another configuration is chosen with LUTIN_HOME (or LUTIN_DATA), which moves
    config.json with its neighbours. Empty when there is nothing to say."""
    given = environ.get("LUTIN_CONFIG")
    if not given or Path(given) == Path(kept):
        return ""
    return _t(
        "LUTIN_CONFIG est posé par Lutin lui-même : « {} » est ignoré, la configuration lue est « {} ». Pour une autre configuration, choisis son dossier avec LUTIN_HOME."
    ).format(given, kept)


def main(argv=None):
    """Run the `lutin` command described by `argv` and return its exit code."""
    utf8()
    args = parser().parse_args(argv)
    # The guards (offline mode...) read the configuration of this installation: the one of the folders, always (V10).
    kept = str(Path(config.folders()["config"]) / "config.json")
    note = config_note(os.environ, kept)
    if note:
        print(note, file=sys.stderr)
    os.environ["LUTIN_CONFIG"] = kept
    # The single net of the strict offline mode: no socket of this process reaches a public address while it is on.
    offline.install_net()
    commands = {
        "setup": command_setup,
        "serve": command_serve,
        "update": command_update,
        "chat": command_chat,
        "run": command_run,
        "modeles": command_models,
        "pin": command_pin,
        "appareils": command_devices,
        "securite": command_security,
        "langue": command_language,
        "importer": command_import,
        "reprendre": command_takeover,
        "hors-ligne": command_offline,
        "travaux": command_works,
        "lot": command_batch,
        "etat-lot": command_batch_status,
        "journal": command_log,
        "bench": command_bench,
        "sauvegarde": command_backup,
        "restaurer": command_restore,
        "secrets": command_secrets,
        "doctor": command_doctor,
        "replay": command_replay,
        "metrics": command_metrics,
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
            return command_open(argparse.Namespace(sans_navigateur=False))
        # The English name or the old French name: the same command.
        return commands[COMMAND_ALIASES.get(args.commande, args.commande)](args) or 0
    except KeyboardInterrupt:
        print()
        return 130


# The `lutin` console script of a version installed before 1.0 imports this name, until pip writes the new one.
principal = main
