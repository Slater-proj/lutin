"""Structured, persistent plans (V2 RUNTIME-006, ADR 0032): the progress sheet holds the goal, constraints, deliverables,
success criteria, budgets and the steps of the plan, and they are checked one by one.

What is fixed here:
- the sheet has the new sections and a plan step carries a state (to do, doing, done, dropped) that survives a restart
  (the file is read again) and a cut of the context (the next request still carries the plan with its marks);
- a step is ticked by the model (`suivi`, mode cocher, by number or by text), by the person (the API), or through the task
  list (`taches`): one home for the plan;
- a plan written again keeps the state of the steps whose text is unchanged (the scribe, the model and the person do);
- the API reads the structure and changes it with the right declared (the body is read and checked).
"""

import json
import unittest

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import progress_sheet  # noqa: E402

T, A, api = U.T, U.A, U.api


def call(tool, **args):
    return T.appel_outil(tool, **args)


def run(conversation, message, *steps):
    scenario = [list(step) if isinstance(step, (list, tuple)) else [{"content": step}] for step in steps]
    status, _, events = U.turn(conversation, {"message": message}, scenario, approve=lambda event: True)
    assert (status, events[-1]["type"]) == (200, "end"), (status, events[-3:])
    return events


def structure(conversation):
    status, plan = api("GET", "/api/v1/conversations/%s/plan" % conversation)
    assert status == 200, plan
    return plan["structure"]


def states(lines):
    return [(x["index"], x["text"], x["state"]) for x in lines]


class StructuredPlan(unittest.TestCase):
    def setUp(self):
        self.conversation = U.new_conversation()
        self.addCleanup(progress_sheet.delete, self.conversation)
        self.url = "/api/v1/conversations/%s/plan/structure" % self.conversation
        self.check = "/api/v1/conversations/%s/plan/check" % self.conversation

    def fill(self):
        status, answer = api(
            "PUT",
            self.url,
            {
                "goal": "Ship the notes converter",
                "constraints": ["no network", "stay in the project folder"],
                "deliverables": ["converter.py", "its tests"],
                "criteria": ["the tests pass", "the README says how to run it"],
                "budgets": ["hours: 2", "turns: 40"],
                "steps": ["Read the notes", "Write converter.py", "Write the tests", "Run the tests"],
            },
        )
        self.assertEqual(status, 200, answer)
        return answer["structure"]

    def test_the_structure_holds_every_part_and_starts_with_nothing_checked(self):
        before = structure(self.conversation)
        self.assertEqual((before["goal"], before["steps"], before["all_checked"]), ("", [], False))
        filled = self.fill()
        self.assertEqual(filled["goal"], "Ship the notes converter")
        self.assertEqual(filled["constraints"], ["no network", "stay in the project folder"])
        self.assertEqual(filled["budgets"], ["hours: 2", "turns: 40"])
        self.assertEqual(
            states(filled["steps"]),
            [
                (1, "Read the notes", "todo"),
                (2, "Write converter.py", "todo"),
                (3, "Write the tests", "todo"),
                (4, "Run the tests", "todo"),
            ],
        )
        self.assertEqual(states(filled["criteria"])[0], (1, "the tests pass", "todo"))
        self.assertEqual(filled["progress"]["steps"], {"done": 0, "total": 4})
        self.assertEqual(structure(self.conversation), filled, "the GET gives what the PUT stored")

    def test_the_plan_with_its_marks_survives_a_restart_and_a_cut_of_the_context(self):
        self.fill()
        api("POST", self.check, {"section": "steps", "item": 1, "state": "done"})
        api("POST", self.check, {"section": "criteria", "item": 1, "state": "done"})
        expected = structure(self.conversation)
        # a restart: nothing is kept in memory, the file of the sheet is read again
        progress_sheet._cache.clear()
        self.assertEqual(structure(self.conversation), expected)
        self.assertEqual(expected["steps"][0]["state"], "done")
        # a cut of the context: the conversation has lost its messages, the plan is still given to the model
        stored = A.conv_read(self.conversation)
        stored["messages"], stored["resume"] = [], "Earlier: the notes were read."
        A.conv_write(stored)
        run(self.conversation, "Where are we?", "We write converter.py next.")
        request = json.dumps(T.RECUES[-1], ensure_ascii=False)
        for text in ("Ship the notes converter", "[x] Read the notes", "Write converter.py", "[x] the tests pass"):
            self.assertIn(text, request)
        self.assertIn("no network", request)
        self.assertIn("hours: 2", request)

    def test_a_step_is_ticked_by_the_model_by_number_or_by_text(self):
        self.fill()
        run(
            self.conversation,
            "Go",
            [call("suivi", section="plan", texte="1", mode="cocher")],
            [call("suivi", section="plan", texte="converter.py", mode="encours")],
            "Reading done, writing started.",
        )
        plan = structure(self.conversation)
        self.assertEqual([x["state"] for x in plan["steps"]], ["done", "doing", "todo", "todo"])
        self.assertEqual(plan["current_step"], "Write converter.py")
        sheet = progress_sheet.read(self.conversation)
        self.assertIn("Read the notes", sheet["fait"], "a step done joins « Fait »")
        results = [m["content"] for m in A.conv_read(self.conversation)["messages"] if m.get("role") == "tool"]
        self.assertEqual(len(results), 2)

    def test_a_tick_that_cannot_be_found_is_an_error_the_model_reads(self):
        self.fill()
        for args in (
            {"section": "plan", "texte": "9", "mode": "cocher"},
            {"section": "plan", "texte": "Write", "mode": "cocher"},  # two steps match: the number is asked
            {"section": "plan", "texte": "nothing like it", "mode": "cocher"},
            {"section": "budgets", "texte": "1", "mode": "cocher"},
        ):
            with self.assertRaises(A.ToolError, msg=args):
                progress_sheet.modify(self.conversation, args["section"], args["texte"], args["mode"])
        self.assertTrue(all(x["state"] == "todo" for x in structure(self.conversation)["steps"]))

    def test_finishing_the_current_step_moves_on_to_the_next_one(self):
        self.fill()
        progress_sheet.modify(self.conversation, "plan", "1", "encours")
        self.assertEqual(structure(self.conversation)["current_step"], "Read the notes")
        progress_sheet.modify(self.conversation, "plan", "1", "cocher")
        self.assertEqual(structure(self.conversation)["current_step"], "Write converter.py")
        progress_sheet.modify(self.conversation, "plan", "2", "abandonner")
        self.assertEqual(
            structure(self.conversation)["current_step"], "Write converter.py", "a step the person did not touch stays"
        )
        progress_sheet.modify(self.conversation, "plan", "2", "decocher")
        plan = structure(self.conversation)
        self.assertEqual(plan["steps"][1]["state"], "todo")

    def test_a_plan_written_again_keeps_the_state_of_the_steps_that_did_not_change(self):
        self.fill()
        progress_sheet.modify(self.conversation, "plan", "2", "cocher")
        progress_sheet.modify(
            self.conversation,
            "plan",
            "Read the notes\nWrite converter.py\nWrite the tests\nRun the tests\nTag the release",
            "remplacer",
        )
        steps = structure(self.conversation)["steps"]
        self.assertEqual([x["state"] for x in steps], ["todo", "done", "todo", "todo", "todo"])
        status, answer = api("PUT", self.url, {"steps": ["Write converter.py", "Something new"]})
        self.assertEqual(status, 200, answer)
        self.assertEqual(
            [(x["text"], x["state"]) for x in answer["structure"]["steps"]],
            [("Write converter.py", "done"), ("Something new", "todo")],
        )
        self.assertEqual(answer["structure"]["goal"], "Ship the notes converter", "a part not named stays")

    def test_the_task_list_of_the_model_ticks_the_same_steps(self):
        self.fill()
        progress_sheet.modify(self.conversation, "plan", "4", "abandonner")
        run(
            self.conversation,
            "Go",
            [
                call(
                    "taches",
                    liste=[
                        {"texte": "Read the notes", "etat": "fait"},
                        {"texte": "Write converter.py", "etat": "en_cours"},
                        {"texte": "A step the plan does not have", "etat": "fait"},
                        {"texte": "Run the tests", "etat": "fait"},
                    ],
                )
            ],
            "Done.",
        )
        plan = structure(self.conversation)
        self.assertEqual([x["state"] for x in plan["steps"]], ["done", "doing", "todo", "dropped"])
        self.assertEqual(len(plan["steps"]), 4, "a task the plan does not have is not added")

    def test_the_person_ticks_criteria_and_deliverables_and_all_checked_follows_what_was_ticked(self):
        plan = self.fill()
        self.assertFalse(plan["all_checked"])
        for section, count in (("steps", 4), ("criteria", 2), ("deliverables", 2)):
            for item in range(1, count + 1):
                status, answer = api("POST", self.check, {"section": section, "item": item, "state": "done"})
                self.assertEqual(status, 200, answer)
        plan = structure(self.conversation)
        self.assertTrue(plan["all_checked"])
        self.assertEqual(plan["progress"]["criteria"], {"done": 2, "total": 2})
        api("POST", self.check, {"section": "criteria", "item": 2, "state": "todo"})
        self.assertFalse(structure(self.conversation)["all_checked"], "a criterion put back to do is not checked")
        api("POST", self.check, {"section": "criteria", "item": 2, "state": "dropped"})
        self.assertTrue(structure(self.conversation)["all_checked"], "a dropped line is not waited for")

    def test_the_api_reads_the_body_and_refuses_what_does_not_fit(self):
        self.fill()
        refused = [
            ("PUT", self.url, {}),
            ("PUT", self.url, {"unknown": ["x"]}),
            ("PUT", self.url, {"steps": "not a list"}),
            ("PUT", self.url, {"steps": [1, 2]}),
            ("PUT", self.url, {"budgets": ["a"] * 7}),
            ("POST", self.check, {"section": "steps", "item": 0, "state": "done"}),
            ("POST", self.check, {"section": "steps", "item": True, "state": "done"}),
            ("POST", self.check, {"section": "steps", "item": 1, "state": "finished"}),
            ("POST", self.check, {"section": "decisions", "item": 1, "state": "done"}),
            ("POST", self.check, {"section": "steps", "item": 1}),
        ]
        for method, path, body in refused:
            status, answer = api(method, path, body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), (path, body))
        status, answer = api("POST", self.check, {"section": "steps", "item": 9, "state": "done"})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), "a line that does not exist")
        status, answer = api("PUT", "/api/v1/conversations/00000000/plan/structure", {"goal": "x"})
        self.assertEqual(status, 404)
        self.assertEqual(structure(self.conversation)["goal"], "Ship the notes converter", "nothing changed")

    def test_a_sheet_written_before_the_marks_reads_as_all_to_do(self):
        progress_sheet.write(self.conversation, {"objectif": ["Old goal"], "plan": ["Step one", "Step two"]})
        progress_sheet._cache.clear()
        plan = structure(self.conversation)
        self.assertEqual([x["state"] for x in plan["steps"]], ["todo", "todo"])
        self.assertEqual((plan["constraints"], plan["criteria"], plan["budgets"]), ([], [], []))
        text = progress_sheet.serialize(self.conversation, progress_sheet.read(self.conversation))
        self.assertNotIn("Contraintes", text, "an empty section is not written")

    def test_a_mission_seeds_an_empty_sheet_once(self):
        self.assertTrue(progress_sheet.seed(self.conversation, {"objectif": ["Goal"], "criteres": ["It works"]}))
        self.assertFalse(
            progress_sheet.seed(self.conversation, {"objectif": ["Other"]}), "a sheet that has content is not touched"
        )
        self.assertEqual(progress_sheet.read(self.conversation)["objectif"], ["Goal"])
        self.assertEqual(structure(self.conversation)["criteria"], [{"index": 1, "text": "It works", "state": "todo"}])


if __name__ == "__main__":
    unittest.main()
