"""`/api/v1/translate`: the text of a description translated by the model of the small tasks, only when the page asks for it (a click). On the real
server of tests/test_api_v1.py; the model is replaced, nothing is asked to an engine."""

import unittest
import urllib.error
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import core as _m  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Translate(unittest.TestCase):
    def test_a_text_is_translated_by_the_model_and_the_answer_names_the_model(self):
        with mock.patch.object(_m, "translate_text", return_value="Bonjour") as translate:
            status, answer = call("POST", "/api/v1/translate", {"text": "Hello", "target": "fr"})
        self.assertEqual(status, 200)
        self.assertEqual(answer["text"], "Bonjour")
        self.assertTrue(answer["model"])
        self.assertEqual(translate.call_args.args[:2], ("Hello", "fr"))

    def test_the_body_is_read_and_checked_before_any_model_is_asked(self):
        with mock.patch.object(_m, "translate_text") as translate:
            for body in (
                {},
                {"text": "Hello"},
                {"text": "Hello", "target": "de"},
                {"text": "", "target": "fr"},
                {"text": "   ", "target": "fr"},
                {"text": 12, "target": "fr"},
                {"text": "Hello", "target": "fr", "model": "other"},
                {"text": "x" * 3001, "target": "fr"},
            ):
                status, answer = call("POST", "/api/v1/translate", body)
                self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)
        translate.assert_not_called()

    def test_a_model_that_fails_is_told_to_the_page(self):
        with mock.patch.object(_m, "translate_text", side_effect=ValueError("no answer")):
            status, answer = call("POST", "/api/v1/translate", {"text": "Hello", "target": "en"})
        self.assertEqual((status, answer["error"]["code"]), (502, "engine_failed"))
        with mock.patch.object(_m, "translate_text", side_effect=urllib.error.URLError("down")):
            status, answer = call("POST", "/api/v1/translate", {"text": "Hello", "target": "en"})
        self.assertEqual((status, answer["error"]["code"]), (503, "engine_unreachable"))

    def test_a_paired_phone_may_ask_it_is_a_session_right_not_a_configuration_one(self):
        with mock.patch.object(_m, "translate_text", return_value="Bonjour"):
            status, answer = call("POST", "/api/v1/translate", {"text": "Hello", "target": "fr"}, V.DEVICE)
        self.assertEqual((status, answer["text"]), (200, "Bonjour"))

    def test_a_device_that_is_not_admitted_cannot_ask(self):
        with mock.patch.object(_m, "translate_text") as translate:
            status, _ = call("POST", "/api/v1/translate", {"text": "Hello", "target": "fr"}, V.ELSEWHERE)
        self.assertIn(status, (401, 403))
        translate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
