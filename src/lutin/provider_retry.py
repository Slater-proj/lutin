"""Retries of a request to the model, and the fallback chain the person chose (V2 RUNTIME-012).

Retries. A request is sent again as it is only when it cannot have done anything (`may_retry`):

- the connection was refused: nothing reached the engine;
- the engine answered 429 (too many requests): it refused before doing anything;
- the engine answered 503 with a Retry-After: it says when to come back.

And only before the first byte of an answer (the model call checks it): a stream cut in the middle, a timeout (the engine
may be working on it), a 500 or a refusal of the request as written are never sent again by this layer. The pauses grow
(exponential backoff, `Policy.base_s` doubled at each attempt up to `cap_s`), are drawn at random below their bound
(full jitter: two clients do not come back at the same instant), follow the server's Retry-After (one longer than
`cap_s` is not waited: the person is told), and stop at `attempts` requests and `total_s` seconds in all. Stop ends a
pause at once (`pause`).

The fallback chain (`next_in_chain`). When the engine stays out of reach (`falls_back`), the request goes to the next
entry of the setting `repli_fournisseurs` (v1 `fallback_chain`), a list of "engine:model" the person wrote in order.
Nothing else: no chain, no fallback. An entry is taken only when its engine is configured (registered, with an address
when it needs one) and allowed by the mode (in offline mode, never an engine at a remote address); each entry is tried
once per turn; the model call says which engine answers instead (an event `fournisseur` and a notice), and why an
entry was skipped. The other fallbacks of Lutin stay what they were: another installed model of the same engine after
a crash or malformed calls (`agent.engine.fallback_model`), the router's next model, a paired machine that does not
answer and the local engine that answers in its place (`machines.routing`).
"""

import random
import time
import urllib.error
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

from . import engines, failures, gate, locality, offline

# The setting: a list of "engine:model", in order.
SETTING = "repli_fournisseurs"
# The categories of a failure that make the request go to the next engine of the chain: the engine is out of reach or
# failed by itself, not the model and not the request.
FALLBACK_ON = (failures.TRANSPORT, failures.RATE_LIMIT, failures.TIMEOUT, failures.PROVIDER)
# Why an entry of the chain is skipped.
NOT_CONFIGURED, OFFLINE, MALFORMED = "not_configured", "offline", "malformed"
POLICY, FARTHER = "policy", "farther"
# The jitter's source; tests give their own.
_random = random.Random()


@dataclass(frozen=True)
class Policy:
    attempts: int = 3  # requests in all, the first one included
    base_s: float = 0.5  # the bound of the first pause, doubled at each attempt
    cap_s: float = 8.0  # the longest pause, and the longest Retry-After followed
    total_s: float = 20.0  # never more than this from the first request to the last


DEFAULT = Policy()


def retry_after(error, now=None):
    """The seconds a server's Retry-After asks for (a number or an HTTP date), or None (absent, unreadable, past)."""
    headers = getattr(error, "headers", None)
    value = headers.get("Retry-After") if headers is not None else None
    if value is None:
        return None
    value = str(value).strip()
    try:
        seconds = float(value)
    except ValueError:
        try:
            seconds = parsedate_to_datetime(value).timestamp() - (time.time() if now is None else now)
        except (TypeError, ValueError, IndexError, OverflowError):
            return None
    return seconds if seconds >= 0 else None


def may_retry(error):
    """True when the request cannot have done anything at the engine: a refused connection, a 429, a 503 that says when
    to come back. Never a timeout, a cut connection, a 5xx otherwise, a refusal of the request, an offline refusal."""
    if isinstance(error, urllib.error.HTTPError):
        return error.code == 429 or (error.code == 503 and retry_after(error) is not None)
    if isinstance(error, urllib.error.URLError):
        return isinstance(error.reason, ConnectionRefusedError)
    return isinstance(error, ConnectionRefusedError)


class Backoff:
    """The pauses between the attempts of one request."""

    def __init__(self, policy=DEFAULT, rng=None, clock=time.monotonic):
        self.policy, self.rng, self.clock = policy, rng or _random, clock
        self.started, self.tries = clock(), 1

    def next_wait(self, error):
        """The pause before sending the request again after `error`, or None: not to be sent again (it may have acted,
        or no attempt or time is left, or the server asks for longer than `cap_s`)."""
        policy = self.policy
        if not may_retry(error) or self.tries >= policy.attempts:
            return None
        wait = self.rng.uniform(0, min(policy.cap_s, policy.base_s * 2 ** (self.tries - 1)))
        asked = retry_after(error)
        if asked is not None:
            if asked > policy.cap_s:
                return None
            wait = asked + self.rng.uniform(0, policy.base_s)
        if self.clock() - self.started + wait > policy.total_s:
            return None
        self.tries += 1
        return wait


def pause(stop, seconds):
    """Wait `seconds`, or less if Stop is pressed. True: stopped."""
    if stop is None:
        time.sleep(seconds)
        return False
    return bool(stop.wait(seconds))


def falls_back(error, category):
    """True when a failure sends the request to the next engine of the chain: the engine is out of reach, busy, too
    slow, or failed by itself; not a refusal of the request as written (an HTTP 4xx other than 408 and 429)."""
    if category not in FALLBACK_ON:
        return False
    code = getattr(error, "code", None)
    return not (
        category == failures.PROVIDER and isinstance(code, int) and not isinstance(code, bool) and 400 <= code < 500
    )


def _parse(entry):
    """("engine", "model") from "engine:model", or None."""
    if not isinstance(entry, str) or ":" not in entry:
        return None
    engine_id, model = (part.strip() for part in entry.split(":", 1))
    return (engine_id, model) if engine_id and model else None


def configured(engine_id):
    """The engine when it is registered and, if it is reached at an address, has one (and a key when it is an online
    provider); else None."""
    engine = engines.ENGINES.get(engine_id) if engines.valid(engine_id) else None
    if engine is None or (getattr(engine, "online", False) is True and not engine.api_key()):
        return None
    address = getattr(engine, "address", None)
    if callable(address) and not str(address() or "").strip():
        return None
    return engine


def allowed(engine, offline_active):
    """In offline mode, only an engine on this machine, or at an address the person set as a service of Lutin
    (`offline.allowed_hosts`: OLLAMA_URL) that is not on the Internet."""
    place = gate.place_of(engine, strict=offline_active)
    if not offline_active or place == locality.THIS_MACHINE:
        return True
    return place != locality.INTERNET and locality.host_of(gate.address_of(engine)) in offline.allowed_hosts()


def _place_of_current(settings):
    """Where the engine that failed is: a paired machine when one was chosen, else the engine of the settings."""
    place = gate.place_of(engines.by_id(settings.get("moteur") or engines.OLLAMA))
    paired = settings.get("machine") and locality.farther(locality.PAIRED_MACHINE, place)
    return locality.PAIRED_MACHINE if paired else place


def next_in_chain(settings, tried, offline_active=None, project=None):
    """The next entry of the person's chain for this turn: ((engine_id, model, engine) or None, skipped).

    `tried` holds the "engine:model" already used in this turn (the first engine included); the entry returned is added
    to it, and so is every entry skipped. `skipped` is a list of (entry, reason) with reason NOT_CONFIGURED, OFFLINE or
    MALFORMED, POLICY (the project lets nothing leave for that engine) or FARTHER (it is farther from the person than the
    engine that failed: a request never goes farther by itself, ADR 0048), to tell the person."""
    chain = settings.get(SETTING) if isinstance(settings, dict) else None
    if not isinstance(chain, list):
        return None, []
    if offline_active is None:
        offline_active = bool(engines.CONTEXT["hors_ligne"]())
    skipped = []
    project = settings.get("_project") if project is None else project
    here = _place_of_current(settings)
    for entry in chain:
        parsed = _parse(entry)
        key = f"{parsed[0]}:{parsed[1]}" if parsed else repr(entry)
        if key in tried:
            continue
        tried.append(key)
        if parsed is None:
            skipped.append((str(entry), MALFORMED))
            continue
        engine = configured(parsed[0])
        if engine is None:
            skipped.append((key, NOT_CONFIGURED))
        elif not allowed(engine, offline_active):
            skipped.append((key, OFFLINE))
        elif gate.refused(engine, project) is not None:
            skipped.append((key, POLICY))
        elif locality.farther(gate.place_of(engine), here):
            skipped.append((key, FARTHER))
        else:
            return (parsed[0], parsed[1], engine), skipped
    return None, skipped
