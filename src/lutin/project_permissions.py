"""What a person granted to one project ahead of time (2.2 step 7, ADR 0044): exact commands that run without asking, and
edits under the project's main folder.

Kept in Lutin's data folder (`project_permissions.json`), one entry per project id, never in the project's folder: a
cloned repository or the model cannot grant itself anything. Only the configurator writes it, through the routes.
A permission is an automatic approval: what suspends the automatic approval (web content, a possible injection) suspends
it too, the hardline list and the `deny` and `ask` rules still win, a deletion and a skill are still asked.
"""

from __future__ import annotations

import fnmatch
import json
import re
import threading
import time
from pathlib import Path

from . import command_safety, storage
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

FILE = "project_permissions.json"
MAX_COMMANDS = 30
MAX_COMMAND = 300
SOURCE = "granted"  # the source of the rules made from a project's commands (command_safety.rule_effect)
BY_PROJECT = "projet"  # what the action log keeps as the approval of a use (`accord`)
_PROTECTED_FOLDERS = (".git", ".lutin")
# what a shell could read as another command, a redirection, an expansion or a pattern
_OPERATORS = re.compile(r"[*?;&|<>`\r\n\x00]|\$\(")
_PROPOSAL_FILE_MAX = 200_000
_LOCK = threading.Lock()


def _path() -> Path:
    return _m.DATA / FILE


def _stored() -> dict:
    stored = storage.read_json(_path(), {})
    return stored if isinstance(stored, dict) else {}


def _clean(entry) -> dict:
    """A stored entry as it is used: invalid commands dropped, so a file edited by hand grants nothing it should not."""
    if not isinstance(entry, dict):
        return {"commands": [], "edits": False, "granted": 0, "folder": ""}
    commands = []
    for command in entry.get("commands") or []:
        try:
            commands.append(check_command(command))
        except ValueError:
            continue
    granted = entry.get("granted")
    folder = entry.get("folder")
    return {
        "commands": commands[:MAX_COMMANDS],
        "edits": entry.get("edits") is True,
        "granted": granted if isinstance(granted, int) else 0,
        "folder": folder if isinstance(folder, str) else "",
    }


def get(project: str) -> dict:
    """`{commands, edits, granted, folder}` for a project id; nothing granted when it has no entry. `folder` is the
    main folder the person saw when granting: the grant holds only while the project still points there."""
    return _clean(_stored().get(project))


def check_command(command) -> str:
    """The command with its spaces collapsed, or ValueError: a wildcard, a shell operator, a line break, a command of the
    hardline list, nothing or too long."""
    if not isinstance(command, str):
        raise ValueError(_t("Une commande est un texte."))
    if _OPERATORS.search(command):
        raise ValueError(
            _t(
                "Commande refusée ({}) : une permission de projet nomme une commande exacte, sans joker, sans enchaînement ni redirection."
            ).format(command[:80])
        )
    text = " ".join(command.split())
    if not text or len(text) > MAX_COMMAND:
        raise ValueError(_t("Une commande de 1 à {} caractères.").format(MAX_COMMAND))
    if command_safety.hardline(text):
        raise ValueError(
            _t(
                "Cette commande fait partie de celles qui demandent toujours ton accord : aucune permission ne peut l'autoriser d'avance ({})."
            ).format(text[:80])
        )
    return text


def grant(project: str, commands, edits: bool) -> dict:
    """Replace what the project is granted; ValueError for a command refused or too many."""
    if not isinstance(commands, list) or not isinstance(edits, bool):
        raise ValueError(_t("Champs attendus : commands (une liste de commandes), edits (vrai ou faux)."))
    kept, seen = [], set()
    for command in commands:
        text = check_command(command)
        if command_safety.normalise(text) not in seen:
            seen.add(command_safety.normalise(text))
            kept.append(text)
    if len(kept) > MAX_COMMANDS:
        raise ValueError(_t("{} commandes au plus par projet.").format(MAX_COMMANDS))
    folder = _main_folder(project)
    if folder is None and (kept or edits):
        raise ValueError(_t("Ce projet n'a pas de dossier : il n'y a rien à autoriser."))
    entry = {"commands": kept, "edits": edits, "granted": int(time.time()), "folder": str(folder or "")}
    with _LOCK:
        stored = _stored()
        if kept or edits:
            stored[project] = entry
        else:
            stored.pop(project, None)
        storage.write_atomic(_path(), json.dumps(stored, ensure_ascii=False, indent=1))
    return get(project)


def revoke(project: str) -> bool:
    """Take back everything granted to the project; False when nothing was."""
    with _LOCK:
        stored = _stored()
        if project not in stored:
            return False
        del stored[project]
        storage.write_atomic(_path(), json.dumps(stored, ensure_ascii=False, indent=1))
        return True


# ---- what Lutin proposes ----
def _read(path: Path) -> str:
    try:
        if not path.is_file() or path.stat().st_size > _PROPOSAL_FILE_MAX:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def proposals(root) -> list[str]:
    """The usual test, build and check commands the project's own files name, for the person to tick."""
    if not root:
        return []
    folder = Path(root)
    found = []
    text = _read(folder / "package.json")
    if text:
        try:
            scripts = json.loads(text).get("scripts") or {}
        except (ValueError, AttributeError):
            scripts = {}
        if isinstance(scripts, dict):
            found += [
                "npm test" if name == "test" else "npm run " + name
                for name in ("test", "build", "lint", "check", "typecheck")
                if name in scripts
            ]
    text = _read(folder / "pyproject.toml")
    if "pytest" in text:
        found.append("pytest")
    if "ruff" in text:
        found.append("ruff check .")
    text = _read(folder / "Makefile")
    found += [
        "make " + name for name in ("test", "build", "check", "lint") if re.search(r"^" + name + r"\s*:", text, re.M)
    ]
    if _read(folder / "Cargo.toml"):
        found += ["cargo test", "cargo build"]
    if _read(folder / "go.mod"):
        found += ["go test ./...", "go build ./..."]
    if _read(folder / "pom.xml"):
        found.append("mvn test")
    if any(_read(folder / name) for name in ("build.gradle", "build.gradle.kts")):
        found.append("gradle test")
    try:
        if any(folder.glob("*.sln")) or any(folder.glob("*.csproj")):
            found += ["dotnet test", "dotnet build"]
        if "pytest" not in found and any((folder / "tests").glob("test_*.py")):
            found.append("python -m unittest discover -s tests")
    except OSError:
        pass
    return found


# ---- using a permission during a turn ----
def project_of(ctx) -> str:
    """The project of the turn's conversation, '' for none."""
    from . import projects

    conv = ctx.get("conv") or {}
    try:
        return projects.of_conversation(conv) or projects.of_conversation_id(str(conv.get("id") or ""))
    except Exception:  # noqa: BLE001 - a store that cannot answer grants nothing
        return ""


def _main_folder(project: str):
    from . import projects

    found = projects.get(project) if project else None
    folders = (found or {}).get("folders") or []
    return Path(folders[0]).resolve() if folders else None


def _granted_folder(project: str, entry: dict):
    """The project's main folder when it is still the one recorded at grant time, else None: a grant made for one
    folder never carries over to another, nor does an entry written by hand without a folder."""
    folder = _main_folder(project)
    # an empty folder reads as ".", never equal to a resolved main folder
    return folder if folder is not None and Path(entry["folder"]) == folder else None


def applies(project: str) -> bool:
    """True when the project's grant was made for its current main folder."""
    return _granted_folder(project, get(project)) is not None


def _under(path, folder) -> Path | None:
    """`path` relative to `folder` when it is inside it, else None."""
    try:
        return Path(path).resolve().relative_to(folder)
    except (OSError, ValueError):
        return None


def commands_for(ctx, root) -> list[str]:
    """The commands granted to the turn's project, when the command runs in its main folder (or below) and that
    folder is still the one the grant was made for."""
    project = project_of(ctx)
    entry = get(project) if project else None
    granted = entry["commands"] if entry else []
    folder = _granted_folder(project, entry) if granted else None
    if folder is None or root is None or _under(root, folder) is None:
        return []
    return granted


def holds_keys(name: str) -> bool:
    from .project_index import SECRET_NAMES

    return any(fnmatch.fnmatch(name.lower(), pattern) for pattern in SECRET_NAMES)


def edit_allowed(ctx, path) -> bool:
    """True when the turn's project grants edits and `path` is under its main folder, outside `.git/` and `.lutin/`,
    with a name that does not usually hold keys."""
    project = project_of(ctx)
    entry = get(project) if project else None
    if not entry or not entry["edits"]:
        return False
    folder = _granted_folder(project, entry)
    inside = _under(path, folder) if folder is not None else None
    if inside is None or not inside.parts:
        return False
    if any(part.lower() in _PROTECTED_FOLDERS for part in inside.parts):
        return False
    return not holds_keys(inside.parts[-1])
