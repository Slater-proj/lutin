"""What a model of an online provider costs, in US dollars per million tokens (ADR 0047).

A price is never invented. It comes, in this order, from:

1. the person, who typed it (`put`);
2. the dated table of Anthropic below, which its documentation publishes;
3. the public list of OpenRouter, which needs no key and gives a price for its models and for those of the other
   providers. It is read when a key is added, when the person asks, and when it is older than KEPT_DAYS and the list of
   models is opened. It is asked as a whole: the request says nothing of the person nor of the model they use.

A model without a price is not used: its cost could not be held within the budget. A price is an estimate, the
provider's invoice decides: each one carries its source and its date, and the pages show them.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request

from .. import app_context as _context
from .. import offline, storage
from ..core_proxy import lazy_core as _m  # core imports this package back: see core_proxy
from ..i18n import t as _t

LIST_URL = "https://openrouter.ai/api/v1/models"
LIST_MAX = 30_000_000
KEPT_DAYS = 7
TYPED_FILE, LIST_FILE = "online_prices.json", "openrouter_models.json"
PERSON, ANTHROPIC, OPENROUTER = "person", "anthropic", "openrouter"
_LOCK = threading.Lock()

# Read in the documentation of Anthropic on this date. (input, output, input read from the cache)
ANTHROPIC_DATE = "2026-12-10"
_ANTHROPIC = {
    "claude-fable-5-2": (8, 40, 0.20),
    "claude-fable-5-1": (10, 50, 0.25),
    "claude-fable-5": (10, 50, 1),
    "claude-opus-5-6": (4, 20, 0.20),
    "claude-opus-5-5": (4, 20, 0.20),
    "claude-opus-5": (5, 25, 0.50),
    "claude-opus-4-8": (5, 25, 0.50),
    "claude-opus-4-7": (5, 25, 0.50),
    "claude-opus-4-6": (5, 25, 0.50),
    "claude-sonnet-5-6": (2, 10, 0.10),
    "claude-sonnet-5-5": (2, 10, 0.10),
    "claude-sonnet-5": (2, 10, 0.20),
    "claude-sonnet-4-6": (3, 15, 0.30),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-haiku-4-5": (1, 5, 0.10),
}
# Beyond this many tokens read, the whole request costs more: model -> (tokens, input, output, cached).
_ANTHROPIC_LONG = {"claude-haiku-5-5": (100_000, 0.50, 2.50, 0.05)}
# What a token put in the cache costs, against a token read: only Claude says how many were (`prompt_cache_write_count`).
CACHE_WRITE = 1.25
# The maker's name in OpenRouter's list, for each provider.
MAKERS = {"anthropic": "anthropic", "openai_online": "openai", "gemini": "google", "mistral": "mistralai"}
_DATED = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|20\d{6})$")


def _price(read, written, cached=None, tiers=(), source="", date=""):
    return {
        "input": read,
        "output": written,
        "cached": read if cached is None else cached,
        "tiers": list(tiers),
        "source": source,
        "date": date,
    }


FREE_PLAN = "free_plan"  # the source of a price of nothing: the key bills nothing


def free():
    """The price of a model whose key is on the free plan of its provider."""
    return _price(0.0, 0.0, source=FREE_PLAN, date=time.strftime("%Y-%m-%d"))


def is_free(price):
    """Does a request at this price cost nothing, whatever its length?"""
    return bool(price) and not any(price.get(key) for key in ("input", "output", "cached", "tiers"))


def _figure(value):
    """A price as a number of dollars, or None: negative means « it varies » in OpenRouter's list."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if 0 <= number < 1_000_000 else None


# --------------------------------------------------------------------------- the public list


def _list_path():
    return _m.DATA / "cache" / LIST_FILE


_READ = {"stamp": None, "models": {}, "date": ""}
_context.register(__name__, _READ, initial=True)


def public_list():
    """`{id: entry}` of OpenRouter's list as last read, or `{}`. Never asks the network."""
    path = _list_path()
    try:
        stamp = (str(path), path.stat().st_mtime_ns)
    except OSError:
        return {}
    with _LOCK:
        if _READ["stamp"] != stamp:
            data = storage.read_json(path, {})
            models = data.get("data") if isinstance(data, dict) else None
            _READ["models"] = {
                entry["id"]: entry
                for entry in models or []
                if isinstance(entry, dict) and isinstance(entry.get("id"), str)
            }
            _READ["date"] = time.strftime("%Y-%m-%d", time.localtime(stamp[1] / 1e9))
            _READ["stamp"] = stamp
        return _READ["models"]


def list_date():
    """The day the list was read, or ''."""
    return _READ["date"] if public_list() else ""


def is_old():
    try:
        return time.time() - _list_path().stat().st_mtime > KEPT_DAYS * 86400
    except OSError:
        return True


def refresh(opener=None):
    """Read the public list again. ValueError with a clear message when it cannot be."""
    if offline.is_active():
        raise ValueError(_t("Le mode hors ligne est actif : la liste des prix n'est pas relue."))
    request = urllib.request.Request(LIST_URL, headers={"Accept": "application/json", "User-Agent": "Lutin"})
    try:
        with (opener or urllib.request.urlopen)(request, timeout=20) as response:
            raw = response.read(LIST_MAX + 1)
        data = json.loads(raw.decode("utf-8")) if len(raw) <= LIST_MAX else None
        if not isinstance(data, dict) or not isinstance(data.get("data"), list) or not data["data"]:
            raise ValueError("unexpected list")
    except (OSError, ValueError) as error:
        raise ValueError(_t("La liste des prix n'a pas pu être lue ({}).").format(error)) from None
    kept = ("id", "name", "context_length", "architecture", "pricing", "top_provider", "supported_parameters")
    slim = [{key: entry.get(key) for key in kept} for entry in data["data"] if isinstance(entry, dict)]
    _list_path().parent.mkdir(parents=True, exist_ok=True)
    storage.write_atomic(_list_path(), json.dumps({"data": slim}, ensure_ascii=False))


def of_entry(entry):
    """The price an entry of the list gives, or None."""
    pricing = entry.get("pricing") if isinstance(entry, dict) else None
    if not isinstance(pricing, dict):
        return None
    read, written = _figure(pricing.get("prompt")), _figure(pricing.get("completion"))
    if read is None or written is None:
        return None
    tiers = []
    overrides = pricing.get("overrides")
    for tier in overrides if isinstance(overrides, list) else []:
        above = _figure(tier.get("min_prompt_tokens")) if isinstance(tier, dict) else None
        if above:
            inside = [_figure(tier.get(key)) for key in ("prompt", "completion", "input_cache_read")]
            tiers.append(
                {
                    "above": int(above),
                    "input": (read if inside[0] is None else inside[0]) * 1e6,
                    "output": (written if inside[1] is None else inside[1]) * 1e6,
                    "cached": (inside[2] if inside[2] is not None else inside[0] or read) * 1e6,
                }
            )
    cached = _figure(pricing.get("input_cache_read"))
    return _price(read * 1e6, written * 1e6, None if cached is None else cached * 1e6, tiers, OPENROUTER, list_date())


# --------------------------------------------------------------------------- the person's own


def _typed():
    data = storage.read_json(_m.DATA / TYPED_FILE, {})
    return data if isinstance(data, dict) else {}


def put(provider, model, read, written):
    """Keep the price the person types for a model; None for both forgets it. ValueError for anything else."""
    with _LOCK:
        typed = _typed()
        models = typed.get(provider) if isinstance(typed.get(provider), dict) else {}
        if read is None and written is None:
            models.pop(model, None)
        else:
            figures = [None if isinstance(value, bool) else _figure(value) for value in (read, written)]
            if None in figures:
                raise ValueError(_t("Prix attendus : deux nombres, en dollars par million de jetons."))
            models[model] = {"input": figures[0], "output": figures[1], "date": time.strftime("%Y-%m-%d")}
        typed[provider] = models
        storage.write_atomic(_m.DATA / TYPED_FILE, json.dumps(typed, ensure_ascii=False, indent=1))


# --------------------------------------------------------------------------- the answer


def _undated(model):
    return _DATED.sub("", model)


def _listed(provider, model, aliases=()):
    models = public_list()
    if provider == OPENROUTER:
        return of_entry(models.get(model))
    maker = MAKERS.get(provider)
    if not maker:
        return None
    for name in (model, _undated(model), *aliases):
        found = of_entry(models.get(f"{maker}/{name}"))
        if found:
            return found
    return None


def of(provider, model, aliases=()):
    """`{input, output, cached, tiers, source, date}` for a model, or None when nobody gave its price."""
    typed = _typed().get(provider)
    own = typed.get(model) if isinstance(typed, dict) else None
    if isinstance(own, dict):
        read, written = _figure(own.get("input")), _figure(own.get("output"))
        if read is not None and written is not None:
            return _price(read, written, source=PERSON, date=str(own.get("date") or ""))
    if provider == ANTHROPIC:
        name = _undated(model)
        if name in _ANTHROPIC:
            long = _ANTHROPIC_LONG.get(name)
            tiers = [dict(zip(("above", "input", "output", "cached"), long, strict=True))] if long else []
            return _price(*_ANTHROPIC[name], tiers, ANTHROPIC, ANTHROPIC_DATE)
        return None
    return _listed(provider, model, aliases)


def cost(price, read, written, cached=0, stored=0):
    """What a request costs, in dollars: tokens read (those found in the cache, or `stored` in it, included) and written."""
    rates = price
    for tier in sorted(price.get("tiers") or [], key=lambda tier: tier["above"]):
        if read > tier["above"]:
            rates = tier
    cached = max(0, min(cached, read))
    stored = max(0, min(stored, read - cached))
    fresh = read - cached + stored * (CACHE_WRITE - 1)
    return (fresh * rates["input"] + cached * rates["cached"] + written * rates["output"]) / 1e6
