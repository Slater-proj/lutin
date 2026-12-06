"""A visible plan, approved before the work (ADR 0032, V2 task L-4), on a real server with the fake engine of
tests/test_engine.py.

With the option « plan first », a request starts with a plan step: the model may read but not write or run commands, it
proposes steps, the person approves them (as they are or edited) or refuses them. Approved, the steps become the task list
and the plan of the progress sheet, and the next turn acts on them; a change of plan by the model is said. Without the
option nothing changes."""

import json
import shutil
import unittest

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import progress_sheet  # noqa: E402

T, A, api = U.T, U.A, U.api
FOLDER = T.PROJET / "plan-step"


def call(tool, **args):
    return T.appel_outil(tool, **args)


def run(conversation, message, *steps):
    """One turn: each item of `steps` is a model answer (a list of calls, or a final text). Approvals are given."""
    scenario = [list(step) if isinstance(step, (list, tuple)) else [{"content": step}] for step in steps]
    status, _, events = U.turn(conversation, {"message": message}, scenario, approve=lambda event: True)
    assert (status, events[-1]["type"]) == (200, "end"), (status, events[-3:])
    return events


def of_type(events, name):
    return [event for event in events if event["type"] == name]


def decide(conversation, **body):
    return api("POST", "/api/v1/conversations/%s/plan" % conversation, body)


class PlanStep(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(FOLDER, ignore_errors=True)
        FOLDER.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, FOLDER, True)
        (FOLDER / "notes.txt").write_text("the notes\n", encoding="utf-8")
        self.conversation = U.new_conversation()
        status, options = api("PATCH", "/api/v1/conversations/%s/options" % self.conversation, {"plan_first": True})
        self.assertEqual((status, options["plan_first"]), (200, True), options)

    def propose(self):
        return run(
            self.conversation,
            "Rewrite the notes",
            [call("lire", chemin="plan-step/notes.txt")],
            [call("ecrire", chemin="plan-step/out.txt", contenu="too early")],
            "Plan:\n1. Read the notes\n2. Write out.txt\n3. Check it",
        )

    def test_the_plan_step_reads_but_does_not_write_and_proposes_steps(self):
        events = self.propose()
        results = {e["name"]: e["text"] for e in of_type(events, "tool_result")}
        self.assertIn("the notes", results["lire"], "reading is allowed")
        self.assertIn("plan", results["ecrire"].lower(), "writing is refused, and the model is told why")
        self.assertFalse((FOLDER / "out.txt").exists())
        self.assertEqual(of_type(events, "approval_request"), [], "nothing to approve: nothing is written")
        self.assertIn("ÉTAPE DE PLAN", json.dumps(T.RECUES[-1], ensure_ascii=False), "the model is told it plans")
        proposals = of_type(events, "plan_proposal")
        self.assertEqual(
            proposals, [{"type": "plan_proposal", "steps": ["Read the notes", "Write out.txt", "Check it"]}]
        )
        status, plan = api("GET", "/api/v1/conversations/%s/plan" % self.conversation)
        structure = plan.pop("structure")
        self.assertEqual(
            (status, plan), (200, {"proposal": ["Read the notes", "Write out.txt", "Check it"], "approved": None})
        )
        self.assertEqual(structure["steps"], [], "the proposal is not yet the plan of the sheet")

    def test_the_steps_can_come_from_the_task_list_tool(self):
        events = run(
            self.conversation,
            "Rewrite the notes",
            [call("taches", liste=[{"texte": "Read", "etat": "a_faire"}, {"texte": "Write", "etat": "a_faire"}])],
            "Here is my plan.",
        )
        self.assertEqual(of_type(events, "plan_proposal")[0]["steps"], ["Read", "Write"])

    def test_an_approved_plan_is_the_task_list_and_the_sheet_and_the_next_turn_acts(self):
        self.propose()
        status, answer = decide(self.conversation, decision="approve", steps=["Read the notes", "Write out.txt"])
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer, {"proposal": None, "approved": ["Read the notes", "Write out.txt"]})
        stored = A.conv_read(self.conversation)
        self.assertEqual(
            [(t["texte"], t["etat"]) for t in stored["taches"]],
            [("Read the notes", "a_faire"), ("Write out.txt", "a_faire")],
            "the edited steps, not the proposed ones",
        )
        self.assertEqual(progress_sheet.read(self.conversation)["plan"], ["Read the notes", "Write out.txt"])
        events = run(
            self.conversation,
            "Go",
            [call("ecrire", chemin="plan-step/out.txt", contenu="done\n")],
            "Written.",
        )
        self.assertEqual((FOLDER / "out.txt").read_text(encoding="utf-8"), "done\n", "the approved plan is carried out")
        self.assertEqual(of_type(events, "plan_proposal"), [], "no new plan step for the approved plan")
        self.assertIn("Plan approuvé", json.dumps(T.RECUES[-1], ensure_ascii=False), "the model is given the plan")
        self.assertEqual(decide(self.conversation, decision="approve")[1]["error"]["code"], "no_plan")

    def test_a_change_of_plan_by_the_model_is_said(self):
        self.propose()
        decide(self.conversation, decision="approve")
        events = run(
            self.conversation,
            "Go",
            [call("taches", liste=["Read the notes", "Write out.txt", "Ask the reviewer"])],
            "Updated.",
        )
        notices = " ".join(e["text"] for e in of_type(events, "notice"))
        self.assertIn("Ask the reviewer", notices, "an added step is named")
        self.assertIn("Check it", notices, "a dropped step is named")

    def test_a_refused_plan_leaves_nothing_behind(self):
        self.propose()
        status, answer = decide(self.conversation, decision="refuse")
        self.assertEqual((status, answer), (200, {"proposal": None, "approved": None}))
        self.assertFalse(A.conv_read(self.conversation).get("taches"))
        self.assertEqual(decide(self.conversation, decision="refuse")[1]["error"]["code"], "no_plan")

    def test_wrong_bodies_are_refused_before_any_effect(self):
        self.propose()
        for body in (
            {},
            {"decision": "maybe"},
            {"decision": "approve", "steps": []},
            {"decision": "approve", "steps": ["ok", 3]},
            {"decision": "approve", "steps": [""]},
            {"decision": "approve", "steps": ["s"] * 13},
            {"decision": "refuse", "steps": ["a"]},
            {"decision": "approve", "other": 1},
        ):
            self.assertEqual(decide(self.conversation, **body)[1]["error"]["code"], "invalid_request", body)
        self.assertIsNotNone(api("GET", "/api/v1/conversations/%s/plan" % self.conversation)[1]["proposal"])
        self.assertEqual(api("GET", "/api/v1/conversations/0123abcd/plan")[0], 404)


class WithoutTheOption(unittest.TestCase):
    def test_a_turn_without_plan_first_acts_at_once(self):
        shutil.rmtree(FOLDER, ignore_errors=True)
        FOLDER.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, FOLDER, True)
        conversation = U.new_conversation()
        self.assertFalse(api("GET", "/api/v1/conversations/%s/options" % conversation)[1]["plan_first"])
        events = run(conversation, "Write it", [call("ecrire", chemin="plan-step/x.txt", contenu="x")], "Done.")
        self.assertTrue((FOLDER / "x.txt").exists())
        self.assertEqual(of_type(events, "plan_proposal"), [])
        self.assertNotIn("ÉTAPE DE PLAN", json.dumps(T.RECUES[-1], ensure_ascii=False))

    def test_the_setting_is_off_by_default(self):
        self.assertIs(A.DEFAULT_SETTINGS["plan_dabord"], False)
        self.assertIs(api("GET", "/api/v1/settings")[1]["plan_first"], False)


if __name__ == "__main__":
    unittest.main()
