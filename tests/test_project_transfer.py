"""The export and the import of a project (ADR 0029 point 5, decided by the maintainer on 2026-12-18): one .zip file.

Fixed here: the file holds the project's settings, the names of its secrets, its permissions and its memory (its decisions
among it) with their seals, and never a file of its folder, a conversation or the value of a secret; imported on another
machine, into a project whose id differs, the memory comes into that project with its whole history; the import is a dry
run until the request says otherwise; the target's own instructions and preset are never overwritten; the permissions
come in only when asked; a file altered, a command refused, a file that is not one or that inflates too much is refused
before anything is written.
"""

import io
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import test_projects
from test_projects import Base

from lutin import memory_store, project_permissions, project_transfer, projects, store  # noqa: E402

A = test_projects.A


class Transfer(Base):
    def setUp(self):
        super().setUp()
        self.add_site()
        projects.update(
            "site", instructions="Publier avec Hugo.", preset={"model": "qwen3:8b"}, secret_ids=["HUGO_TOKEN"]
        )
        project_permissions.grant("site", ["hugo build"], False)
        self.addCleanup(project_permissions.revoke, "site")
        self.note = memory_store.add(
            "Le site se publie le lundi", author="user", source="page", scope="project", project="site"
        )
        self.decision = memory_store.add(
            "On garde le thème sombre", author="user", source="page", scope="project", project="site", kind="decision"
        )
        (self.site / "page.md").write_text("contenu du dossier", encoding="utf-8")

    def another_machine(self, folder_id="blog"):
        """A second Lutin: its own data and a project of its own, with another id than the one exported."""
        data = Path(tempfile.mkdtemp(prefix="lutin-machine2-"))
        self.addCleanup(shutil.rmtree, data, ignore_errors=True)
        (data / "memoire").mkdir()
        (data / folder_id).mkdir()
        config = data / "config.json"
        config.write_text(
            json.dumps(
                {
                    "emplacements": {
                        "travail": str(self.main),
                        "travaux": [{"id": folder_id, "nom": "Blog", "chemin": str(data / folder_id)}],
                    }
                }
            ),
            encoding="utf-8",
        )
        store.close()
        for patch in (
            mock.patch.object(A, "DATA", data),
            mock.patch.object(A, "MEMORY", data / "memoire"),
            mock.patch.dict("os.environ", {"LUTIN_CONFIG": str(config)}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        store.connection()
        projects.sync(A.read_config())
        self.addCleanup(project_permissions.revoke, folder_id)
        return folder_id

    def test_the_file_holds_the_settings_the_memory_and_never_the_folder_or_a_conversation(self):
        data = project_transfer.export_zip("site")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(sorted(archive.namelist()), ["INSTRUCTIONS.md", "lutin-project.json", "memory.json"])
            manifest = json.loads(archive.read("lutin-project.json"))
            bundle = json.loads(archive.read("memory.json"))
            readme = archive.read("INSTRUCTIONS.md").decode("utf-8")
        self.assertEqual(
            (manifest["format"], manifest["name"], manifest["instructions"], manifest["preset"]),
            ("lutin-project", "Site", "Publier avec Hugo.", {"model": "qwen3:8b"}),
        )
        self.assertEqual(manifest["secret_names"], ["HUGO_TOKEN"], "the names only: a value is never in the file")
        self.assertEqual(manifest["permissions"], {"commands": ["hugo build"], "edits": False})
        self.assertEqual(manifest["sha256"], project_transfer._seal(manifest))
        self.assertEqual(
            sorted((m["kind"], m["text"]) for m in bundle["memories"]),
            [("decision", "On garde le thème sombre"), ("fact", "Le site se publie le lundi")],
        )
        self.assertIn("Publier avec Hugo.", readme)
        self.assertNotIn(b"contenu du dossier", data)
        self.assertTrue(project_transfer.file_name(projects.get("site")).startswith("lutin-project-Site-"))

    def test_on_another_machine_a_dry_run_writes_nothing_then_the_import_brings_everything_into_its_project(self):
        data = project_transfer.export_zip("site")
        history = memory_store.history(self.decision["id"])
        target = self.another_machine()
        dry = project_transfer.import_into(target, data)
        self.assertEqual(
            (dry["dry_run"], dry["name"], dry["instructions"], dry["preset"], dry["secret_names"]),
            (True, "Site", "set", "set", {"added": ["HUGO_TOKEN"]}),
        )
        self.assertEqual((dry["memory"]["would_import"], dry["memory"]["imported"]), (2, 0))
        self.assertEqual(projects.get(target)["instructions"], "", "a dry run writes nothing")
        self.assertEqual(memory_store.listing("project", target), [])
        done = project_transfer.import_into(target, data, dry_run=False)
        self.assertEqual((done["dry_run"], done["memory"]["imported"]), (False, 2))
        here = projects.get(target)
        self.assertEqual(
            (here["instructions"], here["preset"], here["secret_ids"]),
            ("Publier avec Hugo.", {"model": "qwen3:8b"}, ["HUGO_TOKEN"]),
        )
        moved = memory_store.get(self.decision["id"])
        self.assertEqual((moved["project"], moved["kind"]), (target, "decision"), "in the project it came into")
        versions = memory_store.history(self.decision["id"])
        self.assertEqual(len(versions), len(history))
        self.assertEqual(versions[-1]["after"]["project"], target, "a restore later stays in this project")
        self.assertEqual(project_permissions.get(target)["commands"], [], "a permission only when asked")

    def test_the_target_keeps_its_own_settings_and_a_second_import_adds_nothing(self):
        data = project_transfer.export_zip("site")
        target = self.another_machine()
        projects.update(target, instructions="Mes consignes.", preset={"model": "llama3:8b"})
        first = project_transfer.import_into(target, data, dry_run=False)
        self.assertEqual((first["instructions"], first["preset"]), ("kept", "kept"))
        self.assertEqual(
            (projects.get(target)["instructions"], projects.get(target)["preset"]),
            ("Mes consignes.", {"model": "llama3:8b"}),
            "never overwritten",
        )
        again = project_transfer.import_into(target, data, dry_run=False)
        self.assertEqual((again["memory"]["imported"], again["memory"]["identical"]), (0, 2))
        self.assertEqual(again["secret_names"], {"added": []})
        self.assertEqual(len(memory_store.listing("project", target)), 2)

    def test_the_permissions_come_in_only_when_asked_and_each_command_is_checked(self):
        data = project_transfer.export_zip("site")
        target = self.another_machine()
        done = project_transfer.import_into(target, data, dry_run=False, permissions=True)
        self.assertTrue(done["permissions"]["applied"])
        self.assertEqual(project_permissions.get(target)["commands"], ["hugo build"])
        manifest, bundle = project_transfer.read_zip(data)
        manifest["permissions"]["commands"] = ["rm -rf /"]
        refused = self.rebuilt(manifest, bundle)
        with self.assertRaises(ValueError):
            project_transfer.import_into(target, refused, dry_run=False)

    def rebuilt(self, manifest, bundle, seal=True):
        if seal:
            manifest["sha256"] = project_transfer._seal(manifest)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("lutin-project.json", json.dumps(manifest))
            archive.writestr("memory.json", json.dumps(bundle))
        return buffer.getvalue()

    def test_what_is_refused_before_anything_is_written(self):
        data = project_transfer.export_zip("site")
        target = self.another_machine()
        manifest, bundle = project_transfer.read_zip(data)
        altered = dict(manifest, instructions="Autre chose.")
        cases = {
            "altered": self.rebuilt(altered, bundle, seal=False),
            "not a zip": b"not a zip",
            "a secret in the instructions": self.rebuilt(
                dict(manifest, instructions="clé : " + test_projects.KEY), bundle
            ),
            "not a project's memory": self.rebuilt(dict(manifest), dict(bundle, scope="user")),
        }
        for name, file in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                project_transfer.import_into(target, file, dry_run=False)
        self.assertEqual(projects.get(target)["instructions"], "")
        self.assertEqual(memory_store.listing("project", target), [])
        with mock.patch.object(project_transfer, "MAX_ENTRY", 10), self.assertRaises(ValueError):
            project_transfer.import_into(target, data)
        with self.assertRaises(LookupError):
            project_transfer.import_into("nothing-here", data)


if __name__ == "__main__":
    unittest.main()
