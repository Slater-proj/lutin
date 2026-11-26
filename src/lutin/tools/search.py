"""Search tools: walk the text files of the project, search a pattern, find where a name is defined and used."""

import fnmatch
import os
import re
import time
from pathlib import Path

from .. import core as _m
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
    """Les fichiers texte sous d (sans les dossiers techniques ni les binaires), dans l'ordre. filtre : motifs de noms séparés par des virgules (« *.py,*.js »)."""
    motifs = [p.strip().lower() for p in str(filtre or "").split(",") if p.strip()]
    if not d.is_dir():
        yield d
        return
    for racine, sous, noms in os.walk(str(d)):
        sous[:] = sorted(
            s for s in sous if s not in _m.IGNORED_FOLDERS and not _m.path_ignored(Path(racine) / s)
        )  # on ne descend pas dans les dossiers techniques
        for nom in sorted(noms):
            if motifs and not any(fnmatch.fnmatch(nom.lower(), p) for p in motifs):
                continue
            f = Path(racine) / nom
            if f.suffix.lower() in BINARY_EXTENSIONS or _m.path_ignored(f):
                continue
            yield f


def search_tool(motif, dossier=".", contexte=0, fichiers=""):
    d = safe_path(dossier)
    try:
        re_ = re.compile(str(motif), re.I)
    except re.error as e:
        raise _m.ToolError(_t("Expression régulière invalide : ") + str(e))
    try:
        contexte = max(0, min(5, int(contexte or 0)))
    except (TypeError, ValueError):
        contexte = 0
    sortie, nb_resultats = [], 0
    limite = time.time() + _m.SEARCH_TIMEOUT
    for f in walk_files(d, fichiers):
        if time.time() > limite:
            sortie.append(_t("... (recherche arrêtée après {} s : précise le dossier)").format(_m.SEARCH_TIMEOUT))
            break
        try:
            if not f.is_file() or f.stat().st_size > 2_000_000:
                continue
            lignes = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        affiche = -1  # dernière ligne déjà écrite pour ce fichier
        for i, l in enumerate(lignes):
            if not re_.search(l):
                continue
            nb_resultats += 1
            debut = max(i - contexte, affiche + 1)
            if contexte and affiche >= 0 and debut > affiche + 1:
                sortie.append("--")
            for j in range(debut, min(len(lignes), i + contexte + 1)):
                sortie.append(
                    "{}{}{}{} {}".format(
                        rel(f),
                        ":" if re_.search(lignes[j]) else "-",
                        j + 1,
                        ":" if re_.search(lignes[j]) else "-",
                        lignes[j].strip()[:200],
                    )
                )
            affiche = min(len(lignes) - 1, i + contexte)
            if nb_resultats >= 80 or len(sortie) >= 200:
                return "\n".join(sortie) + _t("\n... (résultats coupés : précise le motif, le dossier ou « fichiers »)")
    return "\n".join(sortie) or _t("Aucun résultat.")


def symbols_tool(nom, dossier="."):
    """Où un nom (fonction, classe, variable, identifiant HTML) est défini, et où il est utilisé."""
    nom = str(nom or "").strip()
    if not re.match(r"^[\w$.\-]{1,80}$", nom):
        raise _m.ToolError("Nom invalide (lettres, chiffres, _ $ . - seulement).")
    d = safe_path(dossier)
    n = re.escape(nom)
    definition = re.compile(
        r"^\s*(?:async\s+)?(?:def|class|function)\s+"
        + n
        + r"\b|^\s*(?:const|let|var)\s+"
        + n
        + r"\s*=|\bid\s*=\s*[\"']"
        + n
        + r"[\"']|^\s*"
        + n
        + r"\s*=(?!=)"
    )
    usage = re.compile(r"(?<![\w$])" + n + r"(?![\w$])")
    defs, usages, fichiers_utilisant = [], [], set()
    limite = time.time() + _m.SEARCH_TIMEOUT
    for f in walk_files(d):
        if time.time() > limite:
            break
        try:
            if not f.is_file() or f.stat().st_size > 2_000_000:
                continue
            lignes = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, l in enumerate(lignes, 1):
            if not usage.search(l):
                continue
            ligne = f"{rel(f)}:{i}: {l.strip()[:160]}"
            if definition.search(l):
                defs.append(ligne)
            else:
                usages.append(ligne)
            fichiers_utilisant.add(rel(f))
    if not defs and not usages:
        return _t("« {} » n'apparaît nulle part.").format(nom)
    res = _t("Définitions ({}) :\n").format(len(defs)) + ("\n".join(defs[:15]) or _t("(aucune trouvée)"))
    res += _t("\n\nUtilisations ({} lignes dans {} fichier(s)) :\n").format(len(usages), len(fichiers_utilisant)) + (
        "\n".join(usages[:40]) or "(aucune)"
    )
    if len(usages) > 40:
        res += _t("\n... ({} autres : précise le dossier)").format(len(usages) - 40)
    return res
