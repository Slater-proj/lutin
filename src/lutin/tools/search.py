"""Search tools: walk the text files of the project, search a pattern, find where a name is defined and used."""

import fnmatch
import os
import re
import time
from pathlib import Path

from .. import app_context as _context
from .. import fs_guard
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .paths import rel, safe_path


BINARY_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".safetensors",
    ".zip",
    ".mp4",
    ".wav",
    ".mp3",
    ".pyc",
    ".gguf",
    ".ckpt",
    ".pt",
    ".exe",
    ".dll",
    ".pdf",
)


def walk_files(d, filtre=""):
    """The text files under `d` (no technical folders, no binaries), in order.

    `filtre`: file-name patterns separated by commas ("*.py,*.js").
    """
    patterns = [p.strip().lower() for p in str(filtre or "").split(",") if p.strip()]
    if not d.is_dir():
        yield d
        return
    project = _context.root()
    for root, subfolders, names in os.walk(str(d)):
        # do not descend into technical folders, nor into a folder link or junction (out of the project, or a loop)
        subfolders[:] = sorted(
            s
            for s in subfolders
            if s not in _m.IGNORED_FOLDERS
            and not _m.path_ignored(Path(root) / s)
            and not fs_guard.skipped_in_walk(Path(root) / s, project)
        )
        for name in sorted(names):
            if patterns and not any(fnmatch.fnmatch(name.lower(), p) for p in patterns):
                continue
            f = Path(root) / name
            if f.suffix.lower() in BINARY_EXTENSIONS or _m.path_ignored(f) or fs_guard.skipped_in_walk(f, project):
                continue
            yield f


def search_tool(motif, dossier=".", contexte=0, fichiers=""):
    """Search a regular expression in the project's text files; `contexte` lines (0 to 5) are shown around each hit."""
    d = safe_path(dossier)
    try:
        regex = re.compile(str(motif), re.I)
    except re.error as error:
        raise _m.ToolError(_t("Expression régulière invalide : ") + str(error)) from None
    try:
        contexte = max(0, min(5, int(contexte or 0)))
    except (TypeError, ValueError):
        contexte = 0
    output, match_count, named = [], 0, []
    deadline = time.time() + _m.SEARCH_TIMEOUT
    for f in walk_files(d, fichiers):
        if time.time() > deadline:
            output.append(_t("... (recherche arrêtée après {} s : précise le dossier)").format(_m.SEARCH_TIMEOUT))
            break
        if len(named) < 5 and regex.search(f.name):
            named.append(rel(f))
        try:
            if not f.is_file() or f.stat().st_size > 2_000_000:
                continue
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        # last line already written for this file
        last_shown = -1
        for i, line in enumerate(lines):
            if not regex.search(line):
                continue
            match_count += 1
            start = max(i - contexte, last_shown + 1)
            if contexte and last_shown >= 0 and start > last_shown + 1:
                output.append("--")
            output.extend(
                "{}{}{}{} {}".format(
                    rel(f),
                    ":" if regex.search(lines[j]) else "-",
                    j + 1,
                    ":" if regex.search(lines[j]) else "-",
                    lines[j].strip()[:200],
                )
                for j in range(start, min(len(lines), i + contexte + 1))
            )
            last_shown = min(len(lines) - 1, i + contexte)
            if match_count >= 80 or len(output) >= 200:
                return "\n".join(output) + _t("\n... (résultats coupés : précise le motif, le dossier ou « fichiers »)")
    if named and not output:
        # A small model looks for a file by its name with this tool, and took « no result » for « no such file ».
        return _t(
            "Aucun fichier ne contient « {} », mais ce nom est celui de : {}. Ouvre le fichier avec l'outil « lire »."
        ).format(motif, ", ".join(named))
    return "\n".join(output) or _t("Aucun résultat.")


def symbols_tool(nom, dossier="."):
    """Where a name (function, class, variable, HTML id) is defined, and where it is used."""
    nom = str(nom or "").strip()
    if not re.match(r"^[\w$.\-]{1,80}$", nom):
        raise _m.ToolError("Nom invalide (lettres, chiffres, _ $ . - seulement).")
    d = safe_path(dossier)
    escaped_name = re.escape(nom)
    definition = re.compile(
        r"^\s*(?:async\s+)?(?:def|class|function)\s+"
        + escaped_name
        + r"\b|^\s*(?:const|let|var)\s+"
        + escaped_name
        + r"\s*=|\bid\s*=\s*[\"']"
        + escaped_name
        + r"[\"']|^\s*"
        + escaped_name
        + r"\s*=(?!=)"
    )
    usage = re.compile(r"(?<![\w$])" + escaped_name + r"(?![\w$])")
    defs, usages, files_using = [], [], set()
    deadline = time.time() + _m.SEARCH_TIMEOUT
    for f in walk_files(d):
        if time.time() > deadline:
            break
        try:
            if not f.is_file() or f.stat().st_size > 2_000_000:
                continue
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            if not usage.search(line):
                continue
            entry = f"{rel(f)}:{i}: {line.strip()[:160]}"
            if definition.search(line):
                defs.append(entry)
            else:
                usages.append(entry)
            files_using.add(rel(f))
    if not defs and not usages:
        return _t("« {} » n'apparaît nulle part.").format(nom)
    result = _t("Définitions ({}) :\n").format(len(defs)) + ("\n".join(defs[:15]) or _t("(aucune trouvée)"))
    result += _t("\n\nUtilisations ({} lignes dans {} fichier(s)) :\n").format(len(usages), len(files_using)) + (
        "\n".join(usages[:40]) or "(aucune)"
    )
    if len(usages) > 40:
        result += _t("\n... ({} autres : précise le dossier)").format(len(usages) - 40)
    return result
