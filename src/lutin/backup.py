"""Back up and restore your Lutin data in a single .zip file.

Included: configuration, settings, model list, conversations, action log, memory (CONTEXTE.md, MEMOIRE.md, notes),
scheduled tasks, missions, goals, heartbeats and recipes (`work_backup`: they come back paused, nothing starts alone).
Never included: connected devices and the console token (these are accesses: they do not move), cache, technical log,
file backups of the working folder.
The restore refuses anything that would leave the Lutin folders, keeps the previous state in a "before-restore" zip
and replaces nothing until the archive has been fully verified.
"""

import hashlib
import json
import sqlite3
import time
import zipfile
from pathlib import Path

from . import __version__, config, security, work_backup
from .i18n import t as _t

MAX_SIZE = 2 * 1024**3
MAX_MEMBERS = 100_000
ROOTS = {
    "config": ("config.json",),
    "donnees": ("reglages.json", "modeles.json", "journal-actions.jsonl", "projets.json"),
    "memoire": None,
}  # None = the whole folder
SUBFOLDERS = {
    "donnees": ("conversations", "options", "prompts", "styles", "agents", "memoires", "recipes", "creations")
}  # the conversations and their options (files of 0.x, ADR 0017), the prompt library, the agent profiles and the memories
CONFIGURATION = "config/config.json"
PROJECTS = "donnees/projets.json"  # their names, instructions and presets, read from the database
MEMORIES = "donnees/memoires/"  # one bundle for the person, one per project (memory_portability), with their history
NOTES = "memoire/MEMOIRE.md"  # the latest notes of the person, as 1.x reads them
MANIFEST = "manifeste.json"


class BackupError(ValueError):
    pass


def _to_save(folders):
    """[(name in the zip, path on disk)]"""
    output = []
    for key, file_names in ROOTS.items():
        base = Path(folders[key]) if folders.get(key) else None
        if not base or not base.is_dir():
            continue
        if file_names is None:
            output.extend(
                (f"{key}/{p.relative_to(base).as_posix()}", p) for p in sorted(base.rglob("*")) if p.is_file()
            )
            continue
        output.extend((f"{key}/{name}", base / name) for name in file_names if (base / name).is_file())
        for sub in SUBFOLDERS.get(key, ()):
            if sub not in ("recipes", "creations") and (base / sub).is_dir():  # these are given by work_backup
                output.extend((f"{key}/{sub}/{p.name}", p) for p in sorted((base / sub).glob("*.json")))
    return output


def export(folders, destination):
    """Write the archive (file or binary object). Returns a summary {fichiers, octets}."""
    stored = _store_entries(folders)
    return _pack(_to_save(folders), stored, destination)


def _pack(files, stored, destination):
    total = 0
    # strict_timestamps: a file dated before 1980 (a clock never set, some archives) is saved too, dated 1980
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
        for name, path in files:
            total += path.stat().st_size
            if total > MAX_SIZE:
                raise BackupError(
                    _t("Trop de données pour une sauvegarde ({} Go au plus).").format(MAX_SIZE // 1024**3)
                )
            z.write(path, name)
        for name, content in stored:
            total += len(content)
            if total > MAX_SIZE:
                raise BackupError(
                    _t("Trop de données pour une sauvegarde ({} Go au plus).").format(MAX_SIZE // 1024**3)
                )
            z.writestr(name, content)
        files = files + [(name, None) for name, _ in stored]
        z.writestr(
            MANIFEST,
            json.dumps(
                {
                    "lutin": __version__,
                    "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "fichiers": [n for n, _ in files],
                },
                ensure_ascii=False,
                indent=1,
            ),
        )
    return {"fichiers": len(files), "octets": total}


def _store_entries(folders):
    """The conversations of the database (lutin.store) as the 0.x files, for the zip.

    A restore puts them back in donnees/conversations/, where they are imported again. Only when the data folder saved
    is the one in use (the database belongs to it).
    """
    from . import core as _m
    from . import store

    if not folders.get("donnees") or Path(folders["donnees"]).resolve() != Path(_m.DATA).resolve():
        return []
    store.ready()  # a 0.x file still waiting is imported first: it is saved once
    entries = []
    for ident in store.ids():
        c = store.read(ident)
        if c is not None:
            entries.append((f"donnees/conversations/{ident}.json", json.dumps(c, ensure_ascii=False).encode("utf-8")))
        options = store.options_read(ident)
        if options:
            entries.append((f"donnees/options/{ident}.json", json.dumps(options, ensure_ascii=False).encode("utf-8")))
    return entries + _memory_entries() + work_backup.entries()


def _memory_entries():
    """The projects and every memory of the database: MEMOIRE.md lists only the latest notes of the person, and nothing of a project."""
    from . import memory_portability, memory_store, projects, storage

    if not storage._memory_in_store():
        return []
    found = {}
    if projects.listing():
        found[PROJECTS] = projects.saved()
    for scope, project in memory_store.scopes_in_use():
        name = "projet-" + hashlib.sha256(project.encode("utf-8")).hexdigest()[:16] if project else scope
        found[f"{MEMORIES}{name}.json"] = memory_portability.export_bundle(scope, project)
    return [(name, json.dumps(value, ensure_ascii=False).encode("utf-8")) for name, value in found.items()]


def _put_memory_back(z):
    """The projects of the archive, then its memories: what is not here comes in with its history, and a memory that changed since the
    backup stays as it is now. One that is damaged leaves the others alone. Returns (how many came in, what went wrong)."""
    from . import core as _m
    from . import memory_portability, projects, storage

    if not storage._memory_in_store():
        return 0, ""
    came, problem = 0, ""
    names = z.namelist()
    for name in [n for n in names if n == PROJECTS] + sorted(n for n in names if n.startswith(MEMORIES)):
        try:
            content = json.loads(z.read(name).decode("utf-8"))
            if name == PROJECTS:
                projects.put_back(content)
            else:
                came += memory_portability.import_bundle(content, dry_run=False)["imported"]
        except (ValueError, sqlite3.Error) as error:  # the rest is back: said, not undone
            _m.log_event(f"{name} de la sauvegarde non remis : {error!r}")
            problem = problem or str(error)
    return came, problem


def _valid_name(name):
    """A member name is accepted if it designates an expected file: no absolute path, no "..", no drive."""
    if name == MANIFEST:
        return True
    if (
        not name
        or name.startswith(("/", "\\"))
        or "\\" in name
        or ":" in name
        or any(p in ("", ".", "..") for p in name.split("/"))
    ):
        return False
    parts = name.split("/")
    key = parts[0]
    if key not in ROOTS or len(parts) < 2:
        return False
    if ROOTS[key] is None:
        return True
    if name in work_backup.names():
        return True
    rest = "/".join(parts[1:])
    return rest in ROOTS[key] or any(
        rest.startswith(s + "/") and rest.endswith(".json") and rest.count("/") == 1 for s in SUBFOLDERS.get(key, ())
    )


def verify(archive):
    """Open the archive and return its manifest, or raise BackupError. Nothing is written."""
    try:
        z = zipfile.ZipFile(archive)
    except (zipfile.BadZipFile, OSError) as e:
        raise BackupError(_t("Ce n'est pas une sauvegarde Lutin lisible : {}").format(e)) from e
    with z:
        infos = z.infolist()
        if len(infos) > MAX_MEMBERS:
            raise BackupError(_t("Archive suspecte : trop de fichiers."))
        total = 0
        for i in infos:
            if i.is_dir():
                continue
            if not _valid_name(i.filename):
                raise BackupError(
                    _t("Archive refusée : « {} » n'est pas un fichier de sauvegarde Lutin.").format(i.filename)
                )
            if (i.external_attr >> 16) & 0o170000 == 0o120000:
                raise BackupError(_t("Archive refusée : lien symbolique « {} ».").format(i.filename))
            total += i.file_size
            if total > MAX_SIZE:
                raise BackupError(_t("Archive suspecte : trop volumineuse une fois décompressée."))
        if MANIFEST not in z.namelist():
            raise BackupError(_t("Ce n'est pas une sauvegarde Lutin (manifeste absent)."))
        try:
            m = json.loads(z.read(MANIFEST).decode("utf-8"))
        except (ValueError, KeyError):
            raise BackupError(_t("Manifeste illisible.")) from None
        if z.testzip():
            raise BackupError(_t("Archive abîmée : {}").format(z.testzip()))
        m["octets"] = total
        return m


def _write(target, content):
    """Raises PermissionError when another program still holds the file after two seconds: nothing of it has changed."""
    from . import storage

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".restauration")
    try:
        tmp.write_bytes(content)
        storage.replace_file(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _keep_current(folders, safety_zip, in_use):
    """The state before a restore, in `safety_zip`. A damaged database cannot be read to be saved, and a restore is what
    repairs it: its files are moved aside as they are, and the zip holds the rest. Returns (the folder it went to, or
    None; the MEMOIRE.md of that state, taken away so that its notes are not read as new ones before those of the archive)."""
    from . import core as _m
    from . import storage, store

    try:
        export(folders, safety_zip)
        return None, ""
    except (sqlite3.Error, ValueError) as error:
        safety_zip.unlink(missing_ok=True)  # never a part of a backup that looks like one
        if not in_use or not store.damaged(error):
            raise
        reason = error
    _pack(_to_save(folders), [], safety_zip)
    notes = storage.read_memory_file("MEMOIRE.md")
    aside = store.set_aside_damaged(reason)
    if notes and folders.get("memoire"):
        storage.delete_file(Path(_m.MEMORY) / "MEMOIRE.md")
    return aside, notes


def _with_access_of_here(config_folder, content):
    """The config.json of an archive with who may enter as this machine has it: (bytes, whether the archive said otherwise).

    The access level and the remote administration are changed from this machine alone (`PATCH /access`): a backup, even
    one of another PC, must not change them through the back door."""
    try:
        kept = json.loads(content.decode("utf-8-sig"))
    except ValueError:
        kept = None
    if not isinstance(kept, dict) or not isinstance(kept.get("securite", {}), dict):
        raise BackupError(_t("La configuration de cette sauvegarde est illisible."))
    try:
        here = json.loads((Path(config_folder) / "config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        here = {}
    before = _who_enters(kept)
    kept |= {key: (here if isinstance(here, dict) else {}).get(key, config.DEFAULTS[key]) for key in config.WHO_ENTERS}
    return json.dumps(kept, ensure_ascii=False, indent=1).encode("utf-8"), before != _who_enters(kept)


def _who_enters(cfg):
    return vars(security.Security.depuis_dict(cfg.get("securite"))), bool(cfg.get("admin_a_distance"))


def restore(folders, archive, dossier_secours=None):
    """Replace the files with the archive content, except who may enter this machine (`_with_access_of_here`).

    The current state is first kept in `dossier_secours` (a "before-restore" zip). Returns a summary; `fichiers_bloques`
    names the files another program held, which stay as they were; `acces_garde` says that the archive had another access
    level or remote administration, which was left out.
    """
    from . import core as _m
    from . import memory_store, storage, store

    manifest = verify(archive)
    in_use = bool(folders.get("donnees")) and Path(folders["donnees"]).resolve() == Path(_m.DATA).resolve()
    safety_zip, aside, notes_before = None, None, ""
    configuration, access_kept = None, False
    with zipfile.ZipFile(archive) as z:
        if CONFIGURATION in z.namelist() and folders.get("config"):
            configuration, access_kept = _with_access_of_here(folders["config"], z.read(CONFIGURATION))
    if dossier_secours:
        Path(dossier_secours).mkdir(parents=True, exist_ok=True)
        safety_zip = Path(dossier_secours) / "avant-restauration-{}.zip".format(time.strftime("%Y%m%d-%H%M%S"))
        aside, notes_before = _keep_current(folders, safety_zip, in_use)
    written, blocked = 0, []

    def put(name, target, content):
        nonlocal written
        try:
            _write(target, content)
            written += 1
        except PermissionError as error:  # one file held elsewhere does not keep the conversations from coming back
            _m.log_event(f"{name} de la sauvegarde non remis, fichier utilisé ailleurs : {error!r}")
            blocked.append(name)

    with zipfile.ZipFile(archive) as z:
        for i in z.infolist():
            if (
                i.is_dir()
                or i.filename in (MANIFEST, PROJECTS, NOTES)
                or i.filename.startswith((MEMORIES, work_backup.FOLDER, work_backup.RECIPES, work_backup.CREATIONS))
            ):
                continue
            key, _, rest = i.filename.partition("/")
            if not folders.get(key):
                raise BackupError(_t("Dossier « {} » inconnu pour cette installation.").format(key))
            put(i.filename, Path(folders[key]) / rest, configuration if i.filename == CONFIGURATION else z.read(i))
    memories, problem = 0, ""
    work, work_problem = {}, ""
    with zipfile.ZipFile(archive) as z:
        if in_use:
            # the conversations of the archive replace those of the database, as files did in 0.x
            store._STATE["replace"] = True
            store.ready()
            memories, problem = _put_memory_back(z)
            work, work_problem = work_backup.put_back(z)  # after the conversations they write in
        # after the memories: read before them, its lines would be taken for new notes and kept twice
        content = z.read(NOTES) if NOTES in z.namelist() else notes_before.encode("utf-8")
        text = content.decode("utf-8-sig", "replace").replace("\r\n", "\n")
        if text and folders.get("memoire"):
            if in_use and storage._memory_in_store():
                # an archive with the notes in full has nothing to learn from its file, which lists the latest only
                known = f"{MEMORIES}user.json" in z.namelist() and not problem
                notes = storage.parse_notes(notes_before) + ([] if known else storage.parse_notes(text))
                try:
                    memory_store.put_back_file(text, notes)
                    written += 1
                except PermissionError as error:
                    _m.log_event(f"{NOTES} de la sauvegarde non remis, fichier utilisé ailleurs : {error!r}")
                    blocked.append(NOTES)
            else:
                put(NOTES, Path(folders["memoire"]) / "MEMOIRE.md", content)
    return {
        "fichiers": written,
        "memoires": memories,
        "memoires_probleme": problem,
        "travail": work,
        "travail_probleme": work_problem,
        "fichiers_bloques": blocked,
        "secours": " + ".join(str(path) for path in (safety_zip, aside) if path),
        "acces_garde": access_kept,
        "version": manifest.get("lutin", ""),
        "date": manifest.get("date", ""),
    }
