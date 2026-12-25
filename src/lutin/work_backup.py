"""The work of the person in a backup: scheduled tasks, missions, goals, heartbeats and recipes (maintainer's decision, 2026-12-25), and
the creations of the conversations (ADR 0062).

They used to stay out of the archive, because a restored one could start on its own on a machine where nobody expects
it. They are in it now, and `put_back` holds one rule: **nothing starts alone**. What was running or waiting for its
hour comes back paused, and a scheduled task counts its moments from the restore, never from the months it slept.

What is here today stays as it is (the rule of the memories): only what is missing comes back. A recipe that changed
since comes back as a new version, and the one it replaces goes to its history. The worker of a team is left out: its
copy of the folder is gone.
"""

import json
import re
from datetime import datetime

from .i18n import t as _t

FOLDER = "donnees/work/"  # one file per kind, in the zip only: the database holds them on the disk
RECIPES = "donnees/recipes/"
CREATIONS = "donnees/creations/"  # one file per conversation that has some (ADR 0062)
KINDS = ("scheduled", "mission", "goal", "heartbeat")
RE_ID = re.compile(r"^[0-9a-f]{8}$")
LIMIT = 2000  # records of one kind read from an archive
# The texts and lists a record needs for its module to read it: an archive edited by hand must not stop a scheduler.
NEEDED = {
    "scheduled": {"nom": str, "prompt": str},
    "mission": {"nom": str, "cahier": str, "travail": str, "dossier": str, "etat": str},
    "goal": {"title": str, "goal": str, "workspace": str, "state": str, "budget": dict},
    "heartbeat": {"conversation": str, "every_min": int, "idle_min": int},
}
MISSION_OPEN = ("en_cours", "pause", "bloquee")


def names():
    """The members a backup may hold for this module, beside the recipes."""
    return tuple(f"{FOLDER}{kind}.json" for kind in KINDS)


def _read(kind):
    from . import goals, heartbeats, mission, scheduled_tasks

    if kind == "mission":
        return [m for m in mission.read() if not m.get("equipe")]
    return {"scheduled": scheduled_tasks, "goal": goals, "heartbeat": heartbeats}[kind].read()


def entries():
    """[(name in the zip, bytes)]: what there is to save, one file per kind and one per recipe that reads."""
    from . import creations, recipes

    found = {f"{FOLDER}{kind}.json": records for kind in KINDS if (records := _read(kind))}
    found |= {f"{RECIPES}{r['name']}.json": r for r in recipes.listing() if "error" not in r}
    for conversation in dict.fromkeys(c["conversation"] for c in creations.listing(limit=-1)):
        found[f"{CREATIONS}{conversation}.json"] = creations.kept(conversation)
    return [(name, json.dumps(value, ensure_ascii=False).encode("utf-8")) for name, value in found.items()]


def _sound(kind, records):
    """The records of the archive the module can read; a list that is not one is refused whole."""
    if not isinstance(records, list) or len(records) > LIMIT:
        raise ValueError(_t("Le travail de cette sauvegarde est illisible."))
    kept = {}
    for record in records:
        if (
            isinstance(record, dict)
            and RE_ID.match(str(record.get("id", "")))
            and all(isinstance(record.get(k), t) and record.get(k) is not True for k, t in NEEDED[kind].items())
        ):
            kept[record["id"]] = record
    return list(kept.values())


def paused(kind, record, now):
    """The record as it comes back: nothing running, nothing waiting for its hour. What had ended stays ended."""
    from . import task_tree

    record = dict(record)
    if kind == "scheduled":
        record.update(actif=False, repere=now, essai_a="", essais_faits=0)
        if record.get("derniere_etat") in ("en_cours", "nouvel_essai"):
            record["derniere_etat"] = "interrompue"
    elif kind == "mission":
        if record["etat"] != "terminee":
            record["etat"] = "bloquee" if record["etat"] == "bloquee" and record.get("question") else "pause"
        if record.get("lance"):
            record["lance"] = False
    elif kind == "goal":
        if record["state"] not in task_tree.FINISHED:
            record.update(state="paused", reason=_t("Remis d'une sauvegarde : relance-le quand tu veux."), wait_until=0)
    else:
        record.update(enabled=False, state="paused", due_at=0)
    return record


def _add(kind, records):
    """Adds what is missing to the module's own list, under its lock. Returns how many came in."""
    from . import heartbeats, mission, scheduled_tasks, task_tree

    now = datetime.now().isoformat(timespec="seconds")
    if kind == "goal":
        with task_tree.LOCK:
            nodes = task_tree._load()
            here = {task_tree.row_id(n) for n in nodes}  # a parent and a dependency are named by their row
            came = [dict(paused(kind, r, now), kind="goal") for r in records]
            came = [r for r in came if task_tree.row_id(r) not in here]
            known = here | {task_tree.row_id(r) for r in came}
            for record in came:
                record["parent"] = record.get("parent") if record.get("parent") in known else ""
                record["depends"] = [d for d in record.get("depends") or [] if d in known]
            if came:
                task_tree._save([*nodes, *came])
        return len(came)
    module = {"scheduled": scheduled_tasks, "mission": mission, "heartbeat": heartbeats}[kind]
    with module.LOCK:
        items = module.read()
        here = {r["id"] for r in items}
        if kind == "heartbeat":  # one for each conversation
            taken = {h["conversation"] for h in items}
            records = [r for r in records if r["conversation"] not in taken]
        came = [paused(kind, r, now) for r in records if r["id"] not in here]
        if came:
            module._write([*items, *came])
    return len(came)


def put_back(archive):
    """The work of an open zip. Returns ({kind or "recipe": how many came back}, what went wrong): one damaged file leaves
    the others alone."""
    from . import core as _m
    from . import creations, recipes, tasks

    came, problem = dict.fromkeys((*KINDS, "recipe", "creation"), 0), ""
    present = archive.namelist()
    members = [(kind, f"{FOLDER}{kind}.json") for kind in KINDS] + [
        ("recipe" if name.startswith(RECIPES) else "creation", name)
        for name in sorted(present)
        if name.startswith((RECIPES, CREATIONS))
    ]
    for kind, name in members:
        if name not in present:
            continue
        try:
            content = json.loads(archive.read(name).decode("utf-8"))
            if kind == "recipe":
                came[kind] += recipes.put_back(content)
            elif kind == "creation":
                came[kind] += creations.put_back(content)
            elif kind in ("goal", "heartbeat") and not tasks.available():
                raise ValueError(_t("Les objectifs et les battements attendent la mise à jour des données de Lutin."))
            else:
                came[kind] += _add(kind, _sound(kind, content))
        except Exception as error:  # noqa: BLE001 (the rest is back: said, not undone)
            _m.log_event(f"{name} de la sauvegarde non remis : {error!r}")
            problem = problem or str(error)
    return came, problem
