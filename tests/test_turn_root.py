"""A turn carries its work folder (docs/v2/IMPLEMENTATION_PLAN.md F-3a, ADR 0014).

Before F-3a the process had one root: a turn in another folder than a running one was refused (`workspace_conflict`).
Now the root is the turn's own, in the thread that runs it: `app_context.root()` reads it (`core.ROOT` stays the process's
folder), the threads a turn starts receive it, and two conversations in two folders run at the same time, each tool
seeing its own folder.
"""

import json
import os
import re
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-turn-root-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "project"),
    "LUTIN_DONNEES": str(_TEMP / "data"),
    "LUTIN_MEMOIRE": str(_TEMP / "memory"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "project").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402  (core first: agent is one of its parts)
from lutin import agent, app_context, engine_capabilities, engines, project_map, recall, tools, turn_runner  # noqa: E402
from lutin.agent import tool_calls  # noqa: E402
from lutin.tools import approvals  # noqa: E402

MODEL = "root-model"


def tearDownModule():
    shutil.rmtree(_TEMP, ignore_errors=True)


def two_folders(test):
    """Two work folders `a` and `b`, each with its own `own.txt`, listed in a configuration file (ids principal and b)."""
    base = Path(tempfile.mkdtemp(prefix="roots-", dir=_TEMP))
    wa, wb = (base / "a").resolve(), (base / "b").resolve()
    for folder, name in ((wa, "a"), (wb, "b")):
        folder.mkdir()
        (folder / "own.txt").write_text("contenu-" + name + "\n", encoding="utf-8")
    cfg = base / "config.json"
    cfg.write_text(
        json.dumps({"emplacements": {"travail": str(wa), "travaux": [{"id": "b", "nom": "B", "chemin": str(wb)}]}}),
        encoding="utf-8",
    )
    patcher = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(cfg)})
    patcher.start()
    test.addCleanup(patcher.stop)
    old = _m.ROOT
    test.addCleanup(setattr, _m, "ROOT", old)
    return wa, wb


class TheRootOfATurn(unittest.TestCase):
    def setUp(self):
        self.wa, self.wb = two_folders(self)

    def test_outside_a_turn_the_root_is_the_process_root(self):
        _m.ROOT = self.wa
        self.assertEqual(app_context.root(), self.wa)

    def test_a_turn_root_is_seen_by_its_thread_only(self):
        _m.ROOT = self.wa
        inside, release, seen = threading.Event(), threading.Event(), {}

        def turn():
            with app_context.turn_root(self.wb):
                seen["turn"], seen["process"] = app_context.root(), _m.ROOT
                inside.set()
                release.wait(10)
            seen["after"] = app_context.root()

        thread = threading.Thread(target=turn)
        thread.start()
        self.assertTrue(inside.wait(10))
        # While the turn holds `b`, the rest of the process still sees `a`, and so does the module's mirror.
        self.assertEqual((app_context.root(), _m.ROOT, _m.__dict__["ROOT"]), (self.wa, self.wa, self.wa))
        release.set()
        thread.join(10)
        self.assertEqual(seen, {"turn": self.wb, "process": self.wa, "after": self.wa})

    def test_turn_roots_nest_and_come_back(self):
        _m.ROOT = self.wa
        with app_context.turn_root(self.wb):
            with app_context.turn_root(self.wa):
                self.assertEqual(app_context.root(), self.wa)
            self.assertEqual(app_context.root(), self.wb)
        self.assertEqual(app_context.root(), self.wa)

    def test_carry_gives_the_turn_root_to_a_thread_it_starts(self):
        _m.ROOT = self.wa
        seen = []
        with app_context.turn_root(self.wb):
            thread = threading.Thread(target=app_context.carry(lambda: seen.append(app_context.root())))
        thread.start()
        thread.join(10)
        self.assertEqual(seen, [self.wb])
        self.assertIs(app_context.carry(len), len, "outside a turn there is nothing to carry")

    def test_a_patch_of_the_process_root_still_works(self):
        with mock.patch.object(_m, "ROOT", self.wb):
            self.assertEqual((_m.ROOT, app_context.root()), (self.wb, self.wb))
        self.assertNotEqual(_m.ROOT, self.wb)

    def test_the_process_root_is_the_same_on_every_read(self):
        """`core.ROOT` is never the turn's: CPython 3.14 specialises a module attribute read to the module's dictionary."""
        _m.ROOT = self.wa

        def read():
            return _m.ROOT

        with app_context.turn_root(self.wb):
            self.assertEqual([read() for _ in range(6)], [self.wa] * 6)
            self.assertEqual([app_context.root() for _ in range(6)], [self.wb] * 6)


class OnlyTheProcessFolderCodeReadsCoreRoot(unittest.TestCase):
    """A tool that read `_m.ROOT` would get the process's folder in a turn, whatever folder the turn works in."""

    PROCESS_FOLDER_CODE = frozenset({"core.py", "turn_runner.py", "workspace_manager.py"})

    def test_the_other_modules_read_the_turn_folder(self):
        src = Path(_m.__file__).parent
        found = sorted(
            f"{path.relative_to(src).as_posix()}:{number}"
            for path in src.rglob("*.py")
            if path.name not in self.PROCESS_FOLDER_CODE
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"(?<![\w`.])(_m|core)\.ROOT\b", line.split("#")[0])
        )
        self.assertEqual(found, [], "read app_context.root() instead")


class SafePathPerRoot(unittest.TestCase):
    """`safe_path` and the helpers of the tools resolve against the root of the turn that calls them."""

    def setUp(self):
        self.wa, self.wb = two_folders(self)
        _m.ROOT = self.wa

    def check_root(self, own, other):
        with app_context.turn_root(own):
            self.assertEqual(tools.safe_path("own.txt"), own / "own.txt")
            self.assertEqual(tools.rel(own / "sub" / "x.txt"), "sub/x.txt")
            self.assertIn("contenu-" + own.name, tools.read_tool("own.txt"))
            self.assertIn("own.txt", tools.list_tool("."))
            with self.assertRaises(_m.ToolError):
                tools.safe_path(f"../{other.name}/own.txt")
            with self.assertRaises(_m.ToolError):
                tools.safe_path(str(other / "own.txt"))
            self.assertFalse(_m.path_ignored(own / "own.txt"))
            self.assertTrue(_m.path_ignored(other / "own.txt"), "a file of the other folder is outside this project")

    def test_each_root_on_its_own(self):
        self.check_root(self.wa, self.wb)
        self.check_root(self.wb, self.wa)

    def test_both_roots_at_the_same_time(self):
        barrier, errors = threading.Barrier(2, timeout=20), []

        def work(own, other):
            try:
                for _ in range(20):
                    barrier.wait()
                    self.check_root(own, other)
            except BaseException as error:  # noqa: BLE001  (reported by the main thread)
                errors.append(error)
                barrier.abort()

        threads = [threading.Thread(target=work, args=pair) for pair in ((self.wa, self.wb), (self.wb, self.wa))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(errors, [])

    def test_reads_run_together_see_the_turn_root(self):
        calls = [{"function": {"name": "lire", "arguments": {"chemin": "own.txt"}}}] * 2
        with app_context.turn_root(self.wb):
            ahead = tool_calls.grouped_reads(calls, lambda n, b: b, lambda n, b: str(app_context.root()), {"lire"})
        self.assertEqual(sorted(ahead), [0, 1])
        self.assertEqual({future.result(10) for future in ahead.values()}, {str(self.wb)})


class CachesPerRoot(unittest.TestCase):
    """The project map and the recall index belong to a folder: a turn never reads the other folder's."""

    def setUp(self):
        self.wa, self.wb = two_folders(self)
        _m.ROOT = self.wa
        (self.wa / "only_in_a.py").write_text("def alpha():\n    pass\n", encoding="utf-8")
        (self.wb / "only_in_b.py").write_text("def beta():\n    pass\n", encoding="utf-8")

    def test_the_project_map_of_each_folder(self):
        for own in (self.wa, self.wb):
            with app_context.turn_root(own):
                project_map.PLAN["sections"], project_map.PLAN["valide"] = project_map.build_plan(), True
        with app_context.turn_root(self.wa):
            text = project_map.plan_text(5000)
            self.assertIn("only_in_a.py", text)
            self.assertNotIn("only_in_b.py", text)
        with app_context.turn_root(self.wb):
            text = project_map.plan_text(5000)
            self.assertIn("only_in_b.py", text)
            self.assertNotIn("only_in_a.py", text)

    def test_the_map_built_in_the_background_is_the_turn_folder(self):
        with app_context.turn_root(self.wb):
            state = project_map.PLAN.state()
            state.update(valide=False, en_cours=False)
            project_map.refresh_plan(force=True)
        for _ in range(200):
            if state["valide"]:
                break
            threading.Event().wait(0.05)
        self.assertTrue(state["valide"])
        self.assertIn("only_in_b.py", "\n".join("\n".join(v) for v in state["sections"].values()))

    def test_the_recall_index_of_each_folder(self):
        for folder, animal in ((self.wa, "girafes"), (self.wb, "pingouins")):
            (folder / "CLAUDE.md").write_text(
                f"# Projet\n\nCe projet parle de {animal} : leur vie, leur nourriture et les endroits où ils vivent.\n",
                encoding="utf-8",
            )
        for own, word, absent in ((self.wa, "girafes", "pingouins"), (self.wb, "pingouins", "girafes")):
            with app_context.turn_root(own):
                recall.index_recall()
                text = " ".join(m["texte"] for m in recall.RECALL["morceaux"] if "CLAUDE.md" in m["source"])
                self.assertIn(word, text)
                self.assertNotIn(absent, text)


class Scripted(engines.Engine):
    """A scripted engine for one turn; every request waits for the other turn's, so the two turns go step by step."""

    id, name = "root", "Root"

    def __init__(self, script, barrier):
        self.script, self.barrier, self.bodies, self.seats_seen = list(script), barrier, [], []

    def loop_capabilities(self):
        return engine_capabilities.CAUTIOUS

    def models(self):
        return {"actif": True, "installes": [MODEL], "tailles": {}}

    def in_memory(self, model):
        return None

    def start_on_demand(self):
        pass

    def chat_stream(self, body, timeout=900):
        self.bodies.append(body)
        self.barrier.wait()
        with _m.TURNS_LOCK:
            self.seats_seen.append(sorted(_m.TURNS_ROOT.values()))
        step = self.script.pop(0) if self.script else {"text": "fini"}
        message = {"content": step.get("text", "")}
        if step.get("calls"):
            message["tool_calls"] = [{"function": {"name": n, "arguments": a}} for n, a in step["calls"]]

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def __iter__(self):
                yield {"message": message, "done": False}
                yield {"message": {"content": ""}, "done": True, "done_reason": "stop"}

        return Stream()


class TwoConversationsInTwoFolders(unittest.TestCase):
    def setUp(self):
        self.wa, self.wb = two_folders(self)
        _m.ROOT = self.wa
        for registry in (_m.ACTIVE_TURNS, _m.TURNS_ROOT):
            registry.clear()
            self.addCleanup(registry.clear)

    def conv(self, work):
        conv = _m.conv_new()
        conv["travail"] = work
        _m.conv_write(conv)
        return conv

    def test_both_get_a_seat_and_the_process_root_stays(self):
        a, b = self.conv("principal"), self.conv("b")
        with turn_runner.reserve(a, work="") as seat_a, turn_runner.reserve(b, work="") as seat_b:
            self.assertEqual((seat_a.root, seat_b.root), (self.wa, self.wb))
            self.assertEqual(sorted(_m.TURNS_ROOT.values()), sorted([str(self.wa), str(self.wb)]))
            self.assertEqual(_m.ROOT, self.wa, "the second folder does not take the process's folder from the first")
        self.assertEqual((_m.ACTIVE_TURNS, _m.TURNS_ROOT), ({}, {}))

    def test_a_lone_turn_still_makes_its_folder_the_current_one(self):
        with turn_runner.reserve(self.conv("b"), work="") as seat:
            self.assertEqual((seat.root, _m.ROOT), (self.wb, self.wb))

    def test_choosing_another_folder_while_a_turn_works(self):
        with turn_runner.reserve(self.conv("principal"), work=""):
            self.assertEqual(_m.choose_work("b")["actif"], "b")
            self.assertEqual(_m.ROOT, self.wb)
        with (
            self.assertRaises(ValueError, msg="a folder a turn works in is still not removed"),
            turn_runner.reserve(self.conv("b"), work=""),
        ):
            _m.remove_work("b")

    def test_two_turns_run_at_once_and_each_tool_sees_its_own_folder(self):
        barrier = threading.Barrier(2, timeout=30)
        scripted = {}
        for name in ("a", "b"):
            scripted[name] = Scripted(
                [
                    {"calls": [("ecrire", {"chemin": "written.txt", "contenu": "par-" + name + "\n"})]},
                    {"calls": [("executer", {"commande": f"echo cmd-{name} > made.txt"})]},
                    {"calls": [("lire", {"chemin": "own.txt"}), ("lister", {"dossier": "."})]},
                    {"text": "fini"},
                ],
                barrier,
            )
        convs = {"a": self.conv("principal"), "b": self.conv("b")}
        errors = []

        def emit(event):
            if event.get("type") == "approbation":
                approvals.answer_pending(event["id"], True)

        def run(name):
            try:
                settings = dict(_m.settings(), modele=MODEL, auto_ecriture=True, auto_commandes=True)
                turn_runner.run_turn(convs[name], "Travaille ici.", emit, settings, work="")
            except BaseException as error:  # noqa: BLE001  (reported by the main thread)
                errors.append((name, error))
                barrier.abort()

        with mock.patch.object(agent, "current_engine", lambda r=None: scripted[threading.current_thread().name]):
            threads = [threading.Thread(target=run, args=(name,), name=name) for name in ("a", "b")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(60)
        self.assertEqual(errors, [])
        for name, own, other in (("a", self.wa, self.wb), ("b", self.wb, self.wa)):
            engine = scripted[name]
            self.assertEqual(len(engine.bodies), 4, name)
            # The two seats were held together at every step: the turns really ran at the same time.
            self.assertTrue(all(len(seen) == 2 for seen in engine.seats_seen), engine.seats_seen)
            self.assertEqual((own / "written.txt").read_text(encoding="utf-8"), "par-" + name + "\n")
            self.assertIn("cmd-" + name, (own / "made.txt").read_text(encoding="utf-8", errors="replace"))
            system = engine.bodies[0]["messages"][0]["content"]
            self.assertIn(str(own), system)
            self.assertNotIn(str(other), system)
            results = [m["content"] for m in _m.conv_read(convs[name]["id"])["messages"] if m.get("role") == "tool"]
            self.assertTrue(any("contenu-" + name in r for r in results), results)
            self.assertFalse(any("contenu-" + other.name in r for r in results), results)
        self.assertEqual((_m.ACTIVE_TURNS, _m.TURNS_ROOT), ({}, {}))


if __name__ == "__main__":
    unittest.main()
