"""The Docker workspace (V2 X-2, ADR 0026, EXECUTION-004): optional, detected, hardened, and the same policy inside.

Everything here runs without Docker, through a fake `docker` program (tests/fixtures/fake_docker.py) that records the
arguments and the environment it receives. What is fixed:

- detection says why Docker is not usable (no program, daemon stopped, no right, no answer) and is cached;
- a container per workspace, labelled, started with the hardened options, with only the workspace folder mounted;
- the person's choice is never silently dropped: a Docker workspace without Docker refuses, it does not run on the host;
- `executer` goes through the same decision and approval before anything runs in a container;
- a timeout or a stop kills the `docker exec` and what it started in the container;
- cleanup, destroying a workspace and the stop of Lutin touch only the containers that carry Lutin's labels.

The tests of a real Docker are in the last class: they run only with LUTIN_TEST_DOCKER=1 (the Linux job of the CI).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-docker-ws-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import app_context, change_review, docker_workspace, ephemeral  # noqa: E402
from lutin import core as _m  # noqa: E402
from fake_docker_program import FakeDocker  # noqa: E402

PROJECT = _TEMP / "projet"
IMAGE = "workspace-test:1"


def value_after(argv, option):
    return argv[argv.index(option) + 1]


def values_after(argv, option):
    return [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == option]


class Base(unittest.TestCase):
    def setUp(self):
        self.docker = FakeDocker()
        patcher = mock.patch.dict(os.environ, {"LUTIN_DOCKER_EXE": str(self.docker.exe)})
        patcher.start()
        self.addCleanup(patcher.stop)
        settings = mock.patch.object(_m, "settings", return_value={"docker_image": IMAGE, "docker_reseau": False})
        settings.start()
        self.addCleanup(settings.stop)
        docker_workspace.CACHE.clear()
        docker_workspace.RUNNING.clear()
        shutil.rmtree(docker_workspace.folder(), ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.docker.state, True)
        self.addCleanup(docker_workspace.RUNNING.clear)

    def open(self, folder=PROJECT):
        return docker_workspace.open_workspace(folder)

    def create_container(self, folder=PROJECT):
        """Open a workspace and make its container by running a command in it; return (workspace, run arguments)."""
        workspace = self.open(folder)
        docker_workspace.exec_plan(docker_workspace.read(workspace["id"]), "echo hi", True)
        return workspace, self.docker.where("run")[-1]


class Detection(Base):
    def test_a_docker_that_does_not_answer_is_not_an_image_that_is_missing(self):
        for answer, code, said in (
            ((124, "", ""), "unavailable", "assez vite"),
            ((1, "", "error during connect: the pipe is closed"), "unavailable", "ne tourne pas"),
            ((1, "", "Error: No such image: workspace-test:1"), "no_image", "n'est pas sur cette machine"),
        ):
            with (
                self.subTest(answer),
                mock.patch.object(docker_workspace, "_docker", return_value=answer),
                self.assertRaises(docker_workspace.DockerError) as caught,
            ):
                docker_workspace._check_image_present(IMAGE)
            self.assertEqual(caught.exception.code, code)
            self.assertIn(said, str(caught.exception))

    def test_not_installed(self):
        with mock.patch.dict(os.environ, {"LUTIN_DOCKER_EXE": str(_TEMP / "no-such-docker")}):
            status = docker_workspace.detect()
        self.assertEqual((status["available"], status["reason"]), (False, "no_cli"))
        self.assertIn("Docker n'est pas installé", docker_workspace.message(status))

    def test_the_daemon_is_not_running(self):
        self.docker.set({"info": "daemon_down"})
        status = docker_workspace.detect()
        self.assertEqual((status["available"], status["reason"]), (False, "daemon_down"))
        self.assertIn("ne tourne pas", docker_workspace.message(status))

    def test_no_right_to_use_it(self):
        self.docker.set({"info": "denied"})
        status = docker_workspace.detect()
        self.assertEqual((status["available"], status["reason"]), (False, "denied"))
        self.assertIn("droit", docker_workspace.message(status))

    def test_no_answer_in_time(self):
        self.docker.set({"info": "hang"})
        with mock.patch.object(docker_workspace, "INFO_TIMEOUT", 1):
            began = time.time()
            status = docker_workspace.detect()
        self.assertLess(time.time() - began, 15)
        self.assertEqual((status["available"], status["reason"]), (False, "timeout"))

    def test_available_and_cached_for_a_while(self):
        status = docker_workspace.detect()
        self.assertEqual((status["available"], status["reason"], status["version"]), (True, "", "27.0.0"))
        self.assertEqual(docker_workspace.message(status), "")
        docker_workspace.detect()
        self.assertEqual(len(self.docker.where("info")), 1, "the second answer comes from the cache")
        docker_workspace.detect(force=True)
        self.assertEqual(len(self.docker.where("info")), 2, "force asks again")
        self.docker.set({"info": "daemon_down"})
        with mock.patch.object(docker_workspace, "CACHE_S", 0):
            self.assertFalse(docker_workspace.detect()["available"], "past the delay it asks again")


class Hardening(Base):
    def test_the_container_is_hardened(self):
        workspace, run = self.create_container()
        self.assertEqual(run[:2], ["run", "-d"])
        self.assertEqual(value_after(run, "--network"), "none", "no network by default")
        self.assertEqual(value_after(run, "--cap-drop"), "ALL")
        self.assertEqual(value_after(run, "--security-opt"), "no-new-privileges")
        self.assertGreater(int(value_after(run, "--pids-limit")), 0)
        self.assertTrue(value_after(run, "--memory"))
        self.assertGreater(float(value_after(run, "--cpus")), 0)
        self.assertIn("--read-only", run)
        self.assertTrue(value_after(run, "--tmpfs").startswith("/tmp"), "a read-only root with a tmpfs /tmp")
        user = value_after(run, "--user")
        self.assertNotIn(user.split(":")[0], ("", "0", "root"), "never root")
        self.assertEqual(value_after(run, "--workdir"), "/work")
        self.assertEqual(run[-4:], [IMAGE, "tail", "-f", "/dev/null"])
        labels = values_after(run, "--label")
        self.assertEqual(sorted(labels), sorted(["lutin.owner=lutin", "lutin.workspace=" + workspace["id"]]))
        for forbidden in (
            "--privileged",
            "--cap-add",
            "--pid",
            "--ipc",
            "--device",
            "--volumes-from",
            "-p",
            "--publish",
        ):
            self.assertNotIn(forbidden, run)
        self.assertFalse([a for a in run if a.startswith(("--network=", "--net=", "--pid=", "--privileged"))])

    def test_only_the_workspace_folder_is_mounted(self):
        _workspace, run = self.create_container()
        mounts = values_after(run, "--mount")
        self.assertEqual(len(mounts), 1)
        self.assertEqual(
            sorted(mounts[0].split(",")),
            sorted(["type=bind", "source=" + str(PROJECT.resolve()), "target=/work"]),
        )
        for option in ("-v", "--volume"):
            self.assertNotIn(option, run)
        everything = " ".join(run)
        for hidden in ("docker.sock", str(Path.home()), str(_m.DATA), str(_m.MEMORY)):
            self.assertNotIn(hidden, everything.replace(str(PROJECT.resolve()), ""))

    def test_the_network_is_a_setting_and_offline_mode_wins(self):
        with mock.patch.object(_m, "settings", return_value={"docker_image": IMAGE, "docker_reseau": True}):
            _workspace, run = self.create_container()
        self.assertEqual(value_after(run, "--network"), "bridge")
        docker_workspace.RUNNING.clear()
        with (
            mock.patch.object(_m, "settings", return_value={"docker_image": IMAGE, "docker_reseau": True}),
            mock.patch("lutin.offline.is_active", return_value=True),
        ):
            _workspace, run = self.create_container()
        self.assertEqual(value_after(run, "--network"), "none", "strict offline mode: no network inside")

    def test_the_docker_program_gets_no_lutin_variable_and_no_secret(self):
        decoys = {
            "LUTIN_SECRET_THING": "x",
            "OPENAI_API_KEY": "sk-secret",
            "GITHUB_TOKEN": "t",
            "DOCKER_HOST": "tcp://h:1",
        }
        with mock.patch.dict(os.environ, decoys):
            self.create_container()
        seen = {name for call in self.docker.calls() for name in call["env"]}
        self.assertEqual({n for n in seen if n.upper().startswith("LUTIN_")}, set(), "no LUTIN_* variable")
        self.assertNotIn("OPENAI_API_KEY", seen)
        self.assertNotIn("GITHUB_TOKEN", seen)
        self.assertIn("DOCKER_HOST", seen, "where the daemon is stays known to the docker program")
        run = self.docker.where("run")[-1]
        self.assertFalse([a for a in run if a in ("-e", "--env") and run[run.index(a) + 1].startswith("LUTIN_")])

    def test_the_container_is_reused_and_made_again_when_it_is_gone(self):
        workspace = self.open()
        record = docker_workspace.read(workspace["id"])
        docker_workspace.exec_plan(record, "one", True)
        docker_workspace.exec_plan(record, "two", True)
        self.assertEqual(len(self.docker.where("run")), 1, "one container per workspace")
        self.docker.containers()  # the world is on disk
        world = self.docker.state / "world.json"
        data = json.loads(world.read_bytes().decode("utf-8"))
        data["containers"] = {}
        world.write_bytes(json.dumps(data).encode("utf-8"))
        docker_workspace.exec_plan(record, "three", True)
        self.assertEqual(len(self.docker.where("run")), 2, "a container removed from outside is made again")

    def test_a_folder_that_would_expose_lutin_or_the_person_is_refused(self):
        home = _TEMP / "home"
        home.mkdir(exist_ok=True)
        (home / "sub").mkdir(exist_ok=True)
        data = _m.DATA
        data.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(Path, "home", return_value=home):
            for folder in (data, data.parent, home, Path(home.anchor), _m.MEMORY.parent):
                with self.subTest(folder=str(folder)):
                    with self.assertRaises(docker_workspace.DockerError) as caught:
                        self.open(folder)
                    self.assertEqual(caught.exception.code, "refused")
            self.open(home / "sub")  # a project inside the home folder is the normal case
        self.assertEqual(self.docker.where("run"), [], "refusing a folder starts no container")

    def test_inside_the_data_folder_only_the_ephemeral_workspaces_are_allowed(self):
        secrets_like = _m.DATA / "conversations"
        secrets_like.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(docker_workspace.DockerError):
            self.open(secrets_like)
        work = ephemeral.folder() / "abc123" / "work"
        work.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, ephemeral.folder() / "abc123", True)
        self.assertEqual(self.open(work)["folder"], str(work.resolve()))

    def test_a_folder_that_cannot_be_written_in_a_mount_option_is_refused(self):
        odd = _TEMP / "odd,folder"
        odd.mkdir(exist_ok=True)
        with self.assertRaises(docker_workspace.DockerError):
            self.open(odd)
        with self.assertRaises(docker_workspace.DockerError):
            self.open(_TEMP / "does-not-exist")


class TheImage(Base):
    def test_a_missing_image_is_an_error_and_nothing_is_pulled(self):
        self.docker.set({"images": []})
        workspace = self.open_without_check()
        with self.assertRaises(docker_workspace.DockerError) as caught:
            docker_workspace.exec_plan(docker_workspace.read(workspace["id"]), "echo hi", True)
        self.assertEqual(caught.exception.code, "no_image")
        self.assertIn("ne télécharge jamais", str(caught.exception))
        self.assertEqual(self.docker.where("pull"), [])
        self.assertEqual(self.docker.where("run"), [])
        for call in self.docker.calls():
            self.assertNotIn("pull", call["argv"])

    def open_without_check(self):
        """A workspace opened while the image was there (the image can be removed afterwards)."""
        self.docker.set({})
        workspace = self.open()
        self.docker.set({"images": []})
        return workspace

    def test_opening_without_the_image_says_so(self):
        self.docker.set({"images": []})
        with self.assertRaises(docker_workspace.DockerError) as caught:
            self.open()
        self.assertEqual(caught.exception.code, "no_image")
        self.assertEqual(docker_workspace.listing(), [])

    def test_an_image_name_cannot_be_an_option_or_a_command(self):
        for bad in ("-v/:/host", "--privileged", "img name", "img;rm", "", "a" * 300, "img\nx"):
            with self.subTest(image=bad):
                with (
                    mock.patch.object(_m, "settings", return_value={"docker_image": bad, "docker_reseau": False}),
                    self.assertRaises(docker_workspace.DockerError) as caught,
                ):
                    self.open()
                self.assertEqual(caught.exception.code, "bad_image")
        self.assertEqual(self.docker.where("run"), [])
        for good in ("python:3.12-slim", "registry.example/team/img:1.2", "img@sha256:" + "a" * 64):
            self.assertEqual(docker_workspace.check_image_name(good), good)


class WithoutDocker(Base):
    def test_opening_a_workspace_without_docker_is_refused(self):
        self.docker.set({"info": "daemon_down"})
        with self.assertRaises(docker_workspace.DockerError) as caught:
            self.open()
        self.assertEqual(caught.exception.code, "unavailable")
        self.assertIn("ne tourne pas", str(caught.exception))
        self.assertEqual(docker_workspace.listing(), [])
        self.assertEqual(self.docker.where("run"), [])

    def test_a_command_in_a_docker_workspace_never_runs_on_the_host_when_docker_is_gone(self):
        self.open()
        self.docker.set({"info": "daemon_down"})
        docker_workspace.CACHE.clear()
        marker = PROJECT / "ran-on-the-host.txt"
        marker.unlink(missing_ok=True)
        command = (
            f"{subprocess.list2cmdline([sys.executable, '-c', 'open(' + repr(marker.name) + ', ' + repr('w') + ')'])}"
        )
        ctx = ctx_for()
        with self.assertRaises(_m.ToolError) as caught:
            change_review._call_tool("executer", {"commande": command}, ctx)
        self.assertIn("espace Docker", str(caught.exception))
        self.assertFalse(marker.exists(), "no silent fall back to the host")
        self.assertEqual(ctx["asked"], [], "no approval is asked for a command that cannot run")
        self.assertEqual(self.docker.where("exec"), [])

    def test_nothing_changes_for_a_folder_that_is_not_a_docker_workspace(self):
        self.assertIsNone(docker_workspace.for_folder(PROJECT))
        answer = change_review._call_tool("executer", {"commande": "build the-thing"}, ctx_for(agreed=False))
        self.assertIn("Refusé", answer)
        self.assertEqual(self.docker.calls(), [], "Docker is not even asked about")
        self.assertEqual(docker_workspace.listing(), [])


def ctx_for(agreed=True, asked=None, stop=None):
    asked = [] if asked is None else asked
    return {
        "accord": lambda title, detail, diff, auto=False: (asked.append(detail), agreed)[1],
        "conv": {"id": "conv-1", "messages": []},
        "stop": stop or threading.Event(),
        "asked": asked,
    }


class SamePolicyInside(Base):
    def setUp(self):
        super().setUp()
        self.workspace = self.open()

    def test_an_approved_command_runs_in_the_container(self):
        ctx = ctx_for()
        answer = change_review._call_tool("executer", {"commande": "build the-thing"}, ctx)
        self.assertEqual(ctx["asked"], ["build the-thing"], "the same approval as any command")
        self.assertIn("Code de sortie 0.", answer)
        self.assertIn("ran: sh -c build the-thing", answer)
        execs = self.docker.where("exec")
        self.assertEqual(len(execs), 1)
        container = next(iter(self.docker.containers()))
        self.assertIn(container, execs[0])
        self.assertEqual(value_after(execs[0], "--workdir"), "/work")
        self.assertEqual(execs[0][execs[0].index(container) + 1 :], ["sh", "-c", "build the-thing"])

    def test_the_exit_code_comes_back(self):
        answer = change_review._call_tool("executer", {"commande": "build FAKE_FAIL7"}, ctx_for())
        self.assertIn("Code de sortie 7.", answer)

    def test_a_refused_command_execs_nothing(self):
        ctx = ctx_for(agreed=False)
        answer = change_review._call_tool("executer", {"commande": "build the-thing"}, ctx)
        self.assertIn("Refusé par l'utilisateur", answer)
        self.assertEqual(len(ctx["asked"]), 1)
        self.assertEqual(self.docker.where("exec"), [])
        self.assertEqual(self.docker.where("run"), [], "not even a container is made for a refused command")

    def test_a_hardline_command_is_asked_even_with_the_automatic_approval(self):
        ctx = dict(ctx_for(agreed=False), auto_commandes=True)
        change_review._call_tool("executer", {"commande": "rm -rf /"}, ctx)
        self.assertEqual(ctx["asked"], ["rm -rf /"], "the policy of the host applies inside too")
        self.assertEqual(self.docker.where("exec"), [])
        self.assertEqual(self.docker.where("run"), [])

    def test_a_command_a_rule_denies_execs_nothing(self):
        from lutin import command_safety

        deny = command_safety.Decision(command_safety.DENY, "yours", None)
        with mock.patch.object(command_safety, "decide", return_value=deny):
            answer = change_review._call_tool("executer", {"commande": "build the-thing"}, ctx_for())
        self.assertIn("Refusé par une règle", answer)
        self.assertEqual(self.docker.where("exec"), [])

    def test_a_safe_read_is_the_same_whether_or_not_the_workspace_is_docker(self):
        answer = change_review._call_tool("executer", {"commande": "echo hello"}, ctx_for())
        self.assertIn("hello", answer)
        self.assertEqual(self.docker.where("exec"), [])

    def test_powershell_is_not_offered_inside_a_container(self):
        with self.assertRaises(_m.ToolError) as caught:
            change_review._call_tool("executer", {"commande": "Get-Date", "shell": "powershell"}, ctx_for())
        self.assertIn("PowerShell", str(caught.exception))
        self.assertEqual(self.docker.where("exec"), [])

    def test_a_followed_job_is_not_started_in_a_container(self):
        ctx = ctx_for()
        with self.assertRaises(_m.ToolError) as caught:
            change_review._call_tool("executer", {"commande": "build the-thing", "suivre": True}, ctx)
        self.assertIn("tâche suivie", str(caught.exception))
        self.assertEqual(self.docker.where("exec"), [])

    def test_a_timeout_kills_the_exec_and_what_it_started(self):
        with mock.patch.object(_m, "COMMAND_TIMEOUT_S", 2):
            began = time.time()
            answer = change_review._call_tool("executer", {"commande": "build FAKE_HANG"}, ctx_for())
        self.assertLess(time.time() - began, 20)
        self.assertIn("dépassé 2 s", answer)
        self.assert_killed()

    def test_a_stop_kills_the_exec_and_what_it_started(self):
        stop = threading.Event()

        def stop_once_running():
            end = time.time() + 60
            while not self.docker.beat() and time.time() < end:
                time.sleep(0.1)
            stop.set()

        threading.Thread(target=stop_once_running, daemon=True).start()
        with (
            mock.patch.object(_m, "COMMAND_TIMEOUT_S", 60),
            self.assertRaises(_m.TurnStopped),
        ):
            change_review._call_tool("executer", {"commande": "build FAKE_HANG"}, ctx_for(stop=stop))
        self.assert_killed()

    def assert_killed(self):
        execs = self.docker.where("exec")
        run = next(a for a in execs if "FAKE_HANG" in " ".join(a))
        token = next(v for v in values_after(run, "--env") if v.startswith("DW_EXEC_TOKEN="))
        kills = [a for a in execs if "/proc/" in " ".join(a)]
        self.assertEqual(len(kills), 1, "one kill script, run in the same container")
        self.assertIn(token, " ".join(kills[0]), "it looks for this exec's own processes")
        container = next(iter(self.docker.containers()))
        self.assertIn(container, run)
        self.assertIn(container, kills[0], "in the container of the exec")
        self.assertEqual(kills[0][kills[0].index(container) + 1 :][:2], ["sh", "-c"])
        before = self.docker.beat()
        time.sleep(1.0)
        self.assertEqual(self.docker.beat(), before, "the docker exec itself is dead")

    def test_each_exec_has_its_own_token(self):
        change_review._call_tool("executer", {"commande": "build one"}, ctx_for())
        change_review._call_tool("executer", {"commande": "build two"}, ctx_for())
        tokens = [value_after(a, "--env") for a in self.docker.where("exec")]
        self.assertEqual(len(set(tokens)), 2)
        self.assertTrue(all(t.startswith("DW_EXEC_TOKEN=") for t in tokens))


class Stopping(Base):
    def test_lutin_stopping_removes_its_containers_and_only_them(self):
        workspace, _run = self.create_container()
        world = self.docker.state / "world.json"
        data = json.loads(world.read_bytes().decode("utf-8"))
        data["containers"]["f66666666661"] = {"name": "somebody-elses", "labels": {}}
        data["containers"]["f66666666662"] = {"name": "other-tool", "labels": {"lutin.workspace": workspace["id"]}}
        world.write_bytes(json.dumps(data).encode("utf-8"))
        ours = [c for c in data["containers"] if not c.startswith("f666")]
        docker_workspace.stop_all()
        left = set(self.docker.containers())
        self.assertEqual(left, {"f66666666661", "f66666666662"}, "our container is gone, the others are not touched")
        self.assertEqual(docker_workspace.RUNNING, {})
        removed = list(self.docker.where("rm"))
        self.assertEqual([a[2:] for a in removed], [ours])
        self.assertTrue(
            docker_workspace.read(workspace["id"]), "the workspace itself stays: the container is made again on use"
        )

    def test_it_is_registered_to_close_with_lutin(self):
        parts = [p for p in app_context.registered() if p.name == "lutin.docker_workspace"]
        self.assertEqual(len(parts), 1)
        self.assertIsNotNone(parts[0].close)
        self.assertTrue(any(o is docker_workspace.RUNNING for o in parts[0].objects))
        self.assertTrue(any(o is docker_workspace.CACHE for o in parts[0].objects))
        workspace, _run = self.create_container()
        late = app_context.close_parts()
        self.assertEqual(late, [])
        self.assertEqual(self.docker.containers(), {})
        self.assertTrue(workspace)

    def test_stopping_with_no_container_does_not_call_docker(self):
        docker_workspace.stop_all()
        self.assertEqual(self.docker.calls(), [])


class Cleanup(Base):
    def seed(self, workspace):
        world = self.docker.state / "world.json"
        data = json.loads(world.read_bytes().decode("utf-8")) if world.is_file() else {"containers": {}, "counter": 0}
        data["containers"].update(
            {
                "a11111111111": {"name": "m1", "labels": {"lutin.owner": "lutin", "lutin.workspace": workspace["id"]}},
                "b22222222222": {"name": "x1", "labels": {}},
                "c33333333333": {"name": "x2", "labels": {"lutin.workspace": workspace["id"]}},
                "d44444444444": {
                    "name": "x3",
                    "labels": {"lutin.owner": "someone", "lutin.workspace": workspace["id"]},
                },
                "e55555555555": {"name": "x4", "labels": {"lutin.owner": "lutin", "lutin.workspace": "ffffffffffff"}},
            }
        )
        world.write_bytes(json.dumps(data).encode("utf-8"))

    def test_cleanup_touches_only_the_containers_of_its_workspaces(self):
        workspace = self.open()
        self.seed(workspace)
        report = docker_workspace.cleanup()
        self.assertEqual(report["removed"], ["a11111111111"])
        self.assertEqual(
            set(self.docker.containers()), {"b22222222222", "c33333333333", "d44444444444", "e55555555555"}
        )

    def test_the_listing_shows_only_labelled_containers(self):
        workspace = self.open()
        self.seed(workspace)
        listed = docker_workspace.containers()
        self.assertEqual(sorted(c["id"] for c in listed), ["a11111111111", "e55555555555"])
        for call in self.docker.where("ps"):
            self.assertIn("label=lutin.owner=lutin", call)

    def test_destroying_a_workspace_removes_its_container_and_its_record(self):
        workspace, _run = self.create_container()
        self.seed(workspace)
        answer = docker_workspace.destroy(workspace["id"])
        self.assertEqual(answer, {"id": workspace["id"], "destroyed": True})
        self.assertEqual(
            set(self.docker.containers()), {"b22222222222", "c33333333333", "d44444444444", "e55555555555"}
        )
        with self.assertRaises(docker_workspace.DockerError) as caught:
            docker_workspace.read(workspace["id"])
        self.assertEqual(caught.exception.code, "not_found")
        self.assertIsNone(docker_workspace.for_folder(PROJECT))
        self.assertEqual(docker_workspace.RUNNING, {})

    def test_the_record_stays_when_the_container_cannot_be_removed(self):
        workspace, _run = self.create_container()
        self.docker.set({"info": "daemon_down"})
        docker_workspace.CACHE.clear()
        with (
            mock.patch.object(docker_workspace, "_docker", return_value=(1, "", "boom")),
            self.assertRaises(docker_workspace.DockerError),
        ):
            docker_workspace.destroy(workspace["id"])
        self.assertEqual(docker_workspace.read(workspace["id"])["id"], workspace["id"])

    def test_destroying_an_ephemeral_workspace_destroys_its_docker_workspace(self):
        original = Path(tempfile.mkdtemp(prefix="lutin-docker-original-"))
        (original / "a.txt").write_bytes(b"one\n")
        self.addCleanup(shutil.rmtree, original, True)
        copy = ephemeral.open_workspace(original)
        workspace, _run = self.create_container(Path(copy["work"]))
        ephemeral.destroy(copy["id"])
        self.assertFalse(Path(copy["work"]).exists())
        with self.assertRaises(docker_workspace.DockerError):
            docker_workspace.read(workspace["id"])
        self.assertEqual(self.docker.containers(), {})

    def test_an_ephemeral_workspace_without_docker_never_asks_docker(self):
        original = Path(tempfile.mkdtemp(prefix="lutin-docker-original-"))
        (original / "a.txt").write_bytes(b"one\n")
        self.addCleanup(shutil.rmtree, original, True)
        copy = ephemeral.open_workspace(original)
        ephemeral.destroy(copy["id"])
        self.assertEqual(self.docker.calls(), [])


class Records(Base):
    def test_a_workspace_is_found_by_its_folder_and_lasts_across_a_restart(self):
        workspace = self.open()
        self.assertEqual(docker_workspace.for_folder(PROJECT)["id"], workspace["id"])
        self.assertEqual(docker_workspace.for_folder(str(PROJECT / ".." / "projet"))["id"], workspace["id"])
        self.assertIsNone(docker_workspace.for_folder(_TEMP))
        docker_workspace.RUNNING.clear()
        docker_workspace.CACHE.clear()
        self.assertEqual([w["id"] for w in docker_workspace.listing()], [workspace["id"]], "kept in the data folder")
        self.assertEqual(sorted(workspace), ["folder", "id", "label", "opened", "source"])

    def test_opening_the_same_folder_twice_gives_the_same_workspace(self):
        first = self.open()
        second = self.open()
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(docker_workspace.listing()), 1)

    def test_bad_identifiers_never_reach_the_disk(self):
        for bad in ("../x", "a/b", "", "x" * 40, None):
            with self.assertRaises(docker_workspace.DockerError):
                docker_workspace.read(bad)

    def test_the_new_settings_have_their_defaults(self):
        self.assertEqual(_m.DEFAULT_SETTINGS["docker_image"], "python:3.12-slim")
        self.assertIs(_m.DEFAULT_SETTINGS["docker_reseau"], False, "no network by default")


@unittest.skipUnless(os.environ.get("LUTIN_TEST_DOCKER") == "1", "needs a real Docker: LUTIN_TEST_DOCKER=1 (Linux CI)")
class RealDocker(unittest.TestCase):
    """A real daemon, a real container. The image is pulled by the test itself (this is the test's network use, never
    Lutin's), then Lutin runs commands inside it."""

    IMAGE = "alpine:3.20"

    @classmethod
    def setUpClass(cls):
        docker = shutil.which("docker")
        if not docker:
            raise unittest.SkipTest("no docker program")
        have = subprocess.run([docker, "image", "inspect", cls.IMAGE], capture_output=True, check=False)
        if have.returncode != 0:
            pulled = subprocess.run([docker, "pull", cls.IMAGE], capture_output=True, check=False, timeout=300)
            if pulled.returncode != 0:
                raise unittest.SkipTest("the test image cannot be pulled")
        cls.docker = docker

    def setUp(self):
        os.environ.pop("LUTIN_DOCKER_EXE", None)
        patcher = mock.patch.object(_m, "settings", return_value={"docker_image": self.IMAGE, "docker_reseau": False})
        patcher.start()
        self.addCleanup(patcher.stop)
        docker_workspace.CACHE.clear()
        self.folder = Path(tempfile.mkdtemp(prefix="lutin-real-docker-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.workspace = docker_workspace.open_workspace(self.folder)
        self.addCleanup(docker_workspace.destroy, self.workspace["id"])
        self.record = docker_workspace.read(self.workspace["id"])

    def run_inside(self, command, timeout=60):
        from lutin.tools import process

        plan = docker_workspace.exec_plan(self.record, command, True)
        return process.start_process(plan.argv, False, None, None, timeout=timeout, env=plan.env, on_kill=plan.kill)

    def test_detected(self):
        self.assertTrue(docker_workspace.detect(force=True)["available"])

    def test_runs_as_a_user_without_privileges_in_the_workspace_folder(self):
        code, output, reason = self.run_inside(
            "id -u; pwd; touch file-made-inside; cat /proc/self/status | grep CapEff"
        )
        text = output.decode()
        self.assertEqual((code, reason), (0, None), text)
        self.assertNotEqual(text.splitlines()[0], "0", "not root")
        self.assertIn("/work", text)
        self.assertIn("CapEff:	0000000000000000", text, "every capability dropped")
        self.assertTrue((self.folder / "file-made-inside").exists(), "the workspace folder is the one mounted")

    def test_no_network_and_no_write_outside_the_mount(self):
        _code, output, _reason = self.run_inside("wget -T 3 -q -O- http://1.1.1.1/ || echo no-network")
        self.assertIn(b"no-network", output)
        _code, output, _reason = self.run_inside("touch /etc/forbidden || echo read-only")
        self.assertIn(b"read-only", output)
        _code, output, _reason = self.run_inside("touch /tmp/ok && echo tmp-ok")
        self.assertIn(b"tmp-ok", output)

    def test_only_the_workspace_folder_comes_from_the_host(self):
        _code, output, _reason = self.run_inside("test ! -e /var/run/docker.sock && echo no-socket")
        self.assertIn(b"no-socket", output)
        _code, output, _reason = self.run_inside("awk 'substr($1,1,1)==\"/\" {print $2, $4}' /proc/mounts")
        mounted = dict(line.split(" ", 1) for line in output.decode().splitlines() if " " in line)
        self.assertIn("/work", mounted)
        # `--init` makes Docker mount its own small init program; it must be read-only, and it is the only other file
        allowed = {"/work", "/etc/resolv.conf", "/etc/hostname", "/etc/hosts", "/sbin/docker-init"}
        self.assertEqual(set(mounted) - allowed, set(), output)
        if "/sbin/docker-init" in mounted:
            self.assertIn("ro", mounted["/sbin/docker-init"].split(","), output)

    def test_a_timeout_leaves_nothing_running(self):
        _code, _output, reason = self.run_inside("sleep 300", timeout=3)
        self.assertEqual(reason, "delai")
        time.sleep(1)
        _code, output, _reason = self.run_inside("ps | grep 'sleep 300' | grep -v grep || echo none")
        self.assertIn(b"none", output, output.decode())

    def test_stopping_lutin_removes_the_container(self):
        self.run_inside("true")
        self.assertEqual(len(docker_workspace.containers()), 1)
        docker_workspace.stop_all()
        self.assertEqual(docker_workspace.containers(), [])


if __name__ == "__main__":
    unittest.main()
