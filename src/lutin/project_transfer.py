"""The export and the import of a project (ADR 0029 point 5, decided by the maintainer on 2026-12-18): one .zip file.

What the file holds: `lutin-project.json` (the name, the instructions, the model preset, the names of the secrets the
project may use, its permissions, sealed with a SHA-256), `memory.json` (the memory of the project scope, its decisions
among it, as `memory_portability` exports it: sealed, with its history, a text holding a secret left out) and
`INSTRUCTIONS.md` (the instructions, to read without Lutin). Never the files of the project's folder, never its
conversations, never the value of a secret: the folder is the person's own, a conversation may hold anything, and a
secret is typed again where it is used (ADR 0046).

An import goes into a project that exists here (the person adds the folder first, as for any project): nothing is read
from the file before its seals are checked, a dry run says what would change, and nothing here is overwritten. The
instructions and the preset are taken only when the project has none (otherwise the import says they were kept); the
secret names are added; a memory that differs from one here is a conflict reported, as in `memory_portability`. The
permissions are a grant: they come in only when the request asks for them (the page shows them first, unticked), and
each command is checked again by `project_permissions.grant`.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from datetime import datetime

from . import memory_portability, project_permissions, projects
from .i18n import t as _t

FORMAT = "lutin-project"
VERSION = 1
MANIFEST = "lutin-project.json"
MEMORY = "memory.json"
README = "INSTRUCTIONS.md"
MAX_FILE = 20 * 1024 * 1024  # the .zip received
MAX_ENTRY = 50 * 1024 * 1024  # one entry once inflated: a small file that inflates to gigabytes is refused unread


def _seal(manifest: dict) -> str:
    body = {key: value for key, value in manifest.items() if key != "sha256"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def file_name(project: dict) -> str:
    """`lutin-project-<name>-<date>.zip`, with only letters, digits, - and _ from the name."""
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", project.get("name") or "").strip("-")[:40] or "project"
    return "lutin-project-{}-{}.zip".format(name, datetime.now().strftime("%Y%m%d"))


def export_zip(ident: str) -> bytes:
    """The .zip of the project `ident`. LookupError for an unknown project."""
    from . import __version__

    found = projects.get(ident)
    if found is None:
        raise LookupError(_t("Projet inconnu."))
    granted = project_permissions.get(ident)
    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "exported": datetime.now().isoformat(timespec="seconds"),
        "lutin": __version__,
        "name": found["name"],
        "instructions": found["instructions"],
        "preset": found["preset"],
        "secret_names": found["secret_ids"],
        "permissions": {"commands": granted["commands"], "edits": granted["edits"]},
    }
    manifest["sha256"] = _seal(manifest)
    bundle = memory_portability.export_bundle("project", ident)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
        archive.writestr(MEMORY, json.dumps(bundle, ensure_ascii=False, indent=1))
        archive.writestr(
            README, "# {}\n\n{}\n".format(found["name"], found["instructions"] or _t("(pas de consignes)"))
        )
    return buffer.getvalue()


def _entry(archive: zipfile.ZipFile, name: str) -> dict:
    try:
        info = archive.getinfo(name)
    except KeyError:
        raise ValueError(_t("Ce fichier n'est pas un projet exporté par Lutin (il manque {}).").format(name)) from None
    if info.file_size > MAX_ENTRY or info.flag_bits & 0x1:
        raise ValueError(_t("Ce fichier de projet est trop gros ou chiffré : il n'est pas lu."))
    try:
        return json.loads(archive.read(info).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, zipfile.BadZipFile, OSError):
        raise ValueError(_t("Ce fichier de projet est abîmé : il n'est pas importé.")) from None


def read_zip(data: bytes) -> tuple[dict, dict]:
    """(manifest, memory bundle) of a .zip, both checked: format, version and seal. ValueError otherwise: nothing used."""
    if len(data) > MAX_FILE:
        raise ValueError(_t("Ce fichier de projet est trop gros ({} Mo au plus).").format(MAX_FILE // (1024 * 1024)))
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError(_t("Ce fichier n'est pas un .zip.")) from None
    with archive:
        manifest = _entry(archive, MANIFEST)
        bundle = _entry(archive, MEMORY)
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise ValueError(_t("Ce fichier n'est pas un projet exporté par Lutin."))
    if manifest.get("version") != VERSION:
        raise ValueError(
            _t("Cette version de l'export de projet n'est pas connue ({}).").format(manifest.get("version"))
        )
    if manifest.get("sha256") != _seal(manifest):
        raise ValueError(
            _t("Ce fichier de projet a été modifié ou abîmé (son empreinte ne correspond pas) : il n'est pas importé.")
        )
    if not isinstance(bundle, dict) or bundle.get("scope") != "project":
        raise ValueError(_t("La mémoire de ce fichier n'est pas celle d'un projet."))
    return manifest, bundle


def _taken(here, incoming, empty) -> str:
    """What happens to one setting: `set` (taken), `identical`, `kept` (the project has its own: never overwritten),
    or `none` (the file has none)."""
    if incoming == empty:
        return "none"
    if here == incoming:
        return "identical"
    return "set" if here == empty else "kept"


def import_into(ident: str, data: bytes, dry_run: bool = True, permissions: bool = False) -> dict:
    """Brings the .zip `data` into the project `ident` (see the module). Returns {dry_run, name, exported, instructions,
    preset, secret_names: {added}, permissions: {commands, edits, applied}, memory: the report of
    `memory_portability.import_bundle`}. LookupError for an unknown project; ValueError for a file refused, or for an
    instruction, a preset or a permission this Lutin refuses (then nothing is written)."""
    found = projects.get(ident)
    if found is None:
        raise LookupError(_t("Projet inconnu."))
    manifest, bundle = read_zip(data)
    instructions = manifest.get("instructions") if isinstance(manifest.get("instructions"), str) else ""
    preset = manifest.get("preset") if isinstance(manifest.get("preset"), dict) else {}
    names = manifest.get("secret_names") if isinstance(manifest.get("secret_names"), list) else []
    if not all(isinstance(name, str) and projects.SECRET_ID.match(name) for name in names) or len(names) > 30:
        raise ValueError(_t("Les noms de secrets de ce fichier sont refusés."))
    granted = manifest.get("permissions") if isinstance(manifest.get("permissions"), dict) else {}
    commands = granted.get("commands") if isinstance(granted.get("commands"), list) else []
    edits = granted.get("edits") is True
    for command in commands:
        project_permissions.check_command(command)  # a command refused here refuses the file, even unticked
    if permissions and len({*project_permissions.get(ident)["commands"], *commands}) > project_permissions.MAX_COMMANDS:
        raise ValueError(_t("{} commandes au plus par projet.").format(project_permissions.MAX_COMMANDS))
    report = {
        "dry_run": dry_run,
        "name": str(manifest.get("name") or ""),
        "exported": str(manifest.get("exported") or ""),
        "instructions": _taken(found["instructions"], instructions.strip(), ""),
        "preset": _taken(found["preset"], preset, {}),
        "secret_names": {"added": sorted(set(names) - set(found["secret_ids"]))},
        "permissions": {"commands": commands, "edits": edits, "applied": False},
    }
    # checked before anything is written: a value refused here stops the import whole
    if report["instructions"] == "set":
        projects.check_instructions(instructions)
    if report["preset"] == "set":
        projects._check_preset(preset)
    report["memory"] = memory_portability.import_bundle(bundle, dry_run=True, project=ident)
    if dry_run:
        return report
    changes = {}
    if report["instructions"] == "set":
        changes["instructions"] = instructions
    if report["preset"] == "set":
        changes["preset"] = preset
    if report["secret_names"]["added"]:
        changes["secret_ids"] = sorted(set(found["secret_ids"]) | set(names))
    if changes:
        projects.update(ident, **changes)
    if permissions and (commands or edits):
        current = project_permissions.get(ident)
        project_permissions.grant(ident, [*current["commands"], *commands], current["edits"] or edits)
        report["permissions"]["applied"] = True
    report["memory"] = memory_portability.import_bundle(bundle, dry_run=False, project=ident)
    return report
