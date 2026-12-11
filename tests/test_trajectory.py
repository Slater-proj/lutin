"""LEARNING-015, the trajectory export for evaluations (ADR 0027, QUALITY-002).

What is fixed here: nothing is exported without the explicit consent (only `True` counts); the file is anonymised (work,
data, home and other paths, user and machine names as words, e-mails, addresses, long numbers, long tokens) and
without secrets, and a last pass refuses the export, writing nothing, when something of this machine's identity or a
secret is still in it; images are not exported; the trajectory has the shape of a recording of the evaluation suite
(`tests/eval/recorder.py`) and two exports of one conversation compare equal there; it is a local file only (the module
imports nothing that reaches a network and no connection is made); the exported files are listed and deleted one by one
or all, and nothing else in their folder is touched. Every identity here is invented, every secret built at run time.
"""

import ast
import json
import socket
import sys
import unittest
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import events, secret_detector, trajectory, traces, turn_secrets  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / "eval"))
import recorder  # noqa: E402

A = P.A
GH = "ghp_" + "Ab3x" * 9  # the shape of a GitHub key, never a real one
AWS = "AKI" + "A" + "QWERTY12ZXCV3456"  # the shape of an AWS key: too short for the token rule


def write_as_before_2_2(conv):
    """Saved as Lutin did before 2.2: since ADR 0037 a secret is masked when the conversation is written, but one saved
    earlier stays in the database until its conversation is written again. The export must still take it out."""
    with mock.patch.object(turn_secrets, "mask", lambda value: value):
        A.conv_write(conv)


WORK = "C:\\Users\\zelda-user\\work\\proj"
WHO = {
    "roots": [
        (WORK, "<WORKDIR>"),
        ("C:\\Users\\zelda-user\\AppData\\Lutin", "<DATA>"),
        ("C:\\Users\\zelda-user", "<HOME>"),
        ("C:\\Temp\\lutin-tmp", "<TEMP>"),
    ],
    "users": ["zelda-user"],
    "machines": ["NEBULA-PC"],
}


def anonymiser(conversation="abcd1234", who=None):
    return trajectory.Anonymiser(WHO if who is None else who, conversation)


class Anonymising(unittest.TestCase):
    def test_the_paths_of_this_machine_keep_their_shape_and_lose_their_owner(self):
        text = anonymiser().text
        self.assertEqual(text(WORK + "\\src\\a.py"), "<WORKDIR>/src/a.py")
        self.assertEqual(text("C:\\Users\\zelda-user\\Documents\\notes.txt"), "<HOME>/Documents/notes.txt")
        self.assertEqual(text("c:\\temp\\lutin-tmp\\out\\r.log"), "<TEMP>/out/r.log", "Windows paths ignore the case")
        self.assertEqual(text("D:\\other\\place\\file.csv"), "<PATH>/file.csv")
        self.assertEqual(text("see /srv/app/data/file.json now"), "see <PATH>/file.json now")
        self.assertEqual(text("\\\\fileserver\\share\\docs\\r.pdf"), "<PATH>/r.pdf")
        self.assertEqual(text("open ~/notes/todo.md"), "open <HOME>/notes/todo.md")
        escaped = json.dumps({"p": WORK + "\\x.py"})
        self.assertEqual(text(escaped), '{"p": "<WORKDIR>/x.py"}', "a path inside a JSON text")

    def test_what_is_not_a_path_stays(self):
        text = anonymiser().text
        for same in (
            "https://example.org/a/b/c.txt",
            "and/or the other",
            "src/lutin/a.py",
            "read /etc",
            "a ratio of 3/4",
        ):
            self.assertEqual(text(same), same)

    def test_names_are_replaced_as_words_only(self):
        text = anonymiser().text
        self.assertEqual(text("ssh to nebula-pc now"), "ssh to <MACHINE> now")
        self.assertEqual(text("NEBULA-PCs and nebula-pcx"), "NEBULA-PCs and nebula-pcx")
        self.assertEqual(text("Zelda-User said hi"), "<USER> said hi")
        self.assertEqual(text("zelda-userland"), "zelda-userland")
        short = anonymiser(who={"roots": [], "users": ["al", "root"], "machines": ["pc"]}).text
        self.assertEqual(short("al is at the root of the pc"), "al is at the root of the pc", "words, not identities")
        self.assertEqual(short("/home/root/x/y.txt"), "<PATH>/y.txt")

    def test_a_common_name_is_hidden_inside_a_path_only(self):
        who = {"roots": [], "users": ["admin"], "machines": []}
        self.assertEqual(
            anonymiser(who=who).text("the admin said C:\\Users\\admin\\x.txt"), "the admin said <PATH>/x.txt"
        )

    def test_emails_addresses_numbers_and_tokens(self):
        text = anonymiser().text
        self.assertEqual(text("write to a.b+c@example.org please"), "write to <EMAIL> please")
        self.assertEqual(text("host 192.168.1.20 is up"), "host <IP> is up")
        self.assertEqual(text("version 1.2.3 on port 8080"), "version 1.2.3 on port 8080")
        self.assertEqual(text("call 0612345678 or 4111 1111 1111 1111"), "call <NUMBER> or <NUMBER>")
        self.assertEqual(text("123456789 but 12345678"), "<NUMBER> but 12345678", "nine digits make a key-like number")
        self.assertEqual(text("on 2026-12-05 at 2026-12-06"), "on 2026-12-05 at 2026-12-06", "a date is a date")
        self.assertEqual(text("2026-12-05T10:30:00 and 2026-12-05 10:30"), "<TIME> and <TIME>")
        self.assertEqual(text("hash 4f9c2b7e8a1d4c6e9b3a5d7f1e2c4b6a8d0e1f3a end"), "hash <TOKEN> end")
        long_word = "supercalifragilisticexpialidocious_word_without_digits"
        self.assertEqual(text(long_word), long_word, "a long word has no digit: it is a word")

    def test_a_secret_is_removed_first(self):
        out = anonymiser().text(f"the key {GH} is {WORK}")
        self.assertNotIn(GH, out)
        self.assertIn("[secret removed", out)
        self.assertIn("<WORKDIR>", out)

    def test_the_conversation_id_goes(self):
        out = anonymiser("abcd1234").text("conversation abcd1234 and its tail cd1234")
        self.assertEqual(out, "conversation <CONV> and its tail <CONV>")

    def test_it_counts_what_it_did_and_never_what_it_found(self):
        work = anonymiser()
        work.text(f"{GH} {WORK}\\a.py a@b.org 192.168.0.1 0612345678 nebula-pc zelda-user")
        self.assertEqual(set(work.counts), {"secrets", "paths", "emails", "addresses", "numbers", "machines", "names"})
        self.assertTrue(all(isinstance(number, int) and number >= 1 for number in work.counts.values()))

    def test_values_are_walked_and_ids_go(self):
        out = anonymiser().value(
            {"id": "call-77", "n": 3, "none": None, "args": {"path": WORK + "\\a.py", "list": [WORK, 4]}, "ok": True}
        )
        self.assertEqual(
            out,
            {
                "id": "<ID>",
                "n": 3,
                "none": None,
                "args": {"path": "<WORKDIR>/a.py", "list": ["<WORKDIR>", 4]},
                "ok": True,
            },
        )

    def test_the_identity_is_read_from_the_system(self):
        who = trajectory.identity()
        self.assertIn(str(Path.home()), [path for path, _ in who["roots"]])
        self.assertIn(socket.gethostname(), who["machines"])
        placeholders = {placeholder for _, placeholder in who["roots"]}
        self.assertEqual(placeholders, {"<WORKDIR>", "<DATA>", "<HOME>", "<TEMP>"})

    def test_what_is_left_is_found_by_kind_only(self):
        self.assertEqual(trajectory.leaks("clean <WORKDIR>/a.py", WHO), [])
        found = trajectory.leaks(f"{WORK}\\a.py on NEBULA-PC by zelda-user", WHO)
        self.assertEqual(found, ["paths", "machines", "names"])
        self.assertEqual(trajectory.leaks(json.dumps({"p": WORK}), WHO), ["paths", "names"], "even JSON-escaped")


class Identity(P.Base):
    def test_the_paired_machines_are_hidden_too(self):
        path = Path(A.DATA) / "machines.json"
        before = path.read_bytes() if path.exists() else None
        path.write_bytes(
            json.dumps([{"id": "m1", "nom": "Garage-Box", "adresse": "http://garage-box.local:8777"}, "junk"]).encode()
        )
        self.addCleanup(lambda: path.write_bytes(before) if before is not None else path.unlink())
        who = trajectory.identity()
        self.assertGreaterEqual(set(who["machines"]), {"Garage-Box", "garage-box.local"})
        self.assertEqual(
            trajectory.Anonymiser(who).text("sync with garage-box.local and Garage-Box"),
            "sync with <MACHINE> and <MACHINE>",
        )


class Exporting(P.Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: [f.unlink() for f in trajectory.folder().glob("*") if f.is_file()])
        trajectory.folder().mkdir(parents=True, exist_ok=True)
        for leftover in trajectory.folder().glob("*"):
            leftover.unlink()
        self.conv = A.conv_new()
        self.conv["messages"] = [
            {"role": "user", "content": f"Fix {WORK}\\src\\a.py, mail me at jane.doe@example.org", "ts": "x"},
            {
                "role": "assistant",
                "content": "",
                "reflexion": "thinking on NEBULA-PC",
                "tool_calls": [
                    {"id": "call-1", "function": {"name": "lire", "arguments": {"chemin": WORK + "\\src\\a.py"}}}
                ],
                "secret_field": GH,
            },
            {"role": "tool", "tool_name": "lire", "content": f"token {GH}; card 4111 1111 1111 1111"},
            {"role": "assistant", "content": "Done; ran on NEBULA-PC as zelda-user."},
            {"role": "user", "content": "Look at this picture", "images": ["QUJD" * 50]},
            {"role": "assistant", "content": "A cat."},
        ]
        write_as_before_2_2(self.conv)

    def export(self, **options):
        options.setdefault("consent", True)
        options.setdefault("who", WHO)
        return trajectory.export(self.conv["id"], **options)

    def read(self, done):
        return json.loads((trajectory.folder() / done["file"]).read_bytes().decode("utf-8"))

    def files(self):
        return sorted(f.name for f in trajectory.folder().glob("*"))

    # consent
    def test_nothing_is_exported_without_the_explicit_consent(self):
        for consent in (False, None, 1, "true", "yes", "True", [True]):
            with self.subTest(consent=consent), self.assertRaises(trajectory.ConsentRequired):
                trajectory.export(self.conv["id"], consent=consent, who=WHO)
        with self.assertRaises(trajectory.ConsentRequired):
            trajectory.export(self.conv["id"], who=WHO)
        self.assertEqual(self.files(), [])

    def test_a_missing_consent_is_checked_before_anything_is_read(self):
        with (
            mock.patch.object(traces, "read", side_effect=AssertionError("read")),
            self.assertRaises(trajectory.ConsentRequired),
        ):
            trajectory.export(self.conv["id"], who=WHO)

    # the file
    def test_the_file_is_anonymised_and_has_no_secret(self):
        done = self.export()
        raw = (trajectory.folder() / done["file"]).read_bytes().decode("utf-8")
        for forbidden in ("zelda-user", "NEBULA-PC", "jane.doe", GH, "4111", "C:\\\\Users", "QUJD"):
            self.assertNotIn(forbidden, raw, forbidden)
        for expected in ("<WORKDIR>/src/a.py", "<EMAIL>", "[secret removed", "<NUMBER>", "<MACHINE>", "<USER>"):
            self.assertIn(expected, raw, expected)
        self.assertFalse(secret_detector.contains(raw))
        self.assertEqual(Path(done["path"]).parent, trajectory.folder())
        self.assertRegex(done["file"], trajectory.NAME.pattern)

    def test_what_is_kept_and_what_is_not(self):
        saved = self.read(self.export())["saved"]
        self.assertEqual([m["role"] for m in saved], ["user", "assistant", "tool", "assistant", "user", "assistant"])
        self.assertEqual(saved[1]["tool_calls"][0]["function"]["name"], "lire")
        self.assertEqual(saved[1]["tool_calls"][0]["function"]["arguments"], {"chemin": "<WORKDIR>/src/a.py"})
        self.assertEqual(saved[1]["tool_calls"][0]["id"], "<ID>")
        self.assertEqual(saved[2]["tool_name"], "lire")
        self.assertEqual(saved[4]["images"], 1, "the pictures are counted, not exported")
        for message in saved:
            self.assertLessEqual(set(message), {"role", "content", "tool_calls", "tool_name", "reflexion", "images"})

    def test_one_line_per_request(self):
        turns = self.read(self.export())["turns"]
        self.assertEqual(len(turns), 2)
        self.assertEqual((turns[0]["tools"], turns[0]["messages"]), (["lire"], 4))
        self.assertIn("Done", turns[0]["answer"])
        self.assertEqual((turns[1]["tools"], turns[1]["answer"]), ([], "A cat."))

    def test_the_events_of_the_turns_are_exported_too_anonymised(self):
        envelope = events.Envelope(
            id="e1",
            type="resultat",
            version=1,
            time="2026-12-05T10:00:00.000",
            conversation=self.conv["id"],
            seq=1,
            payload={"nom": "lire", "texte": f"{GH} in {WORK}\\a.py"},
            task="task-1",
            workspace=WORK,
            correlation="turn-1",
            duration=0.5,
        )
        traces.record(envelope, settings={"traces": "contenu"})
        traces.flush()
        done = self.export()
        (event,) = self.read(done)["events"]
        self.assertEqual(
            (event["type"], event["seq"], event["duration"], event["level"]), ("resultat", 1, 0.5, "content")
        )
        self.assertEqual((event["task"], event["correlation"], event["workspace"]), ("<ID>", "<ID>", "<WORKDIR>"))
        self.assertIn("<WORKDIR>/a.py", event["payload"]["texte"])
        self.assertIn("[secret removed", event["payload"]["texte"])
        self.assertEqual(done["events"], 1)

    def test_what_was_removed_is_counted_never_shown(self):
        done = self.export()
        self.assertGreaterEqual(set(done["removed"]), {"secrets", "paths", "emails", "numbers", "machines", "names"})
        self.assertNotIn("zelda", json.dumps(done["removed"]))

    def test_the_conversation_is_not_changed(self):
        before = json.dumps(A.conv_read(self.conv["id"]), sort_keys=True)
        self.export()
        self.assertEqual(json.dumps(A.conv_read(self.conv["id"]), sort_keys=True), before)

    # the shape of the evaluation suite
    def test_it_has_the_shape_of_a_recording_and_two_exports_compare_equal(self):
        first = self.read(self.export(now=datetime(2026, 12, 5, 10, 0, 0)))
        second = self.read(self.export(now=datetime(2026, 12, 5, 10, 0, 1)))
        self.assertGreaterEqual(set(first), {"format", "task", "requests", "tools", "approvals", "events", "saved"})
        self.assertEqual(first["format"], recorder.FORMAT)
        self.assertEqual((first["requests"], first["tools"], first["approvals"]), ([], {}, []))
        self.assertIsNone(recorder.first_difference(first, second))
        self.assertEqual(self.files().__len__(), 2)

    def test_two_exports_in_one_second_keep_both(self):
        moment = datetime(2026, 12, 5, 10, 0, 0)
        first, second = self.export(now=moment), self.export(now=moment)
        self.assertNotEqual(first["file"], second["file"])
        self.assertEqual(len(self.files()), 2)

    # the guards after the anonymiser
    def test_an_anonymiser_that_lets_the_identity_through_is_caught_and_nothing_is_written(self):
        with (
            mock.patch.object(trajectory.Anonymiser, "text", lambda self, text: text),
            self.assertRaises(trajectory.Refused) as refused,
        ):
            self.export()
        self.assertEqual(refused.exception.code, "leak")
        self.assertNotIn("zelda-user", str(refused.exception), "the message says the kind, never the value")
        self.assertEqual(self.files(), [])

    def test_a_secret_that_passes_is_caught_and_nothing_is_written(self):
        self.conv["messages"] = [{"role": "user", "content": f"my key is {AWS}"}]
        write_as_before_2_2(self.conv)
        with (
            mock.patch.object(secret_detector, "redact", lambda text, *a, **k: text),
            self.assertRaises(trajectory.Refused) as refused,
        ):
            self.export()
        self.assertEqual(refused.exception.code, "secret")
        self.assertEqual(self.files(), [])

    def test_a_conversation_too_big_is_refused(self):
        with mock.patch.object(trajectory, "MAX_BYTES", 50), self.assertRaises(trajectory.Refused) as refused:
            self.export()
        self.assertEqual(refused.exception.code, "too_big")
        self.assertEqual(self.files(), [])

    def test_an_unknown_conversation(self):
        for ident in ("deadbeef", "../x", "", "C:\\x"):
            with self.subTest(ident), self.assertRaises(LookupError):
                trajectory.export(ident, consent=True, who=WHO)
        self.assertEqual(self.files(), [])

    # local only
    def test_the_module_imports_nothing_that_reaches_a_network(self):
        tree = ast.parse(Path(trajectory.__file__).read_bytes().decode("utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(("." * node.level) + (node.module or ""))
                imported.update(("." * node.level) + alias.name for alias in node.names if node.level)
        network = {
            "urllib", "http", "ssl", "smtplib", "ftplib", "xmlrpc", "requests", "asyncio", "socketserver", "imaplib",
            ".outbound", ".web", ".net_guard", ".machines", ".github", ".notifications", ".addons_mail",
        }  # fmt: skip
        self.assertEqual(imported & network, set(), "a network module")

    def test_no_connection_is_made_while_exporting(self):
        with (
            mock.patch.object(socket.socket, "connect", side_effect=AssertionError("connect")),
            mock.patch.object(socket, "create_connection", side_effect=AssertionError("connect")),
            mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("urlopen")),
        ):
            done = self.export()
        self.assertTrue((trajectory.folder() / done["file"]).is_file())


class Deleting(P.Base):
    def setUp(self):
        super().setUp()
        trajectory.folder().mkdir(parents=True, exist_ok=True)
        for leftover in trajectory.folder().glob("*"):
            leftover.unlink()
        self.addCleanup(lambda: [f.unlink() for f in trajectory.folder().glob("*") if f.is_file()])
        conv = A.conv_new()
        conv["messages"] = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "hi"}]
        A.conv_write(conv)
        self.ident = conv["id"]
        self.first = trajectory.export(self.ident, consent=True, who=WHO, now=datetime(2026, 12, 5, 10, 0, 0))
        self.second = trajectory.export(self.ident, consent=True, who=WHO, now=datetime(2026, 12, 5, 10, 0, 5))
        (trajectory.folder() / "notes.txt").write_bytes(b"not an export")

    def test_the_exported_files_are_listed_newest_first_and_only_those(self):
        names = [item["name"] for item in trajectory.listing()]
        self.assertEqual(len(names), 2)
        self.assertEqual({names[0], names[1]}, {self.first["file"], self.second["file"]})
        self.assertTrue(all(item["size"] > 0 and item["created"] for item in trajectory.listing()))

    def test_one_file_is_deleted_and_the_rest_stays(self):
        trajectory.delete(self.first["file"])
        self.assertEqual([item["name"] for item in trajectory.listing()], [self.second["file"]])
        self.assertTrue((trajectory.folder() / "notes.txt").is_file())

    def test_a_name_that_is_not_an_export_never_reaches_the_disk(self):
        for name in (
            "notes.txt",
            "../notes.txt",
            "..\\notes.txt",
            str(trajectory.folder() / "notes.txt"),
            "",
            None,
            "trajectory-x.json",
        ):
            with self.subTest(name), self.assertRaises(LookupError):
                trajectory.delete(name)
        self.assertTrue((trajectory.folder() / "notes.txt").is_file())
        with self.assertRaises(LookupError):
            trajectory.delete(self.first["file"].replace("2026", "2025"))

    def test_deleting_twice(self):
        trajectory.delete(self.first["file"])
        with self.assertRaises(LookupError):
            trajectory.delete(self.first["file"])

    def test_everything_is_deleted_and_only_exports(self):
        self.assertEqual(trajectory.delete_all(), 2)
        self.assertEqual(trajectory.listing(), [])
        self.assertTrue((trajectory.folder() / "notes.txt").is_file())
        self.assertEqual(trajectory.delete_all(), 0)

    def other_conversation(self):
        other = A.conv_new()
        other["messages"] = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "hi"}]
        A.conv_write(other)
        return other["id"], trajectory.export(other["id"], consent=True, who=WHO, now=datetime(2026, 12, 5, 11, 0, 0))

    def test_deleting_a_conversation_deletes_its_exports_and_only_those(self):
        other, kept = self.other_conversation()
        self.addCleanup(lambda: A.conv_delete(other))
        self.assertEqual(
            sorted(trajectory.for_conversation(self.ident)), sorted([self.first["file"], self.second["file"]])
        )
        A.conv_delete(self.ident)
        self.assertEqual([item["name"] for item in trajectory.listing()], [kept["file"]], "the other export stays")
        self.assertTrue((trajectory.folder() / "notes.txt").is_file(), "a file that is not an export stays")

    def test_the_link_is_read_from_the_files_so_it_survives_a_restart(self):
        # Nothing is kept in memory: the exports found are read from the folder, so a new process finds them too.
        self.assertEqual(len(trajectory.for_conversation(self.ident)), 2)
        with mock.patch.object(trajectory, "_unique_path", side_effect=AssertionError("no export is made here")):
            self.assertEqual(trajectory.delete_for_conversation(self.ident), 2)
        self.assertEqual(trajectory.listing(), [])

    def test_an_unknown_conversation_deletes_no_export(self):
        self.assertEqual(trajectory.delete_for_conversation("another-conversation"), 0)
        self.assertEqual(len(trajectory.listing()), 2, "an unknown conversation deletes nothing")
        self.assertEqual(trajectory.delete_for_conversation(""), 0, "an empty identifier matches nothing")
        self.assertEqual(len(trajectory.listing()), 2)

    def test_a_conversation_without_exports_is_deleted_as_before(self):
        conv = A.conv_new()
        A.conv_write(conv)
        A.conv_delete(conv["id"])
        self.assertEqual(len(trajectory.listing()), 2)

    def test_a_folder_that_does_not_exist_is_an_empty_list(self):
        for leftover in trajectory.folder().glob("*"):
            leftover.unlink()
        trajectory.folder().rmdir()
        self.assertEqual((trajectory.listing(), trajectory.delete_all()), ([], 0))


if __name__ == "__main__":
    unittest.main()
