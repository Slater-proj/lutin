"""Detect when the model goes round in circles, and get it out.

Two very common loops with a small local model:
- within one turn, it makes the SAME tool call again (same tool, same arguments) hoping for another result: at the
  third identical call it no longer gets the result but the order to move on, and at the fifth the turn stops;
- from one turn to the next, it repeats its previous answer almost word for word (the same plan, the same request for
  confirmation): Lutin notices it, says so, and at the next request orders it to EXECUTE the current step instead of
  planning again."""

import json
import re
from collections import namedtuple

from . import recall
from . import tool_table
from .i18n import t as _t

# From the third identical call WITH THE SAME RESULT on, it is no longer executed.
CALL_THRESHOLD = 3
# At the fifth, the turn stops.
GIVE_UP_THRESHOLD = 5
# Share of common words above which two answers are "the same".
SIMILARITY_THRESHOLD = 0.8
# A shorter answer ("Yes.") does not count.
MIN_LENGTH = 60
# These tools are legitimately called again with the same arguments.
MAY_REPEAT = {"taches", "suivi", "memoriser"}
# Plan step 7: the same words in another order or case are the same search.
SEARCHES = {"chercher", "trouver", "rappeler", "web_chercher"}
# The same tool failing this many times in a row, whatever its arguments: the model is told to change its approach.
ERRORS_THRESHOLD = 3
# ... and at this many, the turn is brought to a conclusion.
ERRORS_GIVE_UP = 6


# The thresholds of a turn (RUNTIME-008), chosen by the setting `garde_boucles`: warn, then stop, for identical calls,
# the same tool failing, and searches in a row without reading or acting. « normal » is the behaviour of 1.x.
Thresholds = namedtuple("Thresholds", "call call_stop errors errors_stop searches searches_stop")
SENSITIVITY = {
    "strict": Thresholds(2, 4, 2, 4, 4, 7),
    "normal": Thresholds(CALL_THRESHOLD, GIVE_UP_THRESHOLD, ERRORS_THRESHOLD, ERRORS_GIVE_UP, 6, 10),
    "souple": Thresholds(4, 7, 4, 8, 9, 14),
}
# Results that say nothing changed: a refused, failed, interrupted or simulated write.
NO_CHANGE = ("Erreur", "Refusé", "Interrompu", "Essai", "[Essai")


def thresholds(word):
    """The thresholds of a sensitivity word; « normal » for anything else."""
    return SENSITIVITY.get(word, SENSITIVITY["normal"])


# Characters at the end of the text that are searched higher up.
REPEAT_WINDOW = 160
# The same ending already written this many times before: the text goes round in circles.
REPEATS_MAX = 4
# Below this, no judgement (a sentence repeated at the start of a reflection is not a loop).
REPEAT_MIN_LENGTH = 2500
# The text must GO ROUND IN CIRCLES at two checks in a row (400 characters apart) before it is stopped: a passing
# repetition in an analysis is not cut.
CONSECUTIVE_CHECKS = 2


# A short block written this many times in a row, without anything between: a loop, long before the length above.
BLOCK_REPEATS = 4
BLOCK_MIN, BLOCK_MAX = 40, 600
BLOCK_TOTAL = 700  # characters repeated in all: under that, it is too early to judge
BLOCK_WORDS = 6  # different words in it: the rows of a table or of a level of a game are not sentences


def repeated_block(text):
    """True when the text ends with the same sentences written `BLOCK_REPEATS` times one after the other."""
    end = text[-BLOCK_MIN:]
    before = text.rfind(end, 0, len(text) - 1)
    period = len(text) - len(end) - before
    if before < 0 or not BLOCK_MIN <= period <= BLOCK_MAX or len(text) < period * BLOCK_REPEATS:
        return False
    block = text[-period:]
    times = max(BLOCK_REPEATS, -(-BLOCK_TOTAL // period))
    return text.endswith(block * times) and len(useful_words(block)) >= BLOCK_WORDS


def repeated_text(texte):
    """True if the end of the text (reflection or answer) was already written several times word for word above.

    The model is stuck in a generation loop. This is not a defect of Lutin: small models, especially when reflecting,
    can start repeating the same sentence; they must be stopped, they do not get out alone."""
    text = re.sub(r"\s+", " ", texte or "").strip()
    if repeated_block(text):
        return True
    if len(text) < REPEAT_MIN_LENGTH:
        return False
    ending = text[-REPEAT_WINDOW:]
    return text[:-REPEAT_WINDOW].count(ending) >= REPEATS_MAX


def useful_words(text):
    """The words of the text that are longer than three characters (see recall.words)."""
    return {word for word in recall.words(text) if len(word) > 3}


def similarity(a, b):
    """Share of common words (Jaccard) between two texts, from 0 to 1."""
    words_a, words_b = useful_words(a), useful_words(b)
    if not words_a or not words_b:
        return 0.0
    return len(words_a & words_b) / len(words_a | words_b)


def fingerprint(nom, args):
    """What makes two calls "the same call".

    A search is judged on its words (accents, case, order and short words left aside): a small model that rephrases
    "Marly robots colour" into "colour of the robots, Marly" asks the same thing and gets the same results."""
    if nom in SEARCHES and isinstance(args, dict):
        words = sorted(set().union(*(useful_words(v) for v in args.values() if isinstance(v, str))) or [])
        others = {k: v for k, v in args.items() if not isinstance(v, str)}
        if words:
            return nom + " " + " ".join(words) + json.dumps(others, sort_keys=True, default=str)
    try:
        return nom + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return nom + repr(args)


class Guard:
    """Count, within a turn, the identical tool calls whose result is ALSO identical.

    Reading a file again after changing it, or running the tests again after a fix, is not going round in circles
    (the result changes). Only a call that gives exactly the same result teaches the model nothing more."""

    def __init__(self, seuils=None):
        self.seuils = seuils or thresholds("normal")
        # Searches in a row, without a read or an action between them.
        self.recherches = 0
        # Fingerprint of the call -> number of calls that gave the previous result again (+ 1).
        self.vus = {}
        # Fingerprint of the call -> fingerprint of the last result.
        self.dernier = {}
        # Tool -> how many of its calls in a row ended with an error.
        self.erreurs = {}
        # Calls that gave something new: a turn that learns nothing any more does not go on by itself.
        self.learnt = 0
        self.abandon = False
        # Why the turn is brought to an end: "same_call" or "errors".
        self.raison = ""

    def compter(self, nom, args):
        """The number of identical calls (same result) already made in this turn, this one included."""
        if nom in MAY_REPEAT:
            return 1
        return self.vus.get(fingerprint(nom, args), 0) + 1

    def refuser(self, nom, args):
        """An identical call that was refused (beyond the threshold) still counts: at the fifth, the turn stops."""
        key = fingerprint(nom, args)
        self.vus[key] = self.vus.get(key, 0) + 1
        if self.vus[key] >= self.seuils.call_stop:
            self.abandon, self.raison = True, self.raison or "same_call"

    def noter_recherche(self, nom, resultat):
        """Searches that follow one another without a read or an action: advice added from `searches`, the turn brought
        to a conclusion at `searches_stop`. Any other tool (but the notes) is progress and resets the count. Returns
        the result to give."""
        if nom not in SEARCHES:
            if nom not in MAY_REPEAT:
                self.recherches = 0
            return resultat
        self.recherches += 1
        if self.recherches >= self.seuils.searches_stop:
            self.abandon, self.raison = True, self.raison or "searches"
        if self.recherches < self.seuils.searches:
            return resultat
        return (
            str(resultat)
            + "\n\n"
            + _t(
                "Tu as fait {} recherches de suite sans rien lire ni faire : lis le résultat le plus prometteur, ou réponds avec ce que tu as déjà."
            ).format(self.recherches)
        )

    def noter_changement(self, nom, resultat):
        """After a call: a tool that changes files and did change them makes the next identical calls new ones
        (running the tests again after a fix is not going round in circles)."""
        tool = tool_table.TABLE.get(nom)
        if tool is None or tool.effect != tool_table.FILES or str(resultat).startswith(NO_CHANGE):
            return
        self.vus.clear()
        self.dernier.clear()

    def noter_erreur(self, nom, resultat):
        """The result of a call, with advice added when the same tool has failed ERRORS_THRESHOLD times in a row.

        Even with other arguments (a model that tries one wrong path after another, or an edit whose old text it
        never quotes right). A success resets the count. Returns the result to give."""
        if not str(resultat).startswith("Erreur"):
            self.erreurs.pop(nom, None)
            return resultat
        count = self.erreurs[nom] = self.erreurs.get(nom, 0) + 1
        if count >= self.seuils.errors_stop:
            self.abandon, self.raison = True, self.raison or "errors"
        if count < self.seuils.errors:
            return resultat
        return (
            str(resultat)
            + "\n\n"
            + _t(
                "L'outil « {} » vient d'échouer {} fois de suite. Ne réessaie pas de la même façon : relis l'erreur, vérifie avec un autre outil (lister, lire, chercher), change d'approche, ou dis à l'utilisateur ce qui te bloque."
            ).format(nom, count)
        )

    def noter_resultat(self, nom, args, resultat):
        """To call after the execution: a result identical to the previous one counts as a repetition, a different
        result resets the count to one."""
        if nom in MAY_REPEAT:
            return
        key = fingerprint(nom, args)
        signature = hash(str(resultat))
        if self.dernier.get(key) != signature and not str(resultat).startswith(NO_CHANGE):
            self.learnt += 1
        self.vus[key] = self.vus.get(key, 0) + 1 if self.dernier.get(key) == signature else 1
        self.dernier[key] = signature
        if self.vus[key] >= self.seuils.call_stop:
            self.abandon, self.raison = True, self.raison or "same_call"

    @staticmethod
    def message(n):
        """The text given to the model instead of the result of a call made `n` times."""
        return _t(
            "Tu as déjà fait exactement cet appel {} fois dans cette réponse : le résultat ne changera pas. Utilise ce que tu as déjà obtenu, essaie autre chose, ou réponds à l'utilisateur."
        ).format(n - 1)


def repeats_last_answer(conv):
    """Does the last answer of the model look almost word for word like the previous one?

    The same answer, not only the same subject."""
    answers = [
        message["content"]
        for message in conv.get("messages", [])
        if message.get("role") == "assistant"
        and len(re.sub(r"\s+", " ", message.get("content") or "").strip()) >= MIN_LENGTH
    ]
    if len(answers) < 2:
        return False
    return similarity(answers[-1], answers[-2]) >= SIMILARITY_THRESHOLD


INSTRUCTION = (
    "Tu viens de répéter ta réponse précédente. Ne refais pas le plan et ne redemande pas de confirmation : exécute l'étape en cours avec tes outils, "
    "ou dis précisément ce qui te bloque."
)


def instruction():
    """The translated instruction given to the model when it repeats itself."""
    return _t(INSTRUCTION)
