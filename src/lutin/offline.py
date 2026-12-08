"""Strict offline mode: no connection to the Internet at all, only to this machine and the services the user configured.

Allowed: the local address (127.0.0.1, localhost), the Ollama address (OLLAMA_URL), and those of the declared
extensions (LUTIN_OUTIL_URL, COMFY_URL).
Blocked: web search and reading, online catalogue, Ollama registry digests, model downloads, Lutin update.

The mode is read from config.json (key `hors_ligne`), or forced by the variable LUTIN_HORS_LIGNE=1 (container, isolated
machine). Every point that goes out to the Internet calls `guard(url)` or `require_online(action)`. The single net
(`install_net`, put in place by `lutin.cli.main`) also refuses a connection to a public address from a caller that
forgot `guard`. The test `test_offline.py` watches the real connections.
"""

import ipaddress
import json
import os
import socket
import sys
import threading
from pathlib import Path
from urllib.parse import urlparse
from .i18n import t as _t
from . import app_context as _context

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
_cache = {"chemin": "", "mtime": None, "taille": None, "valeur": False}
_lock = threading.Lock()


class OfflineError(OSError):
    """An action that needs the Internet was refused because strict offline mode is active."""


def _truthy(value):
    return str(value).strip().lower() in ("1", "true", "oui", "yes", "on")


def is_active(chemin_config=None):
    """True if strict offline mode is active. Rereads config.json only when it has changed."""
    if _truthy(os.environ.get("LUTIN_HORS_LIGNE", "")):
        return True
    config_path = str(chemin_config or os.environ.get("LUTIN_CONFIG") or "")
    if not config_path:
        return False
    try:
        stat = Path(config_path).stat()
    except OSError:
        return False
    # Keyed on the time and the size: a rewrite within the same clock tick still changes the size most of the time.
    mtime, size = stat.st_mtime_ns, stat.st_size
    with _lock:
        if _cache["chemin"] == config_path and _cache["mtime"] == mtime and _cache["taille"] == size:
            return _cache["valeur"]
        try:
            active = bool(json.loads(Path(config_path).read_text(encoding="utf-8")).get("hors_ligne"))
        except (OSError, ValueError, AttributeError):
            active = False
        _cache.update(chemin=config_path, mtime=mtime, taille=size, valeur=active)
        return active


def set_mode(value, chemin_config=None):
    """Turn the mode on or off (written to config.json). Returns the new state."""
    config_path = Path(str(chemin_config or os.environ.get("LUTIN_CONFIG") or ""))
    if not str(config_path) or str(config_path) == ".":
        raise ValueError(_t("Pas de fichier de configuration."))
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            cfg = {}
    except (OSError, ValueError):
        cfg = {}
    cfg["hors_ligne"] = bool(value)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = config_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(config_path)
    with _lock:
        _cache["mtime"] = None
    return bool(value)


def allowed_hosts(env=None):
    """The machines Lutin may talk to even in strict mode."""
    env = os.environ if env is None else env
    hosts = set(LOCAL_HOSTS)
    for key in ("OLLAMA_URL", "LUTIN_OUTIL_URL", "COMFY_URL"):
        hostname = urlparse(env.get(key, "")).hostname
        if hostname:
            hosts.add(hostname.lower())
    return hosts


def guard(url, chemin_config=None):
    """Call before any outgoing connection. Does nothing outside strict mode; otherwise refuses any host not allowed."""
    if not is_active(chemin_config):
        return
    host = (urlparse(url).hostname or "").lower()
    if host not in allowed_hosts():
        raise OfflineError(
            _t(
                "Mode hors ligne strict : la connexion vers {} est refusée. Désactive-le pour utiliser Internet (lutin offline off)."
            ).format(host or _t("cette adresse"))
        )


def require_online(action, chemin_config=None):
    """For actions that go through another program (Ollama downloads its models itself).

    The address cannot be checked, so the action is refused.
    """
    if is_active(chemin_config):
        raise OfflineError(
            _t("Mode hors ligne strict : impossible de {}. Désactive-le pour continuer (lutin offline off).").format(
                action
            )
        )


# ------------------------------------------------------------------------------------------------ the single net
# `guard(url)` above depends on every caller remembering it (a forgotten one let the llama.cpp search reach Hugging
# Face). The net below does not: once installed (lutin.cli.main, so every command and the server), Python itself calls
# it before any socket of this process connects or sends, and in strict mode it refuses an address that is neither this
# machine nor the local network. The callers keep `guard`: its message says what was refused before anything is tried,
# the net is what holds when one forgets.
#
# Shared address space: Tailscale and carrier NAT, a network the user set up, not the internet.
_SHARED = ipaddress.ip_network("100.64.0.0/10")
_NET = {"installed": False}


def _ip_allowed(text):
    try:
        ip = ipaddress.ip_address(str(text).split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private or ip.is_link_local or (ip.version == 4 and ip in _SHARED)


def address_allowed(host):
    """True for this machine, the local network and the hosts allowed by name (`allowed_hosts`).

    The local network means private, link-local and shared addresses, and IPv6 unique local.
    A name is resolved here and allowed only when every address it gives is.
    """
    host = str(host or "").strip("[]").lower()
    if not host or host in allowed_hosts() or _ip_allowed(host):
        return bool(host)
    try:
        ipaddress.ip_address(host.split("%")[0])
        return False  # a public address
    except ValueError:
        pass
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    return bool(found) and all(_ip_allowed(address) for address in found)


def _audit(event, args):
    if event not in ("socket.connect", "socket.sendto"):
        return
    address = args[1] if len(args) > 1 else None
    if not isinstance(address, tuple) or not address or not is_active():
        return  # a Unix socket (a path), or the mode is off
    if not address_allowed(address[0]):
        raise OfflineError(
            _t(
                "Mode hors ligne strict : la connexion vers {} est refusée. Désactive-le pour utiliser Internet (lutin offline off)."
            ).format(address[0])
        )


def install_net():
    """Put the net in place for this process (once: an audit hook cannot be removed).

    It costs one comparison per audited event while the mode is off.
    """
    if not _NET["installed"]:
        sys.addaudithook(_audit)
        _NET["installed"] = True


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _NET, _cache, initial=True)
