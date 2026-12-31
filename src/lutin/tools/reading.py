"""Reading tools: list a folder, read a file with its line numbers (documents through text extraction), read several
files in one call."""

import json
import re

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .paths import path_hint, rel, safe_path


def list_tool(dossier="."):
    """List a project folder: sub-folders first, files with their size, technical folders flagged as ignored."""
    d = safe_path(dossier)
    if not d.exists():
        # said as it is: a model told « not a folder » looked for it elsewhere instead of writing in it
        above = next(p for p in d.parents if p.is_dir())
        there = list_tool(rel(above)).split("\n")
        return _t(
            "(le dossier {} n'existe pas ; il se crée tout seul au premier fichier que tu y écris. Dans {} il y a :)\n{}"
        ).format(rel(d), rel(above), "\n".join(there[:40]))
    if not d.is_dir():
        raise _m.ToolError(_t("Ce n'est pas un dossier : ") + rel(d) + path_hint())
    entries = []
    for f in sorted(d.iterdir(), key=lambda x: (x.is_file(), x.name.lower())):
        if f.name in _m.IGNORED_FOLDERS or (f.is_dir() and _m.path_ignored(f)):
            entries.append(f.name + _t("/  (volumineux ou technique : ignoré)"))
        elif f.is_dir():
            entries.append(f.name + "/")
        else:
            entries.append(f"{f.name}  ({f.stat().st_size} octets)")
        if len(entries) >= 300:
            entries.append(_t("... (liste coupée)"))
            break
    return "\n".join(entries) or _t("(dossier vide)")


def formats_reminder():
    """The extensions that `lire` reads through text extraction (PDF, Word, LibreOffice, PowerPoint, Excel)."""
    return (".pdf", ".docx", ".odt", ".ods", ".odp", ".pptx", ".xlsx")


def read_tool(path, debut=1, fin=None, limite=None):
    """Read a text file with its line numbers.

    `limite` is the most characters to return (the share of the window left to a tool result), else READ_MAX.
    """
    f = safe_path(path)
    if not f.is_file():
        raise _m.ToolError(_t("Fichier introuvable : ") + rel(f) + path_hint())
    from .. import curator

    curator.note_use(f)  # a skill read is a skill used (A-3)
    if f.suffix.lower() in formats_reminder():
        from .. import text_extraction, recall

        try:
            lines = "\n\n".join(
                (f"## {title}\n\n" if title else "") + content for title, content in recall.document_parts(f)
            ).splitlines()
        except text_extraction.ExtractionError as e:
            raise _m.ToolError(str(e)) from e
    elif f.stat().st_size > 6_000_000:
        raise _m.ToolError(_t("Fichier trop gros pour être lu (plus de 6 Mo)."))
    else:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    debut = max(1, int(debut or 1))
    fin = int(fin) if fin else len(lines)
    excerpt = lines[debut - 1 : fin]
    # limite: the share of the window left to a result (ADR 0019), counted as in the request (JSON escapes included);
    # without it, READ_MAX
    cap = min(_m.READ_MAX, int(limite)) if limite else _m.READ_MAX
    cost = (lambda x: len(json.dumps(x, ensure_ascii=False))) if limite else (lambda x: len(x) + 1)
    output, total, cut_at = [], 0, None
    for i, line in enumerate(excerpt, debut):
        numbered_line = f"{i}\t{line}"
        total += cost(numbered_line)
        if total > cap:
            # a single line longer than the limit: keep its start, otherwise the continuation would point to this same
            # line forever
            if not output:
                output.append(
                    numbered_line[: max(80, cap - 120)] + _t(" … (ligne coupée : {} caractères)").format(len(line))
                )
                i += 1
            cut_at = i
            break
        output.append(numbered_line)
    read_count = len(output)
    if cut_at is not None and cut_at <= len(lines):
        output.append(_t("... (coupé : demande la suite avec debut={})").format(cut_at))
    return _t("{} : lignes {} à {} sur {}\n").format(rel(f), debut, debut + read_count - 1, len(lines)) + "\n".join(
        output
    )


def read_many_tool(fichiers, limite=None):
    """Read up to 6 files (or pieces of files) in one call.

    `limite` is the most characters for the whole call (shared between the files).
    """
    if isinstance(fichiers, str):
        try:
            fichiers = json.loads(fichiers)
        except ValueError:
            fichiers = [p.strip() for p in re.split(r"[,\n]", fichiers) if p.strip()]
    if not isinstance(fichiers, list) or not fichiers:
        raise _m.ToolError(
            _t('« fichiers » doit être une liste de chemins ou de {"chemin": ..., "debut": ..., "fin": ...}.')
        )
    outputs = []
    part = max(300, int(limite) // min(6, len(fichiers)) - 40) if limite else None
    for item in fichiers[:6]:
        if isinstance(item, str):
            item = {"chemin": item}
        if not isinstance(item, dict):
            continue
        try:
            result = read_tool(item.get("chemin"), item.get("debut"), item.get("fin"), part)
        except _m.ToolError as error:
            result = "Erreur : " + str(error)
        outputs.append(
            result
            if len(result) <= 3500
            else result[:3500] + _t("\n[... coupé : relis ce fichier seul avec debut/fin pour la suite]")
        )
    return "\n\n=====\n\n".join(outputs) + (
        _t("\n\n(6 fichiers au plus par appel : les suivants ne sont pas lus)") if len(fichiers) > 6 else ""
    )
