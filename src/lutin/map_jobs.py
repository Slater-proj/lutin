"""The tree of summaries of a project: its nodes, the work left, the runner at rest and the tool `carte` (2.2 step 2,
ADR 0038).

The work left is not a table: it is the difference between `map_nodes` and what the conversations of the project give
now (`map_tree`). A node keeps the hash of what it was written from and the version of the prompt; a node whose hash
or version differs, or that is missing, is to do. Children come before their parent: parts (most recent conversations
first), then conversations, topics, the project. A node with one child takes that child's summary without a call.

The runner (`Runner`, one thread for the whole of Lutin, started by `startup.start_server`) takes one job at a time for
a project whose map is on, once no turn has run for `IDLE_S` seconds and the scribe is not writing; « run now » skips
the wait, never a turn in progress. It runs with the person's model (`side_chat`, the auxiliary model of the summaries,
otherwise the project's chat model) only when that model is in memory or the engine holds none: it never unloads a
model. A remote engine gets no job in the background.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
from dataclasses import dataclass, field
from datetime import datetime

from . import app_context as _context
from . import map_tree, turn_secrets
from .core_proxy import lazy_core as _m
from .i18n import t as _t

SETTING = "carte_projets"
OFF, PAUSED, ON = "off", "paused", "on"
STATES = (OFF, PAUSED, ON)
IDLE_S = 120.0  # rest needed before a job: no turn for this long
TICK_S = 10.0  # how often the runner looks
CALL_TIMEOUT_S = 300
MAX_TOKENS = 400
TEMPERATURE = 0.2
MAX_CONVERSATIONS = 200  # the most recent conversations of a project are mapped
TOOL_MAX = 2000  # characters `carte` returns at most
TOOL_SUMMARY = 320  # characters of a child's summary in `carte` (about four lines)


# --------------------------------------------------------------------------- the state of a project's map


def clean_states(value) -> dict:
    """The setting as it is used: {project: "on" | "paused"}; "off" is the absence of the project."""
    if not isinstance(value, dict):
        return {}
    return {
        str(project): state
        for project, state in value.items()
        if isinstance(project, str) and project and state in (ON, PAUSED)
    }


def state(project: str) -> str:
    return clean_states(_m.settings().get(SETTING)).get(project, OFF)


def set_state(project: str, value: str) -> str:
    if value not in STATES or not project:
        raise ValueError(_t("État de carte inconnu : {}.").format(value))
    states = clean_states(_m.settings().get(SETTING))
    if value == OFF:
        states.pop(project, None)
    else:
        states[project] = value
    _m.save_settings({SETTING: states})
    return value


def projects_on() -> list[str]:
    return sorted(project for project, value in clean_states(_m.settings().get(SETTING)).items() if value == ON)


# --------------------------------------------------------------------------- nodes


def node_id(level: str, project: str, key) -> str:
    if level == map_tree.PART:
        return "part:%s:%d" % key
    if level == map_tree.CONVERSATION:
        return "conv:" + key
    if level == map_tree.TOPIC:
        return "topic:%s:%s" % (project, key)
    return "project:" + project


_COLUMNS = (
    "id",
    "level",
    "parent",
    "title",
    "summary",
    "source_ids",
    "source_hash",
    "model",
    "prompt_version",
    "updated",
)


def nodes(project: str) -> list[dict]:
    """Every node of the project's tree, as stored; a conversation under the title it has now (renaming it writes no summary again)."""
    from . import store

    with store.LOCK:
        rows = (
            store.connection()
            .execute(
                f"SELECT {', '.join('n.' + column for column in _COLUMNS)}, c.titre FROM map_nodes n"
                " LEFT JOIN conversations c ON n.level = ? AND n.id = 'conv:' || c.id WHERE n.project = ? ORDER BY n.id",
                (map_tree.CONVERSATION, project),
            )
            .fetchall()
        )
    rows = [(*row[:3], row[-1] or row[3], *row[4:-1]) for row in rows]
    return [dict(zip(_COLUMNS, row, strict=True)) for row in rows]


def _execute(statements) -> None:
    """Several statements in one transaction."""
    from . import store

    with store.LOCK:
        connection = store.connection()
        connection.execute("BEGIN IMMEDIATE")
        try:
            for sql, values in statements:
                connection.execute(sql, values)
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise


def clear(project: str) -> None:
    """Remove the project's tree (derived data: the conversations are untouched)."""
    _execute([("DELETE FROM map_nodes WHERE project = ?", (project,))])


def forget_conversation(conversation: str) -> None:
    """A conversation is deleted: what the map says of it goes now, whatever the state of the map (a map paused or off does no work, and would
    keep it for good). Its nodes are removed, a topic left empty too; what was written from it higher up is emptied, to be written again."""
    from . import map_store, store

    if not map_store.ready():
        return
    ident = node_id(map_tree.CONVERSATION, "", conversation)
    with store.LOCK:
        row = store.connection().execute("SELECT project, parent FROM map_nodes WHERE id = ?", (ident,)).fetchone()
    parts = "part:" + conversation + ":"
    statements = [
        ("DELETE FROM map_nodes WHERE id = ? OR substr(id, 1, ?) = ?", (ident, len(parts), parts)),
    ]
    if row:
        project, topic = row
        statements += [
            (
                "DELETE FROM map_nodes WHERE project = ? AND id = ? AND level = ?"
                " AND NOT EXISTS (SELECT 1 FROM map_nodes c WHERE c.project = ? AND c.parent = ?)",
                (project, topic, map_tree.TOPIC, project, topic),
            ),
            (
                "UPDATE map_nodes SET summary = '', source_hash = '' WHERE project = ? AND (id = ? OR level = ?)",
                (project, topic, map_tree.PROJECT),
            ),
        ]
    _execute(statements)


@dataclass
class Job:
    node: str
    level: str
    project: str
    parent: str
    title: str
    source_hash: str
    source_ids: list
    text: str = ""
    children: list = field(default_factory=list)


def _conversations(project: str) -> list[tuple[str, str]]:
    from . import store

    with store.LOCK:
        rows = (
            store.connection()
            .execute(
                "SELECT id, titre FROM conversations WHERE project = ? ORDER BY maj DESC, id LIMIT ?",
                (project, MAX_CONVERSATIONS),
            )
            .fetchall()
        )
    return [(row[0], row[1]) for row in rows]


def _project_name(project: str) -> str:
    from . import projects

    found = projects.get(project)
    return found["name"] if found else project


def _plan(project: str):
    """(jobs in order, {node: parent} of every node that should exist, the stored nodes by id)."""
    from . import store

    stored = {node["id"]: node for node in nodes(project)}

    def fresh(ident, source_hash):
        node = stored.get(ident)
        return (
            node is not None
            and node["source_hash"] == source_hash
            and node["prompt_version"] == map_tree.PROMPT_VERSION
        )

    part_jobs, conversations = [], []
    wanted: dict[str, str] = {}
    keywords: dict[str, list[str]] = {}
    for conversation, title in _conversations(project):
        saved = store.read(conversation)
        found = map_tree.parts((saved or {}).get("messages") or [])
        if not found:
            continue
        parent = node_id(map_tree.CONVERSATION, project, conversation)
        children, lists = [], []
        for part in found:
            ident = node_id(map_tree.PART, project, (conversation, part.index))
            wanted[ident] = parent
            children.append(ident)
            if ident in stored:
                # its keywords as written, even when it is to do again: the topics do not move meanwhile
                lists.append([word for word in stored[ident]["title"].split(", ") if word])
            if not fresh(ident, part.hash):
                part_jobs.append(
                    Job(
                        ident,
                        map_tree.PART,
                        project,
                        parent,
                        "",
                        part.hash,
                        [{"conversation": conversation, "first": part.first, "last": part.last}],
                        text=part.text,
                    )
                )
        keywords[conversation] = map_tree.merged_keywords(lists)
        source_ids = [{"conversation": conversation, "first": found[0].first, "last": found[-1].last}]
        conversations.append((conversation, title, map_tree.digest(*(p.hash for p in found)), children, source_ids))

    groups = map_tree.topics(keywords) if keywords else {}
    topic_of = {conv: node_id(map_tree.TOPIC, project, word) for word, convs in groups.items() for conv in convs}
    hashes = {}
    conversation_jobs = []
    for conversation, title, source_hash, children, source_ids in conversations:
        ident = node_id(map_tree.CONVERSATION, project, conversation)
        wanted[ident] = topic_of[conversation]
        hashes[ident] = source_hash
        if not fresh(ident, source_hash):
            conversation_jobs.append(
                Job(
                    ident,
                    map_tree.CONVERSATION,
                    project,
                    topic_of[conversation],
                    title,
                    source_hash,
                    source_ids,
                    children=children,
                )
            )
    top = node_id(map_tree.PROJECT, project, None)
    topic_jobs, topic_hashes = [], []
    for word, convs in groups.items():
        ident = node_id(map_tree.TOPIC, project, word)
        children = [node_id(map_tree.CONVERSATION, project, conv) for conv in convs]
        source_hash = map_tree.digest(*(hashes[child] for child in children))
        wanted[ident] = top
        topic_hashes.append(source_hash)
        if not fresh(ident, source_hash):
            title = _t("Autres") if word == map_tree.OTHERS else word
            topic_jobs.append(
                Job(
                    ident,
                    map_tree.TOPIC,
                    project,
                    top,
                    title,
                    source_hash,
                    [{"conversation": c} for c in convs],
                    children=children,
                )
            )
    project_jobs = []
    if groups:
        wanted[top] = ""
        source_hash = map_tree.digest(*topic_hashes)
        if not fresh(top, source_hash):
            children = [node_id(map_tree.TOPIC, project, word) for word in groups]
            project_jobs.append(
                Job(top, map_tree.PROJECT, project, "", _project_name(project), source_hash, [], children=children)
            )
    return part_jobs + conversation_jobs + topic_jobs + project_jobs, wanted, stored


def pending(project: str) -> list[Job]:
    """The work left on the project's tree, in the order it is done."""
    return _plan(project)[0]


def _sync(project: str, wanted: dict, stored: dict) -> None:
    """Remove the nodes no conversation gives any more; move a node whose parent changed (a topic regrouped)."""
    statements = [
        ("DELETE FROM map_nodes WHERE project = ? AND id = ?", (project, ident))
        for ident in stored
        if ident not in wanted
    ]
    statements += [
        ("UPDATE map_nodes SET parent = ? WHERE project = ? AND id = ?", (wanted[ident], project, ident))
        for ident, node in stored.items()
        if ident in wanted and node["parent"] != wanted[ident]
    ]
    if statements:
        _execute(statements)


def _merged_text(job: Job, stored: dict) -> str:
    lines = []
    for child in job.children:
        node = stored.get(child) or {}
        name = node.get("title") or child
        lines.append("- %s : %s" % (name, node.get("summary", "")))
    return "\n".join(lines)


def _still_there(job: Job, stored: dict) -> bool:
    """Whether what the job was written from is still there: its conversation for a part, else each node below, unchanged."""
    from . import store

    if job.level == map_tree.PART:
        return store.read(job.source_ids[0]["conversation"]) is not None
    now = {node["id"]: node["summary"] for node in nodes(job.project)}
    return all(now.get(child) == (stored.get(child) or {}).get("summary") for child in job.children)


def run_one(project: str, chat) -> Job | None:
    """Do the first job left on the project's tree with `chat(messages) -> text`, write its node; None when nothing is
    left. ValueError when the model answered nothing (nothing is written); what `chat` raises goes up."""
    from . import store

    jobs, wanted, stored = _plan(project)
    _sync(project, wanted, stored)
    if not jobs:
        return None
    job = jobs[0]
    model = ""
    if len(job.children) == 1 and job.children[0] in stored:
        summary = stored[job.children[0]]["summary"]  # one child: its summary, without a call
        keywords = []
    else:
        text = job.text if job.level == map_tree.PART else _merged_text(job, stored)
        summary, keywords = map_tree.read_reply(chat(map_tree.prompt(job.level, text)))
        model = str(getattr(chat, "model", "") or "")
        if not summary:
            raise ValueError(_t("Le modèle n'a rien résumé."))
    summary = turn_secrets.mask(summary)  # a secret the model wrote is not kept
    title = ", ".join(keywords) if job.level == map_tree.PART else job.title
    with store.LOCK:
        if not _still_there(job, stored):
            return job  # a conversation was deleted while the model wrote: what it said is not kept
        _execute(
            [
                (
                    "INSERT OR REPLACE INTO map_nodes (id, project, level, parent, title, summary, source_ids, source_hash,"
                    " model, prompt_version, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        job.node,
                        project,
                        job.level,
                        job.parent,
                        title,
                        summary,
                        json.dumps(job.source_ids, ensure_ascii=False),
                        job.source_hash,
                        model,
                        map_tree.PROMPT_VERSION,
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )
            ]
        )
    if job.level == map_tree.PART:
        from . import decision_log

        decision_log.draw(project, job, chat)  # candidate decisions, through proposals; never costs the summary
    return job


def regenerate(project: str, ident: str) -> None:
    """Write a node again, then what is above it: their hashes are emptied, so they come first in their level.
    KeyError for a node the project does not have."""
    stored = {node["id"]: node for node in nodes(project)}
    if ident not in stored:
        raise KeyError(ident)
    chain = []
    while ident and ident in stored and ident not in chain:
        chain.append(ident)
        ident = stored[ident]["parent"]
    _execute(
        [("UPDATE map_nodes SET source_hash = '' WHERE project = ? AND id = ?", (project, node)) for node in chain]
    )


def tree(project: str) -> dict:
    """What the Map tab shows: the nodes (each with `fresh`) and the number of jobs left."""
    jobs = pending(project)
    stale = {job.node for job in jobs}
    out = []
    for node in nodes(project):
        node = dict(node, source_ids=json.loads(node["source_ids"] or "[]"), fresh=node["id"] not in stale)
        out.append(node)
    return {"state": state(project), "pending": len(jobs), "nodes": out}


# --------------------------------------------------------------------------- the tool `carte`


def offered(project: str) -> bool:
    """`carte` is offered in a conversation of a project whose map is not off and holds at least one node."""
    from . import map_store, store

    if not project or state(project) == OFF or not map_store.ready():
        return False

    with store.LOCK:
        row = store.connection().execute("SELECT 1 FROM map_nodes WHERE project = ? LIMIT 1", (project,)).fetchone()
    return row is not None


def files_indexed(project: str) -> bool:
    """The project's files are in the recall (ADR 0036): `lire_source` can read what `rappeler` cites of them."""
    from . import map_store, project_index, store

    if not project or not project_index.enabled() or not map_store.ready():
        return False
    with store.LOCK:
        row = store.connection().execute("SELECT 1 FROM map_sources WHERE project = ? LIMIT 1", (project,)).fetchone()
    return row is not None


INDEX_TOPICS = 6  # topics named in the index line
INDEX_TOPICS_TINY = 3  # on a window of 4,096 tokens or less
INDEX_TITLES = 200  # characters of their titles


def index_line(project: str, num_ctx=None) -> str:
    """The line of the system prompt that says the project has a map (ADR 0039): the titles of its topics, never a
    summary. '' when `carte` is not offered. Stable while the topics do not change, so the engine keeps its cache."""
    from . import tool_table

    if not offered(project):
        return ""
    with _store_lock():
        rows = (
            _connection()
            .execute(
                "SELECT title FROM map_nodes WHERE project = ? AND level = ? ORDER BY id",
                (project, map_tree.TOPIC),
            )
            .fetchall()
        )
    try:
        tiny = 0 < int(num_ctx or 0) <= tool_table.TINY_WINDOW
    except (TypeError, ValueError):
        tiny = False
    titles = [" ".join(str(row[0] or "").split()) for row in rows if row[0]]
    titles = titles[: INDEX_TOPICS_TINY if tiny else INDEX_TOPICS]
    named = ", ".join(titles)
    if len(named) > INDEX_TITLES:
        named = named[: INDEX_TITLES - 1] + "…"
    if not named:
        named = _t("pas encore de sujet")
    return _t(
        "\n\n# CARTE DU PROJET\nCe projet a une carte (sujets : {}). Ouvre-la avec « carte » ; vérifie un fait avec « lire_source » avant de l'affirmer."
    ).format(named)


def _store_lock():
    from . import store

    return store.LOCK


def _connection():
    from . import store

    return store.connection()


def _line(node: dict) -> str:
    summary = " ".join(str(node["summary"] or "").split())
    if len(summary) > TOOL_SUMMARY:
        summary = summary[: TOOL_SUMMARY - 1] + "…"
    where = ""
    sources = json.loads(node["source_ids"] or "[]")
    if node["level"] == map_tree.PART and sources:
        where = _t(" (messages {} à {})").format(sources[0].get("first"), sources[0].get("last"))
    return "- [%s] %s%s, %s : %s" % (node["id"], node["title"] or "", where, node["updated"][:10], summary)


def tool_text(project: str, ident: str | None = None) -> str:
    """The root of the map (the project and its topics) or a node and its children, in `TOOL_MAX` characters."""
    stored = {node["id"]: node for node in nodes(project)}
    if not stored:
        return _t("Ce projet n'a pas encore de carte : elle se construit au repos quand elle est activée.")
    ident = ident or node_id(map_tree.PROJECT, project, None)
    node = stored.get(ident)
    if node is None:
        return _t("Nœud inconnu : {}. Appelle carte sans argument pour la racine.").format(ident)
    head = "[%s] %s (%s, %s)\n%s" % (node["id"], node["title"], node["level"], node["updated"][:10], node["summary"])
    children = sorted((n for n in stored.values() if n["parent"] == ident), key=lambda n: n["id"])
    if children:
        head += "\n\n" + _t("Contenu (ouvre un nœud avec carte(noeud=<id>)) :")
    text = head
    for child in children:
        line = "\n" + _line(child)
        if len(text) + len(line) > TOOL_MAX - 40:
            text += "\n" + _t("[… {} de plus]").format(len(children) - children.index(child))
            break
        text += line
    return text[:TOOL_MAX]


# --------------------------------------------------------------------------- the runner at rest


def _busy() -> bool:
    """A turn runs, or the scribe writes a sheet."""
    from . import turn_state
    from .agent.scribe import SCRIBE_LOCK  # `agent.scribe` is also a function the package exports: name the module

    return bool(turn_state.snapshot()) or SCRIBE_LOCK.locked()


def _settings_of(project: str) -> dict:
    from . import projects

    return projects.apply_preset(_m.settings(), project)


def _model_state(project: str) -> dict:
    """{in_memory, loaded (names, or None when the engine cannot say), remote} for the model that would summarise."""
    from . import auxiliary_models, engines, loaded_resources
    from .agent.engine import side_choices

    choice = side_choices(_settings_of(project), auxiliary_models.SUMMARIES)[0]
    address = getattr(choice.engine, "address", None)
    remote = callable(address) and not engines.is_local(address())
    in_memory = bool(choice.engine.in_memory(choice.model))
    if choice.engine_id == engines.OLLAMA:
        loaded = [item["nom"] for item in loaded_resources.loaded_ollama()]
    elif choice.engine_id == "llamacpp" and not remote:
        loaded = [item.get("nom", "") for item in loaded_resources.loaded_llamacpp()]
    else:
        loaded = None
    return {"in_memory": in_memory, "loaded": loaded, "remote": remote}


class _PersonChat:
    """chat(messages) -> text through `side_chat`, with the settings of the project (its preset applied)."""

    def __init__(self, project: str):
        from . import auxiliary_models
        from .agent.engine import side_model

        self.settings = _settings_of(project)
        self.model = side_model(self.settings, auxiliary_models.SUMMARIES)

    def __call__(self, messages, temperature=TEMPERATURE):
        from . import auxiliary_models
        from .agent.engine import side_chat

        body = {
            "stream": False,
            "think": False,
            "messages": messages,
            "options": _m.model_options(self.settings, temperature, num_predict=MAX_TOKENS),
        }
        reply = side_chat(self.settings, auxiliary_models.SUMMARIES, body, CALL_TIMEOUT_S)
        return (reply.get("message") or {}).get("content") or ""

    def cold(self, messages):
        """The same call at temperature 0, for the decisions (a JSON answer, ADR 0040)."""
        return self(messages, 0)


class Runner:
    """One job per `tick` at most (see the module). Everything it depends on can be given, for the tests."""

    def __init__(self, clock=time.monotonic, busy=_busy, chat=None, model_state=_model_state):
        self.clock, self.busy, self.chat, self.model_state = clock, busy, chat, model_state
        self.last_busy = clock()
        self.asked: set[str] = set()
        self.last_error = ""
        self.lock = threading.Lock()

    def run_now(self, project: str) -> None:
        with self.lock:
            self.asked.add(project)

    def tick(self) -> Job | None:
        if self.busy():
            self.last_busy = self.clock()
            return None
        with self.lock:
            asked = sorted(self.asked)
        rested = self.clock() - self.last_busy >= IDLE_S
        candidates = asked + [project for project in (projects_on() if rested else []) if project not in asked]
        for project in candidates:
            now = project in asked
            model = self.model_state(project)
            if model["remote"] and not now:
                continue  # the conversations would leave the machine without a request of the person
            if not model["in_memory"] and model["loaded"] != []:
                continue  # another model is in memory (or the engine cannot say): it is never unloaded
            try:
                job = run_one(project, self.chat or _PersonChat(project))
            except (OSError, ValueError, urllib.error.URLError) as error:
                self.last_error = "%s: %r" % (project, error)
                _m.log_event(_t("Carte du projet {} : {}").format(project, repr(error)))
                return None
            if job is None:
                with self.lock:
                    self.asked.discard(project)
                continue
            self.last_error = ""
            return job
        return None


RUNNER: dict = {"runner": None, "thread": None, "stop": threading.Event()}


def run_now(project: str) -> None:
    """The person asked: the next tick takes this project's jobs without waiting for the rest."""
    runner = RUNNER["runner"]
    if runner is not None:
        runner.run_now(project)


def start() -> None:
    """Start the runner's thread (`startup.start_server`); a second call keeps the thread that runs, a call after a close
    starts a new one."""
    thread = RUNNER["thread"]
    if thread is not None and thread.is_alive() and not RUNNER["stop"].is_set():
        return
    RUNNER["runner"] = Runner()
    stop = RUNNER["stop"] = threading.Event()

    def loop():
        while not stop.wait(TICK_S):
            try:
                while RUNNER["runner"].tick() is not None and not stop.is_set():
                    pass
            except Exception as error:  # noqa: BLE001 — the runner never stops Lutin
                _m.log_event(_t("Carte des projets : {}").format(repr(error)))

    RUNNER["thread"] = threading.Thread(target=loop, daemon=True, name="carte-projets")
    RUNNER["thread"].start()


def _close():
    RUNNER["stop"].set()
    thread = RUNNER["thread"]
    return [thread] if thread is not None else []


_context.register(__name__, RUNNER, initial=True, close=_close)
