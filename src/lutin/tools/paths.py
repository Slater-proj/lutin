"""Paths the model may touch: every path a tool receives is resolved here and kept inside the project, away from `.git`
and from Lutin's own data."""

from pathlib import Path

from .. import core as _m
from ..i18n import t as _t


def safe_path(rel, ecriture=False):
    rel = str(rel or ".").replace("\\", "/").strip()
    p = (_m.ROOT / rel).resolve()
    if p != _m.ROOT and _m.ROOT not in p.parents:
        raise _m.ToolError(_t("Chemin refusé : en dehors du projet (« {} »).").format(rel) + path_hint())
    parties = p.relative_to(_m.ROOT).parts
    if parties and parties[0] == ".git":
        raise _m.ToolError(_t("Le dossier .git est protégé."))
    for prive in (_m.DATA, Path.home() / ".lutin", Path.home() / ".lutin-signature"):
        prive = prive.resolve()
        if p == prive or prive in p.parents:
            raise _m.ToolError(
                _t(
                    "Le dossier des données de Lutin (jetons, canaux de notification, clés) est réservé : l'assistant ne peut ni le lire ni y écrire."
                )
            )
    if ecriture:
        if p.suffix.lower() in (
            ".safetensors",
            ".png",
            ".jpg",
            ".jpeg",
            ".webp",
            ".mp4",
            ".zip",
            ".exe",
            ".dll",
            ".ckpt",
            ".pt",
            ".gguf",
        ):
            raise _m.ToolError(_t("Fichier binaire refusé en écriture."))
    return p


def path_hint():
    """Ce qu'il faut dire au modèle quand un chemin n'existe pas : sinon il improvise avec des commandes (chacune demande un accord) pour atteindre un dossier hors du projet."""
    return _t(
        " Les chemins sont relatifs au projet ({}). Un dossier situé en dehors du projet doit d'abord être ajouté comme dossier de travail (Réglages) ; demande-le à l'utilisateur plutôt que de le contourner avec des commandes."
    ).format(_m.ROOT.name)


def rel(p):
    return Path(p).resolve().relative_to(_m.ROOT).as_posix() or "."
