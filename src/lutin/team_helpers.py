"""The helpers of an agent (3.0 F.1, ADR 0051): an agent of a team hands independent parts of its work to other agents,
through the team only and within fixed bounds.

- The run says how many helpers an agent may ask for in all (`helpers`, 0 by default: nobody asks for any), and never more
  than `DEEPEST` levels below the agents of the plan;
- a request is data (title, brief, what may be written, profile): what a helper may write is inside what its parent may
  write, and two helpers never write at the same place;
- a helper works in a copy of the copy of its parent, and what it did goes back there: nothing reaches the result of the
  team without passing through the agent the person approved, its checks and the person;
- meanwhile the parent waits and uses nothing: helpers take the places of the team like any agent (`team_room`). When the
  last one ends, the parent goes on with the reports of all, including those that failed.
"""

from __future__ import annotations

import re

from . import agent_profiles, mission, task_tree, tasks, team
from .i18n import t as _t

DEEPEST = 2
MOST_IN_ALL = 12  # agents and helpers of a run


class Refused(ValueError):
    """Why the request of an agent was not taken, said to that agent."""


def parent_of(node, wid):
    """The agent that `wid` helps, "" for an agent of the plan."""
    return next((h["helps"] for h in node.get("helpers") or [] if h["id"] == wid), "")


def _depth(node, wid):
    depth = 0
    while wid := parent_of(node, wid):
        depth += 1
    return depth


def _of(node, wid):
    return [h["id"] for h in node.get("helpers") or [] if h["helps"] == wid]


def allowed(node, wid):
    """True when this agent may still ask for helpers."""
    most = int((node.get("limits") or {}).get("helpers") or 0)
    return len(_of(node, wid)) < most and _depth(node, wid) < DEEPEST and len(node["workers"]) < MOST_IN_ALL


def can_start(node, wid):
    """A helper starts from the copy of its parent, while the parent waits for it."""
    parent = parent_of(node, wid)
    if not parent:
        return True
    m = mission.find(node["workers"][parent].get("mission") or "")
    return bool(m and m.get("confie") and m["etat"] == "pause")


def _wanted(node, wid, agents):
    """The helpers asked for, checked: [spec]. Refused says what to change."""
    if not isinstance(agents, list) or not agents:
        raise Refused(_t("« agents » est une liste : un objet par morceau, avec titre, consigne et fichiers."))
    left = int(node["limits"]["helpers"]) - len(_of(node, wid))
    if len(agents) > min(left, MOST_IN_ALL - len(node["workers"])):
        raise Refused(_t("Trop d'agents demandés : {} au plus.").format(left))
    scope, found = team._spec(node, wid)["write_set"], []
    for number, item in enumerate(agents, len(_of(node, wid)) + 1):
        item = item if isinstance(item, dict) else {}
        brief = str(item.get("consigne") or "").strip()
        title = " ".join(str(item.get("titre") or "").split())[:80] or f"{wid}.{number}"
        if not brief or len(brief) > team.MAX_BRIEF:
            raise Refused(_t("« {} » : écris une consigne complète (1 à {} caractères).").format(title, team.MAX_BRIEF))
        profile = str(item.get("profil") or "").strip().lower()
        profile = profile if agent_profiles.known(profile) else agent_profiles.DEFAULT
        errors, paths = [], []
        if agent_profiles.writes(agent_profiles.get(profile)):
            paths = team._paths(item.get("fichiers") or [], "fichiers", errors)
            if errors or not paths:
                raise Refused(errors[0] if errors else _t("« {} » : dis quels fichiers il peut changer.").format(title))
            outside = [path for path in paths if not team._in_scope(path, scope)]
            if outside:
                raise Refused(_t("« {} » est hors de ce que tu peux changer toi-même.").format(outside[0]))
        for other in found:
            shared = [a for a in paths for b in other["write_set"] if team.overlap(a, b)]
            if shared:
                raise Refused(_t("Deux agents écriraient au même endroit ({}).").format(shared[0]))
        found.append(
            {
                "id": re.sub(r"[^a-z0-9_.-]", "", f"{wid}.{number}")[:40],
                "helps": wid,
                "profile": profile,
                "title": title,
                "brief": brief,
                "write_set": paths,
                "read_first": [],
                "depends_on": [],
                "checks": [],
            }
        )
    return found


def ask(mission_id, agents):
    """What the tool `confier` does: creates the helpers and makes the agent wait for them. The text for the agent."""
    m = mission.find(mission_id)
    if m is None or not m.get("equipe"):
        raise Refused(_t("Seul un agent d'une équipe peut confier du travail."))
    with team.LOCK:
        node = next((n for n in team._teams() if n["id"] == m["equipe"]), None)
        wid = m.get("agent", "")
        if node is None or wid not in node["workers"] or not allowed(node, wid):
            raise Refused(_t("Tu ne peux pas demander d'autres agents : fais ce travail toi-même."))
        wanted = _wanted(node, wid, agents)
        tasks_of = {}
        for spec in wanted:
            record = task_tree.create(
                spec["title"],
                goal=spec["brief"],
                parent=node["workers"][wid]["node"],
                budget={"attempts": team.MAX_ATTEMPTS},
                workspace=spec["id"],
                owner="agent",
                extra={"worker": spec["id"]},
            )
            tasks_of[spec["id"]] = dict(team.BLANK, node=task_tree.row_id(record))
        team._patch(node, helpers=[*(node.get("helpers") or []), *wanted], workers=dict(node["workers"], **tasks_of))
        mission.modify(
            mission_id,
            etat="pause",
            confie=[spec["id"] for spec in wanted],
            message=_t("attend les agents à qui il a confié du travail"),
        )
        tasks.note("team", node["id"], "helpers_asked", {"worker": wid, "helpers": [spec["id"] for spec in wanted]})
    return _t(
        "Confié à {} agent(s). Ils travaillent sur une copie de tes fichiers ; termine ce tour maintenant sans rien changer : tu reprendras avec leur travail et leurs bilans."
    ).format(len(wanted))


def follow(node, wid, m, nodes):
    """The agent `wid` waits: once each of its helpers has ended, it goes on with what they did. True when it does."""
    ended = {"completed", "failed", "cancelled"}
    if any(ident in nodes and nodes[ident]["state"] not in ended for ident in m["confie"]):
        return False
    lines = []
    for ident in m["confie"]:
        info, spec = node["workers"][ident], team._spec(node, ident)
        if nodes[ident]["state"] == "completed":
            did = info.get("report") or _t("terminé")
            files = ", ".join(info.get("merged") or []) or "-"
            lines.append(_t("- « {} » a fini (fichiers : {}). Son bilan : {}").format(spec["title"], files, did[:900]))
        else:
            why = info.get("error") or _t("arrêté")
            if nodes[ident]["state"] == "failed":  # its part is the agent's again: a failed child would hold it back
                task_tree.cancel(info["node"], why[:300])
            lines.append(_t("- « {} » n'a pas réussi : {}. À toi de le faire.").format(spec["title"], why[:300]))
    note = _t("Les agents à qui tu as confié du travail ont fini :") + "\n" + "\n".join(lines)
    mission.modify(m["id"], confie=[], etat="en_cours", message="", note=note[:6000])
    return True
