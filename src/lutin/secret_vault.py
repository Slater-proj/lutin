"""The store of secrets (ADR 0046): named values a project's commands read as environment variables.

Kept in Lutin's data folder (`secret_vault.json`), never in a project's folder. On Windows each value is sealed with
DPAPI for the current Windows account (`CryptProtectData`, through ctypes: no dependency), so the file is useless on
another account or another machine. Elsewhere the value is written as is in a file only its owner reads (0600), and the
screen says it is not encrypted.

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
_ENTROPY = b"lutin secret vault"
LOCK = threading.Lock()


def path():
    return _m.DATA / FILE


def protection() -> str:
    """`dpapi` on Windows, `plain` elsewhere (a file only its owner reads)."""
    return DPAPI if os.name == "nt" else PLAIN


# ------------------------------------------------------------------------------------------------------------- DPAPI
def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(raw: bytes):
        buffer = ctypes.create_string_buffer(raw, len(raw))
        return Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    data_in, keep_in = blob(data)
    entropy, keep_entropy = blob(_ENTROPY)
    data_out = Blob()
    ui_forbidden = 0x1
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = call(ctypes.byref(data_in), None, ctypes.byref(entropy), None, None, ui_forbidden, ctypes.byref(data_out))
    del keep_in, keep_entropy
    if not ok:
        raise OSError(ctypes.get_last_error(), "DPAPI")
    try:
        return ctypes.string_at(data_out.pbData, data_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(data_out.pbData, ctypes.c_void_p))


def _seal(value: str) -> dict:
    if protection() == DPAPI:
        return {DPAPI: base64.b64encode(_dpapi(value.encode("utf-8"), True)).decode("ascii")}
    return {PLAIN: value}


def _open(entry: dict) -> str | None:
    """The value of an entry, None when it cannot be read here (sealed for another Windows account, damaged)."""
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
def _read() -> dict:
    try:
        data = json.loads(path().read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return {}
    secrets = data.get("secrets") if isinstance(data, dict) else None
    if not isinstance(secrets, dict):
        return {}
    return {name: entry for name, entry in secrets.items() if isinstance(entry, dict) and NAME.match(str(name))}


def _write(secrets: dict) -> None:
    from . import storage

    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    text = json.dumps({"version": VERSION, "secrets": secrets}, ensure_ascii=False, indent=1)
    # created readable by its owner only, before a byte is written (no moment where another account can read it)
    descriptor = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(text.encode("utf-8"))
    storage.replace_file(tmp, target)
    try:
        os.chmod(str(target), 0o600)
    except OSError:
        pass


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
        secrets[name] = dict(_seal(value), updated=time.time())
        _write(secrets)
    return {"name": name, "updated": secrets[name]["updated"]}


def delete(name) -> bool:
    """Forget a secret: True when it was there."""
    with LOCK:
        secrets = _read()
        if name not in secrets:
            return False
        del secrets[name]
        _write(secrets)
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
            "protection": DPAPI if DPAPI in entry else PLAIN,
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
