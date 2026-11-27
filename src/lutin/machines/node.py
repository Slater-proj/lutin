"""The NODE side: this machine lends its engine to paired machines. Pairing codes, node tokens (kept hashed), the
rights the owner grants or refuses, what the node tells about itself (state, load, capabilities) and what it shares."""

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


def node():
    """{id, actif, jetons:[{empreinte, nom, date}]} — l'identifiant est créé une fois et ne change plus."""
    with LOCK:
        n = _read("noeud.json", {})
        if not isinstance(n, dict) or not RE_ID.match(str(n.get("id", ""))):
            n = {"id": uuid.uuid4().hex, "actif": False, "jetons": []}
            _write("noeud.json", n)
        n.setdefault("jetons", [])
        n["actif"] = bool(n.get("actif"))
        return n


def node_active():
    return node()["actif"]


def node_enable(actif, niveau_local=False):
    """Prête (ou cesse de prêter) le moteur de cette machine. Refusé au niveau « cette machine seulement » : personne d'autre ne pourrait de toute façon l'atteindre."""
    if actif and niveau_local:
        raise ValueError(
            _t(
                "Le niveau d'accès « cette machine seulement » n'accepte aucune autre machine : passe au niveau « réseau » (Accès) pour prêter le moteur."
            )
        )
    with LOCK:
        n = node()
        n["actif"] = bool(actif)
        _write("noeud.json", n)
    log_event("nœud {}".format("activé" if actif else "désactivé"))
    if actif:
        threading.Thread(
            target=cached_cards, daemon=True, name="noeud-cartes-chaud"
        ).start()  # la première fois est la plus lente : autant la faire avant l'appairage
    return node_view()


def node_new_code():
    """Un code à 8 chiffres, à usage unique, valable 5 minutes, à saisir sur l'autre Lutin. Au plus 3 codes en attente."""
    with LOCK:
        maintenant = time.time()
        for c in [c for c, fin in CODES.items() if fin < maintenant]:
            del CODES[c]
        if len(CODES) >= MAX_CODES:
            del CODES[min(CODES, key=CODES.get)]
        code = f"{secrets.randbelow(10**8):08d}"
        CODES[code] = maintenant + CODE_TTL_S
    return {"code": code[:4] + "-" + code[4:], "expire_dans": CODE_TTL_S}


def _fingerprint(jeton):
    return hashlib.sha256(jeton.encode("utf-8")).hexdigest()


EMPTY_INFO = {
    "mac": "",
    "reveil": {"pret": None, "carte": "", "avertissements": []},
    "demarrage": {"installe": False, "possible": False, "docker": False},
}


def node_info(ip_locale="", attente=1.5):
    """Ce que ce nœud transmet à la machine qui l'appaire, pour qu'elle n'ait rien à saisir : son adresse MAC, s'il peut être réveillé à distance, si Lutin démarre tout seul chez lui.
    Le calcul lance des programmes (PowerShell sous Windows : plusieurs secondes à froid) : il se fait en arrière-plan et gardé 60 s. L'appairage et les sondes n'attendent jamais plus de `attente` secondes ;
    sans réponse à temps, des informations vides sont rendues et l'autre machine les recevra à sa prochaine sonde (retenir_infos)."""
    maintenant = time.monotonic()
    gardee = NODE_INFO.get(ip_locale)
    perimee = not gardee or maintenant - gardee[0] >= 60
    evenement = None
    if perimee:
        with LOCK:
            evenement = INFO_RUNNING.get(ip_locale)
            if evenement is None:
                evenement = INFO_RUNNING[ip_locale] = threading.Event()

                def travail(ev=evenement):
                    try:
                        NODE_INFO[ip_locale] = (time.monotonic(), _compute_info(ip_locale))
                    except Exception:  # noqa: BLE001  (un renseignement de plus : jamais un appairage qui échoue)
                        pass
                    finally:
                        with LOCK:
                            INFO_RUNNING.pop(ip_locale, None)
                        ev.set()

                threading.Thread(target=travail, daemon=True, name="noeud-infos").start()
        if not gardee:
            evenement.wait(attente)
            gardee = NODE_INFO.get(ip_locale)
    return gardee[1] if gardee else EMPTY_INFO


CARDS = {"t": -999.0, "v": None}


def cached_cards():
    """Les cartes réseau de cette machine (le plus lent à lire : PowerShell sous Windows), gardées 60 s."""
    if CARDS["v"] is None or time.monotonic() - CARDS["t"] > 60:
        CARDS.update(t=time.monotonic(), v=power.network_adapters())
    return CARDS["v"]


def _compute_info(ip_locale):
    docker = os.environ.get("LUTIN_DOCKER") == "1"
    try:
        reveil = power.wake_state(ip_locale, cartes=None if docker else cached_cards(), en_docker=docker)
    except Exception:  # noqa: BLE001  (un renseignement de plus : jamais un appairage qui échoue)
        reveil = {"mac": "", "carte": "", "pret": None, "avertissements": []}
    try:
        demarrage = power.startup_state()
    except Exception:  # noqa: BLE001
        demarrage = {"installe": False, "possible": False}
    infos = {
        "mac": reveil.get("mac", ""),
        "reveil": {k: reveil.get(k) for k in ("pret", "carte", "avertissements")},
        "demarrage": {
            "installe": bool(demarrage.get("installe")),
            "possible": bool(demarrage.get("possible")),
            "docker": docker,
        },
    }
    return infos


def node_exchange(code, nom_demandeur, ip_locale=""):
    """Échange un code valide contre un jeton de nœud. Lève ValueError sinon (même message pour un code faux ou périmé)."""
    brut = re.sub(r"\D", "", str(code or ""))
    nom = re.sub(r"[^\w .-]", "", str(nom_demandeur or "")).strip()[:40] or "machine"
    with LOCK:
        n = node()
        fin = CODES.pop(brut, None) if len(brut) == 8 else None
        if not n["actif"] or fin is None or fin < time.time():
            raise ValueError(_t("Code incorrect ou expiré, ou ce Lutin ne prête pas son moteur."))
        jeton = secrets.token_urlsafe(32)
        n["jetons"].append({"empreinte": _fingerprint(jeton), "nom": nom, "date": time.strftime("%Y-%m-%d %H:%M")})
        _write("noeud.json", n)
    log_event(f"machine autorisée : {nom}")
    return dict(node_info(ip_locale), jeton=jeton, id=n["id"], nom=socket.gethostname()[:40])


def node_token_valid(jeton):
    """Le nom de la machine autorisée portant ce jeton, ou None. Un nœud éteint ne reconnaît personne."""
    if not jeton or not node_active():
        return None
    vu = _fingerprint(str(jeton))
    for j in node()["jetons"]:
        if hmac.compare_digest(j["empreinte"], vu):
            return j["nom"]
    return None


def node_revoke(nom):
    with LOCK:
        n = node()
        avant = len(n["jetons"])
        n["jetons"] = [j for j in n["jetons"] if j["nom"] != nom]
        _write("noeud.json", n)
    if len(n["jetons"]) != avant:
        log_event(f"machine révoquée : {nom}")
    return node_view()


def machine_name(nom):
    """Le nom d'une machine autorisée, nettoyé comme à l'appairage : lettres, chiffres, espaces, « . » et « - », 40 caractères au plus."""
    return re.sub(r"[^\w .-]", "", str(nom or "")).strip()[:40]


def node_rename(ancien, nouveau):
    """Donne un nom clair à une machine autorisée (celui qu'elle a envoyé est souvent le nom technique de son ordinateur). Son jeton reste valable ;
    ses demandes en attente la suivent. ValueError si le nom est vide, LookupError si aucune machine ne porte `ancien`, FileExistsError si une autre porte déjà le nouveau."""
    propre = machine_name(nouveau)
    if not propre:
        raise ValueError(_t("Donne un nom (lettres, chiffres, espaces)."))
    with LOCK:
        n = node()
        if not any(j["nom"] == ancien for j in n["jetons"]):
            raise LookupError(ancien)
        if propre != ancien and any(j["nom"] == propre for j in n["jetons"]):
            raise FileExistsError(propre)
        for j in n["jetons"]:
            if j["nom"] == ancien:
                j["nom"] = propre
        for d in n.get("demandes", []):
            if d.get("machine") == ancien:
                d["machine"] = propre
        _write("noeud.json", n)
    log_event(f"machine renommée : {ancien} → {propre}")
    return node_view()


def node_allow_shutdown(autoriser):
    """Les machines appairées peuvent-elles éteindre celle-ci ? Décoché par défaut : c'est le propriétaire de CETTE machine qui le décide."""
    with LOCK:
        n = node()
        n["extinction"] = bool(autoriser)
        _write("noeud.json", n)
    log_event("extinction par une machine appairée : {}".format("autorisée" if autoriser else "interdite"))
    return node_view()


def node_allow_control(autoriser):
    """Les machines appairées peuvent-elles mener des conversations SUR celle-ci (le tour entier s'exécute ici : modèles, outils, addons, fichiers) ? Décoché par défaut : le propriétaire de cette machine le décide.
    Les règles de cette machine s'appliquent (dossiers autorisés, accords demandés) ; chaque tour est journalisé."""
    with LOCK:
        n = node()
        n["piloter"] = bool(autoriser)
        _write("noeud.json", n)
    log_event(
        "conversations pilotées par une machine appairée : {}".format("autorisées" if autoriser else "interdites")
    )
    return node_view()


def node_allow_update(autoriser):
    """Les machines appairées peuvent-elles mettre Lutin à jour sur CETTE machine ? Décoché par défaut : c'est le propriétaire de cette machine qui le décide."""
    with LOCK:
        n = node()
        n["maj"] = bool(autoriser)
        _write("noeud.json", n)
    log_event("mise à jour par une machine appairée : {}".format("autorisée" if autoriser else "interdite"))
    return node_view()


REQUESTABLE_RIGHTS = (
    "piloter",
    "maj",
    "extinction",
)  # ce qu'une machine appairée peut DEMANDER (le propriétaire de celle-ci accepte ou refuse, jamais automatiquement)


MAX_REQUESTS = 20


def node_request(machine, droit):
    """Une machine appairée demande un droit (mener des conversations ici, mettre Lutin à jour, éteindre). Rien n'est accordé : la demande attend la réponse du propriétaire de CETTE machine."""
    if droit not in REQUESTABLE_RIGHTS:
        raise ValueError(_t("Droit inconnu."))
    with LOCK:
        n = node()
        if n.get(droit):
            return {"deja": True}
        demandes = [d for d in n.get("demandes", []) if not (d.get("machine") == machine and d.get("droit") == droit)]
        demandes.append({"machine": str(machine)[:40], "droit": droit, "date": time.strftime("%Y-%m-%d %H:%M")})
        n["demandes"] = demandes[-MAX_REQUESTS:]
        _write("noeud.json", n)
    log_event(f"{machine} demande l'autorisation « {droit} » (en attente de ta réponse)")
    return {"deja": False}


def node_answer_request(machine, droit, accepter):
    """Le propriétaire de CETTE machine accepte ou refuse une demande. Accepter active le droit (décochable à tout moment) ; refuser l'efface."""
    if droit not in REQUESTABLE_RIGHTS:
        raise ValueError(_t("Droit inconnu."))
    with LOCK:
        n = node()
        restantes = [d for d in n.get("demandes", []) if not (d.get("machine") == machine and d.get("droit") == droit)]
        if len(restantes) == len(n.get("demandes", [])):
            raise ValueError(_t("Cette demande n'existe plus."))
        n["demandes"] = restantes
        if accepter:
            n[droit] = True
        _write("noeud.json", n)
    log_event("demande « {} » de {} : {}".format(droit, machine, "acceptée" if accepter else "refusée"))
    return node_view()


RIGHTS = (
    "skills",
    "memoire",
)  # ce qu'une machine appairée peut LIRE si le propriétaire de celle-ci l'a coché (jamais écrire) ; les conversations, elles, se pilotent (voir noeud_autoriser_piloter)


def node_right(droit, actif):
    """Le propriétaire de CE nœud autorise (ou non) les machines appairées à lire ses conversations, ses skills ou sa mémoire. Décoché par défaut ; journalisé."""
    if droit not in RIGHTS:
        raise ValueError(_t("Droit inconnu."))
    with LOCK:
        n = node()
        n.setdefault("droits", {})[droit] = bool(actif)
        _write("noeud.json", n)
    log_event("partage de {} avec les machines appairées : {}".format(droit, "autorisé" if actif else "interdit"))
    return node_view()


def node_rights():
    d = node().get("droits") or {}
    return {k: bool(d.get(k)) for k in RIGHTS}


def node_share(genre, corps):
    """Ce que ce nœud donne à lire à une machine appairée. PermissionError si le propriétaire ne l'a pas autorisé. genre : conversations (la liste, pour les piloter), skills, skill, memoire."""
    from .. import core as _m

    droit = {"conversations": "piloter", "skills": "skills", "skill": "skills", "memoire": "memoire"}.get(genre)
    if droit is None:
        raise ValueError(_t("Demande inconnue."))
    if not (node().get("piloter") if droit == "piloter" else node_rights()[droit]):
        raise PermissionError(droit)
    if genre == "conversations":
        return {
            "conversations": [
                {"id": c["id"], "titre": c.get("titre", ""), "maj": c.get("maj", ""), "messages": c.get("messages", 0)}
                for c in _m.conv_list()
                if not c.get("origine")
            ][:300]
        }
    if genre == "skills":
        return {"skills": [{"nom": nom, "titre": titre} for nom, titre in _m.list_skills()][:300]}
    if genre == "skill":
        nom = str(corps.get("nom", ""))
        return {"nom": nom, "texte": _m.read_skill(nom)}
    return {"memoire": {nom: _m.read_memory(nom) for nom in ("CONTEXTE.md", "MEMOIRE.md")}}


def node_view():
    n = node()
    return {
        "actif": n["actif"],
        "id": n["id"],
        "droits": node_rights(),
        "extinction": bool(n.get("extinction")),
        "maj": bool(n.get("maj")),
        "piloter": bool(n.get("piloter")),
        "extinction_en_attente": power.pending_shutdown(),
        "demandes": [dict(d) for d in n.get("demandes", [])],
        "autorisees": [{"nom": j["nom"], "date": j["date"]} for j in n["jetons"]],
    }


def node_load(locale_occupee, distantes):
    """Ce que le nœud dit de sa charge : mémoire, et qui utilise son moteur en ce moment (son utilisateur, des machines appairées). Lecture seule, rien de plus."""
    from .. import core as _m

    ram, vram = _m.system_memory(), _m.video_memory()
    return {
        "locale_occupee": bool(locale_occupee),
        "distantes": int(distantes),
        "ram": {"total": ram["total"], "libre": ram["libre"]} if ram else None,
        "vram": {"total": vram["total"], "libre": vram["libre"], "nom": vram["nom"]} if vram else None,
    }


def node_state(moteur, modeles, ip_locale="", charge=None, demandeur=""):
    """Ce que le nœud répond à `GET /api/noeud/etat` : de quoi savoir s'il est joignable et si son moteur peut faire tourner le modèle voulu, plus son adresse MAC, son aptitude au réveil et son démarrage automatique."""
    from .. import core as _m

    n = node()
    return dict(
        node_info(ip_locale, attente=PROBE_INFO_WAIT_S),
        id=n["id"],
        moteur=moteur.id,
        moteur_nom=moteur.nom,
        actif=bool(modeles.get("actif")),
        modeles=sorted(modeles.get("installes", []))[:500],
        charge=charge,
        droits=node_rights(),
        version=str(_m.VERSION),
        agir={"extinction": bool(n.get("extinction")), "maj": bool(n.get("maj")), "piloter": bool(n.get("piloter"))},
        demandes=sorted({d["droit"] for d in n.get("demandes", []) if demandeur and d.get("machine") == demandeur}),
    )  # seulement les demandes DE celui qui interroge


def node_capabilities(moteur, modele):
    """Les capacités (outils, vision, réflexion…) d'un modèle de CE nœud, ou None quand son moteur ne le dit pas."""
    caps = moteur.capacites(str(modele or ""))
    return None if caps is None else sorted(caps)


def allowed_body(corps):
    """Le corps d'une demande de conversation, réduit à ce que le nœud accepte de transmettre à son moteur."""
    if (
        not isinstance(corps, dict)
        or not isinstance(corps.get("model"), str)
        or not isinstance(corps.get("messages"), list)
    ):
        raise ValueError(_t("Demande invalide."))
    return {k: corps[k] for k in CHAT_KEYS if k in corps}
