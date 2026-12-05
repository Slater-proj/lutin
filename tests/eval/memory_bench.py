"""The memory benchmark (V2 P-5, MEMORY-014): how well Lutin finds what a question needs among the durable notes.

The dataset (`memory_dataset.json`) holds the notes of a fictional person among `fillers` unrelated ones, the questions a
model would ask the memory and the notes each one needs. It is fixed: a change of the search is measured against the
same questions every time, and `memory_baseline.json` keeps the scores a change must not lower (`tests/test_memory_bench.py`).

What is measured, with RAGAS's definitions and no model as a judge (the needed notes are written in the dataset):

- context recall: the share of the needed notes among the first K found;
- context precision: the needed notes ranked first (the mean of the precision at each rank that holds a needed note);
- MRR: one over the rank of the first needed note;
- leaks: notes of another project returned (must stay 0: a project's notes stay in it);
- core recall: the share of the needed user notes already in the core read at every request (window WINDOW).

Faithfulness (does the answer keep to what was found) needs a model: it is measured on a real engine, not here.
"""

import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATASET = HERE / "memory_dataset.json"
BASELINE = HERE / "memory_baseline.json"
K = 5
WINDOW = 8192
METRICS = ("context_recall", "context_precision", "mrr", "core_recall")
TOPICS = (
    "astronomie",
    "poterie",
    "violon",
    "géologie",
    "origami",
    "calligraphie",
    "apiculture",
    "escalade",
    "tricot",
    "numismatique",
    "aquarelle",
    "échecs",
    "spéléologie",
    "ornithologie",
    "menuiserie",
    "harpe",
    "sériciculture",
    "cartographie",
    "voile",
    "fromagerie",
    "reliure",
    "vitrail",
    "théorbe",
    "marqueterie",
    "héraldique",
)


def load() -> dict:
    return json.loads(DATASET.read_text(encoding="utf-8"))


def fill(data: dict) -> dict:
    """The dataset's notes and the fillers, written in the store in one transaction, in a fixed shuffled order (the
    needed notes are neither the oldest nor the newest). Returns store id -> dataset key."""
    from lutin import memory_store, store

    rng = random.Random(14)
    fillers = [
        {
            "key": f"f{i}",
            "text": f"Le carnet {i} parle de {rng.choice(TOPICS)} et de {rng.choice(TOPICS)}.",
        }
        for i in range(data["fillers"])
    ]
    everything = fillers + data["notes"]
    rng.shuffle(everything)
    keys = {}
    connection = store.connection()
    with store.LOCK:
        connection.execute("BEGIN IMMEDIATE")
        try:
            for rank, note in enumerate(everything):
                when = f"2026-01-01T00:00:00+{rank:05d}"
                fields = {
                    "scope": "project" if note.get("project") else "user",
                    "project": note.get("project", ""),
                    "kind": "fact",
                    "text": note["text"],
                    "status": "active",
                    "importance": 0,
                    "created": when,
                    "updated": when,
                }
                keys[memory_store.insert(connection, fields, "import", "bench", "", when)] = note["key"]
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    return keys


def _precision(found: list, needed: set) -> float:
    ranks = [i for i, key in enumerate(found, 1) if key in needed]
    return sum(sum(1 for key in found[:i] if key in needed) / i for i in ranks) / len(ranks) if ranks else 0.0


def measure(retrieve=None) -> dict:
    """The scores of `retrieve(question, project, k) -> [memory]` (by default `memory_core.recalled`, what « rappeler »
    uses) on the dataset, in a store with M-4 done and nothing else in it."""
    from lutin import memory_core, storage

    data = load()
    keys = fill(data)
    retrieve = retrieve or memory_core.recalled
    project_of = {note["key"]: note.get("project", "") for note in data["notes"]}
    text_of = {note["key"]: note["text"] for note in data["notes"]}
    totals, leaks, details = dict.fromkeys(METRICS[:3], 0.0), 0, []
    answerable = [question for question in data["questions"] if question["expected"]]
    for question in data["questions"]:
        project = question.get("project", "")
        found = [keys.get(memory["id"], "?") for memory in retrieve(question["q"], project, K)]
        leaked = [key for key in found if project_of.get(key, "") not in ("", project)]
        leaks += len(leaked)
        needed = set(question["expected"])
        scores = {}
        if needed:
            first = next((i for i, key in enumerate(found, 1) if key in needed), 0)
            scores = {
                "context_recall": len(needed & set(found)) / len(needed),
                "context_precision": _precision(found, needed),
                "mrr": 1 / first if first else 0.0,
            }
            for name, value in scores.items():
                totals[name] += value
        details.append({"q": question["q"], "found": found, "leaked": leaked, **scores})
    core = memory_core.user_block(storage.read_memory("MEMOIRE.md"), WINDOW)
    needed_user = sorted({key for question in answerable for key in question["expected"] if not project_of[key]})
    result = {name: round(value / len(answerable), 3) for name, value in totals.items()}
    result["core_recall"] = round(sum(1 for key in needed_user if text_of[key] in core) / len(needed_user), 3)
    result.update(questions=len(answerable), notes=len(keys), k=K, leaks=leaks, details=details)
    return result
