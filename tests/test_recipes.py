"""Recipes (V2 E-3, ADR 0025 points 5 and 5b): saved task templates with typed parameters, and checks that are
commands like any other.

What is fixed here: a recipe is checked (fields, types, placeholders, hidden characters, a hardline check refused);
its parameters are typed and a value placed in a check cannot carry a shell character; saving raises the version and
keeps the replaced text; a recipe file holds no approval. A task from a recipe is a mission: a check that needs an
approval is shown and refuses the task until it is approved, once; a refused check refuses it. When the model says the
work is done, Lutin runs the checks; a failed one sends the mission back to work with the check's name and a bounded
tail of its output, each attempt is a `check` event; the last failed attempt blocks the mission; a check is decided
again before it runs, and has a timeout. The recipe's tool list is what the model is offered.
"""

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-recipes-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import approval_rules  # noqa: E402
from lutin import core as _m  # noqa: E402
from lutin import mission  # noqa: E402
from lutin import recipes  # noqa: E402
from lutin import tasks  # noqa: E402

PYTHON = f'"{sys.executable}"'
CHECK_SCRIPT = (
    "import pathlib, sys\n"
    "for i in range(300):\n"
    "    print('noise line', i)\n"
    "if pathlib.Path('ok.txt').is_file():\n"
    "    print('all good')\n"
    "    sys.exit(0)\n"
    "print('FAIL: ok.txt is missing')\n"
    "sys.exit(3)\n"
)
RECEIVED = []  # the user prompts of each mission turn
OFFERED = []  # the tools offered at each request


def tool_call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


class FakeOllama(BaseHTTPRequestHandler):
    """A model that says it is done at once, and writes ok.txt when a check told it what failed."""

    def log_message(self, *a):
        pass

    def _send(self, payload, content_type="application/json"):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send({"models": [{"name": "qwen3.8:27b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            self._send({"capabilities": ["completion", "tools"]})
            return
        messages = body.get("messages", [])
        last = messages[-1] if messages else {}
        OFFERED.append({t["function"]["name"] for t in body.get("tools", [])})
        reply = {"role": "assistant", "content": "Fini pour ce tour."}
        if last.get("role") == "user":
            RECEIVED.append(last.get("content", ""))
            if "a échoué" in last.get("content", ""):
                reply = tool_call("ecrire", chemin="ok.txt", contenu="ok")
            else:
                reply = tool_call("mission_terminer", bilan="Travail fait.")
        elif last.get("role") == "tool" and any(
            (c.get("function") or {}).get("name") == "ecrire"
            for m in messages[-3:]
            for c in (m.get("tool_calls") or [])
        ):
            reply = tool_call("mission_terminer", bilan="Corrigé.")
        self._send({"message": reply, "done": True})


def recipe(**more):
    base = {
        "name": "fix-tests",
        "title": "Réparer les tests",
        "goal": "Répare les tests du module {{module}}.",
        "instructions": "Lance {{runner}} après chaque changement.",
        "criteria": "Tous les tests passent.",
        "skills": ["tests"],
        "parameters": [
            {"name": "module", "type": "string", "description": "Le module"},
            {"name": "runner", "type": "choice", "choices": ["pytest", "unittest"], "default": "unittest"},
            {"name": "level", "type": "integer", "required": False, "default": 2},
        ],
        "checks": [{"name": "tests", "command": PYTHON + " check.py", "timeout": 60}],
        "attempts": 2,
    }
    base.update(more)
    return base


class Recipe(unittest.TestCase):
    """The recipe itself: no file read, no process started."""

    def test_a_recipe_is_completed_with_its_defaults(self):
        r = recipes.normalise({"name": "small", "goal": "Fais-le."})
        self.assertEqual(
            (r["format"], r["title"], r["version"], r["attempts"], r["checks"], r["parameters"], r["tools"]),
            (1, "small", 1, recipes.ATTEMPTS_DEFAULT, [], [], []),
        )
        r = recipes.normalise(recipe())
        self.assertEqual(r["checks"][0]["timeout"], 60)
        self.assertEqual(r["parameters"][1]["default"], "unittest")
        self.assertTrue(r["parameters"][0]["required"])

    def test_what_a_recipe_cannot_hold(self):
        hidden = "Fais-le" + chr(0x202E) + "."
        for bad, code in (
            ({"name": "Bad Name", "goal": "x"}, "invalid_recipe"),
            ({"name": "x"}, "invalid_recipe"),
            ({"name": "x", "goal": "y", "approved": True}, "invalid_recipe"),
            ({"name": "x", "goal": "y", "format": 2}, "invalid_recipe"),
            ({"name": "x", "goal": "{{nope}}"}, "invalid_recipe"),
            ({"name": "x", "goal": hidden}, "hidden_characters"),
            ({"name": "x", "goal": "y", "parameters": [{"name": "a", "type": "file"}]}, "invalid_recipe"),
            ({"name": "x", "goal": "y", "parameters": [{"name": "a", "type": "integer", "default": "two"}]}, "invalid_value"),
            ({"name": "x", "goal": "y", "parameters": [{"name": "a", "type": "choice"}]}, "invalid_recipe"),
            ({"name": "x", "goal": "y", "tools": ["nope"]}, "invalid_recipe"),
            ({"name": "x", "goal": "y", "attempts": 0}, "invalid_recipe"),
            ({"name": "x", "goal": "y", "checks": [{"name": "c", "command": "ok", "timeout": 0}]}, "invalid_recipe"),
            ({"name": "x", "goal": "y", "checks": [{"name": "c", "command": "ok", "approved": True}]}, "invalid_recipe"),
            ({"name": "x", "goal": "y", "checks": [{"name": "c", "command": "rm -rf /"}]}, "check_refused"),
            ({"name": "x", "goal": "y", "checks": [{"name": "c", "command": "a"}, {"name": "c", "command": "b"}]}, "invalid_recipe"),
            ({"name": "x", "goal": "y", "checks": [{"name": "c", "command": "echo" + chr(0x200B)}]}, "hidden_characters"),
        ):  # fmt: skip
            with self.subTest(bad=bad), self.assertRaises(recipes.RecipeError) as caught:
                recipes.normalise(bad)
            self.assertEqual(caught.exception.code, code, bad)

    def test_parameters_are_typed(self):
        r = recipes.normalise(
            recipe(
                goal="{{module}} {{level}} {{fast}} {{ratio}}",
                parameters=[
                    {"name": "module", "type": "string"},
                    {"name": "level", "type": "integer"},
                    {"name": "fast", "type": "boolean", "default": False},
                    {"name": "ratio", "type": "number", "required": False},
                    {"name": "runner", "type": "choice", "choices": ["pytest", "unittest"], "default": "unittest"},
                ],
            )
        )
        filled = recipes.fill(r, {"module": "store", "level": "3", "fast": "true"})
        self.assertEqual(
            filled["values"], {"module": "store", "level": 3, "fast": True, "ratio": "", "runner": "unittest"}
        )
        self.assertEqual(filled["goal"], "store 3 true ")
        self.assertEqual(filled["instructions"], "Lance unittest après chaque changement.")
        for values in (
            {"level": 3},  # module missing
            {"module": "a", "level": "three"},
            {"module": "a", "level": True},
            {"module": "a", "level": 1, "runner": "nose"},
            {"module": "a", "level": 1, "other": 1},
            {"module": "a" * (recipes.MAX_VALUE + 1), "level": 1},
        ):
            with self.subTest(values=values), self.assertRaises(recipes.RecipeError) as caught:
                recipes.fill(r, values)
            self.assertEqual(caught.exception.code, "invalid_value")

    def test_a_value_placed_in_a_check_cannot_add_a_command(self):
        r = recipes.normalise(recipe(checks=[{"name": "tests", "command": "python -m unittest {{module}}"}]))
        self.assertEqual(
            recipes.fill(r, {"module": "tests/test_store.py"})["checks"][0]["command"],
            "python -m unittest tests/test_store.py",
        )
        for value in ("a & del x", "a; rm x", "a|b", "$(x)", "a b", "`x`", "a>b"):
            with self.subTest(value=value), self.assertRaises(recipes.RecipeError):
                recipes.fill(r, {"module": value})
        # the same value is fine in the goal, which is text the model reads
        r = recipes.normalise(recipe(checks=[]))
        self.assertIn("a & b", recipes.fill(r, {"module": "a & b"})["goal"])

    def test_the_brief_holds_the_goal_the_instructions_the_criteria_the_skills_and_the_checks(self):
        r = recipes.normalise(recipe())
        filled = recipes.fill(r, {"module": "store"})
        text = recipes.brief(r, filled, filled["checks"])
        for part in (
            "Répare les tests du module store.",
            "Lance unittest",
            "Tous les tests passent.",
            "tests",
            "check.py",
        ):
            self.assertIn(part, text)

    def test_the_tail_is_bounded(self):
        text = "\n".join(f"line {i}" for i in range(1000)) + "\nFAIL here\n"
        tail = recipes.tail(text)
        self.assertTrue(tail.endswith("FAIL here"))
        self.assertLessEqual(len(tail.splitlines()), recipes.TAIL_LINES)
        self.assertNotIn("line 1\n", tail)
        self.assertLessEqual(len(recipes.tail("x" * 50_000)), recipes.TAIL_CHARS)


class Files(unittest.TestCase):
    def setUp(self):
        for path in sorted(recipes.folder().rglob("*"), reverse=True) if recipes.folder().is_dir() else []:
            path.unlink() if path.is_file() else path.rmdir()

    def test_save_raises_the_version_and_keeps_the_replaced_text(self):
        first = recipes.save(recipe(version=40))
        self.assertEqual(first["version"], 1, "the given version is not trusted")
        second = recipes.save(recipe(title="Réparer"))
        self.assertEqual((second["version"], recipes.load("fix-tests")["title"]), (2, "Réparer"))
        kept = json.loads((recipes.folder() / "history" / "fix-tests.v1.json").read_bytes())
        self.assertEqual((kept["version"], kept["title"]), (1, "Réparer les tests"))
        self.assertEqual([r["name"] for r in recipes.listing()], ["fix-tests"])
        recipes.delete("fix-tests")
        self.assertEqual(recipes.listing(), [])
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.load("fix-tests")
        self.assertEqual(caught.exception.code, "not_found")
        self.assertEqual(recipes.save(recipe())["version"], 3, "a recipe saved again goes on from its history")

    def test_a_file_edited_by_hand_is_checked_like_an_import(self):
        recipes.save(recipe())
        path = recipes.folder() / "fix-tests.json"
        data = json.loads(path.read_bytes())
        data["checks"][0]["command"] = "rm -rf /"
        path.write_bytes(json.dumps(data).encode("utf-8"))
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.load("fix-tests")
        self.assertEqual(caught.exception.code, "check_refused")
        self.assertIn("error", recipes.listing()[0])
        with self.assertRaises(recipes.RecipeError):
            recipes.load("../config")

    def test_the_saved_file_holds_no_approval(self):
        recipes.save(recipe())
        self.assertNotIn("approved", (recipes.folder() / "fix-tests.json").read_bytes().decode("utf-8"))


class Tasks(unittest.TestCase):
    """A task from a recipe: a mission with its checks, on a scripted model."""

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.real_ollama, _m.OLLAMA = _m.OLLAMA, "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.folder = _TEMP / "travail"
        cls.folder.mkdir(exist_ok=True)
        cls.real_config = _m.read_config
        _m.read_config = lambda: {"emplacements": {"travail": str(cls.folder)}}

    @classmethod
    def tearDownClass(cls):
        _m.OLLAMA, _m.read_config = cls.real_ollama, cls.real_config
        cls.server.shutdown()

    def setUp(self):
        RECEIVED.clear()
        OFFERED.clear()
        _m.ACTIVE_TURNS.clear()
        _m.TURNS_ROOT.clear()
        for m in mission.read():
            mission.action("supprimer", {"id": m["id"]})
        for f in self.folder.glob("*"):
            f.unlink()
        (self.folder / "check.py").write_bytes(CHECK_SCRIPT.encode("utf-8"))
        for path in sorted(recipes.folder().rglob("*"), reverse=True) if recipes.folder().is_dir() else []:
            path.unlink() if path.is_file() else path.rmdir()
        recipes.save(recipe())

    def start(self, **more):
        return recipes.start("fix-tests", {"module": "store"}, "principal", approve=True, **more)

    def check_events(self, m):
        return [e["detail"] for e in tasks.events(tasks.task_id("mission", m["id"])) if e["type"] == "check"]

    def test_a_check_that_needs_an_approval_is_shown_and_approved_once_at_creation(self):
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.start("fix-tests", {"module": "store"}, "principal")
        self.assertEqual(caught.exception.code, "checks_need_approval")
        self.assertEqual([c["command"] for c in caught.exception.checks], [PYTHON + " check.py"])
        self.assertEqual(mission.read(), [], "nothing started before the approval")
        m = self.start()
        self.assertEqual(
            (m["recette"], m["controles"][0]["approved"], m["tentatives_max"]),
            ({"name": "fix-tests", "version": 1}, True, 2),
        )
        self.assertIn("Répare les tests du module store.", m["cahier"])
        self.assertTrue(tasks.available(), "a new database has the task table (M-3)")
        (shown,) = [e["detail"] for e in tasks.events(tasks.task_id("mission", m["id"])) if e["type"] == "recipe"]
        self.assertEqual(shown["checks"], [{"name": "tests", "command": PYTHON + " check.py", "approved": True}])

    def test_a_check_the_rules_allow_needs_no_approval_and_a_refused_one_refuses_the_task(self):
        allow = [{"id": "a", "effect": "allow", "command": PYTHON + " check.py"}]
        with mock.patch.object(approval_rules, "user_rules", lambda: allow):
            m = recipes.start("fix-tests", {"module": "store"}, "principal")
        self.assertFalse(m["controles"][0]["approved"], "nothing was approved: a rule lets it run")
        deny = [{"id": "d", "effect": "deny", "command": PYTHON + " *"}]
        with (
            mock.patch.object(approval_rules, "user_rules", lambda: deny),
            self.assertRaises(recipes.RecipeError) as caught,
        ):
            recipes.start("fix-tests", {"module": "store"}, "principal", approve=True)
        self.assertEqual(caught.exception.code, "check_refused")

    def test_a_failed_check_sends_the_mission_back_with_its_name_and_tail_then_it_passes(self):
        m = self.start()
        self.assertTrue(mission.one_step())  # the model says it is done
        current = mission.find(m["id"])
        self.assertEqual((current["etat"], current["verifier"]), ("en_cours", True), "not done before the checks")
        self.assertTrue(mission.one_step())  # the checks run, and fail
        current = mission.find(m["id"])
        self.assertEqual((current["etat"], current["tentatives"]), ("en_cours", 1))
        self.assertTrue(mission.one_step())  # next attempt: the model reads what failed and fixes it
        told = RECEIVED[-1]
        self.assertIn("« tests »", told)
        self.assertIn("FAIL: ok.txt is missing", told)
        self.assertIn("3", told)
        self.assertNotIn("noise line 0\n", told, "only the end of the output")
        self.assertTrue((self.folder / "ok.txt").is_file())
        self.assertTrue(mission.one_step())  # the checks pass
        done = mission.find(m["id"])
        self.assertEqual((done["etat"], done["tentatives"]), ("terminee", 2))
        self.assertIn("Corrigé.", done["bilan"])
        self.assertTrue(tasks.available(), "a new database has the task table (M-3)")
        first, second = self.check_events(m)
        self.assertEqual((first["attempt"], first["of"], first["passed"]), (1, 2, False))
        self.assertEqual((first["failed"], first["checks"][0]["exit"]), ("tests", 3))
        self.assertIn("FAIL: ok.txt is missing", first["tail"])
        self.assertLessEqual(len(first["tail"]), recipes.TAIL_CHARS)
        self.assertEqual((second["attempt"], second["passed"]), (2, True))
        self.assertEqual(tasks.find(tasks.task_id("mission", m["id"]))["attempts"], 2)

    def test_the_last_failed_attempt_blocks_the_mission_and_an_answer_gives_new_attempts(self):
        recipes.save(recipe(attempts=1))
        m = self.start()
        with mock.patch.object(mission, "notify") as notify:
            mission.one_step()
            mission.one_step()
        blocked = mission.find(m["id"])
        self.assertEqual(blocked["etat"], "bloquee")
        self.assertIn("« tests »", blocked["question"])
        self.assertIn("FAIL: ok.txt is missing", blocked["question"])
        notify.assert_called_once()
        mission.action("repondre", {"id": m["id"], "texte": "Crée ok.txt."})
        self.assertEqual((mission.find(m["id"])["etat"], mission.find(m["id"])["tentatives"]), ("en_cours", 0))

    def test_a_check_is_decided_again_before_it_runs(self):
        m = self.start()
        mission.one_step()
        marker = self.folder / "ran.txt"
        (self.folder / "check.py").write_bytes(b"open('ran.txt', 'w').write('x')\n")
        deny = [{"id": "d", "effect": "deny", "command": PYTHON + " *"}]
        with mock.patch.object(approval_rules, "user_rules", lambda: deny), mock.patch.object(mission, "notify"):
            mission.one_step()
        self.assertFalse(marker.exists(), "a rule added since refuses the check: it does not run")
        blocked = mission.find(m["id"])
        self.assertEqual(blocked["etat"], "bloquee")
        self.assertIn("« tests »", blocked["question"])
        # a check that was allowed by a rule, not approved, is not run once the rule is gone
        mission.modify(m["id"], etat="en_cours", verifier=True, controles=[dict(m["controles"][0], approved=False)])
        with mock.patch.object(mission, "notify"):
            mission.one_step()
        self.assertFalse(marker.exists())
        self.assertEqual(mission.find(m["id"])["etat"], "bloquee")

    def test_a_check_has_a_timeout(self):
        (self.folder / "check.py").write_bytes(b"import time\nprint('started')\ntime.sleep(30)\n")
        recipes.save(recipe(checks=[{"name": "slow", "command": PYTHON + " check.py", "timeout": 1}]))
        m = self.start()
        mission.one_step()
        mission.one_step()
        current = mission.find(m["id"])
        self.assertEqual((current["etat"], current["tentatives"]), ("en_cours", 1))
        self.assertIn("« slow »", current["controle_echoue"])
        self.assertTrue(tasks.available(), "a new database has the task table (M-3)")
        (event,) = self.check_events(m)
        self.assertEqual(event["checks"][0]["reason"], "timeout")
        self.assertLess(event["checks"][0]["seconds"], 15)

    def test_a_dry_run_has_no_checks_to_run(self):
        m = recipes.start("fix-tests", {"module": "store"}, "principal", autonomous=False)
        self.assertEqual(m["controles"], [])
        mission.one_step()
        self.assertEqual(mission.find(m["id"])["etat"], "terminee")
        self.assertIn("check.py", m["cahier"], "the checks are named in the brief")

    def test_the_model_is_offered_the_recipe_tools_and_the_mission_tools(self):
        recipes.save(recipe(tools=["lire", "lister"], checks=[]))
        self.start()
        mission.one_step()
        offered = OFFERED[0]
        self.assertTrue({"lire", "lister", "mission_terminer", "mission_bloquee"} <= offered, offered)
        self.assertFalse({"ecrire", "executer"} & offered, offered)

    def test_a_mission_without_a_recipe_is_unchanged(self):
        m = mission.create("Jeu", "Crée un petit jeu.", "principal")
        mission.one_step()
        self.assertEqual(mission.find(m["id"])["etat"], "terminee")
        self.assertIn("executer", OFFERED[0])


if __name__ == "__main__":
    unittest.main()
