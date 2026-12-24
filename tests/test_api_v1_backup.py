"""`/api/v1/backup` (docs/modernization/PARITY.md, item 3) on the real server of tests/test_api_v1.py (level « network »), with its temporary folders.

A conversation is saved in the archive, changed, then the archive is restored: it comes back as it was, through the store (ADR 0017). Downloading
and restoring need the right to configure; a paired phone may only see where the data is."""

import http.client
import io
import json
import unittest
import zipfile

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import memory_store, projects  # noqa: E402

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
