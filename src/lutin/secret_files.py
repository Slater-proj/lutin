"""The files of the data folder that hold secrets, and the store that keeps the values (ADR 0061).

Each module goes on reading and writing its own file. It passes what it read through `opened` (the marks become values)
and what it writes through `sealed` (the values go into the store, a mark stays). A mark is honoured only at its own
place: its name is computed from where it is, so no value typed by someone can point at another secret.

An installation that holds secrets of 2.2 in clear changes nothing until the person runs the migration
(`secret_migration`): `sealed` then gives back what it is given. A new one uses the store from its first secret.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path

from . import sealed_store

MARK = "lutin-secret:"
VAULT_FILE = "secret_vault.json"  # the secrets of the projects: read by `secret_vault`, which has a format of its own
VAULT = "vault/"


def _dicts(items):
    return [item for item in items if isinstance(item, dict)]


def _addons(data):
    for ident, values in data.items():
        if isinstance(values, dict):
            for key in values:
                yield values, key, f"addons/{ident}/{key}"


def _mcp(data):
    servers = data.get("serveurs")
    for ident, server in (servers if isinstance(servers, dict) else {}).items():
        for field, label in (("env", "env"), ("entetes", "header")):
            values = server.get(field) if isinstance(server, dict) else None
            for key in values if isinstance(values, dict) else ():
                yield values, key, f"mcp/{ident}/{label}/{key}"


def _github(data):
    if "jeton" in data:
        yield data, "jeton", "github/token"


def _web_search(data):
    for key in data:
        if key.endswith("_cle"):
            yield data, key, f"web_search/{key}"


def _engines(data):
    for ident, section in data.items():
        for key in ("cle", "cle_serveur"):
            if isinstance(section, dict) and key in section:
                yield section, key, f"engines/{ident}/{key}"


def _notifications(data):
    from .notifications import TYPES

    channels = data.get("canaux")
    for channel in _dicts(channels if isinstance(channels, list) else []):
        params = channel.get("params")
        for key, _label, _required in TYPES.get(channel.get("type"), ("", (), ()))[2]:
            if isinstance(params, dict) and key in params:
                yield params, key, f"notifications/{channel.get('id')}/{key}"


def _machines(data):
    for machine in _dicts(data):
        if "jeton" in machine:
            yield machine, "jeton", f"machines/{machine.get('id')}/token"


@dataclass(frozen=True)
class SecretFile:
    file: str  # in the data folder
    prefix: str  # of its names in the store
    places: object  # (what the file holds) -> each (container, key, name in the store) that may hold a secret
    shape: type = dict


ADDONS = SecretFile("addons/secrets.json", "addons/", _addons)
MCP = SecretFile("mcp.json", "mcp/", _mcp)
GITHUB = SecretFile("github.json", "github/", _github)
WEB_SEARCH = SecretFile("recherche.json", "web_search/", _web_search)
ENGINES = SecretFile("moteurs.json", "engines/", _engines)
NOTIFICATIONS = SecretFile("notifications.json", "notifications/", _notifications)
MACHINES = SecretFile("machines.json", "machines/", _machines, list)
FILES = (ADDONS, MCP, GITHUB, WEB_SEARCH, ENGINES, NOTIFICATIONS, MACHINES)


def store(folder) -> sealed_store.Store:
    return sealed_store.Store(folder)


def load(which: SecretFile, folder):
    """What the file holds, None when it is missing, damaged or of another shape."""
    try:
        data = json.loads((Path(folder) / which.file).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, which.shape) else None


def in_clear(which: SecretFile, data) -> dict:
    """{name: value} of the secrets still written in clear in `data`."""
    return {
        name: place[key]
        for place, key, name in which.places(data)
        if isinstance(place[key], str) and place[key] and place[key] != MARK + name
    }


def vault_in_clear(folder) -> dict:
    """The entries of the 2.2 store of secrets, by name."""
    try:
        data = json.loads((Path(folder) / VAULT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = data.get("secrets") if isinstance(data, dict) else None
    return (
        {name: entry for name, entry in entries.items() if isinstance(entry, dict)} if isinstance(entries, dict) else {}
    )


def old_secrets(folder) -> bool:
    """This data folder holds secrets written by 2.2, which only the migration moves."""
    if vault_in_clear(folder):
        return True
    return any((data := load(which, folder)) is not None and in_clear(which, data) for which in FILES)


def starts(folder) -> bool:
    """The store takes the values from now on: it does already, or this installation has no secret yet."""
    place = store(folder)
    if place.in_use():
        return True
    if not sealed_store.available() or place.path.exists() or old_secrets(folder):
        return False
    try:
        place.create()
    except sealed_store.SealedError:
        return False  # no holder keeps the key: as in 2.2
    return True


def opened(which: SecretFile, data, folder):
    """`data` with each mark replaced by its value, '' when the store does not open here."""
    place = None
    for container, key, name in which.places(data):
        if container[key] == MARK + name:
            place = place or store(folder)
            container[key] = place.value(name) or ""
    return data


def sealed(which: SecretFile, data, folder):
    """What to write in the file: a copy of `data` with a mark in place of each secret, whose value is in the store.

    A value that could not be opened reads as '': its mark is kept. SealedError when a new value cannot be sealed."""
    data = copy.deepcopy(data)
    place = store(folder)
    if (not in_clear(which, data) and not place.in_use()) or not starts(folder):
        return data
    put, kept = {}, set()
    for container, key, name in which.places(data):
        value = container[key]
        if not isinstance(value, str):
            continue
        if not value:
            if name not in place.names(which.prefix) or place.value(name) is not None:
                continue  # nothing there, or a value the person removed
        elif value != MARK + name and place.value(name) != value:
            put[name] = value
        kept.add(name)
        container[key] = MARK + name
    place.change(put, [name for name in place.names(which.prefix) if name not in kept])
    return data


def forget(which: SecretFile, folder) -> None:
    """The file is deleted: so are its values."""
    place = store(folder)
    names = place.names(which.prefix)
    if names:
        place.change(remove=names)
