"""An answer that goes on, is corrected, or has other versions (`lutin.agent.continuation`, `lutin.answer_versions`). What must hold: the rest is added to
the same answer without repeating it, nothing written is lost when it is stopped again, asking again keeps the former answer one click away, and the model
only receives what is on screen.

Hermetic: the fake engine, the temporary folders and the server of tests/test_engine.py."""

import json
import unittest

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import answer_versions, images
from lutin.agent import continuation

A = T.A


class Joined(unittest.TestCase):
    def test_the_rest_follows_without_a_repeat(self):
        for before, after, in_words, whole in (
            ("The sea is", " blue.", False, "The sea is blue."),
            ("The s", "ea is blue.", False, "The sea is blue."),
            ("The sea ", " is blue.", False, "The sea is blue."),
            ("The sea is", "blue.", True, "The sea is blue."),
            ("The sea is very", "The sea is very blue.", True, "The sea is very blue."),
            ("One. The sea is very", "The sea is very blue.", True, "One. The sea is very blue."),
            ("- one\n", "- two", True, "- one\n- two"),
            ("It is", ", I think, blue.", True, "It is, I think, blue."),
        ):
            self.assertEqual(continuation.joined(before, after, in_words), whole)


class GoingOn(unittest.TestCase):
    def setUp(self):
        T.RECUES.clear()
        self.id = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        self.addCleanup(A.conv_delete, self.id)

    def messages(self):
        return T.appel("GET", "/conversations/" + self.id)["messages"]

    def cut(self, text="The sea is very"):
        T.chat("Tell me", self.id, reponses=[[{"content": text}]])
        conv = A.conv_read(self.id)
        conv["messages"][-1]["unfinished"] = "stopped"
        A.conv_write(conv)
        T.RECUES.clear()

    def go_on(self, *pieces):
        T.SCENARIO[:] = [list(pieces)]
        with T.urllib.request.urlopen(
            T.urllib.request.Request(
                T.BASE + "/api/v1/conversations/%s/turns" % self.id,
                data=b'{"continue": true}',
                headers={"Content-Type": "application/json", "X-Token": A.TOKEN},
            ),
            timeout=60,
        ) as stream:
            return [json.loads(line) for line in stream if line.strip()]

    def test_the_rest_is_added_to_the_same_answer(self):
        self.cut()
        self.go_on({"content": " blue"}, {"content": " today."})
        kept = self.messages()
        self.assertEqual([m["role"] for m in kept], ["user", "assistant"])
        self.assertEqual(kept[1]["content"], "The sea is very blue today.")
        self.assertNotIn("unfinished", kept[1])
        asked = next(body for body in T.RECUES if body.get("stream"))
        self.assertEqual(
            (asked["messages"][-1]["role"], asked["messages"][-1]["content"]), ("assistant", "The sea is very")
        )
        self.assertFalse(asked.get("tools"), "an answer goes on, it does not start to act")
        self.assertIs(asked["think"], False)

    def test_an_answer_at_its_longest_says_so_and_goes_on(self):
        T.chat("Tell me", self.id, reponses=[[{"content": "The sea"}, {"done_reason": "length"}]])
        self.assertEqual(self.messages()[-1].get("unfinished"), "length")
        self.go_on({"content": " is"}, {"done_reason": "length"})
        self.assertEqual((self.messages()[-1]["content"], self.messages()[-1]["unfinished"]), ("The sea is", "length"))
        self.go_on({"content": " blue."})
        self.assertEqual(self.messages()[-1]["content"], "The sea is blue.")
        self.assertNotIn("unfinished", self.messages()[-1])

    def test_nothing_to_go_on_with_is_refused(self):
        path = "/conversations/%s/turns" % self.id
        self.assertTrue(T.appel("POST", path, {"continue": True}, attendu=400)["message"])
        self.cut()
        for body in ({"continue": "yes"}, {"continue": True, "replace_from": 0}, {"continue": False}, {}):
            self.assertTrue(T.appel("POST", path, body, attendu=400)["message"], body)
        self.assertEqual(self.messages()[-1]["content"], "The sea is very")

    def test_an_answer_is_corrected_and_the_model_reads_the_correction(self):
        self.cut()
        done = T.appel("PATCH", "/conversations/%s/messages/1" % self.id, {"content": "The sea is green."})
        self.assertEqual((done["messages"][1]["content"], done["messages"][1]["edited"]), ("The sea is green.", True))
        T.chat("And now?", self.id, reponses=[[{"content": "Still green."}]])
        asked = next(body for body in T.RECUES if body.get("stream"))
        self.assertIn("The sea is green.", json.dumps(asked["messages"]))
        self.assertNotIn("edited", json.dumps(asked["messages"]))
        for index, text in ((0, "x"), (9, "x"), (1, "  "), (1, 3)):
            T.appel("PATCH", "/conversations/%s/messages/%d" % (self.id, index), {"content": text}, attendu=400)


class Versions(unittest.TestCase):
    setUp = GoingOn.setUp
    messages = GoingOn.messages

    def ask(self, text, answer, **more):
        T.chat(text, self.id, reponses=[[{"content": answer}]], **more)

    def said(self):
        return [m["content"] for m in self.messages()]

    def show(self, index, at, status=200):
        return T.appel("PUT", "/conversations/%s/messages/%d/version" % (self.id, index), {"at": at}, attendu=status)

    def test_asking_again_keeps_the_former_answers_and_what_followed(self):
        self.ask("One", "First")
        self.ask("Two", "Second")
        self.ask("One", "First again", remplacer_depuis=0)
        self.assertEqual(self.said(), ["One", "First again"])
        self.assertEqual({k: self.messages()[0]["versions"][k] for k in ("at", "count")}, {"at": 1, "count": 2})
        self.ask("One, better said", "Third", remplacer_depuis=0)
        self.assertEqual(self.messages()[0]["versions"]["count"], 3)
        self.assertEqual([m["content"] for m in self.show(0, 0)["messages"]], ["One", "First", "Two", "Second"])
        self.assertEqual(self.messages()[0]["versions"]["at"], 0)
        self.show(0, 1)
        self.assertEqual(self.said(), ["One", "First again"])
        self.show(0, 2)
        self.assertEqual(self.said(), ["One, better said", "Third"])
        self.show(0, 3, status=400)
        self.show(1, 0, status=400)
        T.RECUES.clear()
        self.ask("Three", "Fourth")
        asked = json.dumps(next(body for body in T.RECUES if body.get("stream"))["messages"])
        self.assertNotIn("First again", asked, "the model receives what is on screen")
        self.assertFalse(any("versions" in message for message in json.loads(asked)))

    def test_versions_inside_a_version_come_back_with_it(self):
        self.ask("One", "First")
        self.ask("Two", "Second")
        self.ask("Two", "Second again", remplacer_depuis=2)
        self.ask("One", "Another start", remplacer_depuis=0)
        self.show(0, 0)
        self.assertEqual(self.said(), ["One", "First", "Two", "Second again"])
        self.assertEqual(self.messages()[2]["versions"]["count"], 2)
        self.show(2, 0)
        self.assertEqual(self.said(), ["One", "First", "Two", "Second"])

    def test_the_oldest_leave_first_and_nothing_is_left_behind(self):
        self.ask("One", "Answer 0")
        self.ask("Inside", "a")
        self.ask("Inside", "b", remplacer_depuis=2)
        for number in range(1, answer_versions.MOST + 2):
            conv = A.conv_read(self.id)
            conv["messages"][:] = [
                {"role": "user", "content": "One", "versions": answer_versions.set_aside(conv, 0)},
                {"role": "assistant", "content": "Answer %d" % number},
            ]
            A.conv_write(conv)
        self.assertEqual(self.messages()[0]["versions"]["count"], answer_versions.MOST)
        self.assertEqual(len(A.conv_read(self.id)["asides"]), 1, "the versions inside a version that left are gone too")

    def test_what_a_version_names_is_still_in_use(self):
        conv = A.conv_read(self.id)
        conv["messages"] = [
            {"role": "user", "content": "See", "images": ["kept.png"]},
            {"role": "assistant", "content": "A cat"},
        ]
        conv["messages"] = [{"role": "user", "content": "See", "versions": answer_versions.set_aside(conv, 0)}]
        A.conv_write(conv)
        self.assertIn("kept.png", images.referenced())

    def test_a_branch_starts_with_what_is_on_screen(self):
        self.ask("One", "First")
        self.ask("One", "Second", remplacer_depuis=0)
        made = T.appel("POST", "/conversations/%s/fork" % self.id, {}, attendu=201)["id"]
        self.addCleanup(A.conv_delete, made)
        self.assertNotIn("versions", T.appel("GET", "/conversations/" + made)["messages"][0])


if __name__ == "__main__":
    unittest.main()
