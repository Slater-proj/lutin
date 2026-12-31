"""How ONE conversation answers (`lutin.answer_style`): its instruction, its model, how long it thinks and how it picks its words, and the styles kept
under a name. What must hold: the other conversations and the settings do not change, a style gives no right, and each engine receives only what it
knows.

Hermetic: the fake engine, the temporary folders and the server of tests/test_engine.py."""

import json
import threading
import unittest
import unittest.mock
from typing import ClassVar

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import answer_style, archive, backup, model_advice, openai_engine, progress_sheet
from lutin.agent import ollama

A = T.A
STYLE = {
    "name": "Short",
    "instruction": "Answer in one sentence, as a sailor.",
    "effort": "high",
    "sampling": {
        "temperature": 0.2,
        "top_p": 0.5,
        "presence_penalty": 0.4,
        "dry_multiplier": 0.8,
        "seed": 7,
        "stop": ["END"],
    },
}


def options(identifier, body, status=200):
    return T.appel("PATCH", "/conversations/%s/options" % identifier, body, attendu=status)


class ConversationStyle(unittest.TestCase):
    def setUp(self):
        T.RECUES.clear()
        self.conversation = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        self.addCleanup(A.conv_delete, self.conversation)

    def answer(self, identifier, **more):
        T.chat("Where are we?", identifier, reponses=[[{"content": "At sea."}]], **more)
        return next(body for body in T.RECUES[::-1] if "At sea" not in json.dumps(body) and body.get("stream"))

    def test_a_conversation_answers_in_its_style_and_the_others_do_not(self):
        self.assertEqual(options(self.conversation, {"style": STYLE})["style"], STYLE)
        asked = self.answer(self.conversation)
        self.assertIn("as a sailor", asked["messages"][0]["content"])
        self.assertIn(
            "as a sailor", asked["messages"][-1]["content"], "and beside the request, where a small model follows it"
        )
        for name, value in {
            "temperature": 0.2,
            "top_p": 0.5,
            "presence_penalty": 0.4,
            "seed": 7,
            "stop": ["END"],
        }.items():
            self.assertEqual(asked["options"][name], value, name)
        self.assertNotIn("dry_multiplier", asked["options"], "Ollama does not know it")
        self.assertNotIn("effort", asked)
        other = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        self.addCleanup(A.conv_delete, other)
        T.RECUES.clear()
        plain = self.answer(other)
        self.assertNotIn("as a sailor", json.dumps(plain["messages"]))
        self.assertIsNone(A.settings()["temperature"], "left to Lutin")
        advised = model_advice.temperature(plain["model"], plain["think"])
        self.assertEqual(plain["options"]["temperature"], advised, "the one the maker of the model advises")
        self.assertNotIn("stop", plain["options"])

    def test_the_model_of_a_conversation_answers_it_only(self):
        name = T.INSTALLES[-1]
        self.assertNotEqual(name, A.settings()["modele"], "another model than the one of the settings")
        before = A.settings()["modele"]
        options(self.conversation, {"style": {"model": name}})
        self.assertEqual(self.answer(self.conversation)["model"], name)
        self.assertEqual(A.settings()["modele"], before)

    def test_no_style_again_and_the_other_options_stay(self):
        options(self.conversation, {"style": STYLE, "web": False})
        self.assertEqual(options(self.conversation, {"mode": "chat"})["style"], STYLE)
        shown = options(self.conversation, {"style": {}})
        self.assertEqual((shown["style"], shown["web"], shown["mode"]), ({}, False, "chat"))

    def test_a_style_gives_no_right_and_says_what_it_refuses(self):
        for bad in (
            "short",
            {"auto_approve_commands": True},
            {"effort": "enormous"},
            {"instruction": "x" * (answer_style.INSTRUCTION_MAX + 1)},
            {"sampling": {"temperature": 3}},
            {"sampling": {"top_k": 1.5}},
            {"sampling": {"seed": True}},
            {"sampling": {"unknown": 1}},
            {"sampling": {"stop": ["a"] * 5}},
            {"sampling": {"stop": [""]}},
        ):
            answer = options(self.conversation, {"style": bad}, status=400)
            self.assertTrue(answer["message"], bad)
        self.assertEqual(T.appel("GET", "/conversations/%s/options" % self.conversation)["style"], {})


class KeptStyles(unittest.TestCase):
    def tearDown(self):
        for style in answer_style.listing():
            answer_style.delete(style["name"])

    def test_a_style_is_kept_listed_replaced_and_deleted(self):
        kept = T.appel("PUT", "/styles/Prof%20de%20maths", {"instruction": "Explain each step.", "effort": "high"})
        self.assertEqual(kept["name"], "Prof de maths")
        T.appel("PUT", "/styles/Prof%20de%20maths", {"instruction": "Explain slowly."})
        found = T.appel("GET", "/styles")
        self.assertEqual(found["styles"], [{"name": "Prof de maths", "instruction": "Explain slowly."}])
        self.assertEqual(found["limits"]["temperature"], [0.0, 2.0])
        T.appel("DELETE", "/styles/Prof%20de%20maths")
        self.assertEqual(T.appel("GET", "/styles")["styles"], [])
        T.appel("DELETE", "/styles/Prof%20de%20maths", attendu=404)

    def test_what_is_refused_and_the_backup(self):
        for name, body in (("Empty", {}), ("%2E%2E", {"effort": "low"}), ("x" * 61, {"effort": "low"})):
            self.assertTrue(T.appel("PUT", "/styles/" + name, body, attendu=400)["message"])
        self.assertIn("styles", backup.SUBFOLDERS["donnees"])


class Engines(unittest.TestCase):
    BODY: ClassVar = {
        "model": "m",
        "messages": [{"role": "user", "content": "Hi"}],
        "options": {"dry_multiplier": 0.8, "xtc_probability": 0.1, "frequency_penalty": 0.2, "stop": ["END"]},
        "think": True,
    }

    def test_llama_cpp_receives_everything_and_a_distant_service_only_what_is_common(self):
        near, far = openai_engine.to_openai(self.BODY, True), openai_engine.to_openai(self.BODY, False)
        self.assertEqual((near["dry_multiplier"], near["xtc_probability"]), (0.8, 0.1))
        for sent in (near, far):
            self.assertEqual((sent["frequency_penalty"], sent["stop"]), (0.2, ["END"]))
        self.assertFalse({"dry_multiplier", "xtc_probability"} & set(far))

    def test_the_effort_goes_to_an_ollama_model_that_has_levels(self):
        for levels, expected in ((True, "high"), (False, True)):
            with (
                unittest.mock.patch.dict(ollama.CAPABILITIES, {"m": {"thinking"}}),
                unittest.mock.patch.dict(ollama.THINK_LEVELS, {"m": levels}),
            ):
                sent = ollama.as_it_thinks(dict(self.BODY, effort="high"))
                self.assertEqual(sent["think"], expected)
                self.assertNotIn("effort", sent)
                self.assertFalse(ollama.as_it_thinks(dict(self.BODY, effort="high", think=False))["think"])


class HeldFiles(unittest.TestCase):
    """On Windows a file that something reads at that instant (the list of the page, an antivirus) cannot be deleted: it is tried again."""

    def held(self, file):
        """Keeps `file` open for a moment, as a reader does."""
        opened = open(file, "rb")  # noqa: SIM115  (closed by the timer)
        release = threading.Timer(0.3, opened.close)
        release.start()
        self.addCleanup(release.join)

    def test_a_style_being_read_is_deleted(self):
        T.appel("PUT", "/styles/Held", {"instruction": "Short."})
        self.held(answer_style._file("Held"))
        T.appel("DELETE", "/styles/Held")
        self.assertEqual(answer_style.listing(), [])

    def test_the_archive_and_the_sheet_of_a_conversation_go_with_it(self):
        for remove, file in (
            (archive.remove, archive.path_of("held")),
            (progress_sheet.delete, progress_sheet.path("held")),
        ):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("{}", encoding="utf-8")
            self.held(file)
            self.assertTrue(remove("held"))
            self.assertFalse(file.exists())
            self.assertFalse(remove("held"), "nothing more to delete")


if __name__ == "__main__":
    unittest.main()
