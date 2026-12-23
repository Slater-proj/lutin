"""What each project lets leave this machine (ADR 0048, decision D-3).

One entry per project, and one for what belongs to no project (`NO_PROJECT`: a quick chat, a health check, a measure).
Without an entry, a project keeps everything here: this machine and the paired machines, which count as local. A person
opens, project by project, the local network (another machine of the house that is not paired) and the Internet (an
engine that answers there). Nothing is inherited: allowing one project says nothing about another.

Kept in Lutin's data folder (`outbound_policy.json`), never in the project's: a cloned repository or the model cannot
open anything for itself. Only the configurator writes it, through the routes.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from . import locality, storage
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

FILE = "outbound_policy.json"
NO_PROJECT = ""  # the key of what belongs to no project
_LOCK = threading.Lock()
NOTHING_LEAVES = {"local_network": False, "internet": False, "hide_personal": True, "changed": 0}


def _path() -> Path:
    return _m.DATA / FILE


def _stored() -> dict:
    return storage.read_json(_path(), {})


def _clean(entry) -> dict:
    """An entry as it is used: only a real `true` opens something, so a damaged file opens nothing."""
    if not isinstance(entry, dict):
        return dict(NOTHING_LEAVES)
    changed = entry.get("changed")
    return {
        "local_network": entry.get("local_network") is True,
        "internet": entry.get("internet") is True,
        "hide_personal": entry.get("hide_personal") is not False,
        "changed": changed if isinstance(changed, int) and not isinstance(changed, bool) else 0,
    }


def get(project: str | None) -> dict:
    """`{local_network, internet, hide_personal, changed}` for a project id, or for NO_PROJECT. `None` (the caller cannot say which
    project the text comes from) opens nothing."""
    return dict(NOTHING_LEAVES) if project is None else _clean(_stored().get(project))


def put(project: str, *, local_network: bool, internet: bool, hide_personal: bool | None = None) -> dict:
    """Replace what a project lets leave. `hide_personal`: what goes to the Internet carries stand-ins for the personal
    data (`privacy_filter`); None keeps what was chosen. ValueError for a value that is not true or false."""
    if hide_personal is None:
        hide_personal = get(project)["hide_personal"]
    if not all(isinstance(value, bool) for value in (local_network, internet, hide_personal)):
        raise ValueError(_t("Champs attendus : local_network, internet (vrai ou faux)."))
    entry = {
        "local_network": local_network,
        "internet": internet,
        "hide_personal": hide_personal,
        "changed": int(time.time()),
    }
    with _LOCK:
        stored = _stored()
        stored[project] = entry
        storage.write_atomic(_path(), json.dumps(stored, ensure_ascii=False, indent=1))
    return _clean(entry)


def forget(project: str) -> None:
    """Drop the entry of a project that is removed: another one of the same name starts closed."""
    with _LOCK:
        stored = _stored()
        if stored.pop(project, None) is not None:
            storage.write_atomic(_path(), json.dumps(stored, ensure_ascii=False, indent=1))


def strictest(projects) -> str | None:
    """Among these projects, the one that lets the least leave: what holds for a text made of all of them."""
    projects = list(projects)
    return min(projects, key=lambda project: _openness(get(project))) if projects else NO_PROJECT


def _openness(policy) -> tuple:
    return policy["internet"] and policy["local_network"], policy["internet"], policy["local_network"]


def allows(project: str | None, place: str) -> bool:
    """May text of this project go to this place?"""
    if place in (locality.THIS_MACHINE, locality.PAIRED_MACHINE):
        return True
    policy = get(project)
    return policy["internet"] if place == locality.INTERNET else policy["local_network"]
