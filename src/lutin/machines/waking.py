"""Waking a machine (Wake-on-LAN) and following it until Lutin answers there.

The wakes in progress survive a restart of this Lutin, a refused connection proves the machine is on, and a wake that
does not succeed says why.
"""

import time
import urllib.parse

from .. import power
from ..i18n import t as _t
from .registry import find, wake_warnings
from .state import (
    _WAKES_RESUMED,
    ANSWERED,
    HAS_ANSWERED,
    LOCK,
    ON_CHECK_S,
    ON_SINCE,
    POWERED_ON,
    PROBES,
    RE_ID,
    STABLE_ANSWER_S,
    WAKE_FAILED,
    WAKING,
    UnknownMachine,
    _read,
    _write,
    log_event,
)


# Replaceable (tests); by default `power.host_is_up`.
HOST_ON = None


def _save_wakes():
    """Write the wakes in progress (real time) to disk.

    If THIS Lutin restarts while the other machine is starting, the sequence resumes where it was instead of forgetting
    everything.
    """
    remaining = {i: round(time.time() - (time.monotonic() - t)) for i, t in WAKING.items()}
    try:
        _write("reveils.json", remaining)
    except OSError:
        pass


def _resume_wakes():
    """Once per process: the wakes saved on disk that are not stale become "in progress" again."""
    if _WAKES_RESUMED["fait"]:
        return
    _WAKES_RESUMED["fait"] = True
    saved = _read("reveils.json", {})
    for ident, when in saved.items() if isinstance(saved, dict) else []:
        try:
            age = time.time() - float(when or 0)
        except (TypeError, ValueError):
            continue
        if -2 <= age < power.WAKE_WAIT_S and ident not in WAKING and RE_ID.match(str(ident)):
            WAKING[ident] = time.monotonic() - max(age, 0)


def _on_during_wake(m, now=time.monotonic):
    """During a wake only: does the machine's system answer (even if Lutin or its firewall does not answer yet)?

    The proofs are independent of Lutin: see `power.host_is_up`. Windows drops the connections its firewall refuses
    instead of saying "refused": without this, a machine that is on stayed at "wake sent" forever.
    """
    if m["id"] not in WAKING:
        return False
    with LOCK:
        kept = POWERED_ON.get(m["id"])
        if kept and now() - kept[0] < ON_CHECK_S:
            return kept[1]
    host = urllib.parse.urlparse(m["adresse"]).hostname or ""
    try:
        port = urllib.parse.urlparse(m["adresse"]).port or 0
    except ValueError:
        port = 0
    try:
        verdict = bool(host) and bool((HOST_ON or power.host_is_up)(host, m.get("mac", ""), port))
    except Exception:  # noqa: BLE001  (one more finding: never a broken page)
        verdict = False
    with LOCK:
        POWERED_ON[m["id"]] = (now(), verdict)
        if verdict:
            ON_SINCE.setdefault(m["id"], now())
    return verdict


def _host_on(error):
    """Tell whether an error proves the machine is on.

    A REFUSED connection proves it (its system answers while Lutin does not run there); no answer at all means off or
    off the network.
    """
    cause = getattr(error, "reason", error)
    return isinstance(cause, ConnectionRefusedError) or getattr(cause, "errno", None) in (111, 10061)


def _with_wake(m, result, now=time.monotonic, is_on=False):
    """A wake was sent and the machine does not answer yet: the "wake sent" state, with what is known.

    As soon as it answers, the wake mark is cleared. After `power.WAKE_WAIT_S` (five minutes) without an answer from
    Lutin, the wake is declared failed: the state goes back to "not started", with the most likely REASON (machine off,
    or on without Lutin), until the next wake.
    """
    with LOCK:
        sent_at = WAKING.get(m["id"])
        if result["etat"] != "injoignable":
            WAKE_FAILED.pop(m["id"], None)
            if sent_at is not None:
                HAS_ANSWERED[m["id"]] = True
                since = ANSWERED.setdefault(m["id"], now())
                if now() - since < STABLE_ANSWER_S:
                    # Lutin answers, but for too short a time to say the wake is over: if it disappears again (it is
                    # restarting), the sequence goes on.
                    return result
                log_event("{} répond depuis {} s : réveil terminé".format(m["nom"], round(now() - since)))
            for table in (WAKING, POWERED_ON, ON_SINCE, ANSWERED, HAS_ANSWERED):
                table.pop(m["id"], None)
            _save_wakes()
            return result
        # It no longer answers: the stability count starts again from zero.
        ANSWERED.pop(m["id"], None)
        if sent_at is None:
            if m["id"] in WAKE_FAILED:
                return dict(result, detail=WAKE_FAILED[m["id"]], reveil_echec=True)
            return result
        elapsed = now() - sent_at
        if elapsed > power.WAKE_WAIT_S:
            WAKING.pop(m["id"], None)
            ON_SINCE.pop(m["id"], None)
            HAS_ANSWERED.pop(m["id"], None)
            _save_wakes()
            WAKE_FAILED[m["id"]] = failure = _wake_failure(m, is_on)
            log_event(
                "réveil de {} non abouti après {} s ({})".format(
                    m["nom"], round(elapsed), "allumée, Lutin ne répond pas" if is_on else "aucune réponse"
                )
            )
            return dict(result, detail=failure, reveil_echec=True)
        seen_for = now() - ON_SINCE.get(m["id"], now()) if is_on else 0
    if is_on and m["id"] in HAS_ANSWERED:
        detail = _t(
            "La machine est allumée et Lutin y avait répondu, mais il ne répond plus : il redémarre (démarrage de session, réseau pas encore prêt). Je continue d'attendre."
        )
        suite = ""
    elif is_on:
        detail = _t(
            "La machine est allumée (elle répond au réseau) ; Lutin n'y répond pas encore — il démarre, ou ne démarre pas tout seul. Réveil envoyé il y a {} s ; je laisse jusqu'à {} min."
        ).format(round(elapsed), power.WAKE_WAIT_S // 60)
        suite = (
            _t(
                "Si Lutin ne démarre pas après la connexion de la session : sur cette machine, Machines › Prêter cette machine › « Démarrer Lutin à l'ouverture de ma session » (et auto-connexion Windows)."
            )
            if seen_for > 90
            else ""
        )
    else:
        detail = _t(
            "Réveil envoyé il y a {} s : une machine met de 30 secondes à quelques minutes à démarrer. Je laisse jusqu'à {} min."
        ).format(round(elapsed), power.WAKE_WAIT_S // 60)
        suite = power.failure_reason(elapsed)
    return {"etat": "reveil_envoye", "detail": detail + (" " + suite if suite else ""), "modeles": []}


def _wake_failure(m, is_on):
    """Why the wake did not succeed (the text that stays displayed, with the "Wake" button, until the next attempt)."""
    minutes = power.WAKE_WAIT_S // 60
    if is_on:
        return _t(
            "Réveil non abouti : la machine est bien allumée, mais Lutin n'y répond pas après {} minutes. Vérifie que Lutin y démarre avec la session (sur cette machine : Machines › Prêter cette machine › « Démarrer Lutin à l'ouverture de ma session »), que la session s'ouvre toute seule (auto-connexion Windows) et que le pare-feu laisse passer le port de Lutin."
        ).format(minutes)
    return _t(
        "Réveil non abouti : aucune réponse après {} minutes. {} Si la machine est en fait allumée, son adresse IP a peut-être changé (réserve-lui une adresse fixe dans ta box)."
    ).format(minutes, power.failure_reason(power.WAKE_WAIT_S))


def wake(ident, envoyer=power.send_wake):
    """Send the wake packet to this machine (its MAC address is needed).

    The state becomes "wake sent", then follows the machine: node reachable, engine operational.
    """
    m = find(ident)
    if m is None:
        raise UnknownMachine(_t("Machine inconnue."))
    if not m.get("mac"):
        raise ValueError(
            _t(
                "Pour réveiller cette machine, renseigne son adresse MAC (la liste des cartes réseau : « ipconfig /all » sous Windows, « ip link » sous Linux)."
            )
        )
    host = urllib.parse.urlparse(m["adresse"]).hostname or ""
    sent = envoyer(m["mac"], host)
    with LOCK:
        WAKING[ident] = time.monotonic()
        for suivi in (PROBES, WAKE_FAILED, POWERED_ON, ON_SINCE, ANSWERED, HAS_ANSWERED):
            suivi.pop(ident, None)
        _save_wakes()
    log_event("réveil envoyé à {}".format(m["nom"]))
    return {
        "ok": True,
        "mac": m["mac"],
        "envois": len(sent or []),
        "cartes": power.local_addresses(),
        # The packet has gone out, but say what may prevent it from working.
        "avertissements": [a for a in [power.limited_send(), *wake_warnings(m)] if a][:4],
    }
