"""Actions on another machine that it must have allowed: shut it down (or cancel), ask it for a right, update its Lutin."""

import json
import time
import urllib.error

from ..i18n import t as _t
from . import client
from .node import REQUESTABLE_RIGHTS
from .probing import forget_machine
from .registry import find
from .state import (
    LOCK,
    PROBES,
    REMOTE_UPDATE,
    SHUTDOWN,
    MachineError,
    MachineRefused,
    MachineUnreachable,
    UnknownMachine,
    log_event,
)


def shut_down(ident, annuler=False, ouvrir=None):
    """Demande à cette machine de s'éteindre (dans 30 s, annulable) ou annule la demande. Action EXPLICITE : la machine doit l'avoir autorisée, sinon elle refuse."""
    m = find(ident)
    if m is None:
        raise UnknownMachine(_t("Machine inconnue."))
    try:
        rep = client._json(m, "/api/noeud/eteindre", {"annuler": bool(annuler)}, delai=8, ouvrir=ouvrir)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise MachineRefused(
                _t(
                    "Cette machine n'accepte pas d'être éteinte à distance : son propriétaire doit cocher « Autoriser les machines appairées à l'éteindre » dans l'onglet Machines."
                )
            ) from None
        raise MachineError(_t("Cette machine a répondu une erreur ({}).").format(e.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None
    log_event("{} demandée à {}".format("annulation de l'extinction" if annuler else "extinction", m["nom"]))
    with LOCK:
        if annuler:
            SHUTDOWN.pop(ident, None)
        else:
            SHUTDOWN[ident] = time.monotonic()
            forget_machine(ident)  # elle va s'éteindre : on ne propose déjà plus ses modèles ni ses conversations
    PROBES.pop(ident, None)
    return rep


def request_right(ident, droit, ouvrir=None):
    """Demande à l'autre machine de t'accorder un droit (conversations, mise à jour, extinction) : son propriétaire répond sur elle. Rien n'est accordé d'office."""
    m = find(ident)
    if m is None:
        raise UnknownMachine(_t("Machine inconnue."))
    if droit not in REQUESTABLE_RIGHTS:
        raise ValueError(_t("Droit inconnu."))
    try:
        client._json(m, "/api/noeud/demande", {"droit": droit}, delai=8, ouvrir=ouvrir)
    except urllib.error.HTTPError as e:
        if e.code in (401, 404, 405):
            raise MachineRefused(
                _t(
                    "Cette machine ne reconnaît pas la demande : soit son autorisation a été retirée, soit sa version de Lutin est trop ancienne. Mets-la à jour une première fois sur elle-même (relance l'installeur ou la commande « lutin update »)."
                )
            ) from None
        raise MachineError(_t("Cette machine a répondu une erreur ({}).").format(e.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None
    PROBES.pop(ident, None)
    log_event("autorisation « {} » demandée à {}".format(droit, m["nom"]))
    return {"ok": True}


def update_remote(ident, ouvrir=None):
    """Demande à la machine distante de mettre Lutin à jour (elle doit l'avoir autorisé) ; elle redémarre ensuite toute seule si Lutin y tourne sous supervision. Le suivi se lit dans son étape « maj »."""
    m = find(ident)
    if m is None:
        raise UnknownMachine(_t("Machine inconnue."))
    ancienne = (PROBES.get(ident) or (0, {}, ""))[1].get("version", "")
    try:
        client._json(m, "/api/noeud/maj", {}, delai=15, ouvrir=ouvrir)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise MachineRefused(
                _t(
                    "Cette machine n'accepte pas d'être mise à jour à distance : son propriétaire doit cocher « Autoriser les machines appairées à mettre Lutin à jour » dans l'onglet Machines."
                )
            ) from None
        try:
            detail = json.loads(e.read().decode("utf-8", "replace")).get("erreur", "")
        except (ValueError, OSError, AttributeError):
            detail = ""
        raise MachineError(detail or _t("Cette machine a répondu une erreur ({}).").format(e.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None
    with LOCK:
        REMOTE_UPDATE[ident] = (time.monotonic(), ancienne)
    PROBES.pop(ident, None)
    log_event("mise à jour demandée à {}".format(m["nom"]))
    return {"ok": True}
