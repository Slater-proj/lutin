"""`/api/v1/backup` (docs/modernization/PARITY.md, item 3) on the real server of tests/test_api_v1.py (level « network »), with its temporary folders.

A conversation is saved in the archive, changed, then the archive is restored: it comes back as it was, through the store (ADR 0017). Downloading
and restoring need the right to configure; a paired phone may only see where the data is."""

import http.client
import io
import json
import os
import shutil
import unittest
import zipfile
from datetime import datetime
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import (  # noqa: E402
    goals,
    heartbeats,
    memory_store,
    mission,
    projects,
    recipes,
    scheduled_tasks,
    storage,
    task_tree,
)

A = V.A


def setUpModule():
    V.setUpModule()


def raw(method, path, data=None, who=None):
    connection = http.client.HTTPConnection("127.0.0.1", V.PORT, timeout=30)
    headers = dict({"Host": "127.0.0.1:%d" % V.PORT}, **(V.OWNER if who is None else who))
    if data is not None:
        headers["Content-Type"] = "application/zip"
    connection.request(method, path, body=data, headers=headers)
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response.status, dict(response.getheaders()), body


class Backup(unittest.TestCase):
    def setUp(self):
        projects.put_back([{"id": "pump", "name": "Pump"}])

    def test_where_the_data_is(self):
        status, answer = V.call("GET", "/api/v1/backup/where", V.DEVICE)
        self.assertEqual((status, sorted(answer)), (200, ["backups", "config", "data", "memory"]))
        self.assertEqual(answer["data"], str(A.DATA))

    def test_a_backup_is_downloaded_then_restored(self):
        c = A.conv_new()
        c["titre"] = "Avant la sauvegarde"
        A.conv_write(c)
        self.addCleanup(lambda: A.conv_delete(c["id"]))
        status, headers, archive = raw("GET", "/api/v1/backup")
        self.assertEqual(status, 200, archive[:200])
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            self.assertIn(
                "donnees/conversations/%s.json" % c["id"],
                z.namelist(),
                "the conversations of the store are in the archive",
            )
            self.assertEqual(
                json.loads(z.read("donnees/conversations/%s.json" % c["id"]))["titre"], "Avant la sauvegarde"
            )
        c["titre"] = "Changée après"
        A.conv_write(c)
        status, _, body = raw("POST", "/api/v1/backup/restore", archive)
        answer = json.loads(body)
        self.assertEqual((status, answer["restart_needed"]), (200, True), answer)
        self.assertGreater(answer["files"], 0)
        self.assertEqual(
            A.conv_read(c["id"])["titre"], "Avant la sauvegarde", "the conversation is back as it was in the archive"
        )
        self.assertTrue(answer["kept_before"], "the state before the restore is kept in a zip of its own")

    def test_a_restore_never_changes_who_may_enter(self):
        path = A.config_path()
        before = path.read_bytes() if path.is_file() else None
        self.addCleanup(lambda: path.write_bytes(before) if before is not None else path.unlink(missing_ok=True))
        cfg = A.read_config()
        cfg.update(securite=dict(vars(A.SECURITY), proxy_ips=[]), admin_a_distance=True, verifier_maj=True)
        A.write_config(cfg)
        archive = raw("GET", "/api/v1/backup", who=V.DEVICE)[2]
        self.assertIs(json.loads(raw("POST", "/api/v1/backup/restore", archive)[2])["access_kept"], False, "the same")
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(archive)) as given, zipfile.ZipFile(out, "w") as z:
            for name in given.namelist():
                data = given.read(name)
                if name == "config/config.json":
                    other = json.loads(data)
                    other["securite"].update(niveau="proxy", proxy_ips=["203.0.113.7"], proxy_admins=["someone"])
                    data = json.dumps(dict(other, admin_a_distance=False, verifier_maj=False)).encode()
                z.writestr(name, data)
        # a paired device the remote administration lets configure: PATCH /access refuses it, a restore gives no more
        self.assertEqual(V.call("PATCH", "/api/v1/access", V.DEVICE, {"level": "local"})[0], 403)
        status, _, body = raw("POST", "/api/v1/backup/restore", out.getvalue(), who=V.DEVICE)
        self.assertEqual((status, json.loads(body)["access_kept"]), (200, True), body)
        now = A.read_config()
        self.assertEqual((now["securite"], now["admin_a_distance"]), (cfg["securite"], True))
        self.assertFalse(now["verifier_maj"], "the rest of the configuration is back")

    def test_the_memory_of_the_projects_comes_back_on_an_empty_machine(self):
        """MEMOIRE.md lists the latest notes of the person only: what a project knows was in no backup."""
        project = "pump"
        projects.update(project, instructions="Always answer in rhyme.", preset={"mode": "discussion"})
        self.addCleanup(projects.update, project, instructions="", preset={})
        known = memory_store.add(
            "The pump turns at 3,000 rpm.", author="user", source="chat", scope="project", project=project
        )["id"]
        notes = [
            memory_store.add("Note number %d of the person" % n, author="user", source="chat")["id"] for n in range(45)
        ]
        forgotten = memory_store.add(
            "The pump is red.", author="user", source="chat", scope="project", project=project
        )["id"]
        memory_store.forget(forgotten, author="user", source="chat")
        archive = raw("GET", "/api/v1/backup")[2]
        before = {ident: memory_store.get(ident) for ident in (known, forgotten, *notes)}

        def emptied(connection):
            for table in ("memories", "memory_versions"):
                connection.execute("DELETE FROM " + table)
            connection.execute("UPDATE projects SET instructions = '', preset = '{}'")

        memory_store._transaction(emptied)
        (A.MEMORY / "MEMOIRE.md").unlink()
        status, _, body = raw("POST", "/api/v1/backup/restore", archive)
        answer = json.loads(body)
        self.assertEqual((status, answer["memories_problem"]), (200, ""))
        self.assertGreaterEqual(answer["memories"], 47)
        memory_store.absorb()  # what the next reading of MEMOIRE.md does: nothing twice, nothing forgotten
        self.assertEqual({ident: memory_store.get(ident) for ident in before}, before)
        texts = [m["text"] for m in memory_store.listing("user")]
        self.assertEqual(len(texts), len(set(texts)))
        self.assertEqual(sorted(v["version"] for v in memory_store.history(forgotten)), [1, 2], "with its history")
        back = projects.get(project)
        self.assertEqual((back["instructions"], back["preset"]), ("Always answer in rhyme.", {"mode": "discussion"}))
        self.assertEqual(json.loads(raw("POST", "/api/v1/backup/restore", archive)[2])["memories"], 0, "once")

    def test_a_memory_changed_since_stays_as_it_is(self):
        ident = memory_store.add(
            "The valve opens at 2 bar.", author="user", source="chat", scope="project", project="pump"
        )["id"]
        archive = raw("GET", "/api/v1/backup")[2]
        memory_store.change(ident, author="user", source="chat", text="The valve opens at 3 bar.")
        raw("POST", "/api/v1/backup/restore", archive)
        self.assertEqual(memory_store.get(ident)["text"], "The valve opens at 3 bar.")

    def test_a_damaged_memory_does_not_undo_the_rest(self):
        c = A.conv_new()
        A.conv_write(c)
        self.addCleanup(A.conv_delete, c["id"])
        memory_store.add("The motor is new.", author="user", source="chat", scope="project", project="pump")
        source, out = zipfile.ZipFile(io.BytesIO(raw("GET", "/api/v1/backup")[2])), io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name in source.namelist():
                data = source.read(name)
                z.writestr(name, data.replace(b"The motor is new", b"The motor is old") if "memoires" in name else data)
        status, _, body = raw("POST", "/api/v1/backup/restore", out.getvalue())
        answer = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(answer["memories_problem"])
        self.assertGreater(answer["files"], 0)

    def test_a_note_added_since_the_backup_stays(self):
        """The file of the archive does not list it: that was read as « removed by hand », and the note was forgotten."""
        path = A.MEMORY / "MEMOIRE.md"
        memory_store.add("The garden is behind the house.", author="user", source="chat")
        path.write_text("# Rules of the backup\n" + path.read_text("utf-8") + "\n## Mine\nBy hand.\n", encoding="utf-8")
        archive = raw("GET", "/api/v1/backup")[2]
        since = memory_store.add("The well is dry since Monday.", author="user", source="chat")["id"]
        path.write_text(path.read_text("utf-8").replace("Rules of the backup", "Other rules"), encoding="utf-8")
        self.assertEqual(raw("POST", "/api/v1/backup/restore", archive)[0], 200)
        memory_store.absorb()
        self.assertEqual(memory_store.get(since)["status"], "active")
        text = path.read_text("utf-8")
        self.assertTrue(text.startswith("# Rules of the backup\n"), "what the person wrote is the one of the backup")
        self.assertTrue(text.endswith("\n## Mine\nBy hand.\n"), text)
        self.assertIn("The well is dry since Monday.", text)

    def test_an_older_archive_gives_back_the_notes_of_its_file(self):
        """An archive without the memories of the store (2.1 and before): its notes are in MEMOIRE.md only."""
        source, out = zipfile.ZipFile(io.BytesIO(raw("GET", "/api/v1/backup")[2])), io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name in source.namelist():
                if name.startswith("donnees/memoires/"):
                    continue
                data = source.read(name)
                if name == "memoire/MEMOIRE.md":
                    data = b"# Old\n\n## Notes de l'assistant\n- 2025-03-02 : The attic is insulated.\n"
                z.writestr(name, data)
        raw("POST", "/api/v1/backup/restore", out.getvalue())
        found = [m for m in memory_store.listing("user") if m["text"] == "The attic is insulated."]
        self.assertEqual([m["created"] for m in found], ["2025-03-02"])

    def test_a_file_held_by_another_program_does_not_stop_the_restore(self):
        c = A.conv_new()
        A.conv_write(dict(c, titre="In the archive"))
        self.addCleanup(A.conv_delete, c["id"])
        A.write_memory("CONTEXTE.md", "profile of the backup")
        archive = raw("GET", "/api/v1/backup")[2]
        A.conv_write(dict(c, titre="Changed"))
        A.write_memory("CONTEXTE.md", "profile of today")
        real = storage.replace_file

        def held(source, target, attempts=40):
            if str(target).endswith("CONTEXTE.md"):
                raise PermissionError(13, "held")
            return real(source, target, attempts)

        with mock.patch.object(storage, "replace_file", held):
            status, _, body = raw("POST", "/api/v1/backup/restore", archive)
        answer = json.loads(body)
        self.assertEqual((status, answer.get("files_blocked")), (200, ["memoire/CONTEXTE.md"]), answer)
        self.assertEqual(A.conv_read(c["id"])["titre"], "In the archive")
        self.assertEqual(A.read_memory("CONTEXTE.md"), "profile of today")
        self.assertEqual(list(A.MEMORY.glob("*.restauration")), [])

    def test_a_file_dated_before_1980_is_saved_too(self):
        path = A.MEMORY / "old.md"
        path.write_text("an old note", encoding="utf-8")
        self.addCleanup(path.unlink)
        os.utime(path, (0, 0))
        status, _, archive = raw("GET", "/api/v1/backup")
        self.assertEqual(status, 200, archive[:200])
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            self.assertEqual(z.read("memoire/old.md"), b"an old note")

    def work(self):
        """One of each: a task about to run, a mission and a goal at work, a heartbeat that is on, a recipe."""
        folder = A.read_config()["dossiers_travail"][0]["id"] if A.read_config().get("dossiers_travail") else ""
        c = A.conv_new()
        A.conv_write(c)
        self.addCleanup(A.conv_delete, c["id"])
        task = scheduled_tasks.add(
            "News", "Read the news", "", [], trigger="intervalle", interval=60, missed="une_fois"
        )
        scheduled_tasks.modify(task["id"], cree="2026-01-01T00:00:00", derniere_etat="nouvel_essai", essai_a="x")
        with mission.LOCK:
            m = {"id": "0a1b2c3d", "nom": "Night", "cahier": "Do it", "travail": folder, "dossier": "x"}
            helper = dict(m, id="0a1b2c3e", etat="en_cours", equipe="t")
            done = dict(m, id="0a1b2c3f", etat="terminee", end_reason="done")
            mission._write([*mission.read(), dict(m, etat="en_cours", lance=True), helper, done])
        goal = task_tree.create(
            "Garden", "Plan it", extra={"kind": "goal", "criteria": ["Done"], "budget": {"hours": 1, "cycles": 1}}
        )
        beat = heartbeats.create(c["id"], enabled=True)
        recipe = recipes.save({"name": "weekly-note", "goal": "Write the note"})
        self.addCleanup(self.empty)
        return task, goal, beat, recipe

    def empty(self):
        scheduled_tasks._write([])
        mission._write([])
        heartbeats._write([])
        for goal in goals.read():
            goals.remove(task_tree.row_id(goal))
        shutil.rmtree(recipes.folder(), ignore_errors=True)

    def test_the_work_comes_back_paused(self):
        task, goal, beat, recipe = self.work()
        archive = raw("GET", "/api/v1/backup")[2]
        self.empty()
        answer = json.loads(raw("POST", "/api/v1/backup/restore", archive)[2])
        self.assertEqual(answer["work_problem"], "")
        self.assertEqual(
            answer["work"],
            {"scheduled_tasks": 1, "missions": 2, "goals": 1, "heartbeats": 1, "recipes": 1, "creations": 0},
        )
        back = scheduled_tasks.read()[0]
        self.assertEqual((back["id"], back["actif"], back["derniere_etat"]), (task["id"], False, "interrompue"))
        self.assertIsNone(scheduled_tasks.due(back, datetime.now()))
        on = scheduled_tasks.modify(task["id"], actif=True)
        self.assertIsNone(scheduled_tasks.due(on, datetime.now()), "the months it slept are not caught up")
        self.assertFalse(scheduled_tasks.retry_due(on, datetime.now()))
        self.assertEqual({m["id"]: m["etat"] for m in mission.read()}, {"0a1b2c3d": "pause", "0a1b2c3f": "terminee"})
        self.assertFalse(mission.find("0a1b2c3d")["lance"])
        self.assertFalse(mission.one_step(), "nothing starts alone")
        self.assertEqual(goals.find(task_tree.row_id(goal))["state"], "paused")
        kept = heartbeats.read()[0]
        self.assertEqual((kept["id"], kept["enabled"], kept["state"]), (beat["id"], False, "paused"))
        self.assertEqual(recipes.load("weekly-note"), recipe)
        self.assertEqual(
            goals.action(task_tree.row_id(goal), "resume")["state"], "pending", "one click starts it again"
        )
        again = json.loads(raw("POST", "/api/v1/backup/restore", archive)[2])
        self.assertEqual(sum(again["work"].values()), 0, "once")
        self.assertEqual(goals.find(task_tree.row_id(goal))["state"], "pending", "what is here stays as it is")

    def test_a_recipe_that_changed_since_goes_to_its_history(self):
        self.work()
        archive = raw("GET", "/api/v1/backup")[2]
        recipes.save({"name": "weekly-note", "goal": "Write another note"})
        answer = json.loads(raw("POST", "/api/v1/backup/restore", archive)[2])
        self.assertEqual(answer["work"]["recipes"], 1)
        self.assertEqual(
            (recipes.load("weekly-note")["goal"], recipes.load("weekly-note")["version"]), ("Write the note", 3)
        )
        old = json.loads((recipes.folder() / "history" / "weekly-note.v2.json").read_text("utf-8"))
        self.assertEqual(old["goal"], "Write another note")

    def test_a_damaged_list_leaves_the_others_alone(self):
        self.work()
        source, out = zipfile.ZipFile(io.BytesIO(raw("GET", "/api/v1/backup")[2])), io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name in source.namelist():
                data = source.read(name)
                if name.endswith("work/mission.json"):
                    data = b"{}"
                if name.endswith("work/scheduled.json"):
                    data = json.dumps([{"id": "../../x"}, 3, *json.loads(data)]).encode()
                z.writestr(name, data)
        self.empty()
        answer = json.loads(raw("POST", "/api/v1/backup/restore", out.getvalue())[2])
        self.assertTrue(answer["work_problem"])
        self.assertEqual(
            (answer["work"]["missions"], answer["work"]["scheduled_tasks"], answer["work"]["goals"]), (0, 1, 1)
        )

    def test_downloading_and_restoring_need_the_right_to_configure(self):
        self.assertEqual(
            raw("GET", "/api/v1/backup", who=V.DEVICE)[0],
            403,
            "an archive holds every conversation: not for a paired phone",
        )
        self.assertEqual(raw("POST", "/api/v1/backup/restore", b"PK", who=V.DEVICE)[0], 403)
        status, _, body = raw("POST", "/api/v1/backup/restore", b"not a zip")
        self.assertEqual(
            (status, json.loads(body)["error"]["code"]),
            (400, "invalid_request"),
            "checked whole before anything is written",
        )


if __name__ == "__main__":
    unittest.main()
