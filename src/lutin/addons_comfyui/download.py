"""Downloading a model file into the ComfyUI models folder."""

import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .. import addons, net_guard
from ..i18n import t as _t
from ..config import LONG_WAIT, replace_retrying
from .common import CACHE, DOWNLOAD, EXTENSIONS, HOSTS_DOWNLOAD, IDENT, KINDS_DOWNLOAD, LOCK_DOWNLOAD, MAX_SIZE_MODEL
from .folder import valid_folder


# --------------------------------------------------------------------------- download a model
def download_host_allowed(hote):
    """Tell whether a model may be downloaded from this host (Hugging Face and Civitai only, plus local test hosts)."""
    hote = (hote or "").lower()
    # For the tests only.
    if net_guard.local_test_mode() and hote in ("127.0.0.1", "localhost"):
        return True
    return any(hote == h or hote.endswith("." + h) for h in HOSTS_DOWNLOAD)


def name_of_file(url, entete=""):
    """Return the name of the file to create.

    It comes from the download header or the address, reduced to a plain name (never a path), with a model extension.
    """
    name = ""
    match = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', entete or "")
    if match:
        name = urllib.parse.unquote(match.group(1))
    if not name:
        name = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1])
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", Path(name.replace(chr(92), "/")).name).strip(" .")
    if not name.lower().endswith(EXTENSIONS):
        raise addons.AddonError(_t("Ce n'est pas un fichier de modèle ({}).").format(", ".join(EXTENSIONS[:3]) + "…"))
    return name[:150]


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is followed only to an allowed site, over https: the check happens BEFORE the new site is contacted."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Return the redirected request, or raise AddonError when the target is not allowed."""
        parts = urllib.parse.urlsplit(newurl)
        local = net_guard.local_test_mode() and parts.hostname in ("127.0.0.1", "localhost")
        if (parts.scheme != "https" and not local) or not download_host_allowed(parts.hostname):
            raise addons.AddonError(
                _t("Le site redirige vers {} : refusé (seuls Hugging Face et Civitai sont permis).").format(
                    parts.hostname or "?"
                )
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url, destination_folder):
    """Download `url` into the folder, in a background thread, reporting progress in the `DOWNLOAD` state."""
    state = DOWNLOAD
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Lutin"})
        with urllib.request.build_opener(_CheckedRedirect).open(req, timeout=60) as response:
            final = urllib.parse.urlsplit(response.geturl())
            if final.scheme != "https" and not (
                net_guard.local_test_mode() and final.hostname in ("127.0.0.1", "localhost")
            ):
                raise addons.AddonError(_t("Le site redirige vers une adresse non chiffrée : refusé."))
            if not download_host_allowed(final.hostname):
                raise addons.AddonError(
                    _t("Le site redirige vers {} : refusé (seuls Hugging Face et Civitai sont permis).").format(
                        final.hostname
                    )
                )
            if not net_guard.local_test_mode():
                from .. import web

                web.check_host_web(response.geturl())
            name = (
                name_of_file(response.geturl(), response.headers.get("Content-Disposition", ""))
                if not state["nom"]
                else state["nom"]
            )
            if response.headers.get_content_type() == "text/html":
                raise addons.AddonError(
                    _t(
                        "Le site a renvoyé une page web, pas un fichier (le modèle demande peut-être une connexion à ton compte)."
                    )
                )
            state["total"] = int(response.headers.get("Content-Length") or 0)
            if state["total"] > MAX_SIZE_MODEL:
                raise addons.AddonError(_t("Fichier trop gros ({} Go au plus).").format(MAX_SIZE_MODEL // 1024**3))
            Path(destination_folder).mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(str(destination_folder)).free < state["total"] + 2 * 1024**3:
                raise addons.AddonError(
                    _t("Pas assez de place sur le disque pour ce fichier ({} Go).").format(
                        round(state["total"] / 1e9, 1)
                    )
                )
            target = Path(destination_folder) / name
            if target.exists():
                raise addons.AddonError(_t("Un fichier « {} » existe déjà : rien n'est écrasé.").format(name))
            state["nom"] = name
            partial = target.with_name(name + ".part")
            try:
                with open(partial, "wb") as out:
                    while True:
                        block = response.read(1024 * 1024)
                        if not block:
                            break
                        if state["arret"].is_set():
                            raise addons.AddonError(_t("Téléchargement annulé."))
                        out.write(block)
                        state["fait"] += len(block)
                        if state["fait"] > MAX_SIZE_MODEL:
                            raise addons.AddonError(
                                _t("Fichier trop gros ({} Go au plus).").format(MAX_SIZE_MODEL // 1024**3)
                            )
                if state["total"] and state["fait"] != state["total"]:
                    raise addons.AddonError(
                        _t("Téléchargement incomplet ({} sur {} octets).").format(state["fait"], state["total"])
                    )
                replace_retrying(partial, target, LONG_WAIT)
            finally:
                partial.unlink(missing_ok=True)
        state.update(etat="fini", fin=time.time())
        CACHE["modeles"] = (0, None)
    except addons.AddonError as error:
        state.update(etat="erreur", erreur=str(error))
    except (urllib.error.URLError, OSError, ValueError) as error:
        state.update(etat="erreur", erreur=_t("Téléchargement impossible : {}").format(error))


def start_download(url, kind):
    """Start downloading a model into the ComfyUI models/<genre> folder, in the background.

    Only Hugging Face and Civitai are allowed, over https; nothing is overwritten.
    """
    url = str(url or "").strip()
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" and not (net_guard.local_test_mode() and parts.scheme == "http"):
        raise addons.AddonError(_t("Colle l'adresse complète du fichier (https://…)."))
    if not download_host_allowed(parts.hostname):
        raise addons.AddonError(_t("Seuls les téléchargements depuis Hugging Face et Civitai sont permis."))
    if kind not in KINDS_DOWNLOAD:
        raise addons.AddonError(_t("Type de modèle inconnu."))
    folder = addons.settings(IDENT).get("dossier") or ""
    if not folder or not valid_folder(folder):
        raise addons.AddonError(_t("Choisis d'abord le dossier d'installation de ComfyUI."))
    name = name_of_file(url)
    with LOCK_DOWNLOAD:
        if DOWNLOAD["etat"] == "en cours":
            raise addons.AddonError(_t("Un téléchargement est déjà en cours."))
        DOWNLOAD.update(etat="en cours", nom=name, fait=0, total=0, erreur="")
        DOWNLOAD["arret"].clear()
    threading.Thread(
        target=_download, args=(url, Path(folder) / "models" / kind), daemon=True, name="comfy-telechargement"
    ).start()
