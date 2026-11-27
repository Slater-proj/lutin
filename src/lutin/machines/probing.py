"""The state of a paired machine (four states, and the step shown on the page): probes kept a few seconds, checked
against the paired node identifier, a background watch, and the lists cleared when a machine stops answering."""

import threading
import time
import urllib.error

from ..i18n import t as _t
from . import client
from .node import REQUESTABLE_RIGHTS, RIGHTS
from .registry import keep_info, read, view
from .state import (
    CONVERSATIONS,
    LAST_STATE,
    LOCK,
    PROBE_TIMEOUT_S,
    PROBE_TTL_S,
    PROBES,
    REMOTE_UPDATE,
    REMOTES,
    SHUTDOWN,
    SHUTDOWN_TIMEOUT_S,
    SYNC,
    SYNC_TIMEOUT_S,
    UPDATE_TIMEOUT_S,
    WAITING_PROBE_TTL_S,
    WAKE_PROBE_TIMEOUT_S,
    WAKING,
    log_event,
)
from .waking import _host_on, _on_during_wake, _resume_wakes, _with_wake


def probe(m, modele="", ouvrir=None, maintenant=time.monotonic, force=False):
    """{etat, detail, modeles} : injoignable · joignable (le nœud répond mais n'a pas ce modèle ou son moteur est arrêté) · operationnel. Gardé 10 s. Vérifie que c'est bien la machine appairée."""
    with LOCK:
        gardee = PROBES.get(m["id"])
        if (
            gardee
            and not force
            and maintenant() - gardee[0]
            < (PROBE_TTL_S if gardee[1].get("etat") == "operationnel" else WAITING_PROBE_TTL_S)
            and gardee[2] == modele
        ):
            return gardee[1]
    charge, droits, version, agir, allumee, demandes = None, {}, "", {}, False, []
    _resume_wakes()
    try:
        rep = client._json(
            m, "/api/noeud/etat", ouvrir=ouvrir, delai=WAKE_PROBE_TIMEOUT_S if m["id"] in WAKING else PROBE_TIMEOUT_S
        )  # une machine qui vient de démarrer répond lentement : plus de patience pendant un réveil
        if rep.get("id") == m["id"]:
            keep_info(m, rep)
            charge = rep.get("charge") if isinstance(rep.get("charge"), dict) else None
            droits = {k: bool((rep.get("droits") or {}).get(k)) for k in RIGHTS}
            version = str(rep.get("version") or "")[:30]
            agir = {k: bool((rep.get("agir") or {}).get(k)) for k in ("extinction", "maj", "piloter")}
            demandes = [d for d in (rep.get("demandes") or []) if d in REQUESTABLE_RIGHTS]
        if rep.get("id") != m["id"]:
            r = {
                "etat": "injoignable",
                "detail": _t("Ce n'est plus la même machine à cette adresse : rien ne lui est envoyé."),
                "modeles": [],
            }
        elif not rep.get("actif"):
            r = {"etat": "joignable", "detail": _t("La machine répond, mais son moteur est arrêté."), "modeles": []}
        elif modele and modele not in rep.get("modeles", []):
            r = {
                "etat": "joignable",
                "detail": _t("La machine répond, mais le modèle « {} » n'y est pas installé.").format(modele),
                "modeles": rep.get("modeles", []),
            }
        else:
            r = {
                "etat": "operationnel",
                "detail": _t("Moteur opérationnel : {}.").format(rep.get("moteur_nom") or rep.get("moteur") or "?"),
                "modeles": rep.get("modeles", []),
            }
    except urllib.error.HTTPError as e:
        r = {
            "etat": "injoignable",
            "detail": _t("La machine refuse ce Lutin (erreur {}) : l'autorisation a peut-être été retirée.").format(
                e.code
            ),
            "modeles": [],
        }
    except (urllib.error.URLError, OSError, ValueError) as e:
        allumee = _host_on(e) or _on_during_wake(m, maintenant)
        r = {
            "etat": "injoignable",
            "detail": _t("Pas de réponse (éteinte, hors réseau ou Lutin arrêté)."),
            "modeles": [],
        }
    r = _with_wake(
        m,
        dict(
            r,
            charge=charge,
            droits=droits,
            version=version,
            agir=agir,
            demandes=demandes,
            maj_disponible=_update_available(version),
        ),
        maintenant,
        allumee,
    )
    r = dict(r, **_step(m, r, allumee))
    _record(m, r["etat"], maintenant, r, modele)
    return r


def _update_available(version_distante):
    """Vrai si la version de CETTE machine est plus récente que celle de la machine distante : Lutin n'y est pas à jour."""
    if not version_distante:
        return False
    from .. import updates, core as _m

    return updates.newer(str(_m.VERSION), version_distante)


def _step(m, r, allumee):
    """Où en est la machine, pour la page : eteinte · reveil (paquet envoyé) · allumee (le système répond, pas Lutin) · lutin (Lutin répond, moteur pas prêt) · synchro (relecture de ses modèles et conversations) · pret ·
    extinction (demandée, en cours) · maj (mise à jour demandée, Lutin redémarre). `dans_s` : secondes restantes avant l'extinction."""
    maintenant = time.monotonic()
    with LOCK:
        arret = SHUTDOWN.get(m["id"])
        if arret is not None and maintenant - arret > SHUTDOWN_TIMEOUT_S:
            SHUTDOWN.pop(m["id"], None)
            arret = None
        majd = REMOTE_UPDATE.get(m["id"])
        if majd is not None and (
            maintenant - majd[0] > UPDATE_TIMEOUT_S or (r.get("version") and r["version"] != majd[1])
        ):
            REMOTE_UPDATE.pop(m["id"], None)
            majd = None
        if r["etat"] == "injoignable" or r["etat"] == "reveil_envoye":
            if arret is not None:
                SHUTDOWN.pop(m["id"], None)  # elle ne répond plus : c'est fait
            if majd is not None:
                return {"etape": "maj", "dans_s": 0}
            if r.get("reveil_echec"):
                return {
                    "etape": "eteinte",
                    "dans_s": 0,
                }  # le réveil n'a pas abouti : « pas démarrée », avec la raison (et le bouton Réveiller)
            return {
                "etape": "allumee" if allumee else ("reveil" if r["etat"] == "reveil_envoye" else "eteinte"),
                "dans_s": 0,
            }
        if arret is not None:
            return {"etape": "extinction", "dans_s": max(0, round(30 - (maintenant - arret)))}
        if majd is not None:
            return {"etape": "maj", "dans_s": 0}
        if r["etat"] == "joignable":
            return {"etape": "lutin", "dans_s": 0}
        s = SYNC.get(m["id"]) or {}
        coince = (
            maintenant - s.get("debut", maintenant) > SYNC_TIMEOUT_S
        )  # une relecture qui n'aboutit pas ne garde pas la machine « en synchronisation » indéfiniment
        return {"etape": "pret" if (s.get("modeles") and s.get("conv")) or coince else "synchro", "dans_s": 0}


def _record(m, etat, maintenant, resultat, modele):
    with LOCK:
        PROBES[m["id"]] = (maintenant(), resultat, modele)
        if LAST_STATE.get(m["id"]) != etat:
            LAST_STATE[m["id"]] = etat
            log_event("{} : {}".format(m["nom"], etat))  # un trait à chaque CHANGEMENT d'état, jamais à chaque sonde
            if etat in ("operationnel", "joignable"):
                REMOTES["t"] = CONVERSATIONS["t"] = (
                    0.0  # elle vient de répondre : ses modèles et ses conversations sont relus tout de suite
                )
                SYNC[m["id"]] = {"modeles": False, "conv": False, "debut": time.monotonic()}
            else:
                forget_machine(m["id"])  # elle ne répond plus : ses modèles et ses conversations ne sont plus proposés


FRESHNESS_S = 40  # une machine n'est proposée (modèles, conversations) que si elle a répondu depuis moins que ça
WATCH = {"en_cours": False}


def _recent(ident):
    """Vrai si la machine a répondu à une sonde récente : sans cela, une machine éteinte resterait « opérationnelle » dans les listes tant que personne ne la sonde."""
    g = PROBES.get(ident)
    return bool(g) and time.monotonic() - g[0] < FRESHNESS_S


def watch(attente=False):
    """Garde l'état des machines à jour sans que la page Machines soit ouverte : une sonde en arrière-plan quand la dernière date de plus de la moitié de la fraîcheur.
    Une machine qui ne répond plus disparaît des listes en quelques secondes ; quand elle répond de nouveau, ses modèles et conversations reviennent (voir _noter)."""
    machines = read()
    with LOCK:
        a_faire = [
            m for m in machines if not PROBES.get(m["id"]) or time.monotonic() - PROBES[m["id"]][0] > FRESHNESS_S / 2
        ]
        if not a_faire or WATCH["en_cours"]:
            return
        WATCH["en_cours"] = True

    def travail():
        try:
            for m in a_faire:
                try:
                    probe(m, "")
                except Exception:  # noqa: BLE001
                    pass
        finally:
            with LOCK:
                WATCH["en_cours"] = False

    if attente:
        travail()
    else:
        threading.Thread(target=travail, daemon=True, name="machines-veille").start()


def clear_lists():
    """Mode multi-machines désactivé : plus aucune liste distante gardée en mémoire (elles se reconstruisent à la réactivation)."""
    with LOCK:
        REMOTES.update(t=0.0, v=[])
        CONVERSATIONS.update(t=0.0, v=[])
        SYNC.clear()


def forget_machine(ident):
    """Plus rien de cette machine dans les listes (modèles à choisir, conversations en jaune) : on ne peut plus lui parler."""
    with LOCK:
        REMOTES["v"] = [d for d in REMOTES["v"] if d["id"] != ident]
        CONVERSATIONS["v"] = [c for c in CONVERSATIONS["v"] if c["machine"] != ident]
        SYNC.pop(ident, None)


def _sync_done(cle, ids):
    with LOCK:
        for i in ids:
            if i in SYNC:
                SYNC[i][cle] = True


def report_failure(m, modele=""):
    """Une demande vers cette machine a échoué : elle passe injoignable tout de suite (la suivante répond en local sans réessayer)."""
    _record(
        m,
        "injoignable",
        time.monotonic,
        {"etat": "injoignable", "detail": _t("Pas de réponse (éteinte, hors réseau ou Lutin arrêté)."), "modeles": []},
        modele,
    )


def states(modele="", ouvrir=None, choisie=""):
    """Pour la page Machines : chaque machine avec son état. Le modèle choisi ici n'est cherché que sur la machine CHOISIE pour répondre : les autres ont leurs propres modèles, ce n'est pas un défaut."""
    return [dict(view(m), **probe(m, modele if m["id"] == choisie else "", ouvrir)) for m in read()]


BACKGROUND_PROBES = (
    set()
)  # id des machines dont une sonde tourne en arrière-plan (etats_sans_attente) : une seule à la fois par machine


def states_without_waiting(modele="", choisie="", maintenant=time.monotonic):
    """Comme states(), sans jamais attendre le réseau (API v1, ADR 0016) : chaque machine avec son dernier état connu, et une sonde lancée en arrière-plan
    quand cet état a vieilli. Une machine jamais sondée depuis le démarrage est « inconnu » jusqu'à la réponse de sa sonde."""
    sortie = []
    for m in read():
        voulu = modele if m["id"] == choisie else ""
        with LOCK:
            gardee = PROBES.get(m["id"])
            fraiche = (
                bool(gardee)
                and gardee[2] == voulu
                and maintenant() - gardee[0]
                < (PROBE_TTL_S if gardee[1].get("etat") == "operationnel" else WAITING_PROBE_TTL_S)
            )
            lancer = not fraiche and m["id"] not in BACKGROUND_PROBES
            if lancer:
                BACKGROUND_PROBES.add(m["id"])
        if lancer:
            threading.Thread(target=_probe_in_background, args=(m, voulu), daemon=True, name="machines-sonde").start()
        etat = (
            gardee[1]
            if gardee
            else {
                "etat": "inconnu",
                "detail": _t("Pas encore de nouvelles de cette machine : sa réponse arrive."),
                "modeles": [],
            }
        )
        sortie.append(dict(view(m), **etat))
    return sortie


def _probe_in_background(m, modele):
    try:
        probe(m, modele)
    except Exception as erreur:  # noqa: BLE001  (une sonde ratée laisse le dernier état connu ; la suivante réessaiera)
        log_event("sonde de {} impossible : {!r}".format(m.get("nom", "?"), erreur))
    finally:
        with LOCK:
            BACKGROUND_PROBES.discard(m["id"])
