"""The server start (`startup.start_server`, `serving.main`), the listening address and the data migration at start.

What is fixed here, with no port opened and no thread started (everything that would bind or spawn is replaced):
- by default Lutin listens on 127.0.0.1 only; exposing it on the network needs the explicit level (and an imposed
  address is refused at the local level, an invalid one at every level);
- the security object, the device store and the token store come from the configuration folder;
- the PIN is made only at the network level, the background loops only when the update checks are on;
- a taken port or an invalid security configuration stops the start BEFORE any background work begins;
- `schema_migrations.at_start` runs a data migration only when the person asked (`--migrate` or `migration_auto`),
  otherwise it only says what waits. Never a real migration: `pending` and `run` are replaced.
"""

import json
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-coverage-start-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import config, schema_migrations, security, serving, standalone_pages, startup  # noqa: E402
from lutin import core as A  # noqa: E402


class FakeThread:
    """Records what would have started; never runs the target."""

    started = []  # noqa: RUF012 — a record shared by the fakes, reset by `fake_threading`

    def __init__(self, group=None, target=None, name=None, args=(), kwargs=None, daemon=None):
        self.target, self.name, self.daemon = target, name, daemon

    def start(self):
        FakeThread.started.append(self)


class FakeTimer(FakeThread):
    def __init__(self, interval, function, args=None, kwargs=None):
        super().__init__(target=function, name="timer")
        self.interval = interval


class StopLoop(Exception):
    """Raised by a replaced `sleep` to leave an endless loop."""


def fake_threading():
    """What `threading` is for the module under test: threads are recorded, `excepthook` is a plain attribute."""
    FakeThread.started = []
    return types.SimpleNamespace(Thread=FakeThread, Timer=FakeTimer, excepthook=None, started=FakeThread.started)


def folders_in(base):
    paths = {name: Path(base) / name for name in ("config", "donnees", "memoire", "cache")}
    for p in paths.values():
        p.mkdir(parents=True, exist_ok=True)
    return paths


def config_with(**securite):
    cfg = json.loads(json.dumps(config.DEFAULTS))
    cfg["securite"].update(securite)
    cfg["verifier_maj"] = False
    return cfg


class CoreState:
    """Saves and restores the module state `start_server` and `main` set on `core`."""

    NAMES = ("SECURITY", "PORT", "DEVICES", "API_TOKENS", "MODEL_CHECKER", "IP_LAN")

    def save_core(self):
        saved = {name: getattr(A, name) for name in self.NAMES}
        self.addCleanup(lambda: [setattr(A, name, value) for name, value in saved.items()])
        hook = sys.excepthook
        self.addCleanup(lambda: setattr(sys, "excepthook", hook))


class StartServer(CoreState, unittest.TestCase):
    """`startup.start_server`: what it sets on `core`, in which order, with what it starts."""

    def setUp(self):
        self.save_core()
        self.folders = folders_in(tempfile.mkdtemp(prefix="lutin-start-folders-"))
        self.written = []
        self.calls = []
        self.threads = fake_threading()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(startup, "threading", self.threads))
        stack.enter_context(mock.patch.object(startup.hardware, "detect", lambda: {"gpu": "none"}))
        stack.enter_context(mock.patch.object(startup, "prepare_environment", lambda *a: self.calls.append("prepare")))
        stack.enter_context(mock.patch.object(startup, "ensure_ollama_runs", lambda *a: self.calls.append("ollama")))
        stack.enter_context(mock.patch.object(A, "main", lambda: self.calls.append("main")))
        stack.enter_context(mock.patch.object(A, "settings", lambda: {"migration_auto": False}))
        self.at_start = stack.enter_context(
            mock.patch.object(schema_migrations, "at_start", lambda *a: self.calls.append(("at_start", a[1])))
        )
        self.dict_environment = mock.patch.dict(os.environ, {}, clear=False)
        self.dict_environment.start()
        self.addCleanup(self.dict_environment.stop)
        os.environ.pop("LUTIN_MIGRER", None)
        os.environ.pop("LUTIN_SANS_NAVIGATEUR", None)

    def start(self, cfg, **more):
        startup.start_server(cfg, self.folders, writer=self.written.append, **more)

    def test_by_default_the_server_is_local_only_and_nothing_runs_in_the_background(self):
        self.start(config_with())
        self.assertEqual(A.SECURITY.niveau, security.LOCAL)
        self.assertEqual(A.SECURITY.valider(), [])
        # whatever the network address is, the address to bind stays the machine itself
        self.assertEqual(security.address_listening(A.SECURITY, "192.168.1.5"), "127.0.0.1")
        self.assertEqual(A.PORT, 8777)
        self.assertEqual(self.threads.started, [], "no update check when the setting is off")
        self.assertEqual(self.calls, ["prepare", "ollama", ("at_start", False), "main"], "the server runs last")

    def test_the_device_and_token_stores_live_in_the_configuration_folder(self):
        self.start(config_with(port="9001"))
        self.assertEqual(A.PORT, 9001, "the port is read as a number")
        self.assertIsInstance(A.DEVICES, security.Devices)
        self.assertEqual(A.DEVICES.fichier, self.folders["config"] / "appareils.json")
        self.assertEqual(A.API_TOKENS.file, self.folders["config"] / "api_tokens.json")
        self.assertFalse(A.API_TOKENS.on, "the OpenAI endpoint is off until someone turns it on")

    def test_listening_on_the_network_needs_the_explicit_level(self):
        self.start(config_with(niveau="reseau"))
        self.assertEqual(A.SECURITY.niveau, security.RESEAU)
        self.assertEqual(security.address_listening(A.SECURITY, "192.168.1.5"), "192.168.1.5")
        self.start(config_with(niveau="reseau", ecoute="0.0.0.0"))
        self.assertEqual(security.address_listening(A.SECURITY, "192.168.1.5"), "0.0.0.0")
        # the imposed address at the local level is refused (valider) and, anyway, never used
        self.start(config_with(niveau="local", ecoute="0.0.0.0"))
        self.assertTrue(A.SECURITY.valider(), "refused: serving.main stops on it")
        self.assertEqual(security.address_listening(A.SECURITY, "192.168.1.5"), "127.0.0.1")

    def test_the_no_browser_choice_and_the_migrate_flag_are_passed_on_and_consumed(self):
        os.environ["LUTIN_MIGRER"] = "1"
        self.start(config_with(), ouvrir_navigateur=False)
        self.assertEqual(os.environ.get("LUTIN_SANS_NAVIGATEUR"), "1")
        self.assertIn(("at_start", True), self.calls)
        self.assertNotIn("LUTIN_MIGRER", os.environ, "read once: a restart does not migrate again")

    def test_the_update_checks_start_as_daemon_threads_only_when_the_setting_is_on(self):
        cfg = config_with()
        cfg["verifier_maj"] = True
        self.start(cfg)
        self.assertEqual(
            [(t.name, t.daemon) for t in self.threads.started],
            [("verification-modeles", True), ("verification-lutin", True), ("verification-moteurs-boucle", True)],
        )
        self.assertTrue(callable(A.MODEL_CHECKER))

    def test_the_models_check_never_blocks_and_says_why_it_failed(self):
        cfg = config_with()
        cfg["verifier_maj"] = True
        self.start(cfg)
        check_models = self.threads.started[0].target
        with mock.patch.object(startup.updates, "check", side_effect=RuntimeError("no network")):
            check_models()
        self.assertEqual(len(self.written), 1)
        self.assertIn("no network", self.written[0])

    def test_the_buttons_of_the_models_tab_force_the_check_with_the_configuration_read_again(self):
        self.start(config_with())
        seen = []
        with (
            mock.patch.object(startup.updates, "check", lambda *a, **k: seen.append((a, k)) or {"ok": True}),
            mock.patch.object(startup.config, "load", lambda folders: {"fresh": True}),
        ):
            self.assertEqual(A.MODEL_CHECKER("modeles"), {"ok": True})
        args, kwargs = seen[0]
        self.assertEqual(args[1], {"fresh": True})
        self.assertEqual((kwargs["force"], kwargs["portee"]), (True, "modeles"))

    def test_the_lutin_check_loop_survives_a_failure_and_sleeps_between_two_checks(self):
        cfg = config_with()
        cfg["verifier_maj"] = True
        self.start(cfg)
        loop = self.threads.started[1].target
        sleeps = []

        def sleeper(seconds):
            sleeps.append(seconds)
            raise StopLoop

        with (
            mock.patch.object(startup.updates, "check_lutin", side_effect=OSError("offline")) as check,
            mock.patch.object(startup, "time", types.SimpleNamespace(sleep=sleeper)),
            self.assertRaises(StopLoop),
        ):
            loop()
        check.assert_called_once_with(self.folders)
        self.assertEqual(sleeps, [6 * 3600], "at most one check every six hours")

    def test_the_engines_loop_waits_after_the_start_then_checks_and_survives_a_failure(self):
        cfg = config_with()
        cfg["verifier_maj"] = True
        self.start(cfg)
        loop = self.threads.started[2].target
        sleeps = []

        def sleeper(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 2:
                raise StopLoop

        from lutin import engine_catalog, engine_updates

        with (
            mock.patch.object(engine_updates, "in_background", side_effect=OSError("offline")) as updates_call,
            mock.patch.object(engine_catalog, "in_background") as catalog_call,
            mock.patch.object(startup.config, "load", lambda folders: {"catalogue_moteurs_url": "https://x.test/c"}),
            mock.patch.object(startup, "time", types.SimpleNamespace(sleep=sleeper)),
            self.assertRaises(StopLoop),
        ):
            loop()
        self.assertEqual(sleeps, [20, 6 * 3600], "the page and Ollama do not wait for this first check")
        updates_call.assert_called_once_with()
        catalog_call.assert_not_called()  # the first failure ended the round, the loop went on to sleep

        sleeps.clear()
        with (
            mock.patch.object(engine_updates, "in_background"),
            mock.patch.object(engine_catalog, "in_background") as catalog_call,
            mock.patch.object(startup.config, "load", lambda folders: {"catalogue_moteurs_url": "https://x.test/c"}),
            mock.patch.object(startup, "time", types.SimpleNamespace(sleep=sleeper)),
            self.assertRaises(StopLoop),
        ):
            loop()
        catalog_call.assert_called_once_with("https://x.test/c")


class EnsureOllama(unittest.TestCase):
    """`startup.ensure_ollama_runs`: no real Ollama, no real process."""

    def setUp(self):
        self.written = []
        self.dict_environment = mock.patch.dict(os.environ, {}, clear=False)
        self.dict_environment.start()
        self.addCleanup(self.dict_environment.stop)
        os.environ.pop("LUTIN_DOCKER", None)

    def run_with(self, active, executable, pause=lambda s: None):
        client = mock.Mock()
        client.is_active.side_effect = active if isinstance(active, list) else (lambda: active)
        started = []
        with (
            mock.patch.object(startup.ollama_client, "Ollama", lambda: client),
            mock.patch.object(startup.ollama_client, "find_executable", lambda system: executable),
            mock.patch.object(startup.ollama_client, "start_server", lambda *a: started.append(a)),
            mock.patch.object(startup.ollama_client, "variables_server", lambda *a: {}),
            mock.patch.object(startup.config, "system_info", lambda: "linux"),
            mock.patch.object(startup, "time", types.SimpleNamespace(sleep=pause)),
        ):
            result = startup.ensure_ollama_runs(config_with(), {}, self.written.append)
        return result, started

    def test_a_running_ollama_is_left_alone(self):
        self.assertEqual(self.run_with(True, None), (True, []))
        self.assertEqual(self.written, [])

    def test_a_missing_ollama_is_said_except_under_docker(self):
        self.assertEqual(self.run_with(False, None), (False, []))
        self.assertEqual(len(self.written), 1)
        os.environ["LUTIN_DOCKER"] = "1"
        self.written.clear()
        self.assertEqual(self.run_with(False, None)[0], False)
        self.assertEqual(self.written, [], "under Docker the page offers to install an engine")

    def test_a_stopped_ollama_is_started_and_waited_for(self):
        result, started = self.run_with([False, False, False, True], "/usr/bin/ollama")
        self.assertTrue(result)
        self.assertEqual(len(started), 1)

    def test_an_ollama_that_never_answers_is_reported_after_a_bounded_wait(self):
        pauses = []
        result, _ = self.run_with(False, "/usr/bin/ollama", pause=pauses.append)
        self.assertFalse(result)
        self.assertEqual(len(pauses), 30, "30 tries, not an endless wait")
        self.assertEqual(len(self.written), 1)


class PrepareEnvironment(unittest.TestCase):
    def test_the_engine_reads_the_folders_the_configuration_chose(self):
        folders = folders_in(tempfile.mkdtemp(prefix="lutin-prepare-"))
        work = Path(tempfile.mkdtemp(prefix="lutin-prepare-work-"))
        cfg = config_with(port=9123)
        cfg["modeles"]["choisis"] = {"polyvalent": "model-a"}
        (folders["cache"] / "catalogue.json").write_text("{}", encoding="utf-8")
        with (
            mock.patch.dict(os.environ, {}, clear=False),
            mock.patch.object(startup.config, "prepare", lambda f: None),
            mock.patch.object(startup.workspaces, "active", lambda c: {"chemin": str(work)}),
        ):
            result = startup.prepare_environment(cfg, folders)
            self.assertEqual(result, work)
            self.assertEqual(os.environ["LUTIN_RACINE"], str(work))
            self.assertEqual(os.environ["LUTIN_PORT"], "9123")
            self.assertEqual(os.environ["LUTIN_MODELE"], "model-a")
            self.assertEqual(os.environ["LUTIN_CATALOGUE"], str(folders["cache"] / "catalogue.json"))
            self.assertEqual(os.environ["LUTIN_DONNEES"], str(folders["donnees"]))
            os.environ.pop("LUTIN_MODELE", None)
            os.environ.pop("LUTIN_CATALOGUE", None)


class Serving(unittest.TestCase):
    """The small parts of `serving` that bind or answer nothing by themselves."""

    def test_the_server_class_queues_connections_and_keeps_windows_from_sharing_a_port(self):
        self.assertEqual(serving.LutinServer.request_queue_size, 128)
        self.assertEqual(serving.LutinServer.allow_reuse_address, os.name != "nt")

    def test_local_ip_gives_the_interface_address_or_the_loopback_when_there_is_no_network(self):
        sock = mock.Mock()
        sock.getsockname.return_value = ("192.168.1.42", 5555)
        with mock.patch.object(serving.socket, "socket", lambda *a: sock):
            self.assertEqual(serving.local_ip(), "192.168.1.42")
        sock.close.assert_called_once_with()
        failing = mock.Mock()
        failing.connect.side_effect = OSError("unreachable")
        with mock.patch.object(serving.socket, "socket", lambda *a: failing):
            self.assertEqual(serving.local_ip(), "127.0.0.1")
        failing.close.assert_called_once_with()

    def test_bind_port_retries_a_few_times_then_gives_up_with_the_error(self):
        pauses = []
        with (
            mock.patch.object(serving, "LutinServer", side_effect=OSError("taken")) as server,
            self.assertRaises(OSError),
        ):
            serving.bind_port("127.0.0.1", essais=3, pause=0.25, sleeper=pauses.append)
        self.assertEqual(server.call_count, 3)
        self.assertEqual(pauses, [0.25, 0.25], "no pause after the last try")

    def test_bind_port_absorbs_a_restart_and_binds_the_asked_host(self):
        sentinel = object()
        attempts = [OSError("still shutting down"), sentinel]

        def make(address, handler):
            made.append(address)
            item = attempts.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        made = []
        with mock.patch.object(serving, "LutinServer", make), mock.patch.object(A, "PORT", 4321):
            self.assertIs(serving.bind_port("127.0.0.1", sleeper=lambda s: None), sentinel)
        self.assertEqual(made, [("127.0.0.1", 4321)] * 2)

    def test_the_console_file_points_at_this_machine_with_the_token_of_this_run(self):
        for host, expected in (("0.0.0.0", "127.0.0.1"), ("", "127.0.0.1"), ("127.0.0.1", "127.0.0.1")):
            serving.write_console_file(host)
            stored = json.loads((A.DATA / "console.json").read_text(encoding="utf-8"))
            self.assertEqual(stored["adresse"], f"http://{expected}:{A.PORT}", host)
            self.assertEqual((stored["jeton"], stored["pid"]), (A.CONSOLE_TOKEN, os.getpid()))
        serving.write_console_file("192.168.1.5")
        stored = json.loads((A.DATA / "console.json").read_text(encoding="utf-8"))
        self.assertTrue(stored["adresse"].startswith("http://192.168.1.5:"))

    def test_the_sign_in_page_carries_every_text_the_translation_lists(self):
        for text in standalone_pages.LOGIN_PAGE_TEXTS:
            self.assertIn(text, standalone_pages.LOGIN_PAGE)


class Main(CoreState, unittest.TestCase):
    """`serving.main`: the order of the start and what is printed; nothing opens a port or starts a thread."""

    def setUp(self):
        self.save_core()
        self.threads = fake_threading()
        self.events, self.calls, self.printed = [], [], []
        self.server = mock.Mock()
        self.binds = []
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(serving, "threading", self.threads))
        stack.enter_context(mock.patch.object(serving, "bind_port", self.bind))
        stack.enter_context(mock.patch.object(serving, "local_ip", lambda: "192.168.1.5"))
        stack.enter_context(mock.patch.object(A, "log_event", self.events.append))
        stack.enter_context(mock.patch.object(A, "IP_LAN", ""))
        stack.enter_context(mock.patch.object(A, "PORT", 8777))
        stack.enter_context(mock.patch("builtins.print", lambda *a, **k: self.printed.append(" ".join(map(str, a)))))
        for name in ("purge_backups", "purge_data", "refresh_plan"):
            stack.enter_context(mock.patch.object(A, name, self.recorder(name)))
        for module, name in (
            ("scheduled_tasks", "start"),
            ("background_jobs", "start"),
            ("mission", "start"),
            ("task_tree", "recover"),
            ("followed_jobs", "recover"),
            ("goals", "start"),
            ("heartbeats", "start"),
            ("team", "start_loop"),
            ("addons", "start_active"),
        ):
            owner = __import__("lutin." + module, fromlist=[name])
            stack.enter_context(mock.patch.object(owner, name, self.recorder(module + "." + name)))
        stack.enter_context(mock.patch.object(sys, "argv", ["lutin"]))
        self.local_listener = stack.enter_context(
            mock.patch.object(
                serving, "also_listen_locally", mock.Mock(side_effect=lambda host: self.calls.append(("local", host)))
            )
        )
        self.dict_environment = mock.patch.dict(os.environ, {}, clear=False)
        self.dict_environment.start()
        self.addCleanup(self.dict_environment.stop)
        os.environ.pop("LUTIN_SANS_NAVIGATEUR", None)
        A.DEVICES = security.Devices()

    def recorder(self, name):
        return lambda *a, **k: self.calls.append(name)

    def bind(self, host):
        self.binds.append(host)
        self.calls.append("bind")
        return self.server

    def run_main(self, **securite):
        A.SECURITY = security.Security(**securite)
        serving.main()

    def test_by_default_it_binds_127_0_0_1_without_asking_the_network_address_or_making_a_pin(self):
        with mock.patch.object(serving, "local_ip", side_effect=AssertionError("not at the local level")):
            self.run_main()
        self.assertEqual(self.binds, ["127.0.0.1"])
        self.assertEqual(A.IP_LAN, "")
        self.assertIsNone(A.DEVICES.pin, "a local run has no pairing code")
        self.assertFalse([p for p in self.printed if "PIN" in p])
        self.server.serve_forever.assert_called_once_with()
        stored = json.loads((A.DATA / "console.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["adresse"], f"http://127.0.0.1:{A.PORT}")

    def test_the_port_is_taken_before_any_background_work_starts(self):
        self.run_main()
        order = self.calls
        self.assertEqual(order[0], "bind")
        for name in (
            "purge_backups",
            "scheduled_tasks.start",
            "mission.start",
            "team.start_loop",
            "addons.start_active",
        ):
            self.assertIn(name, order)
            self.assertLess(order.index("bind"), order.index(name), name)
        self.assertLess(order.index("purge_data"), order.index("refresh_plan"))
        self.assertEqual(
            [t.target for t in self.threads.started][:1], [A.watch_loop], "the watch loop runs in a thread"
        )

    def test_a_taken_port_stops_this_lutin_before_it_starts_a_second_set_of_jobs(self):
        def refuse(host):
            raise OSError("address already in use")

        with mock.patch.object(serving, "bind_port", refuse), self.assertRaises(SystemExit) as stop:
            self.run_main()
        self.assertIn("8777", str(stop.exception))
        self.assertEqual(self.calls, [], "no purge, no loop, no mission, no addon")
        self.assertTrue([e for e in self.events if "127.0.0.1" in e], "the refusal is in the journal")

    def test_an_invalid_security_configuration_stops_the_start_before_binding(self):
        for bad in (
            {"niveau": "ouvert"},
            {"niveau": "local", "ecoute": "0.0.0.0"},
            {"niveau": "reseau", "ecoute": "nope"},
        ):
            with self.assertRaises(SystemExit) as stop:
                self.run_main(**bad)
            self.assertIn("sécurité", str(stop.exception), bad)
        self.assertEqual(self.binds, [])
        self.assertEqual(self.calls, [])

    def test_at_the_network_level_it_binds_the_network_address_and_shows_a_pin_to_the_machine_only(self):
        self.run_main(niveau="reseau")
        self.assertEqual(self.binds, ["192.168.1.5"])
        self.assertEqual(A.IP_LAN, "192.168.1.5")
        self.assertIn(("local", "192.168.1.5"), self.calls, "127.0.0.1 stays reachable for the icon and `lutin pin`")
        self.assertRegex(A.DEVICES.pin, r"^\d{6}$")
        self.assertTrue([p for p in self.printed if A.DEVICES.pin in p])
        timers = [t for t in self.threads.started if isinstance(t, FakeTimer)]
        self.assertEqual(len(timers), 1, "the browser of this machine opens the page with the code")

    def test_in_a_container_the_first_device_may_write_and_the_next_ones_read(self):
        with mock.patch.object(serving.access, "in_docker", return_value=True):
            for already, may_write in ((False, True), (True, False)):
                with self.subTest(already=already), mock.patch.object(A.DEVICES, "one_writes", return_value=already):
                    self.run_main(niveau="reseau")
                    self.assertIs(bool(A.DEVICES.pin_write), may_write)
        self.run_main(niveau="reseau")
        self.assertFalse(A.DEVICES.pin_write, "outside a container, the person is in front of Lutin")

    def test_an_imposed_address_is_the_one_bound_at_the_network_level(self):
        self.run_main(niveau="reseau", ecoute="0.0.0.0")
        self.assertEqual(self.binds, ["0.0.0.0"])

    def test_a_remote_proxy_binds_the_network_and_a_local_proxy_stays_on_127(self):
        remote = {"niveau": "proxy", "url_publique": "https://lutin.example.net", "proxy_ips": ["10.0.0.9"]}
        self.run_main(**remote)
        self.assertEqual(self.binds, ["192.168.1.5"])
        self.assertTrue([p for p in self.printed if "https://lutin.example.net" in p and "10.0.0.9" in p])
        self.assertIsNone(A.DEVICES.pin, "behind a proxy the proxy identifies: no pairing code")
        self.binds.clear()
        self.run_main(**dict(remote, proxy_ips=["127.0.0.1"]))
        self.assertEqual(self.binds, ["127.0.0.1"])

    def test_the_console_file_names_the_network_address_only_when_127_0_0_1_cannot_be_opened(self):
        self.run_main(niveau="reseau")
        self.assertEqual(
            json.loads((A.DATA / "console.json").read_text(encoding="utf-8"))["adresse"], f"http://192.168.1.5:{A.PORT}"
        )
        self.local_listener.side_effect = lambda host: object()
        self.run_main(niveau="reseau")
        self.assertEqual(
            json.loads((A.DATA / "console.json").read_text(encoding="utf-8"))["adresse"], f"http://127.0.0.1:{A.PORT}"
        )

    def test_no_browser_is_opened_when_the_person_or_the_launcher_said_so(self):
        sys.argv.append("--no-browser")
        self.run_main()
        sys.argv.remove("--no-browser")
        os.environ["LUTIN_SANS_NAVIGATEUR"] = "1"
        self.run_main()
        self.assertEqual([t for t in self.threads.started if isinstance(t, FakeTimer)], [])
        del os.environ["LUTIN_SANS_NAVIGATEUR"]
        self.run_main()
        self.assertEqual(len([t for t in self.threads.started if isinstance(t, FakeTimer)]), 1)

    def test_the_browser_timer_opens_the_local_address(self):
        self.run_main()
        timer = next(t for t in self.threads.started if isinstance(t, FakeTimer))
        with mock.patch("webbrowser.open") as opened:
            timer.target()
        opened.assert_called_once_with(f"http://127.0.0.1:{A.PORT}")

    def test_a_failed_purge_does_not_stop_the_start(self):
        def failing():
            raise OSError("disk full")

        with mock.patch.object(A, "purge_data", failing):
            self.run_main()
        self.assertTrue([e for e in self.events if "Purge impossible" in e])
        self.server.serve_forever.assert_called_once_with()

    def test_a_database_notice_is_printed_and_a_database_error_never_stops_the_start(self):
        from lutin import store

        with (
            mock.patch.object(store, "connection", lambda: None),
            mock.patch.object(store, "notices", lambda: [("warn", "database set aside")]),
        ):
            self.run_main()
        self.assertTrue([p for p in self.printed if "database set aside" in p])
        self.assertIn("database set aside", self.events)
        self.events.clear()
        with mock.patch.object(store, "connection", side_effect=sqlite3.DatabaseError("corrupt")):
            self.run_main()
        self.assertTrue([e for e in self.events if "corrupt" in e])
        self.assertEqual(self.server.serve_forever.call_count, 2)

    def test_ctrl_c_ends_the_server_quietly(self):
        self.server.serve_forever.side_effect = KeyboardInterrupt
        self.run_main()

    def test_an_unhandled_exception_is_written_to_the_journal(self):
        self.run_main()
        try:
            raise ValueError("boom")
        except ValueError:
            kind, value, tb = sys.exc_info()
        with mock.patch.object(sys, "__excepthook__"):
            sys.excepthook(kind, value, tb)
        self.assertTrue([e for e in self.events if "boom" in e])
        worker = types.SimpleNamespace(thread=types.SimpleNamespace(name="worker-1"), exc_value=ValueError("in thread"))
        self.threads.excepthook(worker)
        self.assertTrue([e for e in self.events if "worker-1" in e and "in thread" in e])
        self.threads.excepthook(types.SimpleNamespace(thread=None, exc_value=ValueError("anonymous")))
        self.assertTrue([e for e in self.events if "?" in e and "anonymous" in e])


class AtStart(unittest.TestCase):
    """`schema_migrations.at_start`: a migration runs at start only when the person agreed."""

    def setUp(self):
        self.written = []

    def waiting(self, *names):
        return [types.SimpleNamespace(name=n) for n in names]

    def at_start(self, settings, migrate, waiting, run=None, pending_error=None):
        pending = mock.Mock(return_value=waiting, side_effect=pending_error)
        run = run or mock.Mock(return_value={"done": ["M-1"], "backup": "/backups/b.zip"})
        with mock.patch.object(schema_migrations, "pending", pending), mock.patch.object(schema_migrations, "run", run):
            result = schema_migrations.at_start(settings, migrate, self.written.append)
        return result, run

    def test_a_database_that_cannot_be_read_says_nothing_and_runs_nothing(self):
        result, run = self.at_start({}, True, [], pending_error=sqlite3.OperationalError("locked"))
        self.assertIsNone(result)
        run.assert_not_called()
        self.assertEqual(self.written, [])

    def test_nothing_waiting_runs_nothing_even_when_asked(self):
        result, run = self.at_start({"migration_auto": True}, True, [])
        self.assertIsNone(result)
        run.assert_not_called()
        self.assertEqual(self.written, [])

    def test_without_agreement_it_only_says_what_waits_and_how_to_agree(self):
        result, run = self.at_start({}, False, self.waiting("M-1", "M-2"))
        self.assertIsNone(result)
        run.assert_not_called()
        self.assertEqual(len(self.written), 1)
        self.assertIn("M-1, M-2", self.written[0])
        self.assertIn("--migrate", self.written[0])

    def test_a_false_or_missing_setting_is_not_an_agreement(self):
        for settings in ({"migration_auto": False}, {"migration_auto": 0}, {"migration_auto": ""}, {}):
            _, run = self.at_start(settings, False, self.waiting("M-1"))
            run.assert_not_called()

    def test_the_migrate_flag_runs_it_as_the_command_line_and_reports_the_backup(self):
        result, run = self.at_start({}, True, self.waiting("M-1"))
        run.assert_called_once_with("cli")
        self.assertEqual(result["done"], ["M-1"])
        self.assertIn("/backups/b.zip", self.written[0])

    def test_the_setting_runs_it_as_the_setting(self):
        result, run = self.at_start({"migration_auto": True}, False, self.waiting("M-1"))
        run.assert_called_once_with("setting")
        self.assertEqual(result["backup"], "/backups/b.zip")

    def test_the_flag_wins_over_the_setting_for_the_source(self):
        _, run = self.at_start({"migration_auto": True}, True, self.waiting("M-1"))
        run.assert_called_once_with("cli")

    def test_a_refused_migration_is_said_and_never_stops_the_start(self):
        refused = mock.Mock(side_effect=schema_migrations.Refused("network share"))
        result, _ = self.at_start({}, True, self.waiting("M-1"), run=refused)
        self.assertIsNone(result)
        self.assertEqual(self.written, ["✘ network share"])


class SecurityGaps(unittest.TestCase):
    """What `security` does with a bad address or network, and the per-device write right."""

    def test_an_invalid_listen_address_is_a_configuration_problem(self):
        problems = security.Security(niveau=security.RESEAU, ecoute="not-an-address").valider()
        self.assertEqual(len(problems), 1)
        self.assertIn("not-an-address", problems[0])
        self.assertEqual(security.Security(niveau=security.RESEAU, ecoute="192.168.1.5").valider(), [])
        self.assertEqual(security.Security(niveau=security.RESEAU, ecoute="::").valider(), [])

    def test_an_imposed_listen_address_is_refused_at_the_local_level_and_never_followed(self):
        local = security.Security(niveau=security.LOCAL, ecoute="0.0.0.0")
        self.assertTrue(local.valider())
        for lan in ("", "192.168.1.5"):
            self.assertEqual(security.address_listening(local, lan), "127.0.0.1")

    def test_the_default_security_is_local_without_an_imposed_address(self):
        default = security.Security.depuis_dict(config.DEFAULTS["securite"])
        self.assertEqual((default.niveau, default.ecoute), (security.LOCAL, ""))
        self.assertEqual(security.address_listening(default, "192.168.1.5"), "127.0.0.1")
        self.assertEqual(security.Security.depuis_dict(None).niveau, security.LOCAL)

    def test_the_imposed_address_is_the_one_bound_at_the_other_levels(self):
        self.assertEqual(
            security.address_listening(security.Security(niveau=security.RESEAU, ecoute="0.0.0.0"), "192.168.1.5"),
            "0.0.0.0",
        )
        proxy = security.Security(niveau=security.PROXY, ecoute="10.0.0.2", proxy_ips=["127.0.0.1"])
        self.assertEqual(security.address_listening(proxy, ""), "10.0.0.2")

    def test_ip_in_skips_an_invalid_network_and_refuses_an_invalid_address(self):
        self.assertFalse(security.ip_in("not-an-ip", ["10.0.0.0/8"]))
        self.assertFalse(security.ip_in("10.1.2.3", ["garbage"]))
        self.assertTrue(security.ip_in("10.1.2.3", ["garbage", "10.0.0.0/8"]), "a bad entry does not hide a good one")
        self.assertFalse(security.ip_in("11.1.2.3", ["10.0.0.0/8"]))
        self.assertFalse(security.ip_in("10.1.2.3", []))

    def test_the_write_right_of_one_device_can_be_given_and_taken_back(self):
        path = Path(tempfile.mkdtemp(prefix="lutin-devices-")) / "appareils.json"
        devices = security.Devices(path)
        devices.nouveau_pin()
        cookie = devices.appairer(devices.pin, "phone")
        self.assertTrue(devices.read_only(cookie), "a device paired without write reads only")
        self.assertFalse(devices.read_only(""))
        self.assertFalse(devices.set_write("", True), "an empty id matches nothing")
        self.assertFalse(devices.set_write("zzzzzzzzzz", True))
        key = next(iter(devices.sessions))
        self.assertTrue(devices.set_write(key[:10], True))
        self.assertFalse(devices.read_only(cookie))
        self.assertEqual(next(iter(security.Devices(path).sessions.values()))["ecriture"], True, "kept on disk")
        self.assertTrue(devices.set_write(key[:10], False))
        self.assertTrue(devices.read_only(cookie))


if __name__ == "__main__":
    unittest.main()
