"""The memory the model reads at every request (P-4, MEMORY-012, ADR 0023): a small core sized to the window, and an index.

The core is what must always be there: the head of MEMOIRE.md that the person wrote (their decisions, their limits), then
the notes that fit, the most important first and then the most recent. The index says how many notes exist and how to
reach the others (« rappeler », which searches the memory store). The memory itself is never copied into the prompt in
full: with 10,000 notes, only the core and the index are there (scenario S4-3).

Before the data update M-4 there is no store: the core is the 1.x reading of MEMOIRE.md, with the same window bound.
"""

import sqlite3

from . import prompt_layout
from .i18n import t as _t

SHARE = 0.05  # of the window, as CONTEXTE.md (agent/prompts.CONTEXT_SHARE)
MINIMUM = 600  # characters, even on a very small window
MAXIMUM = 6000  # the 1.x budget: never more, whatever the window
HEAD_SHARE = 0.5  # the person's own text keeps at most half of the core: the notes keep the rest
PROJECT_SHARE = 0.5  # a project's notes: half of the user's budget


def budget(num_ctx) -> int:
    """Characters of memory read at every request: 5% of the window, between MINIMUM and MAXIMUM."""
    try:
        num_ctx = int(num_ctx or 0)
    except (TypeError, ValueError):
        num_ctx = 0
    if num_ctx <= 0:
        return MAXIMUM
    return max(MINIMUM, min(MAXIMUM, int(num_ctx * SHARE * prompt_layout.CHARS_PER_TOKEN)))


def _ready() -> bool:
    from . import storage

    return storage._memory_in_store()


def _chosen(memories: list[dict], room: int) -> list[dict]:
    """The notes that fit in `room` characters: the most important, then the most recent. Shown in their order of
    writing, so that the text read stays the same from one request to the next while nothing changes (ADR 0013)."""
    from . import memory_store

    kept, used = [], 0
    ranked = sorted(memories, key=lambda m: (int(m.get("importance") or 0), m["created"]), reverse=True)
    for memory in ranked:
        size = len(memory_store.note_line(memory)) + 1
        if used + size > room:
            continue
        kept.append(memory)
        used += size
    return sorted(kept, key=lambda m: m["created"])


def _index(total: int, shown: int) -> str:
    if total <= shown:
        return ""
    return _t("[{} notes en tout, {} ici : « rappeler » retrouve les autres.]\n").format(total, shown)


def _lines(memories: list[dict]) -> str:
    from . import memory_store

    return "".join(memory_store.note_line(memory) + "\n" for memory in memories)


def _bounded_head(head: str, room: int) -> str:
    """The person's own text, its beginning if it is too long, with a marker that says what is not read (never cut in
    silence)."""
    if len(head) <= room:
        return head
    marker = _t("\n[... début de MEMOIRE.md seulement : {} caractères non relus]\n")
    useful = max(0, room - len(marker.format(len(head))))
    return head[:useful] + marker.format(len(head) - useful)


def _user_choice(text: str, num_ctx) -> tuple[str, int, int]:
    """The user's block, how many notes it shows and how many exist."""
    from . import memory_store, storage

    room = budget(num_ctx)
    if not _ready():
        return storage.memory_text(text, room), 0, 0
    head, heading, _, after = storage.split_notes(text)
    if after:  # what the person wrote under the notes is their text as much as what is above them
        head = head.rstrip("\n") + "\n\n" + after + "\n"
    memories = memory_store.listing("user")
    head_room = room if not memories else int(room * HEAD_SHARE)
    head = _bounded_head(head, head_room) if head.strip() else ""
    chosen = _chosen(memories, max(0, room - len(head) - 120))  # 120: the index line
    if not memories:
        return head, 0, 0
    block = head + (heading + "\n" if heading else "") + _lines(chosen) + _index(len(memories), len(chosen))
    return block, len(chosen), len(memories)


def user_block(text: str, num_ctx) -> str:
    """The durable notes as the model reads them: `text` is MEMOIRE.md. '' when there is nothing."""
    return _user_choice(text, num_ctx)[0]


def project_block(ident: str, num_ctx) -> str:
    """The notes of a project, for its conversations only: the same choice, in half the user's budget."""
    if not ident or not _ready():
        return ""
    from . import memory_store

    memories = memory_store.listing("project", ident)
    if not memories:
        return ""
    chosen = _chosen(memories, max(0, int(budget(num_ctx) * PROJECT_SHARE) - 120))
    return _t("\n\n# NOTES DU PROJET\n") + _lines(chosen) + _index(len(memories), len(chosen))


def recalled(query: str, project: str, count: int) -> list[dict]:
    """The notes of the store that hold the words of `query`: the user's and those of `project`, the best first. The
    other projects' notes stay with their project."""
    if not _ready():
        return []
    from . import memory_store

    found = memory_store.search(query, None, count * 4)
    meaning = _by_meaning(query, count * 4)
    if meaning:
        found = _fused(found, meaning)
    mine = [
        m for m in found if m["scope"] == "user" or (project and m["scope"] == "project" and m["project"] == project)
    ][:count]
    try:
        memory_store.touch([m["id"] for m in mine])  # the last use, for the memory doctor (MEMORY-016)
    except sqlite3.Error:
        pass  # a statistic never stops a recall
    return mine


def summary(num_ctx) -> dict:
    """What the core costs, for the memory doctor: the characters and the tokens read at every request, the budget, and
    how many of the user's notes fit."""
    from . import storage

    block, shown, total = _user_choice(storage.read_memory("MEMOIRE.md"), num_ctx)
    return {
        "characters": len(block),
        "tokens": -(-len(block) // prompt_layout.CHARS_PER_TOKEN),
        "budget_characters": budget(num_ctx),
        "notes_shown": shown,
        "notes_total": total,
    }


def _by_meaning(query: str, limit: int) -> list[dict]:
    """The notes close in meaning to `query` (P-7), when the meaning search is on and M-5 is done; [] otherwise. The
    notes of every scope are turned into vectors once (source `memory`); the caller keeps those of its scope."""
    from . import embeddings, memory_store, outbound_policy, vector_store

    if not embeddings.active() or not vector_store.ready():
        return []
    notes = memory_store.every_active()
    # the notes of every project travel together: the project that lets the least leave decides
    project = outbound_policy.strictest({outbound_policy.NO_PROJECT, *(m.get("project") or "" for m in notes)})
    sims = embeddings.similarities(
        "", [{"texte": m["text"]} for m in notes], str(query)[:900], source="memory", project=project
    )
    ranked = sorted(((s, i) for i, s in sims.items() if s >= embeddings.THRESHOLD), reverse=True)[:limit]
    return [notes[i] for _, i in ranked]


def _fused(*rankings: list[dict]) -> list[dict]:
    """Rankings merged by reciprocal ranks, as `recall.thread_passages`: a note well ranked by the words OR by the
    meaning comes up."""
    scores, notes = {}, {}
    for ranking in rankings:
        for rank, memory in enumerate(ranking):
            notes[memory["id"]] = memory
            scores[memory["id"]] = scores.get(memory["id"], 0.0) + 1.0 / (60 + rank)
    return [notes[ident] for ident in sorted(scores, key=lambda ident: -scores[ident])]
