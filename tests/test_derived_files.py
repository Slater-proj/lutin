"""Deleting a conversation and the files it created (V2 RUNTIME, maintainer's decision: « propose to delete the derived files
too »), on a real server with the fake engine of tests/test_engine.py.

What is fixed here:
- the preview (`GET /conversations/{id}/derived-files`) lists the files the conversation created (from the checkpoints of its
  turns, ADR 0030) that still exist; only those still as the conversation left them are `offered`; a file changed since (by hand,
  by another conversation), a path that leaves its folder, a file the conversation only modified, a file that is gone, a file
  another conversation created, a turn undone: none is offered;
- the preview deletes nothing, and the plain deletion (`DELETE /conversations/{id}`) never touches a file;
- `POST /conversations/{id}/delete` with `trash_files` sends the ticked files to Lutin's trash (where they can be restored), and only
  those: a path that is not offered at that moment is skipped and stays, whatever the body said; the conversation is deleted either way;
- the checkpoints older than the undoable turns are still read (a conversation with many turns);
- the body is read and checked; the right is declared in the table (configurator for the deletion with files)."""

import json
import shutil
import unittest

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import api_v1, derived_files, trash  # noqa: E402

T, A, api = U.T, U.A, U.api
FOLDER = T.PROJET / "derives"


def call(tool, **args):
    return T.appel_outil(tool, **args)


def run(conversation, *calls):
    status, _, events = U.turn(
        conversation, {"message": "Do it"}, [list(calls), [{"content": "Done."}]], approve=lambda e: True
    )
    assert (status, events[-1]["type"]) == (200, "end"), (status, events[-3:])


def derived(conversation):
    status, body = api("GET", "/api/v1/conversations/%s/derived-files" % conversation)
    assert status == 200, (status, body)
    return {entry["path"]: entry for entry in body["files"]}


def delete_with(conversation, files):
    return api("POST", "/api/v1/conversations/%s/delete" % conversation, {"trash_files": files})


def exists(conversation):
    return api("GET", "/api/v1/conversations/%s" % conversation)[0] == 200


class DerivedFiles(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(FOLDER, ignore_errors=True)
        FOLDER.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, FOLDER, True)
        self.conversation = U.new_conversation()
        self.trash_before = {item["id"] for item in trash.listing()}

    def trashed(self):
        return [item for item in trash.listing() if item["id"] not in self.trash_before]

    def test_the_files_a_conversation_created_are_listed_and_only_the_unchanged_ones_are_offered(self):
        (FOLDER / "old.txt").write_text("before\n", encoding="utf-8")
        run(
            self.conversation,
            call("ecrire", chemin="derives/new.txt", contenu="hello\n"),
            call("ecrire", chemin="derives/touched.txt", contenu="touched\n"),
            call("ecrire", chemin="derives/gone.txt", contenu="gone\n"),
            call("ecrire", chemin="derives/old.txt", contenu="after\n"),
        )
        (FOLDER / "touched.txt").write_text("edited by hand\n", encoding="utf-8")
        (FOLDER / "gone.txt").unlink()
        listed = derived(self.conversation)
        self.assertEqual(
            sorted(listed),
            ["derives/new.txt", "derives/touched.txt"],
            "created, still there; not old.txt (only changed)",
        )
        self.assertEqual(
            (
                listed["derives/new.txt"]["state"],
                listed["derives/new.txt"]["offered"],
                listed["derives/new.txt"]["size"],
            ),
            ("unchanged", True, 6),
        )
        self.assertEqual(
            (listed["derives/touched.txt"]["state"], listed["derives/touched.txt"]["offered"]), ("changed", False)
        )
        self.assertNotIn("folder", json.dumps(listed), "the page is not given the person's absolute paths")

    def test_a_file_the_conversation_wrote_again_is_compared_with_its_last_version(self):
        run(self.conversation, call("ecrire", chemin="derives/a.txt", contenu="one\n"))
        run(self.conversation, call("ecrire", chemin="derives/a.txt", contenu="two\n"))
        self.assertTrue(derived(self.conversation)["derives/a.txt"]["offered"], "it is as the conversation left it")

    def test_the_preview_deletes_nothing_and_the_plain_deletion_keeps_the_files(self):
        run(self.conversation, call("ecrire", chemin="derives/new.txt", contenu="hello\n"))
        derived(self.conversation)
        self.assertTrue((FOLDER / "new.txt").is_file())
        status, answer = api("DELETE", "/api/v1/conversations/" + self.conversation)
        self.assertEqual((status, answer), (200, {"deleted": True}))
        self.assertTrue(
            (FOLDER / "new.txt").is_file(), "deleting a conversation never touches the person's files by itself"
        )
        self.assertEqual(self.trashed(), [])

    def test_the_ticked_files_go_to_the_trash_and_the_others_stay(self):
        run(
            self.conversation,
            call("ecrire", chemin="derives/a.txt", contenu="a\n"),
            call("ecrire", chemin="derives/b.txt", contenu="b\n"),
        )
        status, answer = delete_with(self.conversation, ["derives/a.txt"])
        self.assertEqual(
            (status, answer["deleted"], answer["trashed"], answer["skipped"]), (200, True, ["derives/a.txt"], [])
        )
        self.assertFalse((FOLDER / "a.txt").exists())
        self.assertEqual((FOLDER / "b.txt").read_text(encoding="utf-8"), "b\n", "what was not ticked is not touched")
        self.assertFalse(exists(self.conversation), "the conversation is gone")
        moved = self.trashed()
        self.assertEqual(len(moved), 1)
        restored = trash.restore(moved[0]["id"])
        self.assertTrue(restored, "the trash can give it back")
        self.assertEqual((FOLDER / "a.txt").read_text(encoding="utf-8"), "a\n")

    def test_nothing_is_trashed_without_the_explicit_list(self):
        run(self.conversation, call("ecrire", chemin="derives/a.txt", contenu="a\n"))
        status, answer = delete_with(self.conversation, [])
        self.assertEqual((status, answer["trashed"], answer["deleted"]), (200, [], True))
        self.assertTrue((FOLDER / "a.txt").is_file())
        self.assertEqual(self.trashed(), [])

    def test_a_path_that_is_not_offered_is_skipped_whatever_the_body_says(self):
        other = U.new_conversation()
        run(self.conversation, call("ecrire", chemin="derives/mine.txt", contenu="mine\n"))
        run(other, call("ecrire", chemin="derives/theirs.txt", contenu="theirs\n"))
        (FOLDER / "mine.txt").write_text("changed since\n", encoding="utf-8")
        (FOLDER / "plain.txt").write_text("not created by a conversation\n", encoding="utf-8")
        status, answer = delete_with(
            self.conversation,
            ["derives/mine.txt", "derives/theirs.txt", "derives/plain.txt", "derives/missing.txt", "../../escape.txt"],
        )
        self.assertEqual(status, 200)
        self.assertEqual(answer["trashed"], [])
        self.assertEqual(
            sorted(item["path"] for item in answer["skipped"]),
            sorted(
                [
                    "../../escape.txt",
                    "derives/missing.txt",
                    "derives/mine.txt",
                    "derives/plain.txt",
                    "derives/theirs.txt",
                ]
            ),
        )
        self.assertEqual({item["reason"] for item in answer["skipped"]}, {"not_offered"})
        for name in ("mine.txt", "theirs.txt", "plain.txt"):
            self.assertTrue((FOLDER / name).is_file(), name)
        self.assertFalse(exists(self.conversation), "the conversation is deleted all the same")
        self.assertTrue(exists(other))
        self.assertEqual(self.trashed(), [])

    def test_a_file_changed_between_the_preview_and_the_deletion_is_not_trashed(self):
        run(self.conversation, call("ecrire", chemin="derives/a.txt", contenu="a\n"))
        self.assertTrue(derived(self.conversation)["derives/a.txt"]["offered"])
        (FOLDER / "a.txt").write_text("changed after the preview\n", encoding="utf-8")
        status, answer = delete_with(self.conversation, ["derives/a.txt"])
        self.assertEqual((status, answer["trashed"]), (200, []))
        self.assertEqual((FOLDER / "a.txt").read_text(encoding="utf-8"), "changed after the preview\n")

    def test_a_turn_that_was_undone_offers_nothing(self):
        run(self.conversation, call("ecrire", chemin="derives/a.txt", contenu="a\n"))
        status, _ = api("POST", "/api/v1/conversations/%s/changes/undo" % self.conversation, {})
        self.assertEqual(status, 200)
        self.assertEqual(derived(self.conversation), {})
        (FOLDER / "a.txt").write_text("written again by the person\n", encoding="utf-8")
        self.assertEqual(derived(self.conversation), {}, "undone, so no longer the conversation's")

    def test_a_modification_that_was_undone_leaves_the_file_as_the_first_turn_wrote_it(self):
        run(self.conversation, call("ecrire", chemin="derives/a.txt", contenu="one\n"))
        run(self.conversation, call("ecrire", chemin="derives/a.txt", contenu="two\n"))
        self.assertEqual(api("POST", "/api/v1/conversations/%s/changes/undo" % self.conversation, {})[0], 200)
        self.assertEqual((FOLDER / "a.txt").read_text(encoding="utf-8"), "one\n")
        self.assertTrue(
            derived(self.conversation)["derives/a.txt"]["offered"], "still the conversation's, as it left it"
        )

    def test_a_path_that_leaves_its_folder_is_listed_never_offered(self):
        outside = T.PROJET.parent / "dehors.txt"
        outside.write_text("outside\n", encoding="utf-8")
        self.addCleanup(outside.unlink)
        run(self.conversation, call("ecrire", chemin="derives/a.txt", contenu="a\n"))
        manifests = [
            m
            for m in (A.DATA / "sauvegardes").glob("*/_tour.json")
            if self.conversation in m.read_text(encoding="utf-8")
        ]
        self.assertEqual(len(manifests), 1)
        data = json.loads(manifests[0].read_text(encoding="utf-8"))
        data["fichiers"]["../dehors.txt"] = {"avant": False, "apres": None}
        manifests[0].write_bytes(json.dumps(data).encode("utf-8"))
        listed = derived(self.conversation)
        self.assertEqual((listed["../dehors.txt"]["state"], listed["../dehors.txt"]["offered"]), ("outside", False))
        _status, answer = delete_with(self.conversation, ["../dehors.txt", "derives/a.txt"])
        self.assertEqual(answer["trashed"], ["derives/a.txt"])
        self.assertEqual([item["path"] for item in answer["skipped"]], ["../dehors.txt"])
        self.assertTrue(outside.is_file(), "a file outside the folder is never touched")

    def test_the_checkpoints_older_than_the_undoable_turns_are_still_read(self):
        before = api("GET", "/api/v1/settings")[1]["undo_turns"]
        self.assertEqual(api("PATCH", "/api/v1/settings/tool-safety", {"undo_turns": 1})[0], 200)
        self.addCleanup(api, "PATCH", "/api/v1/settings/tool-safety", {"undo_turns": before})
        run(self.conversation, call("ecrire", chemin="derives/first.txt", contenu="1\n"))
        run(self.conversation, call("ecrire", chemin="derives/second.txt", contenu="2\n"))
        self.assertEqual(sorted(derived(self.conversation)), ["derives/first.txt", "derives/second.txt"])

    def test_the_body_is_read_and_checked_and_a_running_answer_refuses(self):
        for body in (
            {},
            {"trash_files": "a.txt"},
            {"trash_files": [3]},
            {"trash_files": [""]},
            {"trash_files": [], "x": 1},
        ):
            status, refused = api("POST", "/api/v1/conversations/%s/delete" % self.conversation, body)
            self.assertEqual((status, refused["error"]["code"]), (400, "invalid_request"), body)
        self.assertEqual(api("POST", "/api/v1/conversations/nope/delete", {"trash_files": []})[0], 404)
        self.assertEqual(api("GET", "/api/v1/conversations/nope/derived-files")[0], 404)
        self.assertTrue(exists(self.conversation), "a refused request deletes nothing")
        A.ACTIVE_TURNS[self.conversation] = object()
        self.addCleanup(A.ACTIVE_TURNS.pop, self.conversation, None)
        status, refused = delete_with(self.conversation, [])
        self.assertEqual((status, refused["error"]["code"]), (409, "turn_running"))

    def test_the_deletion_with_files_is_configurator_and_the_preview_session(self):
        rights = {(e["method"], e["path"]): e["right"] for e in api_v1.table()}
        self.assertEqual(rights[("POST", "/api/v1/conversations/{id}/delete")], "configurator")
        self.assertEqual(rights[("GET", "/api/v1/conversations/{id}/derived-files")], "session")
        self.assertEqual(rights[("DELETE", "/api/v1/conversations/{id}")], "session")

    def test_the_module_reads_nothing_it_was_not_given(self):
        self.assertEqual(derived_files.listing("0123abcd"), [])
        self.assertEqual(
            derived_files.trash_files("0123abcd", ["a.txt"]),
            {"trashed": [], "skipped": [{"path": "a.txt", "reason": "not_offered"}]},
        )


if __name__ == "__main__":
    unittest.main()
