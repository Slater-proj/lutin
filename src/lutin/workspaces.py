"""Several working folders: several projects, one active at a time, and each conversation keeps its own.

The list is in config.json (`emplacements.travaux`). `emplacements.travail` stays the main folder chosen at
installation.
Safety rules: a folder must exist, must not be the root of a disk, and must neither contain nor be inside Lutin's own
folders.
"""

import os
import re
import shutil
import threading
import unicodedata
from pathlib import Path
from .i18n import t as _t

# The id of the main folder. It is stored, so it keeps this value.
MAIN = "principal"


class WorkError(ValueError):
    """A working folder cannot be used, or an operation on the list is refused. The message is for the user."""


def _id_from(name, taken):
    """An id made from `name` (ASCII, dashes), made unique against the ids in `taken`."""
    base = (
        re.sub(
            r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
        ).strip("-")
        or "dossier"
    )
    ident, n = base, 2
    while ident in taken:
        ident, n = f"{base}-{n}", n + 1
    return ident


def entries(cfg):
    """[{id, nom, chemin}]: the main folder first (if it is set), then the others. Does not change cfg."""
    places = cfg.get("emplacements", {})
    out, paths_seen = [], set()
    main_path = (places.get("travail") or "").strip()
    if main_path:
        out.append({"id": MAIN, "nom": Path(main_path).name or main_path, "chemin": main_path})
        paths_seen.add(key(main_path))
    for entry in places.get("travaux", []):
        if (
            isinstance(entry, dict)
            and entry.get("chemin")
            and key(entry["chemin"]) not in paths_seen
            and entry.get("id") != MAIN
        ):
            out.append(
                {
                    "id": str(entry.get("id") or _id_from(entry.get("nom", ""), {x["id"] for x in out})),
                    "nom": str(entry.get("nom") or Path(entry["chemin"]).name),
                    "chemin": entry["chemin"],
                }
            )
            paths_seen.add(key(entry["chemin"]))
    return out


def holding(cfg, path):
    """The id of the working folder that holds `path` (the deepest one), or None."""
    found = []
    for entry in entries(cfg):
        try:
            root, wanted = Path(entry["chemin"]).resolve(), Path(path).resolve()
        except (OSError, ValueError, TypeError):
            continue
        if wanted == root or root in wanted.parents:
            found.append((len(root.parts), entry["id"]))
    return max(found)[1] if found else None


def key(path):
    """The comparison key of a path: absolute, resolved, in lower case."""
    try:
        return str(Path(path).expanduser().resolve()).lower()
    except OSError:
        return str(path).lower()


def active(cfg):
    """The active folder: the saved choice, else the first one. None if there is none."""
    all_entries = entries(cfg)
    wanted = cfg.get("emplacements", {}).get("travail_actif")
    return next((entry for entry in all_entries if entry["id"] == wanted), all_entries[0] if all_entries else None)


def by_id(cfg, ident):
    """The folder with this id, or None."""
    return next((entry for entry in entries(cfg) if entry["id"] == ident), None)


# A network share that is off can make Windows wait a minute: give up before that.
DISK_TIMEOUT_S = 10


def is_network(path):
    """True for a Windows network path: two backslashes (or two slashes), then the name of the server."""
    return str(path).startswith((chr(92) * 2, "//"))


def with_timeout(function, timeout=DISK_TIMEOUT_S):
    """(succeeded, result or exception). The function runs in a thread; with no answer after `timeout` seconds, give up.

    Returns (None, None) when it gave up.
    """
    result = []

    def work():
        try:
            result.append((True, function()))
        except Exception as error:  # noqa: BLE001
            result.append((False, error))

    thread = threading.Thread(target=work, daemon=True, name="acces-disque")
    thread.start()
    thread.join(timeout)
    return result[0] if result else (None, None)


def diagnostic(p):
    """Why this folder cannot be used, in one sentence that says what to do.

    None if it can be used: it exists, is a folder, and is readable.
    """
    done, value = with_timeout(lambda: (p.exists(), p.is_dir(), os.access(str(p), os.R_OK | os.X_OK)))
    if done is None:
        return _t(
            "Le dossier « {} » ne répond pas (plus de {} s) : un partage réseau éteint, un disque déconnecté ?"
        ).format(p, DISK_TIMEOUT_S)
    if not done:
        if isinstance(value, PermissionError):
            return _t(
                "Accès refusé à « {} » : Lutin tourne avec ton compte Windows, qui n'a pas le droit d'y entrer."
            ).format(p)
        return _t("Dossier illisible « {} » : {}").format(p, value)
    exists, is_dir, readable = value
    if not exists:
        if is_network(p):
            return _t(
                "Le dossier réseau « {} » est introuvable ou inaccessible depuis cet ordinateur. Vérifie que le partage répond (ouvre-le dans l'Explorateur avec le même compte Windows, ou connecte les identifiants du partage), puis réessaie."
            ).format(p)
        return _t("Ce dossier n'existe pas : {}").format(p)
    if not is_dir:
        return _t("« {} » est un fichier, pas un dossier.").format(p)
    if not readable:
        return _t(
            "Accès refusé à « {} » : Lutin tourne avec ton compte Windows, qui n'a pas le droit d'y entrer."
        ).format(p)
    return None


def in_conflict(p, forbidden):
    """The Lutin folder (config, data, memory, cache) that `p` overlaps with, or None."""
    for folder in forbidden:
        try:
            resolved = Path(folder).resolve()
        except OSError:
            continue
        if p == resolved or resolved in p.parents or p in resolved.parents:
            return resolved
    return None


def check_path(path, forbidden=()):
    """The resolved path, or raises WorkError.

    `forbidden`: Lutin's folders (config, data, memory, cache) that the working folder may neither contain nor be
    inside.
    """
    text = str(path or "").strip().strip('"')
    if not text:
        raise WorkError(_t("Indique un dossier."))
    p = Path(text).expanduser()
    done, value = with_timeout(p.resolve)
    if done is None:
        raise WorkError(
            _t(
                "Le dossier « {} » ne répond pas (plus de {} s) : un partage réseau éteint, un disque déconnecté ?"
            ).format(text, DISK_TIMEOUT_S)
        )
    p = value if done else p
    reason = diagnostic(p)
    if reason:
        raise WorkError(reason)
    if p == Path(p.anchor):
        raise WorkError(_t("Un disque entier n'est pas un dossier de travail : choisis un dossier précis."))
    conflict = in_conflict(p, forbidden)
    if conflict:
        raise WorkError(
            _t("Ce dossier contient ou est dans les dossiers de Lutin ({}) : choisis-en un autre.").format(conflict)
        )
    return p


def add(cfg, path, nom="", forbidden=()):
    """Adds a folder, or returns the one already listed for this path. Changes cfg."""
    p = check_path(path, forbidden)
    for entry in entries(cfg):
        if key(entry["chemin"]) == str(p).lower():
            return entry
    existing = {entry["id"] for entry in entries(cfg)}
    was_empty = not existing
    nom = (nom or p.name or str(p)).strip()[:60]
    entry = {"id": _id_from(nom, existing), "nom": nom, "chemin": str(p)}
    cfg.setdefault("emplacements", {}).setdefault("travaux", []).append(entry)
    if was_empty:
        cfg["emplacements"]["travail_actif"] = entry["id"]
    return entry


def remove(cfg, ident):
    """Removes a folder from the list (the files are not touched). The main folder can be removed too.

    With no folder left, Lutin works in its default folder (~/Lutin).
    """
    places = cfg.setdefault("emplacements", {})
    if ident == MAIN:
        if not (places.get("travail") or "").strip():
            raise WorkError(_t("Dossier inconnu : {}").format(ident))
        places["travail"] = ""
    else:
        before = len(places.get("travaux", []))
        places["travaux"] = [entry for entry in places.get("travaux", []) if entry.get("id") != ident]
        if len(places["travaux"]) == before:
            raise WorkError(_t("Dossier inconnu : {}").format(ident))
    if places.get("travail_actif") == ident:
        places["travail_actif"] = ""


def _write_path(cfg, ident, path):
    """Sets the path of the folder `ident` in cfg."""
    places = cfg.setdefault("emplacements", {})
    if ident == MAIN:
        places["travail"] = path
        return
    for entry in places.get("travaux", []):
        if entry.get("id") == ident:
            entry["chemin"] = path
            return
    raise WorkError(_t("Dossier inconnu : {}").format(ident))


def change_path(cfg, ident, new_path, forbidden=()):
    """The folder has moved (by hand, a network drive renamed...): only its path is updated. The new path must exist."""
    if not by_id(cfg, ident):
        raise WorkError(_t("Dossier inconnu : {}").format(ident))
    p = check_path(new_path, forbidden)
    for entry in entries(cfg):
        if entry["id"] != ident and key(entry["chemin"]) == key(p):
            raise WorkError(_t("Ce dossier est déjà dans la liste (« {} »).").format(entry["nom"]))
    _write_path(cfg, ident, str(p))
    return by_id(cfg, ident)


def move(cfg, ident, new_parent, nom="", forbidden=()):
    """Moves the folder (with its files) into `new_parent`, under the name `nom` (its own name by default).

    Then its path is updated.

    Returns (folder, leftovers). On another disk the folder is copied and then the old one is deleted. What could not be
    deleted (a file open elsewhere) is listed, never lost silently.
    """
    entry = by_id(cfg, ident)
    if not entry:
        raise WorkError(_t("Dossier inconnu : {}").format(ident))
    source = Path(entry["chemin"])
    reason = diagnostic(source)
    if reason:
        raise WorkError(reason)
    source = source.resolve()
    parent = check_path(new_parent, forbidden)
    forbidden_chars = '\\/:*?"<>|'
    nom = "".join("-" if c in forbidden_chars else c for c in (nom or source.name).strip()).strip(". ") or source.name
    destination = parent / nom
    if destination == source:
        raise WorkError(_t("Le dossier est déjà là."))
    if source in destination.parents:
        raise WorkError(_t("On ne peut pas déplacer un dossier dans lui-même."))
    if destination.exists():
        raise WorkError(
            _t("« {} » existe déjà à cet endroit : choisis un autre nom ou un autre endroit.").format(destination)
        )
    conflict = in_conflict(destination, forbidden)
    if conflict:
        raise WorkError(
            _t("Ce dossier contient ou est dans les dossiers de Lutin ({}) : choisis-en un autre.").format(conflict)
        )
    leftovers = []
    try:
        os.rename(str(source), str(destination))  # same disk: instant
    except OSError:
        try:
            shutil.copytree(str(source), str(destination), symlinks=True)
        except (OSError, shutil.Error) as error:
            # Partial copy: it is not left behind. The original has not moved.
            shutil.rmtree(str(destination), ignore_errors=True)
            raise WorkError(_t("Déplacement impossible, rien n'a changé : {}").format(error)) from error
        shutil.rmtree(str(source), onerror=lambda function, path, info: leftovers.append(str(path)))
        if source.exists() and not leftovers:
            leftovers.append(str(source))
    _write_path(cfg, ident, str(destination))
    return by_id(cfg, ident), leftovers


def choose(cfg, ident):
    """Makes the folder `ident` the active one, and returns it."""
    entry = by_id(cfg, ident)
    if not entry:
        raise WorkError(_t("Dossier inconnu : {}").format(ident))
    cfg.setdefault("emplacements", {})["travail_actif"] = ident
    return entry
