"""The width of the panels of the interface, kept for each device (3.0 C.4, ADR 0052).

The server keeps them, not the browser: a private window, another browser of the same computer or a cleared history finds
its panels as they were. This computer is one device whatever the browser; a paired phone or computer has its own. Nothing
else is kept here, and a file that cannot be read gives the usual widths."""

import hashlib
import json
import threading
from pathlib import Path

from .config import replace_retrying
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

FILE = "panneaux.json"
HERE = "here"
# panel -> (narrowest, widest), in CSS pixels
PANELS = {
    "list": (200, 480),
    "map": (280, 760),
    "side": (320, 1100),
    "creation": (360, 1600),
    "compare": (480, 2000),
    "projects": (200, 480),
}
DEVICES_MAX = 50
_lock = threading.Lock()


def device_of(handler):
    """What names the device of this request: this computer, a paired device (never its session itself), or a person a
    proxy announced."""
    from . import security

    if handler._on_this_machine():
        return HERE
    session = security.cookie_session(handler.headers.get("Cookie"))
    who = session or security.access_decision(_m.SECURITY, _m.DEVICES, handler.client_address[0], handler.headers)[1]
    return hashlib.sha256(("panels:" + str(who)).encode()).hexdigest()[:16]


def _read():
    try:
        found = json.loads((Path(_m.DATA) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}


def _valid(name, width):
    low, high = PANELS[name]
    return isinstance(width, int) and not isinstance(width, bool) and low <= width <= high


def of_device(device):
    """{panel: width} of this device: only what the person changed."""
    with _lock:  # Windows refuses to replace a file while it is read, and to read it while it is replaced
        kept = _read().get(device, {})
    return {name: width for name, width in kept.items() if name in PANELS and _valid(name, width)}


def change(device, widths):
    """Keep these widths (None: the usual one again). ValueError on an unknown panel or a width out of its bounds."""
    for name, width in widths.items():
        if name not in PANELS or (width is not None and not _valid(name, width)):
            raise ValueError(name)
    with _lock:
        kept = _read()
        mine = {k: v for k, v in {**kept.pop(device, {}), **widths}.items() if v is not None}
        kept = dict(
            list(kept.items())[-(DEVICES_MAX - 1) :]
        )  # the devices that changed theirs the longest ago leave first
        if mine:
            kept[device] = mine
        target = Path(_m.DATA) / FILE
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".tmp")
        partial.write_text(json.dumps(kept), encoding="utf-8")
        replace_retrying(partial, target)
    return of_device(device)
