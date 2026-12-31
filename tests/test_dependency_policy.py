"""ADR 0053: the dependencies are admitted, pinned, hashed, licensed and old enough, and a program says so."""

import datetime
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from lutin import locked_requirements
from lutin.cli import update

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check_package  # noqa: E402
import dependency_policy as policy  # noqa: E402

HASH = "--hash=sha256:" + "a" * 64
FILES = (
    policy.RUNTIME_LOCK,
    policy.DEV_LOCK,
    policy.POLICY,
    policy.NPM_LOCK,
    "frontend/package.json",
    "pyproject.toml",
    "src/lutin/web/lib/mermaid.min.js",
)


def wheel(folder, name="demo", licence="MIT", extra=(), lock=None):
    """A small wheel written by hand: nothing is downloaded in these tests."""
    file = Path(folder) / f"{name}-1.0-py3-none-any.whl"
    with zipfile.ZipFile(file, "w") as z:
        z.writestr(f"{name}-1.0.dist-info/METADATA", f"Metadata-Version: 2.4\nName: {name}\nVersion: 1.0\n{licence}\n")
        for path in extra:
            z.writestr(path, "")
        if lock is not None:
            z.writestr(locked_requirements.IN_THE_WHEEL, lock)
    return file


class Repository(unittest.TestCase):
    def test_the_repository_follows_its_own_policy(self):
        self.assertEqual(policy.check(), [])


class Copy(unittest.TestCase):
    """Each rule, broken on a copy of the files the policy reads."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in FILES:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.root / name)

    def edit(self, name, change):
        file = self.root / name
        data = json.loads(file.read_text(encoding="utf-8"))
        change(data)
        file.write_text(json.dumps(data), encoding="utf-8")

    def assert_problem(self, text):
        found = policy.check(self.root)
        self.assertTrue(any(text in line for line in found), f"{text!r} not in {found}")

    def declare(self, *names):
        file = self.root / "pyproject.toml"
        lines = file.read_text(encoding="utf-8").splitlines()
        at = next(i for i, line in enumerate(lines) if line.startswith("dependencies = "))
        end = next(i for i in range(at, len(lines)) if "]" in lines[i])
        lines[at : end + 1] = ["dependencies = " + json.dumps(list(names))]
        file.write_text("\n".join(lines), encoding="utf-8")

    def test_a_python_dependency_must_be_locked_and_admitted(self):
        self.declare("Made_Up.package>=1")
        self.assert_problem("made-up-package is not in")
        self.assert_problem("made-up-package is not admitted")

    def test_an_admission_says_why_and_carries_an_allowed_licence(self):
        self.edit(policy.POLICY, lambda d: d["npm"]["svelte"].update(need="", licence="MIT"))
        self.assert_problem("svelte says nothing about need")
        self.edit(policy.POLICY, lambda d: d["npm"]["svelte"].update(need="x", licence="AGPL-3.0-only"))
        self.assert_problem("licence AGPL-3.0-only is not allowed")

    def test_an_npm_package_is_pinned_and_admitted(self):
        self.edit("frontend/package.json", lambda d: d["dependencies"].update(svelte="^5.0.0", other="1.0.0"))
        self.assert_problem("svelte is not pinned")
        self.assert_problem("other is not admitted")

    def test_an_npm_package_comes_from_the_registry_with_its_hash_and_no_install_script(self):
        def spoil(d):
            d["packages"]["node_modules/svelte"].update(
                resolved="https://example.invalid/svelte.tgz", integrity="", license="GPL-3.0", hasInstallScript=True
            )

        self.edit(policy.NPM_LOCK, spoil)
        for text in ("does not come from the npm registry", "no SHA-512", "licence GPL-3.0", "install script"):
            self.assert_problem(text)

    def test_a_vendored_file_is_the_one_that_was_admitted(self):
        (self.root / "src/lutin/web/lib/mermaid.min.js").write_text("changed", encoding="utf-8")
        self.assert_problem("is not the file that was admitted")

    def test_the_cooldown_and_the_withdrawn_versions(self):
        now = datetime.datetime(2026, 12, 23, tzinfo=datetime.UTC)
        self.edit(policy.NPM_LOCK, lambda d: d.update(packages={"node_modules/svelte": {"version": "5.0.0"}}))
        (self.root / policy.DEV_LOCK).write_text(f"old==1.0 {HASH}\nyoung==2.0 {HASH}\n", encoding="utf-8")
        (self.root / policy.RUNTIME_LOCK).write_text(f"gone==3.0 {HASH}\n", encoding="utf-8")

        def read(url):
            if "npmjs" in url:
                return {"time": {"5.0.0": "2026-01-01T00:00:00.000Z"}, "versions": {"5.0.0": {}}}
            day = "2026-12-20" if "young" in url else "2026-11-01"
            return {"urls": [{"upload_time_iso_8601": day + "T00:00:00Z"}], "info": {"yanked": "gone" in url}}

        found = policy.online(self.root, now, read)
        self.assertEqual(len(found), 2, found)
        self.assertIn("gone 3.0 was withdrawn", found[0])
        self.assertIn("young 2.0 is 3 days old", found[1])
        self.edit(policy.POLICY, lambda d: d["cooldown_exceptions"].update({"young==2.0": "security fix"}))
        self.assertEqual(len(policy.online(self.root, now, read)), 1)

    def test_the_list_of_what_is_shipped(self):
        (self.root / policy.RUNTIME_LOCK).write_text(f"demo==1.0 {HASH}\n", encoding="utf-8")
        bom = policy.sbom("3.0.0", self.root)
        references = [c["bom-ref"] for c in bom["components"]]
        self.assertIn("pkg:pypi/demo@1.0", references)
        self.assertTrue(any(r.startswith("pkg:npm/svelte@") for r in references))
        self.assertTrue(any(r.startswith("pkg:npm/mermaid@") for r in references))
        self.assertFalse(any(r.startswith("pkg:npm/vite@") for r in references), "a build tool is not shipped")
        self.assertEqual(bom, policy.sbom("3.0.0", self.root), "the same content gives the same list")


class Lock(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "lock.txt"
            file.write_text(text, encoding="utf-8")
            return policy.read_lock(file)

    def test_a_locked_line(self):
        found = self.read(f"# note\nDemo_Pkg==1.2 ; os_name == 'nt' \\\n    {HASH} \\\n    {HASH}\n")
        self.assertEqual(
            [(p["name"], p["version"], p["marker"], len(p["hashes"])) for p in found],
            [("demo-pkg", "1.2", "os_name == 'nt'", 2)],
        )

    def test_what_pip_could_install_differently_is_refused(self):
        for line in (
            "demo>=1.0 " + HASH,
            "demo==1.0",
            "demo==1.0 --hash=md5:abc",
            "--index-url https://example.invalid",
            "-e .",
            "demo @ https://example.invalid/demo.whl",
        ):
            with self.subTest(line), self.assertRaises(ValueError):
                self.read(line)


class Licences(unittest.TestCase):
    def test_expressions(self):
        for good in ("MIT", "Apache-2.0 OR GPL-3.0-only", "MIT AND (BSD-3-Clause OR LGPL-3.0)", "(MIT)"):
            self.assertTrue(policy.licence_allowed(good), good)
        for bad in ("", None, "AGPL-3.0", "MIT AND GPL-3.0", "(MIT OR ISC) AND SSPL-1.0", "UNKNOWN"):
            self.assertFalse(policy.licence_allowed(bad), bad)


class Wheels(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_a_clean_wheel(self):
        wheel(self.folder, licence="License-Expression: MIT")
        wheel(self.folder, "older", licence="Classifier: License :: OSI Approved :: BSD License")
        self.assertEqual(policy.wheels(self.folder), [])

    def test_a_start_up_hook_is_refused(self):
        for i, path in enumerate(("evil.pth", "sitecustomize.py", "demo-1.0.data/purelib/x.pth", "usercustomize/a.py")):
            wheel(self.folder, f"demo{i}", "License-Expression: MIT", [path])
        self.assertEqual(sum("start-up hook" in line for line in policy.wheels(self.folder)), 4)

    def test_a_source_archive_and_an_unknown_licence_are_refused(self):
        (self.folder / "demo-1.0.tar.gz").write_bytes(b"")
        wheel(self.folder, licence="License: Proprietary")
        found = "\n".join(policy.wheels(self.folder))
        self.assertIn("never a source archive", found)
        self.assertIn("licence Proprietary is not allowed", found)

    def test_the_package_check_compares_the_wheel_with_its_lock(self):
        metadata = "Requires-Dist: Demo_Pkg>=1\nRequires-Dist: ocr>=1; extra == 'ocr'\nRequires-Dist: other\n"
        self.assertEqual(check_package.undeclared(metadata, f"demo-pkg==1.0 {HASH}\n".encode()), ["other"])


class Update(unittest.TestCase):
    """`lutin update` installs the exact list of the new wheel before Lutin itself."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_the_list_is_read_from_the_wheel(self):
        lock = f"demo==1.0 {HASH}\n"
        self.assertEqual(locked_requirements.of_wheel(wheel(self.folder, lock=lock)), lock)
        self.assertEqual(locked_requirements.of_wheel(wheel(self.folder, lock="# nothing\n")), "")
        self.assertEqual(locked_requirements.of_wheel(wheel(self.folder)), "", "a version from before the list")
        self.assertEqual(locked_requirements.of_wheel("https://example.invalid/a.whl"), "")

    def run_update(self, codes):
        source = wheel(self.folder, lock=f"demo==1.0 {HASH}\n")
        fake = mock.MagicMock()
        fake.run.side_effect = [mock.Mock(returncode=c, stdout="Lutin 9.9.9\n") for c in codes]
        said = []
        with (
            mock.patch.object(update.config, "read_source", return_value=str(source)),
            mock.patch.object(update, "backup_before_update"),
            mock.patch.object(update, "subprocess", fake),
        ):
            result = update.detailed_update(said.append, said.append)
        return result, [c.args[0] for c in fake.run.call_args_list], source

    def test_dependencies_first_then_lutin(self):
        result, commands, source = self.run_update([0, 0, 0])
        self.assertEqual((result[0], result[2]), (0, "9.9.9"))
        self.assertIn("--require-hashes", commands[0])
        self.assertEqual(commands[1][-1], str(source))

    def test_a_refused_dependency_leaves_the_version_in_place(self):
        result, commands, _ = self.run_update([1])
        self.assertEqual((result[0], result[2]), (1, None))
        self.assertEqual(len(commands), 1, "Lutin itself was not touched")


if __name__ == "__main__":
    unittest.main()
