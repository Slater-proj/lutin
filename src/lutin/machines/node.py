"""The NODE side: this machine lends its engine to paired machines.

Pairing codes, node tokens (kept hashed), the rights the owner grants or refuses, what the node tells about itself
(state, load, capabilities) and what it shares.
"""

import hashlib
import hmac
import os
import re
import secrets
import socket
import threading
import time
import uuid

from .. import power
from ..i18n import t as _t
from .state import (
    CHAT_KEYS,
    CODE_TTL_S,
    CODES,
    INFO_RUNNING,
    LOCK,
    MAX_CODES,
    NODE_INFO,
    PROBE_INFO_WAIT_S,
    RE_ID,
    _read,
    _write,
    log_event,
)
from .. import app_context as _context


def node():
    """Return {id, actif, jetons:[{empreinte, nom, date}]}: the identifier is created once and never changes."""
    with LOCK:
        data = _read("noeud.json", {})
        if not isinstance(data, dict) or not RE_ID.match(str(data.get("id", ""))):
            data = {"id": uuid.uuid4().hex, "actif": False, "jetons": []}
            _write("noeud.json", data)
        data.setdefault("jetons", [])
        data["actif"] = bool(data.get("actif"))
        return data


def node_active():
    """Tell whether this machine lends its engine."""
    return node()["actif"]


def node_enable(actif, niveau_local=False):
    """Lend (or stop lending) the engine of this machine.

    Refused at the "this machine only" level: nobody else could reach it anyway.
    """
    if actif and niveau_local:
        raise ValueError(
            _t(
                "Le niveau d'accès « cette machine seulement » n'accepte aucune autre machine : passe au niveau « réseau » (Accès) pour prêter le moteur."
            )
        )
    with LOCK:
        data = node()
        data["actif"] = bool(actif)
        _write("noeud.json", data)
    log_event("nœud {}".format("activé" if actif else "désactivé"))
    if actif:
        # The first read is the slowest: do it before pairing.
        threading.Thread(target=cached_cards, daemon=True, name="noeud-cartes-chaud").start()
    return node_view()


def node_new_code():
    """Return an 8-digit single-use code, valid 5 minutes, to type on the other Lutin. At most 3 codes wait."""
    with LOCK:
        now = time.time()
        for stale_code in [stale_code for stale_code, expiry in CODES.items() if expiry < now]:
            del CODES[stale_code]
        if len(CODES) >= MAX_CODES:
            del CODES[min(CODES, key=CODES.get)]
        code = f"{secrets.randbelow(10**8):08d}"
        CODES[code] = now + CODE_TTL_S
    return {"code": code[:4] + "-" + code[4:], "expire_dans": CODE_TTL_S}


def _fingerprint(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


EMPTY_INFO = {
    "mac": "",
    "reveil": {"pret": None, "carte": "", "avertissements": []},
    "demarrage": {"installe": False, "possible": False, "docker": False},
}


def node_info(ip_locale="", wait=1.5):
    """Return what this node tells the machine that pairs with it, so nothing has to be typed.

    That is its MAC address, whether it can be woken remotely, and whether Lutin starts by itself there. The
    computation runs programs (PowerShell on Windows: several seconds when cold), so it runs in the background and is
    kept 60 s. Pairing and probes never wait more than `attente` seconds; without an answer in time, empty information
    is returned and the other machine receives it at its next probe (`keep_info`).
    """
    now = time.monotonic()
    cached = NODE_INFO.get(ip_locale)
    stale = not cached or now - cached[0] >= 60
    event = None
    if stale:
        with LOCK:
            event = INFO_RUNNING.get(ip_locale)
            if event is None:
                event = INFO_RUNNING[ip_locale] = threading.Event()

                def work(done=event):
                    try:
                        NODE_INFO[ip_locale] = (time.monotonic(), _compute_info(ip_locale))
                    except Exception:  # noqa: BLE001  (one more piece of information: never a pairing that fails)
                        pass
                    finally:
                        with LOCK:
                            INFO_RUNNING.pop(ip_locale, None)
                        done.set()

                threading.Thread(target=work, daemon=True, name="noeud-infos").start()
        if not cached:
            event.wait(wait)
            cached = NODE_INFO.get(ip_locale)
    return cached[1] if cached else EMPTY_INFO


CARDS = {"t": -999.0, "v": None}


def cached_cards():
    """Return the network cards of this machine (the slowest to read: PowerShell on Windows), kept 60 s."""
    if CARDS["v"] is None or time.monotonic() - CARDS["t"] > 60:
        CARDS.update(t=time.monotonic(), v=power.network_adapters())
    return CARDS["v"]


def _compute_info(ip_locale):
    docker = os.environ.get("LUTIN_DOCKER") == "1"
    try:
        wake_info = power.wake_state(ip_locale, cartes=None if docker else cached_cards(), en_docker=docker)
    except Exception:  # noqa: BLE001  (one more piece of information: never a pairing that fails)
        wake_info = {"mac": "", "carte": "", "pret": None, "avertissements": []}
    try:
        startup = power.startup_state()
    except Exception:  # noqa: BLE001
        startup = {"installe": False, "possible": False}
    return {
        "mac": wake_info.get("mac", ""),
        "reveil": {k: wake_info.get(k) for k in ("pret", "carte", "avertissements")},
        "demarrage": {
            "installe": bool(startup.get("installe")),
            "possible": bool(startup.get("possible")),
            "docker": docker,
        },
    }


def node_exchange(code, nom_demandeur, ip_locale=""):
    """Exchange a valid code for a node token. Raise ValueError otherwise (same message for a wrong or expired code)."""
    digits = re.sub(r"\D", "", str(code or ""))
    name = re.sub(r"[^\w .-]", "", str(nom_demandeur or "")).strip()[:40] or "machine"
    with LOCK:
        data = node()
        expiry = CODES.pop(digits, None) if len(digits) == 8 else None
        if not data["actif"] or expiry is None or expiry < time.time():
            raise ValueError(_t("Code incorrect ou expiré, ou ce Lutin ne prête pas son moteur."))
        token = secrets.token_urlsafe(32)
        data["jetons"].append({"empreinte": _fingerprint(token), "nom": name, "date": time.strftime("%Y-%m-%d %H:%M")})
        _write("noeud.json", data)
    log_event(f"machine autorisée : {name}")
    return dict(node_info(ip_locale), jeton=token, id=data["id"], nom=socket.gethostname()[:40])


def node_token_valid(token):
    """Return the name of the authorized machine holding this token, or None. A node that is off recognizes nobody."""
    if not token or not node_active():
        return None
    seen = _fingerprint(str(token))
    for entry in node()["jetons"]:
        if hmac.compare_digest(entry["empreinte"], seen):
            return entry["nom"]
    return None


def node_revoke(nom):
    """Revoke every token of the machine with this name and return the node view."""
    with LOCK:
        data = node()
        before = len(data["jetons"])
        data["jetons"] = [entry for entry in data["jetons"] if entry["nom"] != nom]
        _write("noeud.json", data)
    if len(data["jetons"]) != before:
        log_event(f"machine révoquée : {nom}")
    return node_view()


def machine_name(nom):
    """Return a machine name cleaned as at pairing: letters, digits, spaces, "." and "-", 40 characters at most."""
    return re.sub(r"[^\w .-]", "", str(nom or "")).strip()[:40]


def node_rename(ancien, nouveau):
    """Give a clear name to an authorized machine (the one it sent is often the technical name of its computer).

    Its token stays valid and its pending requests follow it. Raises ValueError if the name is empty, LookupError if no
    machine is named `ancien`, FileExistsError if another one already has the new name.
    """
    clean_name = machine_name(nouveau)
    if not clean_name:
        raise ValueError(_t("Donne un nom (lettres, chiffres, espaces)."))
    with LOCK:
        data = node()
        if not any(entry["nom"] == ancien for entry in data["jetons"]):
            raise LookupError(ancien)
        if clean_name != ancien and any(entry["nom"] == clean_name for entry in data["jetons"]):
            raise FileExistsError(clean_name)
        for entry in data["jetons"]:
            if entry["nom"] == ancien:
                entry["nom"] = clean_name
        for request in data.get("demandes", []):
            if request.get("machine") == ancien:
                request["machine"] = clean_name
        _write("noeud.json", data)
    log_event(f"machine renommée : {ancien} → {clean_name}")
    return node_view()


def node_allow_shutdown(autoriser):
    """Allow (or not) paired machines to shut this one down. Off by default: the owner of THIS machine decides."""
    with LOCK:
        data = node()
        data["extinction"] = bool(autoriser)
        _write("noeud.json", data)
    log_event("extinction par une machine appairée : {}".format("autorisée" if autoriser else "interdite"))
    return node_view()


def node_allow_control(autoriser):
    """Allow (or not) paired machines to hold conversations ON this one.

    The whole turn runs here: models, tools, add-ons, files. Off by default: the owner of this machine decides. The
    rules of this machine apply (allowed folders, approvals asked) and every turn is logged.
    """
    with LOCK:
        data = node()
        data["piloter"] = bool(autoriser)
        _write("noeud.json", data)
    log_event(
        "conversations pilotées par une machine appairée : {}".format("autorisées" if autoriser else "interdites")
    )
    return node_view()


def node_allow_update(autoriser):
    """Allow (or not) paired machines to update Lutin on THIS machine. Off by default: the owner decides."""
    with LOCK:
        data = node()
        data["maj"] = bool(autoriser)
        _write("noeud.json", data)
    log_event("mise à jour par une machine appairée : {}".format("autorisée" if autoriser else "interdite"))
    return node_view()


# What a paired machine can ASK for (its owner accepts or refuses, never automatically).
REQUESTABLE_RIGHTS = (
    "piloter",
    "maj",
    "extinction",
)


MAX_REQUESTS = 20


def node_request(machine, droit):
    """A paired machine asks for a right (hold conversations here, update Lutin, shut down).

    Nothing is granted: the request waits for the answer of the owner of THIS machine.
    """
    if droit not in REQUESTABLE_RIGHTS:
        raise ValueError(_t("Droit inconnu."))
    with LOCK:
        data = node()
        if data.get(droit):
            return {"deja": True}
        requests = [
            request
            for request in data.get("demandes", [])
            if not (request.get("machine") == machine and request.get("droit") == droit)
        ]
        requests.append({"machine": str(machine)[:40], "droit": droit, "date": time.strftime("%Y-%m-%d %H:%M")})
        data["demandes"] = requests[-MAX_REQUESTS:]
        _write("noeud.json", data)
    log_event(f"{machine} demande l'autorisation « {droit} » (en attente de ta réponse)")
    return {"deja": False}


def node_answer_request(machine, droit, accepter):
    """The owner of THIS machine accepts or refuses a request.

    Accepting turns the right on (it can be turned off at any time); refusing deletes the request.
    """
    if droit not in REQUESTABLE_RIGHTS:
        raise ValueError(_t("Droit inconnu."))
    with LOCK:
        data = node()
        remaining = [
            request
            for request in data.get("demandes", [])
            if not (request.get("machine") == machine and request.get("droit") == droit)
        ]
        if len(remaining) == len(data.get("demandes", [])):
            raise ValueError(_t("Cette demande n'existe plus."))
        data["demandes"] = remaining
        if accepter:
            data[droit] = True
        _write("noeud.json", data)
    log_event("demande « {} » de {} : {}".format(droit, machine, "acceptée" if accepter else "refusée"))
    return node_view()


# What a paired machine can READ if its owner ticked it (never write). Conversations are driven instead (see
# `node_allow_control`).
RIGHTS = (
    "skills",
    "memoire",
)


def node_right(droit, actif):
    """The owner of THIS node allows (or not) paired machines to read its skills or memory. Off by default; logged."""
    if droit not in RIGHTS:
        raise ValueError(_t("Droit inconnu."))
    with LOCK:
        data = node()
        data.setdefault("droits", {})[droit] = bool(actif)
        _write("noeud.json", data)
    log_event("partage de {} avec les machines appairées : {}".format(droit, "autorisé" if actif else "interdit"))
    return node_view()


def node_rights():
    """Return {right: bool} for the readable rights."""
    rights = node().get("droits") or {}
    return {k: bool(rights.get(k)) for k in RIGHTS}


def node_share(kind, body):
    """Return what this node gives a paired machine to read.

    Raises PermissionError if the owner did not allow it. `genre` is one of: conversations (the list, to drive them),
    skills, skill, memoire.
    """
    from .. import core as _m

    right = {"conversations": "piloter", "skills": "skills", "skill": "skills", "memoire": "memoire"}.get(kind)
    if right is None:
        raise ValueError(_t("Demande inconnue."))
    if not (node().get("piloter") if right == "piloter" else node_rights()[right]):
        raise PermissionError(right)
    if kind == "conversations":
        return {
            "conversations": [
                {
                    "id": conversation["id"],
                    "titre": conversation.get("titre", ""),
                    "maj": conversation.get("maj", ""),
                    "messages": conversation.get("messages", 0),
                }
                for conversation in _m.conv_list()
                if not conversation.get("origine")
            ][:300]
        }
    if kind == "skills":
        return {"skills": [{"nom": nom, "titre": titre} for nom, titre in _m.list_skills()][:300]}
    if kind == "skill":
        nom = str(body.get("nom", ""))
        return {"nom": nom, "texte": _m.read_skill(nom)}
    return {"memoire": {nom: _m.read_memory(nom) for nom in ("CONTEXTE.md", "MEMOIRE.md")}}


def node_view():
    """Return the node as shown to its owner (never a token)."""
    data = node()
    return {
        "actif": data["actif"],
        "id": data["id"],
        "droits": node_rights(),
        "extinction": bool(data.get("extinction")),
        "maj": bool(data.get("maj")),
        "piloter": bool(data.get("piloter")),
        "extinction_en_attente": power.pending_shutdown(),
        "demandes": [dict(request) for request in data.get("demandes", [])],
        "autorisees": [{"nom": entry["nom"], "date": entry["date"]} for entry in data["jetons"]],
    }


def node_load(locale_occupee, distantes):
    """Return what the node says about its load: memory, and who uses its engine now (its user, paired machines).

    Read-only, nothing more.
    """
    from .. import core as _m

    ram, vram = _m.system_memory(), _m.video_memory()
    return {
        "locale_occupee": bool(locale_occupee),
        "distantes": int(distantes),
        "ram": {"total": ram["total"], "libre": ram["libre"]} if ram else None,
        "vram": {"total": vram["total"], "libre": vram["libre"], "nom": vram["nom"]} if vram else None,
    }


def node_state(moteur, modeles, ip_locale="", charge=None, demandeur=""):
    """Return what the node answers to `GET /api/noeud/etat`.

    Enough to know whether it is reachable and whether its engine can run the wanted model, plus its MAC address, its
    ability to be woken and its automatic startup.
    """
    from .. import core as _m

    data = node()
    return dict(
        node_info(ip_locale, wait=PROBE_INFO_WAIT_S),
        id=data["id"],
        moteur=moteur.id,
        moteur_nom=moteur.name,
        actif=bool(modeles.get("actif")),
        modeles=sorted(modeles.get("installes", []))[:500],
        charge=charge,
        droits=node_rights(),
        version=str(_m.VERSION),
        agir={
            "extinction": bool(data.get("extinction")),
            "maj": bool(data.get("maj")),
            "piloter": bool(data.get("piloter")),
        },
        # Only the requests FROM the machine that asks.
        demandes=sorted(
            {
                request["droit"]
                for request in data.get("demandes", [])
                if demandeur and request.get("machine") == demandeur
            }
        ),
    )


def node_capabilities(moteur, model):
    """Return the capabilities (tools, vision, thinking...) of a model of THIS node, or None when its engine does not say."""
    caps = moteur.model_capabilities(str(model or ""))
    return None if caps is None else sorted(caps)


def allowed_body(body):
    """Return the body of a conversation request, reduced to what the node agrees to pass on to its engine."""
    if (
        not isinstance(body, dict)
        or not isinstance(body.get("model"), str)
        or not isinstance(body.get("messages"), list)
    ):
        raise ValueError(_t("Demande invalide."))
    return {k: body[k] for k in CHAT_KEYS if k in body}


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CARDS, initial=True)
