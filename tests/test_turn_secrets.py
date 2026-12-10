"""A secret seen in a turn is used, never stored, and reported (ADR 0037, 2.2 step 1b), on a real server with the fake
engine of tests/test_engine.py.

The person asks « use the key in `.secret` »: the model reads the file and sees the key, the command it runs gets it, the
page shows a line that says a secret was seen and not saved, and the model is told not to copy it. After the turn, no
file of the data folder (the database and its index, the archives, the sheets, the traces, the logs) nor the copy of the
conversation in the work folder holds the key, even where the model copied the bare value; the next turn sees
`[clé masquée : …]`. A key typed by the person is treated the same way.

Every fake secret is built at run time from pieces, so that the repository's secret scan (gitleaks) never reads one.
"""

import json
import random
import shutil
import string
import unittest
from pathlib import Path

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import archive, progress_sheet, secret_detector, storage, store, turn_secrets  # noqa: E402
from lutin.agent import loop  # noqa: E402

T, A, api = U.T, U.A, U.api
FOLDER = T.PROJET / "tool-secrets"
DATA = T.TEMP / "donnees"
_RANDOM = random.Random(20261210)


def chars(n, alphabet=string.ascii_letters + string.digits):
    return "".join(_RANDOM.choice(alphabet) for _ in range(n))


def new_value():
    """A value the detector calls secret behind `API_KEY=`, and that no other text of the tests holds."""
    return "Zq" + chars(10, string.ascii_lowercase) + chars(10, string.digits) + "Xw"


def openai_key():
    return "s" + "k-" + "proj-" + chars(40)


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


def files_holding(needle, *folders):
    """The files under `folders` whose bytes hold `needle`, case ignored (the full-text index keeps words in lower
    case)."""
    wanted = needle.lower().encode("utf-8")
    found = []
    for folder in folders:
        for path in Path(folder).rglob("*"):
            try:
                if path.is_file() and wanted in path.read_bytes().lower():
                    found.append(str(path))
            except OSError:
                continue
    return found


def requests_after(start):
    return json.dumps(T.RECUES[start:], ensure_ascii=False)


class Base(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(FOLDER, ignore_errors=True)
        FOLDER.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, FOLDER, True)
        self.value, self.key = new_value(), openai_key()
        (FOLDER / ".secret").write_text(
            "API_KEY=" + self.value + "\nOPENAI=" + self.key + "\nHOST=db.example.org\n", encoding="utf-8"
        )
        T.regler({"copie_conversations": True, "traces": "contenu"})
        self.addCleanup(T.regler, {"copie_conversations": False, "traces": "metadonnees"})
        self.conversation = U.new_conversation()
        self.copies = T.PROJET / storage.COPIES_FOLDER

    def assertNowhere(self, *needles):
        """No file of the data folder, nor the copy of the conversations in the work folder, holds a needle."""
        store.close()  # the write-ahead log folded into the database: both are read anyway
        for needle in needles:
            self.assertEqual(files_holding(needle, DATA, self.copies), [], needle)


class ReadByATool(Base):
    def turn_that_uses_the_key(self):
        self.start = len(T.RECUES)
        return run(
            self.conversation,
            "Utilise la clé de .secret pour te connecter",
            [call("lire", chemin="tool-secrets/.secret")],
            [call("executer", commande="echo " + self.value)],
            "Connecté avec la clé " + self.value + ".",
        )

    def test_the_turn_uses_the_secret(self):
        events = self.turn_that_uses_the_key()
        self.assertIn(self.value, requests_after(self.start + 1), "the model sees the real value after reading it")
        results = {e["name"]: e["text"] for e in of_type(events, "tool_result")}
        self.assertIn(self.value, results["executer"], "the command it ran got the real value")

    def test_a_secret_read_in_a_turn_reaches_no_file_of_the_data_folder(self):
        self.turn_that_uses_the_key()
        self.assertTrue(list(self.copies.glob("*-%s.md" % self.conversation)), "the copy was written")
        self.assertNowhere(self.value, self.key)

    def test_the_saved_conversation_keeps_a_mark_where_the_secret_was(self):
        self.turn_that_uses_the_key()
        saved = A.conv_read(self.conversation)
        text = json.dumps(saved, ensure_ascii=False)
        self.assertNotIn(self.value, text)
        self.assertNotIn(self.key, text)
        read = next(m for m in saved["messages"] if m.get("tool_name") == "lire")
        self.assertIn("API_KEY=[clé masquée : valeur secrète]", read["content"])
        self.assertIn("OPENAI=[clé masquée : clé OpenAI]", read["content"])
        self.assertIn("HOST=db.example.org", read["content"], "the rest of the file is kept")
        answer = saved["messages"][-1]
        self.assertEqual(answer["content"], "Connecté avec la clé [clé masquée : valeur secrète].")
        command = next(m for m in saved["messages"] if m.get("tool_calls") and "executer" in json.dumps(m))
        self.assertIn("[clé masquée : valeur secrète]", json.dumps(command, ensure_ascii=False))
        self.assertEqual(secret_detector.held(self.conversation), {}, "the turn released what it held")

    def test_the_person_is_told(self):
        events = self.turn_that_uses_the_key()
        notices = [e["text"] for e in of_type(events, "notice") if "🔑" in e["text"]]
        self.assertTrue(notices, [e["text"] for e in of_type(events, "notice")])
        first = notices[0]
        for part in ("lire", ".secret", "valeur secrète", "clé OpenAI", "jamais enregistré"):
            self.assertIn(part, first)
        self.assertNotIn(self.value, first)
        saved = A.conv_read(self.conversation)
        read = next(m for m in saved["messages"] if m.get("tool_name") == "lire")
        self.assertEqual(read[turn_secrets.FIELD], first, "the line comes back when the conversation is reopened")
        plain = [m for m in saved["messages"] if m.get("role") == "user"]
        self.assertNotIn(turn_secrets.FIELD, plain[0], "the person's message held no secret")

    def test_the_model_is_told_not_to_copy_it(self):
        self.turn_that_uses_the_key()
        sent = T.RECUES[self.start + 1]["messages"]
        read = next(m for m in sent if m.get("role") == "tool" and self.value in (m.get("content") or ""))
        self.assertIn(turn_secrets.instruction(), read["content"])
        self.assertFalse(
            any(turn_secrets.FIELD in m for m in sent), "the line for the person is not sent to the engine"
        )
        saved = A.conv_read(self.conversation)
        self.assertNotIn(turn_secrets.instruction(), json.dumps(saved, ensure_ascii=False), "never in the saved text")

    def test_the_next_turn_sees_the_mark(self):
        self.turn_that_uses_the_key()
        start = len(T.RECUES)
        run(self.conversation, "Et maintenant ?", "Rien de plus.")
        sent = requests_after(start)
        self.assertNotIn(self.value, sent)
        self.assertIn("[clé masquée : valeur secrète]", sent)
        self.assertNotIn(turn_secrets.instruction(), sent, "the instruction holds for the turn that saw the secret")


class TypedByThePerson(Base):
    def test_a_key_in_the_message_is_used_reported_and_not_saved(self):
        start = len(T.RECUES)
        events = run(self.conversation, "Voici ma clé " + self.key + " : connecte-toi", "D'accord.")
        sent = T.RECUES[start]["messages"]
        last = [m for m in sent if m.get("role") == "user"][-1]
        self.assertIn(self.key, last["content"], "the model sees the key in this turn")
        self.assertIn(turn_secrets.instruction(), last["content"])
        notices = [e["text"] for e in of_type(events, "notice") if "🔑" in e["text"]]
        self.assertEqual(len(notices), 1, notices)
        self.assertIn("ton message", notices[0])
        saved = A.conv_read(self.conversation)
        self.assertEqual(saved["messages"][0]["content"], "Voici ma clé [clé masquée : clé OpenAI] : connecte-toi")
        self.assertEqual(saved["messages"][0][turn_secrets.FIELD], notices[0])
        self.assertNotIn(self.key, saved["titre"])
        self.assertNowhere(self.key)


class Attached(Base):
    def test_a_key_in_an_attached_file_is_used_reported_and_a_bare_copy_not_saved(self):
        attachment = U.upload(
            "/api/v1/attachments", ("Notes\nOPENAI=" + self.key + "\n").encode("utf-8"), {"X-Name": "acces.txt"}
        )
        start = len(T.RECUES)
        scenario = [[{"content": "La clé est " + self.key + "."}]]
        status, _, events = U.turn(
            self.conversation,
            {"message": "Que dit le fichier ?", "attachments": [{"id": attachment["id"], "name": "acces.txt"}]},
            scenario,
        )
        self.assertEqual((status, events[-1]["type"]), (200, "end"))
        sent = T.RECUES[start]["messages"]
        last = [m for m in sent if m.get("role") == "user"][-1]
        self.assertIn(self.key, last["content"], "the model reads the attached file in this turn")
        self.assertIn(turn_secrets.instruction(), last["content"])
        notices = [e["text"] for e in of_type(events, "notice") if "🔑" in e["text"]]
        self.assertEqual(len(notices), 1, notices)
        self.assertIn("acces.txt", notices[0])
        self.assertIn("clé OpenAI", notices[0])
        saved = A.conv_read(self.conversation)
        self.assertEqual(saved["messages"][0][turn_secrets.FIELD], notices[0])
        self.assertEqual(saved["messages"][-1]["content"], "La clé est [clé masquée : clé OpenAI].")
        store.close()
        holding = [path for path in files_holding(self.key, DATA, self.copies) if Path(path).parent.name != "pieces"]
        self.assertEqual(holding, [], "only the attached file itself, the person's own, holds the key")


class WithoutSecret(Base):
    def test_a_turn_without_a_secret_has_no_notice_and_no_instruction(self):
        start = len(T.RECUES)
        events = run(
            self.conversation, "Lis les notes", [call("lire", chemin="docs/univers.md")], "Marly est une ville."
        )
        self.assertEqual([e for e in of_type(events, "notice") if "🔑" in e["text"]], [])
        self.assertNotIn(turn_secrets.instruction(), requests_after(start))
        saved = A.conv_read(self.conversation)
        self.assertFalse(any(turn_secrets.FIELD in m for m in saved["messages"]))


class Detector(unittest.TestCase):
    def setUp(self):
        self.addCleanup(secret_detector.release, "c1")
        self.addCleanup(secret_detector.release, "c2")

    def test_a_held_value_is_found_bare_until_released(self):
        value = new_value()
        before = secret_detector.held_total()
        found = secret_detector.hold("c1", "API_KEY=" + value)
        self.assertEqual([f.kind for f in found], ["secret value"])
        self.assertEqual(secret_detector.held_total(), before + 1)
        self.assertEqual(
            secret_detector.redact("the key is " + value + "."), "the key is [secret removed: secret value]."
        )
        self.assertTrue(secret_detector.contains(value))
        secret_detector.release("c1")
        self.assertFalse(secret_detector.contains(value))
        self.assertEqual(secret_detector.held_total(), before + 1, "a count of every value ever held")

    def test_each_owner_releases_its_own(self):
        first, second = new_value(), new_value()
        secret_detector.hold("c1", "token=" + first)
        secret_detector.hold("c2", "token=" + second)
        secret_detector.release("c1")
        self.assertFalse(secret_detector.contains(first))
        self.assertTrue(secret_detector.contains(second))

    def test_a_short_value_is_not_held(self):
        secret_detector.hold("c1", "postgres://user:pw@db.example.org/base")
        self.assertEqual(secret_detector.held("c1"), {}, "« pw » bare would mask every « pw » of the text")
        self.assertFalse(secret_detector.contains("pw"))

    def test_plain_text_holds_nothing(self):
        before = secret_detector.held_total()
        self.assertEqual(secret_detector.hold("c1", "Marly est une ville."), [])
        self.assertEqual(secret_detector.held_total(), before)


class Mask(unittest.TestCase):
    def test_every_string_is_masked_and_a_bare_copy_with_it(self):
        value, key = new_value(), openai_key()
        conv = {
            "id": "abcd1234",
            "titre": "Clé " + key,
            "resume": "La clé vaut " + value,
            "messages": [
                {"role": "user", "content": "Lis .secret"},
                {"role": "tool", "tool_name": "lire", "content": "API_KEY=" + value},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "executer", "arguments": {"commande": "echo " + value}}}],
                },
                {"role": "assistant", "content": "C'est " + value + ".", "thinking": "la clé " + value},
            ],
        }
        original = json.dumps(conv)
        masked = turn_secrets.mask(conv)
        self.assertEqual(json.dumps(conv), original, "the conversation in memory keeps the real value")
        text = json.dumps(masked, ensure_ascii=False)
        self.assertNotIn(value, text)
        self.assertNotIn(key, text)
        self.assertEqual(masked["messages"][3]["content"], "C'est [clé masquée : valeur secrète].")
        self.assertEqual(masked["messages"][0], conv["messages"][0])
        self.assertEqual(masked["id"], "abcd1234")
        self.assertEqual(turn_secrets.mask(masked), masked, "masking twice changes nothing")

    def test_a_text_and_a_list_are_masked_too(self):
        value = new_value()
        self.assertEqual(turn_secrets.mask("password: " + value), "password: [clé masquée : valeur secrète]")
        self.assertEqual(turn_secrets.mask(["x", 3, None]), ["x", 3, None])

    def test_every_kind_of_the_detector_has_a_label(self):
        kinds = [kind for kind, _ in secret_detector._KEYS]
        kinds += ["password in an address", "password", "authorization header", "secret value"]
        for kind in kinds:
            self.assertNotEqual(turn_secrets.label(kind), kind, kind)
        self.assertEqual(turn_secrets.label("an unknown kind"), "donnée secrète", "a kind added later still reads")

    def test_note_holds_the_values_and_says_where(self):
        value = new_value()
        self.addCleanup(secret_detector.release, "c3")
        self.assertEqual(turn_secrets.note("c3", "rien de secret", "lire · a.txt"), "")
        line = turn_secrets.note("c3", "API_KEY=" + value, "lire · .env")
        self.assertIn("lire · .env", line)
        self.assertIn("valeur secrète", line)
        self.assertIn(value, secret_detector.held("c3"))
        self.assertEqual(turn_secrets.source_of("lire", {"chemin": ".env"}), "lire · .env")
        self.assertNotIn(value, turn_secrets.source_of("executer", {"commande": "curl -H 'token: " + value + "'"}))
        self.assertNotIn(value, turn_secrets.source_of("executer", {"commande": "API_KEY=" + value + " run"}))


class Writers(unittest.TestCase):
    """Each place that writes the text of a conversation masks it, the secret held or not."""

    def setUp(self):
        self.value = new_value()
        self.ident = U.new_conversation()

    def test_the_store(self):
        conv = A.conv_read(self.ident)
        conv["messages"] = [{"role": "tool", "tool_name": "lire", "content": "API_KEY=" + self.value}]
        A.conv_write(conv)
        self.assertIn(self.value, conv["messages"][0]["content"], "the turn keeps the value in memory")
        self.assertNotIn(self.value, json.dumps(store.read(self.ident)))
        self.assertEqual(store.search(self.value.lower()), [], "nor in the full-text index")

    def test_the_copy_in_the_work_folder(self):
        conv = dict(A.conv_read(self.ident), messages=[{"role": "assistant", "content": "token = " + self.value}])
        T.regler({"copie_conversations": True})
        self.addCleanup(T.regler, {"copie_conversations": False})
        path = storage.copy_to_work_folder(conv)
        self.assertIsNotNone(path)
        self.assertNotIn(self.value, path.read_text(encoding="utf-8"))

    def test_the_archive_of_a_summarised_start(self):
        archive.add(
            self.ident,
            [
                {"role": "tool", "content": "API_KEY=" + self.value},
                {"role": "assistant", "content": "La clé est " + self.value},
            ],
        )
        archive.add_result(self.ident, "executer", "secret: " + self.value)
        self.assertNotIn(self.value, archive.path_of(self.ident).read_text(encoding="utf-8"))

    def test_the_progress_sheet(self):
        secret_detector.hold(self.ident, "API_KEY=" + self.value)
        self.addCleanup(secret_detector.release, self.ident)
        progress_sheet.write(self.ident, {"objectif": ["Se connecter avec " + self.value]})
        self.addCleanup(progress_sheet.delete, self.ident)
        self.assertNotIn(self.value, progress_sheet.path(self.ident).read_text(encoding="utf-8"))

    def test_the_instruction_goes_only_to_this_turns_messages(self):
        history = [
            {"role": "user", "content": "avant", turn_secrets.FIELD: "x"},
            {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "maintenant", turn_secrets.FIELD: "x"},
            {"role": "tool", "content": "résultat", turn_secrets.FIELD: "x"},
            {"role": "tool", "content": "autre"},
        ]
        told = loop.with_secret_instruction(history, 2)
        self.assertEqual(
            [m["content"].endswith(turn_secrets.instruction() + "]") for m in told], [False, False, True, True, False]
        )
        self.assertEqual(history[2]["content"], "maintenant", "the history itself is not changed")


if __name__ == "__main__":
    unittest.main()
