"""SECURITY-017: a device paired from elsewhere gets no write right unless the owner gives it one.

A read-only device reads conversations and follows turns; it cannot send, approve, stop or configure. The person in front
of this machine chooses the mode when the code is made, and can change it per device later. Sessions paired before this
rule keep writing (stored user data is not rewritten). Runs on the real server of tests/test_api_v1.py (level « network »).
"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import security as S  # noqa: E402

A = V.A


def setUpModule():
    V.setUpModule()


def session(token, elsewhere=True):
    headers = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN}
    return dict(headers, **V.ELSEWHERE) if elsewhere else headers


def pair(write=None, name="Phone"):
    """A token from a code made by this machine's page, with or without the write right."""
    body = {} if write is None else {"write": write}
    status, answer = V.call("POST", "/api/v1/devices/pairing-code", V.OWNER, body)
    assert status == 201, (status, answer)
    return A.DEVICES.appairer(answer["code"], name)


def device_id(name):
    return next(d["id"] for d in V.call("GET", "/api/v1/devices", V.OWNER)[1]["devices"] if d["name"] == name)


class Store(unittest.TestCase):
    def test_a_code_pairs_a_read_only_device_unless_writing_is_asked(self):
        devices = S.Devices()
        reader = devices.appairer(devices.nouveau_pin(), "Reader")
        writer = devices.appairer(devices.nouveau_pin(write=True), "Writer")
        self.assertTrue(devices.read_only(reader))
        self.assertFalse(devices.read_only(writer))
        self.assertEqual({d["nom"]: d["ecriture"] for d in devices.liste()}, {"Reader": False, "Writer": True})

    def test_a_session_paired_before_the_rule_keeps_writing_and_its_file_is_not_rewritten(self):
        folder = Path(tempfile.mkdtemp(prefix="lutin-read-only-"))
        stored = folder / "sessions.json"
        old = {"ab" * 32: {"nom": "Old phone", "cree": 1.0, "vu": 1.0}}
        stored.write_text(json.dumps(old), encoding="utf-8")
        devices = S.Devices(stored)
        self.assertEqual(devices.liste()[0]["ecriture"], True)
        self.assertEqual(json.loads(stored.read_text(encoding="utf-8")), old, "reading does not rewrite the file")

    def test_the_mode_of_one_device_changes_and_is_kept_on_disk(self):
        folder = Path(tempfile.mkdtemp(prefix="lutin-read-only-"))
        devices = S.Devices(folder / "sessions.json")
        token = devices.appairer(devices.nouveau_pin(), "Tablet")
        prefix = devices.liste()[0]["id"]
        self.assertTrue(devices.set_write(prefix, True))
        self.assertFalse(S.Devices(folder / "sessions.json").read_only(token), "kept after a restart")
        self.assertTrue(devices.set_write(prefix, False))
        self.assertTrue(devices.read_only(token))
        self.assertFalse(devices.set_write("0000000000", True), "an unknown device changes nothing")
        self.assertFalse(devices.read_only(None) or devices.read_only("unknown"), "no session: not a device")

    def test_a_code_made_for_writing_is_spent_by_the_next_code(self):
        devices = S.Devices()
        devices.nouveau_pin(write=True)
        token = devices.appairer(devices.nouveau_pin(), "Later")
        self.assertTrue(devices.read_only(token), "the write right went with the code it was asked for")


class Server(unittest.TestCase):
    def test_a_read_only_device_reads_but_cannot_change_anything(self):
        reader = session(pair(name="Reader"))
        status, created = V.call("POST", "/api/v1/conversations", V.OWNER, {})
        self.assertEqual(status, 201)
        conversation = created["id"]
        self.assertEqual(V.call("GET", "/api/v1/conversations", reader)[0], 200)
        self.assertEqual(V.call("GET", "/api/v1/conversations/" + conversation, reader)[0], 200)
        for method, path, body in (
            ("POST", "/api/v1/conversations", {}),
            ("POST", f"/api/v1/conversations/{conversation}/turns", {"text": "hello"}),
            ("PATCH", "/api/v1/conversations/" + conversation, {"title": "x"}),
            ("DELETE", "/api/v1/conversations/" + conversation, None),
            ("POST", f"/api/v1/conversations/{conversation}/stop", {}),
            ("POST", "/api/v1/approvals/0123abcd", {"decision": "approve"}),
            ("PATCH", "/api/v1/settings", {"web": False}),
            ("POST", "/api/v1/notes", {"text": "x"}),
        ):
            status, answer = V.call(method, path, reader, body)
            self.assertEqual((status, answer["error"]["code"]), (403, "read_only_device"), (method, path))
        self.assertEqual(V.call("GET", "/api/v1/conversations/" + conversation, V.OWNER)[0], 200, "nothing deleted")

    def test_a_device_paired_for_writing_writes(self):
        writer = session(pair(write=True, name="Writer"))
        self.assertEqual(V.call("POST", "/api/v1/conversations", writer, {})[0], 201)

    def test_this_machines_browser_is_never_read_only(self):
        here = session(pair(name="Here"), elsewhere=False)
        self.assertEqual(V.call("POST", "/api/v1/conversations", here, {})[0], 201)

    def test_the_status_says_the_page_is_read_only(self):
        self.assertIs(
            V.call("GET", "/api/v1/status", session(pair(name="Status reader")))[1]["access"]["read_only"], True
        )
        writer = session(pair(write=True, name="Status writer"))
        self.assertIs(V.call("GET", "/api/v1/status", writer)[1]["access"]["read_only"], False)
        self.assertIs(V.call("GET", "/api/v1/status", V.OWNER)[1]["access"]["read_only"], False)

    def test_the_owner_gives_and_takes_back_the_write_right_of_one_device(self):
        token = pair(name="Switch")
        reader = session(token)
        identifier = device_id("Switch")
        listed = next(d for d in V.call("GET", "/api/v1/devices", V.OWNER)[1]["devices"] if d["id"] == identifier)
        self.assertIs(listed["write"], False)
        status, answer = V.call("PATCH", "/api/v1/devices/" + identifier, reader, {"write": True})
        self.assertEqual((status, answer["error"]["code"]), (403, "read_only_device"), "it cannot promote itself")
        status, answer = V.call("PATCH", "/api/v1/devices/" + identifier, V.OWNER, {"write": True})
        self.assertEqual(status, 200)
        self.assertIs(next(d for d in answer["devices"] if d["id"] == identifier)["write"], True)
        self.assertEqual(V.call("POST", "/api/v1/conversations", reader, {})[0], 201)
        self.assertEqual(V.call("PATCH", "/api/v1/devices/" + identifier, V.OWNER, {"write": False})[0], 200)
        self.assertEqual(V.call("POST", "/api/v1/conversations", reader, {})[0], 403)

    def test_changing_the_mode_checks_its_request(self):
        pair(name="Checked")
        identifier = device_id("Checked")
        for body in ({}, {"write": "yes"}, {"write": True, "name": "x"}):
            status, answer = V.call("PATCH", "/api/v1/devices/" + identifier, V.OWNER, body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)
        status, answer = V.call("PATCH", "/api/v1/devices/0000000000", V.OWNER, {"write": True})
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"))
        status, answer = V.call("PATCH", "/api/v1/devices/" + identifier, V.DEVICE, {"write": False})
        self.assertEqual(
            (status, answer["error"]["code"]), (403, "configurator"), "a writing device configures nothing"
        )
        status, answer = V.call("POST", "/api/v1/devices/pairing-code", V.OWNER, {"write": "yes"})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))


class Command(unittest.TestCase):
    """`lutin pin` makes a read-only code unless --write is given, and says which; `lutin devices` shows the mode."""

    class Client:
        def __init__(self):
            self.sent = []

        def send(self, path, body):
            self.sent.append((path, body))
            return {"code": "123456", "valid_seconds": 300}

        def get(self, path):
            return {"level": "network", "devices": [{"id": "ab12cd34ef", "name": "Phone", "write": False}]}

    def run_cli(self, *argv):
        from lutin.cli import arguments, server_commands

        fake = self.Client()
        out = io.StringIO()
        with mock.patch.object(server_commands, "ready_client", lambda: fake), redirect_stdout(out):
            args = arguments.parser().parse_args(list(argv))
            code = getattr(server_commands, "command_" + argv[0])(args)
        return code, fake.sent, out.getvalue()

    def test_the_pin_reads_only_unless_writing_is_asked(self):
        code, sent, printed = self.run_cli("pin")
        self.assertEqual((code, sent), (0, [("/devices/pairing-code", {"write": False})]))
        self.assertIn("--write", printed)
        code, sent, printed = self.run_cli("pin", "--write")
        self.assertEqual(sent, [("/devices/pairing-code", {"write": True})])
        self.assertNotIn("--write", printed)

    def test_the_list_says_which_device_reads_only(self):
        code, _, printed = self.run_cli("devices")
        self.assertEqual(code, 0)
        self.assertRegex(printed, r"ab12cd34ef\s+Phone\s+\(.+\)")


if __name__ == "__main__":
    unittest.main()
