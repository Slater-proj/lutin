"""Heartbeats (V2 RUNTIME-021, ADR 0025 point 3): a periodic check inside an EXISTING conversation, only when it is idle.

A heartbeat asks the model, every so often, to look at a short checklist and say whether anything needs the person's attention.
Most of the time nothing does: the answer is the token `HEARTBEAT_OK`, and the exchange is taken out of the conversation again,
as if it had not happened. When something does, the model's words stay in the conversation, where the person finds them.

It is not a cron job (a new request at a fixed time, in a conversation of its own), not a goal (an objective pursued until a judge
says it is done) and not a mission (a brief carried out by itself): it has no objective to reach, it only looks, in a session that
already exists, and it never starts anything by itself.

The rules:
- OFF BY DEFAULT: a heartbeat is created disabled, and nothing runs until the person enables it, one conversation at a time;
- only when the session is IDLE: no turn running in the conversation, no message waiting for it, and nothing written in it for
  `idle_min` minutes. A heartbeat never takes a seat a person is about to take;
- the person comes first: a message that arrives while a heartbeat turn runs stops it (it yields: the turn is undone), and a
  heartbeat never queues ahead of a message;
- missed ticks COALESCE: after Lutin was off, or a session busy for hours, ONE heartbeat runs when it can, never one per missed
  period; the count of ticks it stands for is in its history. The next one is a full period later;
- unattended, so READ-ONLY: its turn is `read_only` as a scheduled task's (SECURITY-014, `identity="heartbeat"`); nothing is
  written or run, whatever the conversation's own options say;
- a heartbeat turn is short: it stops by itself after `TURN_MAX_S` seconds.

It is a row of kind `heartbeat` in the task table (state `paused` while disabled, `pending` when enabled, `running` during a tick),
with a `tick` event for every tick and its outcome (`ok`, `attention`, `yielded`, `timeout`, `error`, `conversation_missing`).
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from datetime import datetime

from . import app_context as _context
from . import storage, tasks, turn_runner
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

TOKEN = "HEARTBEAT_OK"
EVERY_DEFAULT_MIN = 30
EVERY_MIN, EVERY_MAX = 5, 1440
IDLE_DEFAULT_MIN = 10
IDLE_MIN, IDLE_MAX = 1, 1440
MAX_CHECKLIST = 2000
MAX_HEARTBEATS = 10
HISTORY_KEPT = 10
TURN_MAX_S = 120
OK_MAX_CHARS = 300  # an answer with the token and more than this is something to read
PERIOD = 30
RE_ID = re.compile(r"^heartbeat-[a-f0-9]{8}$")
LOCK = threading.RLock()
ALIVE = {"fil": None, "stop": threading.Event(), "stops": {}}


class HeartbeatError(ValueError):
    """A refused change. `code`: invalid, not_found, conflict, tasks_not_migrated."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _now():
    return time.time()


def _iso(stamp):
    return datetime.fromtimestamp(stamp).isoformat(timespec="seconds") if stamp else ""


def _need_table():
    if not tasks.available():
        raise HeartbeatError(
            "tasks_not_migrated",
            _t("Les battements attendent la mise à jour des données (M-3) : rien n'a été changé."),
        )


# --- Storage
def read():
    """The heartbeats, as stored (empty before the data migration M-3)."""
    if not tasks.available():
        return []
    return [dict(r, kind="heartbeat") for r in tasks.records("heartbeat") or [] if isinstance(r, dict) and r.get("id")]


def _write(items):
    tasks.save("heartbeat", items)


def row_id(record):
    return tasks.task_id("heartbeat", record["id"])


def find(ident):
    return next((h for h in read() if row_id(h) == str(ident or "")), None)


def view(record):
    """A heartbeat as the API shows it."""
    return {
        "id": row_id(record),
        "conversation": record["conversation"],
        "title": record.get("title", ""),
        "enabled": bool(record.get("enabled")),
        "state": record["state"],
        "every_minutes": record["every_min"],
        "idle_minutes": record["idle_min"],
        "checklist": record["checklist"],
        "next_tick": _iso(record.get("due_at")) if record.get("enabled") else "",
        "last_tick": _iso(record.get("last_run")),
        "last_outcome": record.get("last_outcome", ""),
        "runs": int(record.get("runs") or 0),
        "history": list(record.get("history") or []),
        "created": record.get("created", ""),
    }


# --- Creating and changing
def _int(value, name, low, high, default):
    value = default if value is None else value
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise HeartbeatError(
            "invalid", _t("Valeur invalide pour « {} » (attendu : {}).").format(name, _t("{} à {}").format(low, high))
        )
    return value


def _checklist(value):
    if value is None:
        return _t(
            "Regarde s'il y a quelque chose qui demande l'attention de la personne : ce qu'on attendait de toi dans cette conversation, un travail resté en suspens, une échéance. Tu peux lire, jamais écrire ni lancer de commande."
        )
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_CHECKLIST:
        raise HeartbeatError(
            "invalid",
            _t("La liste de vérifications est un texte de {} caractères au plus.").format(MAX_CHECKLIST),
        )
    return " ".join(value.split())


def _check_conversation(ident):
    if not isinstance(ident, str) or not storage.conv_exists(ident):
        raise HeartbeatError("not_found", _t("Cette conversation n'existe pas."))
    return _m.conv_read(ident)


def create(conversation, every_minutes=None, idle_minutes=None, checklist=None, enabled=False):
    """A heartbeat for an existing conversation; returns its record. DISABLED unless `enabled` is true (the person says so,
    for this conversation); the first tick is one period after it is enabled."""
    _need_table()
    conv = _check_conversation(conversation)
    if enabled is not True and enabled is not False:
        raise HeartbeatError(
            "invalid", _t("Valeur invalide pour « {} » (attendu : {}).").format("enabled", "true, false")
        )
    record = {
        "id": secrets.token_hex(4),
        "kind": "heartbeat",
        "title": str(conv.get("titre") or "")[:120],
        "conversation": conversation,
        "enabled": enabled,
        "every_min": _int(every_minutes, "every_minutes", EVERY_MIN, EVERY_MAX, EVERY_DEFAULT_MIN),
        "idle_min": _int(idle_minutes, "idle_minutes", IDLE_MIN, IDLE_MAX, IDLE_DEFAULT_MIN),
        "checklist": _checklist(checklist),
        "created": datetime.now().isoformat(timespec="seconds"),
        "runs": 0,
        "history": [],
        "last_run": 0,
        "last_outcome": "",
    }
    with LOCK:
        items = read()
        if any(h["conversation"] == conversation for h in items):
            raise HeartbeatError("conflict", _t("Cette conversation a déjà un battement."))
        if len(items) >= MAX_HEARTBEATS:
            raise HeartbeatError("invalid", _t("{} battements au plus.").format(MAX_HEARTBEATS))
        _arm(record, _now())
        _write([*items, record])
    return record


def _arm(record, now):
    """Enabled: due one period from `now`, state `pending`. Disabled: no tick, state `paused`."""
    record["state"] = "pending" if record["enabled"] else "paused"
    record["due_at"] = now + record["every_min"] * 60 if record["enabled"] else 0


def change(ident, fields):
    """Changes `enabled`, `every_minutes`, `idle_minutes` or `checklist`; what is not named stays. Enabling arms the next tick
    one period away (never at once); changing the period re-arms it. Returns the record."""
    _need_table()
    allowed = ("enabled", "every_minutes", "idle_minutes", "checklist")
    if not fields or set(fields) - set(allowed):
        raise HeartbeatError("invalid", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    with LOCK:
        items = read()
        record = next((h for h in items if row_id(h) == ident), None)
        if record is None:
            raise HeartbeatError("not_found", _t("Ce battement n'existe plus."))
        if "enabled" in fields and not isinstance(fields["enabled"], bool):
            raise HeartbeatError(
                "invalid", _t("Valeur invalide pour « {} » (attendu : {}).").format("enabled", "true, false")
            )
        rearm = False
        if "every_minutes" in fields:
            record["every_min"] = _int(fields["every_minutes"], "every_minutes", EVERY_MIN, EVERY_MAX, None)
            rearm = True
        if "idle_minutes" in fields:
            record["idle_min"] = _int(fields["idle_minutes"], "idle_minutes", IDLE_MIN, IDLE_MAX, None)
        if "checklist" in fields:
            record["checklist"] = _checklist(fields["checklist"])
        if "enabled" in fields:
            rearm = rearm or fields["enabled"] != record["enabled"]
            record["enabled"] = fields["enabled"]
        if rearm and record["state"] != "running":
            _arm(record, _now())
        _write(items)
        tasks.note("heartbeat", record["id"], "edited", {"fields": sorted(fields)})
        return record


def remove(ident):
    _need_table()
    with LOCK:
        items = read()
        if all(row_id(h) != ident for h in items):
            raise HeartbeatError("not_found", _t("Ce battement n'existe plus."))
        stop = ALIVE["stops"].get(ident)
        if stop is not None:
            stop.set()
        _write([h for h in items if row_id(h) != ident])
    return ident


def history(ident):
    if find(ident) is None:
        raise HeartbeatError("not_found", _t("Ce battement n'existe plus."))
    return tasks.events(ident)


# --- Idle
def last_activity(conv):
    """When the conversation last had a message (epoch seconds), 0 when it has none that carries a time."""
    for message in reversed(conv.get("messages") or []):
        stamp = message.get("ts")
        if stamp:
            try:
                return datetime.fromisoformat(stamp).timestamp()
            except ValueError:
                continue
    for key in ("maj", "date"):
        try:
            return datetime.fromisoformat(str(conv.get(key) or "")).timestamp()
        except ValueError:
            continue
    return 0


def idle(record, conv, now):
    """True when the session is idle: no turn running in it, no message waiting for it, nothing written for `idle_min`
    minutes."""
    ident = conv["id"]
    if ident in turn_runner.active() or turn_runner.waiting(ident):
        return False
    return now - last_activity(conv) >= record["idle_min"] * 60


# --- A tick
def prompt(record):
    return _t(
        "BATTEMENT : vérification périodique de cette conversation (personne n'a écrit depuis {} minutes au moins). {} Si rien ne demande l'attention de la personne, réponds seulement {}. Sinon, dis en quelques mots ce qui la demande."
    ).format(record["idle_min"], record["checklist"], TOKEN)


def is_ok(reply):
    """True for an answer that says nothing needs attention: the token, with at most a few words around it."""
    text = str(reply or "")
    return TOKEN in text.upper().replace(" ", "_").replace("*", "") and len(text.strip()) <= OK_MAX_CHARS


def _follower(conversation, stop, state, started):
    """The event function of the turn: it stops the turn when a message of the person is waiting for the conversation (the
    person comes first) or when the turn has lasted too long."""

    def emit(event):
        if state["stopped"]:
            return
        if turn_runner.waiting(conversation):
            state["yielded"] = True
            state["stopped"] = True
            stop.set()
        elif _now() - started > TURN_MAX_S:
            state["timeout"] = True
            state["stopped"] = True
            stop.set()

    return emit


def _undo(conversation, before_count, last_before):
    """Takes the heartbeat's exchange out of the conversation again (only when the messages before it are the ones we saw:
    a conversation that moved meanwhile is left as it is). Returns True when it was undone."""
    try:
        conv = _m.conv_read(conversation)
    except (ValueError, OSError):
        return False
    messages = conv.get("messages") or []
    if len(messages) < before_count or (before_count and messages[before_count - 1] != last_before):
        return False
    conv["messages"] = messages[:before_count]
    storage.conv_write_as_is(conv)
    return True


def _notify(record, text):
    try:
        from . import addons

        if addons.actif("telegram"):
            from . import addons_telegram

            addons_telegram.notify_owners("💓 " + (record.get("title") or "") + " — " + text)
    except Exception as error:  # noqa: BLE001 (a failed notification never disturbs the conversation)
        _m.log_event(f"Battement : notification impossible ({error!r}).")


def _finish(ident, outcome, now, missed, text=""):
    """Writes the result of a tick: the outcome, the history, the next tick a full period away (a missed tick is never made
    up), the state back to `pending`."""
    with LOCK:
        items = read()
        record = next((h for h in items if row_id(h) == ident), None)
        if record is None:
            return
        record["last_run"], record["last_outcome"], record["runs"] = now, outcome, int(record.get("runs") or 0) + 1
        record["history"] = [
            *list(record.get("history") or []),
            {"time": _iso(now), "outcome": outcome, "missed": missed, **({"text": text[:200]} if text else {})},
        ][-HISTORY_KEPT:]
        if outcome == "conversation_missing":
            record["enabled"] = False
        _arm(record, _now())
        _write(items)
    detail = {"outcome": outcome, "missed": missed}
    if text:
        detail["text"] = text[:300]
    tasks.note("heartbeat", record["id"], "tick", detail)


def _tick(record):
    """One heartbeat turn in the conversation. Returns True when a turn ran (whatever came of it)."""
    ident, conversation = row_id(record), record["conversation"]
    now = _now()
    missed = max(0, int((now - float(record.get("due_at") or now)) // (record["every_min"] * 60)))
    if not storage.conv_exists(conversation):
        _finish(ident, "conversation_missing", now, missed)
        return True
    conv = _m.conv_read(conversation)
    if not idle(record, conv, now) or turn_runner.full():
        return False  # still due: it runs once, when the session is free
    try:
        seat = turn_runner.reserve(conv, also=lambda stop: ALIVE["stops"].__setitem__(ident, stop))
    except turn_runner.TurnRefused:
        return False
    with LOCK:
        items = read()
        current = next((h for h in items if row_id(h) == ident), None)
        if current is None or not current.get("enabled"):
            seat.release()
            ALIVE["stops"].pop(ident, None)
            return False
        current["state"] = "running"
        _write(items)
    settings = dict(storage.apply_options(_m.settings(), conversation), auto_ecriture=False, auto_commandes=False)
    before = list(conv.get("messages") or [])
    state = {"yielded": False, "stopped": False}
    failure, reply = None, ""
    try:
        seat.run(
            prompt(record),
            _follower(conversation, seat.stop, state, now),
            settings,
            identity="heartbeat",
            read_only=True,
        )
    except Exception as error:  # noqa: BLE001
        failure = error
        _m.log_event("Battement « {} » : tour en erreur : {!r}".format(record.get("title", ""), error))
    try:
        answered = _m.conv_read(conversation)
        # only what the turn wrote counts: an older answer of the conversation is never read as this one
        reply = next(
            (
                str(m.get("content") or "")
                for m in reversed((answered.get("messages") or [])[len(before) :])
                if m.get("role") == "assistant" and m.get("content")
            ),
            "",
        )
    except (ValueError, OSError):
        pass
    outcome = (
        "error"
        if failure is not None
        else "yielded"
        if state["yielded"]
        else "timeout"
        if state.get("timeout")
        else "attention"
    )
    if outcome == "attention" and (not reply or is_ok(reply)):
        outcome = "ok" if reply else "error"
    if outcome != "attention":
        _undo(conversation, len(before), before[-1] if before else None)
    seat.release()  # after the undo: the next turn reads the conversation as the person left it
    ALIVE["stops"].pop(ident, None)
    _finish(ident, outcome, now, missed, reply if outcome == "attention" else "")
    if outcome == "attention":
        _notify(record, reply[:300])
    return True


def one_step():
    """Runs the first heartbeat that is due and whose session is idle. Returns True when a tick took place. A disabled
    heartbeat, one not yet due, or a session that is busy does nothing."""
    if not tasks.available():
        return False
    now = _now()
    for record in read():
        due = record.get("enabled") and record["state"] == "pending" and now >= float(record.get("due_at") or 0)
        if due and _tick(record):
            return True
    return False


# --- The thread
def loop():
    while not ALIVE["stop"].is_set():
        try:
            if not one_step():
                ALIVE["stop"].wait(PERIOD)
        except Exception as error:  # noqa: BLE001
            _m.log_event(f"Battements : {error!r}")
            ALIVE["stop"].wait(PERIOD)


def recover():
    """At start-up: a tick that was running when Lutin stopped did not finish (its exchange may be in the conversation: the
    person reads it, nothing is guessed). The heartbeat goes back to `pending` and is armed a full period away: Lutin being
    off never makes it run at once, nor once per missed period. Returns the number recovered."""
    if not tasks.available():
        return 0
    with LOCK:
        items = read()
        stuck = [h for h in items if h["state"] == "running"]
        for record in stuck:
            _arm(record, _now())
        if stuck:
            _write(items)
    for record in stuck:
        tasks.note("heartbeat", record["id"], "recovered", {"resumed": False})
    return len(stuck)


def start():
    """Starts the heartbeat thread, unless it runs already. Nothing runs for a heartbeat nobody enabled."""
    if ALIVE["fil"] and ALIVE["fil"].is_alive():
        return
    recover()
    ALIVE["stop"].clear()
    ALIVE["fil"] = threading.Thread(target=loop, daemon=True, name="heartbeats")
    ALIVE["fil"].start()


def stop_heartbeats():
    ALIVE["stop"].set()
    for event in list(ALIVE["stops"].values()):
        event.set()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, ALIVE, initial=True, close=lambda: _context.stopping(stop_heartbeats, ALIVE["fil"]))
