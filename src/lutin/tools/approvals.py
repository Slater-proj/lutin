"""Approvals asked of the user: the diff they see, the pending request the agent waits on, and what the model reads
when an action did not happen."""

import difflib
import secrets
import threading
import time

from ..i18n import t as _t


DIFF_LIMIT = 12000


def difference(avant, apres, nom):
    """Les différences montrées à l'utilisateur avant qu'il accepte : si elles sont coupées, un marqueur le dit (il ne donne pas son accord à ce qu'il ne voit pas sans le savoir)."""
    complet = "".join(
        difflib.unified_diff(avant.splitlines(True), apres.splitlines(True), "avant/" + nom, "après/" + nom, n=2)
    )
    if len(complet) <= DIFF_LIMIT:
        return complet
    return complet[:DIFF_LIMIT] + _t(
        "\n[... différences coupées : {} caractères de plus ne sont pas affichés ; le fichier sera tout de même modifié en entier]"
    ).format(len(complet) - DIFF_LIMIT)


class PendingApproval:
    """Une demande d'accord à l'utilisateur : l'agent s'arrête jusqu'à la réponse (ou 15 minutes)."""

    EN_COURS = {}

    def __init__(self, titre, detail, diff="", conv=""):
        self.id = secrets.token_hex(4)
        self.titre, self.detail, self.diff, self.conv = (
            titre,
            detail,
            diff,
            conv,
        )  # conv : la conversation qui attend (pour le point jaune de la liste)
        self.evenement = threading.Event()
        self.ok = None
        self.reactiver = False  # « Accepter et réactiver l'accord automatique » : l'utilisateur accepte aussi le risque du contenu web pour la suite de la demande
        self.retenir = "once"  # « once », « chat » (le reste de cette conversation) ou « always » (une règle) : voir approval_rules
        self.carte = {}  # l'évènement « approbation » envoyé à la page : une page rouverte pendant l'attente le relit (GET /conversations/{id}/approvals)
        PendingApproval.EN_COURS[self.id] = self

    def attendre(self, delai=900, stop=None):
        """Attend la réponse ; s'arrête dès que stop (un threading.Event) est déclenché. Renvoie True si accepté."""
        fin = time.time() + delai
        while not self.evenement.is_set() and time.time() < fin and not (stop and stop.is_set()):
            self.evenement.wait(0.5)
        PendingApproval.EN_COURS.pop(self.id, None)
        return bool(self.ok) and not (stop and stop.is_set())


def pending_for(conv):
    """Les cartes d'accord qui attendent une réponse dans cette conversation, les plus anciennes d'abord (évènements « approbation » de la page)."""
    return [
        dict(a.carte)
        for a in list(PendingApproval.EN_COURS.values())
        if a.conv == conv and a.carte and not a.evenement.is_set()
    ]


def answer_pending(ident, ok, reactiver=False, retenir="once"):
    a = PendingApproval.EN_COURS.get(ident)
    if not a:
        raise ValueError("Demande inconnue ou déjà traitée.")
    a.ok = bool(ok)
    a.reactiver = bool(ok and reactiver)
    a.retenir = retenir if ok and retenir in ("chat", "always") else "once"
    a.evenement.set()


def refusal(ctx, texte):
    """Ce que le modèle lit quand une action n'a pas eu lieu : un refus, ou — en essai à blanc — la simulation (pour qu'il ne réessaie pas)."""
    if ctx.get("essai"):
        return _t(
            "Essai à blanc : « {} » n'a PAS été fait, rien n'existe ni n'a changé (simulation : l'utilisateur voit ce que tu proposes). N'écris jamais que c'est fait ou créé : dis « je ferais » ou « voici ce que je ferais ». Ne le refais pas : passe à la suite."
        ).format(ctx.get("essai_titre") or _t("cette action"))
    return texte
