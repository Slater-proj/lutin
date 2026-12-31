"""What may be spent online each month, and what was (ADR 0050, decision D-15).

No budget, no send, except what costs nothing. The person sets one amount for the calendar month, in US dollars since every price is given in
dollars, and may set a smaller one for a provider. The gate reserves the estimated cost of a request before it leaves,
counted with the longest answer it may get, and replaces it with the real one when the answer ends. A reservation is
written on disk: after a crash it stays counted, so what was spent is never under-counted. A request that does not fit
is refused, and the person decides: raise the budget, wait, or use a model of this machine.

A second limit, if wanted, holds for one task: everything a conversation sends since the person last asked for something.
An agent that turns in circles, a mission left alone for the night, stop there and not at the end of the month. The next
message of the person starts a new task (`new_task`).

Kept in `online_budget.json` and, for the spending, `online_spending.json`: clearing the outbound log does not give the
money back.
"""

from __future__ import annotations

import json
import math
import threading
import time

from .. import storage
from ..core_proxy import lazy_core as _m  # core imports this package back: see core_proxy
from ..i18n import t as _t

FILE, SPENDING = "online_budget.json", "online_spending.json"
PROPOSED = 10.0
ALERT = 0.8
MONTHS_KEPT = 24
READ_ATTEMPTS = 40
OK, ALERTED, REACHED, MISSING = "ok", "alert", "reached", "missing"
TASKS_KEPT = 200  # conversations whose spending since the last request of the person is remembered
# Who runs a turn without a new request of the person: it goes on with the same task.
GOES_ON = ("mission", "goal")
_LOCK = threading.RLock()


def month_now():
    return time.strftime("%Y-%m")


def _amount(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value) if 0 < value <= 100_000 else None


def _read(name):
    """What a file of this module holds, `{}` before it exists. A file that is there and does not read is not an empty one:
    OSError, and nothing is sent, rather than money forgotten."""
    path = _m.DATA / name
    for attempt in range(READ_ATTEMPTS):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            break
        except FileNotFoundError:
            return {}
        except PermissionError:  # Windows: being replaced, or held by an antivirus
            if attempt == READ_ATTEMPTS - 1:
                raise
            time.sleep(0.05)
        except ValueError:
            data = None
            break
    if not isinstance(data, dict):
        raise OSError(_t("Le fichier {} est abîmé : supprime-le pour repartir de zéro.").format(name))
    return data


def get():
    """`{month, providers, task}`: the monthly budget (None: not set), the smaller ones by provider, and the limit of one
    task (None: none)."""
    data = _read(FILE)
    providers = data.get("providers") if isinstance(data.get("providers"), dict) else {}
    return {
        "month": _amount(data.get("month")),
        "providers": {key: _amount(value) for key, value in providers.items() if _amount(value)},
        "task": _amount(data.get("task")),
    }


KEEP = object()  # `put`: leave this limit as it is


def put(month, providers=None, task=KEEP):
    """Set the monthly budget (None: no budget, nothing is sent online any more), and the limit of one task (None: none).
    ValueError for a bad amount."""
    wrong = _t("Montant attendu : un nombre de dollars entre 0 et 100 000.")
    if any(value is not None and _amount(value) is None for value in (month, None if task is KEEP else task)):
        raise ValueError(wrong)
    if providers is not None and (
        not isinstance(providers, dict)
        or any(value is not None and _amount(value) is None for value in providers.values())
    ):
        raise ValueError(wrong)
    with _LOCK:
        before = get()
        kept = before["providers"] if providers is None else {k: v for k, v in providers.items() if v is not None}
        limits = {"month": month, "providers": kept, "task": before["task"] if task is KEEP else task}
        storage.write_atomic(_m.DATA / FILE, json.dumps(limits, indent=1))
    return get()


def _spending():
    return _read(SPENDING)


def _write(data):
    for old in sorted(data)[:-MONTHS_KEPT]:
        del data[old]
    storage.write_atomic(_m.DATA / SPENDING, json.dumps(data, ensure_ascii=False, indent=1))


def _month(data, month):
    entry = data.get(month)
    if not isinstance(entry, dict):
        entry = data[month] = {}
    for key in ("providers", "projects", "waiting", "tasks"):
        if not isinstance(entry.get(key), dict):
            entry[key] = {}
    return entry


def _spent(entry, provider=None):
    """What the month has cost, the requests under way included."""
    lines = entry["providers"] if provider is None else {provider: entry["providers"].get(provider)}
    done = sum(line.get("cost") or 0 for line in lines.values() if isinstance(line, dict))
    waiting = (line for line in entry["waiting"].values() if isinstance(line, dict))
    return done + sum(line.get("cost") or 0 for line in waiting if provider in (None, line.get("provider")))


def _of_task(entry, conversation):
    """What this conversation has cost since the last request of the person, this month, the requests under way included."""
    waiting = (line for line in entry["waiting"].values() if isinstance(line, dict))
    under_way = sum(line.get("cost") or 0 for line in waiting if line.get("task") == conversation)
    return (entry["tasks"].get(conversation) or 0) + under_way


def new_task(conversation):
    """The person asks this conversation for something: what it spends is counted from zero again. The month's is not."""
    with _LOCK:
        try:
            data = _spending()
            entry = _month(data, month_now())
            if entry["tasks"].pop(conversation, None) is not None:
                _write(data)
        except OSError:
            pass  # the next send will say that the spending does not read


class Exceeded(ValueError):
    """The request does not fit in the budget. `state` is MISSING or REACHED."""

    def __init__(self, message, state):
        super().__init__(message)
        self.state = state


def check(provider, estimate, conversation=""):
    """Raise `Exceeded` when a request of this estimated cost may not leave. `conversation`: the task it belongs to. One that
    costs nothing (a free plan, a free model) needs no budget."""
    if not estimate:
        return
    with _LOCK:
        budget, entry = get(), _month(_spending(), month_now())
        if budget["month"] is None:
            raise Exceeded(
                _t(
                    "Aucun budget en ligne n'est fixé : rien n'est envoyé à un service payant. À régler dans Journal › Budget."
                ),
                MISSING,
            )
        for limit, spent in (
            (budget["month"], _spent(entry)),
            (budget["providers"].get(provider), _spent(entry, provider)),
        ):
            if limit is not None and spent + estimate > limit:
                raise Exceeded(
                    _t(
                        "Cette demande peut coûter jusqu'à {:.2f} $, et il reste {:.2f} $ sur les {:.2f} $ du mois : elle n'est pas partie. Augmente le budget dans Journal › Budget, ou choisis un modèle de cette machine."
                    ).format(estimate, max(0, limit - spent), limit),
                    REACHED,
                )
        limit, spent = budget["task"], _of_task(entry, conversation) if conversation else 0
        if limit is not None and conversation and spent + estimate > limit:
            told = (
                _t(
                    "Cette tâche a dépensé {:.2f} $ depuis ta dernière demande, et la suite peut coûter {:.2f} $ : la limite de {:.2f} $ par tâche l'arrête ici. Envoie un message pour la reprendre, ou change la limite dans Journal › Budget."
                ).format(spent, estimate, limit)
                if spent
                else _t(
                    "Cette demande peut coûter jusqu'à {:.2f} $ à elle seule, plus que la limite de {:.2f} $ par tâche : elle n'est pas partie. Change la limite dans Journal › Budget, ou choisis un modèle moins cher."
                ).format(estimate, limit)
            )
            raise Exceeded(told, REACHED)


def reserve(ident, provider, estimate, conversation=""):
    """Count a request that is about to leave. Raises `Exceeded`, or OSError when it cannot be written."""
    with _LOCK:
        check(provider, estimate, conversation)
        data = _spending()
        line = {"provider": provider, "cost": estimate, **({"task": conversation} if conversation else {})}
        _month(data, month_now())["waiting"][ident] = line
        _write(data)


def settle(ident, provider, project, cost, read=0, written=0):
    """Replace the reservation of a request by what it really cost, in the month it left."""
    with _LOCK:
        data = _spending()
        month = next(
            (m for m, entry in data.items() if isinstance(entry, dict) and ident in (entry.get("waiting") or {})),
            month_now(),
        )
        entry = _month(data, month)
        waiting = entry["waiting"].pop(ident, None)
        task = waiting.get("task") if isinstance(waiting, dict) else None
        if task:
            entry["tasks"][task] = (entry["tasks"].pop(task, None) or 0) + cost  # last again: the oldest leave first
            for old in list(entry["tasks"])[:-TASKS_KEPT]:
                del entry["tasks"][old]
        for group, key in (("providers", provider), ("projects", project or "")):
            line = entry[group].setdefault(key, {})
            for name, value in (("cost", cost), ("tokens_in", read), ("tokens_out", written), ("sends", 1)):
                line[name] = (line.get(name) or 0) + value
        _write(data)


def state():
    """What the pages show: `{month, budget, provider_budgets, task_budget, spent, waiting, state, providers, projects,
    months}`."""
    with _LOCK:
        budget, data = get(), _spending()
    entry = _month(data, month_now())
    spent, limit = _spent(entry), budget["month"]
    level = OK
    if limit is None:
        level = MISSING
    elif spent >= ALERT * limit:
        level = REACHED if spent >= limit else ALERTED
    return {
        "month": month_now(),
        "budget": limit,
        "proposed": PROPOSED,
        "provider_budgets": budget["providers"],
        "task_budget": budget["task"],
        "spent": spent,
        "waiting": len(entry["waiting"]),
        "state": level,
        "providers": entry["providers"],
        "projects": entry["projects"],
        "months": [
            {"month": month, "spent": _spent(_month(data, month))} for month in sorted(data) if month != month_now()
        ][-11:],
    }
