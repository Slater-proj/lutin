"""The state of a paired machine (four states, and the step shown on the page).

Probes are kept a few seconds and checked against the paired node identifier; a background watch keeps them fresh, and
the lists are cleared when a machine stops answering.
"""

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
from .. import app_context as _context


def probe(m, model="", opener=None, now=time.monotonic, force=False):
    """Return {etat, detail, modeles}: injoignable, joignable or operationnel.

    "joignable" means the node answers but does not have this model or its engine is stopped. The result is kept 10 s.
    It checks that this is really the paired machine.
    """
    with LOCK:
        cached = PROBES.get(m["id"])
        if (
            cached
            and not force
            and now() - cached[0] < (PROBE_TTL_S if cached[1].get("etat") == "operationnel" else WAITING_PROBE_TTL_S)
            and cached[2] == model
        ):
            return cached[1]
    load, rights, version, can_act, is_on, requests = None, {}, "", {}, False, []
    _resume_wakes()
    try:
        # A machine that has just started answers slowly: more patience during a wake.
        reply = client._json(
            m, "/api/noeud/etat", opener=opener, timeout=WAKE_PROBE_TIMEOUT_S if m["id"] in WAKING else PROBE_TIMEOUT_S
        )
        if reply.get("id") == m["id"]:
            keep_info(m, reply)
            load = reply.get("charge") if isinstance(reply.get("charge"), dict) else None
            rights = {k: bool((reply.get("droits") or {}).get(k)) for k in RIGHTS}
            version = str(reply.get("version") or "")[:30]
            can_act = {k: bool((reply.get("agir") or {}).get(k)) for k in ("extinction", "maj", "piloter")}
            requests = [right for right in (reply.get("demandes") or []) if right in REQUESTABLE_RIGHTS]
        if reply.get("id") != m["id"]:
            result = {
                "etat": "injoignable",
                "detail": _t("Ce n'est plus la même machine à cette adresse : rien ne lui est envoyé."),
                "modeles": [],
            }
        elif not reply.get("actif"):
            result = {
                "etat": "joignable",
                "detail": _t("La machine répond, mais son moteur est arrêté."),
                "modeles": [],
            }
        elif model and model not in reply.get("modeles", []):
            result = {
                "etat": "joignable",
                "detail": _t("La machine répond, mais le modèle « {} » n'y est pas installé.").format(model),
                "modeles": reply.get("modeles", []),
            }
        else:
            result = {
                "etat": "operationnel",
                "detail": _t("Moteur opérationnel : {}.").format(reply.get("moteur_nom") or reply.get("moteur") or "?"),
                "modeles": reply.get("modeles", []),
            }
    except urllib.error.HTTPError as error:
        error.close()
        result = {
            "etat": "injoignable",
            "detail": _t("La machine refuse ce Lutin (erreur {}) : l'autorisation a peut-être été retirée.").format(
                error.code
            ),
            "modeles": [],
        }
    except (urllib.error.URLError, OSError, ValueError) as error:
        is_on = _host_on(error) or _on_during_wake(m, now)
        result = {
            "etat": "injoignable",
            "detail": _t("Pas de réponse (éteinte, hors réseau ou Lutin arrêté)."),
            "modeles": [],
        }
    result = _with_wake(
        m,
        dict(
            result,
            charge=load,
            droits=rights,
            version=version,
            agir=can_act,
            demandes=requests,
            maj_disponible=_update_available(version),
        ),
        now,
        is_on,
    )
    result = dict(result, **_step(m, result, is_on))
    _record(m, result["etat"], now, result, model)
    return result


def _update_available(remote_version):
    """True if the version of THIS machine is newer than the remote machine's: Lutin is not up to date there."""
    if not remote_version:
        return False
    from .. import updates, core as _m

    return updates.newer(str(_m.VERSION), remote_version)


def _step(m, result, is_on):
    """Return where the machine stands, for the page.

    The steps are: eteinte, reveil (packet sent), allumee (the system answers, not Lutin), lutin (Lutin answers, engine
    not ready), synchro (its models and conversations are being read again), pret, extinction (requested, in
    progress), maj (update requested, Lutin restarts). `dans_s`: seconds left before the shutdown.
    """
    now = time.monotonic()
    with LOCK:
        shutdown_at = SHUTDOWN.get(m["id"])
        if shutdown_at is not None and now - shutdown_at > SHUTDOWN_TIMEOUT_S:
            SHUTDOWN.pop(m["id"], None)
            shutdown_at = None
        update_at = REMOTE_UPDATE.get(m["id"])
        if update_at is not None and (
            now - update_at[0] > UPDATE_TIMEOUT_S or (result.get("version") and result["version"] != update_at[1])
        ):
            REMOTE_UPDATE.pop(m["id"], None)
            update_at = None
        if result["etat"] == "injoignable" or result["etat"] == "reveil_envoye":
            if shutdown_at is not None:
                # It no longer answers: it is done.
                SHUTDOWN.pop(m["id"], None)
            if update_at is not None:
                return {"etape": "maj", "dans_s": 0}
            if result.get("reveil_echec"):
                # The wake did not succeed: "not started", with the reason (and the Wake button).
                return {"etape": "eteinte", "dans_s": 0}
            return {
                "etape": "allumee" if is_on else ("reveil" if result["etat"] == "reveil_envoye" else "eteinte"),
                "dans_s": 0,
            }
        if shutdown_at is not None:
            return {"etape": "extinction", "dans_s": max(0, round(30 - (now - shutdown_at)))}
        if update_at is not None:
            return {"etape": "maj", "dans_s": 0}
        if result["etat"] == "joignable":
            return {"etape": "lutin", "dans_s": 0}
        sync = SYNC.get(m["id"]) or {}
        # A reading that does not complete does not keep the machine "synchronizing" forever.
        stuck = now - sync.get("debut", now) > SYNC_TIMEOUT_S
        return {"etape": "pret" if (sync.get("modeles") and sync.get("conv")) or stuck else "synchro", "dans_s": 0}


def _record(m, state, now, result, model):
    """Remember a probe result and log the state when it CHANGED."""
    with LOCK:
        PROBES[m["id"]] = (now(), result, model)
        if LAST_STATE.get(m["id"]) != state:
            LAST_STATE[m["id"]] = state
            # One line at each CHANGE of state, never at each probe.
            log_event("{} : {}".format(m["nom"], state))
            if state in ("operationnel", "joignable"):
                # It has just answered: its models and conversations are read again at once.
                REMOTES["t"] = CONVERSATIONS["t"] = 0.0
                SYNC[m["id"]] = {"modeles": False, "conv": False, "debut": time.monotonic()}
            else:
                # It no longer answers: its models and conversations are no longer offered.
                forget_machine(m["id"])


# A machine is offered (models, conversations) only if it answered more recently than this.
FRESHNESS_S = 40
WATCH = {"en_cours": False}


def _recent(ident):
    """True if the machine answered a recent probe: otherwise an off machine would stay "operational" in the lists."""
    entry = PROBES.get(ident)
    return bool(entry) and time.monotonic() - entry[0] < FRESHNESS_S


def watch(wait=False):
    """Keep the state of the machines up to date without the Machines page being open.

    A probe runs in the background when the last one is older than half the freshness. A machine that stops answering
    disappears from the lists within seconds; when it answers again, its models and conversations come back (see
    `_record`).
    """
    machines = read()
    with LOCK:
        due = [
            m for m in machines if not PROBES.get(m["id"]) or time.monotonic() - PROBES[m["id"]][0] > FRESHNESS_S / 2
        ]
        if not due or WATCH["en_cours"]:
            return
        WATCH["en_cours"] = True

    def work():
        try:
            for m in due:
                try:
                    probe(m, "")
                except Exception:  # noqa: BLE001
                    pass
        finally:
            with LOCK:
                WATCH["en_cours"] = False

    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True, name="machines-veille").start()


def clear_lists():
    """Multi-machine mode is off: no remote list is kept in memory (they are rebuilt on reactivation)."""
    with LOCK:
        REMOTES.update(t=0.0, v=[])
        CONVERSATIONS.update(t=0.0, v=[])
        SYNC.clear()


def forget_machine(ident):
    """Remove everything of this machine from the lists (models to choose, conversations): it can no longer be talked to."""
    with LOCK:
        REMOTES["v"] = [entry for entry in REMOTES["v"] if entry["id"] != ident]
        CONVERSATIONS["v"] = [conversation for conversation in CONVERSATIONS["v"] if conversation["machine"] != ident]
        SYNC.pop(ident, None)


def _sync_done(key, ids):
    """Mark `key` ("modeles" or "conv") as read again for these machines."""
    with LOCK:
        for machine_id in ids:
            if machine_id in SYNC:
                SYNC[machine_id][key] = True


def report_failure(m, model=""):
    """A request to this machine failed: it becomes unreachable at once (the next one is answered locally, no retry)."""
    _record(
        m,
        "injoignable",
        time.monotonic,
        {"etat": "injoignable", "detail": _t("Pas de réponse (éteinte, hors réseau ou Lutin arrêté)."), "modeles": []},
        model,
    )


def states(model="", opener=None, choisie=""):
    """For the Machines page: each machine with its state.

    The model chosen here is looked for only on the machine CHOSEN to answer: the others have their own models, which
    is not a defect.
    """
    return [dict(view(m), **probe(m, model if m["id"] == choisie else "", opener)) for m in read()]


# Ids of the machines with a probe running in the background (`states_without_waiting`): one at a time per machine.
BACKGROUND_PROBES = set()


def states_without_waiting(model="", choisie="", now=time.monotonic):
    """Like `states()`, but never waiting for the network (API v1, ADR 0016).

    Each machine comes with its last known state, and a probe is started in the background when that state is old. A
    machine never probed since startup is "inconnu" until its probe answers.
    """
    rows = []
    for m in read():
        wanted = model if m["id"] == choisie else ""
        with LOCK:
            cached = PROBES.get(m["id"])
            fresh = (
                bool(cached)
                and cached[2] == wanted
                and now() - cached[0]
                < (PROBE_TTL_S if cached[1].get("etat") == "operationnel" else WAITING_PROBE_TTL_S)
            )
            start = not fresh and m["id"] not in BACKGROUND_PROBES
            if start:
                BACKGROUND_PROBES.add(m["id"])
        if start:
            threading.Thread(target=_probe_in_background, args=(m, wanted), daemon=True, name="machines-sonde").start()
        state = (
            cached[1]
            if cached
            else {
                "etat": "inconnu",
                "detail": _t("Pas encore de nouvelles de cette machine : sa réponse arrive."),
                "modeles": [],
            }
        )
        rows.append(dict(view(m), **state))
    return rows


def _probe_in_background(m, model):
    """Probe a machine from a background thread; a failed probe keeps the last known state."""
    try:
        probe(m, model)
    except Exception as error:  # noqa: BLE001  (a failed probe leaves the last known state; the next one will retry)
        log_event("sonde de {} impossible : {!r}".format(m.get("nom", "?"), error))
    finally:
        with LOCK:
            BACKGROUND_PROBES.discard(m["id"])


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, BACKGROUND_PROBES)
_context.register(__name__, WATCH, initial=True)
