"""The rounds after a model says that it is done: Lutin looks at the work, says what it saw, and the model goes on.

This is how a careful developer works: write, try, look at what happens, correct, again until it holds. A small or a large
local model stops at « write »; the difference between a sketch and a result is made here, whatever the project.

- A page is opened and played by Lutin itself (`tools/page_check.py`). One that does not work goes back, `REPAIRS` times at
  most, with the facts (the error and its line, the key that does nothing). A creation that works goes back once, to be
  compared with what was asked; the person can already use it meanwhile. If that last work breaks it, or is stopped half
  way, the version that worked is put back.
- Any other code is the model's to try (`tools/work_check.py`): a file that does not parse, a command that failed, code
  written after the last command goes back to it. The commands stay its own calls, with the person's approval.
- Its own list of tasks, still open, sends it on.

The same remark is never made twice unless something was done in between, so an honest « I could not try it » is kept.
What was said stays in the request at its place until the answer: a repair takes several steps, and the model must still
read what is wrong at the third one."""

from .. import images, observatory
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from ..tools import page_check, work_check
from .context import ADDED

REPAIRS = 4  # times a page that does not work is given back before the answer is kept
# The answer given before a remark is not shown: without this, « checked, it works » would be all that the person reads.
UNSEEN = "\n(La personne n'a pas vu ta réponse précédente et ne verra pas ce message : ta dernière réponse doit se suffire à elle-même.)"
SAME_REMARK = 2
WORK_ROUNDS = 10  # times the rest of the work is given back in one turn, each after something was done


class ClosingRounds:
    def __init__(self, conv, r, emit, ctx):
        self.conv, self.r, self.emit, self.ctx = conv, r, emit, ctx
        self.repairs, self.improved = 0, False
        self.remarks = {}  # what was already said, and how many times: twice the same is enough
        self.rounds, self.told_at = 0, {}  # remark -> what had been done when it was made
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
                        "content": text + UNSEEN,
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
        # A page that was there before is given back twice at most: what is wrong may not come from this work.
        most = REPAIRS // 2 if page_check.were_there(broken, self.ctx) else REPAIRS
        if broken and self.repairs < most and not last_round:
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
        if self._work_goes_on(answer, caps, last_round):
            return True
        if not self._worth_improving(look, last_round):
            return False
        self.improved = True
        self._say(answer, page_check.improvement(look), caps, look.get("picture"))
        observatory.record("relance", self.conv["id"], motif="page à embellir", modele=self.r["modele"])
        self.emit(
            {
                "type": "info",
                "texte": _t(
                    "J'ai essayé la page « {} » : elle marche, tu peux déjà l'ouvrir. Je demande au modèle de la comparer à ta demande et de la finir."
                ).format(look["page"]),
                "quiet": _t("La page marche : je la fais finir…"),
            }
        )
        return True

    def _work_goes_on(self, answer, caps, last_round):
        """The work that is not a page: its syntax, its last command, the code nobody ran, the tasks left."""
        if last_round or self.rounds >= WORK_ROUNDS or self.ctx.get("etape_plan"):
            return False
        done = work_check.progress(self.ctx)
        can_run = "executer" in (self.ctx.get("outils_autorises") or ())
        for kind, text in (
            ("work", work_check.last_look(self.ctx, can_run)),
            ("tasks", work_check.tasks_left(self.conv, self.ctx)),
        ):
            if not text or self.told_at.get(kind, -1) >= done or not self._new(text):
                continue
            self.rounds += 1
            self.told_at[kind] = done
            self._say(answer, text, caps)
            observatory.record("relance", self.conv["id"], motif="travail pas fini", modele=self.r["modele"])
            line = work_check.said_to_the_person(kind)
            self.emit({"type": "info", "texte": line, "quiet": line})
            return True
        return False

    def _new(self, remark):
        """False when this very remark was already made twice: a model that cannot do it is not asked for ever."""
        self.remarks[remark] = self.remarks.get(remark, 0) + 1
        return self.remarks[remark] <= SAME_REMARK

    def interrupted(self):
        """The person stopped the turn: a page that worked is not left half changed."""
        touched = [page for page in self.ctx.get(page_check.PAGES) or () if page.is_file()]
        if any(page_check.problems(page, finished=True) for page in touched):
            page_check.put_back(self.ctx)

    def _worth_improving(self, look, last_round):
        return bool(look.get("facts") and self.ctx.get(page_check.CREATION) and not self.improved and not last_round)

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
