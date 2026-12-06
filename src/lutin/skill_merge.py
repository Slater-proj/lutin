"""The curator finds duplicate skills and proposes to consolidate them (V2 LEARNING-007, ADR 0024).

Deterministic, no model. Two skills of the same form (two sheets of `skills/`, or two folders of `.claude/skills/`) are
duplicates when their names are of one family (`deploy`, `deploy-v2`, `deploy copy`) or when their texts are
near-identical (the word triples of one are 85 % those of the other). A skill is in one proposal at a time; a locked
skill, a skill a scheduled task names and a skill with a proposal waiting are left aside, as for an archive.

The proposal (`skill_merge`) is a reading aid and a reversible action, never automatic:
- the skill kept is the one used or changed last; its text receives, under one heading, every block of the other that it
  does not hold already (the draft is in the proposal; it can be edited before accepting);
- a skill folder receives the files (scripts, templates, references) of the other that it lacks; a file both hold with
  different content makes the proposal impossible: it is refused and reported, never merged by guess;
- the other skill is moved whole to an archive (`skills/archive/`, `.claude/skills-archive/`), not deleted.

Accepting checks that neither skill changed since the proposal (nothing is written otherwise) and rolls back when a step
fails. Undoing puts back the exact bytes of the kept skill, removes the files it received (unless they were edited) and
brings the other skill back; it is refused while the kept skill has changed since the merge. A merge is written the way a
page write is (a version, author `user`): the person's validation is the gate of A-2.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
from pathlib import Path

from . import app_context as _context
from . import invisible_text, secret_detector, skill_versions
from .i18n import t as _t

KIND = "skill_merge"
SIMILAR = 0.85  # share of the word triples two texts have in common
MIN_WORDS = 12  # a shorter text is never compared by its words
MAX_SKILLS = 300
MAX_FILES = 200  # files of one skill folder
MAX_FILE_BYTES = 5_000_000
ARCHIVE_DIR = (".claude", "skills-archive")
FLAT_KEY = re.compile(r"^skills/[^/]+\.md$", re.I)
FOLDER_KEY = re.compile(r"^\.claude/skills/[^/]+/skill\.md$", re.I)
_SUFFIX = re.compile(r"[\s_.\-]*(?:\(\d+\)|copy|copie|old|new|backup|bak|final|v\d+)$")
_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.S)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _text_of(data: bytes) -> str:
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n")


def family(name: str) -> str:
    """The family of a skill name: lower case, extension and copy or version marks removed (`Deploy-v2.md` and
    `deploy copy.md` are `deploy`). Empty when nothing of three letters is left."""
    stem = name[:-3] if name.lower().endswith(".md") else name
    stem = stem.lower().strip()
    while True:
        shorter = _SUFFIX.sub("", stem)
        if shorter == stem:
            break
        stem = shorter
    stem = re.sub(r"[\s_.\-]+", "-", stem).strip("-")
    return stem if len(stem) >= 3 else ""


def _triples(text: str) -> set:
    words = re.findall(r"\w+", text.lower())
    if len(words) < MIN_WORDS:
        return set()
    return {tuple(words[i : i + 3]) for i in range(len(words) - 2)}


def similarity(first: str, second: str) -> float:
    """0 to 1: the word triples both texts hold, over those either holds (0 for a short text)."""
    a, b = _triples(first), _triples(second)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip() or fallback
    return fallback


def _files(folder: Path):
    """The files of a skill folder besides SKILL.md: `{relative path: sha256}`, or the reason it is left aside."""
    found: dict = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            return None, "unsafe"
        if not path.is_file():
            continue
        relative = path.relative_to(folder).as_posix()
        if relative == "SKILL.md":
            continue
        try:
            size = path.stat().st_size
            if len(found) >= MAX_FILES or size > MAX_FILE_BYTES:
                return None, "too_big"
            found[relative] = _sha(path.read_bytes())
        except OSError:
            return None, "unsafe"
    return found, ""


def _collect(root: Path) -> tuple[list[dict], list[dict]]:
    """Every skill of the work folder (`key`, `form` file or folder, `name`, `title`, `path`, `folder`, `text`, `files`),
    and those left aside with their reason."""
    from . import storage

    found, aside = [], []
    for name, _title_of in storage.list_skills():
        path = root / "skills" / name
        key = skill_versions.key_of(path)
        try:
            text = _text_of(path.read_bytes())
        except OSError:
            continue
        if key:
            found.append(
                {
                    "key": key,
                    "form": "file",
                    "name": name,
                    "title": _title(text, name[:-3]),
                    "path": path,
                    "folder": None,
                    "text": text,
                    "files": {},
                }
            )
    base = root / ".claude" / "skills"
    try:
        folders = sorted(p for p in base.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
    except OSError:
        folders = []
    for folder in folders:
        path = folder / "SKILL.md"
        key = skill_versions.key_of(path)
        if key is None:
            continue
        if folder.is_symlink():
            aside.append({"skill": key, "reason": "unsafe"})
            continue
        files, reason = _files(folder)
        if reason:
            aside.append({"skill": key, "reason": reason})
            continue
        try:
            text = _text_of(path.read_bytes())
        except OSError:
            continue
        found.append(
            {
                "key": key,
                "form": "folder",
                "name": folder.name,
                "title": _title(text, folder.name),
                "path": path,
                "folder": folder,
                "text": text,
                "files": files,
            }
        )
    return found, aside


def waiting() -> set:
    """The skills a merge proposal waiting names (the kept one and the other)."""
    from . import proposals

    if not proposals.ready():
        return set()
    keys: set = set()
    for found in proposals.listing("proposed", limit=1000, kind=KIND):
        keys.update(str(found["target"].get(part, "")) for part in ("skill", "other"))
    return keys


def _blocks(text: str) -> list[str]:
    """The blocks of a text (separated by empty lines; a fenced block stays whole, empty lines included)."""
    blocks, current, fenced = [], [], False
    for line in text.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if not line.strip() and not fenced:
            if current:
                blocks.append("\n".join(current))
                current = []
            continue
        current.append(line)
    if current:
        blocks.append("\n".join(current))
    return blocks


def _normal(block: str) -> str:
    return re.sub(r"\s+", " ", block).strip()


def merged_text(keep_text: str, other_text: str, other_title: str) -> str:
    """The text of the kept skill, plus under one heading every block of the other it does not hold already (its title
    and its front matter apart). Equal to the kept text when the other adds nothing."""
    held = {_normal(block) for block in _blocks(keep_text)}
    body = _FRONTMATTER.sub("", other_text, count=1)
    blocks = _blocks(body)
    if blocks and blocks[0].startswith("# ") and "\n" not in blocks[0]:
        blocks = blocks[1:]
    extra = [block for block in blocks if _normal(block) not in held]
    if not extra:
        return keep_text
    heading = "## " + _t("Repris de « {} »").format(other_title)
    return keep_text.rstrip("\n") + "\n\n" + heading + "\n\n" + "\n\n".join(extra).rstrip("\n") + "\n"


def _last(skill: dict, usage: dict) -> str:
    """When a skill was last read by the model or changed (ISO text, comparable)."""
    from datetime import datetime

    try:
        changed = datetime.fromtimestamp(skill["path"].stat().st_mtime).isoformat(timespec="seconds")
    except OSError:
        changed = ""
    return max(changed, str((usage.get(skill["key"]) or {}).get("last", "")))


def _archive_path(root: Path, skill: dict) -> Path:
    if skill["form"] == "file":
        return root / "skills" / "archive" / skill["name"]
    return root.joinpath(*ARCHIVE_DIR) / skill["name"]


def plan(usage: dict | None = None) -> dict:
    """The consolidations to propose: `pairs` (what `propose` takes), what was left aside (`skipped`: skill, reason locked,
    scheduled, waiting, unsafe or too_big) and the pairs that cannot be merged (`refused`: keep, other, reason
    file_conflict or archive_exists, with the `files` in conflict)."""
    from . import curator

    root = Path(_context.root())
    usage = usage if usage is not None else curator._read().get("skills", {})
    everything, skipped = _collect(root)
    tasks_text = curator.tasks_text()
    held = waiting()
    left = []
    for skill in everything:
        reason = (
            "locked"
            if skill_versions.locked(skill["key"])
            else "scheduled"
            if curator._named_by_a_task(skill["name"], tasks_text)
            else "waiting"
            if skill["key"] in held
            else ""
        )
        if reason:
            skipped.append({"skill": skill["key"], "reason": reason})
        else:
            left.append(skill)
    left = left[:MAX_SKILLS]
    candidates = []
    for index, first in enumerate(left):
        for second in left[index + 1 :]:
            if first["form"] != second["form"]:
                continue
            reasons = []
            ratio = 0.0
            if family(first["name"]) and family(first["name"]) == family(second["name"]):
                reasons.append("name")
            triples = (_triples(first["text"]), _triples(second["text"]))
            if all(triples) and min(map(len, triples)) / max(map(len, triples)) >= SIMILAR:
                ratio = len(triples[0] & triples[1]) / len(triples[0] | triples[1])
                if ratio >= SIMILAR:
                    reasons.append("text")
            if reasons:
                candidates.append((-len(reasons), -ratio, first["key"], second["key"], first, second, reasons, ratio))
    candidates.sort(key=lambda item: item[:4])
    pairs, refused, used = [], [], set()
    for *_order, first, second, reasons, ratio in candidates:
        if first["key"] in used or second["key"] in used:
            continue
        keep, other = (
            (first, second)
            if (_last(first, usage), len(first["files"]), second["key"])
            >= (_last(second, usage), len(second["files"]), first["key"])
            else (second, first)
        )
        conflicts = sorted(
            relative
            for relative, digest in other["files"].items()
            if (relative in keep["files"] and keep["files"][relative] != digest)
            or (relative not in keep["files"] and (keep["folder"] / relative).exists())
        )
        if conflicts:
            refused.append({"keep": keep["key"], "other": other["key"], "reason": "file_conflict", "files": conflicts})
            continue
        if _archive_path(root, other).exists():
            refused.append({"keep": keep["key"], "other": other["key"], "reason": "archive_exists", "files": []})
            continue
        used.update((keep["key"], other["key"]))
        pairs.append(
            {
                "keep": keep["key"],
                "other": other["key"],
                "keep_name": keep["name"],
                "other_name": other["name"],
                "keep_title": keep["title"],
                "other_title": other["title"],
                "form": keep["form"],
                "reasons": reasons,
                "similarity": round(ratio, 3),
                "files": sorted(relative for relative in other["files"] if relative not in keep["files"]),
                "_keep": keep,
                "_other": other,
            }
        )
    return {"pairs": pairs, "skipped": skipped, "refused": refused}


def public(pair: dict) -> dict:
    """A pair as the API says it (without what `propose` reads from the disk)."""
    return {key: value for key, value in pair.items() if not key.startswith("_")}


def _why(pair: dict) -> str:
    parts = []
    if "name" in pair["reasons"]:
        parts.append(_t("les noms se ressemblent"))
    if "text" in pair["reasons"]:
        parts.append(_t("les textes sont presque identiques ({} %)").format(round(pair["similarity"] * 100)))
    return " ; ".join(parts)


def propose(pair: dict) -> dict:
    """Files a consolidation as a `skill_merge` proposal (ValueError when it cannot become one: a secret in the text)."""
    from . import proposals

    keep, other = pair["_keep"], pair["_other"]
    merged = merged_text(keep["text"], other["text"], other["title"])
    text = _t("Fusionner « {} » ({}) dans « {} » ({}) : {}. La première est archivée, rien n'est supprimé.").format(
        other["title"], other["name"], keep["title"], keep["name"], _why(pair)
    )
    if pair["files"]:
        text += " " + _t("{} fichier(s) repris.").format(len(pair["files"]))
    return proposals.propose(
        KIND,
        {"skill": keep["key"], "other": other["key"]},
        {
            "text": text,
            "skill_text": merged,
            "keep_sha": _sha(keep["path"].read_bytes()),
            "other_sha": _sha(other["path"].read_bytes()),
            "keep_files": keep["files"],
            "other_files": other["files"],
        },
        evidence={"reasons": pair["reasons"], "similarity": pair["similarity"], "files": pair["files"]},
        origin="observed",
        confidence=max(pair["similarity"], 0.5),
        job="curator",
    )


def check_proposal(target: dict, change: dict) -> None:
    """What a stored `skill_merge` proposal must hold (called when it is filed). Raises ValueError."""
    keep, other = str(target.get("skill", "")), str(target.get("other", ""))
    same_form = (FLAT_KEY.match(keep) and FLAT_KEY.match(other)) or (FOLDER_KEY.match(keep) and FOLDER_KEY.match(other))
    if not same_form or keep.lower() == other.lower():
        raise ValueError(_t("Une fusion réunit deux skills de même forme, différentes."))
    text = change.get("skill_text")
    if not isinstance(text, str) or not text.strip() or len(text) > 60000:
        raise ValueError(_t("Le texte de la skill est vide ou trop long (60 000 caractères au plus)."))


def _path(root: Path, key: str) -> Path:
    if not (FLAT_KEY.match(key) or FOLDER_KEY.match(key)):
        raise ValueError(_t("Une fusion réunit deux skills de même forme, différentes."))
    path = root
    for part in key.split("/"):
        # the key is lower case on Windows: the folder says how the name is really written (a rewrite must keep it)
        try:
            names = [entry.name for entry in path.iterdir()]
        except OSError:
            names = []
        path = path / (part if part in names else next((n for n in names if n.lower() == part.lower()), part))
    return path


def _put(path: Path, data: bytes) -> None:
    from . import storage

    tmp = path.with_name(path.name + ".restore.tmp")
    tmp.write_bytes(data)
    storage.replace_file(tmp, path)


def _make_parents(destination: Path, stop: Path) -> list[Path]:
    """Creates the missing folders above `destination` (up to `stop`, exclusive); returns them, the topmost first."""
    missing = []
    parent = destination.parent
    while parent != stop and not parent.exists():
        missing.append(parent)
        parent = parent.parent
    destination.parent.mkdir(parents=True, exist_ok=True)
    return missing[::-1]


def _moved(source: Path, target: Path) -> None:
    if not source.exists():
        raise ValueError(_t("Fichier introuvable : {}").format(source.name))
    if target.exists():
        raise ValueError(_t("{} existe déjà : rien n'est déplacé.").format(target.name))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))


def _current_files(path: Path, form: str) -> dict:
    if form != "folder":
        return {}
    files, reason = _files(path.parent)
    if reason:
        raise ValueError(_t("Le dossier de la skill a changé depuis la proposition : rien n'est fait."))
    return files


def merge(found: dict, text: str | None = None) -> dict:
    """An accepted `skill_merge` proposal (the person's own validation; `text` is the merged text edited first).

    Nothing is done unless both skills are as they were when it was proposed (unlocked, same bytes, same files, no
    clash). Then, in order: the files are copied, the text written, the other skill archived, the version recorded; a
    failure rolls the first steps back. Returns what undoing needs."""
    from . import curator, storage

    root = Path(_context.root())
    target, change = found["target"], found["change"]
    keep_key, other_key = target["skill"], target["other"]
    keep_path, other_path = _path(root, keep_key), _path(root, other_key)
    form = "folder" if FOLDER_KEY.match(keep_key) else "file"
    for key in (keep_key, other_key):
        if skill_versions.locked(key):
            raise ValueError(_t("La skill {} est verrouillée : le curateur ne la fusionne pas.").format(key))
    try:
        keep_bytes, other_bytes = keep_path.read_bytes(), other_path.read_bytes()
    except OSError as error:
        raise ValueError(_t("Fichier introuvable : {}").format(error.filename or "")) from error
    changed = _t("La skill {} a changé depuis la proposition : rien n'est fait.")
    if _sha(keep_bytes) != change.get("keep_sha"):
        raise ValueError(changed.format(keep_key))
    if _sha(other_bytes) != change.get("other_sha"):
        raise ValueError(changed.format(other_key))
    keep_files, other_files = _current_files(keep_path, form), _current_files(other_path, form)
    if keep_files != change.get("keep_files", {}) or other_files != change.get("other_files", {}):
        raise ValueError(_t("Les fichiers de la skill ont changé depuis la proposition : rien n'est fait."))
    copy = sorted(relative for relative in other_files if relative not in keep_files)
    for relative in other_files:
        if relative in keep_files and keep_files[relative] != other_files[relative]:
            raise ValueError(
                _t("Le fichier {} existe dans les deux skills avec un contenu différent.").format(relative)
            )
    for relative in copy:
        if (keep_path.parent / relative).exists():
            raise ValueError(_t("{} existe déjà : rien n'est déplacé.").format(relative))
    other = {"form": form, "name": other_path.name if form == "file" else other_path.parent.name}
    archive_to = _archive_path(root, other)
    if archive_to.exists():
        raise ValueError(_t("{} existe déjà : rien n'est déplacé.").format(archive_to.name))
    final = text if text is not None else change.get("skill_text", "")
    if not isinstance(final, str) or not final.strip() or len(final) > 60000:
        raise ValueError(_t("Le texte de la skill est vide ou trop long (60 000 caractères au plus)."))
    if secret_detector.contains(final):
        raise ValueError(
            _t(
                "Ce texte contient ce qui ressemble à une clé : il ne devient pas une proposition (range-la dans les secrets)."
            )
        )
    if invisible_text.count(final):
        raise ValueError(
            _t("Le brouillon contient {} caractère(s) invisible(s) : ils peuvent cacher des consignes.").format(
                invisible_text.count(final)
            )
        )
    copied: dict = {}
    made: list[Path] = []
    written = False
    try:
        for relative in copy:
            destination = keep_path.parent / relative
            made += _make_parents(destination, keep_path.parent)
            shutil.copy2(other_path.parent / relative, destination)
            copied[relative] = other_files[relative]
        storage.write_atomic(keep_path, final)
        written = True
        after = keep_path.read_bytes()
        if form == "file":
            curator.archive(other_key)
        else:
            _moved(other_path.parent, archive_to)
    except Exception:
        if written:
            _put(keep_path, keep_bytes)
        for relative in copied:
            (keep_path.parent / relative).unlink(missing_ok=True)
        for folder in reversed(made):
            try:
                folder.rmdir()
            except OSError:
                pass
        raise
    skill_versions.record(
        keep_path, _text_of(keep_bytes), _text_of(after), author="user", source="proposal:" + found["id"]
    )
    return {
        "skill": keep_key,
        "other": other_key,
        "form": form,
        "before": base64.b64encode(keep_bytes).decode("ascii"),
        "after_sha": _sha(after),
        "copied": copied,
        "made": [folder.relative_to(keep_path.parent).as_posix() for folder in made],
        "archived": archive_to.relative_to(root).as_posix(),
    }


def unmerge(found: dict) -> None:
    """An undone `skill_merge` proposal: the kept skill gets its bytes back, the files it received go (an edited one
    stays and stops the undo), the other skill comes back. ValueError, with nothing done, when the kept skill changed
    since the merge, a received file was edited, or the other skill cannot come back."""
    from . import curator

    root = Path(_context.root())
    result = found["result"]
    keep_path, other_key = _path(root, result["skill"]), result["other"]
    other_path = _path(root, other_key)
    form = result["form"]
    try:
        current = keep_path.read_bytes()
    except OSError as error:
        raise ValueError(_t("Fichier introuvable : {}").format(keep_path.name)) from error
    if _sha(current) != result["after_sha"]:
        raise ValueError(_t("La skill {} a changé depuis : elle n'est pas supprimée.").format(result["skill"]))
    for relative, digest in result["copied"].items():
        file = keep_path.parent / relative
        if file.exists() and (not file.is_file() or _sha(file.read_bytes()) != digest):
            raise ValueError(_t("Le fichier {} a changé depuis la fusion : rien n'est défait.").format(relative))
    archived = root / result["archived"]
    if not archived.exists():
        raise ValueError(_t("Fichier introuvable : {}").format(archived.name))
    restore = other_path if form == "file" else other_path.parent
    if restore.exists():
        raise ValueError(_t("{} existe déjà : rien n'est déplacé.").format(restore.name))
    if form == "file":
        curator.unarchive(other_key)
    else:
        _moved(archived, restore)
    before = base64.b64decode(result["before"])
    for relative in result["copied"]:
        (keep_path.parent / relative).unlink(missing_ok=True)
    for relative in reversed(result["made"]):
        try:
            os.rmdir(keep_path.parent / relative)
        except OSError:
            pass
    _put(keep_path, before)
    skill_versions.record(
        keep_path, _text_of(current), _text_of(before), author="user", source="proposal:" + found["id"]
    )
