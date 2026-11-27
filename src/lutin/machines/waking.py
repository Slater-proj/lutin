"""Waking a machine (Wake-on-LAN) and following it until Lutin answers there: the wakes in progress survive a restart
of this Lutin, a refused connection proves the machine is on, and a wake that does not succeed says why."""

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


HOST_ON = None  # remplaçable (tests) ; par défaut alimentation.hote_allume


def _save_wakes():
    """Les réveils en cours (heure réelle) sont notés sur disque : si CE Lutin redémarre pendant que l'autre machine démarre, la séquence reprend là où elle en était au lieu de tout oublier."""
    reste = {i: round(time.time() - (time.monotonic() - t)) for i, t in WAKING.items()}
    try:
        _write("reveils.json", reste)
    except OSError:
        pass


def _resume_wakes():
    """Une fois par processus : les réveils notés sur disque qui ne sont pas périmés redeviennent « en cours »."""
    if _WAKES_RESUMED["fait"]:
        return
    _WAKES_RESUMED["fait"] = True
    notes = _read("reveils.json", {})
    for ident, quand in notes.items() if isinstance(notes, dict) else []:
        try:
            age = time.time() - float(quand or 0)
        except (TypeError, ValueError):
            continue
        if -2 <= age < power.WAKE_WAIT_S and ident not in WAKING and RE_ID.match(str(ident)):
            WAKING[ident] = time.monotonic() - max(age, 0)


def _on_during_wake(m, maintenant=time.monotonic):
    """Pendant un réveil seulement : le système de la machine répond-il (même si Lutin n'y répond pas encore ni son pare-feu) ? Preuves indépendantes de Lutin : voir alimentation.hote_allume.
    Windows jette les connexions que son pare-feu refuse au lieu de dire « refusé » : sans cela, une machine allumée restait « réveil envoyé » indéfiniment."""
    if m["id"] not in WAKING:
        return False
    with LOCK:
        gardee = POWERED_ON.get(m["id"])
        if gardee and maintenant() - gardee[0] < ON_CHECK_S:
            return gardee[1]
    hote = urllib.parse.urlparse(m["adresse"]).hostname or ""
    try:
        port = urllib.parse.urlparse(m["adresse"]).port or 0
    except ValueError:
        port = 0
    try:
        verdict = bool(hote) and bool((HOST_ON or power.host_is_up)(hote, m.get("mac", ""), port))
    except Exception:  # noqa: BLE001  (un constat de plus : jamais une page cassée)
        verdict = False
    with LOCK:
        POWERED_ON[m["id"]] = (maintenant(), verdict)
        if verdict:
            ON_SINCE.setdefault(m["id"], maintenant())
    return verdict


def _host_on(erreur):
    """Une connexion REFUSÉE prouve que la machine est allumée (son système répond) alors que Lutin n'y tourne pas : une absence de réponse, elle, veut dire éteinte ou hors réseau."""
    cause = getattr(erreur, "reason", erreur)
    return isinstance(cause, ConnectionRefusedError) or getattr(cause, "errno", None) in (111, 10061)


def _with_wake(m, r, maintenant=time.monotonic, allumee=False):
    """Un réveil a été envoyé et la machine ne répond pas encore : état « réveil envoyé » avec ce qu'on sait (le système répond-il ?). Dès qu'elle répond, la marque du réveil est effacée.
    Au bout de ATTENTE_REVEIL_S (cinq minutes) sans réponse de Lutin, le réveil est déclaré non abouti : l'état revient à « pas démarrée », avec la RAISON la plus probable (machine éteinte, ou allumée sans Lutin), jusqu'au prochain réveil."""
    with LOCK:
        envoye = WAKING.get(m["id"])
        if r["etat"] != "injoignable":
            WAKE_FAILED.pop(m["id"], None)
            if envoye is not None:
                HAS_ANSWERED[m["id"]] = True
                debut = ANSWERED.setdefault(m["id"], maintenant())
                if maintenant() - debut < STABLE_ANSWER_S:
                    return r  # Lutin répond, mais depuis trop peu pour dire que le réveil est fini : s'il disparaît de nouveau (il redémarre), la séquence continue
                log_event("{} répond depuis {} s : réveil terminé".format(m["nom"], round(maintenant() - debut)))
            for suivi in (WAKING, POWERED_ON, ON_SINCE, ANSWERED, HAS_ANSWERED):
                suivi.pop(m["id"], None)
            _save_wakes()
            return r
        ANSWERED.pop(m["id"], None)  # elle ne répond plus : le compte de stabilité repart de zéro
        if envoye is None:
            if m["id"] in WAKE_FAILED:
                return dict(r, detail=WAKE_FAILED[m["id"]], reveil_echec=True)
            return r
        depuis = maintenant() - envoye
        if depuis > power.WAKE_WAIT_S:
            WAKING.pop(m["id"], None)
            ON_SINCE.pop(m["id"], None)
            HAS_ANSWERED.pop(m["id"], None)
            _save_wakes()
            WAKE_FAILED[m["id"]] = echec = _wake_failure(m, allumee)
            log_event(
                "réveil de {} non abouti après {} s ({})".format(
                    m["nom"], round(depuis), "allumée, Lutin ne répond pas" if allumee else "aucune réponse"
                )
            )
            return dict(r, detail=echec, reveil_echec=True)
        vue_depuis = maintenant() - ON_SINCE.get(m["id"], maintenant()) if allumee else 0
    if allumee and m["id"] in HAS_ANSWERED:
        detail = _t(
            "La machine est allumée et Lutin y avait répondu, mais il ne répond plus : il redémarre (démarrage de session, réseau pas encore prêt). Je continue d'attendre."
        )
        suite = ""
    elif allumee:
        detail = _t(
            "La machine est allumée (elle répond au réseau) ; Lutin n'y répond pas encore — il démarre, ou ne démarre pas tout seul. Réveil envoyé il y a {} s ; je laisse jusqu'à {} min."
        ).format(round(depuis), power.WAKE_WAIT_S // 60)
        suite = (
            _t(
                "Si Lutin ne démarre pas après la connexion de la session : sur cette machine, onglet Machines > « Démarrer Lutin à l'ouverture de ma session » (et auto-connexion Windows)."
            )
            if vue_depuis > 90
            else ""
        )
    else:
        detail = _t(
            "Réveil envoyé il y a {} s : une machine met de 30 secondes à quelques minutes à démarrer. Je laisse jusqu'à {} min."
        ).format(round(depuis), power.WAKE_WAIT_S // 60)
        suite = power.failure_reason(depuis)
    return {"etat": "reveil_envoye", "detail": detail + (" " + suite if suite else ""), "modeles": []}


def _wake_failure(m, allumee):
    """Pourquoi le réveil n'a pas abouti (le texte qui reste affiché, avec le bouton « Réveiller », jusqu'au prochain essai)."""
    minutes = power.WAKE_WAIT_S // 60
    if allumee:
        return _t(
            "Réveil non abouti : la machine est bien allumée, mais Lutin n'y répond pas après {} minutes. Vérifie que Lutin y démarre avec la session (sur cette machine : onglet Machines > « Démarrer Lutin à l'ouverture de ma session »), que la session s'ouvre toute seule (auto-connexion Windows) et que le pare-feu laisse passer le port de Lutin."
        ).format(minutes)
    return _t(
        "Réveil non abouti : aucune réponse après {} minutes. {} Si la machine est en fait allumée, son adresse IP a peut-être changé (réserve-lui une adresse fixe dans ta box)."
    ).format(minutes, power.failure_reason(power.WAKE_WAIT_S))


def wake(ident, envoyer=power.send_wake):
    """Envoie le paquet de réveil à cette machine (il faut son adresse MAC). L'état passe à « réveil envoyé » puis suit la machine : nœud joignable, moteur opérationnel."""
    m = find(ident)
    if m is None:
        raise UnknownMachine(_t("Machine inconnue."))
    if not m.get("mac"):
        raise ValueError(
            _t(
                "Pour réveiller cette machine, renseigne son adresse MAC (la liste des cartes réseau : « ipconfig /all » sous Windows, « ip link » sous Linux)."
            )
        )
    hote = urllib.parse.urlparse(m["adresse"]).hostname or ""
    envoyes = envoyer(m["mac"], hote)
    with LOCK:
        WAKING[ident] = time.monotonic()
        for suivi in (PROBES, WAKE_FAILED, POWERED_ON, ON_SINCE, ANSWERED, HAS_ANSWERED):
            suivi.pop(ident, None)
        _save_wakes()
    log_event("réveil envoyé à {}".format(m["nom"]))
    return {
        "ok": True,
        "mac": m["mac"],
        "envois": len(envoyes or []),
        "cartes": power.local_addresses(),
        "avertissements": [a for a in [power.limited_send()] + wake_warnings(m) if a][:4],
    }  # le paquet est parti, mais on dit ce qui risque de l'empêcher de marcher
