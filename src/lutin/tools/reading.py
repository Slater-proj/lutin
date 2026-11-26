"""Reading tools: list a folder, read a file with its line numbers (documents through text extraction), read several
files in one call."""

import json
import re

from .. import core as _m
from ..i18n import t as _t
from .paths import path_hint, rel, safe_path


def list_tool(dossier="."):
    d = safe_path(dossier)
    if not d.is_dir():
        raise _m.ToolError(_t("Ce n'est pas un dossier : ") + rel(d) + path_hint())
    lignes = []
    for f in sorted(d.iterdir(), key=lambda x: (x.is_file(), x.name.lower())):
        if f.name in _m.IGNORED_FOLDERS or (f.is_dir() and _m.path_ignored(f)):
            lignes.append(f.name + _t("/  (volumineux ou technique : ignoré)"))
        elif f.is_dir():
            lignes.append(f.name + "/")
        else:
            lignes.append(f"{f.name}  ({f.stat().st_size} octets)")
        if len(lignes) >= 300:
            lignes.append(_t("... (liste coupée)"))
            break
    return "\n".join(lignes) or _t("(dossier vide)")


def formats_reminder():
    """Les extensions que `lire` passe par l'extraction de texte (PDF, Word, LibreOffice, PowerPoint, Excel)."""
    return (".pdf", ".docx", ".odt", ".ods", ".odp", ".pptx", ".xlsx")


def read_tool(chemin, debut=1, fin=None, limite=None):
    """Lit un fichier texte avec ses numéros de ligne. limite : caractères au plus (la part de la fenêtre laissée à un résultat d'outil), sinon LECTURE_MAX."""
    f = safe_path(chemin)
    if not f.is_file():
        raise _m.ToolError(_t("Fichier introuvable : ") + rel(f) + path_hint())
    if f.suffix.lower() in formats_reminder():
        from .. import text_extraction, recall

        try:
            texte = "\n\n".join((f"## {t}\n\n" if t else "") + c for t, c in recall.document_parts(f)).splitlines()
        except text_extraction.ExtractionError as e:
            raise _m.ToolError(str(e)) from e
    elif f.stat().st_size > 6_000_000:
        raise _m.ToolError(_t("Fichier trop gros pour être lu (plus de 6 Mo)."))
    else:
        texte = f.read_text(encoding="utf-8", errors="replace").splitlines()
    debut = max(1, int(debut or 1))
    fin = int(fin) if fin else len(texte)
    extrait = texte[debut - 1 : fin]
    # limite : la part de la fenêtre laissée à un résultat (ADR 0019), comptée comme dans la requête (échappements JSON compris) ; sans elle, LECTURE_MAX
    plafond = min(_m.READ_MAX, int(limite)) if limite else _m.READ_MAX
    cout = (lambda x: len(json.dumps(x, ensure_ascii=False))) if limite else (lambda x: len(x) + 1)
    sortie, n, coupe = [], 0, None
    for i, l in enumerate(extrait, debut):
        ligne = f"{i}\t{l}"
        n += cout(ligne)
        if n > plafond:
            if not sortie:  # une seule ligne plus longue que la limite : son début, sinon la suite renverrait à cette même ligne sans fin
                sortie.append(ligne[: max(80, plafond - 120)] + _t(" … (ligne coupée : {} caractères)").format(len(l)))
                i += 1
            coupe = i
            break
        sortie.append(ligne)
    lues = len(sortie)
    if coupe is not None and coupe <= len(texte):
        sortie.append(_t("... (coupé : demande la suite avec debut={})").format(coupe))
    return _t("{} : lignes {} à {} sur {}\n").format(rel(f), debut, debut + lues - 1, len(texte)) + "\n".join(sortie)


def read_many_tool(fichiers, limite=None):
    """Lit jusqu'à 6 fichiers (ou morceaux de fichiers) en un seul appel. limite : caractères au plus pour l'ensemble (partagés entre les fichiers)."""
    if isinstance(fichiers, str):
        try:
            fichiers = json.loads(fichiers)
        except ValueError:
            fichiers = [p.strip() for p in re.split(r"[,\n]", fichiers) if p.strip()]
    if not isinstance(fichiers, list) or not fichiers:
        raise _m.ToolError(
            _t('« fichiers » doit être une liste de chemins ou de {"chemin": ..., "debut": ..., "fin": ...}.')
        )
    sorties = []
    part = max(300, int(limite) // min(6, len(fichiers)) - 40) if limite else None
    for x in fichiers[:6]:
        if isinstance(x, str):
            x = {"chemin": x}
        if not isinstance(x, dict):
            continue
        try:
            s = read_tool(x.get("chemin"), x.get("debut"), x.get("fin"), part)
        except _m.ToolError as e:
            s = "Erreur : " + str(e)
        sorties.append(
            s if len(s) <= 3500 else s[:3500] + _t("\n[... coupé : relis ce fichier seul avec debut/fin pour la suite]")
        )
    return "\n\n=====\n\n".join(sorties) + (
        _t("\n\n(6 fichiers au plus par appel : les suivants ne sont pas lus)") if len(fichiers) > 6 else ""
    )
