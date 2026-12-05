"""Approvals asked of the user: the diff they see, the pending request the agent waits on, and what the model reads
when an action did not happen."""

import difflib
import secrets
import threading
import time
from typing import ClassVar

from .. import failures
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

    PENDING: ClassVar[dict] = {}

    def __init__(self, title, detail, diff="", conv=""):
        self.id = secrets.token_hex(4)
        # conv: the conversation that is waiting (for the yellow dot in the list)
        self.title, self.detail, self.diff, self.conv = title, detail, diff, conv
        self.event = threading.Event()
        self.ok = None
        # "Accept and re-enable automatic approval": the user also accepts the risk of web content for the rest of the
        # request
        self.reenable = False
        # "once", "chat" (the rest of this conversation) or "always" (a rule): see approval_rules
        self.remember = "once"
        # The "approval" event sent to the page: a page reopened during the wait reads it again
        # (GET /conversations/{id}/approvals)
        self.card = {}
        PendingApproval.PENDING[self.id] = self

    def wait(self, timeout=900, stop=None):
        """Wait for the answer; stop as soon as `stop` (a threading.Event) is set. Return True if accepted."""
        deadline = time.time() + timeout
        while not self.event.is_set() and time.time() < deadline and not (stop and stop.is_set()):
            self.event.wait(0.5)
        PendingApproval.PENDING.pop(self.id, None)
        return bool(self.ok) and not (stop and stop.is_set())


def pending_for(conv):
    """The approval cards waiting for an answer in this conversation, oldest first (the page's "approval" events)."""
    return [
        dict(approval.card)
        for approval in list(PendingApproval.PENDING.values())
        if approval.conv == conv and approval.card and not approval.event.is_set()
    ]


def answer_pending(ident, ok, reenable=False, remember="once"):
    """Record the user's answer to a pending approval and wake up the agent that waits on it."""
    approval = PendingApproval.PENDING.get(ident)
    if not approval:
        raise ValueError(_t("Demande inconnue ou déjà traitée."))
    approval.ok = bool(ok)
    approval.reenable = bool(ok and reenable)
    approval.remember = remember if ok and remember in ("chat", "always") else "once"
    approval.event.set()


def refusal(ctx, texte, category=failures.PERMISSION):
    """What the model reads when an action did not happen: a refusal or, in a dry run, the simulation (so it does not
    retry).

    A refusal marks the call's failure category in `ctx` (`failure_category`: `permission` when the person said no,
    `security` for a rule that denies), read by the agent loop for the event of the result (RUNTIME-011). A dry run is
    not a failure."""
    if ctx.get("essai"):
        return _t(
            "Essai à blanc : « {} » n'a PAS été fait, rien n'existe ni n'a changé (simulation : l'utilisateur voit ce que tu proposes). N'écris jamais que c'est fait ou créé : dis « je ferais » ou « voici ce que je ferais ». Ne le refais pas : passe à la suite."
        ).format(ctx.get("essai_titre") or _t("cette action"))
    ctx["failure_category"] = category
    return texte
