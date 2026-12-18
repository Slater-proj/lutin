"""`/api/v1/projects/{id}/export` and `/api/v1/projects/{id}/import` (ADR 0029 point 5), on the real server of
tests/test_api_v1.py.

What is fixed here: the owner downloads the .zip of a project; the import is a dry run unless the request says otherwise,
takes the permissions only with `?permissions=1`, and refuses a file that is not one with a clear 400; a paired device
may do neither (the file holds the project's memory, and an import may grant).
"""

import http.client
import io
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import memory_store, project_permissions, projects  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None, raw=None):
    return V.call(method, path, V.OWNER if who is None else who, body, raw)


def download(path, who=None):
    """The bytes of a file the route answers, and its headers."""
    connection = http.client.HTTPConnection("127.0.0.1", V.PORT, timeout=20)
    headers = {"Host": "127.0.0.1:%d" % V.PORT, **(V.OWNER if who is None else who)}
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, dict(response.getheaders()), data


class Transfer(unittest.TestCase):
    def add(self, name):
        path = tempfile.mkdtemp(prefix="lutin-project-transfer-")
        self.addCleanup(shutil.rmtree, path, ignore_errors=True)
        status, answer = call("POST", "/api/v1/projects", {"path": path, "name": name})
        self.assertEqual(status, 201)
        ident = next(p for p in answer["projects"] if Path(p["path"]).resolve() == Path(path).resolve())["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + ident))
        self.addCleanup(project_permissions.revoke, ident)
        for memory in memory_store.listing("project", ident):
            self.addCleanup(memory_store.purge, memory["id"])
        return ident

    def test_a_project_is_exported_then_imported_into_another_after_a_dry_run(self):
        source = self.add("Source")
        self.assertEqual(
            call("PATCH", "/api/v1/projects/" + source, {"instructions": "Tester avant de livrer."})[0], 200
        )
        project_permissions.grant(source, ["pytest -q"], False)
        note = memory_store.add("Les tests sont lents", author="user", source="page", scope="project", project=source)
        status, headers, data = download("/api/v1/projects/" + source + "/export")
        self.assertEqual((status, headers.get("Content-Type")), (200, "application/zip"))
        self.assertIn("lutin-project-Source-", headers.get("Content-Disposition", ""))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIn("lutin-project.json", archive.namelist())

        target = self.add("Target")
        memory_store.purge(
            note["id"]
        )  # the same memory id cannot be in two projects of one store: the source's is gone
        status, dry = call("POST", "/api/v1/projects/" + target + "/import", raw=data)
        self.assertEqual(
            (status, dry["dry_run"], dry["instructions"], dry["memory"]["would_import"]), (200, True, "set", 1)
        )
        self.assertEqual(projects.get(target)["instructions"], "")
        status, done = call("POST", "/api/v1/projects/" + target + "/import?dry_run=0", raw=data)
        self.assertEqual((status, done["memory"]["imported"], done["permissions"]["applied"]), (200, 1, False))
        self.assertEqual(projects.get(target)["instructions"], "Tester avant de livrer.")
        self.assertEqual(memory_store.get(note["id"])["project"], target)
        self.addCleanup(memory_store.purge, note["id"])
        status, again = call("POST", "/api/v1/projects/" + target + "/import?dry_run=0&permissions=1", raw=data)
        self.assertEqual((status, again["permissions"]["applied"]), (200, True))
        self.assertEqual(project_permissions.get(target)["commands"], ["pytest -q"])

    def test_what_is_refused(self):
        ident = self.add("Refused")
        status, answer = call("POST", "/api/v1/projects/" + ident + "/import", raw=b"not a zip")
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertEqual(call("POST", "/api/v1/projects/nothing-here/import", raw=b"x")[0], 404)
        self.assertEqual(download("/api/v1/projects/nothing-here/export")[0], 404)
        self.assertEqual(download("/api/v1/projects/" + ident + "/export", who=V.DEVICE)[0], 403)
        self.assertEqual(call("POST", "/api/v1/projects/" + ident + "/import", raw=b"x", who=V.DEVICE)[0], 403)


if __name__ == "__main__":
    unittest.main()
