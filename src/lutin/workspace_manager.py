"""The working folders on the engine side: choose, add, remove, move, browse; and the takeover of the data of another
assistant or of a Claude project, which feeds them.

The pure logic (check a path, write the configuration) is in workspaces.py. Here is what touches the engine's state (the
current folder, the replies in progress). The shared variables are read from lutin.core at call time (`_m.ROOT`...), as
in the other split modules. `_m.ROOT` here is the process's folder, the one the page shows; a turn reads its own with
`app_context.root()` (F-3a).
"""

import os
import shutil
import sys
import time
from pathlib import Path

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import claude_project as _pc
from . import migrate as _rep
from . import workspaces as _trav
from .i18n import t as _t


def activate_work(conv, wanted=""):
    """The working folder of this conversation: its own if it has one, else the one asked for, else the active folder.

    Called with TURNS_LOCK held. Returns the entry of the folder; the turn works in it (`turn_runner.reserve`). It
    also becomes the process's folder, the one the page shows, unless another turn works in another folder (F-3a: that
    turn keeps its own, and this one does not take the page from it). Without a configured folder (tests, direct use),
    returns None and the root does not change.
    """
    cfg = _m.read_config()
    entry = _trav.by_id(cfg, conv["travail"]) if conv.get("travail") else None
    if conv.get("travail") and entry is None:
        raise ValueError(
            "Le dossier de travail de cette conversation (« {} ») n'est plus dans la liste. Ajoute-le de nouveau, ou ouvre une nouvelle conversation.".format(
                conv["travail"]
            )
        )
    if entry is None:
        entry = _trav.by_id(cfg, wanted) if wanted else None
        entry = entry or _trav.active(cfg)
    if entry is None:
        return None
    path = Path(entry["chemin"])
    reason = _trav.diagnostic(path)
    if reason:
        raise ValueError(reason)
    if all(r == str(path.resolve()) for r in _m.TURNS_ROOT.values()):
        _m.set_root(path)
    conv["travail"] = entry["id"]
    return entry


def works_state():
    """The list of working folders and the id of the active one."""
    cfg = _m.read_config()
    listed = _trav.entries(cfg)
    current = next((entry["id"] for entry in listed if _trav.key(entry["chemin"]) == _trav.key(_m.ROOT)), "")
    return {"liste": listed, "actif": current or (_trav.active(cfg) or {}).get("id", "")}


def choose_work(ident):
    """Makes the folder `ident` the active one (the root of the engine follows it; a running turn keeps its own)."""
    cfg = _m.read_config()
    entry = _trav.by_id(cfg, ident)
    if not entry:
        raise ValueError("Dossier de travail inconnu.")
    reason = _trav.diagnostic(Path(entry["chemin"]))
    if reason:
        raise ValueError(reason)
    with _m.TURNS_LOCK:
        _m.set_root(entry["chemin"])
    _trav.choose(cfg, ident)
    if _m.config_path():
        _m.write_config(cfg)
    return works_state()


def add_work(path, name):
    """Adds a working folder to the list, and returns the state."""
    cfg = _m.read_config()
    _trav.add(cfg, path, name, _m.lutin_folders())
    _m.write_config(cfg)
    return works_state()


def remove_work(ident, clean=False):
    """Removes the folder from the list.

    `clean` also deletes what Lutin created there itself (the sub-folder of the conversation copies), never any
    other file.
    """
    cfg = _m.read_config()
    entry = _trav.by_id(cfg, ident)
    removed = 0
    if clean and entry:
        removed = clean_copies(Path(entry["chemin"]))
    with _m.TURNS_LOCK:
        if entry and str(Path(entry["chemin"]).resolve()) in _m.TURNS_ROOT.values():
            raise ValueError("Une réponse travaille dans ce dossier : attends sa fin.")
    _trav.remove(cfg, ident)
    _m.write_config(cfg)
    with _m.TURNS_LOCK:
        # The folder removed was the current one: switch at once.
        if entry and str(Path(entry["chemin"]).resolve()) == str(_m.ROOT):
            following = _trav.active(cfg)
            default = Path.home() / "Lutin"
            if not following:
                default.mkdir(parents=True, exist_ok=True)
            _m.set_root(following["chemin"] if following else default)
    return dict(works_state(), copies_supprimees=removed)


def clean_copies(folder):
    """Deletes the sub-folder of conversation copies that Lutin put in this working folder.

    Returns the number of files deleted (0 if there are none).
    """
    from . import storage

    target = Path(folder) / storage.COPIES_FOLDER
    if not target.is_dir() or target.is_symlink():
        return 0
    count = sum(1 for f in target.rglob("*") if f.is_file())
    shutil.rmtree(target, ignore_errors=True)
    return count


def count_files(folder, maximum=20000, timeout=3.0):
    """(number of files, truncated?).

    The walk is bounded by count and by time, and does not enter .git or node_modules.
    """
    count, end = 0, time.time() + timeout
    for _root, subfolders, names in os.walk(folder):
        subfolders[:] = [s for s in subfolders if s not in (".git", "node_modules", "__pycache__")]
        count += len(names)
        if count >= maximum or time.time() > end:
            return count, True
    return count, False


def work_preview(ident):
    """What Lutin finds and uses in a working folder, to say it clearly after the folder is added.

    Files, instructions and skills read, conversation copies, and above all an OLD ASSISTANT (folders donnees/ and
    memoire/ with conversations) that can be taken over. Nothing is written.
    """
    entry = _trav.by_id(_m.read_config(), ident)
    if not entry:
        raise ValueError(_t("Dossier de travail inconnu."))
    p = Path(entry["chemin"])
    done, result = _trav.with_timeout(lambda: _preview(p))
    if done is None:
        return {
            "id": ident,
            "erreur": _t(
                "Le dossier « {} » ne répond pas (plus de {} s) : un partage réseau éteint, un disque déconnecté ?"
            ).format(p, _trav.DISK_TIMEOUT_S),
        }
    if not done:
        return {"id": ident, "erreur": str(result)}
    return dict(result, id=ident)


def _preview(p):
    """The preview of one folder (see `work_preview`). Returns {"erreur": reason} when the folder cannot be used."""
    reason = _trav.diagnostic(p)
    if reason:
        return {"erreur": reason}
    count, truncated = count_files(p)
    claude = _pc.detect(p)
    read = []
    if claude["contexte"]:
        read.append(", ".join(claude["contexte"]))
    skills = sorted((p / "skills").glob("*.md")) if (p / "skills").is_dir() else []
    if skills:
        read.append(_t("skills/ : {} fiche(s)").format(len(skills)))
    for name, label in (
        ("skills", _t(".claude/skills : {}")),
        ("commandes", _t("commandes : {}")),
        ("agents", _t("agents : {}")),
    ):
        if claude[name]:
            read.append(label.format(len(claude[name])))
    from . import storage

    copies = sum(1 for f in (p / storage.COPIES_FOLDER).glob("*.md")) if (p / storage.COPIES_FOLDER).is_dir() else 0
    old = None
    try:
        if _trav.key(p) != _trav.key(_m.DATA.parent):
            with _rep.open_source(p) as d:
                if d["conversations"] or d["memoire"]:
                    to_take = _rep.to_migrate(d, _m.DATA, _m.MEMORY, [p / "skills", _m.ROOT / "skills"])
                    old = dict(
                        _rep.describe(d),
                        dossier=d["dossier_utilise"],
                        nouvelles=to_take,
                        a_reprendre=any(to_take.values()),
                    )
    except _rep.MigrationError:
        old = None
    return {
        "fichiers": count,
        "tronque": truncated,
        "lus": read,
        "copies": copies,
        "ancien": old,
        "git": (p / ".git").exists(),
    }


def move_work(ident, new_parent, name=""):
    """Moves a working folder (its files too) elsewhere, and updates the list.

    Refused while a reply works in it. New replies wait until the move is over.
    """
    cfg = _m.read_config()
    entry = _trav.by_id(cfg, ident)
    if not entry:
        raise ValueError(_t("Dossier de travail inconnu."))
    with _m.TURNS_LOCK:
        old = Path(entry["chemin"])
        if str(old.resolve()) in _m.TURNS_ROOT.values():
            raise ValueError(_t("Une réponse travaille dans ce dossier : attends sa fin."))
        current = _trav.key(old) == _trav.key(_m.ROOT)
        moved, leftovers = _trav.move(cfg, ident, new_parent, name, _m.lutin_folders())
        _m.write_config(cfg)
        if current:
            _m.set_root(moved["chemin"])
    return dict(works_state(), restes=leftovers, ancien=str(old), nouveau=moved["chemin"])


def change_work_path(ident, new_path):
    """The folder was moved by hand: it gets its new path (nothing is moved)."""
    cfg = _m.read_config()
    entry = _trav.by_id(cfg, ident)
    if not entry:
        raise ValueError(_t("Dossier de travail inconnu."))
    with _m.TURNS_LOCK:
        if str(Path(entry["chemin"]).resolve()) in _m.TURNS_ROOT.values():
            raise ValueError(_t("Une réponse travaille dans ce dossier : attends sa fin."))
        current = _trav.key(entry["chemin"]) == _trav.key(_m.ROOT)
        changed = _trav.change_path(cfg, ident, new_path, _m.lutin_folders())
        _m.write_config(cfg)
        if current:
            _m.set_root(changed["chemin"])
    return works_state()


# --- Folder browser: the page picks a folder without the person typing its path -------------------------------
MAX_FOLDERS = 500


def roots():
    """The starting points: the drives (Windows) or "/", the home folder and its usual folders."""
    out = []
    if sys.platform == "win32":
        import ctypes

        mask = ctypes.windll.kernel32.GetLogicalDrives()
        kinds = {
            2: _t("disque amovible"),
            3: _t("disque local"),
            4: _t("disque réseau"),
            5: _t("lecteur optique"),
            6: _t("disque virtuel"),
        }
        for i in range(26):
            if mask & (1 << i):
                letter = chr(65 + i) + ":" + chr(92)
                # The drive itself is not touched: a network drive that is off would make it wait.
                out.append(
                    {
                        "nom": "{} ({})".format(
                            letter, kinds.get(ctypes.windll.kernel32.GetDriveTypeW(letter), _t("disque"))
                        ),
                        "chemin": letter,
                    }
                )
    else:
        out.append({"nom": "/", "chemin": "/"})
    home = Path.home()
    out.insert(0, {"nom": _t("Dossier personnel ({})").format(home), "chemin": str(home)})
    for name in ("Documents", "Desktop", "Bureau", "Downloads", "Téléchargements"):
        p = home / name
        if p.is_dir():
            out.insert(1, {"nom": p.name, "chemin": str(p)})
    return out


def list_folders(path=""):
    """The sub-folders of `path` (never the files), sorted. Without a path, the starting points.

    `parent` empty means "back to the starting points". Raises ValueError with the reason if the folder cannot be used.
    """
    text = str(path or "").strip().strip('"')
    if not text:
        return {"chemin": "", "parent": None, "dossiers": roots()}
    p = Path(text)
    reason = _trav.diagnostic(p)
    if reason:
        raise ValueError(reason)

    def read_folders():
        out = []
        with os.scandir(str(p)) as it:
            for e in it:
                try:
                    if e.is_dir():
                        out.append({"nom": e.name, "chemin": e.path})
                except OSError:
                    continue
        return sorted(out, key=lambda d: d["nom"].lower())

    done, value = _trav.with_timeout(read_folders)
    if done is None:
        raise ValueError(
            _t(
                "Le dossier « {} » ne répond pas (plus de {} s) : un partage réseau éteint, un disque déconnecté ?"
            ).format(p, _trav.DISK_TIMEOUT_S)
        )
    if not done:
        raise ValueError(_t("Impossible de lire « {} » : {}").format(p, value))
    parent = p.parent
    return {
        "chemin": str(p),
        "parent": "" if parent == p else str(parent),
        "dossiers": value[:MAX_FOLDERS],
        "tronque": len(value) > MAX_FOLDERS,
    }


# --- A Claude project, and the takeover of another assistant ----------------------------------------------------------
def import_claude_project(path, mode, to="", name=""):
    """Takes over a "Claude" project (CLAUDE.md, .claude/).

    `mode` "ici" (here) works in the folder itself. "copie" (copy) works in a copy: the original is never touched.
    The folder becomes a working folder, and the active one.
    """
    source = Path(path.strip()).expanduser()
    reason = _trav.diagnostic(source)
    if reason:
        raise ValueError(reason)
    detected = _pc.detect(source)
    if _pc.is_empty(detected):
        raise ValueError(
            _t(
                "Ni CLAUDE.md ni dossier .claude/ dans ce dossier : ce n'est pas un projet Claude (pour l'utiliser quand même, ajoute-le comme dossier de travail)."
            )
        )
    if mode not in ("ici", "copie"):
        raise ValueError(_t("Mode inconnu (ici ou copie)."))
    if mode == "copie":
        destination = Path(to.strip()).expanduser() if to.strip() else Path.home() / "Lutin" / source.name
        target = _pc.copy(source, destination)
    else:
        target = source.resolve()
    state = add_work(str(target), name.strip() or source.name)
    ident = next((entry["id"] for entry in state["liste"] if _trav.key(entry["chemin"]) == _trav.key(target)), "")
    selected = True
    try:
        state = choose_work(ident)
    except ValueError:
        selected = False  # another reply works elsewhere: the folder is added, and chosen later
    return {"mode": mode, "chemin": str(target), "resume": _pc.summary(detected), "actif": selected, "travaux": state}


def resume_detect(path, skills_folder=""):
    """What can be taken over from the folder (or the .zip archive) of another assistant.

    Counts only: nothing is written.

    Also gives the working folders, where the skills would be put.
    """
    with _rep.open_source(path, skills_folder or None) as d:
        cfg = _m.read_config()
        listed = [dict(entry, claude=_rep.is_claude_project(entry["chemin"])) for entry in _trav.entries(cfg)]
        active = _trav.active(cfg)
        target = Path(active["chemin"]) if active else _m.ROOT
        return dict(
            _rep.describe(d),
            dossier_skills=d["dossier_skills"],
            dossier_utilise=d["dossier_utilise"],
            travaux=listed,
            actif=works_state()["actif"],
            cible_skills=str(target / "skills"),
        )


def resume_import(path, choice, skills_folder="", overwrite=False, target=""):
    """Takes over the chosen categories (conversations, memoire, skills, reglages).

    The current state is first kept in a zip. `target` is the id of the working folder where the skills are put
    (default: the active one).
    """
    root = _m.ROOT
    if target:
        entry = _trav.by_id(_m.read_config(), target)
        if not entry:
            raise ValueError(_t("Dossier de travail inconnu."))
        root = Path(entry["chemin"])
    c = _m.config_path()
    folders = {"config": c.parent if c else None, "donnees": _m.DATA, "memoire": _m.MEMORY}
    with _rep.open_source(path, skills_folder or None) as d:
        report = _rep.import_all(
            d,
            folders,
            choice,
            racine_travail=root,
            ecraser=overwrite,
            workspaces=[entry["id"] for entry in _trav.entries(_m.read_config())],
        )
    report["resume"] = _rep.summary(report)
    return report
