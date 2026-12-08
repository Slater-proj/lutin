"""Actions and observations (V2 EXECUTION-002, scenario S5-4), on a real server with the fake engine of tests/test_engine.py.

Every call that changes something has an action id, the same in its `tool_call` and `tool_result` events and in the
action log (with its idempotency key and its outcome); a read has none. The same write sent twice in a turn (a model
that resends its call after a retry) is done once while the file is still what the first one left; a file changed
since, a refused first call, or a command make the second call a new action.
"""

import json
import shutil
import unittest

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import action_log, actions, tool_table  # noqa: E402

T = U.T
FOLDER = T.PROJET / "actions"


def call(tool, **args):
    return T.appel_outil(tool, **args)


def run(conversation, *rounds, approve=None):
    """One turn: each round is the calls of one answer of the fake engine; then it answers « Done. »."""
    asked = []

    def answer(event):
        asked.append(event)
        return True if approve is None else approve(event)

    status, _, events = U.turn(
        conversation, {"message": "Do it"}, [list(r) for r in rounds] + [[{"content": "Done."}]], approve=answer
    )
    assert (status, events[-1]["type"]) == (200, "end"), (status, events[-3:])
    return events, asked


def of_type(events, kind):
    return [e for e in events if e["type"] == kind]


def logged(conversation):
    return [e for e in reversed(action_log.read_log(2000)) if e.get("conversation") == conversation]


class Actions(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(FOLDER, ignore_errors=True)
        FOLDER.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, FOLDER, True)
        self.conversation = U.new_conversation()

    def test_the_same_write_twice_in_a_turn_is_done_once(self):
        write = call("ecrire", chemin="actions/a.txt", contenu="one\n")
        events, asked = run(self.conversation, [write], [write])
        self.assertEqual(len(asked), 1, "approved once: the second call is not a new write")
        self.assertEqual((FOLDER / "a.txt").read_text(encoding="utf-8"), "one\n")
        calls, results = of_type(events, "tool_call"), of_type(events, "tool_result")
        ids = [c.get("action_id") for c in calls]
        self.assertEqual(len(set(ids)), 2, ids)
        self.assertTrue(all(i and i.startswith("a-") for i in ids), ids)
        self.assertEqual([r.get("action_id") for r in results], ids, "a call and its observation share the id")
        self.assertNotIn("repeat_of", results[0])
        self.assertEqual(results[1]["repeat_of"], ids[0])
        self.assertIn(ids[0], results[1]["text"])
        log = logged(self.conversation)
        self.assertEqual([e["action"] for e in log], ids)
        self.assertEqual(log[0]["cle"], log[1]["cle"], "the same idempotency key")
        self.assertEqual(log[0]["issue"], "ok")
        self.assertIn(ids[0], log[1]["issue"])

    def test_an_edit_resent_is_not_applied_twice(self):
        (FOLDER / "m.txt").write_bytes(b"x = 1\n")
        edit = call("modifier", chemin="actions/m.txt", ancien="x = 1", nouveau="x = 1\ny = 2")
        events, asked = run(self.conversation, [edit], [edit])
        self.assertEqual(len(asked), 1)
        self.assertEqual((FOLDER / "m.txt").read_text(encoding="utf-8"), "x = 1\ny = 2\n", "the line is added once")
        self.assertIn("repeat_of", of_type(events, "tool_result")[1])

    def test_a_file_changed_since_makes_the_same_write_a_new_action(self):
        first = call("ecrire", chemin="actions/a.txt", contenu="one\n")
        other = call("ecrire", chemin="actions/a.txt", contenu="two\n")
        events, asked = run(self.conversation, [first], [other], [first])
        self.assertEqual(len(asked), 3)
        self.assertEqual((FOLDER / "a.txt").read_text(encoding="utf-8"), "one\n")
        self.assertEqual([r for r in of_type(events, "tool_result") if "repeat_of" in r], [])

    def test_a_refused_write_is_asked_again(self):
        (FOLDER / "a.txt").write_bytes(b"before\n")  # the refusal leaves the file as it was: not a sign it was done
        write = call("ecrire", chemin="actions/a.txt", contenu="one\n")
        answers = iter([False, True])
        events, asked = run(self.conversation, [write], [write], approve=lambda event: next(answers))
        self.assertEqual(len(asked), 2)
        self.assertEqual((FOLDER / "a.txt").read_text(encoding="utf-8"), "one\n")
        self.assertEqual([r for r in of_type(events, "tool_result") if "repeat_of" in r], [])

    def test_a_command_run_twice_runs_twice(self):
        command = call("executer", commande="echo hello")
        events, _ = run(self.conversation, [command], [command])
        results = of_type(events, "tool_result")
        self.assertEqual(len(results), 2)
        self.assertEqual([r for r in results if "repeat_of" in r], [])
        self.assertTrue(all(r.get("action_id", "").startswith("a-") for r in results))
        self.assertEqual(len({r["action_id"] for r in results}), 2)

    def test_a_read_is_not_an_action(self):
        (FOLDER / "r.txt").write_bytes(b"read me\n")
        events, _ = run(self.conversation, [call("lire", chemin="actions/r.txt")])
        self.assertNotIn("action_id", of_type(events, "tool_call")[0])
        self.assertNotIn("action_id", of_type(events, "tool_result")[0])

    def test_every_tool_that_changes_something_is_an_action_and_is_logged(self):
        changing = set(tool_table.names(tool_table.FILES, tool_table.COMMAND, tool_table.EXTERNAL))
        self.assertEqual({name for name in tool_table.TABLE if actions.changes(name)}, changing)
        self.assertEqual(set(action_log.LOGGED_TOOLS), changing, "each action reaches the action log")
        self.assertTrue(actions.changes("mcp__server__tool"))
        self.assertFalse(actions.changes("memoriser"), "Lutin's own notes are not an action")

    def test_the_idempotency_key_reads_the_arguments_not_their_order(self):
        key = actions.idempotency_key("ecrire", {"chemin": "a", "contenu": "b"})
        self.assertEqual(key, actions.idempotency_key("ecrire", {"contenu": "b", "chemin": "a"}))
        self.assertNotEqual(key, actions.idempotency_key("ecrire", {"chemin": "a", "contenu": "c"}))
        self.assertNotEqual(key, actions.idempotency_key("modifier", {"chemin": "a", "contenu": "b"}))
        json.dumps(key)


if __name__ == "__main__":
    unittest.main()
