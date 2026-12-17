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


def shut_down(ident, annuler=False, opener=None):
    """Ask this machine to shut down (in 30 s, cancellable) or cancel the request.

    EXPLICIT action: the machine must have allowed it, otherwise it refuses.
    """
    machine = find(ident)
    if machine is None:
        raise UnknownMachine(_t("Machine inconnue."))
    try:
        reply = client._json(machine, "/api/noeud/eteindre", {"annuler": bool(annuler)}, timeout=8, opener=opener)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 403:
            raise MachineRefused(
                _t(
                    "Cette machine n'accepte pas d'être éteinte à distance : son propriétaire doit cocher « Autoriser les machines appairées à l'éteindre » dans l'Modèles › Autres machines."
                )
            ) from None
        raise MachineError(_t("Cette machine a répondu une erreur ({}).").format(error.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None
    log_event("{} demandée à {}".format("annulation de l'extinction" if annuler else "extinction", machine["nom"]))
    with LOCK:
        if annuler:
            SHUTDOWN.pop(ident, None)
        else:
            SHUTDOWN[ident] = time.monotonic()
            # It is going to shut down: stop offering its models and conversations already.
            forget_machine(ident)
    PROBES.pop(ident, None)
    return reply


def request_right(ident, droit, opener=None):
    """Ask the other machine to grant a right (conversations, update, shutdown): its owner answers on it.

    Nothing is granted automatically.
    """
    machine = find(ident)
    if machine is None:
        raise UnknownMachine(_t("Machine inconnue."))
    if droit not in REQUESTABLE_RIGHTS:
        raise ValueError(_t("Droit inconnu."))
    try:
        client._json(machine, "/api/noeud/demande", {"droit": droit}, timeout=8, opener=opener)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code in (401, 404, 405):
            raise MachineRefused(
                _t(
                    "Cette machine ne reconnaît pas la demande : soit son autorisation a été retirée, soit sa version de Lutin est trop ancienne. Mets-la à jour une première fois sur elle-même (relance l'installeur ou la commande « lutin update »)."
                )
            ) from None
        raise MachineError(_t("Cette machine a répondu une erreur ({}).").format(error.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None
    PROBES.pop(ident, None)
    log_event("autorisation « {} » demandée à {}".format(droit, machine["nom"]))
    return {"ok": True}


def update_remote(ident, opener=None):
    """Ask the remote machine to update Lutin (it must have allowed it).

    It then restarts by itself if Lutin runs there under supervision. The follow-up is read in its "maj" step.
    """
    machine = find(ident)
    if machine is None:
        raise UnknownMachine(_t("Machine inconnue."))
    previous_version = (PROBES.get(ident) or (0, {}, ""))[1].get("version", "")
    try:
        client._json(machine, "/api/noeud/maj", {}, timeout=15, opener=opener)
    except urllib.error.HTTPError as error:
        if error.code == 403:
            raise MachineRefused(
                _t(
                    "Cette machine n'accepte pas d'être mise à jour à distance : son propriétaire doit cocher « Autoriser les machines appairées à mettre Lutin à jour » dans l'Modèles › Autres machines."
                )
            ) from None
        try:
            detail = json.loads(error.read().decode("utf-8", "replace")).get("erreur", "")
        except (ValueError, OSError, AttributeError):
            detail = ""
        finally:
            error.close()
        raise MachineError(detail or _t("Cette machine a répondu une erreur ({}).").format(error.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None
    with LOCK:
        REMOTE_UPDATE[ident] = (time.monotonic(), previous_version)
    PROBES.pop(ident, None)
    log_event("mise à jour demandée à {}".format(machine["nom"]))
    return {"ok": True}
