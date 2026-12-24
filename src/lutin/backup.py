"""Back up and restore your Lutin data in a single .zip file.

Included: configuration, settings, model list, conversations, action log, memory (CONTEXTE.md, MEMOIRE.md, notes).
Never included: connected devices and the console token (these are accesses: they do not move), cache, technical log,
file backups of the working folder.
The restore refuses anything that would leave the Lutin folders, keeps the previous state in a "before-restore" zip
and replaces nothing until the archive has been fully verified.
"""

import json
import os
import time
import zipfile
from pathlib import Path

from . import __version__
from .i18n import t as _t

MAX_SIZE = 2 * 1024**3
MAX_MEMBERS = 100_000
ROOTS = {
    "config": ("config.json",),
    "donnees": ("reglages.json", "modeles.json", "journal-actions.jsonl"),
    "memoire": None,
}  # None = the whole folder
SUBFOLDERS = {
    "donnees": ("conversations", "options", "prompts", "agents")
}  # the conversations and their options (files of 0.x, ADR 0017), and the prompt library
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
            if (base / sub).is_dir():
                output.extend((f"{key}/{sub}/{p.name}", p) for p in sorted((base / sub).glob("*.json")))
    return output


def export(folders, destination):
    """Write the archive (file or binary object). Returns a summary {fichiers, octets}."""
    stored = _store_entries(folders)
    files = _to_save(folders)
    total = 0
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as z:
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
    return entries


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


def restore(folders, archive, dossier_secours=None):
    """Replace the files with the archive content.

    The current state is first kept in `dossier_secours` (a "before-restore" zip). Returns a summary.
    """
    manifest = verify(archive)
    safety_zip = None
    if dossier_secours:
        Path(dossier_secours).mkdir(parents=True, exist_ok=True)
        safety_zip = Path(dossier_secours) / "avant-restauration-{}.zip".format(time.strftime("%Y%m%d-%H%M%S"))
        export(folders, safety_zip)
    written = 0
    with zipfile.ZipFile(archive) as z:
        for i in z.infolist():
            if i.is_dir() or i.filename == MANIFEST:
                continue
            key, _, rest = i.filename.partition("/")
            if not folders.get(key):
                raise BackupError(_t("Dossier « {} » inconnu pour cette installation.").format(key))
            target = Path(folders[key]) / rest
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".restauration")
            tmp.write_bytes(z.read(i))
            os.replace(tmp, target)
            written += 1
    from . import core as _m
    from . import store

    if folders.get("donnees") and Path(folders["donnees"]).resolve() == Path(_m.DATA).resolve():
        # the conversations of the archive replace those of the database, as files did in 0.x
        store._STATE["replace"] = True
        store.ready()
    return {
        "fichiers": written,
        "secours": str(safety_zip) if safety_zip else "",
        "version": manifest.get("lutin", ""),
        "date": manifest.get("date", ""),
    }
