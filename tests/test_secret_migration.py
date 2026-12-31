"""S-1 (ADR 0061, docs/v3/MIGRATION_V3.md §3): the secrets 2.2 kept in eight files go into the encrypted store.

What is fixed here: an installation of 2.2 changes nothing until the person asks; after the run no value is in clear in
the data folder, and each module reads what it read before; a run that is cut, at any step, loses nothing and is finished
by the next one; a second run changes nothing; the way back gives the files of 2.2. The values are made up when the
tests run."""

import contextlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from lutin import (
    addons,
    core,
    engines,
    github,
    mcp,
    notifications,
    sealed_store,
    secret_files,
    secret_migration,
    secret_vault,
    web_search,
)
from lutin.llamacpp_engine import config_file
from lutin.machines import registry, state


def made_up(prefix=""):
    return prefix + os.urandom(12).hex()


class Folder(unittest.TestCase):
    """A data folder as 2.2 leaves it: the shapes are those of its modules, which 3.0 still reads."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for patch in (
            mock.patch.object(core, "DATA", self.folder),
            mock.patch.object(state, "FOLDER", self.folder),
            mock.patch.dict(engines.CONTEXT, {"donnees": lambda: self.folder}),
            mock.patch.dict(os.environ, {"GITHUB_TOKEN": "", "LUTIN_SECRETS_PASSWORD": ""}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        registry.REGISTRY.update(t=0.0, d=None)
        self.addCleanup(registry.REGISTRY.update, t=0.0, d=None)
        self.addCleanup(self.store().lock)

    def store(self):
        return secret_files.store(self.folder)

    def write(self, name, data):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def fill(self):
        v = self.values = {
            "addon": made_up("ad-"),
            "env": made_up("env-"),
            "header": "Bearer " + made_up(),
            "github": made_up("ghp_"),
            "brave": made_up("br-"),
            "engine": made_up("sk-"),
            "server": made_up("srv-"),
            "ntfy": made_up("tk_"),
            "webhook": "https://hooks.example/" + made_up(),
            "machine": made_up("node-"),
            "vault": made_up("hv-"),
        }
        self.write("addons/secrets.json", {"x": {"api_key": v["addon"], "unused": ""}})
        self.write(
            "mcp.json",
            {
                "serveurs": {
                    "forge": {
                        "nom": "Forge",
                        "type": "stdio",
                        "commande": ["forge"],
                        "env": {"FORGE_KEY": v["env"]},
                        "entetes": {},
                    },
                    "web": {
                        "nom": "Web",
                        "type": "http",
                        "url": "https://x.example",
                        "env": {},
                        "entetes": {"Authorization": v["header"]},
                    },
                }
            },
        )
        self.write("github.json", {"jeton": v["github"]})
        self.write("recherche.json", {"searxng": "http://127.0.0.1:8080", "brave_cle": v["brave"], "tavily_cle": ""})
        self.write(
            "moteurs.json",
            {
                "dossier_moteurs": "D:/e",
                "openai": {"url": "https://api.example/v1", "cle": v["engine"]},
                "llamacpp": {"port": 8090, "cle_serveur": v["server"]},
            },
        )
        self.write(
            "notifications.json",
            {
                "canaux": [
                    {
                        "id": "c1",
                        "nom": "Phone",
                        "type": "ntfy",
                        "params": {"url": "https://ntfy.sh", "sujet": "s", "jeton": v["ntfy"]},
                    },
                    {"id": "c2", "nom": "Chat", "type": "webhook", "params": {"format": "json", "url": v["webhook"]}},
                ]
            },
        )
        self.write(
            "machines.json",
            [{"id": "ab" * 16, "nom": "Attic", "adresse": "http://10.0.0.2:8777", "jeton": v["machine"]}],
        )
        with mock.patch.object(sealed_store, "available", return_value=False):  # as 2.2 writes it
            secret_vault.put("DEPLOY_KEY", v["vault"])
        self.assertFalse(self.store().path.exists())

    def read_back(self):
        """What each module gives of its secrets."""
        registry.REGISTRY.update(t=0.0)
        servers = mcp.read()["serveurs"]
        config = config_file.read_config()
        channels = {c["id"]: c["params"] for c in notifications._read()}
        return {
            "addon": addons.secrets_read()["x"]["api_key"],
            "env": servers["forge"]["env"]["FORGE_KEY"],
            "header": servers["web"]["entetes"]["Authorization"],
            "github": github.github_token(),
            "brave": web_search.config()["brave_cle"],
            "engine": config["openai"]["cle"],
            "server": config["llamacpp"]["cle_serveur"],
            "ntfy": channels["c1"]["jeton"],
            "webhook": channels["c2"]["url"],
            "machine": registry.read()[0]["jeton"],
            "vault": secret_vault.values(["DEPLOY_KEY"]).get("DEPLOY_KEY"),
        }

    def in_clear(self):
        """The names of the values found as they are in a file of the data folder."""
        content = b"\n".join(p.read_bytes() for p in self.folder.rglob("*") if p.is_file())
        return sorted(name for name, value in self.values.items() if value.encode() in content)

    def snapshot(self):
        return {str(p.relative_to(self.folder)): p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}


class Migration(Folder):
    def test_nothing_changes_until_the_person_asks(self):
        self.fill()
        before = self.snapshot()
        self.assertEqual(self.read_back(), self.values)
        self.assertEqual(self.snapshot(), before)
        token = made_up("ghp_")
        github.save(token)
        self.assertEqual(
            json.loads((self.folder / "github.json").read_text("utf-8")), {"jeton": token}, "as 2.2 writes it"
        )
        self.assertFalse(self.store().path.exists())

    def test_every_value_moves_and_every_module_still_reads_it(self):
        self.fill()
        plan = secret_migration.preview(self.folder)
        self.assertEqual((plan["needed"], plan["secrets"], len(plan["files"])), (True, 11, 8))
        self.assertFalse([value for value in self.values.values() if value in repr(plan)], "a preview shows no value")
        report = secret_migration.run(self.folder)
        self.assertEqual((report["moved"], report["unreadable"]), (11, []))
        self.assertEqual(self.in_clear(), [], "nothing in clear, the backup included")
        self.assertEqual(self.read_back(), self.values)
        self.store().lock()
        self.assertEqual(self.read_back(), self.values, "the key comes back from its holder")
        kept = json.loads((self.folder / "recherche.json").read_text("utf-8"))
        self.assertEqual((kept["searxng"], kept["tavily_cle"]), ("http://127.0.0.1:8080", ""), "the rest is as it was")
        self.assertEqual(kept["brave_cle"], "lutin-secret:web_search/brave_cle", "the file keeps the name")

    def test_the_diagnostic_says_what_waits_then_what_reads_back(self):
        """`lutin doctor` (docs/v3/MIGRATION_V3.md, section 4): counts, never a name nor a value."""
        from lutin.cli import diagnostic_secrets

        self.assertEqual(diagnostic_secrets(self.folder), [], "nothing to say of an empty folder")
        self.fill()
        [(level, text)] = diagnostic_secrets(self.folder)
        self.assertEqual((level, text.split()[0]), ("attention", str(secret_migration.preview(self.folder)["secrets"])))
        secret_migration.run(self.folder)
        [(level, text)] = diagnostic_secrets(self.folder)
        self.assertEqual(level, "ok", text)
        self.assertFalse(any(value in text for value in self.values.values()))
        with mock.patch.object(sealed_store.Store, "value", lambda self, name: None):
            self.assertEqual([found[0] for found in diagnostic_secrets(self.folder)], ["ok", "erreur"])

    def test_a_second_run_changes_nothing(self):
        self.fill()
        secret_migration.run(self.folder)
        before = self.snapshot()
        self.assertFalse(secret_migration.preview(self.folder)["needed"])
        self.assertEqual(secret_migration.run(self.folder)["moved"], 0)
        self.assertEqual(self.snapshot(), before)

    def test_a_run_cut_anywhere_loses_nothing_and_is_finished_by_the_next(self):
        """The computer stops before each write in turn: every value is still read, then the next run ends the job."""
        write, cuts = sealed_store.write_private, 0
        while True:
            self.fill()
            done = []

            def cut(path, data, done=done, cuts=cuts):
                if len(done) == cuts:
                    raise KeyboardInterrupt
                done.append(path.name)
                write(path, data)

            finished = False
            with mock.patch.object(sealed_store, "write_private", cut), contextlib.suppress(KeyboardInterrupt):
                secret_migration.run(self.folder)
                finished = True
            with self.subTest(cut_before_write=cuts, written=done):
                self.store().lock()
                self.assertEqual(self.read_back(), self.values)
                secret_migration.run(self.folder)
                self.assertEqual(self.in_clear(), [])
                self.assertEqual(self.read_back(), self.values)
            if finished:
                break
            cuts += 1
            shutil.rmtree(self.folder)
            self.folder.mkdir()
            self.store().lock()
        self.assertGreaterEqual(cuts, 11, "the store, the backup, the values, the switch and the eight files")

    def test_a_disk_that_is_full_leaves_the_files_as_they_were(self):
        self.fill()
        before = self.snapshot()
        with (
            mock.patch.object(sealed_store.Store, "change", side_effect=OSError(28, "No space left on device")),
            self.assertRaises(OSError),
        ):
            secret_migration.run(self.folder)
        after = self.snapshot()
        self.assertEqual({name: after[name] for name in before}, before)
        self.assertEqual(self.read_back(), self.values)

    def test_a_secret_of_another_account_stays_where_it_is_and_is_said(self):
        self.fill()
        old = json.loads((self.folder / "secret_vault.json").read_text("utf-8"))
        old["secrets"]["LOST"] = {"dpapi": "bm90IGhlcmU=", "updated": 1}
        self.write("secret_vault.json", old)
        report = secret_migration.run(self.folder)
        self.assertEqual((report["moved"], report["unreadable"]), (11, ["LOST"]))
        kept = json.loads((self.folder / "secret_vault.json").read_text("utf-8"))["secrets"]
        self.assertEqual(kept, {"LOST": {"dpapi": "bm90IGhlcmU=", "updated": 1}})
        listed = {item["name"]: item["readable"] for item in secret_vault.listing()}
        self.assertEqual(listed, {"DEPLOY_KEY": True, "LOST": False})
        self.assertFalse(secret_migration.preview(self.folder)["needed"], "it is not proposed again for that one")
        secret_vault.put("LOST", "typed again")
        self.assertEqual(secret_vault.values(["LOST"]), {"LOST": "typed again"})
        self.assertTrue(secret_vault.delete("LOST"))
        self.assertEqual(secret_vault.names(), ["DEPLOY_KEY"])


class TheWayBack(Folder):
    def test_undo_gives_the_files_of_2_2_with_what_changed_since(self):
        self.fill()
        secret_migration.run(self.folder)
        self.values["github"] = made_up("ghp_")
        github.save(self.values["github"])
        done = secret_migration.undo(self.folder)
        self.assertEqual(done["restored"], 11)
        self.assertFalse(self.store().path.exists())
        self.assertTrue((self.folder / done["store"]).exists(), "set aside, not deleted")
        with mock.patch.object(sealed_store, "available", return_value=False):  # 2.2 knows no store
            self.assertEqual(self.read_back(), self.values)
        self.assertNotIn(secret_files.MARK, "".join(p.read_text("utf-8") for p in self.folder.glob("*.json")))

    def test_the_zip_gives_the_files_back_byte_for_byte(self):
        self.fill()
        before = self.snapshot()
        report = secret_migration.run(self.folder)
        self.assertEqual([item["name"] for item in secret_migration.backups(self.folder)], [report["backup"]])
        done = secret_migration.restore(self.folder, self.folder / "sauvegardes" / report["backup"])
        self.assertEqual(len(done["files"]), 8)
        after = self.snapshot()
        self.assertEqual({name: after[name] for name in before}, before)
        self.assertEqual(self.read_back(), self.values)

    def test_a_store_that_does_not_open_undoes_nothing(self):
        self.fill()
        secret_migration.run(self.folder)
        before = self.snapshot()
        self.store().lock()
        with mock.patch.object(sealed_store.Store, "_held_key", return_value=None), self.assertRaises(ValueError):
            secret_migration.undo(self.folder)
        self.assertEqual(self.snapshot(), before)


class AfterTheMigration(Folder):
    def test_a_new_installation_never_writes_a_value_in_clear(self):
        token = made_up("ghp_")
        github.save(token)
        self.values = {"github": token, "key": made_up("br-")}
        web_search.save(brave_cle=self.values["key"])
        self.assertEqual(self.in_clear(), [])
        self.assertEqual((github.github_token(), web_search.config()["brave_cle"]), (token, self.values["key"]))
        github.save("")
        self.assertEqual(self.store().names("github/"), [], "removed from the store too")
        web_search.save(brave_cle="")
        self.assertEqual(self.store().names(), [])

    def test_what_is_removed_from_a_file_leaves_the_store(self):
        self.fill()
        secret_migration.run(self.folder)
        mcp.remove("web")
        self.assertEqual(self.store().names("mcp/"), ["mcp/forge/env/FORGE_KEY"])
        self.assertEqual(mcp.read()["serveurs"]["forge"]["env"], {"FORGE_KEY": self.values["env"]})

    def test_a_locked_store_reads_as_no_secret_and_keeps_the_marks(self):
        self.fill()
        secret_migration.run(self.folder)
        self.store().lock()
        with mock.patch.object(sealed_store.Store, "_held_key", return_value=None):
            self.assertEqual(github.github_token(), "")
            mcp.set_value("forge", actif=False)
            web_search.save(searxng="http://127.0.0.1:9090")
            with self.assertRaises(ValueError):
                github.save(made_up("ghp_"))
            with self.assertRaises(addons.AddonError):
                addons.secrets_write({"x": {"api_key": "a new one"}})
        self.store().lock()
        self.assertEqual(self.read_back(), self.values, "nothing was lost while it was locked")
        self.assertFalse(mcp.read()["serveurs"]["forge"]["actif"])

    def test_a_mark_typed_as_a_value_points_at_nothing_else(self):
        self.fill()
        secret_migration.run(self.folder)
        typed = "lutin-secret:github/token"
        mcp.set_value("forge", env={"FORGE_KEY": typed})
        self.assertEqual(mcp.read()["serveurs"]["forge"]["env"]["FORGE_KEY"], typed, "a text like another")


if __name__ == "__main__":
    unittest.main()
