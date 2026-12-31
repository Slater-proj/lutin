"""The application context (ADR 0014): what a running Lutin reads from its environment, read once, in one place.

Stage 1 holds the settings, stage 2 the running turns (`Turns`). The modules keep their names (`core.ROOT`, `core.OLLAMA`, `web.DDG_URL`...): `bind` gives
each of those modules a class whose properties read and write the current context, and keeps a copy of each value in the
module's own dictionary (the mirror). The bare names inside the module read the mirror; `mock.patch.object` reads it to know
what to put back. A write through the module (`core.OLLAMA = ...`, a patch, `install`, `change`) updates the context and the
mirror together. A write that bypasses them (`global ROOT` in the module) would leave them apart, which is why `Settings`
is frozen.

There is one context per process at a time, not a `ContextVar`: the server answers each request in a new thread, which
would not inherit it.

The work folder has one more reading, per thread (F-3a): a turn runs in its own folder (`turn_root`), and `root()` read
in the thread of that turn gives it; everywhere else it gives the process's folder (`settings.root`, the one the page
shows). A thread that a turn starts does not inherit it: the turn gives it with `carry`. `core.ROOT` stays the process's
folder: since CPython 3.14 an attribute read on a module is specialised to read the module's dictionary (the mirror) after
its first run, so a property of `core` cannot give a value that differs from its mirror. Code that follows the turn calls
`root()`.
"""

import collections.abc
import dataclasses
import functools
import os
import tempfile
import sys
import threading
import time
import types
from contextlib import contextmanager
from pathlib import Path


@dataclasses.dataclass(frozen=True)
class Settings:
    """The settings read from the environment, frozen: a change goes through `change` or `install`."""

    root: Path  # LUTIN_RACINE: the working folder, the only part of the disk the assistant reads and changes
    data: Path  # LUTIN_DONNEES
    memory: Path  # LUTIN_MEMOIRE
    ollama_url: str  # OLLAMA_URL
    tool_url: str  # LUTIN_OUTIL_URL: the optional image tool; without it its tools are not offered
    port: int  # LUTIN_PORT
    catalogue: str | None  # LUTIN_CATALOGUE: another file of proposed models
    default_model: str  # LUTIN_MODELE
    resource_guard: bool  # LUTIN_SANS_GARDE != "1"
    auto_start: bool  # LUTIN_SANS_DEMARRAGE != "1": start Ollama when a request finds it stopped
    search_ddg_url: str  # LUTIN_RECHERCHE_URL
    search_brave_url: str  # LUTIN_BRAVE_URL
    search_tavily_url: str  # LUTIN_TAVILY_URL
    search_exa_url: str  # LUTIN_EXA_URL
    search_perplexity_url: str  # LUTIN_PERPLEXITY_URL

    @classmethod
    def from_env(cls, environ=None, cwd=None, home=None):
        """Reads the settings from `environ` (default: the process environment), with the defaults of each setting."""
        env = os.environ if environ is None else environ
        # LUTIN_HOME puts everything under one folder and wins, as in `config.folders`: a LUTIN_DONNEES inherited from the
        # program that started this one must not move it, nor a script write in the person's own folder.
        portable = Path(env["LUTIN_HOME"]) if env.get("LUTIN_HOME") else None
        named = portable / "donnees" if portable else env.get("LUTIN_DONNEES")
        if environ is None and home is None and env.get("LUTIN_TESTS") and not named:
            # A test that names no folder must not write in the person's own.
            home = tempfile.mkdtemp(prefix="lutin-tests-home-")
        data = Path(named or Path(home or Path.home()) / ".lutin" / "donnees")
        return cls(
            root=Path(env.get("LUTIN_RACINE") or cwd or Path.cwd()).resolve(),
            data=data,
            memory=portable / "memoire" if portable else Path(env.get("LUTIN_MEMOIRE") or data.parent / "memoire"),
            ollama_url=env.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
            tool_url=env.get("LUTIN_OUTIL_URL", "").rstrip("/"),
            port=int(env.get("LUTIN_PORT", "8777")),
            catalogue=env.get("LUTIN_CATALOGUE") or None,
            default_model=env.get("LUTIN_MODELE") or "qwen3:8b",
            resource_guard=env.get("LUTIN_SANS_GARDE") != "1",
            auto_start=env.get("LUTIN_SANS_DEMARRAGE") != "1",
            search_ddg_url=env.get("LUTIN_RECHERCHE_URL", "https://html.duckduckgo.com/html/"),
            search_brave_url=env.get("LUTIN_BRAVE_URL", "https://api.search.brave.com/res/v1/"),
            search_tavily_url=env.get("LUTIN_TAVILY_URL", "https://api.tavily.com/"),
            search_exa_url=env.get("LUTIN_EXA_URL", "https://api.exa.ai/"),
            search_perplexity_url=env.get("LUTIN_PERPLEXITY_URL", "https://api.perplexity.ai/"),
        )


class Turns:
    """The turns running in a context (ADR 0014 stage 2, ADR 0015), held by `turn_runner` and read by the page.

    `core.ACTIVE_TURNS`, `TURNS_ROOT`, `TURNS_LOCK`, `BACKGROUND_TASKS` and `TASKS_LOCK` are these objects: a new context
    starts with no turn, and the turns of the previous one come back with it.
    """

    FIELDS = ("active", "roots", "lock", "background", "background_lock", "queues", "events")

    def __init__(self):
        self.active = {}  # conversation id -> "stop" threading.Event of its running turn (one turn per conversation)
        self.roots = {}  # conversation id -> work folder of its running turn (each turn has its own, F-3a)
        self.lock = threading.Lock()  # held to take or free a seat, and to choose a work folder
        self.background = {}  # key -> text: what Lutin does in the background, shown in the status bar of the page
        self.background_lock = threading.Lock()
        self.queues = {}  # conversation id -> the messages waiting for it, in order (F-9, turn_runner.enqueue)
        from . import events

        self.events = events.Log()  # the events of the conversations, to catch up with `since` (F-6, ADR 0027)


class AppContext:
    """The context of a running process: its settings and its running turns."""

    def __init__(self, settings, turns=None):
        self.settings = settings
        self.turns = turns if turns is not None else Turns()

    @classmethod
    def from_env(cls, environ=None, cwd=None, home=None):
        """A context whose settings come from the environment (see `Settings.from_env`)."""
        return cls(Settings.from_env(environ, cwd, home))

    def close(self, timeout=5.0):
        """Stop the threads of the registered parts, the last registered first (`close_parts`). The parts belong to the
        modules, which a process imports once: closing a context closes them for the process."""
        return close_parts(timeout)


_LOCK = threading.RLock()
_current = None
_BOUND = {}  # module name -> {module attribute: (part of the context, field)}
_PARTS = {"settings": frozenset(f.name for f in dataclasses.fields(Settings)), "turns": frozenset(Turns.FIELDS)}
_THREAD = threading.local()  # .root: the work folder of the turn this thread runs (None: the process's)


def current():
    """The context of the process; it is built from the environment on first use."""
    global _current
    with _LOCK:
        if _current is None:
            _current = AppContext.from_env()
        return _current


def _refresh_mirrors():
    ctx = current()
    for module_name, names in _BOUND.items():
        module = sys.modules.get(module_name)
        if module is not None:
            for name, (part, field) in names.items():
                module.__dict__[name] = getattr(getattr(ctx, part), field)


def install(ctx):
    """Makes `ctx` the context of the process and returns the one it replaces (None before the first)."""
    global _current
    with _LOCK:
        previous, _current = _current, ctx
        _refresh_mirrors()
        return previous


def change(**fields):
    """The one way to change a setting while Lutin runs.

    Examples: the working folder, the port the launcher chose, a test's fake server.
    """
    with _LOCK:
        ctx = current()
        ctx.settings = dataclasses.replace(ctx.settings, **fields)
        _refresh_mirrors()


@contextmanager
def scope(ctx):
    """Runs a block in `ctx`, then puts the previous context back."""
    previous = install(ctx)
    try:
        yield ctx
    finally:
        install(previous)  # None: the next reading builds one from the environment again


def root():
    """The work folder: the one of the turn this thread runs, else the process's (`settings.root`)."""
    turn = getattr(_THREAD, "root", None)
    return turn if turn is not None else current().settings.root


@contextmanager
def turn_root(path):
    """Runs a block in the work folder `path` for this thread only (None: the process's), then puts the previous back."""
    before = getattr(_THREAD, "root", None)
    _THREAD.root = None if path is None else Path(path).resolve()
    try:
        yield _THREAD.root
    finally:
        _THREAD.root = before


def carry(function):
    """`function`, wrapped to run in the work folder of the turn that calls `carry`, whatever thread runs it.

    Outside a turn, `function` itself.
    """
    turn = getattr(_THREAD, "root", None)
    if turn is None:
        return function

    @functools.wraps(function)
    def in_turn_root(*args, **kwargs):
        with turn_root(turn):
            return function(*args, **kwargs)

    return in_turn_root


class PerRoot(collections.abc.MutableMapping):
    """A dictionary per work folder: a read or a write goes to the one of the current folder (`root()`).

    For the caches that belong to a folder (the project map, the recall index): two turns in two folders never read
    each other's. `state(folder)` gives the dictionary of one folder, for a thread that has to keep writing to it.
    """

    def __init__(self, factory):
        self._factory, self._by_root, self._lock = factory, {}, threading.Lock()

    def state(self, folder=None):
        key = str(folder if folder is not None else root())
        with self._lock:
            found = self._by_root.get(key)
            if found is None:
                found = self._by_root[key] = self._factory()
            return found

    def __getitem__(self, key):
        return self.state()[key]

    def __setitem__(self, key, value):
        self.state()[key] = value

    def __delitem__(self, key):
        del self.state()[key]

    def __iter__(self):
        return iter(self.state())

    def __len__(self):
        return len(self.state())

    def __repr__(self):
        return f"PerRoot({self.state()!r})"


def _set_part(part, field, value):
    if part == "settings":
        change(**{field: value})
        return
    with _LOCK:
        setattr(getattr(current(), part), field, value)
        _refresh_mirrors()


def _bound(part, field):
    return property(
        lambda module: getattr(getattr(current(), part), field), lambda module, value: _set_part(part, field, value)
    )


def bind(module_name, names, part="settings"):
    """Makes the module attributes `names` ({attribute: field}) read and write that part of the current context.

    `part` is "settings" (fields of `Settings`) or "turns" (fields of `Turns`). Several calls for one module add up.
    """
    module = sys.modules[module_name]
    unknown = sorted(set(names.values()) - _PARTS.get(part, frozenset()))
    if unknown:
        raise ValueError("not a field of {}: {}".format(part, ", ".join(unknown)))
    with _LOCK:
        bound = _BOUND.setdefault(module_name, {})
        bound.update({name: (part, field) for name, field in names.items()})
        module.__class__ = type(
            "BoundModule", (types.ModuleType,), {name: _bound(*where) for name, where in bound.items()}
        )
        _refresh_mirrors()


# ------------------------------------------------------------------------------------------- the state of the modules
# ADR 0014 item 4 (stage 3): each module that keeps state at module level declares it here, at import, under its name.
# The objects stay in their modules; the registry knows them, so that a new context can start with them empty
# (`reset_parts`) and so that tests/test_module_state.py can prove the list is complete.


@dataclasses.dataclass(frozen=True)
class Part:
    name: str  # the module that keeps the state
    objects: tuple  # its containers (dict, list, set, deque...), events and thread-locals
    reset: object  # () -> None that brings them back to their state at import; None: empty each container
    keep: str  # why the objects stay as they are across contexts ('' : they are reset): filled at import, read only
    close: object = None  # () -> threads: asks the threads of the module to stop and returns them, without waiting


_REGISTERED = []


def register(name, *objects, reset=None, initial=False, keep="", close=None):
    """Declare the module-level state of the module `name` (its `__name__`).

    Without `reset`, a reset empties each object (`clear()`): for caches and registries that start empty. `initial=True`
    keeps a copy of what the objects hold now (call it after they are filled) and a reset puts a fresh copy of it back:
    new lists and dicts inside, new events, unset. A module whose state needs more gives its own `reset`. `keep` names
    why the objects are never reset (a table filled at import, such as the route table): they then count as constants.
    `close()` asks the threads the module started to stop and returns them, without waiting: `close_parts` waits for
    them all (stage 4).
    """
    if not objects:
        raise ValueError("register: no object given for " + name)
    if keep and (reset is not None or initial):
        raise ValueError("register: an object kept is not reset (" + name + ")")
    if initial:
        if reset is not None:
            raise ValueError("register: reset or initial, not both (" + name + ")")
        snapshots = [(obj, _fresh(obj)) for obj in objects]

        def reset():
            for obj, snapshot in snapshots:
                _restore(obj, _fresh(snapshot))

    with _LOCK:
        _REGISTERED.append(Part(name, tuple(objects), reset, keep, close))


_LOCK_TYPES = (type(threading.Lock()), type(threading.RLock()))


def _fresh(value):
    """A copy of `value` that shares no container and no event with it (locks are new too); other objects are shared."""
    if isinstance(value, dict):
        copy = value.copy()  # keeps the class (defaultdict, OrderedDict) and its factory
        copy.clear()
        copy.update((key, _fresh(item)) for key, item in value.items())
        return copy
    if isinstance(value, list):
        return [_fresh(item) for item in value]
    if isinstance(value, set):
        return {_fresh(item) for item in value}
    if isinstance(value, collections.deque):
        return collections.deque((_fresh(item) for item in value), value.maxlen)
    if isinstance(value, threading.Event):
        fresh = threading.Event()
        if value.is_set():
            fresh.set()
        return fresh
    if isinstance(value, _LOCK_TYPES):
        return threading.RLock() if isinstance(value, type(threading.RLock())) else threading.Lock()
    return value


def _restore(obj, value):
    if isinstance(obj, dict):
        obj.clear()
        obj.update(value)
    elif isinstance(obj, list):
        obj[:] = value
    elif isinstance(obj, set):
        obj.clear()
        obj.update(value)
    elif isinstance(obj, collections.deque):
        obj.clear()
        obj.extend(value)
    elif isinstance(obj, threading.Event):
        if value.is_set():
            obj.set()
        else:
            obj.clear()


def registered():
    """The parts in the order they registered."""
    with _LOCK:
        return list(_REGISTERED)


def _empty(obj):
    if isinstance(obj, threading.Event):
        obj.clear()
    elif isinstance(obj, threading.local):
        obj.__dict__.clear()  # the calling thread's values; each thread starts again without them
    else:
        obj.clear()


def fresh_thread():
    """Forget what the calling thread holds for itself (its work folder, the turn it runs), as in a new thread: a thread
    that serves one piece of work after another (`scheduler`) never hands the folder of one to the next."""
    _THREAD.__dict__.clear()
    for part in registered():
        for obj in part.objects:
            if isinstance(obj, threading.local):
                obj.__dict__.clear()


def close_parts(timeout=5.0):
    """Stop the threads of every part: each is asked to stop first, the last registered first, then all are waited for
    within `timeout` seconds in all, so one slow thread does not use up the time of the others. Returns the names of the
    parts whose threads did not end in time, or whose close failed: they are daemons, the process ends anyway."""
    waiting, late = [], []
    for part in reversed(registered()):
        if part.close is None:
            continue
        try:
            threads = [t for t in part.close() or () if t is not None and t is not threading.current_thread()]
        except Exception:  # noqa: BLE001 — one part that fails to close does not keep the others running
            late.append(part.name)
            continue
        waiting.append((part.name, threads))
    deadline = time.monotonic() + timeout
    for name, threads in waiting:
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        if any(thread.is_alive() for thread in threads):
            late.append(name)
    return late


def stopping(stop, *threads):
    """The close of a module with service threads: `stop()` asks them to end; returns them, for close_parts to wait."""
    stop()
    return [thread for thread in threads if thread is not None]


def reset_parts():
    """Bring every registered state back to its state at import (the parts kept stay). Used between two test files that
    share a process (stage 5) and by a new context."""
    for part in registered():
        if part.keep:
            continue
        if part.reset is not None:
            part.reset()
        else:
            for obj in part.objects:
                _empty(obj)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
register(__name__, _REGISTERED, keep="the registry of the module state itself, filled at import by register")
register(__name__, _BOUND, keep="which module names read the context, filled at import by bind")
