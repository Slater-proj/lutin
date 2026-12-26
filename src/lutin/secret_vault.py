"""The secrets of the projects (ADR 0046): named values a project's commands read as environment variables.

Kept in the encrypted store of the data folder (`sealed_store`, ADR 0061), never in a project's folder. The file of 2.2
(`secret_vault.json`) is read as long as the migration has not moved its values: there, each value is sealed with DPAPI
on Windows, and written as is elsewhere in a file only its owner reads.

A value is never shown again once saved: the listing gives the name, the date and, to the configurator, its last four
characters. The model knows the names only; a command run in a conversation of a project gets the secrets that project
lists, and their values are replaced in what the command writes before the model reads it. The backup and the project
export carry no value: a name still listed by a project but missing here is said, to be typed again.
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import time

from . import sealed_store, secret_files
from .core_proxy import lazy_core as _m  # core imports modules that import this one: see core_proxy
from .i18n import t as _t

FILE = "secret_vault.json"
VERSION = 1
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,59}$")
# names a command, a shell or Lutin itself reads: a secret must not replace them
RESERVED = frozenset(
    {
        "PATH",
        "PATHEXT",
        "HOME",
        "USERPROFILE",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "SHELL",
        "IFS",
        "BASH_ENV",
        "ENV",
        "PROMPT_COMMAND",
        "PS1",
        "PS4",
        "APPDATA",
        "LOCALAPPDATA",
        "NODE_OPTIONS",
    }
)
RESERVED_PREFIXES = ("LUTIN_", "LD_", "DYLD_", "PYTHON", "GIT_")
MIN_VALUE = 4  # a shorter value would be masked everywhere it appears by chance
MAX_VALUE = 8000
MAX_SECRETS = 100
DPAPI = "dpapi"
PLAIN = "plain"
STORED = "stored"  # an entry of the encrypted store: its name there
_ENTROPY = b"lutin secret vault"
LOCK = threading.Lock()


def path():
    return _m.DATA / FILE


def _store() -> sealed_store.Store:
    return sealed_store.Store(_m.DATA)


def protection() -> str:
    """What protects the values: the kind of the encrypted store (`sealed_store`), or, before the migration of a 2.2
    installation, `dpapi` on Windows and `plain` elsewhere (a file only its owner reads)."""
    if _store().in_use() or (not secret_files.old_secrets(_m.DATA) and sealed_store.available()):
        return _store().view()["kind"]
    return DPAPI if os.name == "nt" else PLAIN


# ------------------------------------------------------------------------------------------------------------- DPAPI
def _dpapi(data: bytes, protect: bool) -> bytes:
    return sealed_store.dpapi(data, protect, _ENTROPY)


def _seal(value: str) -> dict:
    if protection() == DPAPI:
        return {DPAPI: base64.b64encode(_dpapi(value.encode("utf-8"), True)).decode("ascii")}
    return {PLAIN: value}


def _open(entry: dict) -> str | None:
    """The value of an entry, None when it cannot be read here (a locked store, another account, damaged)."""
    if STORED in entry:
        return _store().value(entry[STORED])
    try:
        if DPAPI in entry:
            if os.name != "nt":
                return None
            return _dpapi(base64.b64decode(entry[DPAPI]), False).decode("utf-8")
        value = entry.get(PLAIN)
        return value if isinstance(value, str) else None
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------------------------------------------------- file
def _old() -> dict:
    """The entries of the 2.2 file, those the migration could not open included."""
    return {name: entry for name, entry in secret_files.vault_in_clear(_m.DATA).items() if NAME.match(str(name))}


def _write_old(secrets: dict) -> None:
    text = json.dumps({"version": VERSION, "secrets": secrets}, ensure_ascii=False, indent=1)
    sealed_store.write_private(path(), text.encode("utf-8"))


def _read() -> dict:
    store, prefix = _store(), secret_files.VAULT
    stored = {}
    if store.in_use():
        stored = {
            name[len(prefix) :]: {STORED: name, "updated": store.updated(name)}
            for name in store.names(prefix)
            if NAME.match(name[len(prefix) :])
        }
    return {**_old(), **stored}


# ------------------------------------------------------------------------------------------------------------- rules
def check_name(name) -> str:
    """The name as an environment variable, or ValueError."""
    if not isinstance(name, str) or not NAME.match(name):
        raise ValueError(
            _t(
                "Nom de secret refusé : une lettre ou « _ » d'abord, puis lettres, chiffres ou « _ » (60 au plus), comme GITHUB_TOKEN."
            )
        )
    upper = name.upper()
    if upper in RESERVED or upper.startswith(RESERVED_PREFIXES):
        raise ValueError(
            _t(
                "Nom de secret réservé : {} est une variable que lisent le système ou Lutin. Choisis-en un autre."
            ).format(name)
        )
    return name


def check_value(value) -> str:
    if not isinstance(value, str):
        raise ValueError(_t("La valeur d'un secret est un texte."))
    value = value.strip()
    if len(value) < MIN_VALUE or len(value) > MAX_VALUE:
        raise ValueError(_t("La valeur d'un secret fait de {} à {} caractères.").format(MIN_VALUE, MAX_VALUE))
    if "\x00" in value or "\n" in value or "\r" in value:
        raise ValueError(_t("La valeur d'un secret tient sur une ligne."))
    return value


# ------------------------------------------------------------------------------------------------------------- use
def put(name, value) -> dict:
    """Save (or replace) a secret. ValueError for a name or a value refused, or a store full."""
    name = check_name(name)
    value = check_value(value)
    with LOCK:
        secrets = _read()
        if name not in secrets and len(secrets) >= MAX_SECRETS:
            raise ValueError(_t("Déjà {} secrets : supprimes-en un d'abord.").format(MAX_SECRETS))
        old, updated = _old(), time.time()
        if secret_files.starts(_m.DATA):
            _store().change({secret_files.VAULT + name: value})
            if old.pop(name, None):
                _write_old(old)
        else:
            _write_old({**old, name: dict(_seal(value), updated=updated)})
    return {"name": name, "updated": updated}


def delete(name) -> bool:
    """Forget a secret: True when it was there."""
    with LOCK:
        old, store = _old(), _store()
        stored = secret_files.VAULT + str(name)
        if name not in _read():
            return False
        if stored in store.names(secret_files.VAULT):
            store.change(remove=[stored])
        if old.pop(name, None):
            _write_old(old)
    return True


def names() -> list[str]:
    return sorted(_read())


def listing(ends: bool = False) -> list[dict]:
    """[{name, updated, protection, readable[, end]}]: never a value. `ends`: the last four characters too (the
    configurator's view, to tell two keys apart)."""
    out = []
    for name, entry in sorted(_read().items()):
        value = _open(entry)
        item = {
            "name": name,
            "updated": entry.get("updated") or 0,
            "protection": protection() if STORED in entry else DPAPI if DPAPI in entry else PLAIN,
            "readable": value is not None,
        }
        if ends:
            item["end"] = value[-4:] if value else ""
        out.append(item)
    return out


def values(wanted) -> dict:
    """{name: value} for the names asked that are here and readable."""
    secrets = _read()
    out = {}
    for name in wanted:
        entry = secrets.get(name)
        value = _open(entry) if entry else None
        if value:
            out[name] = value
    return out


def for_project(project: str) -> dict:
    """{name: value} of the secrets a project lists that the store holds."""
    if not project:
        return {}
    from . import projects

    try:
        found = projects.get(project)
    except Exception:  # noqa: BLE001 - a store that cannot answer gives no secret
        return {}
    wanted = [name for name in (found or {}).get("secret_ids") or [] if NAME.match(name)]
    return values(wanted) if wanted else {}


def for_turn(ctx) -> dict:
    """{name: value} for a command of the turn: the secrets of its conversation's project."""
    from . import project_permissions

    return for_project(project_permissions.project_of(ctx))


def mask(text: str, secrets: dict) -> str:
    """`text` with each value replaced by `[secret: NAME]` (the longest first, so a value inside another is not left
    half shown)."""
    if not text or not secrets:
        return text
    for name, value in sorted(secrets.items(), key=lambda item: -len(item[1])):
        if value and len(value) >= MIN_VALUE:
            text = text.replace(value, f"[secret: {name}]")
    return text


def missing() -> list[dict]:
    """[{name, projects: [names]}]: the names projects list that the store lacks (after a restore, on another machine)."""
    from . import projects

    held = set(_read())
    wanted: dict[str, list[str]] = {}
    for project in projects.listing():
        for name in project.get("secret_ids") or []:
            if name not in held:
                wanted.setdefault(name, []).append(project["name"])
    return [{"name": name, "projects": sorted(users)} for name, users in sorted(wanted.items())]


def prompt_line(project: str) -> str:
    """What the model reads of a project's secrets: their names, as environment variables. '' for none."""
    if not project:
        return ""
    from . import projects

    try:
        found = projects.get(project)
    except Exception:  # noqa: BLE001
        return ""
    held = set(_read())
    usable = [name for name in (found or {}).get("secret_ids") or [] if name in held]
    if not usable:
        return ""
    return _t(
        "\nSecrets utilisables par tes commandes, en variables d'environnement : {}. Tu n'en connais que le nom : cite la variable dans la commande (%NOM% sous cmd, $env:NOM sous PowerShell, $NOM sous sh), n'écris jamais sa valeur ; dans la sortie, elle est remplacée par [secret: NOM].\n"
    ).format(", ".join(sorted(usable)))
