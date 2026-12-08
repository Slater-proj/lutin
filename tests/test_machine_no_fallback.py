"""A paired machine that stops answering is never replaced by the local engine for a team worker (ADR 0028, G-4).

By design of ADR 0016 a request meant for a paired machine is answered by the local engine when the machine does not
answer. For team mode that would put two workers on one graphics card, or run a worker on another model, without anyone
knowing: `Routing(..., fallback=False)` makes the call fail with `MachineLost` and says so (`on_lost`)."""

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-nofallback-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (before the others: otherwise a circular import)
from lutin import failures, machines  # noqa: E402
from lutin.machines import routing  # noqa: E402

MACHINE = {
    "id": "b" * 32,
    "nom": "Gros PC",
    "adresse": "http://192.168.1.20:8777",
    "jeton": "t",
    "mac": "",
    "ajoutee": "x",
}
DOWN = {"etat": "injoignable", "detail": "", "modeles": []}
UP = {"etat": "operationnel", "detail": "", "modeles": ["petit:8b"]}


class Local:
    """The local engine: it has the model, so a silent fallback would work, which is the danger."""

    id, name = "ollama", "Ollama"

    def __init__(self):
        self.asked = 0

    def models(self):
        return {"actif": True, "installes": ["petit:8b"]}

    def chat(self, body, timeout=60):
        self.asked += 1
        return {"message": {"role": "assistant", "content": "answered here"}}

    def chat_stream(self, body, timeout=900):
        self.asked += 1
        return iter([{"message": {"content": "answered here"}}])


class Reply:
    def __init__(self, data):
        self.data = data

    def read(self, n=-1):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def close(self):
        pass


class NoFallback(unittest.TestCase):
    def setUp(self):
        self.local = Local()
        self.lost = []

    def team(self):
        return machines.Routing(self.local, MACHINE, fallback=False, on_lost=lambda **info: self.lost.append(info))

    def down(self):
        return mock.patch.object(routing.probing, "probe", lambda *a, **kw: DOWN)

    def test_by_default_the_local_engine_still_answers_silently(self):
        with self.down():
            reply = machines.Routing(self.local, MACHINE).chat({"model": "petit:8b", "messages": []})
        self.assertEqual(reply["message"]["content"], "answered here")
        self.assertEqual(self.local.asked, 1)

    def test_a_machine_that_does_not_answer_fails_the_call_and_the_local_engine_is_not_asked(self):
        with self.down(), self.assertRaises(machines.MachineLost) as raised:
            self.team().chat({"model": "petit:8b", "messages": []})
        self.assertEqual(self.local.asked, 0)
        self.assertEqual((raised.exception.machine, raised.exception.model), ("Gros PC", "petit:8b"))
        self.assertEqual(len(self.lost), 1, "it is said, not silent")
        self.assertEqual((self.lost[0]["machine"], self.lost[0]["model"]), ("Gros PC", "petit:8b"))
        with self.down(), self.assertRaises(machines.MachineLost):
            self.team().chat_stream({"model": "petit:8b", "messages": []})
        self.assertEqual(self.local.asked, 0)

    def test_a_request_that_fails_on_the_way_or_a_busy_machine_does_not_fall_back_either(self):
        cases = {
            "unreachable": urllib.error.URLError("down"),
            "server error": urllib.error.HTTPError("u", 500, "boom", {}, io.BytesIO(b"")),
            "busy": urllib.error.HTTPError("u", 429, "busy", {}, io.BytesIO(b"")),
        }
        for name, error in cases.items():
            with (
                self.subTest(name),
                mock.patch.object(routing.probing, "probe", lambda *a, **kw: UP),
                mock.patch.object(routing.client, "request", side_effect=error),
                mock.patch.object(routing, "report_failure"),
                self.assertRaises(machines.MachineLost) as raised,
            ):
                self.team().chat({"model": "petit:8b", "messages": []})
            self.assertEqual(self.local.asked, 0, name)
            self.assertEqual(raised.exception.reason, "busy" if name == "busy" else "unreachable", name)

    def test_a_machine_that_drops_while_answering_does_not_fall_back_either(self):
        class Broken(Reply):
            def read(self, n=-1):
                raise OSError("connection reset")

        with (
            mock.patch.object(routing.probing, "probe", lambda *a, **kw: UP),
            mock.patch.object(routing.client, "request", return_value=Broken(b"")),
            mock.patch.object(routing, "report_failure"),
            self.assertRaises(machines.MachineLost),
        ):
            self.team().chat({"model": "petit:8b", "messages": []})
        self.assertEqual(self.local.asked, 0)

    def test_a_machine_that_answers_is_used_as_usual(self):
        body = json.dumps({"message": {"role": "assistant", "content": "answered there"}}).encode("utf-8")
        with (
            mock.patch.object(routing.probing, "probe", lambda *a, **kw: UP),
            mock.patch.object(routing.client, "request", return_value=Reply(body)),
        ):
            reply = self.team().chat({"model": "petit:8b", "messages": []})
        self.assertEqual(reply["message"]["content"], "answered there")
        self.assertEqual((self.local.asked, self.lost), (0, []))

    def test_route_passes_the_choice_and_the_exception_has_its_category(self):
        with mock.patch.object(routing, "find", return_value=MACHINE):
            self.assertFalse(machines.route(self.local, {"machine": MACHINE["id"]}, fallback=False).fallback)
            self.assertTrue(machines.route(self.local, {"machine": MACHINE["id"]}).fallback)
        self.assertIs(machines.route(self.local, {}, fallback=False), self.local)
        self.assertEqual(failures.classify(machines.MachineLost("Gros PC", "m", "unreachable")), failures.TRANSPORT)


if __name__ == "__main__":
    unittest.main()
