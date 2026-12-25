"""The passages of a text that answer a question, taken word for word.

A search used to give the model the first 700 characters of a page: often a date, a caption and an introduction. What
answers the question is further down. `best` cuts the text into pieces of a few sentences, scores each one on the words
of the question (rare words count more) and returns the best ones in the order of the text, up to a limit. Nothing is
rewritten, so what is shown beside an answer is really what the page says. Pure functions: no model, no network.
"""

import math
import re
import unicodedata

PIECE = 420  # characters of one piece: two or three sentences
GAP = " […] "  # between two pieces that do not follow each other
STEM = 6  # the letters compared: « installation » finds « installer »
RE_WORD = re.compile(r"[^\W_]+", re.UNICODE)
RE_SENTENCE = re.compile(r"(?<=[.!?…])\s+(?=[^\W\d_a-zà-ÿ]|[\"«“\d])")
# The words that say nothing of the subject, in the two languages of the interface.
EMPTY = frozenset(
    [
        "les",
        "des",
        "une",
        "que",
        "qui",
        "quoi",
        "dont",
        "est",
        "sont",
        "ete",
        "etre",
        "avec",
        "dans",
        "pour",
        "par",
        "sur",
        "sous",
        "plus",
        "moins",
        "pas",
        "aux",
        "ces",
        "cet",
        "cette",
        "son",
        "ses",
        "leur",
        "leurs",
        "nous",
        "vous",
        "ils",
        "elles",
        "comment",
        "pourquoi",
        "quand",
        "quel",
        "quelle",
        "quels",
        "quelles",
        "the",
        "and",
        "for",
        "are",
        "was",
        "were",
        "with",
        "from",
        "this",
        "that",
        "these",
        "those",
        "what",
        "which",
        "when",
        "where",
        "how",
        "why",
        "who",
        "has",
        "have",
        "had",
        "its",
        "into",
        "over",
        "under",
        "not",
        "but",
        "you",
        "your",
        "our",
        "their",
        "can",
        "will",
    ]
)


def fold(text):
    """Lower case, without accents: the form the words are compared in."""
    return "".join(c for c in unicodedata.normalize("NFD", str(text).lower()) if not unicodedata.combining(c))


def terms(text):
    """The words of a question that say what it is about: their first letters, and the numbers whole."""
    found = []
    for word in RE_WORD.findall(fold(text)):
        if word.isdigit() or (len(word) > 2 and word not in EMPTY):
            found.append(word if word.isdigit() else word[:STEM])
    return list(dict.fromkeys(found))


def pieces(text):
    """The text in pieces of about PIECE characters: whole paragraphs, the long ones cut between two sentences."""
    out = []
    for line in str(text).splitlines():
        line = " ".join(line.split())
        if len(line) < 40:  # a menu, a button, a caption
            continue
        current = ""
        for sentence in RE_SENTENCE.split(line):
            while len(sentence) > 2 * PIECE:  # a list without a full stop
                cut = sentence.rfind(" ", 0, PIECE) if " " in sentence[:PIECE] else PIECE
                out.append((current + " " + sentence[:cut]).strip())
                current, sentence = "", sentence[max(cut, 1) :].strip()
            if current and len(current) + len(sentence) > PIECE:
                out.append(current)
                current = sentence
            else:
                current = (current + " " + sentence).strip()
        if current:
            out.append(current)
    return out


def ranked(cut, question):
    """The places of the pieces that hold a word of the question, the best first."""
    wanted = terms(question)
    if not wanted or not cut:
        return []
    words = [[w if w.isdigit() else w[:STEM] for w in RE_WORD.findall(fold(p))] for p in cut]
    holding = {t: sum(1 for w in words if t in w) for t in wanted}
    average = sum(len(w) for w in words) / len(words) or 1
    scored = []
    for place, found in enumerate(words):
        score = 0.0
        for term in wanted:
            count = found.count(term)
            if count:  # BM25, its usual constants
                rare = math.log(1 + (len(cut) - holding[term] + 0.5) / (holding[term] + 0.5))
                score += rare * count * 2.2 / (count + 1.2 * (0.25 + 0.75 * len(found) / average))
        if score:
            scored.append((-score, place))
    return [place for _, place in sorted(scored)]


def best(text, question, limit):
    """The passages of `text` that hold the words of `question`, in the order of the text, `limit` characters at most.
    The start of the text when no word is found, or without a question."""
    cut = pieces(text)
    chosen, total = [], 0
    for place in ranked(cut, question):
        size = len(cut[place]) + len(GAP)
        if total + size > limit and chosen:
            continue
        chosen.append(place)
        total += size
    if not chosen:
        return " ".join(cut)[:limit].strip()
    out, before = "", None
    for place in sorted(chosen):
        out += ("" if before is None else " " if place == before + 1 else GAP) + cut[place]
        before = place
    return out[:limit].strip()
