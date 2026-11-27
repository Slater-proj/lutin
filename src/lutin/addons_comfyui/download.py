"""Downloading a model file into the ComfyUI models folder."""

import re
import shutil
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .. import addons
from .. import net_guard as _net_guard
from ..i18n import t as _t
from .common import CACHE, DOWNLOAD, EXTENSIONS, HOSTS_DOWNLOAD, IDENT, KINDS_DOWNLOAD, LOCK_DOWNLOAD, MAX_SIZE_MODEL
from .folder import valid_folder


# --------------------------------------------------------------------------- télécharger un modèle
def download_host_allowed(hote):
    hote = (hote or "").lower()
    if _net_guard.local_test_mode() and hote in ("127.0.0.1", "localhost"):  # pour les tests seulement
        return True
    return any(hote == h or hote.endswith("." + h) for h in HOSTS_DOWNLOAD)


def name_of_file(url, entete=""):
    """Le nom du fichier à créer : celui de l'en-tête de téléchargement ou de l'adresse, réduit à un simple nom (jamais un chemin), avec une extension de modèle."""
    nom = ""
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', entete or "")
    if m:
        nom = urllib.parse.unquote(m.group(1))
    if not nom:
        nom = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1])
    nom = re.sub(r"[^A-Za-z0-9._ -]", "_", Path(nom.replace(chr(92), "/")).name).strip(" .")
    if not nom.lower().endswith(EXTENSIONS):
        raise addons.AddonError(_t("Ce n'est pas un fichier de modèle ({}).").format(", ".join(EXTENSIONS[:3]) + "…"))
    return nom[:150]


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    """Une redirection n'est suivie que vers un site permis, en https : la vérification a lieu AVANT de contacter le nouveau site."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urllib.parse.urlsplit(newurl)
        local = _net_guard.local_test_mode() and p.hostname in ("127.0.0.1", "localhost")
        if (p.scheme != "https" and not local) or not download_host_allowed(p.hostname):
            raise addons.AddonError(
                _t("Le site redirige vers {} : refusé (seuls Hugging Face et Civitai sont permis).").format(
                    p.hostname or "?"
                )
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url, destination_dossier):
    t = DOWNLOAD
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Lutin"})
        with urllib.request.build_opener(_CheckedRedirect).open(req, timeout=60) as r:
            final = urllib.parse.urlsplit(r.geturl())
            if final.scheme != "https" and not (
                _net_guard.local_test_mode() and final.hostname in ("127.0.0.1", "localhost")
            ):
                raise addons.AddonError(_t("Le site redirige vers une adresse non chiffrée : refusé."))
            if not download_host_allowed(final.hostname):
                raise addons.AddonError(
                    _t("Le site redirige vers {} : refusé (seuls Hugging Face et Civitai sont permis).").format(
                        final.hostname
                    )
                )
            if not _net_guard.local_test_mode():
                from .. import web

                web.check_host_web(r.geturl())
            nom = name_of_file(r.geturl(), r.headers.get("Content-Disposition", "")) if not t["nom"] else t["nom"]
            if r.headers.get_content_type() == "text/html":
                raise addons.AddonError(
                    _t(
                        "Le site a renvoyé une page web, pas un fichier (le modèle demande peut-être une connexion à ton compte)."
                    )
                )
            t["total"] = int(r.headers.get("Content-Length") or 0)
            if t["total"] > MAX_SIZE_MODEL:
                raise addons.AddonError(_t("Fichier trop gros ({} Go au plus).").format(MAX_SIZE_MODEL // 1024**3))
            Path(destination_dossier).mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(str(destination_dossier)).free < t["total"] + 2 * 1024**3:
                raise addons.AddonError(
                    _t("Pas assez de place sur le disque pour ce fichier ({} Go).").format(round(t["total"] / 1e9, 1))
                )
            cible = Path(destination_dossier) / nom
            if cible.exists():
                raise addons.AddonError(_t("Un fichier « {} » existe déjà : rien n'est écrasé.").format(nom))
            t["nom"] = nom
            partiel = cible.with_name(nom + ".part")
            try:
                with open(partiel, "wb") as sortie:
                    while True:
                        bloc = r.read(1024 * 1024)
                        if not bloc:
                            break
                        if t["arret"].is_set():
                            raise addons.AddonError(_t("Téléchargement annulé."))
                        sortie.write(bloc)
                        t["fait"] += len(bloc)
                        if t["fait"] > MAX_SIZE_MODEL:
                            raise addons.AddonError(
                                _t("Fichier trop gros ({} Go au plus).").format(MAX_SIZE_MODEL // 1024**3)
                            )
                if t["total"] and t["fait"] != t["total"]:
                    raise addons.AddonError(
                        _t("Téléchargement incomplet ({} sur {} octets).").format(t["fait"], t["total"])
                    )
                partiel.replace(cible)
            finally:
                partiel.unlink(missing_ok=True)
        t["etat"] = "fini"
        CACHE["modeles"] = (0, None)
    except addons.AddonError as erreur:
        t.update(etat="erreur", erreur=str(erreur))
    except (urllib.error.URLError, OSError, ValueError) as erreur:
        t.update(etat="erreur", erreur=_t("Téléchargement impossible : {}").format(erreur))


def start_download(url, genre):
    """Lance le téléchargement d'un modèle dans models/<genre> de ComfyUI, en arrière-plan. Seuls Hugging Face et Civitai sont permis, en https ; rien n'est écrasé."""
    url = str(url or "").strip()
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" and not (_net_guard.local_test_mode() and p.scheme == "http"):
        raise addons.AddonError(_t("Colle l'adresse complète du fichier (https://…)."))
    if not download_host_allowed(p.hostname):
        raise addons.AddonError(_t("Seuls les téléchargements depuis Hugging Face et Civitai sont permis."))
    if genre not in KINDS_DOWNLOAD:
        raise addons.AddonError(_t("Type de modèle inconnu."))
    dossier = addons.settings(IDENT).get("dossier") or ""
    if not dossier or not valid_folder(dossier):
        raise addons.AddonError(_t("Choisis d'abord le dossier d'installation de ComfyUI."))
    nom = name_of_file(url)
    with LOCK_DOWNLOAD:
        if DOWNLOAD["etat"] == "en cours":
            raise addons.AddonError(_t("Un téléchargement est déjà en cours."))
        DOWNLOAD.update(etat="en cours", nom=nom, fait=0, total=0, erreur="")
        DOWNLOAD["arret"].clear()
    threading.Thread(
        target=_download, args=(url, Path(dossier) / "models" / genre), daemon=True, name="comfy-telechargement"
    ).start()
