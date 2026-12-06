"""Duplicates and contradictions among the memories, found by rules and never merged (MEMORY-006, ADR 0023).

No model is called. A *finding* is a proposal for the person to read, not an action: nothing is merged, forgotten or
rewritten here. What the person decides afterwards is an ordinary versioned change (`memory_store.forget`, `change`,
`restore`), so the sources and the history of every note stay; this module only reads.

- A **duplicate** is a group of notes of the same scope and project that say the same thing: the same words once
  punctuation, case, accents and small words are set aside (« exact »), or content words that overlap by at least 80%
  with the same numbers and the same negation (« near »). The finding names the note to keep: the most important, then the
  most certain, then the oldest.
- A **contradiction** is a pair of notes about the same thing that cannot both be true. Three simple patterns: one
  says it and the other negates it (« negation »), the same sentence with other numbers (« number »: a port, a
  date, a version), the same subject with a different value for a single-valued verb (« value »: lives in, is
  called, prefers, works at, is located). A contradiction is raised, never merged, and names no note to keep.
- An important note is never proposed for removal only because it is old: age plays no part here, and the note kept
  of a duplicate is the most important one.

Limits (deterministic by design): the French and English words only; one sentence per note; a rewording with other
words is not seen as a duplicate; word order is ignored (« A beats B » and « B beats A » look alike); a version number
or a date that changed on purpose is raised as a « number » contradiction for the person to dismiss; only the verbs
listed below make a « value » contradiction; notes of two scopes, or of two projects, are never compared. A finding is
the same from one run to the next (same identifier), so that the person's decision can refer to it.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

from .i18n import t as _t

NEAR = 0.8  # overlap of the content words for a near duplicate
SAME_THING = 0.7  # overlap needed to say a negated note speaks of the same thing
SAME_SENTENCE = 0.6  # overlap of the words that are not numbers for a changed number
MAX_POSTING = 200  # a word found in more notes than this does not pair them (it would pair everything)
MIN_WORDS = 2

STOP = frozenset(
    [
        "le",
        "la",
        "les",
        "l",
        "un",
        "une",
        "des",
        "du",
        "de",
        "d",
        "et",
        "ou",
        "a",
        "à",
        "au",
        "aux",
        "en",
        "dans",
        "sur",
        "pour",
        "par",
        "avec",
        "que",
        "qui",
        "ce",
        "se",
        "sa",
        "son",
        "ses",
        "leur",
        "il",
        "elle",
        "the",
        "an",
        "of",
        "to",
        "in",
        "on",
        "and",
        "or",
        "is",
        "are",
        "was",
        "for",
        "with",
        "by",
        "that",
        "this",
        "it",
        "its",
        "at",
        "as",
        "be",
    ]
)
NEGATION = frozenset(
    [
        "ne",
        "n",
        "pas",
        "jamais",
        "aucun",
        "aucune",
        "not",
        "never",
        "no",
        "cannot",
        "doesn",
        "don",
        "isn",
        "aren",
        "won",
        "didn",
        "wasn",
        "weren",
    ]
)
# verbs that take one value at a time (the subject is the words before, the value the words after)
SINGLE_VALUED = frozenset(
    [
        "habite",
        "vaut",
        "appelle",
        "prefere",
        "travaille",
        "lives",
        "prefers",
        "works",
        "called",
        "equals",
        "located",
        "trouve",
    ]
)


def _words(text: str) -> list[str]:
    flat = unicodedata.normalize("NFKD", str(text).lower())
    flat = "".join(char for char in flat if not unicodedata.combining(char)).replace("’", " ").replace("'", " ")
    return re.findall(r"\w+", flat)


def _stem(word: str) -> str:
    """The plural or the third person without its final s (« needs » and « need » are one word)."""
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


class _Note:
    __slots__ = ("content", "memory", "negated", "numbers", "subject", "text", "value", "words")

    def __init__(self, memory: dict):
        self.memory = memory
        self.words = _words(memory["text"])
        self.numbers = frozenset(w for w in self.words if any(c.isdigit() for c in w))
        self.negated = bool(NEGATION & set(self.words))
        self.content = frozenset(_stem(w) for w in self.words if w not in STOP and w not in NEGATION)
        self.text = " ".join(self.words)
        self.subject, self.value = self._split()

    def _split(self) -> tuple[frozenset, frozenset]:
        for position, word in enumerate(self.words):
            if word in SINGLE_VALUED:
                subject = frozenset(_stem(w) for w in self.words[:position] if w not in STOP)
                value = frozenset(_stem(w) for w in self.words[position + 1 :] if w not in STOP and w not in NEGATION)
                return (subject | {word}), value
        return frozenset(), frozenset()


def _overlap(left: frozenset, right: frozenset) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _candidates(notes: list[_Note]) -> list[tuple[int, int]]:
    """The pairs of notes that share at least two content words (an inverted index: not every pair of the group)."""
    postings: dict[str, list[int]] = {}
    for position, note in enumerate(notes):
        for word in note.content:
            postings.setdefault(word, []).append(position)
    shared: dict[tuple[int, int], int] = {}
    for found in postings.values():
        if 1 < len(found) <= MAX_POSTING:
            for i, left in enumerate(found):
                for right in found[i + 1 :]:
                    shared[(left, right)] = shared.get((left, right), 0) + 1
    return sorted(pair for pair, count in shared.items() if count >= MIN_WORDS)


def _duplicate_reason(left: _Note, right: _Note) -> str:
    if left.text == right.text:
        return "exact"
    if left.negated != right.negated or left.numbers != right.numbers:
        return ""
    if min(len(left.content), len(right.content)) >= 3 and _overlap(left.content, right.content) >= NEAR:
        return "near"
    return ""


def _contradiction_reason(left: _Note, right: _Note) -> str:
    if left.text == right.text:
        return ""
    if left.negated != right.negated:
        both = min(len(left.content), len(right.content))
        return "negation" if both >= MIN_WORDS and _overlap(left.content, right.content) >= SAME_THING else ""
    if left.numbers != right.numbers:
        plain_left, plain_right = left.content - left.numbers, right.content - right.numbers
        if len(plain_left & plain_right) >= MIN_WORDS and _overlap(plain_left, plain_right) >= SAME_SENTENCE:
            return "number"
        return ""
    same_subject = bool(left.subject) and left.subject == right.subject and bool(left.value) and bool(right.value)
    if (
        same_subject
        and _overlap(left.value, right.value) < 0.5
        and not (left.value <= right.value or right.value <= left.value)
    ):
        return "value"
    return ""


def _order(notes: list[_Note]) -> list[_Note]:
    """The note to keep first: the most important, then the most certain (the person's note is 1; a model's is 0.8 at
    most), then the oldest. Copies written in the same second would otherwise be told apart by their random ids."""
    return sorted(
        notes,
        key=lambda n: (
            -int(n.memory.get("importance") or 0),
            -float(1.0 if n.memory.get("confidence") is None else n.memory["confidence"]),
            str(n.memory.get("created", "")),
            n.memory["id"],
        ),
    )


def _identifier(kind: str, ids: list[str]) -> str:
    return hashlib.sha1((kind + ":" + ",".join(sorted(ids))).encode("utf-8")).hexdigest()[:12]


def _detail(note: _Note) -> dict:
    memory = note.memory
    return {
        "id": memory["id"],
        "text": memory["text"],
        "created": memory.get("created", ""),
        "importance": int(memory.get("importance") or 0),
    }


def _clusters(count: int, links: dict[tuple[int, int], str]) -> list[list[int]]:
    parent = list(range(count))

    def find(item: int) -> int:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    for left, right in links:
        parent[find(left)] = find(right)
    groups: dict[int, list[int]] = {}
    for item in sorted({i for pair in links for i in pair}):
        groups.setdefault(find(item), []).append(item)
    return list(groups.values())


def _in_group(notes: list[_Note]) -> list[dict]:
    pairs = _candidates(notes)
    duplicates = {pair: why for pair in pairs if (why := _duplicate_reason(notes[pair[0]], notes[pair[1]]))}
    found = []
    for cluster in _clusters(len(notes), duplicates):
        ordered = _order([notes[i] for i in cluster])
        ids = [n.memory["id"] for n in ordered]
        reasons = {why for pair, why in duplicates.items() if pair[0] in cluster}
        found.append(
            {
                "id": _identifier("duplicate", ids),
                "type": "duplicate",
                "reason": "exact" if reasons == {"exact"} else "near",
                "memories": ids,
                "keep": ids[0],
                "action": "forget_others",
                "details": [_detail(n) for n in ordered],
            }
        )
    for left, right in pairs:
        if (left, right) in duplicates:
            continue
        why = _contradiction_reason(notes[left], notes[right])
        if why:
            ordered = sorted(
                (notes[left], notes[right]), key=lambda n: (str(n.memory.get("created", "")), n.memory["id"])
            )
            ids = [n.memory["id"] for n in ordered]
            found.append(
                {
                    "id": _identifier("contradiction", ids),
                    "type": "contradiction",
                    "reason": why,
                    "memories": ids,
                    "action": "review",
                    "details": [_detail(n) for n in ordered],
                }
            )
    return found


def findings(memories: list[dict]) -> list[dict]:
    """The duplicates and the contradictions among `memories` (dicts with id, text, scope, project, importance, created,
    status). The forgotten ones are left out; each scope and project is read apart. Pure: reads nothing, writes nothing."""
    groups: dict[tuple, list[_Note]] = {}
    for memory in memories:
        if memory.get("status", "active") == "active":
            groups.setdefault((memory.get("scope", "user"), memory.get("project", "")), []).append(_Note(memory))
    out = []
    for key in sorted(groups):
        out.extend(_in_group(groups[key]))
    return sorted(out, key=lambda f: (f["type"], f["memories"]))


def describe(finding: dict) -> str:
    """One sentence for the person."""
    count = len(finding["memories"])
    if finding["type"] == "duplicate":
        return _t(
            "{} notes disent la même chose ({}) : garde la première, oublie les autres si tu es d'accord."
        ).format(count, _t("à l'identique") if finding["reason"] == "exact" else _t("à peu près"))
    return _t("Deux notes se contredisent ({}) : lis-les et corrige celle qui est fausse.").format(
        {"negation": _t("l'une nie l'autre"), "number": _t("un nombre diffère"), "value": _t("une valeur diffère")}[
            finding["reason"]
        ]
    )


def scan() -> list[dict]:
    """The findings among the active memories of the store, each with the author and the source of its notes. Reads only."""
    from . import memory_store, store

    with store.LOCK:
        active = memory_store.every_active()
        connection = store.connection()
        origin = {
            memory: (author, source)
            for memory, author, source in connection.execute(
                "SELECT memory, author, source FROM memory_versions WHERE version = 1"
            )
        }
    found = findings(active)
    for finding in found:
        for detail in finding["details"]:
            detail["author"], detail["source"] = origin.get(detail["id"], ("", ""))
        finding["summary"] = describe(finding)
    return found
