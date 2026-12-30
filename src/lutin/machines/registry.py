"""The MAIN side: the registry of paired machines (`machines.json`).

Pairing with a code, the address and MAC of each machine, what a node said about itself, and the view of a machine for
the page (never its token).
"""

import re
import socket
import time
import urllib.error
import urllib.parse

from .. import power, secret_files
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
from .. import app_context as _context


def normalize_address(adresse):
    """Return the address as http(s)://host:port without a path (port 8777 by default). Raise ValueError otherwise."""
    text = str(adresse or "").strip()
    if re.match(r"^[a-z][a-z0-9+.-]*://", text, re.I) and not re.match(r"^https?://", text, re.I):
        raise ValueError(_t("Adresse de machine invalide (exemple : 192.168.1.20 ou http://poste:8777)."))
    if not re.match(r"^https?://", text, re.I):
        text = "http://" + text
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(_t("Adresse de machine invalide (exemple : 192.168.1.20 ou http://poste:8777)."))
    try:
        port = parsed.port or 8777
    except ValueError:
        raise ValueError(_t("Adresse de machine invalide (exemple : 192.168.1.20 ou http://poste:8777).")) from None
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    return f"{parsed.scheme}://{host}:{port}"


# The registry is read again at most every 2 s (the current engine is asked for very often).
REGISTRY = {
    "t": 0.0,
    "v": [],
    "d": None,
}


def read():
    """Return the paired machines (copies), read from `machines.json` at most every 2 s."""
    if REGISTRY["d"] == str(folder()) and time.monotonic() - REGISTRY["t"] < 2:
        return [dict(m) for m in REGISTRY["v"]]
    entries = secret_files.opened(secret_files.MACHINES, _read("machines.json", []), folder())
    entries = (
        [m for m in entries if isinstance(m, dict) and RE_ID.match(str(m.get("id", "")))]
        if isinstance(entries, list)
        else []
    )
    REGISTRY.update(t=time.monotonic(), v=entries, d=str(folder()))
    return [dict(m) for m in entries]


def _write_registry(entries):
    _write("machines.json", secret_files.sealed(secret_files.MACHINES, entries, folder()))
    REGISTRY.update(t=0.0)


def find(ident):
    """Return the paired machine with this identifier, or None."""
    return next((m for m in read() if m["id"] == ident), None)


def add(adresse, code, nom="", mac="", opener=None):
    """Add a machine after explicit validation (the code shown on the node). Return the machine (without its token)."""
    adresse = normalize_address(adresse)
    mac = str(mac or "").strip()
    if mac and not RE_MAC.match(mac):
        raise ValueError(_t("Adresse MAC invalide (exemple : 00:1A:2B:3C:4D:5E)."))
    try:
        reply = client._json(
            adresse,
            "/api/noeud/appairer",
            {"code": str(code or ""), "nom": socket.gethostname()[:40]},
            timeout=5,
            opener=opener,
        )
    except urllib.error.HTTPError as error:
        error.close()
        if error.code in (400, 401, 403):
            raise MachineRefused(
                _t("Cette machine a refusé le code (incorrect, expiré, ou elle ne prête pas son moteur).")
            ) from None
        raise MachineError(_t("Cette machine a répondu une erreur ({}).").format(error.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None
    if not RE_ID.match(str(reply.get("id", ""))) or not reply.get("jeton"):
        raise MachineError(_t("Réponse inattendue : ce n'est pas un Lutin qui prête son moteur."))
    mac_auto = mac_power(reply.get("mac"))
    with LOCK:
        entries = [machine for machine in read() if machine["id"] != reply["id"]]
        machine = {
            "id": reply["id"],
            "nom": (str(nom).strip() or str(reply.get("nom") or "machine"))[:40],
            "adresse": adresse,
            "jeton": reply["jeton"],
            "mac": mac or mac_auto,
            "ajoutee": time.strftime("%Y-%m-%d %H:%M"),
            "mac_auto": bool(not mac and mac_auto),
            "reveil": reply.get("reveil") if isinstance(reply.get("reveil"), dict) else {},
            "demarrage": reply.get("demarrage") if isinstance(reply.get("demarrage"), dict) else {},
        }
        entries.append(machine)
        _write_registry(entries)
    log_event(
        "machine ajoutée : {} ({}){}".format(
            machine["nom"], adresse, ", adresse MAC reçue de la machine" if machine["mac_auto"] else ""
        )
    )
    return view(machine)


def mac_power(mac):
    """Normalize a MAC address (empty when it is not valid)."""
    return power.normalize_mac(mac)


def keep_info(m, rep):
    """Keep what the node says about itself (MAC, wake, startup), so the page can warn even when the machine is off.

    A received MAC address fills a missing one, and never overwrites the one that was typed.
    """
    wake_info = rep.get("reveil") if isinstance(rep.get("reveil"), dict) else None
    startup = rep.get("demarrage") if isinstance(rep.get("demarrage"), dict) else None
    mac = mac_power(rep.get("mac"))
    if wake_info is None and startup is None and not mac:
        return
    with LOCK:
        entries = read()
        for entry in entries:
            if entry["id"] != m["id"]:
                continue
            before = (entry.get("mac"), entry.get("reveil"), entry.get("demarrage"))
            if mac and not entry.get("mac"):
                entry["mac"], entry["mac_auto"] = mac, True
                log_event("{} : adresse MAC reçue de la machine ({})".format(entry["nom"], mac))
            if wake_info is not None:
                entry["reveil"] = wake_info
            if startup is not None:
                entry["demarrage"] = startup
            if before != (entry.get("mac"), entry.get("reveil"), entry.get("demarrage")):
                _write_registry(entries)
            m.update({k: entry.get(k) for k in ("mac", "reveil", "demarrage", "mac_auto")})
            return


def remove(ident):
    """Forget a paired machine. Raise UnknownMachine when the identifier is not in the registry."""
    with LOCK:
        entries = read()
        machine = next((x for x in entries if x["id"] == ident), None)
        if machine is None:
            raise UnknownMachine(_t("Machine inconnue."))
        _write_registry([x for x in entries if x["id"] != ident])
        PROBES.pop(ident, None)
    log_event("machine retirée : {}".format(machine["nom"]))


def set_mac(ident, mac):
    """Set the MAC address of a paired machine and return its view."""
    mac = str(mac or "").strip()
    if mac and not RE_MAC.match(mac):
        raise ValueError(_t("Adresse MAC invalide (exemple : 00:1A:2B:3C:4D:5E)."))
    with LOCK:
        entries = read()
        for m in entries:
            if m["id"] == ident:
                m["mac"] = mac
                _write_registry(entries)
                return view(m)
    raise UnknownMachine(_t("Machine inconnue."))


def wake_warnings(m):
    """List what prevents (or may prevent) waking this machine and then using it, from what it said itself.

    Covers the MAC address, Wake-on-LAN and the startup of Lutin.
    """
    warnings = []
    if not m.get("mac"):
        warnings.append(
            _t(
                "Adresse MAC inconnue : elle sera reçue de la machine dès qu'elle aura répondu une fois. Sans elle, impossible de la réveiller."
            )
        )
    warnings += [str(x) for x in ((m.get("reveil") or {}).get("avertissements") or [])][:4]
    startup = m.get("demarrage") or {}
    if startup.get("docker"):
        warnings.append(
            _t(
                "Cette machine fait tourner Lutin dans Docker : pour qu'il soit là après un réveil, le conteneur doit avoir « restart: unless-stopped » et Docker doit démarrer avec la machine."
            )
        )
    elif startup and startup.get("possible") and not startup.get("installe"):
        warnings.append(
            _t(
                "Lutin ne démarre pas tout seul sur cette machine : une fois réveillée, personne ne le lance et elle restera injoignable. Sur cette machine : Machines › Prêter cette machine › « Démarrer Lutin à l'ouverture de ma session » (et auto-connexion Windows pour un PC qui démarre sans personne)."
            )
        )
    return warnings


def view(m):
    """Return a machine for the page: never its token."""
    result = {k: m.get(k, "") for k in ("id", "nom", "adresse", "mac", "ajoutee")}
    result["mac_auto"] = bool(m.get("mac_auto"))
    result["avertissements"] = wake_warnings(m)
    return result


def cluster_active(reglage):
    """Is the Machines tab visible?

    The explicit setting wins; without a setting (None), it is visible as soon as a machine is paired or this one lends
    its engine.
    """
    if reglage is not None:
        return bool(reglage)
    return bool(read()) or bool(node_view().get("actif"))


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, REGISTRY, initial=True)
