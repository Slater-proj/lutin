"""Editing tools: replace passages of a file, exactly or with a tolerant match on spaces and indentation, all or
nothing, under one approval."""

import difflib
import json
import re

from .. import skill_versions
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import counted
from ..i18n import t as _t
from .approvals import difference, refusal
from .backups import undo_note
from .paths import rel, safe_path
from .writing import read_exact, write_and_check


def line_positions(texte, motif):
    """The 1-based line numbers where `motif` starts in `texte`."""
    return [texte.count("\n", 0, m.start()) + 1 for m in re.finditer(re.escape(motif), texte)]


def nearby_passage(lignes, cible):
    """The passage of the file that looks most like the requested text (to help the model copy it exactly).

    Return (start, end, similarity) or None.
    """
    length = len(cible)
    first_line = cible[0].strip()
    best = (0.0, None)
    attempts = 0
    for i in range(max(0, len(lignes) - length + 1)):
        matcher = difflib.SequenceMatcher(None, lignes[i].strip(), first_line)
        if matcher.real_quick_ratio() < 0.5 or matcher.quick_ratio() < 0.5 or matcher.ratio() < 0.5:
            continue
        attempts += 1
        if attempts > 300:
            break
        ratio = difflib.SequenceMatcher(
            None, "\n".join(line.strip() for line in lignes[i : i + length]), "\n".join(line.strip() for line in cible)
        ).ratio()
        if ratio > best[0]:
            best = (ratio, i)
    if best[1] is None or best[0] < 0.55:
        return None
    return best[1], best[1] + length, best[0]


def replace_once(texte, ancien, nouveau):
    """Replace `ancien` by `nouveau`; `ancien` must exist exactly once.

    When spaces or indentation differ by a few characters the passage is still found (if only one match is possible)
    and the indentation of `nouveau` is adjusted. Return (new text, note).
    """
    count = texte.count(ancien) if ancien else 0
    if count == 1:
        return texte.replace(ancien, nouveau, 1), ""
    if count > 1:
        raise _m.ToolError(
            _t(
                "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé {} fois, aux lignes {}). Ajoute des lignes autour pour le rendre unique."
            ).format(count, ", ".join(map(str, line_positions(texte, ancien)[:8])))
        )
    if not ancien.strip():
        raise _m.ToolError(
            _t(
                "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé 0 fois : il est vide)."
            )
        )
    lignes = texte.split("\n")
    old_lines = ancien.strip("\n").split("\n")
    target = [line.strip() for line in old_lines]
    length = len(old_lines)
    stripped_lines = [line.strip() for line in lignes]
    windows = [i for i in range(len(lignes) - length + 1) if stripped_lines[i : i + length] == target]
    if len(windows) == 1:
        i = windows[0]
        file_indent, old_indent = (
            lignes[i][: len(lignes[i]) - len(lignes[i].lstrip())],
            old_lines[0][: len(old_lines[0]) - len(old_lines[0].lstrip())],
        )
        prefix = (
            file_indent[: len(file_indent) - len(old_indent)]
            if len(file_indent) > len(old_indent) and file_indent.endswith(old_indent)
            else ""
        )
        new_lines = nouveau.strip("\n").split("\n")
        if prefix:
            new_lines = [(prefix + line) if line.strip() else line for line in new_lines]
        return "\n".join(lignes[:i] + new_lines + lignes[i + length :]), _t(
            "Correspondance tolérante : espaces ou indentation différents, lignes {} à {}{}."
        ).format(i + 1, i + length, _t(" (indentation ajustée)") if prefix else "")
    if len(windows) > 1:
        raise _m.ToolError(
            _t(
                "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé {} fois en ignorant l'indentation, aux lignes {}). Ajoute des lignes autour."
            ).format(len(windows), ", ".join(str(i + 1) for i in windows[:8]))
        )
    closest = nearby_passage(lignes, old_lines)
    if closest:
        debut, fin, similarity = closest
        raise _m.ToolError(
            _t(
                "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé 0 fois). Le passage le plus proche (lignes {} à {}, ressemblance {} %) est :\n{}\nRecopie-le exactement comme « ancien »."
            ).format(debut + 1, fin, round(100 * similarity), "\n".join(lignes[debut:fin])[:1500])
        )
    raise _m.ToolError(
        _t(
            "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé 0 fois, et rien de ressemblant). Relis le fichier avec « lire » avant de modifier."
        )
    )


def edit_tool(path, ancien, nouveau, ctx):
    """Replace one passage of a file (the single-replacement form of `edit_many_tool`)."""
    return edit_many_tool(path, [{"ancien": ancien, "nouveau": nouveau}], ctx)


def edit_many_tool(path, remplacements, ctx):
    """Apply several replacements to a file under a single approval.

    All or nothing: if one fails, nothing is written.
    """
    f = safe_path(path, ecriture=True)
    if not f.is_file():
        raise _m.ToolError(_t("Fichier introuvable : ") + rel(f))
    if isinstance(remplacements, str):
        try:
            remplacements = json.loads(remplacements)
        except ValueError:
            raise _m.ToolError(
                _t('« remplacements » doit être une liste de {"ancien": ..., "nouveau": ...}.')
            ) from None
    if not isinstance(remplacements, list) or not remplacements or not all(isinstance(x, dict) for x in remplacements):
        raise _m.ToolError(_t('« remplacements » doit être une liste non vide de {"ancien": ..., "nouveau": ...}.'))
    if len(remplacements) > 20:
        raise _m.ToolError(_t("20 remplacements au plus par appel."))
    avant, eol = read_exact(f)
    texte, notes = avant, []
    for number, item in enumerate(remplacements, 1):
        try:
            texte, note = replace_once(
                texte,
                str(item.get("ancien", "")).replace("\r\n", "\n"),
                str(item.get("nouveau", "")).replace("\r\n", "\n"),
            )
        except _m.ToolError as error:
            if len(remplacements) == 1:
                raise
            raise _m.ToolError(
                _t("Remplacement {} sur {} : {} Rien n'a été écrit.").format(number, len(remplacements), error)
            ) from error
        if note:
            notes.append((f"Remplacement {number} : " if len(remplacements) > 1 else "") + note)
    if texte == avant:  # a small model sometimes gives the same text twice, then says that the mistake is fixed
        raise _m.ToolError(
            _t(
                "Rien ne changerait dans {} : « ancien » et « nouveau » sont identiques. Relis le fichier, trouve le mot ou la ligne à changer, puis donne ce passage dans « ancien » et sa version corrigée dans « nouveau »."
            ).format(rel(f))
        )
    with skill_versions.gate(f, ctx, texte) as auto:
        agreed = ctx["accord"](
            "Modifier " + rel(f),
            counted("Remplace {} passage(s).").format(len(remplacements))
            + ((" " + " ".join(notes)) if notes else "")
            + undo_note(f),
            difference(avant, texte, rel(f)),
            auto=auto,
        )
    if not agreed:
        return refusal(ctx, _t("Refusé par l'utilisateur : rien n'a été modifié."))
    return write_and_check(
        f,
        texte,
        eol,
        ctx,
        _t("Modifié : {}{}.").format(
            rel(f), (" (" + str(len(remplacements)) + " passages)") if len(remplacements) > 1 else ""
        )
        + ((" " + " ".join(notes)) if notes else ""),
    )
