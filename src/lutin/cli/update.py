"""`lutin update`: update Lutin itself (with a backup first) and look for model updates."""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .. import __version__, config, offline, hardware, updates, ollama_client, backup
from ..i18n import t as _t
from .installation import context


KEPT_PRE_UPDATE_BACKUPS = 3


def backup_before_update(dire=print):
    """Une sauvegarde des données avant de changer de version : on ne perd rien si la nouvelle version se comporte mal (voir « lutin restore »). Les trois dernières sont gardées.
    Ne bloque jamais la mise à jour : si la sauvegarde échoue, on le dit et on continue. Renvoie le chemin du fichier, ou None."""
    try:
        dossier = Path(config.folders()["cache"]) / "avant-mise-a-jour"
        dossier.mkdir(parents=True, exist_ok=True)
        fichier = dossier / "lutin-{}-{}.zip".format(__version__, time.strftime("%Y%m%d-%H%M%S"))
        backup.export(config.folders(), fichier)
        for ancien in sorted(dossier.glob("lutin-*.zip"), key=lambda p: p.stat().st_mtime)[:-KEPT_PRE_UPDATE_BACKUPS]:
            ancien.unlink(missing_ok=True)
        dire(_t("Sauvegarde de tes données avant la mise à jour : {}").format(fichier))
        return fichier
    except (OSError, ValueError) as e:
        dire(_t("Sauvegarde avant mise à jour impossible ({}) : la mise à jour continue.").format(e))
        return None


def detailed_update(dire=print, erreur=None, capturer=False, revenir_a=None):
    """Met Lutin à jour d'après la source mémorisée à l'installation : « github:propriétaire/dépôt » (dernière publication, comparée à la version installée) ou une adresse / une roue
    donnée à pip. Ne fait rien si Lutin est déjà à jour. `dire` / `erreur` : où vont les messages (la console par défaut, la page ou l'icône ailleurs) ; `capturer` : cache la sortie de pip.
    `revenir_a` : un numéro de version publiée (« 0.22.0 ») à réinstaller à la place de la dernière (retour arrière).
    Renvoie (code de sortie, version avant, version après) ; « après » vaut None si rien n'a été installé."""
    erreur = erreur or (lambda texte: print(texte, file=sys.stderr))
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
        except ValueError as e:
            erreur("✘ " + str(e))
            return 1, __version__, None
        if version == __version__:
            dire(_t("Lutin est déjà en version {}.").format(version))
            return 0, __version__, None
    elif source.startswith("github:"):
        version, roue = updates.latest_release(source[len("github:") :])
        if not roue:
            erreur(
                _t(
                    "✘ Impossible de lire la dernière version de Lutin sur GitHub (pas d'internet, ou aucune publication)."
                )
            )
            return 1, __version__, None
        if not updates.newer(version, __version__):
            dire(_t("Lutin est déjà à jour ({}).").format(__version__))
            return 0, __version__, None
        source = roue
    avant = __version__
    verifier = (
        source.startswith("https://github.com/") and source.endswith(".whl")
    )  # une publication de GitHub : sa somme est vérifiée ; une source choisie à la main (chemin, autre adresse) l'est par son auteur
    backup_before_update(dire)
    with tempfile.TemporaryDirectory(prefix="lutin-maj-") as dossier:
        if verifier:
            try:
                chemin, verifie = updates.download_verified_wheel(source, dossier)
            except updates.VerificationError as e:
                erreur("✘ " + str(e))
                return 1, avant, None
            except OSError as e:
                erreur(_t("✘ Téléchargement impossible : {}").format(e))
                return 1, avant, None
            source = str(chemin)
            dire(
                _t("✔ Somme SHA-256 vérifiée.")
                if verifie
                else _t("⚠ Cette publication n'a pas de SHA256SUMS.txt : la roue n'a pas pu être vérifiée.")
            )
        code = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "--quiet", source], capture_output=capturer
        ).returncode
    if code != 0:
        erreur(_t("✘ La mise à jour de Lutin a échoué (pip). Ta version actuelle reste en place."))
        return 1, avant, None
    apres = (
        subprocess.run([sys.executable, "-m", "lutin", "--version"], capture_output=True, text=True)
        .stdout.strip()
        .replace("Lutin ", "")
    )
    if apres in ("", avant):
        dire(_t("Lutin est déjà à jour ({}).").format(avant))
        return 0, avant, None
    dire(_t("✔ Lutin mis à jour : {} → {}.").format(avant, apres))
    return 0, avant, apres


def update_lutin(revenir_a=None):
    return detailed_update(revenir_a=revenir_a)[0]


def command_update(args):
    """Met à jour Lutin lui-même (avec la source mémorisée par l'installateur) puis cherche des mises à jour de modèles. Ne change rien si tout est à jour."""
    tout = not (args.app or args.modeles)
    code = 0
    if (args.app or tout) and offline.is_active(Path(config.folders()["config"]) / "config.json"):
        print(_t("Mode hors ligne strict : Lutin n'est pas mis à jour (lutin offline off pour le permettre)."))
    elif getattr(args, "revenir_a", None):
        code = update_lutin(args.revenir_a)
    elif args.app or tout:
        code = update_lutin()
    if args.modeles or tout:
        d, cfg = context()
        r = updates.check(hardware.detect(), cfg, d, ollama_client.Ollama(), force=True)
        for p in r["propositions"]:
            print("• {} : {}".format(p["modele"], p["raison"]))
        print(
            _t("Modèles : rien de nouveau.")
            if not r["propositions"]
            else _t("Pour en installer un :  lutin models install <identifiant>")
        )
        for e in r["erreurs"]:
            print("  (" + e + ")")
    return code
