"""`/api/v1/secrets` (ADR 0046), on the real server of tests/test_api_v1.py.

What is fixed here: the owner saves, replaces and deletes a secret and never reads its value back (its last four
characters only); a paired device reads the names, never the end of a value, and may change nothing; a name that is not
an environment variable or is reserved is refused with a clear 400; a name a project lists that the store lacks is said.
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import secret_vault  # noqa: E402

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
        self.assertIn(answer["protection"], ("dpapi", "plain"))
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


if __name__ == "__main__":
    unittest.main()
