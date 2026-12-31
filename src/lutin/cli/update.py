"""`lutin update`: update Lutin itself (with a backup first) and look for model updates."""

import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .. import __version__, config, locked_requirements, offline, hardware, updates, ollama_client, backup
from ..i18n import t as _t
from .installation import context

KEPT_PRE_UPDATE_BACKUPS = 3


def backup_before_update(dire=print):
    """Back up the data before changing version, so nothing is lost if the new version misbehaves (see `lutin restore`).

    The last three backups are kept. It never blocks the update: if the backup fails, say so and carry on. Returns the
    path of the file, or None.
    """
    backup_file = None
    try:
        folder = Path(config.folders()["cache"]) / "avant-mise-a-jour"
        folder.mkdir(parents=True, exist_ok=True)
        backup_file = folder / "lutin-{}-{}.zip".format(__version__, time.strftime("%Y%m%d-%H%M%S"))
        backup.export(config.folders(), backup_file)
        for old in sorted(folder.glob("lutin-*.zip"), key=lambda path: path.stat().st_mtime)[:-KEPT_PRE_UPDATE_BACKUPS]:
            old.unlink(missing_ok=True)
        dire(_t("Sauvegarde de tes données avant la mise à jour : {}").format(backup_file))
        return backup_file
    except (OSError, ValueError, sqlite3.Error) as error:  # sqlite3: a damaged database, which the update may repair
        if backup_file:
            backup_file.unlink(missing_ok=True)  # never a part of a backup that looks like one
        dire(_t("Sauvegarde avant mise à jour impossible ({}) : la mise à jour continue.").format(error))
        return None


def detailed_update(dire=print, erreur=None, capturer=False, revenir_a=None):
    """Update Lutin from the source remembered at installation.

    The source is "github:owner/repository" (latest release, compared with the installed version) or an address or
    wheel given to pip. Does nothing when Lutin is already up to date. `dire` / `erreur`: where the messages go (the
    console by default, the page or the tray icon elsewhere); `capturer`: hide the output of pip. `revenir_a`: a
    published version number ("0.22.0") to reinstall instead of the latest (rollback). Returns (exit code, version
    before, version after); "after" is None when nothing was installed.
    """
    erreur = erreur or (lambda text: print(text, file=sys.stderr))
    source = config.read_source()
    if not source:
        dire(
            _t(
                "Lutin ne sait pas d'où se mettre à jour (installé à la main ?). Relance le script d'installation, ou : python -m pip install --upgrade <source>"
            )
        )
        return 0, __version__, None
    if revenir_a:
        if not source.startswith("github:"):
            erreur(
                _t("✘ Le retour à une version précise n'est possible que pour une installation faite depuis GitHub.")
            )
            return 1, __version__, None
        try:
            version, source = updates.wheel_of_version(revenir_a, source[len("github:") :])
        except ValueError as error:
            erreur("✘ " + str(error))
            return 1, __version__, None
        if version == __version__:
            dire(_t("Lutin est déjà en version {}.").format(version))
            return 0, __version__, None
    elif source.startswith("github:"):
        version, wheel = updates.latest_release(source[len("github:") :])
        if not wheel:
            erreur(
                _t(
                    "✘ Impossible de lire la dernière version de Lutin sur GitHub (pas d'internet, ou aucune publication)."
                )
            )
            return 1, __version__, None
        if not updates.newer(version, __version__):
            dire(_t("Lutin est déjà à jour ({}).").format(__version__))
            return 0, __version__, None
        source = wheel
    before = __version__
    # A GitHub release has its checksum verified; a source chosen by hand (path, other address) is verified by its
    # author.
    verify = source.startswith("https://github.com/") and source.endswith(".whl")
    backup_before_update(dire)
    with tempfile.TemporaryDirectory(prefix="lutin-maj-") as folder:
        if verify:
            try:
                wheel_path, verified = updates.download_verified_wheel(source, folder)
            except updates.VerificationError as error:
                erreur("✘ " + str(error))
                return 1, before, None
            except OSError as error:
                erreur(_t("✘ Téléchargement impossible : {}").format(error))
                return 1, before, None
            source = str(wheel_path)
            dire(
                _t("✔ Somme SHA-256 vérifiée.")
                if verified
                else _t("⚠ Cette publication n'a pas de SHA256SUMS.txt : la roue n'a pas pu être vérifiée.")
            )
        needed = locked_requirements.python_too_old(source)
        if needed:
            erreur(
                _t(
                    "✘ La nouvelle version de Lutin demande Python {} ou plus récent, et celle-ci tourne avec Python {}. Ta version reste en place et continue de fonctionner. Sous Windows, relance l'installateur de Lutin (il apporte son Python) ; ailleurs, installe Python {} puis relance le script d'installation : https://github.com/Slater-proj/lutin/releases"
                ).format(needed, "{}.{}".format(*sys.version_info[:2]), needed)
            )
            return 1, before, None
        code = 0
        requirements = locked_requirements.of_wheel(source)
        if requirements:
            listed = Path(folder) / "requirements.txt"
            listed.write_text(requirements, encoding="utf-8")
            code = subprocess.run(locked_requirements.install_command(listed), capture_output=capturer).returncode
        if code == 0:
            code = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--upgrade", "--quiet", source], capture_output=capturer
            ).returncode
    if code != 0:
        erreur(_t("✘ La mise à jour de Lutin a échoué (pip). Ta version actuelle reste en place."))
        return 1, before, None
    after = (
        subprocess.run([sys.executable, "-m", "lutin", "--version"], capture_output=True, text=True)
        .stdout.strip()
        .replace("Lutin ", "")
    )
    if after in ("", before):
        dire(_t("Lutin est déjà à jour ({}).").format(before))
        return 0, before, None
    dire(_t("✔ Lutin mis à jour : {} → {}.").format(before, after))
    return 0, before, after


def update_lutin(revenir_a=None):
    """Update Lutin (or roll back to `revenir_a`) and return the exit code."""
    return detailed_update(revenir_a=revenir_a)[0]


def command_update(args):
    """`lutin update`: update Lutin itself (with the source remembered by the installer), then look for model updates.

    Changes nothing when everything is up to date.
    """
    everything = not (args.app or args.modeles)
    code = 0
    if (args.app or everything) and offline.is_active(Path(config.folders()["config"]) / "config.json"):
        print(_t("Mode hors ligne strict : Lutin n'est pas mis à jour (lutin offline off pour le permettre)."))
    elif getattr(args, "revenir_a", None):
        code = update_lutin(args.revenir_a)
    elif args.app or everything:
        code = update_lutin()
    if args.modeles or everything:
        folders, cfg = context()
        result = updates.check(hardware.detect(), cfg, folders, ollama_client.Ollama(), force=True)
        for proposal in result["propositions"]:
            print("• {} : {}".format(proposal["modele"], proposal["raison"]))
        print(
            _t("Modèles : rien de nouveau.")
            if not result["propositions"]
            else _t("Pour en installer un :  lutin models install <identifiant>")
        )
        for error in result["erreurs"]:
            print("  (" + error + ")")
    return code
