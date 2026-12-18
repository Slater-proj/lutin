"""The store of secrets (ADR 0046, decided by the maintainer on 2026-12-18).

What is fixed here: a value is sealed with DPAPI on Windows (never in clear in the file) and kept in a file only its
owner reads elsewhere; a value is never given back, only its name, date and last four characters; a name must be an
environment variable that neither the system nor Lutin reads; a command run in a conversation of a project gets the
secrets that project lists, as variables, and the model reads their name in place of their value (a command waited
for, a followed job, a Docker workspace, where the value is never on the command line); the model is told the names,
never a value; the backup and the project export carry no value, and the names a project lists that the store lacks
are said.
"""

import io
import os
import re
import sys
import time
import unittest
import zipfile
from unittest import mock

import test_projects
from test_projects import Base

from lutin import backup, docker_workspace, followed_jobs, project_transfer, projects, secret_vault, tools  # noqa: E402

A = test_projects.A
# drawn when the test runs: no key-like text in the repository (gitleaks reads it)
VALUE = "hv-" + os.urandom(12).hex()
SHOW = "import os; print('token=' + os.environ.get('HUGO_TOKEN', 'absent'))"


class Store(Base):
    def test_a_value_is_never_given_back_and_never_in_clear_on_windows(self):
        secret_vault.put("HUGO_TOKEN", "  " + VALUE + "\n")
        listed = secret_vault.listing()
        self.assertEqual([item["name"] for item in listed], ["HUGO_TOKEN"])
        self.assertNotIn("end", listed[0], "the last characters are the configurator's view only")
        self.assertEqual(secret_vault.listing(ends=True)[0]["end"], VALUE[-4:])
        self.assertNotIn(VALUE, repr(secret_vault.listing(ends=True)))
        self.assertEqual(secret_vault.values(["HUGO_TOKEN"]), {"HUGO_TOKEN": VALUE}, "kept without the spaces around")
        raw = secret_vault.path().read_bytes()
        if os.name == "nt":
            self.assertEqual(secret_vault.protection(), "dpapi")
            self.assertNotIn(VALUE.encode(), raw, "sealed for this Windows account")
            self.assertTrue(listed[0]["readable"])
        else:
            self.assertEqual(secret_vault.protection(), "plain")
            self.assertEqual(secret_vault.path().stat().st_mode & 0o777, 0o600, "readable by its owner only")
        self.assertEqual(list(secret_vault.path().parent.glob("*.tmp")), [], "no file left half written")
        secret_vault.put("HUGO_TOKEN", "other-" + VALUE)
        self.assertEqual(secret_vault.values(["HUGO_TOKEN"])["HUGO_TOKEN"], "other-" + VALUE, "replaced")
        self.assertTrue(secret_vault.delete("HUGO_TOKEN"))
        self.assertFalse(secret_vault.delete("HUGO_TOKEN"))
        self.assertEqual(secret_vault.listing(), [])

    @unittest.skipUnless(os.name == "nt", "DPAPI is Windows' own")
    def test_a_value_sealed_for_another_account_is_said_unreadable(self):
        secret_vault.put("HUGO_TOKEN", VALUE)
        with mock.patch.object(secret_vault, "_dpapi", side_effect=OSError(13, "DPAPI")):
            listed = secret_vault.listing(ends=True)
            self.assertEqual((listed[0]["readable"], listed[0]["end"]), (False, ""))
            self.assertEqual(secret_vault.values(["HUGO_TOKEN"]), {}, "a value it cannot open is not given")

    def test_names_and_values_refused(self):
        for name in (
            "PATH",
            "path",
            "LUTIN_TOKEN",
            "LD_PRELOAD",
            "PYTHONPATH",
            "GIT_ASKPASS",
            "1TOKEN",
            "MY-TOKEN",
            "",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                secret_vault.put(name, VALUE)
        for value in ("abc", "x" * (secret_vault.MAX_VALUE + 1), "two\nlines", "nul\x00inside", 1234):
            with self.subTest(value=str(value)[:10]), self.assertRaises(ValueError):
                secret_vault.put("HUGO_TOKEN", value)
        self.assertFalse(secret_vault.path().exists(), "nothing written for a refusal")

    def test_the_mask_shows_the_name_in_place_of_the_value(self):
        given = {"SHORT": VALUE[:8], "LONG": VALUE}
        self.assertEqual(
            secret_vault.mask(f"a {VALUE} b {VALUE[:8]}", given), "a [secret: LONG] b [secret: SHORT]", "longest first"
        )
        self.assertEqual(secret_vault.mask("nothing", {}), "nothing")


class InAProject(Base):
    def setUp(self):
        super().setUp()
        self.add_site()
        secret_vault.put("HUGO_TOKEN", VALUE)
        secret_vault.put("OTHER_TOKEN", "o-" + VALUE)
        projects.update("site", secret_ids=["HUGO_TOKEN", "GONE_TOKEN"])
        self.project = "site"
        patch = mock.patch("lutin.project_permissions.project_of", lambda ctx: self.project)
        patch.start()
        self.addCleanup(patch.stop)

    def run_tool(self, command, follow=False):
        ctx = {
            "accord": lambda *args, **kwargs: True,
            "auto_commandes": False,
            "conv": {"id": "conv-1", "messages": []},
            "stop": None,
            "tour": {"id": "t", "conversation": "conv-1", "fichiers": {}},
        }
        with mock.patch.object(A, "ROOT", self.site):
            return tools.run_tool(command, ctx, follow=follow)

    def command(self):
        return f'"{sys.executable}" -c "{SHOW}"'

    def test_a_command_of_the_project_gets_its_secrets_and_the_model_reads_their_name(self):
        answer = self.run_tool(self.command())
        self.assertIn("token=[secret: HUGO_TOKEN]", answer)
        self.assertNotIn(VALUE, answer)
        self.assertEqual(
            secret_vault.for_project("site"), {"HUGO_TOKEN": VALUE}, "a name the store lacks gives nothing"
        )

    def test_a_conversation_outside_the_project_gets_no_secret(self):
        self.project = ""
        self.assertIn("token=absent", self.run_tool(self.command()))
        self.project = "travail"  # the main folder's project lists none
        self.assertIn("token=absent", self.run_tool(self.command()))

    def test_a_followed_job_shows_the_name_in_place_of_the_value(self):
        answer = self.run_tool(self.command(), follow=True)
        ident = re.search(r"j-[0-9a-f]{10}", answer).group(0)
        self.assertEqual(followed_jobs.read(ident)["secret_names"], ["HUGO_TOKEN"], "its names kept")
        self.assertNotIn(VALUE.encode(), followed_jobs._state_path(ident).read_bytes(), "never a value")
        deadline = time.time() + 30
        # until its watcher is done too (it reads the end of the output once the command has ended)
        while (ident in followed_jobs.RUNNING or followed_jobs.read(ident)["ended"] is None) and time.time() < deadline:
            time.sleep(0.1)
        self.assertIn("token=[secret: HUGO_TOKEN]", followed_jobs.tail(ident))
        self.assertNotIn(VALUE, followed_jobs.tail(ident))
        self.assertNotIn(VALUE, followed_jobs.tool(ident, "etat", {"conv": {"id": "conv-1"}}))

    def test_a_docker_workspace_gets_the_name_on_its_command_line_and_the_value_in_its_environment(self):
        with (
            mock.patch.object(docker_workspace, "ensure_container", return_value="c-1"),
            mock.patch.object(docker_workspace, "docker_exe", return_value="docker"),
        ):
            plan = docker_workspace.exec_plan({"id": "w"}, "env", True, secret_env={"HUGO_TOKEN": VALUE})
        self.assertIn("HUGO_TOKEN", plan.argv)
        self.assertNotIn(VALUE, " ".join(plan.argv))
        self.assertEqual(plan.argv[plan.argv.index("HUGO_TOKEN") - 1], "--env")
        self.assertEqual(plan.env["HUGO_TOKEN"], VALUE)

    def test_the_model_reads_the_names_never_a_value(self):
        block = projects.instructions_block("site", self.site)
        self.assertIn("HUGO_TOKEN", block)
        self.assertNotIn("GONE_TOKEN", block, "a name the store lacks is not offered")
        self.assertNotIn("OTHER_TOKEN", block, "a secret the project does not list is not offered")
        self.assertNotIn(VALUE, block)
        self.assertNotIn("HUGO_TOKEN", projects.instructions_block("travail", self.main))

    def test_the_backup_and_the_export_carry_no_value_and_the_missing_names_are_said(self):
        target = self.data / "backup.zip"
        folders = {"config": str(self.config.parent), "donnees": str(self.data), "memoire": str(self.data / "memoire")}
        backup.export(folders, target)
        with zipfile.ZipFile(target) as archive:
            self.assertFalse([name for name in archive.namelist() if secret_vault.FILE in name])
            self.assertFalse(any(VALUE.encode() in archive.read(name) for name in archive.namelist()))
        data = project_transfer.export_zip("site")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertFalse(any(VALUE.encode() in archive.read(name) for name in archive.namelist()))
        self.assertEqual(secret_vault.missing(), [{"name": "GONE_TOKEN", "projects": ["Site"]}])
        secret_vault.path().unlink()  # restored on another machine: the store is not in the backup
        self.assertEqual([item["name"] for item in secret_vault.missing()], ["GONE_TOKEN", "HUGO_TOKEN"])


if __name__ == "__main__":
    unittest.main()
