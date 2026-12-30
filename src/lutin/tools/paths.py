"""Paths the model may touch: every path a tool receives is resolved here and kept inside the project, away from `.git`
and from Lutin's own data, Windows device names and special files (V2 SECURITY-004)."""

import os
from pathlib import Path

from .. import app_context as _context
from .. import ephemeral as _ephemeral
from .. import failures, fs_guard, produced_files
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t


def safe_path(rel, ecriture=False):
    """Resolve a path the model gave and refuse it when it leaves the project or touches protected data.

    Refused: outside the project (`..`, an absolute path, a link or a junction whose target is outside), `.git`, Lutin's
    own data and keys, a Windows device or stream name (`CON`, `nul.txt`, `file:stream`), a special file (a device, a
    named pipe, a socket), and (when writing) binary file types, Lutin's running code, its configuration file and a
    project's own approval rules (SECURITY-013).
    """
    rel = str(rel or ".").replace("\\", "/").strip()
    root = _context.root()  # the folder of the turn that calls (F-3a), read once
    p = produced_files.moved((root / _without_project_name(root, rel, ecriture)).resolve()).resolve()
    if p != root and root not in p.parents:
        raise _m.ToolError(
            _t("Chemin refusé : en dehors du projet (« {} »).").format(rel) + path_hint(), category=failures.SECURITY
        )
    parts = p.relative_to(root).parts
    if os.name == "nt" and any(fs_guard.reserved_name(part) for part in parts):
        raise _m.ToolError(
            _t("Nom de fichier réservé par Windows (périphérique ou flux) : « {} ».").format(rel),
            category=failures.SECURITY,
        )
    if fs_guard.is_special(p):
        raise _m.ToolError(
            _t("« {} » n'est pas un fichier ordinaire (périphérique, tube ou socket) : refusé.").format(rel),
            category=failures.SECURITY,
        )
    if parts and parts[0] == ".git":
        raise _m.ToolError(_t("Le dossier .git est protégé."), category=failures.SECURITY)
    # the work folder of an ephemeral workspace lies in Lutin's data folder (ADR 0026), and with the default layout that
    # folder lies in `~/.lutin`: a turn whose root is its own workspace may use its own folder, whichever private
    # folder holds it, and nothing above it (`p` is already known to be inside `root`)
    own_workspace = _ephemeral.original_of(root) is not None
    for private_folder in (_m.DATA, Path.home() / ".lutin", Path.home() / ".lutin-signature"):
        private_folder = private_folder.resolve()
        if own_workspace and private_folder in root.parents:
            continue
        if p == private_folder or private_folder in p.parents:
            raise _m.ToolError(
                _t(
                    "Le dossier des données de Lutin (jetons, canaux de notification, clés) est réservé : l'assistant ne peut ni le lire ni y écrire."
                ),
                category=failures.SECURITY,
            )
    if ecriture:
        refuse_runtime_and_policy(p, parts)
    if ecriture and p.suffix.lower() in (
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
        raise _m.ToolError(_t("Fichier binaire refusé en écriture."), category=failures.VALIDATION)
    return p


def _without_project_name(root, rel, writing):
    """`rel` without the project's own name in front of it, when that is plainly what the model meant.

    A model reads « the project is called notes » and writes `notes/page.html` for the `page.html` at its root: a second
    copy was then created in `notes/notes/`. The name is only removed when the file (or, to write a new one, its folder)
    is there without it and not with it: a package named after its project keeps its folder.
    """
    first, _, rest = rel.removeprefix("./").partition("/")
    if not rest or first.lower() != root.name.lower():
        return rel
    with_name, without = root / first / rest, root / rest
    if with_name.exists() or (writing and (root / first).exists()):
        return rel
    known = without.exists() or (writing and without.parent != root and without.parent.is_dir())
    return rest if known else rel


# Lutin's running code: the package this module belongs to (`src/lutin` in a checkout, `site-packages/lutin` installed)
PACKAGE = Path(__file__).resolve().parent.parent


def refuse_runtime_and_policy(p, parts):
    """SECURITY-013: what the model writes never changes Lutin's code, its configuration or a project's approval
    rules, whatever the approval: those change through the normal development process or by the person."""
    if p == PACKAGE or PACKAGE in p.parents:
        raise _m.ToolError(
            _t(
                "Le code de Lutin en cours d'exécution ({}) est protégé : l'assistant ne le modifie pas. Il change par le développement normal, hors de Lutin."
            ).format(PACKAGE),
            category=failures.SECURITY,
        )
    config = _m.config_path()
    if (parts and parts[0].lower() == ".lutin") or (config is not None and p == Path(config).resolve()):
        raise _m.ToolError(
            _t(
                "Les règles d'accord et la configuration de Lutin sont protégées : l'assistant ne les écrit pas. La personne les change dans Réglages."
            ),
            category=failures.SECURITY,
        )


def path_hint():
    """What to tell the model when a path does not exist: otherwise it improvises with commands (each one asks for an
    approval) to reach a folder outside the project."""
    return _t(
        " Les chemins sont relatifs au projet ({}). Un dossier situé en dehors du projet doit d'abord être ajouté comme dossier de travail (Réglages) ; demande-le à l'utilisateur plutôt que de le contourner avec des commandes."
    ).format(_context.root().name)


def rel(p):
    """The path relative to the project root, with forward slashes ("." for the root itself)."""
    return Path(p).resolve().relative_to(_context.root()).as_posix() or "."
