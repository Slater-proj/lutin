"""Diagnostics of followed jobs, ephemeral workspaces and Docker workspaces (lutin.workspace_doctor, OBS-004).

Fixed here, with a fake `docker` program and hand-written records (no real Docker, no git, no process started): each
group's state and size; every leftover kind (a job whose state was never closed, an output without a state, a damaged
record, an ephemeral workspace whose original is gone or whose copy is missing, a folder without a record, a Docker
record whose folder is gone, a container with Lutin's labels and no record); Docker is asked nothing when there is
nothing to look for and only reads when it is asked (`ps`, `info`); nothing is removed or changed (the data folder is the
same after); nothing personal (no command, no folder) is in the report; `lutin doctor` prints the lines.
"""

import contextlib
import io
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-ws-doctor-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import docker_workspace, ephemeral, followed_jobs, workspace_doctor  # noqa: E402
from fake_docker_program import FakeDocker  # noqa: E402

SECRET_COMMAND = "make-the-secret-thing --token abc"
NOW = time.mktime(time.strptime("2026-12-05T12:00:00", "%Y-%m-%dT%H:%M:%S"))


def snapshot(root):
    """Every file under `root` with its size and modification time: what a read-only diagnostic must leave alone."""
    return sorted(
        (str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns) for p in Path(root).rglob("*") if p.is_file()
    )


class Base(unittest.TestCase):
    def setUp(self):
        for folder in (followed_jobs.folder(), ephemeral.folder(), docker_workspace.folder(), _TEMP / "originals"):
            shutil.rmtree(folder, ignore_errors=True)
        self.docker = FakeDocker()
        patcher = mock.patch.dict(os.environ, {"LUTIN_DOCKER_EXE": str(self.docker.exe)})
        patcher.start()
        self.addCleanup(patcher.stop)
        docker_workspace.CACHE.clear()
        self.addCleanup(shutil.rmtree, self.docker.state, True)

    def job(self, ident, ended=None, pid=999999, log=b"output", command=SECRET_COMMAND, state=True):
        folder = followed_jobs.folder()
        folder.mkdir(parents=True, exist_ok=True)
        if state:
            record = {
                "id": ident,
                "command": command,
                "folder": str(_TEMP / "secret-folder"),
                "conversation": "c1",
                "pid": pid,
                "started": NOW - 100,
                "ended": ended,
                "exit": 0 if ended else None,
                "reason": None,
                "timeout": 3600,
            }
            (folder / f"{ident}.json").write_bytes(json.dumps(record).encode("utf-8"))
        if log is not None:
            (folder / f"{ident}.log").write_bytes(log)

    def workspace(self, ident, original=True, work=True, opened="2026-12-01T12:00:00", files=None):
        original_folder = _TEMP / "originals" / ident
        if original:
            original_folder.mkdir(parents=True, exist_ok=True)
        work_folder = ephemeral.folder() / ident / "work"
        if work:
            work_folder.mkdir(parents=True, exist_ok=True)
            for name, size in (files or {"a.txt": 10, "sub/b.txt": 32}).items():
                (work_folder / name).parent.mkdir(parents=True, exist_ok=True)
                (work_folder / name).write_bytes(b"x" * size)
        ephemeral._write(
            {
                "id": ident,
                "original": str(original_folder),
                "work": str(work_folder),
                "label": "private label",
                "opened": opened,
                "fingerprints": {},
                "kind": "copy",
                "branch": "",
            }
        )

    def docker_record(self, ident, folder_present=True, source="project"):
        folder = _TEMP / "originals" / ("docker-" + ident)
        if folder_present:
            folder.mkdir(parents=True, exist_ok=True)
        base = docker_workspace.folder()
        base.mkdir(parents=True, exist_ok=True)
        record = {
            "id": ident,
            "folder": str(folder),
            "source": source,
            "label": "private",
            "opened": "2026-12-01T12:00:00",
        }
        (base / f"{ident}.json").write_bytes(json.dumps(record).encode("utf-8"))


class Jobs(Base):
    def test_states_counts_and_sizes(self):
        self.job("j-finished", ended=NOW - 10, log=b"x" * 2048)
        self.job("j-running", pid=4242, log=b"y" * 100)
        report = workspace_doctor.jobs(alive=lambda pid: pid == 4242, now=NOW)
        self.assertEqual((report["count"], report["running"], report["finished"], report["lost"]), (2, 1, 1, 0))
        self.assertEqual(report["log_bytes"], 2148)
        states = {item["id"]: item["state"] for item in report["items"]}
        self.assertEqual(states, {"j-finished": "finished", "j-running": "running"})
        self.assertEqual(report["leftovers"], [])
        self.assertEqual({i["id"]: i["seconds"] for i in report["items"]}["j-finished"], 90.0)

    def test_a_job_whose_state_was_never_closed_and_whose_process_is_gone_is_lost(self):
        self.job("j-lost", pid=777)
        report = workspace_doctor.jobs(alive=lambda pid: False, now=NOW)
        self.assertEqual(report["lost"], 1)
        self.assertEqual(report["leftovers"], [{"kind": "lost", "id": "j-lost"}])

    def test_an_output_without_a_state_and_a_damaged_state_are_leftovers(self):
        self.job("j-orphan", state=False, log=b"abc")
        self.job("j-damaged", log=b"")
        (followed_jobs.folder() / "j-damaged.json").write_bytes(b"{not json")
        report = workspace_doctor.jobs(alive=lambda pid: False, now=NOW)
        self.assertEqual(
            sorted((x["kind"], x["id"]) for x in report["leftovers"]),
            [("log_without_state", "j-orphan"), ("unreadable_state", "j-damaged")],
        )
        self.assertEqual(report["log_bytes"], 3, "the orphan output is counted in the space")

    def test_nothing_personal_is_reported(self):
        self.job("j-one", ended=NOW - 1)
        shown = json.dumps(workspace_doctor.jobs(alive=lambda pid: False, now=NOW))
        for private in (SECRET_COMMAND, "secret-folder", "c1"):
            self.assertNotIn(private, shown)

    def test_no_jobs_folder_is_an_empty_report(self):
        report = workspace_doctor.jobs(now=NOW)
        self.assertEqual((report["count"], report["items"], report["leftovers"]), (0, [], []))

    def test_process_alive_checks_without_signalling(self):
        self.assertTrue(workspace_doctor.process_alive(os.getpid()))
        for bad in (0, -5, "x", None):
            self.assertFalse(workspace_doctor.process_alive(bad), bad)


class Ephemeral(Base):
    def test_a_workspace_has_its_size_and_age(self):
        self.workspace("aaaa1111", opened="2026-11-01T12:00:00")
        report = workspace_doctor.ephemeral_workspaces(now=NOW)
        self.assertEqual(report["bytes"], 42, "the total is the sum of the copies")
        (item,) = report["items"]
        self.assertEqual((item["bytes"], item["size_complete"], item["age_days"]), (42, True, 34))
        self.assertEqual((item["original_present"], item["work_present"], item["kind"]), (True, True, "copy"))

    def test_the_original_gone_and_the_copy_missing(self):
        self.workspace("bbbb2222", original=False)
        self.workspace("cccc3333", work=False)
        report = workspace_doctor.ephemeral_workspaces(now=NOW)
        self.assertEqual(
            sorted((x["kind"], x["id"]) for x in report["leftovers"]),
            [("original_gone", "bbbb2222"), ("work_missing", "cccc3333")],
        )

    def test_a_folder_without_a_record_and_a_damaged_record(self):
        (ephemeral.folder() / "dddd4444" / "work").mkdir(parents=True)
        self.workspace("eeee5555")
        (ephemeral.folder() / "eeee5555" / "meta.json").write_bytes(b"[1")
        report = workspace_doctor.ephemeral_workspaces(now=NOW)
        self.assertEqual(
            sorted((x["kind"], x["id"]) for x in report["leftovers"]),
            [("folder_without_record", "dddd4444"), ("unreadable_record", "eeee5555")],
        )

    def test_a_healthy_workspace_has_no_leftover_and_the_report_holds_nothing_personal(self):
        self.workspace("ffff6666")
        report = workspace_doctor.ephemeral_workspaces(now=NOW)
        self.assertEqual(report["leftovers"], [])
        shown = json.dumps(report)
        for private in ("private label", "originals", "a.txt"):
            self.assertNotIn(private, shown)

    def test_the_size_is_a_lower_bound_past_the_limit_and_links_are_not_followed(self):
        for n in range(6):
            (_TEMP / "big").mkdir(exist_ok=True)
            (_TEMP / "big" / f"f{n}").write_bytes(b"x")
        size, complete = workspace_doctor.folder_size(_TEMP / "big", limit=3)
        self.assertFalse(complete)
        self.assertLessEqual(size, 3)
        shutil.rmtree(_TEMP / "big")
        outside = _TEMP / "outside"
        outside.mkdir(exist_ok=True)
        (outside / "huge").write_bytes(b"x" * 1000)
        inside = _TEMP / "inside"
        shutil.rmtree(inside, ignore_errors=True)
        inside.mkdir()
        (inside / "own").write_bytes(b"x" * 5)
        try:
            os.symlink(outside, inside / "link", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic link on this system")
        self.assertEqual(workspace_doctor.folder_size(inside), (5, True))

    def test_a_junction_is_not_followed_either(self):
        folder = _TEMP / "with-junction"
        shutil.rmtree(folder, ignore_errors=True)
        (folder / "link").mkdir(parents=True)
        (folder / "link" / "huge").write_bytes(b"x" * 1000)
        (folder / "own").write_bytes(b"x" * 5)
        with mock.patch.object(ephemeral, "_is_junction", lambda path: path.name == "link"):
            self.assertEqual(workspace_doctor.folder_size(folder), (5, True))


class Docker(Base):
    def test_nothing_to_look_for_asks_docker_nothing(self):
        with mock.patch.dict(os.environ, {"LUTIN_DOCKER_EXE": str(_TEMP / "no-such-docker")}):
            report = workspace_doctor.docker()
        self.assertEqual((report["available"], report["reason"], report["count"]), (False, "no_cli", 0))
        self.assertIsNone(report["containers"])
        self.assertEqual(self.docker.calls(), [])

    def test_a_record_with_its_container_state_and_size(self):
        self.docker_record("0123456789ab")
        self.docker.set(
            {
                "containers": {
                    "abc000000001": {
                        "name": "n1",
                        "labels": {"lutin.owner": "lutin", "lutin.workspace": "0123456789ab"},
                        "state": "exited",
                        "size": "12kB (virtual 120MB)",
                    }
                }
            }
        )
        report = workspace_doctor.docker()
        self.assertEqual((report["available"], report["count"], report["leftovers"]), (True, 1, []))
        (item,) = report["items"]
        self.assertEqual(
            item["containers"], [{"id": "abc000000001", "state": "exited", "size": "12kB (virtual 120MB)"}]
        )

    def test_a_container_without_a_record_and_a_record_whose_folder_is_gone(self):
        self.docker_record("0123456789ab", folder_present=False)
        self.docker.set(
            {
                "containers": {
                    "abc000000009": {
                        "name": "n9",
                        "labels": {"lutin.owner": "lutin", "lutin.workspace": "ffffffffffff"},
                    }
                }
            }
        )
        report = workspace_doctor.docker()
        self.assertEqual(
            sorted((x["kind"], x["id"]) for x in report["leftovers"]),
            [("container_without_record", "abc000000009"), ("folder_gone", "0123456789ab")],
        )

    def test_only_containers_with_lutins_labels_are_looked_at(self):
        self.docker_record("0123456789ab")
        self.docker.set({"containers": {"abc00000000a": {"name": "other", "labels": {"app": "x"}}}})
        self.assertEqual(workspace_doctor.docker()["containers"], [])

    def test_a_daemon_that_is_down_gives_no_container_list_and_says_why(self):
        self.docker_record("0123456789ab")
        self.docker.set({"info": "daemon_down"})
        report = workspace_doctor.docker()
        self.assertEqual((report["available"], report["reason"], report["containers"]), (False, "daemon_down", None))
        self.assertIsNone(report["items"][0]["containers"])

    def test_docker_is_only_read(self):
        self.docker_record("0123456789ab")
        self.docker.set(
            {"containers": {"abc00000000b": {"name": "n", "labels": {"lutin.owner": "lutin", "lutin.workspace": "x"}}}}
        )
        workspace_doctor.docker()
        words = {call["argv"][0] for call in self.docker.calls()}
        self.assertLessEqual(words, {"info", "ps"}, "no run, rm or exec")
        self.assertTrue(self.docker.where("ps"), "it did list the containers")

    def test_the_report_holds_no_folder_or_label(self):
        self.docker_record("0123456789ab")
        shown = json.dumps(workspace_doctor.docker())
        for private in ("originals", "private"):
            self.assertNotIn(private, shown)


class Whole(Base):
    def populate(self):
        self.job("j-lost")
        self.workspace("bbbb2222", original=False)
        self.docker_record("0123456789ab", folder_present=False)

    def test_diagnose_counts_the_leftovers_and_changes_nothing(self):
        self.populate()
        before = snapshot(_TEMP / "donnees")
        report = workspace_doctor.diagnose(alive=lambda pid: False, now=NOW)
        self.assertEqual(report["leftovers"], 3)
        self.assertEqual(snapshot(_TEMP / "donnees"), before, "a diagnostic changes nothing")

    def test_a_lot_of_job_output_is_worth_a_warning(self):
        self.job("j-big", ended=NOW - 1, log=b"x" * 50)
        with mock.patch.object(workspace_doctor, "JOBS_WARN_BYTES", 10):
            lines = workspace_doctor.lines(workspace_doctor.diagnose(now=NOW))
        self.assertEqual(lines[0][0], "attention")
        self.assertEqual(workspace_doctor.lines(workspace_doctor.diagnose(now=NOW))[0][0], "info")

    def test_the_lines_for_doctor(self):
        self.populate()
        lines = workspace_doctor.lines(workspace_doctor.diagnose(alive=lambda pid: False, now=NOW))
        text = "\n".join(f"{level} {line}" for level, line in lines)
        self.assertIn("Tâches suivies : 1", text)
        self.assertIn("Espaces éphémères : 1", text)
        self.assertIn("Espaces Docker : 1", text)
        self.assertIn("attention Tâche suivie j-lost", text)
        self.assertIn("attention Espace éphémère bbbb2222 : le dossier d'origine", text)
        self.assertIn("attention Espace Docker 0123456789ab : son dossier", text)
        self.assertTrue(all(level in ("info", "attention") for level, _ in lines))

    def test_nothing_to_report_is_no_line(self):
        with mock.patch.dict(os.environ, {"LUTIN_DOCKER_EXE": str(_TEMP / "no-such-docker")}):
            self.assertEqual(workspace_doctor.lines(workspace_doctor.diagnose(now=NOW)), [])

    def test_the_command_prints_them_after_the_other_findings(self):
        from lutin.cli import doctor

        self.populate()
        out = io.StringIO()
        with (
            mock.patch.object(doctor, "context", lambda: ({"donnees": str(_TEMP / "donnees")}, {})),
            mock.patch.object(doctor, "diagnostic", lambda *a: [("info", "first")]),
            mock.patch.object(doctor, "diagnostic_base", lambda *a: [("info", "second")]),
            mock.patch.object(doctor.hardware, "detect", lambda: None),
            mock.patch.object(doctor.ollama_client, "Ollama", lambda: None),
            mock.patch("lutin.docker_doctor.diagnose", lambda: [("info", "third")]),
            mock.patch.object(workspace_doctor, "process_alive", lambda pid: False),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(doctor.command_doctor(None), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual([line.strip() for line in lines[:3]], ["first", "second", "third"])
        self.assertTrue(any("Tâche suivie j-lost" in line for line in lines[3:]))


if __name__ == "__main__":
    unittest.main()
