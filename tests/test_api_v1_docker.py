"""`/api/v1/docker-workspaces` (V2 X-2, ADR 0026), on the real server of tests/test_api_v1.py and a fake docker.

What is fixed here: the status says whether Docker is usable and why not; a Docker workspace opens from a project or an
ephemeral workspace (never a path); Docker absent or an image missing is an error, never a pull; destroying one removes
its container; a device without the configurator right reads but neither opens, destroys nor cleans up.
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)
from fake_docker_program import FakeDocker

from lutin import docker_workspace

IMAGE = "workspace-test:1"


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class DockerWorkspaces(unittest.TestCase):
    def setUp(self):
        self.docker = FakeDocker()
        for patcher in (
            mock.patch.dict(os.environ, {"LUTIN_DOCKER_EXE": str(self.docker.exe)}),
            mock.patch.object(docker_workspace, "settings", return_value=(IMAGE, False)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        docker_workspace.CACHE.clear()
        docker_workspace.RUNNING.clear()
        self.addCleanup(shutil.rmtree, self.docker.state, True)
        self.folder = Path(tempfile.mkdtemp(prefix="lutin-docker-project-"))
        (self.folder / "a.txt").write_bytes(b"one\n")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.project = call("POST", "/api/v1/projects", {"path": str(self.folder), "name": "Docker"})[1]["projects"][
            -1
        ]["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + self.project))

    def test_the_status_says_why_docker_is_not_usable(self):
        status, answer = call("GET", "/api/v1/docker-workspaces")
        self.assertEqual(status, 200)
        self.assertEqual(answer["docker"]["available"], True)
        self.assertEqual((answer["image"], answer["network"], answer["workspaces"]), (IMAGE, False, []))
        self.docker.set({"info": "daemon_down"})
        docker_workspace.CACHE.clear()
        answer = call("GET", "/api/v1/docker-workspaces")[1]
        self.assertEqual((answer["docker"]["available"], answer["docker"]["reason"]), (False, "daemon_down"))
        self.assertIn("ne tourne pas", answer["docker"]["message"])
        self.assertEqual(answer["containers"], [], "no container is listed when Docker does not answer")

    def test_open_from_a_project_then_destroy(self):
        status, ws = call("POST", "/api/v1/docker-workspaces", {"project": self.project})
        self.assertEqual(status, 201, ws)
        self.assertEqual((ws["source"], ws["folder"]), ("project", str(self.folder.resolve())))
        listed = call("GET", "/api/v1/docker-workspaces")[1]["workspaces"]
        self.assertEqual([w["id"] for w in listed], [ws["id"]])
        docker_workspace.exec_plan(docker_workspace.read(ws["id"]), "true", True)
        self.assertEqual(len(call("GET", "/api/v1/docker-workspaces")[1]["containers"]), 1)
        self.assertEqual(call("DELETE", f"/api/v1/docker-workspaces/{ws['id']}")[0], 200)
        self.assertEqual(self.docker.containers(), {})
        self.assertEqual(call("GET", "/api/v1/docker-workspaces")[1]["workspaces"], [])
        self.assertEqual(call("DELETE", f"/api/v1/docker-workspaces/{ws['id']}")[0], 404)
        self.assertTrue((self.folder / "a.txt").exists(), "the folder itself is never touched")

    def test_open_from_an_ephemeral_workspace(self):
        copy = call("POST", "/api/v1/ephemeral-workspaces", {"project": self.project})[1]
        self.addCleanup(lambda: call("DELETE", f"/api/v1/ephemeral-workspaces/{copy['id']}"))
        status, ws = call("POST", "/api/v1/docker-workspaces", {"ephemeral": copy["id"]})
        self.assertEqual(status, 201, ws)
        self.assertEqual((ws["source"], ws["folder"]), ("ephemeral", str(Path(copy["work"]).resolve())))
        call("DELETE", f"/api/v1/ephemeral-workspaces/{copy['id']}")
        self.assertEqual(call("GET", "/api/v1/docker-workspaces")[1]["workspaces"], [], "gone with the copy")

    def test_only_a_project_or_an_ephemeral_workspace_never_a_path(self):
        for body, code in (
            ({"project": str(self.folder)}, "unknown_project"),
            ({}, "bad_source"),
            ({"project": self.project, "ephemeral": "x"}, "bad_source"),
            ({"ephemeral": "nothere"}, "not_found"),
        ):
            status, answer = call("POST", "/api/v1/docker-workspaces", body)
            self.assertIn(status, (400, 404), body)
            self.assertEqual(answer["error"]["code"], code, body)
        self.assertEqual(call("GET", "/api/v1/docker-workspaces")[1]["workspaces"], [])

    def test_without_docker_or_without_the_image_it_is_an_error_and_nothing_is_pulled(self):
        self.docker.set({"info": "daemon_down"})
        status, answer = call("POST", "/api/v1/docker-workspaces", {"project": self.project})
        self.assertEqual((status, answer["error"]["code"]), (503, "unavailable"))
        self.docker.set({"images": []})
        docker_workspace.CACHE.clear()
        status, answer = call("POST", "/api/v1/docker-workspaces", {"project": self.project})
        self.assertEqual((status, answer["error"]["code"]), (400, "no_image"))
        self.assertEqual(self.docker.where("pull"), [])

    def test_cleanup_answers_what_it_removed(self):
        ws = call("POST", "/api/v1/docker-workspaces", {"project": self.project})[1]
        self.addCleanup(lambda: call("DELETE", f"/api/v1/docker-workspaces/{ws['id']}"))
        status, answer = call("POST", "/api/v1/docker-workspaces/cleanup", {})
        self.assertEqual((status, answer), (200, {"removed": []}))

    def test_a_device_without_the_configurator_right_only_reads(self):
        ws = call("POST", "/api/v1/docker-workspaces", {"project": self.project})[1]
        self.addCleanup(lambda: call("DELETE", f"/api/v1/docker-workspaces/{ws['id']}"))
        self.assertEqual(call("GET", "/api/v1/docker-workspaces", who=V.DEVICE)[0], 200)
        for method, path, body in (
            ("POST", "/api/v1/docker-workspaces", {"project": self.project}),
            ("POST", "/api/v1/docker-workspaces/cleanup", {}),
            ("DELETE", f"/api/v1/docker-workspaces/{ws['id']}", None),
        ):
            self.assertEqual(call(method, path, body, who=V.DEVICE)[0], 403, path)
        self.assertEqual(len(docker_workspace.listing()), 1)


if __name__ == "__main__":
    unittest.main()
