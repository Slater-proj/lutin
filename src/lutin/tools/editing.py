"""Editing tools: replace passages of a file, exactly or with a tolerant match on spaces and indentation, all or
nothing, under one approval."""

import difflib
import json
import re

from .. import core as _m
from ..i18n import t as _t
from .approvals import difference, refusal
from .paths import rel, safe_path
from .writing import read_exact, write_and_check


def line_positions(texte, motif):
    return [texte.count("\n", 0, m.start()) + 1 for m in re.finditer(re.escape(motif), texte)]


def nearby_passage(lignes, cible):
    """Le passage du fichier qui ressemble le plus au texte demandé (pour aider le modèle à recopier exactement) : (début, fin, ressemblance) ou None."""
    k = len(cible)
    premiere = cible[0].strip()
    meilleur = (0.0, None)
    essais = 0
    for i in range(max(0, len(lignes) - k + 1)):
        s = difflib.SequenceMatcher(None, lignes[i].strip(), premiere)
        if s.real_quick_ratio() < 0.5 or s.quick_ratio() < 0.5 or s.ratio() < 0.5:
            continue
        essais += 1
        if essais > 300:
            break
        r = difflib.SequenceMatcher(
            None, "\n".join(l.strip() for l in lignes[i : i + k]), "\n".join(l.strip() for l in cible)
        ).ratio()
        if r > meilleur[0]:
            meilleur = (r, i)
    if meilleur[1] is None or meilleur[0] < 0.55:
        return None
    return meilleur[1], meilleur[1] + k, meilleur[0]


def replace_once(texte, ancien, nouveau):
    """Remplace « ancien » par « nouveau », qui doit exister une seule fois. Si les espaces ou l'indentation diffèrent de quelques caractères,
    le passage est retrouvé quand même (une seule correspondance possible) et l'indentation de « nouveau » est ajustée. Renvoie (nouveau texte, remarque)."""
    n = texte.count(ancien) if ancien else 0
    if n == 1:
        return texte.replace(ancien, nouveau, 1), ""
    if n > 1:
        raise _m.ToolError(
            _t(
                "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé {} fois, aux lignes {}). Ajoute des lignes autour pour le rendre unique."
            ).format(n, ", ".join(map(str, line_positions(texte, ancien)[:8])))
        )
    if not ancien.strip():
        raise _m.ToolError(
            _t(
                "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé 0 fois : il est vide)."
            )
        )
    lignes = texte.split("\n")
    al = ancien.strip("\n").split("\n")
    cible = [l.strip() for l in al]
    k = len(al)
    ls = [l.strip() for l in lignes]
    fenetres = [i for i in range(len(lignes) - k + 1) if ls[i : i + k] == cible]
    if len(fenetres) == 1:
        i = fenetres[0]
        indent_f, indent_a = (
            lignes[i][: len(lignes[i]) - len(lignes[i].lstrip())],
            al[0][: len(al[0]) - len(al[0].lstrip())],
        )
        prefixe = (
            indent_f[: len(indent_f) - len(indent_a)]
            if len(indent_f) > len(indent_a) and indent_f.endswith(indent_a)
            else ""
        )
        nl = nouveau.strip("\n").split("\n")
        if prefixe:
            nl = [(prefixe + l) if l.strip() else l for l in nl]
        return "\n".join(lignes[:i] + nl + lignes[i + k :]), _t(
            "Correspondance tolérante : espaces ou indentation différents, lignes {} à {}{}."
        ).format(i + 1, i + k, _t(" (indentation ajustée)") if prefixe else "")
    if len(fenetres) > 1:
        raise _m.ToolError(
            _t(
                "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé {} fois en ignorant l'indentation, aux lignes {}). Ajoute des lignes autour."
            ).format(len(fenetres), ", ".join(str(i + 1) for i in fenetres[:8]))
        )
    proche = nearby_passage(lignes, al)
    if proche:
        debut, fin, r = proche
        raise _m.ToolError(
            _t(
                "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé 0 fois). Le passage le plus proche (lignes {} à {}, ressemblance {} %) est :\n{}\nRecopie-le exactement comme « ancien »."
            ).format(debut + 1, fin, round(100 * r), "\n".join(lignes[debut:fin])[:1500])
        )
    raise _m.ToolError(
        _t(
            "Le texte à remplacer doit apparaître exactement une fois dans le fichier (trouvé 0 fois, et rien de ressemblant). Relis le fichier avec « lire » avant de modifier."
        )
    )


def edit_tool(chemin, ancien, nouveau, ctx):
    return edit_many_tool(chemin, [{"ancien": ancien, "nouveau": nouveau}], ctx)


def edit_many_tool(chemin, remplacements, ctx):
    """Applique plusieurs remplacements à un fichier, en une seule demande d'accord. Tout ou rien : si un seul échoue, rien n'est écrit."""
    f = safe_path(chemin, ecriture=True)
    if not f.is_file():
        raise _m.ToolError(_t("Fichier introuvable : ") + rel(f))
    if isinstance(remplacements, str):
        try:
            remplacements = json.loads(remplacements)
        except ValueError:
            raise _m.ToolError(_t('« remplacements » doit être une liste de {"ancien": ..., "nouveau": ...}.'))
    if not isinstance(remplacements, list) or not remplacements or not all(isinstance(x, dict) for x in remplacements):
        raise _m.ToolError(_t('« remplacements » doit être une liste non vide de {"ancien": ..., "nouveau": ...}.'))
    if len(remplacements) > 20:
        raise _m.ToolError(_t("20 remplacements au plus par appel."))
    avant, eol = read_exact(f)
    texte, remarques = avant, []
    for numero, x in enumerate(remplacements, 1):
        try:
            texte, remarque = replace_once(
                texte, str(x.get("ancien", "")).replace("\r\n", "\n"), str(x.get("nouveau", "")).replace("\r\n", "\n")
            )
        except _m.ToolError as e:
            if len(remplacements) == 1:
                raise
            raise _m.ToolError(
                _t("Remplacement {} sur {} : {} Rien n'a été écrit.").format(numero, len(remplacements), e)
            )
        if remarque:
            remarques.append((f"Remplacement {numero} : " if len(remplacements) > 1 else "") + remarque)
    if not ctx["accord"](
        "Modifier " + rel(f),
        f"Remplace {len(remplacements)} passage(s)." + ((" " + " ".join(remarques)) if remarques else ""),
        difference(avant, texte, rel(f)),
        auto=ctx["auto_ecriture"],
    ):
        return refusal(ctx, _t("Refusé par l'utilisateur : rien n'a été modifié."))
    return write_and_check(
        f,
        texte,
        eol,
        ctx,
        _t("Modifié : {}{}.").format(
            rel(f), (" (" + str(len(remplacements)) + " passages)") if len(remplacements) > 1 else ""
        )
        + ((" " + " ".join(remarques)) if remarques else ""),
    )
