"""Approvals asked of the user: the diff they see, the pending request the agent waits on, and what the model reads
when an action did not happen."""

import difflib
import secrets
import threading
import time
from typing import ClassVar

from ..i18n import t as _t


DIFF_LIMIT = 12000


def difference(avant, apres, nom):
    """The diff shown to the user before they accept.

    When it is cut, a marker says so: the user must not agree, without knowing it, to what they cannot see.
    """
    full_diff = "".join(
        difflib.unified_diff(avant.splitlines(True), apres.splitlines(True), "avant/" + nom, "après/" + nom, n=2)
    )
    if len(full_diff) <= DIFF_LIMIT:
        return full_diff
    return full_diff[:DIFF_LIMIT] + _t(
        "\n[... différences coupées : {} caractères de plus ne sont pas affichés ; le fichier sera tout de même modifié en entier]"
    ).format(len(full_diff) - DIFF_LIMIT)


class PendingApproval:
    """A request for the user's approval: the agent stops until the answer (or 15 minutes)."""

    EN_COURS: ClassVar[dict] = {}

    def __init__(self, titre, detail, diff="", conv=""):
        self.id = secrets.token_hex(4)
        # conv: the conversation that is waiting (for the yellow dot in the list)
        self.titre, self.detail, self.diff, self.conv = titre, detail, diff, conv
        self.evenement = threading.Event()
        self.ok = None
        # "Accept and re-enable automatic approval": the user also accepts the risk of web content for the rest of the
        # request
        self.reactiver = False
        # "once", "chat" (the rest of this conversation) or "always" (a rule): see approval_rules
        self.retenir = "once"
        # The "approval" event sent to the page: a page reopened during the wait reads it again
        # (GET /conversations/{id}/approvals)
        self.carte = {}
        PendingApproval.EN_COURS[self.id] = self

    def attendre(self, timeout=900, stop=None):
        """Wait for the answer; stop as soon as `stop` (a threading.Event) is set. Return True if accepted."""
        deadline = time.time() + timeout
        while not self.evenement.is_set() and time.time() < deadline and not (stop and stop.is_set()):
            self.evenement.wait(0.5)
        PendingApproval.EN_COURS.pop(self.id, None)
        return bool(self.ok) and not (stop and stop.is_set())


def pending_for(conv):
    """The approval cards waiting for an answer in this conversation, oldest first (the page's "approval" events)."""
    return [
        dict(approval.carte)
        for approval in list(PendingApproval.EN_COURS.values())
        if approval.conv == conv and approval.carte and not approval.evenement.is_set()
    ]


def answer_pending(ident, ok, reactiver=False, retenir="once"):
    """Record the user's answer to a pending approval and wake up the agent that waits on it."""
    approval = PendingApproval.EN_COURS.get(ident)
    if not approval:
        raise ValueError(_t("Demande inconnue ou déjà traitée."))
    approval.ok = bool(ok)
    approval.reactiver = bool(ok and reactiver)
    approval.retenir = retenir if ok and retenir in ("chat", "always") else "once"
    approval.evenement.set()


def refusal(ctx, texte):
    """What the model reads when an action did not happen: a refusal or, in a dry run, the simulation (so it does not
    retry)."""
    if ctx.get("essai"):
        return _t(
            "Essai à blanc : « {} » n'a PAS été fait, rien n'existe ni n'a changé (simulation : l'utilisateur voit ce que tu proposes). N'écris jamais que c'est fait ou créé : dis « je ferais » ou « voici ce que je ferais ». Ne le refais pas : passe à la suite."
        ).format(ctx.get("essai_titre") or _t("cette action"))
    return texte
