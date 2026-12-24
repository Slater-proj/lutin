import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

import context  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import next_version  # noqa: E402
import check_catalog  # noqa: E402
from lutin import model_catalog  # noqa: E402

CAT = model_catalog.load()


class VerifyCatalogue(unittest.TestCase):
    def test_everything_exists(self):
        missing, uncertain = check_catalog.disparus(CAT, self.published())
        self.assertEqual((missing, uncertain), ([], []))

    @staticmethod
    def published(without=""):
        """The registry and Hugging Face with every file the catalog gives, but `without`."""
        there = [p["fichier"] for m in CAT["modeles"] for p in m.get("precisions", []) if p["fichier"] != without]
        listing = json.dumps([{"path": path} for path in there]).encode()
        return lambda url, h=None: (200, {}, listing if "huggingface.co" in url else b"")

    def test_a_file_that_left_its_repository_is_reported(self):
        apart = next(m for m in CAT["modeles"] if m.get("hors_ollama"))
        gone = apart["precisions"][0]["fichier"]
        missing, uncertain = check_catalog.disparus(CAT, self.published(without=gone))
        self.assertEqual((missing, uncertain), ([(apart["id"], f"fichier absent : {gone}")], []))

    def test_a_removed_model_is_reported_but_not_a_network_outage(self):
        def http(url, h=None):
            if "/qwen3/manifests/8b" in url:
                return 404, {}, b""
            if "/gpt-oss/" in url:
                raise OSError("hors ligne")
            if "/llama3.2/" in url:
                return 503, {}, b""
            return 200, {}, b""

        missing, uncertain = check_catalog.disparus(CAT, http)
        self.assertEqual([m[0] for m in missing], ["qwen3:8b"])
        self.assertTrue({"gpt-oss:20b", "llama3.2:3b"} <= {i[0] for i in uncertain})


class NextVersion(unittest.TestCase):
    def test_last_stable_tag_is_the_highest(self):
        self.assertEqual(
            next_version.derniere_etiquette(["v0.1.0", "v0.10.2", "v0.9.9", "v1.0.0-rc1", "foo", "release-3"]),
            (0, 10, 2),
        )
        self.assertIsNone(next_version.derniere_etiquette([]))
        self.assertIsNone(next_version.derniere_etiquette(["v1.0", "latest"]))

    def test_level_by_commits(self):
        n = next_version.niveau_de_changement
        self.assertEqual(n(["fix: une faute"]), "correctif")
        self.assertEqual(n(["docs: readme", "chore: nettoyage"]), "correctif")
        self.assertEqual(n(["Merge pull request #4 from x/y"]), "correctif")
        self.assertEqual(n(["fix: a", "feat: b", "docs: c"]), "mineur")
        self.assertEqual(n(["feat(ui): bouton"]), "mineur")
        self.assertEqual(n(["feat!: nouveau format"]), "majeur")
        self.assertEqual(n(["refactor(api)!: renommage"]), "majeur")
        self.assertEqual(n(["feat: x\n\nBREAKING CHANGE: ancien format supprimé"]), "majeur")
        self.assertEqual(n(["fix: a", "feat!: b"]), "majeur", "une rupture l'emporte sur le reste")
        self.assertEqual(n([]), "correctif")

    def test_next_version(self):
        s = next_version.suivante
        self.assertEqual(s(None, "majeur"), (0, 1, 0), "première publication")
        self.assertEqual(
            s((0, 3, 1), "majeur"), (0, 4, 0), "tant que la majeure est 0, une rupture ne fait qu'une mineure"
        )
        self.assertEqual(s((1, 2, 3), "majeur"), (2, 0, 0))
        self.assertEqual(s((1, 2, 3), "mineur"), (1, 3, 0))
        self.assertEqual(s((1, 2, 3), "correctif"), (1, 2, 4))

    def test_release_and_rc_calculation(self):
        c = next_version.calcul
        r = c(["v0.2.0"], ["feat: a"], "release")
        self.assertEqual((r["version"], r["etiquette"], r["publier"], r["base"]), ("0.3.0", "v0.3.0", "true", "0.2.0"))
        self.assertEqual(
            c(["v0.2.0"], ["fix: a"], "release", etiquettes_de_head=["v0.2.0"])["publier"],
            "false",
            "HEAD déjà publié : rien à faire",
        )
        self.assertEqual(c([], ["feat: a"], "release")["version"], "0.1.0")
        rc = c(["v0.2.0"], ["fix: a"], "rc", branche="Feature/Ma_Branche-2", numero=17)
        self.assertEqual(
            (rc["version"], rc["etiquette"], rc["publier"]),
            ("0.2.1rc17+feature.ma.branche.2", "", "true"),
            "une candidate n'a jamais d'étiquette",
        )

    def test_versions_valid_for_pip(self):
        """The versions produced are real PEP 440 versions (pip accepts them)."""
        import re

        pep440 = re.compile(r"^\d+\.\d+\.\d+(rc\d+)?(\+[a-z0-9]+(\.[a-z0-9]+)*)?$")
        for v in (
            next_version.calcul(["v1.0.0"], ["fix: a"], "release")["version"],
            next_version.calcul([], [], "rc", "é/ç--x", 3)["version"],
            next_version.calcul(["v0.1.0"], ["feat: a"], "rc", "///", 1)["version"],
        ):
            self.assertRegex(v, pep440)

    def test_with_a_real_git_repository(self):
        with tempfile.TemporaryDirectory() as d:

            def git(*a):
                return subprocess.run(
                    [
                        "git",
                        "-c",
                        "safe.directory=*",
                        "-c",
                        "user.name=t",
                        "-c",
                        "user.email=t@t",
                        "-c",
                        "commit.gpgsign=false",
                        *list(a),
                    ],
                    cwd=d,
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout

            def version(*extra):
                r = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).resolve().parent.parent / "tools" / "next_version.py"),
                        *list(extra),
                    ],
                    cwd=d,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(r.returncode, 0, r.stderr)
                return dict(line.split("=", 1) for line in r.stdout.splitlines())

            git("init", "-q", "-b", "main")
            git("commit", "-q", "--allow-empty", "-m", "feat: début")
            self.assertEqual(version("--mode", "release")["version"], "0.1.0")
            git("tag", "v0.1.0")
            self.assertEqual(version("--mode", "release")["publier"], "false", "HEAD est déjà l'étiquette v0.1.0")
            git("commit", "-q", "--allow-empty", "-m", "fix: une correction")
            self.assertEqual(version("--mode", "release")["version"], "0.1.1")
            git("commit", "-q", "--allow-empty", "-m", "feat: une fonction")
            r = version("--mode", "release")
            self.assertEqual((r["version"], r["etiquette"], r["publier"]), ("0.2.0", "v0.2.0", "true"))
            rc = version("--mode", "rc", "--branche", "ma-branche", "--numero", "9")
            self.assertEqual((rc["version"], rc["etiquette"]), ("0.2.0rc9+ma.branche", ""))
            self.assertNotIn("v0.2.0", git("tag", "--list"), "le calcul ne crée aucune étiquette")
            # Release channel (ADR 0004): with the file in the repository, main publishes pre-releases of the target and never a « latest » version
            (Path(d) / "tools").mkdir()
            (Path(d) / "tools" / "release_channel.json").write_text(
                '{"channel": "alpha", "target": "1.0.0"}', encoding="utf-8"
            )
            r = version("--mode", "release")
            self.assertEqual(
                (r["version"], r["etiquette"], r["prerelease"], r["publier"]), ("1.0.0a1", "v1.0.0a1", "true", "true")
            )
            git("tag", "v1.0.0a1")
            self.assertEqual(
                version("--mode", "release")["publier"], "false", "HEAD already carries the pre-release tag"
            )
            git("commit", "-q", "--allow-empty", "-m", "fix: next")
            self.assertEqual(version("--mode", "release")["version"], "1.0.0a2")
            self.assertEqual(
                version("--mode", "rc", "--branche", "modernization", "--numero", "4")["version"],
                "1.0.0.dev4+modernization",
            )
            (Path(d) / "tools" / "release_channel.json").write_text("{not json", encoding="utf-8")
            broken = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve().parent.parent / "tools" / "next_version.py"),
                    "--mode",
                    "release",
                ],
                cwd=d,
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                (broken.returncode, broken.stdout),
                (2, ""),
                "an unreadable channel file stops the release instead of publishing a stable version by accident",
            )


class ReleaseChannel(unittest.TestCase):
    """What `main` publishes is decided by tools/release_channel.json (docs/adr/0004-release-cadence.md)."""

    ALPHA: ClassVar = {"channel": "alpha", "target": "1.0.0"}

    def test_without_a_file_nothing_changes(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(next_version.lire_canal(Path(d) / "absent.json"), {"channel": "stable", "target": ""})
        r = next_version.calcul(["v0.50.3"], ["fix: a"], "release")
        self.assertEqual((r["version"], r["prerelease"]), ("0.50.4", "false"))

    def test_pre_releases_are_numbered_per_phase_and_never_stable(self):
        c = next_version.calcul
        self.assertEqual(
            c(["v0.50.3"], ["feat: a"], "release", canal=self.ALPHA)["version"],
            "1.0.0a1",
            "the target, whatever the commits say",
        )
        r = c(["v0.50.3", "v1.0.0a1", "v1.0.0a7", "v0.9.0a9", "v1.0.0b2"], ["fix: a"], "release", canal=self.ALPHA)
        self.assertEqual(
            (r["version"], r["etiquette"], r["prerelease"], r["base"]),
            ("1.0.0a8", "v1.0.0a8", "true", "0.50.3"),
            "pre-release tags never become the base",
        )
        self.assertEqual(
            c(["v0.50.3", "v1.0.0a7"], [], "release", canal={"channel": "beta", "target": "1.0.0"})["version"],
            "1.0.0b1",
        )
        self.assertEqual(
            c(["v0.50.3", "v1.0.0b3"], [], "release", canal={"channel": "rc", "target": "1.0.0"})["version"], "1.0.0rc1"
        )
        self.assertEqual(
            c(["v0.50.3"], [], "release", canal=self.ALPHA, etiquettes_de_head=["v1.0.0a1"])["publier"], "false"
        )

    def test_the_stable_channel_reaches_the_target_then_counts_as_usual(self):
        stable = {"channel": "stable", "target": "1.0.0"}
        r = next_version.calcul(["v0.50.3", "v1.0.0rc2"], ["fix: a"], "release", canal=stable)
        self.assertEqual((r["version"], r["prerelease"]), ("1.0.0", "false"))
        self.assertEqual(
            next_version.calcul(["v0.50.3", "v1.0.0"], ["fix: a"], "release", canal=stable)["version"], "1.0.1"
        )

    def test_a_stable_line_already_published_takes_fixes_only(self):
        # After 2.0.0, main is the 2.0 line: a fix or a dependency bump publishes 2.0.1; a new feature or a breaking change
        # would publish 2.1.0 or 3.0.0 from main's code, beside the 2.1 line of its own branch: refused, the target says.
        stable = {"channel": "stable", "target": "2.0.0"}
        tags = ["v2.0.0rc2", "v2.0.0", "v2.1.0rc1"]
        c = next_version.calcul
        self.assertEqual(c(tags, ["chore(deps): bump python", "fix: a"], "release", canal=stable)["version"], "2.0.1")
        for message in ("feat: a", "fix!: a", "fix: a\n\nBREAKING CHANGE: b"):
            with self.assertRaises(ValueError, msg=message):
                c(tags, ["fix: z", message], "release", canal=stable)
        raised = c(tags, ["feat: a"], "release", canal={"channel": "stable", "target": "2.1.0"})
        self.assertEqual(raised["version"], "2.1.0", "raising the target publishes the new line")
        candidate = c(tags, ["feat: a"], "rc", branche="lutin/v2.0", numero=3, canal=stable)
        self.assertTrue(candidate["version"].startswith("2.1.0"), "a candidate on a branch is never refused")

    def test_a_target_already_published_is_an_error_not_a_guess(self):
        with self.assertRaises(ValueError):
            next_version.calcul(["v1.0.0"], ["fix: a"], "release", canal=self.ALPHA)

    def test_branch_candidates_sort_below_every_pre_release(self):
        rc = next_version.calcul(["v0.50.3"], ["fix: a"], "rc", branche="modernization", numero=12, canal=self.ALPHA)
        self.assertEqual((rc["version"], rc["etiquette"], rc["prerelease"]), ("1.0.0.dev12+modernization", "", "false"))
        self.assertRegex(rc["version"], r"^\d+\.\d+\.\d+\.dev\d+\+[a-z0-9.]+$")

    def test_a_wrong_file_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "release_channel.json"
            for wrong in (
                '{"channel": "alpha"}',
                '{"channel": "nightly", "target": "1.0.0"}',
                '{"channel": "beta", "target": "1.0"}',
                "[]",
                "{not json",
            ):
                f.write_text(wrong, encoding="utf-8")
                with self.assertRaises(ValueError, msg=wrong):
                    next_version.lire_canal(f)
            f.write_text('{"channel": "rc", "target": "2.1.0"}', encoding="utf-8")
            self.assertEqual(next_version.lire_canal(f), {"channel": "rc", "target": "2.1.0"})

    def test_the_release_channel_is_valid_and_pre_releases_never_take_latest(self):
        """The channel file of the repository reads (stable or a pre-release phase, with a target), and a pre-release never takes :latest."""
        canal = next_version.lire_canal(Path(__file__).resolve().parent.parent / "tools" / "release_channel.json")
        self.assertIn(canal["channel"], ("stable", *next_version.PHASES))
        self.assertRegex(canal["target"], r"^\d+\.\d+\.\d+$")
        workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("prerelease: ${{ needs.version.outputs.prerelease == 'true' }}", workflow)
        self.assertIn(
            'if [ "${{ steps.v.outputs.prerelease }}" = "true" ]',
            workflow,
            "a pre-release never takes the Docker tag :latest",
        )


class NetworkPath(unittest.TestCase):
    """A network path loses its leading backslash when it goes through the JSON of a small model: Lutin gives it back to the command."""

    def test_the_network_path_of_the_request_is_restored_in_the_command(self):
        from lutin import core  # noqa: F401  (before tools: otherwise a circular import)
        from lutin import tools

        BS = chr(92)
        unc = BS * 2 + "NAS" + BS + "Partage" + BS + "Dossier" + BS + "sorties"
        request = "dis-moi ce qu'il y a ici " + unc
        self.assertEqual(tools.repair_unc("dir " + unc[1:], request), "dir " + unc, "un antislash perdu est rendu")
        self.assertEqual(tools.repair_unc("dir " + unc, request), "dir " + unc, "déjà correct : inchangé")
        drive_path = "dir C:" + BS + "NAS" + BS + "Partage" + BS + "Dossier" + BS + "sorties"
        self.assertEqual(tools.repair_unc(drive_path, request), drive_path, "un chemin de lecteur n'est jamais touché")
        self.assertEqual(
            tools.repair_unc("dir " + unc[1:], "bonjour"),
            "dir " + unc[1:],
            "la demande ne parle d'aucun chemin réseau : rien n'est deviné",
        )


class ReservedData(unittest.TestCase):
    def test_the_assistant_neither_reads_nor_writes_the_data_folder(self):
        """Tokens, notification channels and keys live in the data folder: even if it is in the project, the read tool refuses it."""
        from lutin import core
        from lutin import tools

        with tempfile.TemporaryDirectory() as t:
            root, data_folder = Path(t).resolve(), Path(t).resolve() / "donnees"
            data_folder.mkdir()
            (data_folder / "notifications.json").write_text("{}", encoding="utf-8")
            (root / "ok.txt").write_text("x", encoding="utf-8")
            before = (core.ROOT, core.DATA)
            core.ROOT, core.DATA = root, data_folder
            try:
                self.assertEqual(tools.safe_path("ok.txt"), root / "ok.txt")
                for writing in (False, True):
                    with self.assertRaises(core.ToolError):
                        tools.safe_path("donnees/notifications.json", writing)
                with self.assertRaises(core.ToolError):
                    tools.safe_path("donnees")
            finally:
                core.ROOT, core.DATA = before


class StopTree(unittest.TestCase):
    def test_stopping_a_tree_on_windows_reads_no_pipe(self):
        """A pipe created for taskkill can be inherited by a program another thread starts at that moment: reading it then waits for that
        program to end (a connector removal hung for good, and with it the screen). Nothing is captured, and the wait is bounded."""
        from unittest import mock

        from lutin.tools import process

        with mock.patch.object(process.os, "name", "nt"), mock.patch.object(process.subprocess, "run") as run:
            process.kill_tree(123)
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["taskkill", "/F", "/T", "/PID", "123"])
        self.assertNotIn("capture_output", kwargs)
        self.assertIs(kwargs.get("stdout"), subprocess.DEVNULL)
        self.assertIs(kwargs.get("stderr"), subprocess.DEVNULL)
        self.assertTrue(kwargs.get("timeout"))


if __name__ == "__main__":
    unittest.main()
