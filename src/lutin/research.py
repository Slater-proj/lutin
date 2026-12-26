"""A deep research (ADR 0063): a question, a plan the person can change, pages read one after the other, a report whose every sentence says
where it comes from, and a check of what was written.

A small model that is given a long task forgets it on the way. So Python holds the thread here, and the model does one
small thing at a time (`research_steps`). Each page read, each part written and each claim checked is saved at once: a
stop, a restart or a power cut loses one step, never the research. It runs on the model of this machine or of a machine
near it; what leaves is what the person sees on the card: the search words and the addresses of the pages.

The report is a creation of the conversation (ADR 0062). Nothing is added to the conversation before it is written.
"""

from __future__ import annotations

import copy
import json
import re
import secrets
import threading
import time
from datetime import datetime

from . import app_context as _context
from . import creations, engine_capabilities, gate, offline, passages, turn_runner, turn_secrets, web, web_search
from . import research_steps as steps
from .core_proxy import lazy_core as _m
from .i18n import t as _t

# depth -> how far it goes: parts of the plan, pages, minutes of reading, searches for one part, claims checked
DEPTHS = {
    "quick": {"parts": 3, "pages": 10, "minutes": 10, "rounds": 1, "checks": 15},
    "normal": {"parts": 5, "pages": 25, "minutes": 30, "rounds": 2, "checks": 40},
    "full": {"parts": 7, "pages": 60, "minutes": 90, "rounds": 3, "checks": 90},
}
PER_SITE = 3  # pages of one site: a report that rests on one site only is not a research
TOGETHER = 4  # pages read at the same time
KEPT = 1500  # characters kept of one page, word for word
PAGE_S = 40  # for one group of pages
MODEL_S = 300  # the first piece can wait for the model to be loaded
MOST_ERRORS = 3  # refusals of the engine in a row
RE_ID = re.compile(r"^[0-9a-f]{8}$")
ACTIVE = ("planning", "searching", "writing", "checking")
OPEN = (*ACTIVE, "plan", "paused", "stopped", "failed")

HELD: dict = {}  # id -> state, for what runs and for the temporary chats
RUN: dict = {}  # "id", "stop", "thread": one research at a time, the machine has one model at work
_READY = {}  # the connection whose tables were looked for
_LOCK = threading.RLock()


class ResearchError(ValueError):
    """`code`: `not_found`, `invalid`, `busy` (another one runs), `wrong_state`."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class _Stopped(Exception):  # noqa: N818 — not an error: the person paused or stopped it
    pass


class _GiveWay(Exception):  # noqa: N818 — someone talks to Lutin: their answer comes first
    pass


# --- what is kept
def _database():
    from . import store

    connection = store.ready()
    if _READY.get("connection") is not connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS researches (id TEXT PRIMARY KEY, conversation TEXT NOT NULL, creation TEXT NOT NULL DEFAULT '',"
            " updated TEXT NOT NULL, state TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS researches_by_conversation ON researches (conversation, updated)"
        )
        _READY["connection"] = connection
    return connection


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _save(state):
    """Writes the state, unless the conversation is a temporary one: that one never reaches the disk."""
    from . import storage, store

    state["updated"] = _now()
    HELD[state["id"]] = state
    if storage.is_temporary(state["conversation"]) or not _m.conv_exists(state["conversation"]):
        return
    with store.LOCK:
        _database().execute(
            "INSERT INTO researches (id, conversation, creation, updated, state) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET creation = excluded.creation, updated = excluded.updated, state = excluded.state",
            (
                state["id"],
                state["conversation"],
                state["creation"],
                state["updated"],
                json.dumps(state, ensure_ascii=False),
            ),
        )


def _woken(state):
    """A research that was running when Lutin stopped: it waits for the person, where it was."""
    if state["state"] in ACTIVE and RUN.get("id") != state["id"]:
        planned = bool(state["parts"])
        state.update(state="paused" if planned else "failed", why="restart" if planned else "")
        if not planned:
            state["error"] = _t("Lutin s'est arrêté pendant la préparation du plan.")
    return state


def _read(ident):
    from . import store

    if isinstance(ident, str) and RE_ID.match(ident):
        with _LOCK:
            if ident in HELD:
                return _woken(HELD[ident])
            with store.LOCK:
                row = _database().execute("SELECT state FROM researches WHERE id = ?", (ident,)).fetchone()
            if row:
                HELD[ident] = _woken(json.loads(row[0]))
                return HELD[ident]
    raise ResearchError("not_found", _t("Cette recherche n'existe plus."))


def _one(column, value):
    from . import store

    with store.LOCK:
        row = (
            _database()
            .execute(f"SELECT id FROM researches WHERE {column} = ? ORDER BY rowid DESC LIMIT 1", (value,))
            .fetchone()
        )
    if row:
        return row[0]
    held = [s for s in list(HELD.values()) if s[column] == value]  # of a temporary chat: nowhere else
    return max(held, key=lambda s: s["created"])["id"] if held else None


def view(ident, whole=True):
    """What the page is given. `whole` false: without the passages, for the card that asks every second."""
    with _LOCK:
        state = copy.deepcopy(_read(ident))
    if state["state"] in ACTIVE and state.get("began"):
        state["seconds"] += time.time() - state["began"]
    state["seconds"] = round(state["seconds"])
    state.pop("began", None)
    state["limits"] = DEPTHS[state["depth"]]
    if not whole:
        for page in state["pages"]:
            page.pop("text", None)
        for part in state["parts"]:
            part["written"] = bool(part.pop("text", ""))
    return state


def of_conversation(conversation):
    """The last research of a conversation, or None once the person has put its card away."""
    ident = _one("conversation", conversation)
    found = ident and view(ident, whole=False)
    return found if found and not found["closed"] else None


def of_creation(creation):
    """The id of the research a report comes from, "" for any other creation."""
    return _one("creation", creation) or "" if creation else ""


def forget_conversation(conversation):
    from . import store

    with _LOCK:
        for ident in [i for i, s in HELD.items() if s["conversation"] == conversation]:
            _halt(ident)
            HELD.pop(ident, None)
    with store.LOCK:
        _database().execute("DELETE FROM researches WHERE conversation = ?", (conversation,))


def remove(ident):
    from . import store

    _read(ident)
    with _LOCK:
        _halt(ident)
        HELD.pop(ident, None)
    with store.LOCK:
        _database().execute("DELETE FROM researches WHERE id = ?", (ident,))


# --- what the person asks for
def _halt(ident):
    if RUN.get("id") == ident:
        RUN["stop"].set()
        RUN.clear()


def _sources(conversation, r, wanted):
    """What may be read: the web unless it is off for the conversation or the machine is offline, the files of the project."""
    from . import project_index, projects

    project = projects.of_conversation_id(conversation)
    found = projects.get(project) if project else None
    documents = bool(found and found["folders"] and project_index.enabled())
    can = {"web": bool(r.get("web", True)) and not offline.is_active(), "documents": documents}
    chosen = {name: can[name] and (wanted.get(name, True) if isinstance(wanted, dict) else True) for name in can}
    if not any(chosen.values()):
        raise ResearchError(
            "invalid",
            _t("Rien à lire : le web est coupé et cette conversation n'a pas de projet avec des documents indexés."),
        )
    return chosen


def start(conversation, question, depth="normal", sources=None, direct=False):
    """A new research: the plan is prepared, then waits for the person (`direct`: it goes on by itself)."""
    question = str(question or "").strip()
    if not question or len(question) > steps.QUESTION_MAX:
        raise ResearchError("invalid", _t("Pose une question de {} caractères au plus.").format(steps.QUESTION_MAX))
    if depth not in DEPTHS:
        raise ResearchError("invalid", _t("Profondeur inconnue."))
    r = _m.apply_options(_m.settings(), conversation)
    _near(r)
    before = _one("conversation", conversation)
    state = {
        "id": secrets.token_hex(4),
        "conversation": conversation,
        "question": question,
        "title": question[:110],
        "depth": depth,
        "sources": _sources(conversation, r, sources),
        "direct": bool(direct),
        "state": "planning",
        "why": "",
        "error": "",
        "notes": [],
        "parts": [],
        "pages": [],
        "summary": "",
        "now": "",
        "preview": "",
        "creation": "",
        "closed": False,
        "seconds": 0.0,
        "read_seconds": 0.0,
        "created": _now(),
        "updated": _now(),
    }
    _launch(state, _plan)
    if before:
        with _LOCK:
            old = _read(before)
            if not old["creation"]:
                remove(before)  # a plan left there: the new question takes its place
    return view(state["id"], whole=False)


def _free(ident):
    """One research at a time: asked before anything of `ident` changes."""
    running = RUN.get("id")
    if running and running != ident and RUN["thread"].is_alive():
        raise ResearchError("busy", _t("Une autre recherche est en cours : attends sa fin ou mets-la en pause."))


def _launch(state, work):
    with _LOCK:
        _free(state["id"])
        _halt(state["id"])
        stop = threading.Event()
        thread = threading.Thread(target=_guarded, args=(state, work, stop), daemon=True, name="research")
        RUN.update(id=state["id"], stop=stop, thread=thread)
        state.update(error="", why="", began=time.time())
        _save(state)
        thread.start()


def act(ident, action, parts=None):
    """`start` (with the plan as the person left it), `pause`, `resume`, `finish` (write with what was read), `stop`, `close` (put the card
    away)."""
    with _LOCK:
        state = _read(ident)
        now = state["state"]
        allowed = {
            "start": ("plan",),
            "pause": ACTIVE,
            "resume": ("paused", "stopped", "failed"),
            "finish": ("searching", "paused", "stopped", "failed"),
            "stop": (*ACTIVE, "paused"),
            "close": (*OPEN, "done"),
        }
        if now not in allowed.get(action, ()):
            raise ResearchError("wrong_state", _t("Cette recherche a changé d'état : regarde où elle en est."))
        if action in ("start", "resume", "finish"):
            _free(ident)
        if action == "start":
            plan = steps.clean_plan(parts, steps.PARTS_MAX) if parts is not None else state["parts"]
            if not plan:
                raise ResearchError("invalid", _t("Garde au moins une question."))
            state["parts"] = [_part(p) for p in plan]
            state["state"] = "searching"
            _launch(state, _run)
        elif action in ("pause", "stop", "close"):
            running = now in ACTIVE
            _halt(ident)
            if running:
                _count_time(state)
            if action == "close":
                state["closed"] = True
            if running or action == "stop":
                state.update(state="paused" if action == "pause" else "stopped", now="", preview="")
            _save(state)
        else:
            if action == "finish":
                if not state["pages"]:
                    raise ResearchError("invalid", _t("Rien n'a encore été lu : il n'y a rien à écrire."))
                for part in state["parts"]:
                    part["read"] = True
            else:
                _again(state)
            state["closed"] = False
            state["state"] = "searching" if state["parts"] else "planning"
            _launch(state, _run if state["parts"] else _plan)
    return view(ident, whole=False)


def _part(plan):
    return {
        "question": plan["question"],
        "query": plan["query"],
        "searches": [],
        "read": False,
        "text": "",
        "checks": [],
        "checked": False,
    }


def _again(state):
    """A research that found nothing starts afresh when the person tries again: what was searched is searched again, and
    what the model could not write from the pages is asked again."""
    if not state["pages"]:
        state.update(notes=[], read_seconds=0.0)
        for part in state["parts"]:
            part.update(read=False, searches=[])
    if not any(part["text"] for part in state["parts"]):
        for part in state["parts"]:
            part.pop("empty", None)


def _count_time(state):
    if state.get("began"):
        state["seconds"] += time.time() - state["began"]
        state["began"] = None


# --- the work
def _guarded(state, work, stop):
    from . import storage

    r = _m.apply_options(_m.settings(), state["conversation"])
    try:
        told = []
        if not _m.check_before_request(
            r, lambda event: told.append(str(event.get("texte") or "")), state["conversation"], stop
        ):
            _check(stop)
            raise ValueError(" ".join(told) or _t("Pas assez de mémoire pour ce modèle."))
        work(state, r, stop)
        with _LOCK:
            _check(stop)
            _count_time(state)
            state.update(now="", preview="")
            _save(state)
            _halt(state["id"])
            if state["state"] == "done" and not storage.is_temporary(state["conversation"]):
                HELD.pop(state["id"], None)  # the database has it
        if state["state"] == "plan" and state["direct"]:
            act(state["id"], "start")
    except _Stopped:
        pass  # `act` wrote what the state is now
    except Exception as error:  # noqa: BLE001 — told on the card, with what was read kept
        _m.log_event(f"Recherche approfondie : {error!r}")
        with _LOCK:
            if stop.is_set():
                return
            _count_time(state)
            state.update(state="failed", error=str(error)[:300] or error.__class__.__name__, now="", preview="")
            _save(state)
            _halt(state["id"])


def _check(stop):
    if stop.is_set():
        raise _Stopped


def _keep(state, stop, /, **changes):
    """Saves a step, unless the person paused or stopped the research while it was done."""
    with _LOCK:
        _check(stop)
        state.update(changes)
        _save(state)


def _near(r):
    from . import agent
    from .agent.engine import is_near

    engine = agent.current_engine(r)
    if not is_near(engine):
        raise ResearchError(
            "invalid",
            _t("La recherche approfondie demande un modèle de cette machine : le moteur choisi est en ligne."),
        )
    return engine


def _ask(r, messages, room, stop, temperature=0.2, told=None, form=None):
    """The answer of the model, held to the JSON `form` when its engine can. A person who talks to Lutin goes first: what was being written is asked again after."""
    while True:
        while _m.ACTIVE_TURNS:
            _check(stop)
            time.sleep(0.2)
        try:
            answer = _asked(r, messages, room, stop, temperature, told, form)
            _check(stop)
            return answer
        except _GiveWay:
            continue


def _asked(r, messages, room, stop, temperature, told, form):
    engine = _near(r)
    body = {
        "model": r["modele"],
        "stream": True,
        "think": False,
        "options": _m.model_options(r, temperature, num_predict=room),
        "messages": messages,
    }
    if form and engine_capabilities.of(engine).grammar == engine_capabilities.YES:
        body["format"] = form
    text = ""
    with gate.chat_stream(engine, body, MODEL_S, gate.of_settings(r, gate.BACKGROUND)) as stream:
        for piece in stream:
            _check(stop)
            if _m.ACTIVE_TURNS:
                raise _GiveWay
            if piece.get("error"):
                raise ValueError(str(piece["error"])[:300])
            text += (piece.get("message") or {}).get("content") or ""
            if told is not None:
                told(text)
            if piece.get("done"):
                break
    return text


def _room(r):
    """Characters of extracts that leave room for the instructions and the answer in the window of the model."""
    return max(3_000, min(24_000, int((r["num_ctx"] - 1_600) * 2.4)))


def _plan(state, r, stop):
    limit = DEPTHS[state["depth"]]["parts"]
    answer = _ask(r, steps.plan_messages(state["question"], limit), 700, stop, form=steps.plan_form(limit))
    title, parts = steps.read_plan(answer, state["question"], limit)
    _keep(state, stop, title=title, parts=[_part(p) for p in parts], state="plan")


def _run(state, r, stop):
    limits = DEPTHS[state["depth"]]
    share = max(2, -(-limits["pages"] // len(state["parts"])))
    for part in state["parts"]:
        if not part["read"]:
            _keep(state, stop, state="searching")
            _read_part(state, part, r, stop, limits, share)
            part["read"] = True
            _keep(state, stop)
    if not state["pages"]:
        raise ValueError(
            state["notes"][-1]
            if state["notes"]
            else _t("Aucune page lisible ne répond à cette question. Essaie avec d'autres mots.")
        )
    for number, part in enumerate(state["parts"], 1):
        if not part["text"] and not part.get("empty"):
            _keep(state, stop, state="writing", now=part["question"], preview="")
            _write_part(state, number, part, r, stop)
            _keep(state, stop, preview="")
    if not any(part["text"] for part in state["parts"]):
        raise ValueError(_t("Les pages lues ne répondent pas à la question. Essaie avec d'autres mots."))
    _check_parts(state, r, stop, limits["checks"])
    if not state["summary"]:
        _keep(state, stop, state="writing", now=_t("L'essentiel"))
        _summarise(state, r, stop)
    _publish(state, stop)


# --- reading
def _text_of(url):
    """(address, title, text) of a page, a text or a PDF."""
    final, kind, raw = web.cached_page(url)
    if "html" in kind or raw.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        text, title, _ = web.html_page_text(raw, final)
        return final, title, text
    if kind == "application/pdf" or kind.startswith("text/"):
        return final, "", raw
    return final, "", ""


def _page(item, asked):
    """What a result holds on the question, word for word, or None when it holds nothing on it."""
    final, title, text = _text_of(item["url"])
    cut = passages.pieces(text)
    if not passages.ranked(cut, asked):
        return None
    return {
        "url": final,
        "title": turn_secrets.mask(" ".join((title or item["titre"]).split())[:160]),
        "site": web_search.domain(final),
        "date": item.get("date", ""),
        "text": passages.best(text, asked, KEPT),
    }


def _read_part(state, part, r, stop, limits, share):
    if state["sources"]["documents"]:
        _read_documents(state, part, stop)
    if not state["sources"]["web"]:
        return
    query, index = part["query"], state["parts"].index(part)
    # what was read before a pause counts
    mine = sum(1 for page in state["pages"] if page["part"] == index and page["url"])
    for turn in range(limits["rounds"]):
        spent = state["read_seconds"] >= limits["minutes"] * 60
        if not query or mine >= share or len(state["pages"]) >= limits["pages"] or spent:
            break
        if query not in part["searches"]:
            mine = _search(state, part, query, mine, stop, limits, share)
        elif turn:
            break
        web_pages = [page for page in _pages_of(state, part) if page["url"]]
        if turn + 1 < limits["rounds"] and mine and web_pages:
            # The answer becomes a search on the web: the model that writes it sees no document of the project.
            asking = steps.gap_messages(state["question"], part["question"], steps.extracts(web_pages, _room(r)))
            query = steps.read_gap(_ask(r, asking, 160, stop, form=steps.GAP_FORM))


def _search(state, part, query, mine, stop, limits, share):
    """Searches and reads what is found; returns how many pages the part has. The search counts once its pages are read:
    a pause in between does it again, without the pages it has."""
    _keep(state, stop, now=query)
    found, reasons = web.search_results(query, 10)
    if not found and reasons:
        state["notes"] = [*state["notes"], _t("Recherche sans réponse : {}").format(" ; ".join(reasons)[:200])][-5:]
    seen = {web_search.key_of_duplicate(page["url"]) for page in state["pages"] if page["url"]}
    found = [item for item in found if web_search.key_of_duplicate(item["url"]) not in seen]
    goal = min(share, mine + max(2, -(-share // limits["rounds"])))
    while found and mine < goal and len(state["pages"]) < limits["pages"]:
        _check(stop)
        began = time.time()
        group = []
        sites = {}
        for page in state["pages"]:
            sites[page["site"]] = sites.get(page["site"], 0) + 1
        while found and len(group) < min(TOGETHER, goal - mine + 1):
            item = found.pop(0)
            site = web_search.domain(item["url"])
            if sites.get(site, 0) < PER_SITE:
                sites[site] = sites.get(site, 0) + 1
                group.append(item)
        asked = part["question"] + " " + query
        _keep(state, stop, now=", ".join(web_search.domain(item["url"]) for item in group) or query)
        read = web.parallel_excerpts([item["url"] for item in group], _reader(group, asked), PAGE_S)
        _check(stop)
        for place in sorted(read):
            if len(state["pages"]) < limits["pages"]:
                _add(state, part, read[place])
                mine += 1
        state["read_seconds"] += time.time() - began
        _keep(state, stop)
    part["searches"].append(query)
    _keep(state, stop)
    return mine


def _reader(group, asked):
    items = {item["url"]: item for item in group}

    def read(url):
        try:
            return _page(items[url], asked)
        except (_m.ToolError, OSError, ValueError):
            return None

    return read


def _read_documents(state, part, stop):
    from . import project_index

    _keep(state, stop, now=_t("Documents du projet"))
    found, _ = project_index.recall_passages(state["conversation"], part["question"] + " " + part["query"], 4)
    known = {(page["title"], page["text"]) for page in state["pages"]}
    for passage in found:
        m = passage["m"]
        title, text = f"{m['source']} ({m['titre']})", turn_secrets.mask(m["texte"][:KEPT])
        if (title, text) not in known:
            _add(state, part, {"url": "", "title": title, "site": _t("document du projet"), "date": "", "text": text})
    _keep(state, stop)


def _add(state, part, page):
    number = max((p["n"] for p in state["pages"]), default=0) + 1
    state["pages"] = [*state["pages"], {"n": number, "part": state["parts"].index(part), **page}]


def _pages_of(state, part):
    """The pages read for a part, then those read for the others that also speak of it."""
    index = state["parts"].index(part)
    own = [page for page in state["pages"] if page["part"] == index]
    others = [page for page in state["pages"] if page["part"] != index]
    close = sorted(others, key=lambda p: -steps.closeness(part["question"], p["text"]))
    return own + [page for page in close[:3] if steps.closeness(part["question"], page["text"]) >= 0.5]


# --- writing and checking
def _write_part(state, number, part, r, stop):
    pages = _pages_of(state, part)
    given = steps.extracts(pages, _room(r))
    shown = [page["n"] for page in pages if f"[{page['n']}] " in given]

    def told(text):
        state["preview"] = steps.plain(text)[-600:].replace("#", "").replace("*", "")

    text = ""
    if given:
        answer = _ask(r, steps.section_messages(state["question"], part["question"], given), 900, stop, 0.3, told)
        read = [page for page in pages if page["n"] in shown]
        text = steps.attribute(
            steps.clean_section(answer, shown), steps.held(read), state["question"] + " " + part["question"]
        )
        text = turn_secrets.mask(text)
    part.update(text=text, empty=not text, checks=[], checked=False)
    _keep(state, stop)


def _check_parts(state, r, stop, most):
    by_number = {page["n"]: page for page in state["pages"]}
    left = most - sum(len(part["checks"]) for part in state["parts"])
    for part in state["parts"]:
        if part["checked"] or not part["text"]:
            continue
        _keep(state, stop, state="checking", now=part["question"])
        done = {check["claim"] for check in part["checks"]}
        for claim, cited in steps.claims(part["text"]):
            if left <= 0 or claim in done or not cited:
                continue
            read = [by_number[n] for n in cited if n in by_number]
            text = "\n\n".join(page["text"] for page in read)
            word = ""
            if steps.figures_found(claim, text):  # a figure that is not there is enough to say no
                word = _ask(r, steps.check_messages(claim, steps.extracts(read, _room(r))), 8, stop, 0.0)
            check = {
                "claim": claim,
                "sources": cited,
                "verdict": steps.verdict(claim, text, word),
                "sites": len({page["site"] for page in read}),
            }
            part["checks"] = [*part["checks"], check]
            left -= 1
            _keep(state, stop)
        part["checked"] = True
        _keep(state, stop)


def _summarise(state, r, stop):
    written = "\n\n".join(part["question"] + "\n" + part["text"] for part in state["parts"] if part["text"])
    allowed = steps.numbers(written)
    answer = _ask(r, steps.summary_messages(state["question"], written[: _room(r)]), 500, stop)
    read = [page for page in state["pages"] if page["n"] in allowed]
    _keep(
        state,
        stop,
        summary=turn_secrets.mask(
            steps.attribute(steps.clean_section(answer, allowed), steps.held(read), state["question"])
        ),
    )


def _publish(state, stop):
    """The report becomes a creation, and the conversation gets the question and the main points."""
    text, known = steps.report(state, datetime.now().strftime("%d/%m/%Y"))
    conversation = state["conversation"]
    held = _m.conv_read(conversation)
    while True:
        _check(stop)
        try:
            seat = turn_runner.reserve(held)
            break
        except turn_runner.TurnRefused:
            time.sleep(0.5)
    with seat, _LOCK:
        _check(stop)
        for page in state["pages"]:
            page["cited"] = known.get(page["n"], 0)
        ident = creations.create(conversation, "document", state["title"], text, "lutin", _t("Recherche approfondie"))
        conv = _m.conv_read(conversation)
        said = creations.told(ident, 1, state["title"])
        call = {"function": {"name": "creation", "arguments": {"titre": state["title"], "type": "document"}}}
        points = steps.spoken(state["summary"]) or _t("Le rapport est prêt.")
        conv["messages"] += [
            {"role": "user", "content": state["question"]},
            {"role": "assistant", "content": "", "tool_calls": [call]},
            {"role": "tool", "tool_name": "creation", "content": said},
            {"role": "assistant", "content": points},
        ]
        if not conv.get("titre"):
            conv["titre"] = state["title"][:120]
        _m.conv_write(conv)
        state.update(state="done", creation=ident, closed=True)
        _save(state)


def _close():
    with _LOCK:
        thread = RUN.get("thread")
        if RUN:
            RUN["stop"].set()
        RUN.clear()
        HELD.clear()
        _READY.clear()
    return [thread] if thread else []


_context.register(__name__, RUN, HELD, _READY, close=_close)
