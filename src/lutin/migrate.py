"""Take the data of another assistant into Lutin: conversations, memory, skills, settings, as chosen, overwriting
nothing without saying so.

The source is the **folder of the old assistant** (the one holding `donnees/` and `memoire/`; the skills are read from
`skills/` next to it or from the folder given) or a **.zip archive** (a Lutin backup, or a zip of those folders). Before
any write, the current state of Lutin is kept in a zip `donnees/import/avant-import-<date>.zip`.

Rules: a conversation already present is not touched (unless `ecraser`); a memory that differs from Lutin's is put
beside it (`CONTEXTE.importe-<date>.md`), never over it; for the settings, never the model (it may not be installed) nor
the automatic approvals (it is up to you to give them again); an archive that would leave its folders is refused.

"""

import contextlib
import io
import json
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from . import backup
from . import workspaces as workspaces_module
from .config import replace_retrying
from .i18n import t as _t

CATEGORIES = ("conversations", "memoire", "skills", "reglages")
SETTINGS_TAKEN = (
    "num_ctx",
    "temperature",
    "reflexion",
    "mode",
    "num_predict",
    "tours_max",
    "web",
    "top_p",
    "top_k",
    "min_p",
    "repeat_penalty",
    "garde_ressources",
    "seuil_ram_go",
    "seuil_disque_go",
    "plafond_donnees_go",
    "limite_ram_commande_go",
    "liberer_si_comfy",
    "rappels_auto",
    "num_thread",
    "garde_min",
)
SETTINGS_NEVER = ("modele", "auto_ecriture", "auto_commandes", "avance")
RE_ID = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
RE_MD_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,100}\.md$")
CONVERSATION_MAX = 50_000_000
MEMORY_MAX = 1_000_000
ARCHIVE_MAX = 2 * 1024**3
MAX_MEMBERS = 100_000
MEMORY_TEMPLATE = ("CONTEXTE.md", "MEMOIRE.md")


class MigrationError(ValueError):
    pass


def _first_folder(*candidates):
    return next((Path(c) for c in candidates if c and Path(c).is_dir()), None)


# where the old assistant keeps its donnees/ and memoire/ folders inside a project
PROJECT_NAMES = (
    "assistant",
    "lutin",
    "Lutin",
)


def _contains_data(d):
    d = Path(d)
    return any((d / n).is_dir() for n in ("donnees", "memoire")) or (d / "conversations").is_dir()


def _child_with_data(base):
    """The subfolder of `base` that holds donnees/ or memoire/ (the usual names first), or None."""
    try:
        children = [e for e in Path(base).iterdir() if e.is_dir()]
    except OSError:
        return None
    for name in PROJECT_NAMES:
        for e in children:
            if e.name == name and _contains_data(e):
                return e
    return next((e for e in sorted(children) if _contains_data(e)), None)


def locate(source, skills_folder=None):
    """Where the data is, from what the person indicated.

    They may have given the assistant folder (donnees/ and memoire/ inside; skills/ inside or beside), the PROJECT
    folder that contains it (assistant/ inside), or directly donnees/, memoire/ or skills/. Returns (donnees, memoire,
    skills, the assistant folder retained); absent folders are None.

    """
    base = Path(source)
    if (base / "conversations").is_dir() and not (base / "donnees").is_dir():  # donnees/ itself
        b = base.parent
        return base, _first_folder(b / "memoire"), _first_folder(skills_folder, b / "skills", b.parent / "skills"), b
    if base.name.lower() == "memoire" or (
        any((base / n).is_file() for n in MEMORY_TEMPLATE) and not _contains_data(base)
    ):  # memoire/ itself
        b = base.parent
        return _first_folder(b / "donnees"), base, _first_folder(skills_folder, b / "skills", b.parent / "skills"), b
    if base.name.lower() == "skills" and not _contains_data(base):  # skills/ itself: the assistant is a neighbour
        neighbour = _child_with_data(base.parent)
        b = neighbour or base.parent
        return (
            (_first_folder(b / "donnees") if neighbour else None),
            (_first_folder(b / "memoire") if neighbour else None),
            _first_folder(skills_folder, base),
            b,
        )
    b = base
    if not _contains_data(base):  # the project that contains the assistant
        b = _child_with_data(base) or base
    return (
        _first_folder(b / "donnees"),
        _first_folder(b / "memoire"),
        _first_folder(skills_folder, b / "skills", b.parent / "skills"),
        b,
    )


def _extract(archive, destination):
    """Extract only what can be taken over (donnees/conversations/*.json, donnees/reglages.json, memoire/*.md,
    skills/*.md), after checking everything."""
    try:
        z = zipfile.ZipFile(archive)
    except (zipfile.BadZipFile, OSError) as e:
        raise MigrationError(_t("Cette archive n'est pas lisible : {}").format(e)) from e
    with z:
        infos = z.infolist()
        if len(infos) > MAX_MEMBERS or sum(i.file_size for i in infos) > ARCHIVE_MAX:
            raise MigrationError(_t("Archive trop grande."))
        for i in infos:
            n = i.filename.replace("\\", "/")
            if n.startswith("/") or ".." in n.split("/") or re.match(r"^[A-Za-z]:", n):
                raise MigrationError(_t("Archive refusée : « {} » sortirait de ses dossiers.").format(i.filename))
        for i in infos:
            n = i.filename.replace("\\", "/")
            if i.is_dir() or not (
                re.match(r"^donnees/conversations/[^/]+\.json$", n)
                or n == "donnees/reglages.json"
                or re.match(r"^(memoire|skills)/[^/]+\.md$", n)
            ):
                continue
            target = Path(destination) / n
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


@contextlib.contextmanager
def open_source(source, skills_folder=None):
    """Yield the detection of what the source contains: {conversations, memoire, skills, reglages} (lists of paths on
    disk, valid during the `with`)."""
    source = Path(str(source).strip().strip('"')).expanduser()
    finished, value = workspaces_module.with_timeout(lambda: source.is_file())
    if finished is None:
        raise MigrationError(
            _t(
                "Le dossier « {} » ne répond pas (plus de {} s) : un partage réseau éteint, un disque déconnecté ?"
            ).format(source, workspaces_module.DISK_TIMEOUT_S)
        )
    # not an archive: a folder, which must exist and be readable (precise message for a network share)
    if not (finished and value):
        reason = workspaces_module.diagnostic(source)
        if reason:
            raise MigrationError(reason)
    cleanup = None
    try:
        if source.is_file():
            if source.suffix.lower() != ".zip":
                raise MigrationError(_t("Donne le dossier de l'ancien assistant, ou une archive .zip."))
            cleanup = tempfile.TemporaryDirectory(prefix="lutin-reprise-")
            _extract(source, cleanup.name)
            base = Path(cleanup.name)
            data, memory = base / "donnees", base / "memoire"
            skills = _first_folder(skills_folder, base / "skills")
        else:
            data, memory, skills, base = locate(source, skills_folder)
        conv = (
            sorted(p for p in (data / "conversations").glob("*.json") if p.is_file())
            if data and (data / "conversations").is_dir()
            else []
        )
        mem = sorted(p for p in memory.glob("*.md") if p.is_file()) if memory and Path(memory).is_dir() else []
        sk = sorted(p for p in skills.glob("*.md") if p.is_file()) if skills else []
        reg = data / "reglages.json" if data and (data / "reglages.json").is_file() else None
        d = {
            "conversations": conv,
            "memoire": mem,
            "skills": sk,
            "reglages": reg,
            "origine": str(source),
            "dossier_utilise": str(base),
            "dossier_skills": str(skills) if skills else "",
        }
        if not (conv or mem or sk or reg):
            raise MigrationError(
                _t("Rien à reprendre dans {} (il faut des dossiers donnees/ et memoire/, ou des skills).").format(
                    source
                )
            )
        yield d
    finally:
        if cleanup:
            cleanup.cleanup()


def describe(d):
    """What the detection found, for display: {conversations: n, memoire: [names], skills: n, reglages: bool}."""
    return {
        "conversations": len(d["conversations"]),
        "memoire": [p.name for p in d["memoire"]],
        "skills": len(d["skills"]),
        "reglages": bool(d["reglages"]),
    }


def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    replace_retrying(tmp, path)


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _memory_templates():
    """The starting texts of Lutin (French and English): a memory identical to them was never touched, so it can be
    replaced without losing anything."""
    base = Path(__file__).resolve().parent / "data"
    output = {}
    for name in MEMORY_TEMPLATE:
        output[name] = [p.read_text(encoding="utf-8").strip() for p in (base / name, base / "en" / name) if p.is_file()]
    return output


def _import_conversations(d, folders, ecraser, workspaces, report):
    dest = Path(folders["donnees"]) / "conversations"
    ok = skipped = invalid = 0
    for src in d["conversations"]:
        if src.stat().st_size > CONVERSATION_MAX:
            invalid += 1
            continue
        c = _read_json(src)
        if not isinstance(c, dict) or not isinstance(c.get("messages"), list) or not RE_ID.match(str(c.get("id", ""))):
            invalid += 1
            continue
        target = dest / (str(c["id"]) + ".json")
        if target.exists() and not ecraser:
            skipped += 1
            continue
        # refers to file backups of the old assistant, absent here
        c.pop("annulable", None)
        if c.get("travail") and c["travail"] not in workspaces:
            # a working folder that does not exist here: the conversation will take the active folder on first use
            c.pop("travail")
        _write(target, json.dumps(c, ensure_ascii=False))
        ok += 1
    report["conversations"] = {"importees": ok, "deja_presentes": skipped, "illisibles": invalid}


def _import_memory(d, folders, ecraser, report):
    dest = Path(folders["memoire"])
    templates = _memory_templates()
    stamp = time.strftime("%Y%m%d")
    placed, aside, identical = [], [], []
    for src in d["memoire"]:
        if src.stat().st_size > MEMORY_MAX:
            continue
        text = src.read_text(encoding="utf-8-sig", errors="replace")
        target = dest / src.name
        if not target.exists():
            _write(target, text)
            placed.append(src.name)
            continue
        current = target.read_text(encoding="utf-8-sig", errors="replace")
        if current.strip() == text.strip():
            identical.append(src.name)
        elif ecraser or current.strip() in templates.get(src.name, []):
            _write(target, text)
            placed.append(src.name)
        else:
            _write(dest / f"{src.stem}.importe-{stamp}.md", text)
            aside.append(f"{src.stem}.importe-{stamp}.md")
    report["memoire"] = {"posees": placed, "a_cote": aside, "identiques": identical}


def is_claude_project(folder):
    return (Path(folder) / "CLAUDE.md").is_file() or (Path(folder) / ".claude").is_dir()


def _import_skills(d, racine_travail, ecraser, report):
    dest = Path(racine_travail) / "skills"
    ok, skipped, refused = [], [], []
    for src in d["skills"]:
        if not RE_MD_NAME.match(src.name) or src.stat().st_size > MEMORY_MAX:
            refused.append(src.name)
            continue
        if (dest / src.name).exists() and not ecraser:
            skipped.append(src.name)
            continue
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest / src.name)
        ok.append(src.name)
    report["skills"] = {
        "importes": ok,
        "deja_presents": skipped,
        "refuses": refused,
        "dossier": str(dest),
        "projet_claude": bool(ok) and is_claude_project(racine_travail),
    }


def _import_settings(d, folders, report):
    previous = _read_json(d["reglages"])
    if not isinstance(previous, dict):
        report["reglages"] = {"repris": [], "laisses": []}
        return
    path = Path(folders["donnees"]) / "reglages.json"
    current = _read_json(path) if path.is_file() else {}
    current = current if isinstance(current, dict) else {}
    taken = [k for k in SETTINGS_TAKEN if k in previous]
    for k in taken:
        current[k] = previous[k]
    if taken:
        _write(path, json.dumps(current, ensure_ascii=False, indent=1))
    report["reglages"] = {"repris": taken, "laisses": [k for k in SETTINGS_NEVER if k in previous]}


def import_all(d, folders, choices, racine_travail=None, ecraser=False, workspaces=()):
    """Take over the categories of `choices` (a subset of CATEGORIES).

    `folders`: Lutin's {config, donnees, memoire}; `racine_travail`: where to put the skills; `workspaces`: identifiers
    of known working folders. Returns a report. A zip of the current state is kept first.
    """
    choices = [c for c in CATEGORIES if c in set(choices)]
    if not choices:
        raise MigrationError(_t("Rien n'est choisi."))
    if "skills" in choices and not racine_travail:
        # before writing anything: no half import
        raise MigrationError(_t("Pas de dossier de travail actif pour y poser les skills."))
    report = {"choix": choices}
    backup_path = Path(folders["donnees"]) / "import" / "avant-import-{}.zip".format(time.strftime("%Y%m%d-%H%M%S"))
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    backup.export({k: folders.get(k) for k in ("config", "donnees", "memoire")}, buffer)
    backup_path.write_bytes(buffer.getvalue())
    report["sauvegarde"] = str(backup_path)
    if "conversations" in choices:
        _import_conversations(d, folders, ecraser, set(workspaces), report)
    if "memoire" in choices:
        _import_memory(d, folders, ecraser, report)
    if "skills" in choices:
        _import_skills(d, racine_travail, ecraser, report)
    if "reglages" in choices and d["reglages"]:
        _import_settings(d, folders, report)
    return report


def to_migrate(d, data, memory, skills_folders=()):
    """What the source contains and Lutin does not have yet: {conversations, memoire, skills} (counts).

    Used to stop offering the import once it is done: a conversation already present, a memory identical to its own (or
    already put beside it under an « .importe- » name), a skill already in one of the given folders, do not count.
    """
    from . import store

    # 0.x files not imported yet, and the store (ADR 0017)
    present = {p.stem for p in (Path(data) / "conversations").glob("*.json")} | set(store.ids())
    conv = sum(1 for p in d["conversations"] if p.stem not in present)
    mem = 0
    for src in d["memoire"]:
        try:
            text = src.read_text(encoding="utf-8-sig", errors="replace").strip()
            target = Path(memory) / src.name
            if not target.exists() or (
                target.read_text(encoding="utf-8-sig", errors="replace").strip() != text
                and not any(
                    a.read_text(encoding="utf-8-sig", errors="replace").strip() == text
                    for a in Path(memory).glob(src.stem + ".importe-*.md")
                )
            ):
                mem += 1
        except OSError:
            continue
    sk = sum(1 for s in d["skills"] if not any((Path(folder) / s.name).exists() for folder in skills_folders))
    return {"conversations": conv, "memoire": mem, "skills": sk}


def summary(report):
    """The report as readable lines."""
    lines = []
    c = report.get("conversations")
    if c:
        lines.append(
            _t("Conversations : {} reprises, {} déjà présentes, {} illisibles.").format(
                c["importees"], c["deja_presentes"], c["illisibles"]
            )
        )
    m = report.get("memoire")
    if m:
        lines.append(
            _t("Mémoire : {} posés, {} mis à côté (ton fichier actuel est différent), {} identiques.").format(
                len(m["posees"]), len(m["a_cote"]), len(m["identiques"])
            )
        )
        lines.extend("  → " + n for n in m["a_cote"])
    s = report.get("skills")
    if s:
        lines.append(
            _t("Skills : {} repris dans {}, {} déjà présents, {} refusés.").format(
                len(s["importes"]), s["dossier"], len(s["deja_presents"]), len(s["refuses"])
            )
        )
        if s.get("projet_claude"):
            lines.append(
                _t(
                    "Attention : ce dossier est un projet Claude, les skills y ont été ajoutés (dossier skills/). Pour les en retirer, supprime-les de ce dossier."
                )
            )
    r = report.get("reglages")
    if r:
        lines.append(
            _t("Réglages : {} repris.").format(len(r["repris"]))
            + (
                (" " + _t("Non repris, à redonner toi-même : {}.").format(", ".join(r["laisses"])))
                if r["laisses"]
                else ""
            )
        )
    lines.append(_t("Avant l'import, l'état de Lutin a été gardé dans : {}").format(report["sauvegarde"]))
    return lines
