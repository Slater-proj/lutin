"""The rounds after a model says that its page is ready: Lutin looks at it, says what it saw, and the model goes on.

A page that does not work goes back to the model, `REPAIRS` times at most, with the facts (the error and its line, the key
that does nothing). A creation that works goes back once, to be compared with what was asked: that is where a plain game
becomes a good one. If that last work breaks it, the version that worked is put back.

What was said stays in the request at its place until the answer: a repair takes several steps, and the model must still
read what is wrong at the third one."""

import time

from .. import images, observatory
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from ..tools import page_check
from .context import ADDED

REPAIRS = 4  # times a page that does not work is given back before the answer is kept
# Seconds since the request after which a page that works is kept as it is: a slow model would write for an hour more.
IMPROVE_WITHIN = 15 * 60


class PageRounds:
    def __init__(self, conv, r, emit, ctx):
        self.conv, self.r, self.emit, self.ctx = conv, r, emit, ctx
        self.repairs, self.improved, self.start = 0, False, time.monotonic()
        self.said = []  # (how many messages the conversation held then, the pair of messages)

    def add_to(self, messages):
        """What was said about the page, at its place among the messages of a step (they end like the conversation)."""
        for at, pair in reversed(self.said):
            place = max(0, len(messages) - max(0, len(self.conv["messages"]) - at))
            messages[place:place] = [dict(one) for one in pair]
        return messages

    def _say(self, answer, text, caps, picture=""):
        sees = picture and caps is not None and "vision" in caps
        self.said.append(
            (
                len(self.conv["messages"]),
                [
                    {"role": "assistant", "content": answer or _t("(réponse vide)"), ADDED: True},
                    {
                        "role": "user",
                        "content": text,
                        ADDED: True,
                        **({"images": [picture], images.CURRENT: True} if sees else {}),
                    },
                ],
            )
        )

    def goes_on(self, answer, caps, last_round):
        """After an answer without any call: True when the model has something to do before this answer is kept."""
        if self.r.get("_mission"):
            return False
        broken = page_check.last_look(self.ctx)
        look = self.ctx.pop(page_check.LOOK, None) or {}
        if broken and self.repairs < REPAIRS and not last_round:
            self.repairs += 1
            self._say(answer, page_check.reminder(broken, look), caps, look.get("picture"))
            observatory.record("relance", self.conv["id"], motif="page qui ne marche pas", modele=self.r["modele"])
            self.emit(
                {
                    "type": "info",
                    "texte": _t(
                        "J'ai vérifié la page « {} » : elle ne marche pas encore. Je demande au modèle de la corriger."
                    ).format(broken[0][0]),
                    "quiet": _t("La page ne marche pas encore : je la fais corriger…"),
                }
            )
            return True
        if broken:
            self._keep_the_best(broken)
            return False
        if not self._worth_improving(look, last_round):
            return False
        self.improved = True
        self._say(answer, page_check.improvement(look), caps, look.get("picture"))
        observatory.record("relance", self.conv["id"], motif="page à embellir", modele=self.r["modele"])
        self.emit(
            {
                "type": "info",
                "texte": _t(
                    "J'ai essayé la page « {} » : elle marche. Je demande au modèle de la comparer à ta demande et de la finir."
                ).format(look["page"]),
                "quiet": _t("La page marche : je la fais finir…"),
            }
        )
        return True

    def _worth_improving(self, look, last_round):
        return bool(
            look.get("facts")
            and self.ctx.get(page_check.CREATION)
            and not self.improved
            and not last_round
            and time.monotonic() - self.start < IMPROVE_WITHIN
        )

    def _keep_the_best(self, broken):
        name, problem = broken[0][0], broken[0][1][0]
        if page_check.put_back(self.ctx):
            _m.log_event(
                f"La page {name} ne marchait plus après sa dernière retouche : la version qui marchait est remise."
            )
            text = _t(
                "La dernière retouche de la page « {} » l'avait cassée : j'ai remis la version qui marchait."
            ).format(name)
        else:
            # The person is not left to find it: what is still wrong is said under the answer.
            text = _t("La page « {} » a encore un problème : {}").format(name, problem)
        self.emit({"type": "info", "texte": text})
