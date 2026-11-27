"""The MAIN side: the registry of paired machines (`machines.json`). Pairing with a code, the address and MAC of each
machine, what a node said about itself, and the view of a machine for the page (never its token)."""

import re
import socket
import time
import urllib.error
import urllib.parse

from .. import power
from ..i18n import t as _t
from . import client
from .node import node_view
from .state import (
    LOCK,
    PROBES,
    RE_ID,
    RE_MAC,
    MachineError,
    MachineRefused,
    MachineUnreachable,
    UnknownMachine,
    _read,
    _write,
    folder,
    log_event,
)


def normalize_address(adresse):
    """http(s)://hôte:port sans chemin ; port 8777 par défaut. Lève ValueError sinon."""
    texte = str(adresse or "").strip()
    if re.match(r"^[a-z][a-z0-9+.-]*://", texte, re.I) and not re.match(r"^https?://", texte, re.I):
        raise ValueError(_t("Adresse de machine invalide (exemple : 192.168.1.20 ou http://poste:8777)."))
    if not re.match(r"^https?://", texte, re.I):
        texte = "http://" + texte
    p = urllib.parse.urlparse(texte)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise ValueError(_t("Adresse de machine invalide (exemple : 192.168.1.20 ou http://poste:8777)."))
    try:
        port = p.port or 8777
    except ValueError:
        raise ValueError(_t("Adresse de machine invalide (exemple : 192.168.1.20 ou http://poste:8777).")) from None
    hote = f"[{p.hostname}]" if ":" in p.hostname else p.hostname
    return f"{p.scheme}://{hote}:{port}"


REGISTRY = {
    "t": 0.0,
    "v": [],
    "d": None,
}  # le registre est relu au plus toutes les 2 s (moteur_actuel est appelé très souvent)


def read():
    if REGISTRY["d"] == str(folder()) and time.monotonic() - REGISTRY["t"] < 2:
        return [dict(m) for m in REGISTRY["v"]]
    liste = _read("machines.json", [])
    liste = (
        [m for m in liste if isinstance(m, dict) and RE_ID.match(str(m.get("id", "")))]
        if isinstance(liste, list)
        else []
    )
    REGISTRY.update(t=time.monotonic(), v=liste, d=str(folder()))
    return [dict(m) for m in liste]


def _write_registry(liste):
    _write("machines.json", liste)
    REGISTRY.update(t=0.0)


def find(ident):
    return next((m for m in read() if m["id"] == ident), None)


def add(adresse, code, nom="", mac="", ouvrir=None):
    """Ajoute une machine après validation explicite (le code affiché sur le nœud). Renvoie la machine (sans son jeton)."""
    adresse = normalize_address(adresse)
    mac = str(mac or "").strip()
    if mac and not RE_MAC.match(mac):
        raise ValueError(_t("Adresse MAC invalide (exemple : 00:1A:2B:3C:4D:5E)."))
    try:
        rep = client._json(
            adresse,
            "/api/noeud/appairer",
            {"code": str(code or ""), "nom": socket.gethostname()[:40]},
            delai=5,
            ouvrir=ouvrir,
        )
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403):
            raise MachineRefused(
                _t("Cette machine a refusé le code (incorrect, expiré, ou elle ne prête pas son moteur).")
            ) from None
        raise MachineError(_t("Cette machine a répondu une erreur ({}).").format(e.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None
    if not RE_ID.match(str(rep.get("id", ""))) or not rep.get("jeton"):
        raise MachineError(_t("Réponse inattendue : ce n'est pas un Lutin qui prête son moteur."))
    mac_auto = mac_power(rep.get("mac"))
    with LOCK:
        liste = [m for m in read() if m["id"] != rep["id"]]
        m = {
            "id": rep["id"],
            "nom": (str(nom).strip() or str(rep.get("nom") or "machine"))[:40],
            "adresse": adresse,
            "jeton": rep["jeton"],
            "mac": mac or mac_auto,
            "ajoutee": time.strftime("%Y-%m-%d %H:%M"),
            "mac_auto": bool(not mac and mac_auto),
            "reveil": rep.get("reveil") if isinstance(rep.get("reveil"), dict) else {},
            "demarrage": rep.get("demarrage") if isinstance(rep.get("demarrage"), dict) else {},
        }
        liste.append(m)
        _write_registry(liste)
    log_event(
        "machine ajoutée : {} ({}){}".format(
            m["nom"], adresse, ", adresse MAC reçue de la machine" if m["mac_auto"] else ""
        )
    )
    return view(m)


def mac_power(mac):
    return power.normalize_mac(mac)


def keep_info(m, rep):
    """Garde ce que le nœud dit de lui (MAC, réveil, démarrage) : la page peut ainsi avertir même quand la machine est éteinte. L'adresse MAC reçue complète une adresse manquante, sans jamais écraser celle que tu as saisie."""
    reveil = rep.get("reveil") if isinstance(rep.get("reveil"), dict) else None
    demarrage = rep.get("demarrage") if isinstance(rep.get("demarrage"), dict) else None
    mac = mac_power(rep.get("mac"))
    if reveil is None and demarrage is None and not mac:
        return
    with LOCK:
        liste = read()
        for x in liste:
            if x["id"] != m["id"]:
                continue
            avant = (x.get("mac"), x.get("reveil"), x.get("demarrage"))
            if mac and not x.get("mac"):
                x["mac"], x["mac_auto"] = mac, True
                log_event("{} : adresse MAC reçue de la machine ({})".format(x["nom"], mac))
            if reveil is not None:
                x["reveil"] = reveil
            if demarrage is not None:
                x["demarrage"] = demarrage
            if avant != (x.get("mac"), x.get("reveil"), x.get("demarrage")):
                _write_registry(liste)
            m.update({k: x.get(k) for k in ("mac", "reveil", "demarrage", "mac_auto")})
            return


def remove(ident):
    with LOCK:
        liste = read()
        m = next((x for x in liste if x["id"] == ident), None)
        if m is None:
            raise UnknownMachine(_t("Machine inconnue."))
        _write_registry([x for x in liste if x["id"] != ident])
        PROBES.pop(ident, None)
    log_event("machine retirée : {}".format(m["nom"]))


def set_mac(ident, mac):
    mac = str(mac or "").strip()
    if mac and not RE_MAC.match(mac):
        raise ValueError(_t("Adresse MAC invalide (exemple : 00:1A:2B:3C:4D:5E)."))
    with LOCK:
        liste = read()
        for m in liste:
            if m["id"] == ident:
                m["mac"] = mac
                _write_registry(liste)
                return view(m)
    raise UnknownMachine(_t("Machine inconnue."))


def wake_warnings(m):
    """Ce qui empêche (ou risque d'empêcher) de réveiller cette machine puis de s'en servir, d'après ce qu'elle a elle-même dit : adresse MAC, Wake-on-LAN, démarrage de Lutin."""
    sortie = []
    if not m.get("mac"):
        sortie.append(
            _t(
                "Adresse MAC inconnue : elle sera reçue de la machine dès qu'elle aura répondu une fois. Sans elle, impossible de la réveiller."
            )
        )
    sortie += [str(x) for x in ((m.get("reveil") or {}).get("avertissements") or [])][:4]
    d = m.get("demarrage") or {}
    if d.get("docker"):
        sortie.append(
            _t(
                "Cette machine fait tourner Lutin dans Docker : pour qu'il soit là après un réveil, le conteneur doit avoir « restart: unless-stopped » et Docker doit démarrer avec la machine."
            )
        )
    elif d and d.get("possible") and not d.get("installe"):
        sortie.append(
            _t(
                "Lutin ne démarre pas tout seul sur cette machine : une fois réveillée, personne ne le lance et elle restera injoignable. Sur cette machine : onglet Machines > « Démarrer Lutin à l'ouverture de ma session » (et auto-connexion Windows pour un PC qui démarre sans personne)."
            )
        )
    return sortie


def view(m):
    """Une machine pour la page : jamais son jeton."""
    v = {k: m.get(k, "") for k in ("id", "nom", "adresse", "mac", "ajoutee")}
    v["mac_auto"] = bool(m.get("mac_auto"))
    v["avertissements"] = wake_warnings(m)
    return v


def cluster_active(reglage):
    """L'onglet Machines est-il visible ? Le réglage explicite l'emporte ; sans réglage (None), dès qu'une machine est appairée ou que celle-ci en prête le moteur."""
    if reglage is not None:
        return bool(reglage)
    return bool(read()) or bool(node_view().get("actif"))
