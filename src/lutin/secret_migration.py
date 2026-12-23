"""S-1: the secrets 2.2 kept in eight files go into the encrypted store (ADR 0061, docs/v3/MIGRATION_V3.md §3).

Only when the person asks: it is the one migration that is not additive. In order: an encrypted zip of the files; every
value in the store, read back from the disk and compared; the store in use; then each file rewritten with a mark in
place of each value. Up to the third step the files are untouched and 2.2 can read them. After it, reading and writing
work whether a file was rewritten or not, so a run that was cut is finished by the next one.

`undo` writes the values back in the files, as 2.2 kept them. `restore` puts back the files of the zip.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime
from pathlib import Path

from . import sealed_store, secret_files, secret_vault
from .i18n import t as _t

SUFFIX = ".zip.sealed"
TOUCHED = (*(which.file for which in secret_files.FILES), secret_files.VAULT_FILE)


def _write(which: secret_files.SecretFile, folder: Path, data) -> None:
    sealed_store.write_private(folder / which.file, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


def _vault(folder: Path) -> tuple[dict, dict]:
    """({name: value}, {name: entry that does not open here}) of the 2.2 store of secrets."""
    readable, closed = {}, {}
    for name, entry in secret_files.vault_in_clear(folder).items():
        value = secret_vault._open(entry)
        if value:
            readable[name] = value
        else:
            closed[name] = entry
    return readable, closed


def preview(folder) -> dict:
    """What the migration would do: `{needed, secrets, files: [{file, secrets}], unreadable: [names]}`. No value."""
    folder = Path(folder)
    files = []
    for which in secret_files.FILES:
        data = secret_files.load(which, folder)
        count = len(secret_files.in_clear(which, data)) if data is not None else 0
        if count:
            files.append({"file": which.file, "secrets": count})
    readable, closed = _vault(folder)
    if readable:
        files.append({"file": secret_files.VAULT_FILE, "secrets": len(readable)})
    return {
        "needed": bool(files),
        "secrets": sum(item["secrets"] for item in files),
        "files": files,
        "unreadable": sorted(closed),
    }


def backup(folder) -> Path:
    """The encrypted zip of the files as they are, read back before it counts."""
    folder = Path(folder)
    kept = {name: (folder / name).read_bytes() for name in TOUCHED if (folder / name).is_file()}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in kept.items():
            archive.writestr(name, content)
    store = secret_files.store(folder)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = folder / "sauvegardes" / f"avant-v3-S-1-{stamp}{SUFFIX}"
    sealed_store.write_private(target, store.seal_file(buffer.getvalue()))
    if _files_of(target, folder) != kept:
        target.unlink(missing_ok=True)
        raise sealed_store.SealedError(_t("La sauvegarde ne se relit pas : rien n'a été changé."))
    return target


def _files_of(archive_path, folder) -> dict:
    """{name: content} of a zip written by `backup`."""
    try:
        content = Path(archive_path).read_bytes()
    except OSError as error:
        raise sealed_store.SealedError(_t("Ce fichier ne se lit pas : {}").format(error)) from None
    raw = secret_files.store(folder).open_file(content)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        return {name: archive.read(name) for name in archive.namelist() if name in TOUCHED}


def run(folder) -> dict:
    """Move the secrets. Returns `{moved, files, unreadable, backup}`. SealedError: nothing was lost, and the text says
    what stopped it."""
    folder = Path(folder)
    with sealed_store.LOCK, secret_vault.LOCK:
        plan = preview(folder)
        report = {"moved": plan["secrets"], "files": plan["files"], "unreadable": plan["unreadable"], "backup": ""}
        if not plan["needed"]:
            return report
        store = secret_files.store(folder)
        store.create(in_use=False)
        if store.state() != "ready":
            raise sealed_store.SealedError(store.explain())
        report["backup"] = backup(folder).name
        values = {}
        for which in secret_files.FILES:
            data = secret_files.load(which, folder)
            if data is not None:
                values.update(secret_files.in_clear(which, data))
        readable, closed = _vault(folder)
        values.update({secret_files.VAULT + name: value for name, value in readable.items()})
        store.change(values)
        for name, value in values.items():  # `change` dropped what was in memory: this reads the disk
            if store.value(name) != value:
                raise sealed_store.SealedError(_t("Une valeur ne se relit pas dans le coffre : rien n'a été changé."))
        store.adopt()
        for which in secret_files.FILES:
            data = secret_files.load(which, folder)  # read again: a value saved meanwhile is sealed too
            if data is not None and secret_files.in_clear(which, data):
                _write(which, folder, secret_files.sealed(which, data, folder))
        if readable:
            left = {"version": secret_vault.VERSION, "secrets": closed}
            sealed_store.write_private(
                folder / secret_files.VAULT_FILE, json.dumps(left, ensure_ascii=False, indent=1).encode("utf-8")
            )
        return report


def undo(folder) -> dict:
    """Write the values back in the files, as 2.2 kept them, and set the store aside (nothing is deleted). Returns
    `{restored, store}`."""
    folder = Path(folder)
    with sealed_store.LOCK, secret_vault.LOCK:
        store = secret_files.store(folder)
        if not store.in_use():
            return {"restored": 0, "store": ""}
        names = store.names()
        values = {name: store.value(name) for name in names}
        if store.state() != "ready" or None in values.values():
            raise sealed_store.SealedError(store.explain() or _t("Le coffre des secrets est abîmé."))
        count = 0
        for which in secret_files.FILES:
            data = secret_files.load(which, folder)
            if data is None:
                continue
            found = [name for place, key, name in which.places(data) if place[key] == secret_files.MARK + name]
            if found:
                _write(which, folder, secret_files.opened(which, data, folder))
                count += len(found)
        prefix = secret_files.VAULT
        entries = {
            name[len(prefix) :]: {**secret_vault._seal(values[name]), "updated": store.updated(name)}
            for name in names
            if name.startswith(prefix)
        }
        if entries:
            kept = {"version": secret_vault.VERSION, "secrets": {**secret_files.vault_in_clear(folder), **entries}}
            sealed_store.write_private(
                folder / secret_files.VAULT_FILE, json.dumps(kept, ensure_ascii=False, indent=1).encode("utf-8")
            )
        return {"restored": count + len(entries), "store": store.set_aside("undone").name}


def restore(folder, archive_path) -> dict:
    """Put back the files of a zip written by `run`, and set the store aside. Returns `{files, store}`."""
    folder = Path(folder)
    with sealed_store.LOCK, secret_vault.LOCK:
        files = _files_of(archive_path, folder)
        for name, content in files.items():
            sealed_store.write_private(folder / name, content)
        aside = secret_files.store(folder).set_aside("undone")
        return {"files": sorted(files), "store": aside.name if aside else ""}


def backups(folder) -> list[dict]:
    """The zips of S-1, the last first: `[{name, date}]`."""
    found = sorted((Path(folder) / "sauvegardes").glob(f"avant-v3-S-1-*{SUFFIX}"), reverse=True)
    return [{"name": path.name, "date": path.stat().st_mtime} for path in found]


def at_start(folder, writer=print) -> None:
    """Say what the store needs: a password, or the secrets of 2.2 that wait. The migration itself is never run here."""
    try:
        text = sealed_store.at_start(secret_files.store(folder))
        if text:
            writer(text)
        plan = preview(folder)
        if plan["needed"]:
            writer(
                _t(
                    "{} secret(s) de la version précédente ne sont pas chiffrés : Réglages › Sécurité, ou « lutin secrets migrate »."
                ).format(plan["secrets"])
            )
    except (OSError, ValueError) as error:  # a doubtful store must not prevent a start: the screen says it
        writer(str(error))
