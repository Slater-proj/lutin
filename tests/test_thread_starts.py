"""Every thread Lutin starts is known, and the service threads stop on request (ADR 0014, item 5: stage 4).

Each `threading.Thread(...)` or `threading.Timer(...)` written in `src/lutin` is listed in `STARTS`, keyed by its file,
the function that starts it and its target, with one of three kinds:

- `service`: a loop that runs as long as its feature is on. Its module declares a part with `close`
  (`app_context.register(..., close=...)`), and `app_context.close_parts()` stops it.
- `work`: a thread that ends with its job (a download, a copy, a probe, a heartbeat for one answer).
- `process`: a thread of the process itself (start-up checks, the tray, the restart after an update). Only the entry
  points start them, never a context of the tests.

A new thread start fails the test until it is listed here with its kind, so a service loop cannot be added without the
`close` that a new context (and the end of the tests) needs.
"""

import ast
import os
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-threads-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

import lutin  # noqa: E402
from lutin import (  # noqa: E402
    addons,
    addons_mail,
    addons_telegram,
    addons_x,
    app_context,
    background_jobs,
    goals,
    heartbeats,
    map_jobs,
    mcp,
    mission,
    scheduled_tasks,
    scheduler,
    team,
)

SRC = Path(lutin.__file__).resolve().parent

SERVICE, WORK, PROCESS = "service", "work", "process"
STARTS = {
    # services: they loop while their feature is on, and stop with close_parts
    "addons.py::start_active::loop_verification": SERVICE,
    "addons_mail.py::start::loop": SERVICE,
    "addons_telegram.py::start::loop": SERVICE,
    "addons_x.py::start::loop": SERVICE,
    "mcp.py::_watch::loop": SERVICE,
    "team.py::__init__::self._run": WORK,  # one step of an agent, when several work together: the loop takes its result
    "scheduler.py::add::self._tick": SERVICE,  # the one clock of the clients below (ADR 0051)
    "scheduler.py::_tick::self._lend": SERVICE,  # the threads it lends them, ended with it
    # work: each ends with its job
    "console/app.py::run::self._read": WORK,  # one answer read apart from the keyboard
    "console/app.py::run::self._watch": WORK,  # the downloads shown under the box, ended when the person leaves
    "console/host.py::start::lambda: (supervise(self._run, writer=self.said.append), setattr(self, 'over', True))": WORK,  # the server behind the console, ended with it
    "prepare.py::launch::_work": WORK,  # the first launch in one button, stopped by the person
    "research.py::_launch::_guarded": WORK,  # one deep research, paused or stopped by the person
    "access.py::update::work": WORK,
    "agent/long_reading.py::start::work": WORK,  # a long document read for a brief, stopped when the card is closed
    "agent/second_answer.py::start::work": WORK,  # another model answers beside, stopped when the panel is closed
    "asgi/adapter.py::_in_thread::target": WORK,  # one request (ADR 0054), as socketserver did for the server of 2.x
    "batches.py::step::one": WORK,  # one file of a batch (ADR 0043): the step waits for them all
    # sends the turn that just ended to the OTLP collector the person configured (one at a time, ends with the request)
    "otlp_export.py::turn_ended::_send_last_turn": WORK,
    "addons_comfyui/download.py::start_download::_download": WORK,
    "agent/models.py::install_model::work": WORK,
    "project_index.py::ensure_fresh::_run": WORK,
    "project_meaning.py::start::_run": WORK,  # the vectors of the files of a project (3.0, F.2), one run per project
    "recall_meaning.py::start::_run": WORK,  # those of the documents and of the past conversations, one run at a time
    "agent/scribe.py::start_scribe::_background_scribe": WORK,
    "api_v1/automation.py::run_scheduled_task::lambda: _scheduled_tasks.execute(identifier)": WORK,
    "api_v1/first_run.py::start_speed_test::work": WORK,
    "api_v1/skill_library.py::index_skill_repository::lambda: _skills.build_index(repo)": WORK,
    "calibration.py::start::work": WORK,
    "model_limits.py::launch::work": WORK,
    "optional_engines.py::convert::_convert": WORK,  # a GGUF converted into a pack (3.0, E.7), one at a time, stopped on request
    "memory_peak.py::__init__::self._read": WORK,  # reads the free memory while a measure runs, ended with it
    "llamacpp_tuning.py::launch::work": WORK,  # the search for the best experts placement (2.1): ends with its trials
    "core.py::start_bench_series::run_series": WORK,
    "core.py::stop_conversation::_hand_back": WORK,
    "engine_bench.py::launch::work": WORK,
    "fit_assistant.py::machine::_probe": WORK,  # the facts of the machine (3.0, E.3), one reading at a time
    "followed_jobs.py::start::_watch": WORK,
    "followed_jobs.py::recover::_watch_adopted": WORK,  # a job re-attached after a restart: one watcher each, ends with the process
    "engine_catalog.py::in_background::work": WORK,
    "engine_metrics.py::launch::work": WORK,
    "engine_updates.py::in_background::work": WORK,
    "engines.py::__enter__::self._read": WORK,
    "engines.py::launch_task::work": WORK,
    "exllamav3.py::download_model::_follow_size": WORK,
    "health.py::folder_size::redo": WORK,
    "locations.py::copy_models::work": WORK,
    "machine_probe.py::measure_read::work": WORK,  # the readers of the disk measure, waited for before it answers
    "machines/node.py::node_enable::cached_cards": WORK,
    "machines/node.py::node_info::work": WORK,
    "machines/probing.py::watch::work": WORK,
    "machines/probing.py::states_without_waiting::_probe_in_background": WORK,
    "machines/routing.py::remote_models::work": WORK,
    "machines/sharing.py::remote_conversations::work": WORK,
    "mcp.py::ouvrir::self._lire_sortie": WORK,
    "mcp.py::ouvrir::self._lire_erreurs": WORK,
    # the POST of one request to an HTTP connector, aside so that Stop is heard while it waits (RUNTIME-004)
    "mcp.py::_send_request::post": WORK,
    "model_fit.py::ready_profile::work": WORK,
    "model_info.py::ask::work": WORK,
    "power.py::host_is_up::probe": WORK,
    "project_map.py::refresh_plan::_context.carry(work)": WORK,
    "server/chat_stream.py::_chat::heartbeat": WORK,
    "tools/process.py::start_process::read_stream": WORK,
    "workspaces.py::with_timeout::work": WORK,
    # the process itself: restart, shutdown, start-up checks, serving, tray
    "access.py::restart::os._exit": PROCESS,
    # the trial's ComfyUI server is a program of its own (python -I, ADR 0034): each tool call answers from a thread of
    # that process, so that « interrupt » is heard while « run_workflow » waits
    "mcp_servers/comfyui.py::main::lambda m=message: _send(m, answer(m))": PROCESS,
    "access.py::work::restart": PROCESS,
    "power.py::schedule_shutdown::power_off": PROCESS,
    "serving.py::also_listen_locally::local.serve_forever": PROCESS,
    "serving.py::main::_m.watch_loop": PROCESS,
    "serving.py::main::lambda: webbrowser.open(address + ('/#pin=' + pin if pin else ''))": PROCESS,
    "startup.py::start_server::check_models": PROCESS,
    "startup.py::start_server::check_lutin_loop": PROCESS,
    "startup.py::start_server::check_engines_loop": PROCESS,
    "tray.py::open_interface::lambda: webbrowser.open(address_opening(folders, cfg))": PROCESS,
    "tray.py::command::lambda: cli.supervise(serveur.lancer, writer=lambda text: log(folders, text)) or "
    "user32.PostMessageW(zone.hwnd, WM_CLOSE, 0, 0)": PROCESS,
    "tray.py::action::lambda: message(t('Lutin : code PIN'), pin_code(self.dossiers))": PROCESS,
    "tray.py::action::self.serveur.redemarrer": PROCESS,
    "tray.py::action::self.mettre_a_jour": PROCESS,
    "tray.py::action::self.quitter": PROCESS,
}
SERVICE_MODULES = {
    "addons.py": addons,
    "addons_mail.py": addons_mail,
    "addons_telegram.py": addons_telegram,
    "addons_x.py": addons_x,
    "mcp.py": mcp,
    "scheduler.py": scheduler,
}
# The clients of the scheduler: they have no thread of their own, and still say how their work in progress is stopped.
CLIENTS = (background_jobs, goals, heartbeats, map_jobs, mission, scheduled_tasks, team)


def thread_starts():
    """'file::function::target' -> count, for every Thread or Timer written in src/lutin."""
    found = {}
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
            if name not in ("Thread", "Timer"):
                continue
            holder = node
            while holder in parents and not isinstance(holder, (ast.FunctionDef, ast.AsyncFunctionDef)):
                holder = parents[holder]
            where = holder.name if isinstance(holder, (ast.FunctionDef, ast.AsyncFunctionDef)) else "<module>"
            target = next((k.value for k in node.keywords if k.arg == "target"), None)
            if target is None and name == "Timer" and len(node.args) > 1:
                target = node.args[1]
            # ast.unparse writes `lambda : x` before Python 3.11 and `lambda: x` after: one key on every version
            text = re.sub(r"\blambda\s+:", "lambda:", ast.unparse(target)) if target is not None else "?"
            key = f"{path.relative_to(SRC).as_posix()}::{where}::{text}"
            found[key] = found.get(key, 0) + 1
    return found


class ThreadStarts(unittest.TestCase):
    def test_every_thread_start_is_listed_with_its_kind(self):
        found = thread_starts()
        self.assertGreater(len(found), 40, "the reading finds the thread starts of src/lutin")
        self.assertEqual(sorted(set(found) - set(STARTS)), [], "a new thread start: list it in STARTS with its kind")
        self.assertEqual(sorted(set(STARTS) - set(found)), [], "a listed thread start is gone: take it out of STARTS")

    def test_a_module_with_a_service_thread_declares_its_close(self):
        closes = {part.name for part in app_context.registered() if part.close is not None}
        for key, kind in STARTS.items():
            if kind == SERVICE:
                module = SERVICE_MODULES[key.split("::")[0]]
                self.assertIn(module.__name__, closes, f"{key}: register(__name__, ..., close=...) in its module")

    def test_each_client_of_the_scheduler_declares_its_close(self):
        joined = {p.name for p in SRC.rglob("*.py") if "scheduler.join(" in p.read_text(encoding="utf-8")}
        self.assertEqual(
            joined, {m.__name__.split(".")[-1] + ".py" for m in CLIENTS}, "a new client: list it in CLIENTS"
        )
        closes = {part.name for part in app_context.registered() if part.close is not None}
        self.assertEqual([m.__name__ for m in CLIENTS if m.__name__ not in closes], [])

    def test_the_process_threads_stay_in_the_entry_points(self):
        # mcp_servers/comfyui.py is the entry point of a program of its own (ADR 0034), never imported by Lutin
        entry_points = {"access.py", "power.py", "serving.py", "startup.py", "tray.py", "mcp_servers/comfyui.py"}
        for key, kind in STARTS.items():
            if kind == PROCESS:
                self.assertIn(key.split("::")[0], entry_points, f"{key}: a context of Lutin cannot stop it")


class CloseParts(unittest.TestCase):
    """The services really stop: started with their steps made harmless (no network, no model), then closed."""

    def setUp(self):
        quiet = {
            (addons_mail, "one_read"): lambda: 0,
            (addons_telegram, "one_read"): lambda: addons_telegram.ALIVE["stop"].wait(0.05) or 0,
            (addons_x, "publish_due"): lambda: None,
            (addons_x, "read_mentions"): lambda: 0,
            (background_jobs, "one_step"): lambda: False,
            (goals, "one_step"): lambda: False,
            (heartbeats, "one_step"): lambda: False,
            (map_jobs.Runner, "tick"): lambda self: None,
            (mission, "one_step"): lambda: False,
            (team, "step"): lambda: False,
            (scheduled_tasks, "run_first_due"): lambda: None,
            (addons, "read_state"): dict,  # start_active starts no add-on: each is started on its own here
        }
        for (module, name), stand_in in quiet.items():
            original = getattr(module, name)
            setattr(module, name, stand_in)
            self.addCleanup(setattr, module, name, original)
        self.addCleanup(app_context.close_parts, 5.0)

    def start_all(self):
        addons.start_active()
        for module in (addons_mail, addons_telegram, addons_x, background_jobs, goals, heartbeats, mission):
            module.start()
        team.ensure_loop()
        scheduled_tasks.start()
        map_jobs.start()
        mcp._watch()
        return {
            "addons": addons.VERIFICATION["fil"],
            "mail": addons_mail.ALIVE["fil"],
            "telegram": addons_telegram.ALIVE["fil"],
            "x": addons_x.ALIVE["fil"],
            "jobs": background_jobs.ALIVE["fil"],
            "mission": mission.ALIVE["fil"],
            "goals": goals.ALIVE["fil"],
            "heartbeats": heartbeats.ALIVE["fil"],
            "map": map_jobs.RUNNER["thread"],
            "team": team.ALIVE["fil"],
            "scheduler": scheduled_tasks.LOOP["fil"],
            "mcp": mcp.WATCHER[0],
        }

    def test_close_parts_stops_every_service_thread(self):
        threads = self.start_all()
        self.assertEqual([n for n, t in threads.items() if not t.is_alive()], [], "every service runs")
        self.assertEqual(self.start_all(), threads, "a second start keeps the thread that runs")
        started = time.monotonic()
        self.assertEqual(app_context.close_parts(5.0), [], "no part is late")
        self.assertLess(time.monotonic() - started, 5.0)
        self.assertEqual([n for n, t in threads.items() if t.is_alive()], [], "every service thread has ended")
        self.assertEqual(mcp.WATCHER, [], "the watcher can start again")

    def test_a_service_starts_again_after_close(self):
        first = self.start_all()
        self.assertEqual(app_context.current().close(5.0), [], "closing the context closes the parts")
        self.assertEqual([n for n, t in first.items() if t.is_alive()], [])
        app_context.reset_parts()  # a new context: the services start from their state at import
        again = self.start_all()
        for name, thread in again.items():
            self.assertIsNot(thread, first[name], name)
            self.assertTrue(thread.is_alive(), f"{name} runs again")

    def test_close_parts_waits_for_a_thread_that_takes_a_moment_to_end(self):
        stop = threading.Event()

        def slow_to_end():
            stop.wait()
            time.sleep(0.3)  # it saves what it was doing before it ends

        slow = threading.Thread(target=slow_to_end, daemon=True)
        slow.start()
        app_context.register("test_thread_starts.slow", {}, close=lambda: app_context.stopping(stop.set, slow))
        self.addCleanup(app_context._REGISTERED.remove, app_context.registered()[-1])
        self.assertEqual(app_context.close_parts(5.0), [])
        self.assertFalse(slow.is_alive(), "close_parts returned after the thread ended")

    def test_a_close_that_fails_or_lags_is_reported_and_the_others_still_close(self):
        stop = threading.Event()
        lagging = threading.Thread(target=stop.wait, daemon=True)
        lagging.start()
        self.addCleanup(stop.set)

        def fails(timeout):
            raise RuntimeError("broken close")

        app_context.register("test_thread_starts.fails", {}, close=fails)
        app_context.register("test_thread_starts.lags", {}, close=lambda: app_context.stopping(lambda: None, lagging))
        for part in app_context.registered()[-2:]:
            self.addCleanup(app_context._REGISTERED.remove, part)
        threads = self.start_all()
        late = app_context.close_parts(0.5)
        self.assertEqual(sorted(late), ["test_thread_starts.fails", "test_thread_starts.lags"])
        self.assertEqual([n for n, t in threads.items() if t.is_alive()], [], "the other services closed anyway")


if __name__ == "__main__":
    unittest.main()
