"""Serving Lutin: open the port, also listen on 127.0.0.1, write the console file, the sign-in page, and `main`, which
starts the background work and then serves.

Re-exported by `core` under the same names. Every shared name (port, security, folders, handler…) is read from `core`
at call time: the launcher and the tests set or patch them there.
"""

import importlib.util
import json
import os
import socket
import sys
import threading
import time
from http.server import ThreadingHTTPServer

from . import access
from . import app_context as _context
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import security as _sec
from .i18n import t as _t


def local_ip():
    """IP address on the local network (to open the assistant from a phone or tablet)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # No data is sent: this only tells which interface would be used.
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


LOCAL_ADDRESSES = ("127.0.0.1", "localhost", "::1")


class Listening:
    """How Lutin takes its port, whatever server answers behind it.

    On Windows, the "reuse address" option (on by default in Python) allows TWO servers on the same port: a second
    Lutin started without error and connections went to one or the other. It is useless there (Windows does not block
    a port because of closed connections), so it is turned off. Elsewhere it stays on, to allow an immediate restart.
    """

    allow_reuse_address = os.name != "nt"
    # The first load of the page asks for a dozen files and calls at once. Python's queue of 5 made Windows refuse the rest
    # whenever the server was slow to accept (a small or busy machine): the page then missed a style sheet or a screen.
    # Waiting connections are cheap; refused ones break the page.
    request_queue_size = 128


class OldServer(Listening, ThreadingHTTPServer):
    """The server of 2.x: the way back while the ASGI server settles (ADR 0054, which says when it goes)."""


ASGI_PACKAGES = ("starlette", "uvicorn", "anyio", "h11", "click")


def server_class():
    """The server that answers: Starlette and uvicorn (`lutin.asgi`), or the one of 2.x.

    The old one when `LUTIN_OLD_SERVER=1` asks for it, and when a package of the new one is missing: Lutin then starts all
    the same, and says so (`main`). Both apply the same rights (`lutin.server.admission`).
    """
    if os.environ.get("LUTIN_OLD_SERVER", "").strip() == "1":
        return OldServer
    if any(importlib.util.find_spec(name) is None for name in ASGI_PACKAGES):
        return OldServer
    try:
        from .asgi.server import AsgiServer
    except ImportError as error:
        _m.log_event(f"Serveur ASGI inutilisable ({error!r}).")
        return OldServer
    return AsgiServer


class LutinServer(Listening):
    """The Lutin server, listening on `address`: an instance of what `server_class` chooses."""

    def __new__(cls, address, handler):
        return server_class()(address, handler)


def bind_port(host, essais=6, pause=0.5, sleeper=time.sleep):
    """Open the port; a few close attempts absorb a restart (the old Lutin is still shutting down).

    Raises OSError if the port stays taken: another Lutin is running.
    """
    for attempt in range(essais):
        try:
            return LutinServer((host, _m.PORT), _m.Handler)
        except OSError:
            if attempt == essais - 1:
                raise
            sleeper(pause)
    return None


def also_listen_locally(host):
    """Also open 127.0.0.1 when the server is bound to the local network address only.

    At the network level (or behind a remote proxy) the server binds to the local network address only: 127.0.0.1
    would no longer answer, so neither the tray icon nor `lutin pin` / `lutin chat` could reach the server of their own
    machine. So 127.0.0.1 is opened too (same port, same protection). Returns that second server, or None.
    """
    if host in LOCAL_ADDRESSES or host in ("0.0.0.0", "", "::"):
        return None
    try:
        local = LutinServer(("127.0.0.1", _m.PORT), _m.Handler)
    except OSError as error:
        _m.log_event(f"Impossible d'écouter aussi sur 127.0.0.1:{_m.PORT} : {error!r}")
        return None
    threading.Thread(target=local.serve_forever, daemon=True, name="ecoute-locale").start()
    return local


def write_console_file(host):
    """Address and token of the local console (lutin chat): a file only the user of this machine can read."""
    path = _m.DATA / "console.json"
    _m.write_atomic(
        path,
        json.dumps(
            {
                "adresse": "http://{}:{}".format("127.0.0.1" if host in ("0.0.0.0", "") else host, _m.PORT),
                "jeton": _m.CONSOLE_TOKEN,
                "pid": os.getpid(),
            }
        ),
    )
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def main():
    for d in (_m.DATA, _m.MEMORY):
        d.mkdir(parents=True, exist_ok=True)
    sys.excepthook = lambda kind, value, tb: (
        _m.log_event(f"Exception non gérée : {value!r}"),
        sys.__excepthook__(kind, value, tb),
    )
    threading.excepthook = lambda a: _m.log_event(
        "Exception dans un thread ({}) : {!r}".format(a.thread.name if a.thread else "?", a.exc_value)
    )
    # The port is taken BEFORE starting the watch, the missions, the scheduled tasks and the addons: a second Lutin
    # (the start-up task AND a manual launch, for example) stops here instead of running a second set of background
    # jobs and a second model server.
    problems = _m.SECURITY.valider()
    if problems:
        raise SystemExit(_t("Configuration de sécurité invalide : {}").format(" ; ".join(problems)))
    _m.IP_LAN = local_ip() if _m.SECURITY.niveau != _sec.LOCAL else ""
    host = _sec.address_listening(_m.SECURITY, _m.IP_LAN)
    try:
        server = bind_port(host)
    except OSError as error:
        _m.log_event(f"Impossible d'écouter sur {host}:{_m.PORT} : {error!r}")
        raise SystemExit(
            _t(
                "Le port {} est déjà pris, sans doute par un autre Lutin déjà lancé sur cette machine : celui-ci s'arrête. ({})"
            ).format(_m.PORT, error)
        ) from error
    _m.purge_backups()
    try:
        _m.purge_data()
    except OSError as error:
        _m.log_event(f"Purge impossible : {error!r}")
    _m.refresh_plan(force=True)
    threading.Thread(target=_m.watch_loop, daemon=True).start()
    from . import scheduled_tasks

    scheduled_tasks.start()
    # Document processing and long missions: always there, they do nothing while there is nothing to process.
    from . import background_jobs, mission

    background_jobs.start()
    mission.start()
    from . import task_tree

    task_tree.recover()  # a task of the tree that was running when Lutin stopped is paused with its reason (RUNTIME-007)
    from . import followed_jobs

    followed_jobs.recover()  # followed jobs an earlier Lutin left: lost, or re-attached when verifiably the same process (X-3)
    from . import goals

    goals.start()  # persistent goals (RUNTIME-014): cycles judged, recovered after a stop
    from . import heartbeats

    heartbeats.start()  # heartbeats (RUNTIME-021): none until a person enables one
    from . import team

    team.start_loop()  # team mode (RUNTIME-016, ADR 0028): only when its switch is on; a run in progress is recovered
    from . import addons

    addons.start_active()
    _m.log_event(f"Démarrage de Lutin (version {_m.VERSION}, dossier de travail {_context.root()}).")
    if isinstance(server, OldServer):
        _m.log_event("Serveur de la version 2 (LUTIN_OLD_SERVER, ou un paquet du nouveau serveur qui manque).")
    local_loop = also_listen_locally(host)
    is_local = local_loop is not None or host in LOCAL_ADDRESSES
    # The console of this machine (lutin pin, lutin chat, the icon) always goes through 127.0.0.1.
    write_console_file("127.0.0.1" if is_local else host)
    address = "http://{}:{}".format("127.0.0.1" if is_local or host in ("0.0.0.0", "") else host, _m.PORT)
    print(_t("Lutin        : {}   (niveau de sécurité : {})").format(address, _m.SECURITY.niveau))
    pin = ""
    if _m.SECURITY.niveau == _sec.RESEAU:
        # In a container nobody sits in front of Lutin: whoever reads its log owns it, and the first device is theirs. It may write;
        # the next ones read, as everywhere (SECURITY-017).
        first = access.in_docker() and not _m.DEVICES.one_writes()
        pin = _m.DEVICES.nouveau_pin(write=first)
        print(
            _t("Code PIN     : {}   (valable {} min ; pour appairer un appareil)").format(
                pin, _sec.DURATION_PIN_S // 60
            )
        )
        print(
            _t("               cet appareil pourra écrire : aucun autre ne le peut encore")
            if first
            else _t("               lecture seule ; « lutin pin --write » donne un code pour un appareil qui écrit")
        )
    if _m.SECURITY.niveau == _sec.PROXY:
        print(
            _t("Adresse publique : {}   (proxy de confiance : {})").format(
                _m.SECURITY.url_publique, ", ".join(_m.SECURITY.proxy_ips)
            )
        )
    print(_t("Journal      : {}").format(_m.DATA / "lutin.log"))
    try:
        from . import store as _store

        # Opened here: an unreadable database is set aside and reported at start-up, not at the first request.
        _store.connection()
        for _level, text in _store.notices():
            print("⚠ " + text)
            _m.log_event(text)
    # One more warning: never a start-up prevented.
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"Base des conversations : vérification au démarrage impossible ({error!r}).")
    print(_t("(dossier de travail : {})").format(_context.root()))
    if "--no-browser" not in sys.argv and not os.environ.get("LUTIN_SANS_NAVIGATEUR"):
        try:
            import webbrowser

            # At the network level, the browser of this machine pairs itself with this code.
            threading.Timer(1.0, lambda: webbrowser.open(address + ("/#pin=" + pin if pin else ""))).start()
        except Exception:  # noqa: BLE001
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
