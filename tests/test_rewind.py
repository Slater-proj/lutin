"""Going back to before a request (roadmap F.4): the conversation and the files together, nothing lost. A real server and the
fake engine, through the helpers of tests/test_undo_turn.py."""

import shutil
import unittest

import test_undo_turn as B  # its turns that write files (imported as a module: its tests do not run here)

U, A, api, call, run, text, FOLDER = B.U, B.A, B.api, B.call, B.run, B.text, B.FOLDER


class Rewind(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(FOLDER, ignore_errors=True)
        FOLDER.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, FOLDER, True)
        self.id = U.new_conversation()
        self.path = "/api/v1/conversations/%s/rewind" % self.id
        (FOLDER / "a.txt").write_bytes(b"one\n")
        U.turn(self.id, {"message": "Hello"}, [[{"content": "Hi."}]])
        run(self.id, call("modifier", chemin="annuler/a.txt", ancien="one", nouveau="two"))
        run(self.id, call("modifier", chemin="annuler/a.txt", ancien="two", nouveau="three"))
        run(self.id, call("ecrire", chemin="annuler/new.txt", contenu="made\n"))

    def messages(self, ident=None):
        return A.conv_read(ident or self.id)["messages"]

    def requests(self):
        return [i for i, message in enumerate(self.messages()) if message["role"] == "user"]

    def test_the_files_and_the_messages_go_back_together(self):
        whole, second = self.messages(), self.requests()[1]
        status, planned = api("GET", f"{self.path}?index={second}")
        self.assertEqual(status, 200)
        self.assertEqual(
            planned["files"],
            [{"path": f"annuler/{name}", "changed_since": False} for name in ("a.txt", "new.txt")],
        )
        self.assertEqual((planned["messages"], planned["lost"]), (len(whole) - second, 0))
        self.assertEqual(text("a.txt"), "three\n", "asking changes nothing")
        status, done = api("POST", self.path, {"index": second})
        self.assertEqual(
            (status, sorted(done["restored"]), done["skipped"]), (200, ["annuler/a.txt", "annuler/new.txt"], [])
        )
        self.assertEqual(text("a.txt"), "one\n", "two requests back, in order")
        self.assertFalse((FOLDER / "new.txt").exists())
        self.assertEqual(self.messages(), whole[:second], "no note: nothing is left to say")
        self.assertEqual(self.messages(done["copy"]), whole, "the conversation as it was is kept")
        self.assertFalse(B.changes(self.id)["undoable"])

    def test_from_the_middle_the_earlier_request_stays(self):
        third = self.requests()[2]
        api("POST", self.path, {"index": third})
        self.assertEqual(text("a.txt"), "two\n")
        self.assertEqual(len(B.changes(self.id)["turns"]), 1, "the earlier request can still be undone")

    def test_a_file_changed_since_is_left_alone_and_the_model_is_told(self):
        (FOLDER / "new.txt").write_bytes(b"mine\n")
        index = self.requests()[3]
        self.assertTrue(api("GET", f"{self.path}?index={index}")[1]["files"][0]["changed_since"])
        done = api("POST", self.path, {"index": index})[1]
        self.assertEqual(done["restored"], [])
        self.assertIn("annuler/new.txt", done["skipped"][0])
        self.assertEqual(text("new.txt"), "mine\n")
        self.assertIn("annuler/new.txt", self.messages()[-1]["content"])

    def test_the_messages_alone(self):
        done = api("POST", self.path, {"index": self.requests()[1], "files": False})[1]
        self.assertEqual((done["restored"], text("a.txt")), ([], "three\n"))
        self.assertIn("annuler/a.txt", self.messages()[-1]["content"], "the model knows that the files moved on")

    def test_the_mark_of_the_turn_never_reaches_the_model(self):
        self.assertTrue(any(message.get("tour") for message in self.messages()))
        U.turn(self.id, {"message": "And now?"}, [[{"content": "Fine."}]])
        self.assertFalse([m for m in U.T.RECUES[-1]["messages"] if "tour" in m])

    def test_a_conversation_of_before_the_mark_uses_the_time(self):
        conv = A.conv_read(self.id)
        for message in conv["messages"]:
            message.pop("tour", None)
        A.conv_write(conv)
        done = api("POST", self.path, {"index": self.requests()[0]})[1]
        self.assertEqual((sorted(done["restored"]), text("a.txt")), (["annuler/a.txt", "annuler/new.txt"], "one\n"))
        self.assertEqual(self.messages(), [])

    def test_what_makes_no_sense_is_refused(self):
        for body in ({}, {"index": 1}, {"index": 99}, {"index": True}, {"index": 0, "files": 1}, {"index": 0, "x": 1}):
            self.assertEqual(api("POST", self.path, body)[0], 400, body)
        self.assertEqual(api("GET", self.path)[0], 400)
        self.assertEqual(api("GET", self.path + "?index=1")[0], 400, "an answer is not a request")
        self.assertEqual(text("a.txt"), "three\n")


if __name__ == "__main__":
    unittest.main()
