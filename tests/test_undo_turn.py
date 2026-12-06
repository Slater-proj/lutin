"""Undo a turn (ADR 0030, V2 task L-3), on a real server with the fake engine of tests/test_engine.py.

Every tool that writes files is undone by a test here (a structural test keeps the list in step with the tool table). A turn
older than the last one can be undone too; a file changed since is left alone unless the person forces that one file; the
commands a turn ran are named as not undone; a file over the size kept for undoing is said before the write is approved
and is not restored; only the last `undo_turns` turns of a conversation stay undoable, and the data purge removes their
backups last."""

import os
import shutil
import time
import unittest

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import tool_table  # noqa: E402

T, A, api = U.T, U.A, U.api
FOLDER = T.PROJET / "annuler"
# The tools whose effect is « files »: each one has an undo test below (test_each_write_tool_*).
UNDONE_HERE = {"ecrire", "modifier", "modifier_plusieurs", "creer_document"}


def call(tool, **args):
    return T.appel_outil(tool, **args)


def run(conversation, *calls, approve=None, details=None):
    """One turn that makes the fake engine run `calls` (approved), then answer. `details` collects the approval texts."""

    def answer(event):
        if details is not None:
            details.append(event.get("detail") or "")
        return True if approve is None else approve(event)

    status, _, events = U.turn(
        conversation, {"message": "Do it"}, [list(calls), [{"content": "Done."}]], approve=answer
    )
    assert (status, events[-1]["type"]) == (200, "end"), (status, events[-3:])
    return events


def changes(conversation, turn=None):
    path = "/api/v1/conversations/%s/changes" % conversation + ("?turn=" + turn if turn else "")
    status, body = api("GET", path)
    assert status == 200, (status, body)
    return body


def undo(conversation, **body):
    return api("POST", "/api/v1/conversations/%s/changes/undo" % conversation, body)


def text(name):
    return (FOLDER / name).read_text(encoding="utf-8")


class UndoTurn(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(FOLDER, ignore_errors=True)
        FOLDER.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, FOLDER, True)
        self.conversation = U.new_conversation()

    def setting(self, **values):
        before = api("GET", "/api/v1/settings")[1]
        status, answer = api("PATCH", "/api/v1/settings/tool-safety", values)
        self.assertEqual(status, 200, answer)
        self.addCleanup(api, "PATCH", "/api/v1/settings/tool-safety", {name: before[name] for name in values})

    # ------------------------------------------------------------------------------------------- one test per write tool
    def test_every_write_tool_has_an_undo_test(self):
        self.assertEqual(
            set(tool_table.names(tool_table.FILES)),
            UNDONE_HERE,
            "a tool that writes files needs its undo test in this file (ADR 0030)",
        )

    def test_each_write_tool_ecrire_creates_then_undo_removes(self):
        run(self.conversation, call("ecrire", chemin="annuler/new.txt", contenu="hello\n"))
        self.assertEqual(text("new.txt"), "hello\n")
        status, answer = undo(self.conversation)
        self.assertEqual((status, answer["restored"], answer["skipped"]), (200, ["annuler/new.txt"], []))
        self.assertFalse((FOLDER / "new.txt").exists(), "a file the turn created is removed")

    def test_each_write_tool_ecrire_replaces_then_undo_puts_back(self):
        (FOLDER / "old.txt").write_bytes(b"before\r\n")
        run(self.conversation, call("ecrire", chemin="annuler/old.txt", contenu="after\n"))
        self.assertEqual(undo(self.conversation)[0], 200)
        self.assertEqual((FOLDER / "old.txt").read_bytes(), b"before\r\n", "byte for byte, line endings included")

    def test_each_write_tool_modifier(self):
        (FOLDER / "m.txt").write_bytes(b"one\ntwo\n")
        run(self.conversation, call("modifier", chemin="annuler/m.txt", ancien="two", nouveau="deux"))
        self.assertEqual(text("m.txt"), "one\ndeux\n")
        self.assertEqual(undo(self.conversation)[0], 200)
        self.assertEqual(text("m.txt"), "one\ntwo\n")

    def test_each_write_tool_modifier_plusieurs(self):
        (FOLDER / "p.txt").write_bytes(b"a\nb\n")
        run(
            self.conversation,
            call(
                "modifier_plusieurs",
                chemin="annuler/p.txt",
                remplacements=[{"ancien": "a", "nouveau": "A"}, {"ancien": "b", "nouveau": "B"}],
            ),
        )
        self.assertEqual(text("p.txt"), "A\nB\n")
        self.assertEqual(undo(self.conversation)[0], 200)
        self.assertEqual(text("p.txt"), "a\nb\n")

    def test_each_write_tool_creer_document(self):
        (FOLDER / "report.docx").write_bytes(b"the old document")
        run(
            self.conversation,
            call("creer_document", chemin="annuler/report.docx", contenu="# Title\n\nText.", titre="T"),
        )
        self.assertNotEqual((FOLDER / "report.docx").read_bytes(), b"the old document")
        run(self.conversation, call("creer_document", chemin="annuler/notes.md", contenu="# Notes\n"))
        latest = changes(self.conversation)
        self.assertEqual([f["path"] for f in latest["files"]], ["annuler/notes.md"], "the last turn is shown")
        older = latest["turns"][1]["id"]
        status, answer = undo(self.conversation, turn=older)
        self.assertEqual((status, answer["restored"]), (200, ["annuler/report.docx"]))
        self.assertEqual((FOLDER / "report.docx").read_bytes(), b"the old document")
        self.assertEqual(undo(self.conversation)[0], 200)
        self.assertFalse((FOLDER / "notes.md").exists())

    # ---------------------------------------------------------------------------------------------------- older turns
    def test_an_older_turn_is_undone_and_the_newer_one_is_kept(self):
        (FOLDER / "a.txt").write_bytes(b"a1\n")
        (FOLDER / "b.txt").write_bytes(b"b1\n")
        run(self.conversation, call("modifier", chemin="annuler/a.txt", ancien="a1", nouveau="a2"))
        run(self.conversation, call("modifier", chemin="annuler/b.txt", ancien="b1", nouveau="b2"))
        latest = changes(self.conversation)
        self.assertEqual(
            sorted(latest), ["commands", "files", "turn", "turns", "undoable"], "the review of a turn, and the list"
        )
        turns = latest["turns"]
        self.assertEqual(len(turns), 2)
        self.assertEqual(latest["turn"], turns[0]["id"], "newest first: the last turn is the one shown")
        self.assertEqual(sorted(turns[0]), ["at", "commands", "files", "id"])
        self.assertEqual((turns[0]["files"], turns[1]["files"]), (1, 1))
        first = turns[1]["id"]
        self.assertEqual([f["path"] for f in changes(self.conversation, first)["files"]], ["annuler/a.txt"])
        self.assertEqual(api("GET", "/api/v1/conversations/%s/changes?turn=nope" % self.conversation)[0], 404)
        status, answer = undo(self.conversation, turn=first)
        self.assertEqual((status, answer["restored"], answer["skipped"]), (200, ["annuler/a.txt"], []))
        self.assertEqual((text("a.txt"), text("b.txt")), ("a1\n", "b2\n"), "only that turn is undone")
        self.assertEqual([t["id"] for t in answer["turns"]], [turns[0]["id"]], "an undone turn leaves the list")
        self.assertEqual(undo(self.conversation, turn=first)[1]["error"]["code"], "nothing_to_undo")
        stored = A.conv_read(self.conversation)
        self.assertEqual(stored["annulable"]["id"], turns[0]["id"], "1.x reads the last undoable turn there")

    def test_a_file_changed_since_is_left_alone_unless_forced(self):
        (FOLDER / "a.txt").write_bytes(b"v1\n")
        run(self.conversation, call("modifier", chemin="annuler/a.txt", ancien="v1", nouveau="v2"))
        run(self.conversation, call("modifier", chemin="annuler/a.txt", ancien="v2", nouveau="v3"))
        first = changes(self.conversation)["turns"][1]["id"]
        review = changes(self.conversation, first)
        self.assertTrue(review["files"][0]["changed_since"], "the newer turn changed it")
        status, answer = undo(self.conversation, turn=first)
        self.assertEqual((status, answer["restored"]), (200, []))
        self.assertIn("annuler/a.txt", answer["skipped"][0])
        self.assertEqual(text("a.txt"), "v3\n", "left alone")
        self.assertEqual(
            undo(self.conversation, turn=first, force=True)[1]["error"]["code"], "invalid_request", "force names a file"
        )
        status, answer = undo(self.conversation, turn=first, path="annuler/a.txt", force=True)
        self.assertEqual((status, answer["restored"]), (200, ["annuler/a.txt"]), answer)
        self.assertEqual(text("a.txt"), "v1\n", "the person chose it: back to before that turn")

    # ------------------------------------------------------------------------------------------------------- commands
    def test_the_commands_of_a_turn_are_named_as_not_undone(self):
        run(
            self.conversation,
            call("executer", commande="echo made> annuler/by-command.txt"),
            call("ecrire", chemin="annuler/w.txt", contenu="w\n"),
        )
        review = changes(self.conversation)
        self.assertEqual(review["commands"], ["echo made> annuler/by-command.txt"])
        self.assertEqual(review["turns"][0]["commands"], ["echo made> annuler/by-command.txt"])
        status, answer = undo(self.conversation)
        self.assertEqual((status, answer["not_undone"]), (200, ["echo made> annuler/by-command.txt"]))
        self.assertFalse((FOLDER / "w.txt").exists())
        self.assertTrue((FOLDER / "by-command.txt").exists(), "what a command did stays: it is said, not undone")
        note = A.conv_read(self.conversation)["messages"][-1]["content"]
        self.assertIn("echo made> annuler/by-command.txt", note, "the model is told the command was not undone")

    # -------------------------------------------------------------------------------------------------------- budgets
    def test_a_file_over_the_size_kept_is_said_before_and_not_restored(self):
        self.setting(undo_file_max_mb=1)
        (FOLDER / "big.txt").write_bytes(b"x" * 1_500_000 + b"\n")
        details = []
        run(self.conversation, call("modifier", chemin="annuler/big.txt", ancien="x\n", nouveau="y\n"), details=details)
        self.assertIn("ne pourra pas être annulé", details[0], "said before the write is approved")
        review = changes(self.conversation)
        self.assertEqual(review["files"][0]["too_big"], True)
        status, answer = undo(self.conversation)
        self.assertEqual((status, answer["restored"]), (200, []))
        self.assertTrue((FOLDER / "big.txt").read_bytes().endswith(b"y\n"), "nothing to put back")
        self.assertFalse(
            any(p.name == "big.txt" for p in (A.DATA / "sauvegardes").rglob("big.txt")), "no copy was kept"
        )

    def test_only_the_last_turns_stay_undoable(self):
        self.setting(undo_turns=2)
        for name in ("1", "2", "3"):
            run(self.conversation, call("ecrire", chemin="annuler/%s.txt" % name, contenu=name))
        turns = changes(self.conversation)["turns"]
        self.assertEqual(len(turns), 2, "the oldest went out")
        status, answer = undo(self.conversation, turn=turns[1]["id"])
        self.assertEqual((status, answer["restored"]), (200, ["annuler/2.txt"]))
        self.assertTrue((FOLDER / "1.txt").exists(), "the turn out of the list is not undoable any more")

    def test_the_settings_are_bounded(self):
        self.setting(undo_turns=500, undo_file_max_mb=0)
        settings = api("GET", "/api/v1/settings")[1]
        self.assertEqual((settings["undo_turns"], settings["undo_file_max_mb"]), (50, 1))


class Purge(unittest.TestCase):
    def test_the_backups_of_undoable_turns_go_last_and_the_last_one_never(self):
        original = A.settings
        A.settings = lambda: dict(original(), plafond_donnees_go=0.001)  # a cap of about 1 MB
        base = A.DATA / "sauvegardes"
        names = ["zz-undo-%d" % i for i in range(1, 10)]
        conversation = A.conv_new()
        try:
            for i, name in enumerate(names, 1):
                (base / name).mkdir(parents=True, exist_ok=True)
                (base / name / "big.bin").write_bytes(b"x" * 300_000)
                os.utime(base / name, (time.time() + 1000 + i, time.time() + 1000 + i))
            conversation["annulables"] = [
                {"id": "zz-undo-1", "fichiers": ["x"], "commandes": []},
                {"id": "zz-undo-2", "fichiers": ["x"], "commandes": []},
            ]
            conversation["annulable"] = {"id": "zz-undo-2", "fichiers": ["x"]}
            A.conv_write(conversation)
            A.purge_data()
            self.assertFalse((base / "zz-undo-3").exists(), "an unprotected backup goes first")
            self.assertFalse((base / "zz-undo-1").exists(), "an older undoable turn goes when the cap still asks")
            self.assertTrue((base / "zz-undo-2").exists(), "the last undoable turn of a conversation is kept")
            for kept in names[4:]:
                self.assertTrue((base / kept).exists(), "the 5 most recent are always kept")
        finally:
            A.settings = original
            A.conv_delete(conversation["id"])
            for name in names:
                shutil.rmtree(base / name, ignore_errors=True)
            A.SIZE_CACHE.clear()


if __name__ == "__main__":
    unittest.main()
