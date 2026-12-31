"""Starting Lutin: guided setup, the server and its supervisor, the tray icon, start with the session."""

import argparse
import os
import signal
import subprocess
import sys
import threading
import time

from .. import setup_wizard
from ..i18n import t as _t
from .installation import context

# Exit codes of an intended stop (Ctrl+C, requested stop): no automatic restart.
NORMAL_EXITS = {0, 130, -2, -15, 3221225786, -1073741510}
# "Restart me" requested from the page (see lutin.access): restart at once, it is not a failure.
RESTART_CODE = 75


def supervise(spawn, attendre=time.sleep, clock=time.time, maximum=5, fenetre=600, timeout=3, writer=print):
    """Restart the server when it stops on an error, never when it was stopped on purpose.

    At most `maximum` restarts per `fenetre` seconds. `lancer(first_time)` runs the server and returns its exit code.
    """
    failures, first_time = [], True
    while True:
        code = spawn(first_time)
        first_time = False
        if code in NORMAL_EXITS:
            return 0
        if code == RESTART_CODE:
            writer(_t("Redémarrage demandé : Lutin se relance."))
            continue
        now = clock()
        failures = [t for t in failures if now - t < fenetre] + [now]
        if len(failures) > maximum:
            writer(
                _t(
                    "Lutin s'est arrêté {} fois en {} minutes (dernier code : {}) : je n'insiste pas. Voir le journal : lutin doctor."
                ).format(len(failures), fenetre // 60, code)
            )
            return 1
        writer(
            _t("Lutin s'est arrêté sur une erreur (code {}). Relance dans {} s ({}/{}).").format(
                code, timeout, len(failures), maximum
            )
        )
        attendre(timeout)


# what `lutin setup` can be told on the command line, all unsaid here
SETUP_OPTIONS = (
    "niveau",
    "port",
    "url",
    "proxy_ips",
    "travail",
    "dossier_modeles",
    "roles",
    "sans_modeles",
    "sans_ollama",
    "reconfigurer",
)


def _set_up(args, es=None):
    """The guided installation. Returns (exit code, True when the person goes on in the browser)."""
    folders, cfg = context()
    options = {
        "niveau": args.niveau,
        "port": args.port,
        "url": args.url,
        "proxy_ips": args.proxy_ips,
        "travail": args.travail,
        "dossier_modeles": args.dossier_modeles,
        "roles": [role.strip() for role in args.roles.split(",") if role.strip()] if args.roles else None,
        "sans_modeles": args.sans_modeles,
        "sans_ollama": args.sans_ollama,
        "reconfigurer": getattr(args, "reconfigurer", False),
        "ecoute": getattr(args, "ecoute", None),
        "langue": getattr(args, "langue", None),
    }
    screen = es is not None or (sys.stdin is not None and sys.stdin.isatty())
    es = es or setup_wizard.Es(oui=args.oui)
    try:
        if not cfg["installe"] and setup_wizard.in_the_browser(es, options, screen and setup_wizard.has_a_screen()):
            setup_wizard.keep_defaults(cfg, folders)
            return 0, True
        setup_wizard.run(cfg, folders, es, options)
    except ValueError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 2, False
    return 0, False


def command_setup(args, es=None):
    """`lutin setup`: the guided installation, with the options given on the command line. Lutin starts at once when the person
    chose to go on in the browser."""
    code, browser = _set_up(args, es)
    return command_serve(argparse.Namespace()) if browser else code


def _end_as_with_ctrl_c():
    """`kill`, systemd and `docker stop` send SIGTERM: Python then ends at once, and what is done at the end (the engines
    stopped, the database closed) is not. It becomes Ctrl+C."""

    def end(_number, _frame):
        raise KeyboardInterrupt

    if threading.current_thread() is threading.main_thread():
        # On Windows the console stops the server it started with Ctrl+Break, the one signal a program apart can receive.
        signal.signal(signal.SIGBREAK if os.name == "nt" else signal.SIGTERM, end)


def start_child(sans_navigateur):
    """Run `lutin serve --no-supervisor` in a separate process and return its exit code.

    When we have to stop, the child process stops with us.
    """
    command = [sys.executable, "-m", "lutin", "serve", "--no-supervisor"] + (
        ["--no-browser"] if sans_navigateur else []
    )
    child = subprocess.Popen(command, env=dict(os.environ, LUTIN_SUPERVISE="1"))
    try:
        return child.wait()
    except KeyboardInterrupt:
        child.terminate()
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            child.kill()
        return 130
    finally:
        if child.poll() is None:
            child.kill()


def command_tray(args):
    """`lutin zone`: Lutin in the notification area, without a console window."""
    from .. import tray

    folders, cfg = context()
    return tray.command(folders, cfg, opener=not getattr(args, "no_browser", False))


def command_serve(args):
    """`lutin serve` (and bare `lutin`): the guided setup on first use, then the server under its supervisor."""
    from .. import startup

    folders, cfg = context()
    if not cfg["installe"] and not (sys.stdin is not None and sys.stdin.isatty()):
        # A service, a script, a shortcut without a window: nobody would see the questions, and an input left open would wait
        # for ever. The usual folders, this machine only, nothing downloaded: the page asks the rest.
        setup_wizard.keep_defaults(cfg, folders)
        print(_t("Première fois, sans terminal : la suite de l'installation se fait dans le navigateur."))
        folders, cfg = context()
    if not cfg["installe"]:
        code, _browser = _set_up(argparse.Namespace(**dict.fromkeys(SETUP_OPTIONS), oui=False))
        if code:
            return code
        folders, cfg = context()
    _end_as_with_ctrl_c()
    no_browser = getattr(args, "sans_navigateur", False)
    if getattr(args, "migrer", False):
        os.environ["LUTIN_MIGRER"] = "1"  # read once by the server's start (startup.start_server), child included
    if getattr(args, "sans_superviseur", False):
        startup.start_server(cfg, folders, ouvrir_navigateur=not no_browser)
        return 0
    # The browser opens at the first start only, not at every restart.
    return supervise(lambda first_time: start_child(no_browser or not first_time))


def command_open(args):
    """Bare `lutin`: in a terminal, the console (a screen to talk to Lutin, with its server behind and the page in the
    browser when there is one); a Lutin that already runs is joined, not started twice. Anywhere else (a service, a script,
    a pipe) `lutin serve`, as before."""
    from ..console import keys

    if not keys.is_terminal() or os.environ.get("TERM") == "dumb":
        return command_serve(args)
    return open_console(browser=setup_wizard.has_a_screen())


def open_console(browser):
    """The console, on the Lutin that runs or on one started for it (`browser`: the page opens too)."""
    from .. import client
    from ..console import app

    folders, cfg = context()
    if not cfg["installe"]:
        app.headline()
        code, chosen = _set_up(argparse.Namespace(**dict.fromkeys(SETUP_OPTIONS), oui=False))
        if code:
            return code
        browser = browser or chosen
        folders, cfg = context()
    local = client.LocalClient(folders["donnees"])
    return app.start(local, folders, own_server=not local.is_available(), browser=browser)


def command_autostart(args):
    """`lutin autostart`: start Lutin when the session opens (install, remove or show the state)."""
    from .. import power

    try:
        state = (
            power.install_startup()
            if args.action == "installer"
            else power.remove_startup()
            if args.action == "retirer"
            else power.startup_state()
        )
    except ValueError as err:
        print("✘ " + str(err), file=sys.stderr)
        return 1
    print(_t("Démarrage automatique : ") + (_t("activé") if state["installe"] else _t("désactivé")))
    print(state["limites"])
    return 0
