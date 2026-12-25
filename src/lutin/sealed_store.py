"""The encrypted store of secrets (ADR 0061): `sealed_secrets.json` in the data folder.

Each value is sealed with AES-256-GCM under the store's key, a random nonce, and the store's and the value's own names:
a box copied to another place does not open. The key is drawn once and held by the system (DPAPI on Windows, the login
keychain on macOS, the Secret Service of a Linux desktop), by a password (scrypt), or, where none of them exists, by a
file beside the store that only its owner reads, and `protected` is then False.

This module is the only one that imports `cryptography` (ADR 0053, rule 8). It knows nothing of the files that held the
secrets in 2.2: that is `secret_files`.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import app_context as _context
from .i18n import t as _t

FILE = "sealed_secrets.json"
VERSION = 1
PASSWORD, DPAPI, KEYCHAIN, SECRET_SERVICE, KEY_IN_A_FILE = "password", "dpapi", "keychain", "secret_service", "file"
SCRYPT = {"n": 2**17, "r": 8, "p": 1}
MIN_PASSWORD = 8
SERVICE = "Lutin secrets"
_ENTROPY = b"lutin sealed store"
_CHECK = b"lutin"
ASK_AGAIN_S = 60  # a keyring that refused is not asked at every read
LOCK = threading.RLock()
_keys: dict[str, bytes] = {}  # store id -> its key, for this process
_refused: dict[str, float] = {}
_parsed: dict[str, tuple] = {}  # path -> (signature of the file, what it holds)
_context.register(__name__, _keys, _refused, _parsed)


class SealedError(ValueError):
    """The store cannot do what is asked; the text is for the person."""


class Locked(SealedError):
    """The key is not here: a password to type, or another account."""


def _aead():
    """`AESGCM`, or None when `cryptography` is not installed (a source checkout, a broken installation)."""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        return None
    return AESGCM


def available() -> bool:
    return _aead() is not None


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _seal(key: bytes, data: bytes, label: str) -> str:
    nonce = os.urandom(12)
    return _b64(nonce + _aead()(key).encrypt(nonce, data, label.encode("utf-8")))


def _open(key: bytes, box: str, label: str) -> bytes | None:
    from cryptography.exceptions import InvalidTag

    try:
        raw = base64.b64decode(box, validate=True)
        return _aead()(key).decrypt(raw[:12], raw[12:], label.encode("utf-8"))
    except (InvalidTag, ValueError, TypeError):
        return None


def write_private(path: Path, data: bytes) -> None:
    """Write a file only its owner reads, on the disk before it takes the place of the old one."""
    from . import storage

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        # created readable by its owner only, before a byte is written
        descriptor = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        storage.replace_file(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------------------------------- who holds the key
def dpapi(data: bytes, protect: bool, entropy: bytes = _ENTROPY) -> bytes:
    """Seal or open `data` for the current Windows account. OSError when Windows refuses."""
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
    entropy_in, keep_entropy = blob(entropy)
    data_out = Blob()
    ui_forbidden = 0x1
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = call(ctypes.byref(data_in), None, ctypes.byref(entropy_in), None, None, ui_forbidden, ctypes.byref(data_out))
    del keep_in, keep_entropy
    if not ok:
        raise OSError(ctypes.get_last_error(), "DPAPI")
    try:
        return ctypes.string_at(data_out.pbData, data_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(data_out.pbData, ctypes.c_void_p))


def _ask(argv, typed="", launcher=subprocess.run):
    """What a program of the system answers, None when it fails. A key is only ever typed on its input, never put on its
    command line, which the other programs of the machine can read."""
    try:
        done = launcher(argv, input=typed, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _keyring(kind: str, action: str, ident: str, key: str = ""):
    """The key kept by the system's keyring: `action` is keep, read or forget."""
    if kind == KEYCHAIN:
        if action == "read":
            return _ask(["/usr/bin/security", "find-generic-password", "-a", ident, "-s", SERVICE, "-w"])
        if action == "forget":
            return _ask(["/usr/bin/security", "delete-generic-password", "-a", ident, "-s", SERVICE])
        return _ask(["/usr/bin/security", "-i"], f'add-generic-password -U -a {ident} -s "{SERVICE}" -w {key}\n')
    place = ["application", "lutin", "store", ident]
    if action == "read":
        return _ask(["secret-tool", "lookup", *place])
    if action == "forget":
        return _ask(["secret-tool", "clear", *place])
    return _ask(["secret-tool", "store", "--label", SERVICE, *place], key)


def system_kinds() -> list[str]:
    """The holders to try on this system, the best first. The tests never touch the keyring of who runs them."""
    kinds = []
    if os.name == "nt":
        kinds.append(DPAPI)
    elif not os.environ.get("LUTIN_TESTS"):
        if sys.platform == "darwin":
            kinds.append(KEYCHAIN)
        elif os.environ.get("DBUS_SESSION_BUS_ADDRESS") and shutil.which("secret-tool"):
            kinds.append(SECRET_SERVICE)
    return [*kinds, KEY_IN_A_FILE]


def given_password() -> str:
    """The password given at start: `LUTIN_SECRETS_PASSWORD`, or the file named by `LUTIN_SECRETS_PASSWORD_FILE` (a
    Docker secret). '' for none."""
    value = os.environ.get("LUTIN_SECRETS_PASSWORD") or ""
    path = os.environ.get("LUTIN_SECRETS_PASSWORD_FILE") or ""
    if not value and path:
        try:
            value = Path(path).read_text(encoding="utf-8").strip("\r\n")
        except (OSError, ValueError):
            value = ""
    return value


def _from_password(password: str, holder: dict) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    cost = {name: int(holder[name]) for name in SCRYPT}
    if cost["n"] > 2**20 or cost["r"] > 32 or cost["p"] > 16:
        raise SealedError(_t("Le coffre des secrets est abîmé."))  # a changed file must not take all the memory
    return Scrypt(salt=base64.b64decode(holder["salt"]), length=32, **cost).derive(password.encode("utf-8"))


# --------------------------------------------------------------------------------------------------------------- store
class Store:
    """The store of one data folder."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.path = self.folder / FILE

    # -- file
    def _read(self) -> dict | None:
        """What the file holds, None when there is none. SealedError when it is damaged: it is never written over."""
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise SealedError(_t("Le coffre des secrets ne se lit pas ({}).").format(error)) from None
        signature = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        known = _parsed.get(str(self.path))
        if known and known[0] == signature:
            return known[1]
        for attempt in range(50):
            try:
                data = json.loads(self.path.read_bytes().decode("utf-8"))
                break
            except PermissionError:  # being replaced (Windows)
                if attempt == 49:
                    raise SealedError(_t("Le coffre des secrets est tenu par un autre programme. Réessaie.")) from None
                time.sleep(0.01)
            except (OSError, ValueError):
                raise SealedError(_t("Le coffre des secrets est abîmé.")) from None
        good = (
            isinstance(data, dict)
            and data.get("version") == VERSION
            and re.fullmatch(r"[0-9a-f]{32}", str(data.get("id")))
            and isinstance(data.get("key"), dict)
            and isinstance(data.get("entries"), dict)
        )
        if not good:
            raise SealedError(_t("Le coffre des secrets est abîmé."))
        _parsed[str(self.path)] = (signature, data)
        return data

    def _write(self, data: dict) -> None:
        write_private(self.path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
        _parsed.pop(str(self.path), None)

    # -- key
    def key_file(self, ident: str) -> Path:
        """Where the key lies when nothing better holds it: one file per store, so an old store set aside still opens."""
        return self.folder / f"sealed_secrets.{ident[:8]}.key"

    def _held_key(self, data: dict) -> bytes | None:
        """The key as its holder gives it, None when it does not."""
        ident, holder = data["id"], data["key"]
        kind = holder.get("kind")
        try:
            if kind == DPAPI:
                return dpapi(base64.b64decode(holder["sealed"]), False) if os.name == "nt" else None
            if kind == KEY_IN_A_FILE:
                return bytes.fromhex(self.key_file(ident).read_text(encoding="ascii").strip())
            if kind in (KEYCHAIN, SECRET_SERVICE):
                return bytes.fromhex(_keyring(kind, "read", ident) or "")
            if kind == PASSWORD and given_password():
                return _open(_from_password(given_password(), holder), holder["sealed"], ident + "/key")
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def _key(self, data: dict) -> bytes | None:
        """The key of the store, checked; None when it is not here."""
        ident = data["id"]
        if ident in _keys:
            return _keys[ident]
        if not available() or time.monotonic() - _refused.get(ident, -ASK_AGAIN_S) < ASK_AGAIN_S:
            return None
        key = self._held_key(data)
        if key is None or len(key) != 32 or _open(key, data.get("check", ""), ident + "/check") != _CHECK:
            _refused[ident] = time.monotonic()
            return None
        _keys[ident] = key
        return key

    def _needed_key(self, data: dict) -> bytes:
        key = self._key(data)
        if key is None:
            raise Locked(self.explain())
        return key

    def _hold(self, ident: str, key: bytes, kind: str, password: str = "") -> dict | None:
        """Give the key to a holder and read it back; None when this holder does not keep it."""
        if kind == PASSWORD:
            holder = {"kind": PASSWORD, "salt": _b64(os.urandom(16)), **SCRYPT}
            return {**holder, "sealed": _seal(_from_password(password, holder), key, ident + "/key")}
        try:
            if kind == DPAPI:
                holder = {"kind": DPAPI, "sealed": _b64(dpapi(key, True))}
            elif kind == KEY_IN_A_FILE:
                write_private(self.key_file(ident), key.hex().encode("ascii"))
                holder = {"kind": KEY_IN_A_FILE}
            else:
                _keyring(kind, "keep", ident, key.hex())
                holder = {"kind": kind}
        except OSError:
            return None
        return holder if self._held_key({"id": ident, "key": holder}) == key else None

    def _hold_with_the_system(self, ident: str, key: bytes) -> dict:
        for kind in system_kinds():
            holder = self._hold(ident, key, kind)
            if holder:
                return holder
        raise SealedError(_t("La clé du coffre des secrets n'a pas pu être gardée."))

    def _release(self, ident: str, kind: str) -> None:
        """The holder that no longer serves forgets the key."""
        if kind == KEY_IN_A_FILE:
            from . import storage

            try:
                storage.delete_file(self.key_file(ident))
            except FileNotFoundError:
                pass
        elif kind in (KEYCHAIN, SECRET_SERVICE):
            _keyring(kind, "forget", ident)

    # -- state
    def state(self) -> str:
        """`absent`, `ready`, `locked` (a password to type), `unreadable` (the key stayed on another account or
        machine), `damaged`, `unavailable` (`cryptography` is missing)."""
        with LOCK:
            try:
                data = self._read()
            except SealedError:
                return "damaged"
            if not available():
                return "unavailable"
            if data is None:
                return "absent"
            if self._key(data) is not None:
                return "ready"
            return "locked" if data["key"].get("kind") == PASSWORD else "unreadable"

    def explain(self) -> str:
        """Why the store does not open, for the person."""
        return {
            "locked": _t("Le coffre des secrets est verrouillé : tape son mot de passe dans Réglages › Sécurité."),
            "unreadable": _t(
                "Le coffre des secrets ne s'ouvre pas ici : sa clé est restée sur un autre compte ou une autre machine. Réglages › Sécurité permet d'en ouvrir un nouveau."
            ),
            "damaged": _t("Le coffre des secrets est abîmé."),
            "unavailable": _t("Le module de chiffrement (cryptography) n'est pas installé : relance l'installation."),
        }.get(self.state(), "")

    def view(self) -> dict:
        """What the screen shows: `{state, kind, protected, in_use}`. Never a value."""
        with LOCK:
            state = self.state()
            data = self._read() if state != "damaged" else None
            next_kind = PASSWORD if given_password() else system_kinds()[0]
            kind = data["key"].get("kind", "") if data else next_kind
            protected = kind != KEY_IN_A_FILE and state != "unavailable"
            return {"state": state, "kind": kind, "protected": protected, "in_use": bool(data and data.get("adopted"))}

    def in_use(self) -> bool:
        """The files of the data folder keep names and this store the values. A damaged store counts: nothing falls
        back to writing in clear."""
        try:
            data = self._read()
        except SealedError:
            return True
        return bool(data and data.get("adopted"))

    # -- use
    def create(self, in_use=True) -> None:
        """Open a new store. Nothing when there is one."""
        with LOCK:
            if self._read() is not None:
                return
            if not available():
                raise SealedError(self.explain())
            ident, key = secrets.token_hex(16), os.urandom(32)
            password = given_password()
            holder = self._hold(ident, key, PASSWORD, password) if password else self._hold_with_the_system(ident, key)
            data = {"version": VERSION, "id": ident, "adopted": bool(in_use), "key": holder}
            self._write({**data, "check": _seal(key, _CHECK, ident + "/check"), "entries": {}})
            _keys[ident] = key

    def adopt(self) -> None:
        with LOCK:
            self._write({**self._read(), "adopted": True})

    def names(self, prefix="") -> list[str]:
        try:
            data = self._read()
        except SealedError:
            return []
        return sorted(name for name in (data or {}).get("entries", {}) if name.startswith(prefix))

    def updated(self, name) -> float:
        try:
            return float(((self._read() or {}).get("entries", {}).get(name) or {}).get("updated") or 0)
        except (SealedError, TypeError, ValueError):
            return 0.0

    def value(self, name) -> str | None:
        """The value, None when there is none or it cannot be opened here."""
        with LOCK:
            try:
                data = self._read()
            except SealedError:
                return None
            entry = (data or {}).get("entries", {}).get(name)
            key = self._key(data) if isinstance(entry, dict) else None
            raw = _open(key, entry.get("box", ""), f"{data['id']}/value/{name}") if key else None
        return raw.decode("utf-8") if raw is not None else None

    def change(self, put=None, remove=()) -> None:
        """Seal the values of `put` and forget the names of `remove`, in one write. Locked when a value cannot be
        sealed."""
        put, remove = dict(put or {}), set(remove)
        with LOCK:
            data = self._read()
            if data is None:
                raise SealedError(_t("Le coffre des secrets n'existe pas encore."))
            entries = {name: entry for name, entry in data["entries"].items() if name not in remove}
            if put:
                key, now = self._needed_key(data), time.time()
                for name, value in put.items():
                    box = _seal(key, value.encode("utf-8"), f"{data['id']}/value/{name}")
                    entries[name] = {"box": box, "updated": now}
            if entries != data["entries"]:
                self._write({**data, "entries": entries})

    def seal_file(self, content: bytes) -> bytes:
        """`content` sealed with this store's key, with what is needed to find that key again."""
        with LOCK:
            data = self._read()
            box = _seal(self._needed_key(data), content, data["id"] + "/file")
            head = {name: data[name] for name in ("version", "id", "key", "check")}
            return json.dumps({"lutin_sealed_file": 1, "store": head, "box": box}).encode("utf-8")

    def open_file(self, content: bytes) -> bytes:
        """The content sealed by `seal_file`, as long as the holder of the key still has it."""
        try:
            sealed = json.loads(content.decode("utf-8"))
            store, box = sealed["store"], sealed["box"]
            current = self._read() if self.path.exists() else None
            # the same store may be held another way since (a password set later)
            key = self._key(current if current and current["id"] == store["id"] else store)
        except (ValueError, KeyError, TypeError):
            raise SealedError(_t("Ce fichier n'est pas une sauvegarde du coffre des secrets.")) from None
        opened = _open(key, box, store["id"] + "/file") if key else None
        if opened is None:
            raise Locked(_t("Cette sauvegarde ne s'ouvre pas ici : sa clé n'est pas sur ce compte."))
        return opened

    # -- password
    def unlock(self, password: str) -> bool:
        """Open a store kept by a password, until Lutin stops. False for a wrong password."""
        with LOCK:
            data = self._read()
            if data is None or data["key"].get("kind") != PASSWORD or not available():
                return False
            try:
                opened = _open(_from_password(password, data["key"]), data["key"]["sealed"], data["id"] + "/key")
            except (KeyError, TypeError):
                raise SealedError(_t("Le coffre des secrets est abîmé.")) from None
            if opened is None or _open(opened, data.get("check", ""), data["id"] + "/check") != _CHECK:
                return False
            _keys[data["id"]] = opened
            return True

    def set_password(self, password: str) -> None:
        """Keep the key with this password, or with the system again for ''. The values are not sealed again."""
        if password and len(password) < MIN_PASSWORD:
            raise SealedError(_t("Le mot de passe du coffre fait {} caractères au moins.").format(MIN_PASSWORD))
        with LOCK:
            self.create()
            data = self._read()
            key, ident, old = self._needed_key(data), data["id"], data["key"].get("kind")
            holder = self._hold(ident, key, PASSWORD, password) if password else self._hold_with_the_system(ident, key)
            self._write({**data, "key": holder})
            if holder["kind"] != old:
                self._release(ident, old)

    def lock(self) -> None:
        """Forget the key held by this process (a password is asked again)."""
        with LOCK:
            _keys.clear()
            _refused.clear()

    def set_aside(self, why="old") -> Path | None:
        """Rename the store, so a new one can be opened: nothing is deleted."""
        with LOCK:
            if not self.path.exists():
                return None
            target = self.path.with_name(f"{FILE}.{why}-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}")
            os.replace(self.path, target)
            _parsed.pop(str(self.path), None)
            return target


def at_start(store: Store) -> str:
    """At start: a password given by the environment takes over a store kept another way. Returns what the log says."""
    if not store.path.exists():
        return ""
    state = store.state()
    if state != "ready":
        return store.explain()
    if given_password() and store.view()["kind"] != PASSWORD:
        try:
            store.set_password(given_password())
        except SealedError as error:
            return str(error)
    return ""
