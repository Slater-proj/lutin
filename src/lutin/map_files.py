"""The files of a project on its map (3.0 C.3, M-10): those its conversations changed, read from what each conversation already keeps to
put its files back (`change_review`, ADR 0030). Nothing is stored for the map: a request undone, or too old to be, is no longer there."""

from __future__ import annotations

import json

from . import change_review
from .map_jobs import MAX_CONVERSATIONS

MAX_FILES = 400  # a map says where one worked, it is not a list of the folder


def listing(project: str) -> tuple[list[dict], int]:
    """The files the conversations of `project` changed, the last one first, each with the conversations that changed it (the last one
    first too); and how many files were left out."""
    from . import store

    with store.LOCK:
        rows = (
            store.connection()
            .execute(
                "SELECT id, fields FROM conversations WHERE project = ? ORDER BY maj DESC, id LIMIT ?",
                (project, MAX_CONVERSATIONS),
            )
            .fetchall()
        )
    files: dict[str, dict[str, int]] = {}
    for ident, fields in rows:
        if "annulable" not in fields:
            continue
        try:
            turns = change_review.undoable_turns(json.loads(fields))
        except ValueError:
            continue
        for turn in turns:
            for path in turn["fichiers"]:
                by = files.setdefault(path, {})
                by[ident] = max(by.get(ident, 0), turn["date"])
    found = [
        {
            "path": path,
            "date": max(by.values()),
            "changed_by": [
                {"conversation": ident, "date": date}
                for ident, date in sorted(by.items(), key=lambda one: (-one[1], one[0]))
            ],
        }
        for path, by in files.items()
    ]
    found.sort(key=lambda one: (-one["date"], one["path"]))
    return found[:MAX_FILES], max(0, len(found) - MAX_FILES)
