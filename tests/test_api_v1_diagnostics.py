"""`GET /api/v1/diagnostics` (OBS-004): the followed jobs, the ephemeral workspaces and the Docker workspaces, read-only, on
the real server of tests/test_api_v1.py and a fake `docker` program.

Fixed here: the report has its three groups and its leftovers (a job whose state was never closed, an ephemeral workspace
whose original is gone, a Docker container without its record); a session is enough, even a read-only device; nothing in the
data folder changes; the route is a GET (a POST is refused); no command or folder is in the answer.
"""

import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)
from fake_docker_program import FakeDocker  # noqa: E402

from lutin import docker_workspace, ephemeral, followed_jobs  # noqa: E402
from lutin import security as S  # noqa: E402

A = V.A
PRIVATE = "private-command --secret"


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Diagnostics(unittest.TestCase):
    def setUp(self):
        for folder in (followed_jobs.folder(), ephemeral.folder(), docker_workspace.folder()):
            shutil.rmtree(folder, ignore_errors=True)
        self.docker = FakeDocker(
            {
                "containers": {
                    "abc000000042": {"name": "c", "labels": {"lutin.owner": "lutin", "lutin.workspace": "9" * 12}}
                }
            }
        )
        patcher = mock.patch.dict(os.environ, {"LUTIN_DOCKER_EXE": str(self.docker.exe)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.docker.state, True)
        docker_workspace.CACHE.clear()
        followed_jobs.folder().mkdir(parents=True)
        state = {
            "id": "j-lost0001",
            "command": PRIVATE,
            "folder": "/private/dir",
            "conversation": "c",
            "pid": 999999,
            "started": 1.0,
            "ended": None,
            "exit": None,
            "reason": None,
            "timeout": 60,
        }
        (followed_jobs.folder() / "j-lost0001.json").write_bytes(json.dumps(state).encode("utf-8"))
        (ephemeral.folder() / "aaaa1111" / "work").mkdir(parents=True)
        ephemeral._write(
            {
                "id": "aaaa1111",
                "original": "/no/such/original",
                "work": str(ephemeral.folder() / "aaaa1111" / "work"),
                "label": "private",
                "opened": "2026-12-01T12:00:00",
                "fingerprints": {},
                "kind": "copy",
                "branch": "",
            }
        )

    def data(self):
        root = Path(os.environ["LUTIN_DONNEES"])
        return sorted(
            (str(p.relative_to(root)), p.stat().st_size)
            for p in root.rglob("*")
            if p.is_file() and p.suffix != ".db" and "-wal" not in p.name and "-shm" not in p.name
        )

    def test_the_report_has_its_groups_and_its_leftovers(self):
        status, answer = call("GET", "/api/v1/diagnostics")
        self.assertEqual(status, 200)
        self.assertEqual(set(answer), {"jobs", "ephemeral", "docker", "leftovers"})
        self.assertEqual(answer["jobs"]["leftovers"], [{"kind": "lost", "id": "j-lost0001"}])
        self.assertEqual(answer["ephemeral"]["leftovers"], [{"kind": "original_gone", "id": "aaaa1111"}])
        self.assertEqual(answer["docker"]["leftovers"], [{"kind": "container_without_record", "id": "abc000000042"}])
        self.assertEqual(answer["leftovers"], 3)
        self.assertTrue(answer["docker"]["available"])

    def test_nothing_changes_and_nothing_private_is_in_the_answer(self):
        before = self.data()
        status, answer = call("GET", "/api/v1/diagnostics")
        self.assertEqual(status, 200)
        self.assertEqual(self.data(), before)
        shown = json.dumps(answer)
        for private in (PRIVATE, "/private/dir", "/no/such/original", "private"):
            self.assertNotIn(private, shown)
        self.assertEqual({call_["argv"][0] for call_ in self.docker.calls()}, {"info", "ps"})

    def test_a_read_only_device_may_read_and_a_post_is_refused(self):
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(), "Reader")
        reader = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("GET", "/api/v1/diagnostics", who=reader)[0], 200)
        self.assertEqual(call("POST", "/api/v1/diagnostics", {})[0], 405)


if __name__ == "__main__":
    unittest.main()
