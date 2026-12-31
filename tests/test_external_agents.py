"""Aider, Claude Code and Codex as agents of a team (`lutin.external_agents`, 3.0 F.3, D-5), with fake programs found on
the search path: what they are started with, the key they alone receive, the files kept away from them, what is spent,
what refuses them, how a run ends, and an agent of a team that works with one. Hermetic: no real program, no network."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_team as T

from lutin import agent_profiles, external_agents, mission, outbound_policy, providers, team, team_helpers, team_room
from lutin import turn_runner
from lutin import core as _m
from lutin.providers import budget, prices

KEY = "sk-" + "test" * 8  # built here: no key in the repository

# What the fake program does: it writes what it was given, then what FAKE says.
FAKE = """
import json, os, pathlib, sys, time
here = pathlib.Path(__file__).parent
if "--version" in sys.argv:
    print("fake 1.2.3"); sys.exit(0)
plan = json.loads((here / "plan.json").read_text("utf-8"))
argv = sys.argv[1:]
asked = pathlib.Path(argv[argv.index("--message-file") + 1]).read_text("utf-8") if "--message-file" in argv else sys.stdin.buffer.read().decode("utf-8")
seen = {"argv": argv, "asked": asked, "env": dict(os.environ), "files": sorted(p.as_posix() for p in pathlib.Path(".").rglob("*") if p.is_file())}
(here / "seen.json").write_text(json.dumps(seen), "utf-8")
for name, text in plan.get("write", {}).items():
    pathlib.Path(name).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(name).write_text(text, "utf-8")
for line in plan.get("say", []):
    print(line if isinstance(line, str) else json.dumps(line), flush=True)
time.sleep(plan.get("wait", 0))
sys.exit(plan.get("exit", 0))
"""


def claude_says(text, cost=0.25, **more):
    working = {"type": "tool_use", "name": "Edit", "input": {"file_path": "mod1/new.py"}}
    return [
        {"type": "assistant", "message": {"content": [working]}},
        {"type": "result", "subtype": "success", "result": text, "total_cost_usd": cost, **more},
    ]


class Fakes(T.TeamCase):
    """The three programs on a search path of their own, a key, a permission and a budget."""

    def setUp(self):
        super().setUp()
        self.bin = Path(tempfile.mkdtemp(prefix="lutin-external-"))
        (self.bin / "fake.py").write_text(FAKE, encoding="utf-8")
        for name in ("aider", "claude", "codex"):
            if os.name == "nt":
                (self.bin / f"{name}.cmd").write_text(f'@"{sys.executable}" -B "%~dp0fake.py" %*\r\n', encoding="utf-8")
            else:
                (self.bin / name).write_text(f'#!/bin/sh\nexec "{sys.executable}" -B "{self.bin}/fake.py" "$@"\n')
                (self.bin / name).chmod(0o755)
        self.keys = dict.fromkeys(providers.IDS, KEY)
        engine = providers.AnthropicEngine.__mro__[1]
        self.allowed = True
        external_agents._versions.clear()
        for patch in (
            mock.patch.dict(
                os.environ, {"PATH": str(self.bin) + os.pathsep + os.environ["PATH"], "MY_TOKEN": "secret"}
            ),
            mock.patch.object(engine, "api_key", lambda engine: self.keys.get(engine.id, "")),
            mock.patch.object(outbound_policy, "allows", lambda project, place: self.allowed),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        for name in (budget.FILE, budget.SPENDING):
            self.addCleanup((_m.DATA / name).unlink, missing_ok=True)
        budget.put(20)
        self.work = Path(tempfile.mkdtemp(prefix="lutin-external-work-"))
        (self.work / "a.py").write_text("a = 1\n", encoding="utf-8")

    def plan(self, **what):
        (self.bin / "plan.json").write_text(json.dumps(what), encoding="utf-8")

    def seen(self):
        return json.loads((self.bin / "seen.json").read_text(encoding="utf-8"))

    def run_it(self, ident, **more):
        given = {"mission_id": "abcd1234", "project": "p1", "amount": 2.0, **more}
        return external_agents.run(ident, self.work, "Change a.py, s'il te plaît.", **given)

    def spent(self):
        month = budget._month(budget._spending(), budget.month_now())
        return budget._spent(month), month.get("waiting") or {}


class Runs(Fakes):
    def test_claude_code_reads_and_edits_with_the_key_and_nothing_else(self):
        self.plan(write={"a.py": "a = 2\n"}, say=claude_says("Fait."))
        said = []
        answer = self.run_it("claude", model="claude-sonnet-5", note=said.append)
        self.assertEqual((answer["said"], answer["error"], answer["cost"]), ("Fait.", "", 0.25))
        self.assertEqual(said, ["⚙ Edit mod1/new.py"])
        seen = self.seen()
        self.assertIn("Change a.py, s'il te plaît.", seen["asked"])
        self.assertNotIn(KEY, " ".join(seen["argv"]), "a command line is read by every program of the machine")
        self.assertEqual(seen["env"]["ANTHROPIC_API_KEY"], KEY)
        self.assertNotIn("MY_TOKEN", seen["env"])
        for option, value in (("--max-budget-usd", "2.00"), ("--tools", "Read,Edit,Write,Glob,Grep")):
            self.assertEqual(seen["argv"][seen["argv"].index(option) + 1], value)
        self.assertIn("--bare", seen["argv"], "the key only, never the session of the person")
        self.assertFalse(Path(seen["env"]["CLAUDE_CONFIG_DIR"]).exists(), "its folder goes with the run")
        self.assertEqual(self.spent(), (0.25, {}))

    def test_codex_works_in_its_sandbox_and_its_tokens_are_priced(self):
        usage = {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 500}
        message = {"type": "item.completed", "item": {"type": "agent_message", "text": "Done."}}
        self.plan(say=["not json", message, {"type": "turn.completed", "usage": usage}])
        price = {"input": 1000.0, "output": 2000.0, "cached": 1000.0, "tiers": []}
        with mock.patch.object(prices, "of", lambda *a: price):
            answer = self.run_it("codex", model="gpt-x")
        self.assertEqual((answer["said"], answer["cost"]), ("Done.", 2.0))
        argv = self.seen()["argv"]
        self.assertEqual(argv[argv.index("--sandbox") + 1], "workspace-write")
        self.assertEqual(argv[-1], "-", "the request comes on its input, never on the command line")
        self.assertEqual(self.seen()["env"]["CODEX_API_KEY"], KEY)

    def test_a_network_error_that_codex_got_over_is_not_a_failure(self):
        again = {"type": "error", "message": "Reconnecting... 1/5"}
        self.plan(say=[again, {"type": "turn.completed", "usage": {}}])
        self.assertEqual(self.run_it("codex")["error"], "")
        self.plan(say=[again, {"type": "turn.failed", "error": {"message": "no more"}}], exit=1)
        self.assertEqual(self.run_it("codex")["error"], "no more")

    def test_a_cost_nobody_says_counts_whole(self):
        self.plan(say=[{"type": "turn.completed", "usage": {}}])
        self.assertEqual(self.run_it("codex")["cost"], 2.0)
        self.assertEqual(self.spent()[0], 2.0)

    def test_aider_uses_a_model_of_this_machine_and_spends_nothing(self):
        budget._write({})
        self.allowed, self.keys = False, {}
        self.plan(write={"a.py": "a = 3\n", ".aider.tags.cache.v4/x": "cache"}, say=["Applied edit to a.py"])
        with mock.patch.object(_m, "settings", lambda: {"moteur": "ollama", "modele": "qwen3:8b"}):
            answer = self.run_it("aider", files=["a.py", "absent.py"])
        self.assertEqual((answer["error"], answer["cost"]), ("", 0.0))
        seen = self.seen()
        self.assertEqual(seen["argv"][seen["argv"].index("--model") + 1], "ollama_chat/qwen3:8b")
        self.assertIn("--file=a.py", seen["argv"])
        self.assertNotIn("--file=absent.py", seen["argv"])
        self.assertIn("--no-suggest-shell-commands", seen["argv"])
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["a.py"], "its cache is not a change")
        other = mock.patch.object(_m, "settings", lambda: {"moteur": "llamacpp", "modele": "m"})
        with other, self.assertRaises(external_agents.Refused):
            self.run_it("aider")

    def test_aider_reads_no_settings_but_the_ones_it_is_given(self):
        local = mock.patch.object(_m, "settings", lambda: {"moteur": "ollama", "modele": "qwen3:8b"})
        for name in (".aider.conf.yml", "deep/.aider.model.settings.yml"):
            (self.work / name).parent.mkdir(exist_ok=True)
            (self.work / name).write_text("test-cmd: whatever", encoding="utf-8")
        self.plan(say=["ok"])
        with local:
            self.run_it("aider")
            seen = self.seen()
            self.assertEqual(seen["files"], ["a.py"], "a file of the project cannot give it a command to run")
            for name in ("HOME", "USERPROFILE"):
                self.assertEqual(Path(seen["env"][name]).parent.name, "external_agents", "nor the person's own keys")
            self.assertTrue((self.work / ".aider.conf.yml").is_file(), "it comes back")
            above = self.work
            (above / ".git").mkdir()
            self.work = above / "deep"
            with self.assertRaisesRegex(external_agents.Refused, "aider.conf.yml"):
                self.run_it("aider")

    def test_aider_with_an_online_model(self):
        self.plan(say=["Tokens: 3k sent. Cost: $0.02 message, $0.05 session."])
        self.assertEqual(self.run_it("aider", model="openrouter:maker/model-1")["cost"], 0.05)
        seen = self.seen()
        self.assertEqual(seen["argv"][seen["argv"].index("--model") + 1], "openrouter/maker/model-1")
        self.assertEqual(seen["env"]["OPENROUTER_API_KEY"], KEY)

    def test_the_files_that_hold_keys_are_out_of_its_reach_and_come_back(self):
        (self.work / ".env").write_text("PASSWORD=x", encoding="utf-8")
        (self.work / "deep").mkdir()
        (self.work / "deep" / "server.pem").write_text("key", encoding="utf-8")
        self.plan(write={".env": "written by the program"}, say=claude_says("ok"))
        self.run_it("claude")
        self.assertEqual(self.seen()["files"], ["a.py"])
        self.assertEqual((self.work / ".env").read_text(encoding="utf-8"), "PASSWORD=x")
        self.assertTrue((self.work / "deep" / "server.pem").is_file())

    def test_a_run_a_crash_cut_short_gives_the_files_back_first(self):
        home = external_agents._home("abcd1234")
        (home / "aside").mkdir(parents=True)
        (home / "aside" / ".env").write_text("PASSWORD=x", encoding="utf-8")
        self.plan(say=claude_says("ok"))
        self.run_it("claude")
        self.assertEqual((self.work / ".env").read_text(encoding="utf-8"), "PASSWORD=x")
        self.assertFalse(home.exists())

    def test_what_refuses_a_run_refuses_it_before_it_starts(self):
        self.plan(say=claude_says("ok"))
        for change, error, word in (
            (lambda: setattr(self, "allowed", False), external_agents.Refused, "Internet"),
            (lambda: self.keys.clear(), external_agents.Refused, "clé"),
            (lambda: budget.put(1), budget.Exceeded, "2,00"),
            (
                lambda: (self.bin / ("claude.cmd" if os.name == "nt" else "claude")).unlink(),
                external_agents.Refused,
                "",
            ),
        ):
            with self.subTest(word):
                self.allowed, self.keys = True, dict.fromkeys(providers.IDS, KEY)
                budget.put(20)
                change()
                found = (
                    mock.patch.object(external_agents, "path_of", lambda ident: "") if not word else mock.MagicMock()
                )
                with found, self.assertRaises(error) as refused:
                    self.run_it("claude")
                self.assertIn(word, str(refused.exception))
        self.assertFalse((self.bin / "seen.json").exists())
        self.assertEqual(self.spent(), (0, {}))

    def test_a_failure_says_why_and_never_shows_the_key(self):
        self.plan(say=claude_says(f"invalid x-api-key {KEY}", cost=0, is_error=True), exit=1)
        answer = self.run_it("claude")
        self.assertIn("invalid x-api-key", answer["error"])
        self.assertNotIn(KEY, json.dumps(answer))
        self.plan(say=["no such model"], exit=3)
        self.assertIn("no such model", self.run_it("aider", model="openai_online:x")["error"])

    def test_it_stops_when_the_person_asks(self):
        self.plan(say=[], wait=30)
        stop = threading.Event()
        threading.Timer(1.5, stop.set).start()
        began = time.monotonic()
        answer = self.run_it("claude", stop=stop)
        self.assertTrue(answer["stopped"])
        self.assertLess(time.monotonic() - began, 15)
        self.assertEqual(answer["cost"], 2.0, "what it spent is not known: the whole amount stays counted")


class Profiles(Fakes):
    def test_the_list_says_what_is_missing(self):
        with mock.patch.object(providers.AnthropicEngine, "chosen", lambda engine: {"claude-sonnet-5": {}}):
            shown = {program["id"]: program for program in external_agents.listing()}
        self.assertEqual(shown["claude"]["version"], "1.2.3")
        self.assertEqual(shown["claude"]["models"], ["claude-sonnet-5"])
        self.assertIn("anthropic:claude-sonnet-5", shown["aider"]["models"])
        self.assertNotIn(KEY, json.dumps(shown))
        self.keys.clear()
        with mock.patch.object(external_agents, "path_of", lambda ident: ""):
            shown = external_agents.listing()
        self.assertFalse(any(program["installed"] or program["key"] for program in shown))

    def test_a_profile_that_names_a_program_is_checked(self):
        self.addCleanup(agent_profiles.remove, "paid")
        saved = agent_profiles.save("paid", {"name": "Paid", "program": "claude", "budget": 3, "tools": ["read"]})
        self.assertEqual((saved["budget"], saved["tools"]), (3.0, ["read", "files"]))
        for wrong in (
            {"program": "rm"},
            {"program": "claude", "model": "--dangerously-skip-permissions"},
            {"program": "claude", "model": "a b"},
            {"program": "aider", "model": "gpt-x"},
            {"program": "claude", "budget": 1000},
            {"program": "claude", "budget": True},
        ):
            with self.subTest(wrong), self.assertRaises(ValueError):
                agent_profiles.save("paid", {"name": "Paid", **wrong})

    def test_a_model_never_picks_one(self):
        self.addCleanup(agent_profiles.remove, "paid")
        agent_profiles.save("paid", {"name": "Paid", "program": "claude"})
        self.assertEqual(agent_profiles.of_a_model("paid"), agent_profiles.DEFAULT)
        self.assertEqual(agent_profiles.of_a_model("code"), "code")
        with self.assertRaises(ValueError):  # the one a model is given when it asks for no other
            agent_profiles.save(agent_profiles.DEFAULT, {"name": "General", "program": "claude"})
        for wrong in (0.004, -1, True):
            with self.assertRaises(ValueError, msg=wrong):
                agent_profiles.save("paid", {"name": "Paid", "program": "claude", "budget": wrong})
        self.assertNotIn("paid", team._prompt({"goal": "x"}, []))
        node = {"limits": {"helpers": 2}, "workers": {"w1": {}}, "helpers": []}
        node["plan"] = {"workers": [{"id": "w1", "write_set": ["."], "profile": "general"}]}
        asked = [{"titre": "t", "consigne": "c", "profil": "paid", "fichiers": ["a.py"]}]
        self.assertEqual(team_helpers._wanted(node, "w1", asked)[0]["profile"], agent_profiles.DEFAULT)


class InATeam(Fakes):
    def setUp(self):
        super().setUp()
        self.addCleanup(agent_profiles.remove, "paid")
        agent_profiles.save("paid", {"name": "Paid", "program": "claude", "budget": 2})
        self.addCleanup(team.ALIVE["turns"].clear)
        self.addCleanup(lambda: turn_runner.EXTRA.update(team=0))
        for patch in (
            mock.patch.object(mission, "advance", self.advance),
            mock.patch.object(team_room, "room", lambda wanted, *a, **k: {"agents": 1, "text": "full"}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def advance(m):
        return (T.REAL_ADVANCE if m.get("programme") else T.scripted_advance)(m)

    def until(self, ident, done, limit=40):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            view = team.view(ident)
            if done(view):
                return view
            if not team.step():
                time.sleep(0.02)
        return self.fail(f"not reached: {team.view(ident)['state']} {team.view(ident)['reason']}")

    def begun(self, *others, **more):
        paid = dict(T.worker("w1", ["mod1"]), profile="paid")
        return self.approved(T.plan(paid, *others), **more)

    def test_its_changes_wait_in_the_copy_like_those_of_any_agent(self):
        self.plan(write={"mod1/new.py": "1\n", "mod2/other.py": "out of its part"}, say=claude_says("All done."))
        before = self.original()
        view = self.until(self.begun(), lambda v: v["phase"] == "waiting_merge")
        agent = view["workers"][0]
        self.assertEqual((agent["program"], agent["spent"]), ("claude", 0.25))
        self.assertTrue(agent["report"].startswith("All done."))
        self.assertEqual(agent["merged"], ["mod1/new.py"])
        self.assertEqual(agent["held"], {"mod2/other.py": "out_of_scope"})
        self.assertEqual(self.original(), before, "the project itself is untouched")
        asked = self.seen()["asked"]
        self.assertIn("Write the files of w1.", asked)
        self.assertIn("copie du projet", asked)

    def test_a_failure_asks_the_person_and_the_answer_tries_again(self):
        self.plan(say=claude_says("credit too low", cost=0, is_error=True), exit=1)
        ident = self.begun()
        view = self.until(ident, lambda v: v["state"] == "blocked")
        self.assertIn("credit too low", view["reason"])
        self.assertTrue(view["asks"])
        self.plan(write={"mod1/new.py": "1\n"}, say=claude_says("ok"))
        team.answer(ident, "I added credit")
        self.until(ident, lambda v: v["phase"] == "waiting_merge")
        self.assertIn("I added credit", self.seen()["asked"])

    def working(self, ident):
        """The program of w1 is at work, on the thread of the loop that a test runs beside."""
        stop = threading.Event()
        self.addCleanup(stop.set)

        def loop():
            while not stop.is_set():
                if not team.step():
                    time.sleep(0.02)

        thread = threading.Thread(target=loop, daemon=True)
        thread.start()
        end = time.monotonic() + 30
        while not (self.bin / "seen.json").exists() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertTrue((self.bin / "seen.json").exists(), "it began")
        return stop, thread

    def test_thrown_away_while_it_works_nothing_of_the_project_is_left_behind(self):
        (self.folder / ".env").write_text("PASSWORD=x", encoding="utf-8")
        self.plan(say=claude_says("ok"), wait=30)
        ident = self.begun(agents=2)
        self.working(ident)
        work = Path(mission.find(team._find(ident)["workers"]["w1"]["mission"])["dossier"])
        team.discard(ident)
        self.assertFalse(work.exists())
        self.assertFalse(external_agents._home(team._find(ident)["workers"]["w1"]["mission"]).exists())

    def test_removed_by_the_person_it_stops_and_the_others_reach_the_end(self):
        T.SCRIPT["w2"] = {"mod2/new.py": "2\n"}
        self.plan(say=claude_says("ok"), wait=30)
        ident = self.begun(T.worker("w2", ["mod2"]), agents=2)
        self.working(ident)
        began = time.monotonic()
        team.drop(ident, "w1")
        while team.view(ident)["phase"] != "waiting_merge" and time.monotonic() - began < 60:
            time.sleep(0.05)
        view = team.view(ident)
        self.assertEqual((view["phase"], view["result"]["diff"]["added"]), ("waiting_merge", ["mod2/new.py"]))
        self.assertEqual(mission.find(team._find(ident)["workers"]["w1"]["mission"])["etat"], "terminee")

    def test_after_a_crash_it_never_spends_again_without_the_person(self):
        self.plan(write={"mod1/new.py": "1\n"}, say=claude_says("ok"))
        ident = self.begun()
        with (
            mock.patch.object(external_agents, "run", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            for _ in range(5):
                team.step()
        m = mission.find(team._find(ident)["workers"]["w1"]["mission"])
        aside = external_agents._home(m["id"]) / "aside"
        aside.mkdir(parents=True)
        (aside / ".env").write_text("PASSWORD=x", encoding="utf-8")
        mission.recover()
        self.assertEqual((Path(m["dossier"]) / ".env").read_text(encoding="utf-8"), "PASSWORD=x")
        view = self.until(ident, lambda v: v["state"] == "blocked")
        self.assertIn("Claude Code", view["reason"])
        self.assertFalse((self.bin / "seen.json").exists(), "it did not start again")
        team.answer(ident, "go on")
        self.until(ident, lambda v: v["phase"] == "waiting_merge")

    def test_it_takes_no_room_on_this_machine(self):
        T.SCRIPT["w2"] = {"mod2/new.py": "2\n"}
        self.plan(write={"mod1/new.py": "1\n"}, say=claude_says("ok"), wait=2)
        ident, together = self.begun(T.worker("w2", ["mod2"]), agents=2), []

        def done(view):
            together.append(sum(w["state"] == "running" for w in view["workers"]))
            return view["phase"] == "waiting_merge"

        self.until(ident, done)
        self.assertEqual(max(together), 2, "the room is for one agent here, and it asks for none")


if __name__ == "__main__":
    unittest.main()
