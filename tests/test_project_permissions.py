"""Permissions per project (2.2 step 7, ADR 0044): what a person grants to one project ahead of time.

What is fixed here: only exact commands can be granted (no pattern, chain, redirection, line break or hardline command);
they are kept in Lutin's data folder; a granted command runs without asking in the project's main folder only, while the
hardline list and the `deny` and `ask` rules still win; edits are allowed under the main folder except `.git/`, `.lutin/`
and the files that usually hold keys; a skill is still asked; Lutin proposes the usual commands from the project's files.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-project-permissions-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "project"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_CONFIG": str(_TEMP / "config.json"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ[key] = value
for folder in ("project", "donnees", "memoire"):
    (_TEMP / folder).mkdir()

from lutin import core as A  # noqa: E402
from lutin import approval_rules as R  # noqa: E402
from lutin import command_safety, project_permissions as P, skill_versions, tools  # noqa: E402

PROJECT = "p-serre"
MAIN = Path(A.ROOT).resolve()


class Base(unittest.TestCase):
    def setUp(self):
        P._path().unlink(missing_ok=True)
        R._path().unlink(missing_ok=True)
        R._CHAT.clear()
        (MAIN / R.PROJECT_FILE).unlink(missing_ok=True)
        # the turn's project and its main folder (the store of projects is tested by the routes' tests)
        for name, value in (("project_of", lambda ctx: PROJECT), ("_main_folder", lambda project: MAIN)):
            patcher = mock.patch.object(P, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)


class Granting(Base):
    def test_a_grant_is_kept_in_the_data_folder_and_revoked(self):
        P.grant(PROJECT, ["npm test", "  pytest   -q "], True)
        self.assertEqual(P.get(PROJECT)["commands"], ["npm test", "pytest -q"])
        self.assertTrue(P.get(PROJECT)["edits"])
        self.assertTrue(P._path().is_file())
        self.assertEqual(P._path().parent.resolve(), Path(A.DATA).resolve())
        self.assertFalse((MAIN / P.FILE).exists(), "never in the project's folder")
        self.assertTrue(P.revoke(PROJECT))
        self.assertEqual(P.get(PROJECT), {"commands": [], "edits": False, "granted": 0, "folder": ""})
        self.assertFalse(P.revoke(PROJECT))

    def test_only_exact_commands_are_granted(self):
        refused = (
            "npm *",
            "git status?",
            "npm test && git push",
            "npm test; rm -rf x",
            "npm test | tee log",
            "npm test > out.txt",
            "cat < x",
            "echo `whoami`",
            "echo $(whoami)",
            "npm test\nrm -rf x",
            "npm test\rx",
            "git push --force origin main",
            "",
            "x" * (P.MAX_COMMAND + 1),
            3,
        )
        for command in refused:
            with self.assertRaises(ValueError, msg=repr(command)):
                P.grant(PROJECT, [command], False)
        self.assertEqual(P.get(PROJECT)["commands"], [], "nothing kept from a refused grant")
        with self.assertRaises(ValueError):
            P.grant(PROJECT, ["cmd %d" % i for i in range(P.MAX_COMMANDS + 1)], False)
        with self.assertRaises(ValueError):
            P.grant(PROJECT, "npm test", False)
        with self.assertRaises(ValueError):
            P.grant(PROJECT, [], "yes")

    def test_a_file_edited_by_hand_grants_nothing_it_should_not(self):
        P._path().write_text(
            json.dumps({PROJECT: {"commands": ["npm test", "rm -rf * ", "git push --force"], "edits": "yes"}}),
            encoding="utf-8",
        )
        self.assertEqual(P.get(PROJECT), {"commands": ["npm test"], "edits": False, "granted": 0, "folder": ""})
        self.assertEqual(P.commands_for({}, MAIN), [], "an entry with no folder recorded grants nothing")
        self.assertFalse(P.applies(PROJECT))
        P._path().write_text(json.dumps({PROJECT: {"commands": ["npm test"], "edits": True, "folder": 3}}), "utf-8")
        self.assertEqual(P.get(PROJECT)["folder"], "")
        self.assertEqual(P.commands_for({}, MAIN), [])
        self.assertFalse(P.edit_allowed({}, MAIN / "a.py"))
        P._path().write_text("[1, 2]", encoding="utf-8")
        self.assertEqual(P.get(PROJECT)["commands"], [])

    def test_a_grant_records_the_main_folder_and_needs_one(self):
        P.grant(PROJECT, ["npm test"], True)
        self.assertEqual(P.get(PROJECT)["folder"], str(MAIN))
        self.assertTrue(P.applies(PROJECT))
        with mock.patch.object(P, "_main_folder", lambda project: None):
            with self.assertRaises(ValueError):
                P.grant(PROJECT, ["npm test"], False)
            with self.assertRaises(ValueError):
                P.grant(PROJECT, [], True)
            P.grant(PROJECT, [], False)
        self.assertEqual(P.get(PROJECT)["commands"], [], "an empty grant still revokes")

    def test_an_empty_grant_removes_the_entry(self):
        P.grant(PROJECT, ["npm test"], False)
        P.grant(PROJECT, [], False)
        self.assertNotIn(PROJECT, json.loads(P._path().read_text(encoding="utf-8")))


class Proposals(unittest.TestCase):
    def test_the_usual_commands_come_from_the_project_files(self):
        folder = Path(tempfile.mkdtemp(prefix="lutin-proposals-"))
        (folder / "package.json").write_text(
            json.dumps({"scripts": {"test": "vitest", "build": "vite build", "dev": "vite", "typecheck": "tsc"}}),
            encoding="utf-8",
        )
        (folder / "pyproject.toml").write_text("[tool.pytest.ini_options]\n[tool.ruff]\n", encoding="utf-8")
        (folder / "Makefile").write_text("build:\n\tcc x.c\ninstall:\n\tcp x /usr\ntest :\n\t./x\n", encoding="utf-8")
        (folder / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
        (folder / "go.mod").write_text("module x\n", encoding="utf-8")
        self.assertEqual(
            P.proposals(folder),
            [
                "npm test",
                "npm run build",
                "npm run typecheck",
                "pytest",
                "ruff check .",
                "make test",
                "make build",
                "cargo test",
                "cargo build",
                "go test ./...",
                "go build ./...",
            ],
        )
        for command in P.proposals(folder):
            self.assertEqual(P.check_command(command), command, "each proposal can be granted")
        self.assertEqual(P.proposals(None), [])
        (folder / "package.json").write_text("{not json", encoding="utf-8")
        self.assertNotIn("npm test", P.proposals(folder))


class Commands(Base):
    """The tool `executer`: what a project's permission lets run without asking, and what still asks."""

    def run_tool(self, command, auto=False, root=None):
        asked, ran = [], []

        def agree(title, detail, diff, auto=False):
            asked.append({"auto": auto, "by": ctx.get("accord_par")})
            return False  # nothing runs in a test

        ctx = {
            "accord": agree,
            "auto_commandes": auto,
            "conv": {"id": "conv-1", "messages": []},
            "stop": None,
            "tour": {"id": "t", "conversation": "conv-1", "fichiers": {}},
        }
        with (
            mock.patch.object(tools.process.subprocess, "Popen", side_effect=lambda *a, **k: ran.append(a)),
            mock.patch.object(A, "ROOT", Path(root or MAIN)),
        ):
            try:
                tools.run_tool(command, ctx)
            except (OSError, A.ToolError):
                pass
        self.assertNotIn("accord_par", ctx, "the mark does not outlive the question")
        self.assertEqual(ran, [])
        return asked

    def test_a_granted_command_is_approved_by_the_project(self):
        P.grant(PROJECT, ["npm test"], False)
        self.assertEqual(self.run_tool("npm  test"), [{"auto": True, "by": "projet"}])
        self.assertEqual(self.run_tool("npm test -- --watch"), [{"auto": False, "by": None}], "exact command only")
        self.assertEqual(self.run_tool("npm test & del x"), [{"auto": False, "by": None}], "nothing chained after it")

    def test_outside_the_main_folder_a_granted_command_is_asked(self):
        P.grant(PROJECT, ["npm test"], False)
        elsewhere = _TEMP / "elsewhere"
        elsewhere.mkdir(exist_ok=True)
        self.assertEqual(self.run_tool("npm test", root=elsewhere), [{"auto": False, "by": None}])
        below = MAIN / "frontend"
        below.mkdir(exist_ok=True)
        self.assertEqual(self.run_tool("npm test", root=below), [{"auto": True, "by": "projet"}])

    def test_a_grant_does_not_follow_the_project_to_another_folder(self):
        P.grant(PROJECT, ["npm test"], True)
        moved = _TEMP / "moved"
        moved.mkdir(exist_ok=True)
        with mock.patch.object(P, "_main_folder", lambda project: moved.resolve()):
            self.assertFalse(P.applies(PROJECT))
            self.assertEqual(self.run_tool("npm test", root=moved), [{"auto": False, "by": None}])
            self.assertFalse(P.edit_allowed({}, moved / "a.py"))
            P.grant(PROJECT, ["npm test"], True)
            self.assertEqual(self.run_tool("npm test", root=moved), [{"auto": True, "by": "projet"}], "given again")
            self.assertTrue(P.edit_allowed({}, moved / "a.py"))
        self.assertFalse(P.applies(PROJECT), "and no longer for the old folder")
        self.assertEqual(self.run_tool("npm test"), [{"auto": False, "by": None}])

    def test_the_rules_that_refuse_or_ask_still_win(self):
        P.grant(PROJECT, ["npm test", "npm publish"], False)
        R.add("ask", "npm test")
        self.assertEqual(self.run_tool("npm test"), [{"auto": False, "by": None}])
        R.add("deny", "npm publish")
        self.assertEqual(self.run_tool("npm publish"), [], "denied: never asked, never run")
        (MAIN / R.PROJECT_FILE).parent.mkdir(exist_ok=True)
        (MAIN / R.PROJECT_FILE).write_text(json.dumps({"rules": [{"effect": "deny", "command": "npm *"}]}), "utf-8")
        R._path().unlink()
        self.assertEqual(self.run_tool("npm test"), [], "the project file's refusal wins over the permission")

    def test_the_decision_names_the_permission(self):
        def decide(command, granted):
            return command_safety.decide(command, root=None, confine=lambda p: None, granted=granted)

        self.assertEqual(decide("npm test", ["npm test"]).reason, "granted")
        self.assertEqual(decide("npm test", []).effect, command_safety.DEFAULT)
        self.assertEqual(decide("git push --force", ["git push --force"]).effect, command_safety.HARDLINE)
        self.assertEqual(decide("npm run x", ["npm *"]).effect, command_safety.DEFAULT, "never read as a pattern")
        R.add("allow", "npm test")
        self.assertEqual(decide("npm test", ["npm test"]).reason, "yours", "the person's own rule is named first")

    def test_a_rule_of_the_person_is_not_shown_as_the_project_s(self):
        P.grant(PROJECT, ["npm run build"], False)
        R.add("allow", "npm test")
        self.assertEqual(self.run_tool("npm test"), [{"auto": True, "by": None}])

    def test_in_a_docker_workspace_the_project_grants_no_command(self):
        # the main folder is a folder of this machine: what runs in the container is asked as before
        P.grant(PROJECT, ["npm test"], False)
        seen = []

        def decide(command, **options):
            seen.append(options["granted"])
            raise A.ToolError("stopped here")

        with (
            mock.patch.object(tools.commands.docker_workspace, "for_folder", lambda root: object()),
            mock.patch.object(tools.commands.docker_workspace, "require", lambda: None),
            mock.patch.object(command_safety, "decide", decide),
        ):
            self.run_tool("npm test")
        self.assertEqual(seen, [()])
        with mock.patch.object(command_safety, "decide", decide):
            self.run_tool("npm test")
        self.assertEqual(seen, [(), ["npm test"]])

    def test_without_a_project_nothing_is_granted(self):
        P.grant(PROJECT, ["npm test"], True)
        with mock.patch.object(P, "project_of", lambda ctx: ""):
            self.assertEqual(self.run_tool("npm test"), [{"auto": False, "by": None}])
            self.assertFalse(P.edit_allowed({}, MAIN / "a.py"))


class Edits(Base):
    def gate(self, path, ctx=None):
        ctx = {"auto_ecriture": False, **(ctx or {})}
        with skill_versions.gate(Path(path), ctx, "x") as auto:
            seen = ctx.get("accord_par")
        self.assertNotIn("accord_par", ctx)
        return auto, seen

    def test_edits_under_the_main_folder_are_approved_by_the_project(self):
        self.assertEqual(self.gate(MAIN / "src" / "a.py"), (False, None), "nothing granted yet")
        P.grant(PROJECT, ["npm test"], False)
        self.assertEqual(self.gate(MAIN / "src" / "a.py"), (False, None), "commands only")
        P.grant(PROJECT, [], True)
        self.assertEqual(self.gate(MAIN / "src" / "a.py"), (True, "projet"))
        self.assertEqual(self.gate(MAIN / "notes.md"), (True, "projet"))
        self.assertEqual(self.gate(MAIN / "src" / "a.py", {"auto_ecriture": True}), (True, None), "the switch says it")

    def test_sensitive_files_and_other_folders_are_still_asked(self):
        P.grant(PROJECT, [], True)
        for path in (
            MAIN / ".git" / "config",
            MAIN / ".git",
            MAIN / "sub" / ".GIT" / "hooks" / "pre-commit",
            MAIN / ".lutin" / "approvals.json",
            MAIN / ".env",
            MAIN / "config" / ".env.local",
            MAIN / "keys" / "server.key",
            MAIN / "id_rsa",
            MAIN,
            _TEMP / "elsewhere" / "a.py",
            MAIN / ".." / "outside.py",
        ):
            self.assertEqual(self.gate(path), (False, None), path)

    def test_a_skill_is_still_asked(self):
        P.grant(PROJECT, [], True)
        ctx = {"auto_ecriture": True}
        with (
            mock.patch.object(skill_versions, "key_of", lambda f: "skill-x"),
            mock.patch.object(skill_versions, "locked", lambda key: False),
            skill_versions.gate(MAIN / "skills" / "x" / "SKILL.md", ctx, "x") as auto,
        ):
            self.assertFalse(auto)
            self.assertNotEqual(ctx.get("accord_par"), "projet")


class Project(unittest.TestCase):
    def test_the_project_is_the_conversation_s(self):
        from lutin import projects

        with (
            mock.patch.object(projects, "of_conversation", lambda conv: conv.get("travail", "")),
            mock.patch.object(projects, "of_conversation_id", lambda ident: "from-store" if ident else ""),
        ):
            self.assertEqual(P.project_of({"conv": {"id": "c", "travail": "w1"}}), "w1")
            self.assertEqual(P.project_of({"conv": {"id": "c"}}), "from-store")
            self.assertEqual(P.project_of({}), "")


if __name__ == "__main__":
    unittest.main()
