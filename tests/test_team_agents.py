"""Several agents of a team at once (3.0 F.1, ADR 0051): how many the machine holds (`team_room`), agents that really work
at the same time, the profiles, the pause, the work read by the person before it joins, and the helpers of an agent.

The turns are scripted as in `test_team`; the machine is fictitious (`hardware.demo_profile`: a card of 12 GB, 32 GB of
memory) and no engine runs."""

import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_team as T  # its folders, its scripted turns (imported as a module: its tests do not run here)

from lutin import (  # noqa: E402
    agent_profiles,
    engines,
    ephemeral,
    hardware,
    mission,
    model_fit,
    task_tree,
    team,
    team_helpers,
    team_room,
    turn_runner,
)

_m = T._m
GB = 1_000_000_000
OLLAMA, LLAMACPP = engines.ENGINES["ollama"], engines.ENGINES["llamacpp"]


def three(**extra):
    return T.plan(*(T.worker(f"w{i}", [f"mod{i}"], **extra) for i in (1, 2, 3)))


class Room(unittest.TestCase):
    """How many agents this machine holds, and why."""

    def setUp(self):
        machine = {"profil": hardware.demo_profile(), "quand": time.time(), "en_cours": False}
        for patch in (
            mock.patch.dict(model_fit._state, machine),
            mock.patch.dict(os.environ, {"OLLAMA_NUM_PARALLEL": ""}),
            mock.patch.object(type(LLAMACPP), "router_active", lambda engine: False),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def room(self, engine, size_gb, wanted=4, context=8192):
        with (
            mock.patch.object(_m, "current_engine", lambda *a: engine),
            mock.patch.object(
                type(engine), "models", lambda self: {"tailles": {"m": size_gb * GB}, "installes": ["m"]}
            ),
        ):
            return team_room.room(wanted, "m", context)

    def test_a_small_model_is_shared_by_as_many_agents_as_asked(self):
        room = self.room(LLAMACPP, 2)
        self.assertEqual((room["agents"], room["why"]), (4, "asked"))
        self.assertGreater(room["one_more"], 0)
        self.assertLess(room["one_more"], 2 * GB, "an agent more costs its conversation, not the weights")

    def test_a_model_that_fills_the_card_gives_one_agent_at_a_time_and_says_why(self):
        room = self.room(LLAMACPP, 9, context=32768)
        self.assertEqual((room["agents"], room["why"]), (1, "memory"))
        self.assertIn("une seule fois", room["text"])

    def test_shorter_conversations_are_suggested_when_they_let_more_agents_in(self):
        room = self.room(LLAMACPP, 5.5, context=32768)
        self.assertEqual(room["why"], "memory")
        self.assertGreater(room["shorter"]["agents"], room["agents"])
        self.assertLess(room["shorter"]["context"], 32768)

    def test_ollama_answers_one_conversation_at_a_time_unless_its_server_was_told_otherwise(self):
        room = self.room(OLLAMA, 2)
        self.assertEqual((room["agents"], room["why"]), (1, "engine"))
        self.assertIn("OLLAMA_NUM_PARALLEL", room["text"])
        with mock.patch.dict(os.environ, {"OLLAMA_NUM_PARALLEL": "2"}):
            self.assertEqual(self.room(OLLAMA, 2)["agents"], 2)
        with mock.patch.dict(os.environ, {"OLLAMA_NUM_PARALLEL": "what"}):
            self.assertEqual(self.room(OLLAMA, 2)["agents"], 1)

    def test_an_unknown_machine_gives_one_agent(self):
        with (
            mock.patch.dict(model_fit._state, {"profil": None}),
            mock.patch.object(model_fit, "ready_profile", lambda: None),
        ):
            self.assertEqual((lambda r: (r["agents"], r["why"]))(self.room(LLAMACPP, 2)), (1, "unknown"))

    def test_an_engine_on_another_machine_is_not_counted_here(self):
        with mock.patch.object(type(LLAMACPP), "address", lambda engine: "http://192.168.1.20:8080/v1"):
            self.assertEqual((lambda r: (r["agents"], r["why"]))(self.room(LLAMACPP, 40)), (4, "elsewhere"))

    def test_an_agent_waits_while_the_memory_is_short(self):
        memory = {"total": 32 << 30, "libre": 1 << 30, "engagement_libre": 1 << 30}
        with mock.patch.object(_m, "RESOURCE_GUARD", True), mock.patch("lutin.health.system_memory", lambda: memory):
            self.assertTrue(team_room.busy())
            memory["libre"] = 20 << 30
            self.assertEqual(team_room.busy(), "")

    def test_two_models_are_never_loaded_for_one_team(self):
        models = {"a": "one", "b": "two", "c": "one"}
        self.assertEqual(team_room.pick(["b", "c"], ["a"], models.get), "c")
        self.assertIsNone(team_room.pick(["b"], ["a"], models.get))
        self.assertEqual(team_room.pick(["a", "b"], [], models.get, last="two"), "b", "the loaded model goes first")
        self.assertEqual(team_room.pick(["a", "b"], [], models.get, last="three"), "a")
        self.assertIsNone(team_room.pick([], [], models.get))


class Team(T.TeamCase):
    def setUp(self):
        super().setUp()
        self.rooms = 4
        for patch in (
            mock.patch.object(
                team_room, "room", lambda wanted, *a, **k: {"agents": min(wanted, self.rooms), "text": "full"}
            ),
            mock.patch.object(team_room, "busy", lambda: ""),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(team.ALIVE["turns"].clear)
        self.addCleanup(lambda: turn_runner.EXTRA.update(team=0))
        for number in (1, 2, 3):
            T.SCRIPT[f"w{number}"] = {f"mod{number}/new.py": f"{number}\n"}

    def until(self, ident, done, limit=90):  # a loaded machine took 30 s for three agents and their checks
        end = time.monotonic() + limit
        while time.monotonic() < end:
            view = team.view(ident)
            if done(view):
                return view
            if not team.step():
                time.sleep(0.02)
        return self.fail(f"not reached: {team.view(ident)['state']} {team.view(ident)['reason']}")

    def worker(self, view, wid):
        return next(w for w in view["workers"] if w["id"] == wid)


class Together(Team):
    def crowd(self, asked, rooms=4):
        """Runs three independent agents, `asked` at once; gives the most that were in a turn at the same time."""
        self.rooms = rooms
        inside, most, lock = set(), [], threading.Lock()
        meet = threading.Barrier(min(asked, rooms, 3)) if min(asked, rooms) > 1 else None

        def turn(m):
            with lock:
                inside.add(m["id"])
                most.append(len(inside))
            if meet is not None and m["tours"] == 0 and len(most) <= meet.parties:
                meet.wait(20)  # they are really there together, or this fails
            try:
                return T.scripted_advance(m)
            finally:
                with lock:
                    inside.discard(m["id"])

        with mock.patch.object(mission, "advance", turn):
            ident = self.approved(three(), agents=asked)
            view = self.until(ident, lambda v: v["phase"] == "waiting_merge")
        self.assertEqual([w["state"] for w in view["workers"]], ["completed"] * 3)
        merged = view["result"]["diff"]["added"]
        self.assertEqual(sorted(merged), ["mod1/new.py", "mod2/new.py", "mod3/new.py"])
        self.assertEqual(view["usage"]["steps"], sum(w["steps"] for w in view["workers"]))
        self.assertGreaterEqual(view["usage"]["steps"], 3)
        return max(most)

    def test_agents_whose_parts_are_independent_work_at_the_same_time(self):
        self.assertEqual(self.crowd(3), 3)

    def test_one_agent_at_a_time_by_default(self):
        ident = self.approved(three())
        self.assertEqual(team.view(ident)["limits"]["agents"], 1)
        self.assertEqual(self.crowd_of_default(ident), 1)

    def crowd_of_default(self, ident):
        most = 0
        while team.view(ident)["phase"] == "working":
            team.step()
            most = max(most, sum(w["state"] == "running" for w in team.view(ident)["workers"]))
        return most

    def test_never_more_than_the_machine_holds_whatever_was_asked(self):
        self.assertEqual(self.crowd(3, rooms=2), 2)

    def test_what_waits_for_room_says_so_and_the_seats_come_back_at_the_end(self):
        self.rooms = 1
        ident = self.approved(three(), agents=3)
        view = self.until(ident, lambda v: v["waiting_for_room"])
        self.assertEqual(view["waiting_for_room"], "full")
        self.rooms = 3
        self.until(ident, lambda v: v["phase"] == "waiting_merge")
        team.step()
        self.assertEqual(turn_runner.EXTRA["team"], 0)

    def test_the_engine_is_told_how_many_conversations_to_hold_and_when_it_is_over(self):
        told = []
        engine = mock.Mock(hold=told.append)
        with mock.patch.object(_m, "current_engine", lambda *a: engine):
            ident = self.approved(three(), agents=2)
            self.until(ident, lambda v: v["phase"] == "waiting_merge")
            team.step()
        self.assertEqual((told[0], told[-1]), (2, 1))

    def test_an_agent_that_waits_for_another_does_not_start_beside_it(self):
        a, b = T.worker("w1", ["mod1"]), T.worker("w2", ["mod2"], depends_on=["w1"])
        ident = self.approved(T.plan(a, b), agents=4)
        while team.view(ident)["phase"] == "working":
            view = team.view(ident)
            if self.worker(view, "w2")["state"] == "running":
                self.assertEqual(self.worker(view, "w1")["state"], "completed")
            if not team.step():
                time.sleep(0.02)
        self.assertEqual(self.worker(team.view(ident), "w2")["state"], "completed")


class Person(Team):
    """What the person decides while the team works."""

    def test_a_paused_agent_waits_and_the_others_go_on(self):
        ident = self.approved(three())
        self.until(ident, lambda v: self.worker(v, "w1")["state"] == "running")
        team.pause(ident, "w1")
        view = self.until(ident, lambda v: v["state"] == "paused")
        self.assertEqual([w["state"] for w in view["workers"]], ["running", "completed", "completed"])
        self.assertTrue(self.worker(view, "w1")["paused"])
        team.resume(ident, "w1")
        self.assertEqual(self.until(ident, lambda v: v["phase"] == "waiting_merge")["state"], "waiting_approval")

    def test_the_whole_team_is_paused_and_stays_so_after_a_restart(self):
        ident = self.approved(three())
        self.until(ident, lambda v: self.worker(v, "w1")["state"] == "running")
        view = team.pause(ident)
        self.assertEqual((view["state"], view["on_hold"]), ("paused", True))
        self.assertFalse(team.step())
        team.recover()
        self.assertEqual(team.view(ident)["state"], "paused", "a restart does not undo what the person decided")
        with self.assertRaises(team.TeamError):
            team.pause(ident)
        self.assertFalse(team.resume(ident)["on_hold"])
        self.until(ident, lambda v: v["phase"] == "waiting_merge")

    def test_paused_then_restarted_the_agents_go_on_when_the_person_says_so(self):
        ident = self.approved(three())
        self.until(ident, lambda v: self.worker(v, "w1")["state"] == "running")
        team.pause(ident)
        task_tree.recover()  # what a start of Lutin does first
        team.recover()
        self.assertEqual(self.worker(team.view(ident), "w1")["state"], "paused")
        team.resume(ident)
        self.until(ident, lambda v: v["phase"] == "waiting_merge")

    def test_an_agent_that_breaks_blocks_the_team_with_its_reason_when_several_work(self):
        def turn(m):
            if m["nom"].endswith("w2"):
                raise OSError("the disk is full")
            return T.scripted_advance(m)

        with mock.patch.object(mission, "advance", turn):
            ident = self.approved(three(), agents=3)
            view = self.until(ident, lambda v: v["state"] == "blocked")
        self.assertIn("the disk is full", view["reason"])

    def test_what_cannot_be_paused_or_resumed_is_refused(self):
        ident = self.begin(three())
        for call in (lambda: team.pause(ident), lambda: team.resume(ident)):
            with self.assertRaises(team.TeamError) as raised:
                call()
            self.assertEqual(raised.exception.code, "wrong_phase")
        team.approve_plan(ident)
        for call in (
            lambda: team.pause(ident, "zz"),
            lambda: team.resume(ident, "zz"),
            lambda: team.accept(ident, "zz"),
        ):
            with self.assertRaises(team.TeamError) as raised:
                call()
            self.assertEqual(raised.exception.code, "not_found")
        for call in (
            lambda: team.pause(ident, "w1"),
            lambda: team.resume(ident, "w1"),
            lambda: team.accept(ident, "w1"),
        ):
            with self.assertRaises(team.TeamError) as raised:
                call()
            self.assertEqual(raised.exception.code, "wrong_phase")

    def test_the_work_of_an_agent_joins_the_result_only_once_read(self):
        ident = self.approved(three(), review=True)
        view = self.until(ident, lambda v: v["state"] == "waiting_approval")
        self.assertEqual(view["phase"], "working")
        self.assertEqual([w["to_review"]["files"] for w in view["workers"]], [[f"mod{i}/new.py"] for i in (1, 2, 3)])
        self.assertEqual(view["merge_log"], [])
        for wid in ("w1", "w2"):
            team.accept(ident, wid)
        T.SCRIPT["w3"] = {"mod3/better.py": "3\n"}
        team.retry(ident, "w3", "Another name for the file")
        view = self.until(ident, lambda v: v["state"] == "waiting_approval")
        self.assertEqual(self.worker(view, "w3")["to_review"]["files"], ["mod3/better.py"])
        team.accept(ident, "w3")
        view = self.until(ident, lambda v: v["phase"] == "waiting_merge")
        self.assertEqual(sorted(view["result"]["diff"]["added"]), ["mod1/new.py", "mod2/new.py", "mod3/better.py"])

    def test_the_number_of_agents_changes_while_they_work(self):
        ident = self.approved(three())
        self.assertEqual(team.set_limits(ident, agents=3, helpers=1)["limits"]["agents"], 3)
        with self.assertRaises(team.TeamError):
            team.set_limits(ident, agents=9)


class Profiles(Team):
    def test_the_built_in_profiles_and_the_ones_of_the_person(self):
        names = [profile["id"] for profile in agent_profiles.listing()]
        self.assertEqual(names, ["general", "code", "debug", "docs", "data", "research", "review"])
        own = {"name": "Mine", "instructions": "Be brief.", "tools": ["files"], "steps": 5}
        self.addCleanup(agent_profiles.remove, "mine")
        self.addCleanup(agent_profiles.remove, "code")
        self.assertEqual(agent_profiles.save("mine", own)["tools"], ["read", "files"])
        self.assertFalse(agent_profiles.get("mine")["builtin"])
        self.assertTrue(agent_profiles.save("code", own)["changed"])
        agent_profiles.remove("code")
        self.assertFalse(agent_profiles.get("code")["changed"], "the built-in one comes back")
        self.assertEqual(agent_profiles.get("gone")["id"], "general")

    def test_a_wrong_profile_is_refused(self):
        good = {"name": "A"}
        for ident, data in (
            ("../x", good),
            ("ok", {}),
            ("ok", {"name": "A", "approved": True}),
            ("ok", {"name": "A", "tools": ["everything"]}),
            ("ok", {"name": "A", "steps": 100_000}),
            ("ok", {"name": "A", "instructions": "x" * 5000}),
        ):
            with self.assertRaises(ValueError, msg=str(data)[:60]):
                agent_profiles.save(ident, data)

    def test_a_profile_never_gives_more_than_an_agent_has_and_takes_away_what_it_lacks(self):
        workers = [dict(T.worker("w1", ["mod1"]), profile="docs"), dict(T.worker("w2", ["mod2"]), profile="review")]
        ident = self.approved(T.plan(*workers))
        node = team._find(ident)
        self.assertLessEqual(team._tools(node, "w1"), team.WORKER_TOOLS)
        self.assertIn("ecrire", team._tools(node, "w1"))
        self.assertNotIn("executer", team._tools(node, "w1"))
        self.assertNotIn("ecrire", team._tools(node, "w2"))
        self.assertIn("executer", team._tools(node, "w2"))
        self.assertNotIn("confier", team._tools(node, "w1") | team._tools(node, "w2"))
        self.assertIn("Documentation", team._brief(node, "w1"))

    def test_an_agent_that_reports_changes_nothing_and_its_report_reaches_the_next(self):
        reader = dict(T.worker("w1", [], checks=()), profile="research")
        writer = T.worker("w2", ["mod2"], depends_on=["w1"])
        T.SCRIPT["w1"] = {"mod1/stray.py": "never kept\n"}
        ident = self.approved(T.plan(reader, writer))
        view = self.until(ident, lambda v: self.worker(v, "w2")["state"] == "running")
        self.assertIn("w1 is done", self.worker(view, "w1")["report"])
        self.assertIn("w1 is done", mission.find(self.worker(view, "w2")["mission"])["cahier"])
        view = self.until(ident, lambda v: v["phase"] == "waiting_merge")
        self.assertEqual(view["result"]["diff"]["added"], ["mod2/new.py"])

    def test_the_model_of_a_profile_is_used_only_when_the_machine_can_run_it(self):
        self.addCleanup(agent_profiles.remove, "mine")
        agent_profiles.save("mine", {"name": "Mine", "tools": ["files"], "model": "big"})
        ident = self.approved(T.plan(dict(T.worker("w1", ["mod1"]), profile="mine")))
        state = {"actif": True, "installes": ["big"], "tailles": {}}
        with (
            mock.patch.object(_m, "engine_state", lambda *a: state),
            mock.patch.object(team_room, "fits_here", lambda m: True),
        ):
            self.assertEqual(team._model_of(team._find(ident), "w1"), "big")
        with (
            mock.patch.object(_m, "engine_state", lambda *a: state),
            mock.patch.object(team_room, "fits_here", lambda m: False),
        ):
            view = self.until(ident, lambda v: self.worker(v, "w1")["mission"])
        self.assertNotEqual(self.worker(view, "w1")["model"], "big")
        self.assertTrue(any("big" in notice for notice in view["notices"]), view["notices"])


class Helpers(Team):
    def asked(self, agents, helpers=2, **spec):
        """A team of one agent that asks for `agents` at its first turn, then finishes."""

        def turn(m):
            if m["nom"].endswith("w1") and not m.get("asked"):
                mission.modify(m["id"], asked=True)
                try:
                    self.said = team_helpers.ask(m["id"], agents)
                except team_helpers.Refused as error:
                    self.said = error
                return True
            return T.scripted_advance(m)

        patch = mock.patch.object(mission, "advance", turn)
        patch.start()
        self.addCleanup(patch.stop)
        return self.approved(T.plan(T.worker("w1", ["mod1", "mod2"], **spec)), helpers=helpers)

    def test_an_agent_hands_parts_of_its_work_and_goes_on_with_what_they_did(self):
        T.SCRIPT["one"] = {"mod2/one.py": "1\n"}
        T.SCRIPT["two"] = {"mod2b/two.py": "outside\n", "mod1/two.py": "2\n"}
        parts = [
            {"titre": "one", "consigne": "Write one", "fichiers": ["mod2"]},
            {"titre": "two", "consigne": "Write two", "fichiers": ["mod1/two.py"], "profil": "code"},
        ]
        ident = self.asked(parts)
        view = self.until(ident, lambda v: len(v["workers"]) == 3)
        self.assertEqual([w["helps"] for w in view["workers"]], ["", "w1", "w1"])
        self.assertTrue(self.worker(view, "w1")["waits_for_helpers"])
        self.until(ident, lambda v: not self.worker(v, "w1")["waits_for_helpers"])
        note = mission.find(team._find(ident)["workers"]["w1"]["mission"])["note"]
        self.assertIn("one is done", note)
        view = self.until(ident, lambda v: v["phase"] == "waiting_merge")
        added = view["result"]["diff"]["added"]
        self.assertEqual(sorted(added), ["mod1/new.py", "mod1/two.py", "mod2/one.py"])
        self.assertIn("mod2b/two.py", self.worker(view, "w1.2")["held"])

    def test_the_answer_to_a_helper_does_not_wake_the_agent_it_helps(self):
        ident = self.asked([{"titre": "one", "consigne": "Write one", "fichiers": ["mod2"]}])
        view = self.until(ident, lambda v: len(v["workers"]) == 2 and v["workers"][1]["mission"])
        mission.modify(view["workers"][1]["mission"], etat="bloquee", question="Which one?")
        view = self.until(ident, lambda v: v["state"] == "blocked")
        self.assertTrue(view["asks"])
        T.SCRIPT["one"] = {"mod2/one.py": "1\n"}
        team.answer(ident, "The first")
        parent = mission.find(team._find(ident)["workers"]["w1"]["mission"])
        self.assertEqual((parent["etat"], bool(parent["confie"])), ("pause", True), "it still waits for its helper")
        view = self.until(ident, lambda v: v["phase"] == "waiting_merge" or v["state"] == "blocked")
        self.assertEqual(view["phase"], "waiting_merge", view["reason"])

    def test_a_helper_that_fails_does_not_block_the_team_its_agent_is_told(self):
        T.SCRIPT["one"] = "budget"
        ident = self.asked([{"titre": "one", "consigne": "Write one", "fichiers": ["mod2"]}])
        self.until(ident, lambda v: len(v["workers"]) == 2)
        self.until(ident, lambda v: not self.worker(v, "w1")["waits_for_helpers"])
        self.assertIn("À toi de le faire", mission.find(team._find(ident)["workers"]["w1"]["mission"])["note"])
        self.assertEqual(self.until(ident, lambda v: v["phase"] == "waiting_merge")["state"], "waiting_approval")

    def test_a_request_out_of_bounds_is_refused_with_its_reason(self):
        part = {"titre": "a", "consigne": "Do it", "fichiers": ["mod1"]}
        for agents in (
            None,
            [],
            [part, dict(part, fichiers=["mod2"]), dict(part, fichiers=["mod2/x"])],  # one too many
            [dict(part, fichiers=["mod3"])],  # not what its agent may change
            [dict(part, fichiers=[])],
            [dict(part, consigne="")],
            [part, dict(part, titre="b", fichiers=["mod1/x.py"])],  # the same place
        ):
            with self.subTest(agents=agents):
                ident = self.asked(agents)
                self.until(ident, lambda v: getattr(self, "said", None) is not None)
                self.assertIsInstance(self.said, team_helpers.Refused)
                self.assertEqual(len(team.view(ident)["workers"]), 1)
                self.said = None
                team.discard(ident)

    def test_nobody_asks_for_helpers_unless_the_person_allowed_it_nor_too_deep(self):
        ident = self.asked([{"titre": "a", "consigne": "Do it", "fichiers": ["mod1"]}], helpers=0)
        self.until(ident, lambda v: getattr(self, "said", None) is not None)
        self.assertIsInstance(self.said, team_helpers.Refused)
        node = {"limits": {"helpers": 4}, "workers": {"a": {}, "a.1": {}, "a.1.1": {}}}
        node["helpers"] = [{"id": "a.1", "helps": "a"}, {"id": "a.1.1", "helps": "a.1"}]
        self.assertEqual([team_helpers.allowed(node, w) for w in ("a", "a.1", "a.1.1")], [True, True, False])
        with self.assertRaises(team_helpers.Refused):
            team_helpers.ask("nobody", [])

    def test_stopping_the_team_stops_the_helpers_and_discarding_removes_their_copies(self):
        ident = self.asked([{"titre": "one", "consigne": "Write one", "fichiers": ["mod2"]}])
        self.until(ident, lambda v: len(v["workers"]) == 2 and v["workers"][1]["mission"])
        copy = Path(ephemeral.read(team.view(ident)["workers"][1]["workspace"])["work"])
        self.assertTrue(copy.is_dir())
        team.discard(ident)
        self.assertFalse(copy.exists())
        self.assertEqual([m["etat"] for m in mission.read()], ["terminee"] * 2)
        self.assertTrue(all(n["state"] in team.FINISHED for n in task_tree.read()))


if __name__ == "__main__":
    unittest.main()
