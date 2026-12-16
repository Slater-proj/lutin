# ADR 0014 — One application context holds what the modules kept for themselves

Status: accepted by the maintainer on 2026-11-17 (plan step 5, item 1). Stage 1 implemented on 2026-11-21 (`src/lutin/app_context.py`), stage 2 on 2026-12-01 (V2 F-3b), stages 3 and 4 next (every module declares its state; service threads stop through their part), stage 5 for a first group of test files run in one process (`tests/group_runner.py`). Scope decided on 2026-11-17: the application context
only. The route table is left out: the French routes go away with the old page, and `/api/v1` already has its table (`api_v1.ROUTES`).

## Context

Plan step 5, item 1 asks for « an explicit application context in place of module-level state (which is why each test file needs its own process
today) », and its acceptance says « test files can share a process ». Counted on `cf30e93`:

- **The configuration is read from the environment when a module is imported.** `core.py` reads `LUTIN_RACINE`, `LUTIN_DONNEES`, `LUTIN_MEMOIRE`,
  `OLLAMA_URL`, `LUTIN_OUTIL_URL`, `LUTIN_PORT`, `LUTIN_CATALOGUE`, `LUTIN_MODELE`, `LUTIN_SANS_GARDE` and `LUTIN_SANS_DEMARRAGE` at import;
  `web.py` and `web_search.py` read five search addresses the same way. A second test file that sets other values after the first one imported Lutin
  gets the first one's. These names are used as module attributes across the code (`_m.RACINE` 56 times in `src`, `DONNEES` 80, `OLLAMA` 25,
  `SECURITE` 22) and written by the tests (`SECURITE` 24 times, `OLLAMA` 16, `RACINE` 5, `DONNEES` 5). No module imports them by value
  (`from .core import RACINE`): every use goes through the module, which leaves room for an indirection.
- **About 109 registries, caches and locks live at module level, in some 45 modules**: the running turns (`core.TOURS_ACTIFS`, written by six
  modules: the page, the scheduled tasks, the missions, Telegram, the automatic replies, `core`), the turn records (`turn_state`), the project map,
  the recall index, the probes of the machines, the engines and their servers, MCP connections, add-on threads, web caches. Nothing lists them, nothing
  empties them: a test file inherits what the previous one left.
- **Some modules start threads** (add-ons, background jobs, the scheduler, the machine watcher, the MCP watcher) that outlive what started them.
- **The tests do their own setup at import**: 131 of 158 files import `tests/context.py` (which sets the environment and patches `tempfile`),
  11 set the environment at module level, 32 start fake servers at module level.
- **The cost of a process is small**: importing `lutin.core`, `lutin.agent` and `lutin.api_v1` (93 modules) takes 0.46 to 0.55 s on this machine
  (three runs), about 80 s for 158 files in a suite of 10 to 25 minutes. Speed is not the reason for this item. The reasons are: one place that reads
  the environment, a known list of what a running Lutin holds, isolation between test files that does not depend on a process, and a home for the
  registry of running turns that a single `run_turn` needs (ADR 0012, « Not done yet »).

## Decision

1. **`src/lutin/app_context.py` defines `AppContext`**, made of:
   - `settings`: what is read from the environment, **read once**, by `AppContext.from_env(environ)` and nowhere else (the root of the work, the data and
     memory folders, the engine and tool addresses, the port, the catalogue, the default model, the two test switches, the search addresses). The English
     aliases of the environment variables planned for step 3 are added here, in one place.
   - `secrets` and `security`: the two tokens, `Securite`, `Appareils`, the PIN limiter, the LAN address, the model checker (today replaced by the launcher
     before the server starts).
   - `turns`: the registry of running turns with its lock, the root used by each turn, the background tasks shown in the status bar.
   - a list of **registered parts**: `register(name, reset=..., close=...)`.
2. **One context per process at a time**, held in a module-level slot: `app_context.current()`, `install(ctx)`, and `scope(ctx)` for tests (installs,
   then closes and restores). Not a `ContextVar`: the server answers each request in a new thread, and a new thread does not start in the context of the
   thread that created it on the usual build of Python. Two test files can share a process one after the other, not at the same time.
3. **The names stay, they read through the context.** `core` (and `web`, `web_search`) give their module a class with properties
   (`sys.modules[__name__].__class__ = ...`, allowed since Python 3.5): `core.RACINE` reads `current().settings.root`, and `core.RACINE = x` writes it.
   **The module's dictionary keeps a mirror** of each name, refreshed by the setter and by `install()`. Without it, `mock.patch.object` cannot restore
   the value (it reads the original from the module's dictionary, and when the name is missing it deletes the attribute on exit and fails); with it,
   a patch, a plain assignment by a test and a new context all leave the context and the mirror equal (checked on Python 3.14.7 with a probe, outside the
   repository). The bare names inside `core.py` (about 50 uses) read the mirror and need no change. `settings` is frozen: a change (the work root,
   `definir_racine`) goes through one function of `app_context`, which refreshes the mirrors. No call site outside `core` changes in this stage.
4. **Each module that keeps state registers it** (`reset` empties its caches and registries, `close` stops its threads and joins them, bounded in time),
   at import, under its own name. The registries stay where they are, in their modules: moving 109 objects into one class would rewrite most of the code
   during the feature freeze, for no change a person sees. `AppContext.close()` closes the parts in reverse order of registration.
5. **A conformance test proves the list is complete**, as the access test does for the routes: it imports every module of `src/lutin`, finds every
   module-level dictionary, list, set, deque, lock and event, and fails for any that is neither in a registered part nor marked constant. Constant tables
   are made immutable where it costs nothing (tuple, `frozenset`, `types.MappingProxyType`); the others are listed in the test with the reason.
6. **The tests**: `tests/context.py` installs a fresh context built from the environment it sets. `tests/run_tests.py` keeps one process per file
   by default and gains a mode that runs a group of files in one process, each in its own `scope`. A file joins the group when it does its setup in
   `setUpModule` instead of at import; files are moved when they are touched, not all at once.

## Stages (one commit each, the full suite after each)

1. `app_context.py`, the settings read once, the module classes and their mirrors. No behaviour change; tests of the context, including a patch, an
   assignment and a change of context.
2. The registry of running turns moves into `turns`, with `turn_runner` (ADR 0015, done first on `core`'s dictionaries) and Stop and the abandon of
   a frozen turn (`core.arreter_conversation`, `_rendre_la_main`).
   Done on 2026-12-01: `app_context.Turns` holds the seats, their work folders, the lock, and the background tasks with their lock;
   `AppContext.turns` is one. `bind(..., part="turns")` makes `core.ACTIVE_TURNS`, `TURNS_ROOT`, `TURNS_LOCK`, `BACKGROUND_TASKS` and
   `TASKS_LOCK` read it, with their mirrors, so a new context starts with no turn and the old turns come back with the old context.
   `turn_runner`, Stop (`core.stop_conversation`) and the abandon (`core._hand_back`) read the registry through these names and were
   not moved. The names are never assigned, only filled and emptied, so every holder of the dictionary sees the same one.
3. `register` in every module with state; the conformance test.
   Done on 2026-12-04 (V2 F-3b): `app_context.register(name, *objects, reset=, initial=, keep=)`, called at the end of each of the 71
   modules that keep state (126 objects). Without an option a reset empties the objects; `initial=True` puts back a fresh copy of what
   they held when declared (new inner lists, dicts and events); `keep=` names why a table filled at import (the route table, the engines
   known, read-only tables whose name another module changes) is never reset. `reset_parts()` resets every part; it is not called by
   `install` yet (stage 5 decides when). `tests/test_module_state.py` imports every module and fails for a dict, list, set, deque, event
   or thread-local defined at module level that a function anywhere changes (read by name, so it can only find too much) and that is not
   declared; for a declared container that holds values after import with no reset; and when a reset does not bring the state back.
   The names bound to the context (`bind`) are context state, not module state. Locks and conditions guard state and carry none: not
   counted. Not seen: a change through another name (`cache = CACHE`), and a module name rebound with `global` (scalars).
4. `close` for the modules that start threads.
   Done on 2026-12-04 (V2 F-3b): `register(..., close=)` takes a function that asks the module's threads to stop and returns them,
   without waiting (`app_context.stopping(stop, *threads)`). `close_parts(timeout)` (and `AppContext.close`) asks every part, the last
   registered first, then waits for all their threads on one deadline, so a slow thread does not use up the time of the others; it
   returns the parts that were late or whose close failed. Eight service loops have one: the add-on check, mail, Telegram, X, the
   background jobs, the missions, the scheduler and the MCP watcher. The scheduler, the add-on check and the MCP watcher looped on
   `sleep` with no way out: they now wait on a stop event, and start only once. `tests/test_thread_starts.py` lists every `Thread` and
   `Timer` written in `src/lutin` with its kind (service, work that ends with its job, or the process's own: start-up checks, the tray,
   the restart), fails for a new one not listed, checks that each service module declares a close, and starts the eight services with
   harmless steps to check that `close_parts` stops them and that they start again. Nothing calls `close_parts` at the end of the
   process yet: the threads are daemons; stage 5 calls it from `scope`.
5. The runner's group mode and a first group of test files (those that import `context.py`, start no server and set nothing at import).
   Done on 2026-12-04 (V2 F-3b): `tests/group_runner.py` runs files one after the other in one process. For each, a fresh context
   (`scope(AppContext.from_env())`), then `close_parts` and `reset_parts`, and the environment variables, the working folder,
   `sys.argv`, `sys.path` and the test modules it imported are put back. A file joins with a top-level line `GROUPED = True`; 23
   files do (they import `context.py`, touch no environment variable and start no server). `run_tests.py --group` (or
   `LUTIN_TESTS_GROUPE=1`) runs them in one process and the others one each; the default stays one process per file.
   `tests/test_test_groups.py` runs each grouped file alone and in the group, in both orders, and fails when a count (run,
   failures, errors, skipped) differs; with two fixture files it checks that what a file leaves behind (a variable, a folder,
   module state, a running service, a changed setting) is gone for the next. A patch of a module function is the file's to undo:
   the runner cannot see it, and the comparison of results is what keeps such a file out of the group.

Acceptance: item 1 is done when stage 5 runs a group of test files in one process with the same results as one process each, and the
conformance test passes. Moving all 158 files is not part of it.

## Not chosen

- **Passing the context as a parameter to every function**: the most explicit, but it rewrites the signatures of most of the code during the feature
  freeze, with a large risk and no visible gain.
- **A `ContextVar`**: it would allow two contexts at the same time in one process, which nothing needs; it does not follow new threads (the server
  starts one per request), so every thread start would have to copy it.
- **A `reset()` per module without a context**: cheap, but the configuration would still be read at import, and nothing would say what the list is.
- **Module `__getattr__` (PEP 562) instead of a module class**: it only answers names that are missing, so an assignment by a test (`core.OLLAMA = ...`)
  would create a real attribute that the context would not see.
- **Properties without the mirror**: `mock.patch.object` fails on exit (it deletes the attribute, and a property without a deleter refuses), and a
  deleter could not know the value to put back.

## Consequences

- The environment is read in one place; a test sets a value by building its context, not by ordering imports.
- Every piece of state that a running Lutin holds is named, and a new one cannot be added without registering it (the conformance test fails).
- `core`'s module class is unusual Python; it is limited to the names listed in stage 1 and documented in `app_context.py`. A write to the context
  that bypasses `app_context` would leave a mirror stale: `settings` is frozen for that reason.
- No user data and no stored format change: this is about memory, not disk.

## Way back

Each stage is one commit. Before stage 3 the old names still work as before; reverting stages 1 and 2 brings back the module attributes as they are
today.

The maintainer accepted the principle, the stages and the acceptance on 2026-11-17, to be done after ADR 0015.

## Amendment, 2026-12-01: the work folder per turn (V2 F-3a)

Decision 2 keeps one context per process. The work folder is the one setting that cannot be: before F-3a a turn changed the
process's `ROOT` (`activate_work` → `set_root`), so a turn in another folder than a running one was refused (`workspace_conflict`).
`docs/v2/IMPLEMENTATION_PLAN.md` F-3a asks that two conversations in two folders run at the same time, each tool seeing its own.

1. **The seat holds the turn's folder** (`turn_runner.Seat.root`), and `Seat.run` runs the turn inside `app_context.turn_root(root)`:
   a thread-local value, as `core.TURN_LOCAL.stop` already is for the stop event.
2. **The code that follows the turn reads `app_context.root()`**: the turn's folder in the thread of a turn, the process's
   (`settings.root`) everywhere else. The reads of `_m.ROOT` in 16 modules (tools, prompt, recall, project map, storage...) and the
   three bare reads inside `core` call it. **`core.ROOT` stays the process's folder**, the one the page shows, read only by the code
   that manages it (`core`, `turn_runner`, `workspace_manager`; a test fails on any other read). A write (`core.ROOT = x`, a patch,
   `set_root`) still changes the process's folder.

   First tried: the property of `ROOT` returning `app_context.root()`, which left the 49 reads unchanged. It is wrong on CPython
   3.14: after its first run, an attribute read on a module (`core.ROOT` in bytecode) is specialised to read the module's dictionary,
   the mirror of decision 3, so the second read in a turn gave the process's folder (seen on the CI's Linux 3.14 series, reproduced
   on 3.14.8 with a probe; 3.12 always calls the property). The reads through `core_proxy` were not affected (a `getattr` call is not
   specialised), but nothing would have stopped a direct read. With this form, the property and the mirror are always equal, as
   decision 3 requires.
3. **A thread a turn starts receives it explicitly**: `app_context.carry(function)`. Two such threads read the folder today: the reads
   run together (`agent/tool_calls.grouped_reads`) and the background build of the project map (`project_map.refresh_plan`).
4. **Caches that belong to a folder are kept per folder**: `app_context.PerRoot`, a dictionary per folder behind the same name, for the
   project map (`PLAN`) and the recall index (`RECALL`, `INDEX_CACHE`, updated under one lock).
5. **The process's folder** (the one the page shows) still follows a turn that starts while no turn works elsewhere, as in 1.x; a
   turn that starts while another works in another folder leaves it alone. Choosing a folder (`choose_work`) is no longer refused
   while a turn works elsewhere. Removing or moving a folder a turn works in is still refused. `workspace_conflict` stays for a
   conversation whose folder can no longer be used (removed from the list, missing).

Not chosen: passing the folder as a parameter to every tool (the explicit form, kept for when the context is passed, F-3b); a
`ContextVar` (a new thread does not inherit it either, so `carry` would still be needed, and the rest of the turn state is thread-local).

Known limits: an MCP server starts in the folder of the turn that first needs it and is shared by the turns after it (as when the
folder changed in 1.x); a thread started by a turn without `carry` sees the process's folder (tests: `tests/test_turn_root.py`,
which fails if `carry` is dropped from the grouped reads, or if a tool reads `_m.ROOT` again).
