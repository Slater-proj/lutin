"""`/api/v1/secrets` (ADR 0046), on the real server of tests/test_api_v1.py.

What is fixed here: the owner saves, replaces and deletes a secret and never reads its value back (its last four
characters only); a paired device reads the names, never the end of a value, and may change nothing; a name that is not
an environment variable or is reserved is refused with a clear 400; a name a project lists that the store lacks is said.
"""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import core, sealed_store, secret_files, secret_vault  # noqa: E402

VALUE = "av-" + os.urandom(12).hex()  # drawn when the test runs: no key-like text in the repository


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Secrets(unittest.TestCase):
    def tearDown(self):
        for name in secret_vault.names():
            secret_vault.delete(name)

    def test_a_value_goes_in_and_never_comes_back(self):
        status, answer = call("PUT", "/api/v1/secrets/DEPLOY_TOKEN", {"value": VALUE})
        self.assertEqual(status, 200)
        self.assertNotIn(VALUE, repr(answer))
        self.assertEqual(answer["protection"], "dpapi" if os.name == "nt" else "file")
        self.assertEqual((answer["store"]["state"], answer["store"]["in_use"]), ("ready", True))
        self.assertFalse(answer["migration"]["needed"])
        self.assertEqual([s["name"] for s in answer["secrets"]], ["DEPLOY_TOKEN"])
        self.assertNotIn("end", answer["secrets"][0], "the ends have their own route, declared configurator")
        self.assertEqual(call("GET", "/api/v1/secrets/ends"), (200, {"ends": {"DEPLOY_TOKEN": VALUE[-4:]}}))
        status, listed = call("GET", "/api/v1/secrets")
        self.assertEqual((status, listed["secrets"][0]["name"]), (200, "DEPLOY_TOKEN"))
        self.assertNotIn(VALUE, repr(listed))
        self.assertEqual(call("PUT", "/api/v1/secrets/DEPLOY_TOKEN", {"value": "b-" + VALUE})[0], 200)
        self.assertEqual(secret_vault.values(["DEPLOY_TOKEN"]), {"DEPLOY_TOKEN": "b-" + VALUE}, "replaced")
        self.assertEqual(call("DELETE", "/api/v1/secrets/DEPLOY_TOKEN")[0], 200)
        self.assertEqual(call("DELETE", "/api/v1/secrets/DEPLOY_TOKEN")[0], 404)

    def test_refusals_are_said(self):
        status, answer = call("PUT", "/api/v1/secrets/PATH", {"value": VALUE})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_secret"))
        self.assertEqual(call("PUT", "/api/v1/secrets/MY-KEY", {"value": VALUE})[0], 400)
        self.assertEqual(call("PUT", "/api/v1/secrets/DEPLOY_TOKEN", {"value": "abc"})[0], 400)
        status, answer = call("PUT", "/api/v1/secrets/DEPLOY_TOKEN", {"value": VALUE, "projects": []})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertEqual(secret_vault.names(), [])

    def test_a_paired_device_reads_the_names_only_and_changes_nothing(self):
        secret_vault.put("DEPLOY_TOKEN", VALUE)
        status, listed = call("GET", "/api/v1/secrets", who=V.DEVICE)
        self.assertEqual(status, 200)
        self.assertEqual(listed["secrets"][0]["name"], "DEPLOY_TOKEN")
        self.assertNotIn("end", listed["secrets"][0])
        self.assertEqual(call("GET", "/api/v1/secrets/ends", who=V.DEVICE)[0], 403, "not even the last characters")
        self.assertEqual(call("PUT", "/api/v1/secrets/DEPLOY_TOKEN", {"value": "x" + VALUE}, who=V.DEVICE)[0], 403)
        self.assertEqual(call("DELETE", "/api/v1/secrets/DEPLOY_TOKEN", who=V.DEVICE)[0], 403)
        self.assertEqual(secret_vault.values(["DEPLOY_TOKEN"]), {"DEPLOY_TOKEN": VALUE})

    def test_a_name_a_project_lists_that_the_store_lacks_is_said(self):
        path = tempfile.mkdtemp(prefix="lutin-secret-vault-")
        self.addCleanup(shutil.rmtree, path, ignore_errors=True)
        status, answer = call("POST", "/api/v1/projects", {"path": path, "name": "Deploy"})
        self.assertEqual(status, 201)
        ident = next(p for p in answer["projects"] if Path(p["path"]).resolve() == Path(path).resolve())["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + ident))
        self.assertEqual(call("PATCH", "/api/v1/projects/" + ident, {"secret_ids": ["DEPLOY_TOKEN"]})[0], 200)
        self.assertEqual(
            call("GET", "/api/v1/secrets")[1]["missing"], [{"name": "DEPLOY_TOKEN", "projects": ["Deploy"]}]
        )
        call("PUT", "/api/v1/secrets/DEPLOY_TOKEN", {"value": VALUE})
        self.assertEqual(call("GET", "/api/v1/secrets")[1]["missing"], [])


class TheStore(unittest.TestCase):
    """`/api/v1/secret-store/…` (ADR 0061)."""

    PASSWORD = "a long password"

    def setUp(self):
        self.store = secret_files.store(core.DATA)
        self.clean()
        self.addCleanup(self.clean)
        patch = mock.patch.object(sealed_store, "SCRYPT", {"n": 2**4, "r": 8, "p": 1})
        patch.start()
        self.addCleanup(patch.stop)

    def clean(self):
        self.store.lock()
        for path in (*core.DATA.glob("sealed_secrets*"), core.DATA / "github.json", secret_vault.path()):
            path.unlink(missing_ok=True)

    def test_the_secrets_of_2_2_move_when_the_owner_asks(self):
        path = core.DATA / "github.json"
        path.write_text(json.dumps({"jeton": VALUE}), encoding="utf-8")
        plan = call("GET", "/api/v1/secrets")[1]["migration"]
        self.assertEqual(plan["files"], [{"file": "github.json", "secrets": 1}])
        self.assertEqual(call("PUT", "/api/v1/secret-store/password", {"password": self.PASSWORD})[0], 409)
        self.assertEqual(call("POST", "/api/v1/secret-store/migrate", {}, who=V.DEVICE)[0], 403)
        self.assertIn(VALUE, path.read_text(encoding="utf-8"), "nothing moved yet")
        status, answer = call("POST", "/api/v1/secret-store/migrate", {})
        self.assertEqual((status, answer["report"]["moved"], answer["migration"]["needed"]), (200, 1, False))
        self.assertNotIn(VALUE, repr(answer))
        self.assertNotIn(VALUE, path.read_text(encoding="utf-8"))
        self.assertEqual(self.store.value("github/token"), VALUE)

    def test_a_password_locks_the_store_until_it_is_typed(self):
        call("PUT", "/api/v1/secrets/DEPLOY_TOKEN", {"value": VALUE})
        self.assertEqual(call("PUT", "/api/v1/secret-store/password", {"password": "short"})[0], 400)
        self.assertEqual(
            call("PUT", "/api/v1/secret-store/password", {"password": self.PASSWORD}, who=V.DEVICE)[0], 403
        )
        status, answer = call("PUT", "/api/v1/secret-store/password", {"password": self.PASSWORD})
        self.assertEqual((status, answer["store"]["kind"]), (200, "password"))
        self.store.lock()
        answer = call("GET", "/api/v1/secrets")[1]
        self.assertEqual((answer["store"]["state"], answer["secrets"][0]["readable"]), ("locked", False))
        self.assertEqual(call("PUT", "/api/v1/secrets/OTHER", {"value": VALUE})[0], 400, "nothing new while locked")
        status, answer = call("POST", "/api/v1/secret-store/unlock", {"password": "another one"})
        self.assertEqual((status, answer["error"]["code"]), (403, "wrong_password"))
        status, answer = call("POST", "/api/v1/secret-store/unlock", {"password": self.PASSWORD})
        self.assertEqual((status, answer["store"]["state"]), (200, "ready"))
        self.assertEqual(call("PUT", "/api/v1/secret-store/password", {"password": ""})[0], 200)
        self.assertNotEqual(self.store.view()["kind"], "password")

    def test_a_store_that_does_not_open_is_set_aside_on_request(self):
        call("PUT", "/api/v1/secrets/DEPLOY_TOKEN", {"value": VALUE})
        self.assertEqual(call("POST", "/api/v1/secret-store/reset", {"confirm": True})[0], 409, "it opens")
        self.store.path.write_text("{", encoding="utf-8")
        self.assertEqual(call("GET", "/api/v1/secrets")[1]["store"]["state"], "damaged")
        self.assertEqual(call("POST", "/api/v1/secret-store/reset", {})[0], 400)
        status, answer = call("POST", "/api/v1/secret-store/reset", {"confirm": True})
        self.assertEqual((status, answer["store"]["state"], answer["secrets"]), (200, "ready", []))
        self.assertEqual(len(list(core.DATA.glob("sealed_secrets.json.old-*"))), 1, "the old one is kept")


if __name__ == "__main__":
    unittest.main()
