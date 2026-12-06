"""Persistent goals with a judge at every cycle (V2 RUNTIME-014, ADR 0025), on a fake engine: the working model reads a file,
then the judge (the same fake engine, told apart by its system message) answers what the test wants.

What is fixed here:
- the five verdicts move the goal: DONE completes it, CONTINUE gives the next cycle what is missing, BLOCKED asks, WAIT sleeps a
  bounded time and wakes, NEEDS_REVIEW waits for the person;
- the judge never marks DONE without evidence: for every criterion it must cite evidence ids that exist (the results of the tools
  Lutin saw, never what the model says); a DONE that does not is not accepted and the goal continues; a judge that fails, answers
  something unreadable or unknown gives NEEDS_REVIEW;
- a spent budget (cycles, hours worked) blocks the goal and asks, and is never `completed`, even when the judge would say done; more
  budget lets it go on;
- the person comes first: a busy conversation or a message waiting holds the cycle back, and a message that arrives stops it
  without counting or judging it;
- the goal survives a restart (criteria, evidence, cycles are in the table; a running goal resumes or asks), a lost conversation
  (the next cycle makes one and gives the criteria again) and the actions of the person (pause, continue, accept, cancel);
- the turns are read-only unless the person made the goal autonomous;
- RUNTIME-015, the checks: a goal's check commands are decided and approved when it is created (never by a model); a DONE
  stands only when Lutin has run every check in the goal's folder and all passed; a failing check (exit code, time) gives
  CONTINUE with its name and the end of its output for the next cycle; a check refused when it runs blocks the goal and
  asks; nothing is decided when the person stopped the goal during a check; a goal without checks is judged on its
  evidence alone.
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

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-goals-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import goals, progress_sheet, recipes, storage, store, task_tree, tasks, turn_runner  # noqa: E402

WORKER, JUDGED, JUDGE = [], [], {"v": None}
TOOL = {"v": "lire"}
PYTHON = f'"{sys.executable}"'
# A check that passes only once `ok.flag` exists in the folder it runs in, and says so on its output.
NEEDS_FLAG = PYTHON + " -c \"import os,sys; print('missing ok.flag'); sys.exit(0 if os.path.exists('ok.flag') else 3)\""


def tool_call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def verdict(name="DONE", evidence=("E1",), met=(1, 2), reason="Checked.", **extra):
    """The judge's answer as text: `met` criteria are said met with the evidence cited."""
    return json.dumps(
        {
            "verdict": name,
            "reason": reason,
            "criteria": [{"n": n, "met": True, "evidence": list(evidence)} for n in met],
            **extra,
        }
    )


class FakeEngine(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, data, kind="application/json"):
        body = json.dumps(data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send({"models": [{"name": "qwen3.8:27b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            self.send({"capabilities": ["completion", "tools"]})
            return
        msgs = body.get("messages", [])
        system = msgs[0].get("content", "") if msgs else ""
        last = msgs[-1] if msgs else {}
        if system.startswith("Tu es le JUGE"):
            JUDGED.append(last.get("content", ""))
            answer = JUDGE["v"]
            if callable(answer):
                answer = answer(last.get("content", ""))
            if answer is None:
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send({"message": {"role": "assistant", "content": answer}, "done": True})
            return
        if system.startswith("Tu tiens la fiche"):
            self.send({"message": {"role": "assistant", "content": "{}"}, "done": True})
            return
        if last.get("role") == "user" and str(last.get("content", "")).startswith("OBJECTIF PERSISTANT"):
            WORKER.append(last["content"])
            if TOOL["v"] == "fail":
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            reply = (
                tool_call("ecrire", chemin="out.txt", contenu="written")
                if TOOL["v"] == "ecrire"
                else tool_call("lire", chemin="notes.txt")
            )
        else:
            reply = {"role": "assistant", "content": "Point : fait pour ce cycle."}
        if body.get("stream", True):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            self.wfile.write((json.dumps({"message": reply, "done": True}) + "\n").encode("utf-8"))
        else:
            self.send({"message": reply, "done": True})


class Goals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeEngine)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.real_ollama, _m.OLLAMA = _m.OLLAMA, "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.folder = _TEMP / "travail"
        cls.folder.mkdir()
        cls.real_config = _m.read_config
        _m.read_config = lambda: {"emplacements": {"travail": str(cls.folder)}}

    @classmethod
    def tearDownClass(cls):
        _m.OLLAMA, _m.read_config = cls.real_ollama, cls.real_config
        cls.server.shutdown()

    def setUp(self):
        WORKER.clear()
        JUDGED.clear()
        TOOL["v"] = "lire"
        JUDGE["v"] = verdict()
        _m.ACTIVE_TURNS.clear()
        _m.TURNS_ROOT.clear()
        for kind in ("goal", "task"):
            tasks.save(kind, [])
        for f in self.folder.glob("*"):
            f.unlink()
        (self.folder / "notes.txt").write_text("the notes: three items\n", encoding="utf-8")

    def goal(self, **kw):
        record = goals.create(
            kw.get("title", "Notes"),
            kw.get("goal", "Read the notes and say what they hold"),
            kw.get("criteria", ["The notes were read", "Their content is known"]),
            "principal",
            kw.get("hours"),
            kw.get("cycles"),
            kw.get("autonomous", False),
            kw.get("parent", ""),
            checks=kw.get("checks"),
            approve_checks=kw.get("approve", True),
        )
        return task_tree.row_id(record)

    def get(self, ident):
        return goals.find(ident)

    def events(self, ident, kind):
        return [e for e in tasks.events(ident) if e["type"] == kind]

    def test_done_needs_evidence_for_every_criterion_and_completes_the_goal(self):
        ident = self.goal()
        self.assertTrue(goals.one_step())
        done = self.get(ident)
        self.assertEqual((done["state"], done["verdict"], done["cycles"]), ("completed", "DONE", 1))
        self.assertEqual(done["result"], "Checked.")
        self.assertEqual(len(done["evidence"]), 1)
        self.assertEqual((done["evidence"][0]["id"], done["evidence"][0]["tool"]), ("E1", "lire"))
        self.assertIn("three items", done["evidence"][0]["text"], "the evidence is what the tool returned")
        verdicts = [e["detail"] for e in self.events(ident, "verdict")]
        self.assertEqual([(v["verdict"], v["evidence"]) for v in verdicts], [("DONE", ["E1"])])
        self.assertIn("E1 (cycle 1, lire)", JUDGED[0], "the judge is given the evidence")
        self.assertIn("1. The notes were read\n2. Their content is known", JUDGED[0])
        self.assertFalse(goals.one_step(), "a completed goal does not cycle again")

    def test_a_done_without_proof_of_every_criterion_is_not_accepted(self):
        cases = {
            "no evidence cited": verdict(evidence=()),
            "an evidence that does not exist": verdict(evidence=("E99",)),
            "one criterion proven only": verdict(met=(1,)),
            "a criterion said not met": json.dumps(
                {
                    "verdict": "DONE",
                    "reason": "ok",
                    "criteria": [
                        {"n": 1, "met": True, "evidence": ["E1"]},
                        {"n": 2, "met": False, "evidence": ["E1"]},
                    ],
                }
            ),
            "no list of criteria at all": json.dumps({"verdict": "DONE", "reason": "ok"}),
        }
        for name, answer in cases.items():
            with self.subTest(name):
                tasks.save("goal", [])
                JUDGE["v"] = answer
                ident = self.goal()
                self.assertTrue(goals.one_step())
                after = self.get(ident)
                self.assertEqual((after["state"], after["verdict"]), ("pending", "CONTINUE"), name)
                self.assertNotEqual(after["state"], "completed")
                self.assertIn("Preuve manquante", after["hint"])
                detail = self.events(ident, "verdict")[-1]["detail"]
                self.assertEqual((detail["verdict"], detail["claimed"]), ("CONTINUE", "DONE"))
                self.assertEqual(after["journal"][-1]["claimed"], "DONE")

    def test_the_model_saying_it_is_done_is_not_evidence(self):
        ident = self.goal()
        JUDGE["v"] = lambda request: verdict(evidence=("E1",), met=(1, 2))
        self.assertTrue(goals.one_step())
        self.assertIn("CE QUE L'ASSISTANT DIT (pas une preuve) : Point : fait pour ce cycle.", JUDGED[0])
        evidence_part = JUDGED[0].split("PREUVES")[1].split("CE QUE L'ASSISTANT DIT")[0]
        self.assertNotIn("fait pour ce cycle", evidence_part, "the worker's own words are not among the evidence")
        self.assertEqual(self.get(ident)["state"], "completed")
        # a goal whose model said it is done and used no tool has no evidence to cite
        tasks.save("goal", [])
        JUDGED.clear()
        ident = self.goal()
        with mock.patch.object(goals, "_new_evidence", return_value=[]):
            self.assertTrue(goals.one_step())
        self.assertEqual(self.get(ident)["state"], "pending", "nothing to cite: not done")
        self.assertIn("(aucune)", JUDGED[0])

    def test_a_judge_that_fails_or_cannot_be_read_gives_needs_review_never_success(self):
        for name, answer in (
            ("the engine fails", None),
            ("not JSON", "I think it is done"),
            ("not an object", "[1, 2]"),
            ("an unknown verdict", json.dumps({"verdict": "SUCCESS", "reason": "yes"})),
            ("no verdict", json.dumps({"reason": "yes", "criteria": []})),
        ):
            with self.subTest(name):
                tasks.save("goal", [])
                JUDGE["v"] = answer
                ident = self.goal()
                self.assertTrue(goals.one_step())
                after = self.get(ident)
                self.assertEqual((after["state"], after["verdict"]), ("waiting_approval", "NEEDS_REVIEW"), name)
                self.assertTrue(after["question"], "the person is told why")
                self.assertEqual(after["cycles"], 1)

    def test_continue_hands_what_is_missing_to_the_next_cycle(self):
        ident = self.goal()
        JUDGE["v"] = json.dumps(
            {"verdict": "CONTINUE", "reason": "Half done", "next": "Summarise the three items", "criteria": []}
        )
        goals.one_step()
        after = self.get(ident)
        self.assertEqual((after["state"], after["hint"], after["cycles"]), ("pending", "Summarise the three items", 1))
        JUDGE["v"] = verdict(evidence=("E1", "E2"))
        goals.one_step()
        self.assertIn("Summarise the three items", WORKER[1], "the second cycle is told what the judge found missing")
        self.assertIn(
            "Critères de réussite", WORKER[1], "and gets the criteria again, whatever the conversation remembers"
        )
        done = self.get(ident)
        self.assertEqual(
            (done["state"], done["cycles"], [e["id"] for e in done["evidence"]]), ("completed", 2, ["E1", "E2"])
        )

    def test_blocked_asks_the_person_and_continue_with_a_note_goes_on(self):
        ident = self.goal()
        JUDGE["v"] = json.dumps({"verdict": "BLOCKED", "reason": "Which notes folder?", "criteria": []})
        goals.one_step()
        blocked = self.get(ident)
        self.assertEqual((blocked["state"], blocked["question"]), ("blocked", "Which notes folder?"))
        self.assertFalse(goals.one_step(), "a blocked goal waits for the person")
        goals.action(ident, "continue", {"note": "The folder is notes/"})
        self.assertEqual(self.get(ident)["state"], "pending")
        JUDGE["v"] = verdict(evidence=("E1", "E2"))
        goals.one_step()
        self.assertIn("The folder is notes/", WORKER[-1], "the person's answer goes first")
        self.assertEqual(self.get(ident)["state"], "completed")
        self.assertEqual(self.get(ident)["note"], "", "given once")

    def test_wait_sleeps_a_bounded_time_then_cycles_again(self):
        ident = self.goal()
        JUDGE["v"] = json.dumps({"verdict": "WAIT", "reason": "The build runs", "wait_minutes": 100000, "criteria": []})
        now = [1_000_000.0]
        with mock.patch.object(goals, "_now", lambda: now[0]):
            goals.one_step()
            sleeping = self.get(ident)
            self.assertEqual(sleeping["state"], "waiting_dependency")
            self.assertEqual(float(sleeping["wait_until"]), now[0] + goals.WAIT_MAX_MIN * 60, "the wait is bounded")
            self.assertFalse(goals.one_step(), "it sleeps")
            self.assertEqual(len(WORKER), 1)
            now[0] += goals.WAIT_MAX_MIN * 60 + 1
            JUDGE["v"] = verdict(evidence=("E1", "E2"))
            self.assertTrue(goals.one_step(), "it wakes up and cycles")
        self.assertEqual((self.get(ident)["state"], len(WORKER)), ("completed", 2))

    def test_a_spent_budget_blocks_and_asks_and_is_never_done(self):
        ident = self.goal(cycles=1)
        JUDGE["v"] = json.dumps({"verdict": "CONTINUE", "reason": "More", "next": "More", "criteria": []})
        goals.one_step()
        JUDGE["v"] = verdict(evidence=("E1",))
        self.assertFalse(goals.one_step())
        spent = self.get(ident)
        self.assertEqual(spent["state"], "blocked", "the budget is reached: the goal is not done")
        self.assertIn("n'est pas atteint pour autant", spent["question"])
        self.assertEqual(len(JUDGED), 1, "the judge was not asked to say yes at the limit")
        self.assertEqual(len(WORKER), 1, "no cycle past the budget")
        self.assertEqual(
            [(e["detail"]["budget"], e["detail"]["effect"]) for e in self.events(ident, "budget")],
            [("cycles", "block")],
        )
        goals.action(ident, "continue", {"add_cycles": 2})
        self.assertEqual(self.get(ident)["budget"]["cycles"], 3)
        self.assertTrue(goals.one_step())
        self.assertEqual(self.get(ident)["state"], "completed", "with budget again, a proven DONE completes it")

    def test_the_hours_worked_are_a_budget_too(self):
        ident = self.goal(hours=1)
        task_tree.patch(ident, worked_s=3601)
        self.assertFalse(goals.one_step())
        self.assertEqual(self.get(ident)["state"], "blocked")
        self.assertEqual([e["detail"]["budget"] for e in self.events(ident, "budget")], ["hours"])
        self.assertEqual(WORKER, [])

    def test_the_person_comes_first(self):
        ident = self.goal()
        conversation = _m.conv_new()
        task_tree.patch(ident, conversation=conversation["id"])
        _m.ACTIVE_TURNS[conversation["id"]] = threading.Event()  # a turn of the person is running there
        self.assertFalse(goals.one_step(), "a busy conversation holds the cycle back")
        self.assertEqual((WORKER, self.get(ident)["state"]), ([], "pending"))
        del _m.ACTIVE_TURNS[conversation["id"]]
        ticket = turn_runner.enqueue(conversation["id"])  # a message of the person is waiting
        self.addCleanup(turn_runner.withdraw, ticket)
        self.assertFalse(goals.one_step(), "a message waiting goes first")
        self.assertEqual(WORKER, [])
        turn_runner.withdraw(ticket)
        # a message that arrives during a cycle stops it: the cycle is neither counted nor judged
        with mock.patch.object(turn_runner, "waiting", lambda conv: 1 if WORKER else 0):
            self.assertTrue(goals.one_step())
        yielded = self.get(ident)
        self.assertEqual((yielded["state"], yielded["cycles"], JUDGED), ("pending", 0, []))
        self.assertEqual(yielded["reason"], "Cédé à ton message.")
        self.assertTrue(goals.one_step(), "and the goal goes on once the person is done")
        self.assertEqual(self.get(ident)["state"], "completed")

    def test_a_message_written_while_the_cycle_or_the_judge_works_is_kept_for_the_next_cycle(self):
        ident = self.goal()
        goals.action(ident, "message", {"text": "First note"})
        real_judge = goals.judge

        def judge_while_the_person_writes(goal, evidence, final):
            goals.action(ident, "message", {"text": "Later note"})
            return real_judge(goal, evidence, final)

        JUDGE["v"] = json.dumps({"verdict": "CONTINUE", "reason": "More", "next": "x", "criteria": []})
        with mock.patch.object(goals, "judge", judge_while_the_person_writes):
            goals.one_step()
        self.assertIn("First note", WORKER[0])
        self.assertEqual(
            self.get(ident)["note"], "Later note", "the note of the first cycle is spent, the later one stays"
        )
        goals.one_step()
        self.assertIn("Later note", WORKER[1])
        self.assertEqual(self.get(ident)["note"], "")

    def test_a_goal_the_person_pauses_during_a_cycle_is_not_judged_nor_moved_on(self):
        ident = self.goal()
        real = goals._follower

        def pausing(conversation, stop, state):
            emit = real(conversation, stop, state)

            def pause_once(event):
                if not state.get("paused"):
                    state["paused"] = True
                    goals.action(ident, "pause")
                emit(event)

            return pause_once

        with mock.patch.object(goals, "_follower", pausing):
            self.assertTrue(goals.one_step())
        paused = self.get(ident)
        self.assertEqual((paused["state"], paused["cycles"], JUDGED), ("paused", 0, []))
        self.assertFalse(goals.one_step(), "and it stays paused")

    def test_the_turns_are_read_only_unless_the_goal_is_autonomous(self):
        TOOL["v"] = "ecrire"
        self.goal()
        worker = threading.Thread(target=goals.one_step, daemon=True)
        worker.start()
        worker.join(30)
        if worker.is_alive():
            goals.stop_goals()
            self.fail("the cycle waited for an approval nobody can give: the turn was not read-only")
        goals.ALIVE["stop"].clear()
        self.assertFalse((self.folder / "out.txt").exists(), "a goal does not write unless the person said so")
        tasks.save("goal", [])
        self.goal(autonomous=True)
        goals.one_step()
        self.assertEqual((self.folder / "out.txt").read_text(encoding="utf-8"), "written")

    def test_an_action_nobody_can_approve_blocks_the_goal_with_its_reason(self):
        ident = self.goal()
        with mock.patch.object(goals, "_follower") as follower:

            def make(conversation, stop, state):
                state["refused"].append("Run the tests")
                return lambda event: None

            follower.side_effect = make
            goals.one_step()
        blocked = self.get(ident)
        self.assertEqual((blocked["state"], blocked["verdict"]), ("blocked", "BLOCKED"))
        self.assertIn("Run the tests", blocked["question"])
        self.assertEqual(JUDGED, [], "no judgment on a cycle that could not act")
        self.assertEqual(self.events(ident, "approval_needed")[0]["detail"], {"actions": ["Run the tests"]})

    def test_errors_in_a_row_pause_the_goal_and_a_good_cycle_resets_them(self):
        ident = self.goal()
        TOOL["v"] = "fail"
        for _ in range(goals.MAX_CONSECUTIVE_ERRORS - 1):
            goals.one_step()
        self.assertEqual(
            (self.get(ident)["state"], self.get(ident)["cycles"]), ("pending", 0), "an error is not a cycle"
        )
        TOOL["v"] = "lire"
        JUDGE["v"] = json.dumps({"verdict": "CONTINUE", "reason": "More", "next": "x", "criteria": []})
        goals.one_step()
        self.assertEqual(self.get(ident)["errors"], 0)
        TOOL["v"] = "fail"
        for _ in range(goals.MAX_CONSECUTIVE_ERRORS):
            goals.one_step()
        paused = self.get(ident)
        self.assertEqual(paused["state"], "paused")
        self.assertEqual([e["detail"]["budget"] for e in self.events(ident, "budget")], ["errors"])

    def test_the_goal_survives_a_restart_and_a_lost_conversation(self):
        ident = self.goal()
        JUDGE["v"] = json.dumps({"verdict": "CONTINUE", "reason": "More", "next": "Summarise", "criteria": []})
        goals.one_step()
        first = self.get(ident)
        store.close()  # a restart: the table is read again from the file
        again = self.get(ident)
        for field in ("criteria", "evidence", "cycles", "hint", "journal", "budget", "conversation"):
            self.assertEqual(again[field], first[field], field)
        # the conversation is lost (deleted by the person): the next cycle makes one, the goal does not depend on it
        storage.conv_delete(first["conversation"])
        JUDGE["v"] = verdict(evidence=("E1", "E2"))
        goals.one_step()
        last = self.get(ident)
        self.assertNotEqual(last["conversation"], first["conversation"])
        self.assertEqual(last["state"], "completed")
        self.assertIn("The notes were read", WORKER[-1], "the criteria are given again to the new conversation")
        sheet = progress_sheet.read(last["conversation"])
        self.assertEqual(
            sheet["criteres"][:2], ["The notes were read", "Their content is known"], "and its sheet starts from them"
        )
        self.assertEqual(
            [e["id"] for e in last["evidence"]], ["E1", "E2"], "the evidence of the first conversation is kept"
        )

    def test_a_running_goal_resumes_after_a_restart_or_asks_when_an_action_is_uncertain(self):
        ident = self.goal()
        task_tree.transition(ident, "running", counted=False)
        self.assertEqual(goals.recover(), 1)
        self.assertEqual(self.get(ident)["state"], "pending")
        self.assertEqual([e["detail"] for e in self.events(ident, "recovered")], [{"resumed": True}])
        conversation = _m.conv_new()
        conversation["messages"] = [
            {"role": "user", "content": "go"},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "ecrire", "arguments": {}}}]},
        ]
        _m.conv_write(conversation)
        task_tree.patch(ident, conversation=conversation["id"])
        task_tree.transition(ident, "running", counted=False)
        goals.recover()
        asked = self.get(ident)
        self.assertEqual(asked["state"], "blocked")
        self.assertIn("ecrire", asked["question"])
        self.assertEqual(goals.recover(), 0, "once")

    def test_the_person_can_pause_resume_accept_cancel_and_write(self):
        ident = self.goal()
        goals.action(ident, "pause")
        self.assertFalse(goals.one_step(), "a paused goal does not cycle")
        self.assertEqual(self.get(ident)["state"], "paused")
        goals.action(ident, "resume")
        self.assertEqual(self.get(ident)["state"], "pending")
        goals.action(ident, "message", {"text": "Mind the third item"})
        goals.one_step()
        self.assertIn("Mind the third item", WORKER[0])
        # a review: the person decides it is done
        tasks.save("goal", [])
        JUDGE["v"] = "no idea"
        ident = self.goal()
        goals.one_step()
        self.assertEqual(self.get(ident)["state"], "waiting_approval")
        accepted = goals.action(ident, "accept", {"note": "I read it myself"})
        self.assertEqual(
            (accepted["state"], accepted["result"], accepted["verdict"]), ("completed", "I read it myself", "ACCEPTED")
        )
        self.assertEqual(self.events(ident, "accepted")[0]["detail"]["by"], "person")
        other = self.goal(title="Other")
        self.assertEqual(goals.action(other, "cancel")["state"], "cancelled")
        for name, data, code in (
            ("resume", {}, "transition_refused"),
            ("message", {"text": ""}, "invalid"),
            ("dance", {}, "invalid"),
        ):
            with self.assertRaises(task_tree.TreeError) as refused:
                goals.action(other, name, data)
            self.assertEqual(refused.exception.code, code, name)

    def test_a_goal_with_an_unfinished_sub_goal_is_not_completed(self):
        parent = self.goal(title="Parent")
        child = self.goal(title="Child", parent=parent)
        JUDGE["v"] = verdict(evidence=("E1",))
        goals.one_step()
        first = self.get(parent)
        self.assertNotEqual(first["state"], "completed", "its sub-goal is not finished")
        self.assertEqual(self.get(child)["parent"], parent)
        self.assertIn("sous-tâche", first["hint"] or "")

    def test_the_fields_are_checked_and_the_number_of_goals_is_bounded(self):
        for kwargs in (
            {"criteria": []},
            {"criteria": "a text"},
            {"criteria": [""]},
            {"criteria": ["x" * 301]},
            {"criteria": ["x"] * 11},
            {"goal": "  "},
            {"hours": 0},
            {"hours": 73},
            {"cycles": 201},
            {"hours": True},
        ):
            with self.assertRaises(task_tree.TreeError, msg=kwargs) as refused:
                self.goal(**kwargs)
            self.assertEqual(refused.exception.code, "invalid", kwargs)
        with self.assertRaises(task_tree.TreeError):
            goals.create("t", "g", ["c"], "unknown-folder")
        for number in range(goals.MAX_GOALS):
            self.goal(title="G%d" % number)
        with self.assertRaises(task_tree.TreeError):
            self.goal(title="One too many")
        self.assertEqual(len(goals.read()), goals.MAX_GOALS)

    def test_before_the_data_migration_nothing_is_read_or_written(self):
        with mock.patch.object(tasks, "available", return_value=False):
            self.assertEqual(goals.read(), [])
            self.assertFalse(goals.one_step())
            self.assertEqual(goals.recover(), 0)
            with self.assertRaises(task_tree.TreeError) as refused:
                self.goal()
            self.assertEqual(refused.exception.code, "tasks_not_migrated")

    # --- RUNTIME-015: the checks
    def flag_check(self, **extra):
        return [dict({"name": "flag", "command": NEEDS_FLAG, "timeout": 60}, **extra)]

    def test_the_checks_are_decided_when_the_goal_is_created_never_by_the_model(self):
        with self.assertRaises(recipes.RecipeError) as ask:
            self.goal(checks=self.flag_check(), approve=False)
        self.assertEqual(ask.exception.code, "checks_need_approval")
        self.assertEqual([c["command"] for c in ask.exception.checks], [NEEDS_FLAG])
        self.assertEqual(goals.read(), [], "a goal whose checks are not approved is not created")
        with self.assertRaises(recipes.RecipeError) as refused:
            self.goal(checks=[{"name": "wipe", "command": "rm -rf /"}], approve=True)
        self.assertEqual(refused.exception.code, "check_refused", "approving does not lift a hardline refusal")
        with self.assertRaises(recipes.RecipeError) as invalid:
            self.goal(checks=[{"name": "x", "command": "echo 1", "shell": True}])
        self.assertEqual(invalid.exception.code, "invalid_recipe")
        self.assertEqual(goals.read(), [])
        ident = self.goal(checks=self.flag_check())
        stored = self.get(ident)["checks"]
        self.assertEqual([(c["name"], c["approved"]) for c in stored], [("flag", True)])
        shown = goals.view(self.get(ident))["checks"]
        self.assertEqual(shown, [{"name": "flag", "command": NEEDS_FLAG, "timeout": 60, "approved": True}])
        self.assertEqual(goals.view(self.get(self.goal(title="Plain")))["checks"], [])
        self.assertIn(
            "- flag : " + NEEDS_FLAG, goals.cycle_prompt(self.get(ident)), "the worker is told what will be run"
        )

    def test_a_done_stands_only_when_every_check_passes_in_the_goals_folder(self):
        (self.folder / "ok.flag").write_text("1", encoding="utf-8")
        where = PYTHON + " -c \"import os; open('where.txt','w').write(os.getcwd())\""
        ident = self.goal(checks=[*self.flag_check(), {"name": "where", "command": where}])
        self.assertTrue(goals.one_step())
        done = self.get(ident)
        self.assertEqual((done["state"], done["verdict"]), ("completed", "DONE"))
        self.assertIn("Contrôles passés : flag, where.", done["result"])
        ran = (self.folder / "where.txt").read_text(encoding="utf-8")
        self.assertEqual(os.path.normcase(os.path.realpath(ran)), os.path.normcase(os.path.realpath(self.folder)))
        event = self.events(ident, "check")[0]["detail"]
        self.assertEqual((event["passed"], [c["name"] for c in event["checks"]]), (True, ["flag", "where"]))

    def test_a_failing_check_turns_done_into_continue_and_the_next_cycle_is_told_why(self):
        ident = self.goal(checks=self.flag_check())
        self.assertTrue(goals.one_step())
        after = self.get(ident)
        self.assertEqual(
            (after["state"], after["verdict"]), ("pending", "CONTINUE"), "the judge said DONE; the check did not"
        )
        self.assertIn("flag", after["hint"])
        self.assertIn("missing ok.flag", after["hint"], "the end of the check's output is given")
        self.assertIn("code de sortie 3", after["hint"])
        failed = self.events(ident, "check")[0]["detail"]
        self.assertEqual((failed["passed"], failed["failed"]), (False, "flag"))
        verdict_event = self.events(ident, "verdict")[-1]["detail"]
        self.assertEqual((verdict_event["verdict"], verdict_event["claimed"]), ("CONTINUE", "DONE"))
        self.assertTrue(goals.one_step())
        self.assertIn("missing ok.flag", WORKER[-1], "the next cycle reads what failed")
        self.assertEqual(self.get(ident)["state"], "pending", "still failing: still not done")
        (self.folder / "ok.flag").write_text("1", encoding="utf-8")
        self.assertTrue(goals.one_step())
        done = self.get(ident)
        self.assertEqual((done["state"], done["verdict"], done["cycles"]), ("completed", "DONE", 3))

    def test_a_check_that_runs_out_of_time_or_prints_a_lot_fails_with_a_bounded_tail(self):
        slow = PYTHON + ' -c "import time; time.sleep(60)"'
        ident = self.goal(checks=[{"name": "slow", "command": slow, "timeout": 1}])
        goals.one_step()
        after = self.get(ident)
        self.assertEqual((after["state"], after["verdict"]), ("pending", "CONTINUE"))
        self.assertIn("délai de 1 s", after["hint"])
        tasks.save("goal", [])
        loud = PYTHON + " -c \"print('x' * 200000); import sys; sys.exit(1)\""
        ident = self.goal(checks=[{"name": "loud", "command": loud, "timeout": 60}])
        goals.one_step()
        self.assertEqual(self.get(ident)["verdict"], "CONTINUE")
        self.assertLess(len(self.get(ident)["hint"]), recipes.TAIL_CHARS + 600, "the output given on is bounded")

    def test_the_checks_run_only_when_the_judge_says_done(self):
        JUDGE["v"] = verdict("CONTINUE", reason="more to do", next="Read it again")
        marker = PYTHON + " -c \"open('ran.txt','w').write('1')\""
        ident = self.goal(checks=[{"name": "marker", "command": marker}])
        goals.one_step()
        self.assertEqual(self.get(ident)["verdict"], "CONTINUE")
        self.assertFalse((self.folder / "ran.txt").exists())
        self.assertEqual(self.events(ident, "check"), [])

    def test_a_check_refused_when_it_runs_blocks_the_goal_and_asks(self):
        marker = PYTHON + " -c \"open('ran.txt','w').write('1')\""
        ident = self.goal(checks=[{"name": "marker", "command": marker}])
        stored = [dict(c, approved=False) for c in self.get(ident)["checks"]]
        task_tree.patch(ident, checks=stored)  # an approval that is not there (or a rule added since)
        goals.one_step()
        blocked = self.get(ident)
        self.assertEqual((blocked["state"], blocked["verdict"]), ("blocked", "BLOCKED"))
        self.assertIn("marker", blocked["question"])
        self.assertFalse((self.folder / "ran.txt").exists(), "nothing runs without the approval given at creation")

    def test_a_goal_stopped_during_a_check_is_not_decided(self):
        ident = self.goal(checks=self.flag_check())

        def pause_then_stop(checks, root, stop=None):
            goals.action(ident, "pause")
            self.assertTrue(stop.is_set(), "pausing stops the check that runs")
            return [{"name": "flag", "ok": False, "exit": None, "seconds": 0.1, "reason": "stop", "tail": ""}]

        with mock.patch.object(recipes, "run_checks", side_effect=pause_then_stop):
            goals.one_step()
        after = self.get(ident)
        self.assertEqual(after["state"], "paused", "a paused goal is not put back to work by a check that was stopped")
        self.assertEqual(self.events(ident, "check"), [])

    def test_a_goal_without_checks_is_judged_on_its_evidence_alone(self):
        ident = self.goal()
        self.assertEqual(self.get(ident)["checks"], [])
        goals.one_step()
        self.assertEqual(self.get(ident)["state"], "completed")
        self.assertEqual(self.events(ident, "check"), [])

    def test_decide_is_held_to_the_rules_without_a_model(self):
        known = {"E1", "E2"}
        criteria = ["a", "b"]
        done = goals.decide(verdict(evidence=("E1",), met=(1, 2)), criteria, known)
        self.assertEqual((done["verdict"], done["cited"]), ("DONE", ["E1"]))
        lower = goals.decide(verdict("done"), criteria, known)
        self.assertEqual(lower["verdict"], "DONE", "the case of the verdict does not matter")
        self.assertEqual(goals.decide(verdict(met=(1, 2), evidence=("E3",)), criteria, known)["verdict"], "CONTINUE")
        self.assertEqual(goals.decide(verdict(met=(1, 2, 3), evidence=("E1",)), ["a"], known)["verdict"], "DONE")
        self.assertEqual(
            goals.decide(verdict(evidence=("E1",)), [], known)["verdict"],
            "NEEDS_REVIEW",
            "no criterion: nothing to prove",
        )
        wait = goals.decide(json.dumps({"verdict": "WAIT", "reason": "x", "wait_minutes": -4}), criteria, known)
        self.assertEqual(wait["wait_minutes"], 1)
        text = goals.decide(json.dumps({"verdict": "WAIT", "reason": "x", "wait_minutes": "soon"}), criteria, known)
        self.assertEqual(text["wait_minutes"], goals.WAIT_DEFAULT_MIN)
        self.assertEqual(goals.decide("", criteria, known)["verdict"], "NEEDS_REVIEW")
        self.assertEqual(goals.decide(None, criteria, known)["verdict"], "NEEDS_REVIEW")


if __name__ == "__main__":
    unittest.main()
