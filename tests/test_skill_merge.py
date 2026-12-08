"""LEARNING-007, the curator consolidates duplicate skills (ADR 0024).

What is fixed here: two skills of one name family, or of near-identical text, get ONE merge proposal (never automatic,
nothing written by the look); a locked skill, a skill a task names, a skill with a proposal waiting and a skill already
in a merge are left aside; the kept skill is the one used last and receives the blocks of the other that it lacks; a skill
folder receives the scripts, templates and references of the other, and two files of one name with different content
make the merge impossible (reported, never merged by guess); the other skill is archived whole, not deleted; accepting
checks that nothing changed since the proposal and rolls back when a step fails; undoing gives back the exact bytes of
the kept skill, removes what it received and brings the other back, and it is refused when the kept skill changed since.
"""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import app_context, curator, learning, proposals, scheduled_tasks, skill_merge, skill_versions  # noqa: E402

A = P.A
OLD = time.time() - 200 * 86400  # 200 days ago


def sheet(title: str, *steps: str) -> str:
    """A skill text long enough to be compared by its words."""
    lines = [f"# {title}", "", "## When to use", "", f"Use this sheet when {title.lower()} is needed for the project."]
    for number, step in enumerate(steps, 1):
        lines += ["", f"Step {number}: {step}"]
    return "\n".join(lines) + "\n"


STEPS = tuple(f"do the part {n} of the job, then check the result {n} of the part before going on" for n in range(1, 9))
DEPLOY = sheet("Deploy", *STEPS)


class Base(P.Base):
    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp(prefix="lutin-merge-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        context = app_context.turn_root(self.root)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (self.root / "skills").mkdir()
        patch = mock.patch.object(scheduled_tasks, "read", list)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(A.save_settings, {"curateur": False, "competences_verrouillees": [], "apprentissage_auto": []})

    def flat(self, name, text, age=None):
        path = self.root / "skills" / name
        path.write_bytes(text.encode("utf-8"))
        if age is not None:
            os.utime(path, (time.time() - age, time.time() - age))
        return path

    def folder(self, name, text, files=None, age=None):
        base = self.root / ".claude" / "skills" / name
        base.mkdir(parents=True, exist_ok=True)
        (base / "SKILL.md").write_bytes(text.encode("utf-8"))
        for relative, data in (files or {}).items():
            target = base / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if age is not None:
            os.utime(base / "SKILL.md", (time.time() - age, time.time() - age))
        return base

    def pairs(self, result=None):
        result = result or curator.run(dry_run=True)
        return sorted((item["keep"], item["other"]) for item in result["duplicates"])


class Detecting(Base):
    def test_names_of_one_family_are_duplicates_and_other_names_are_not(self):
        self.flat("deploy.md", sheet("Deploy", "build"))
        self.flat("deploy-v2.md", sheet("Deploy again", "ship"))
        self.flat("docker.md", sheet("Docker", "pull"))
        self.flat("docker-compose.md", sheet("Compose", "up"))
        self.flat("step-1.md", sheet("First step", "one"))
        self.flat("step-2.md", sheet("Second step", "two"))
        result = curator.run(dry_run=True)
        (pair,) = result["duplicates"]
        self.assertEqual({pair["keep"], pair["other"]}, {"skills/deploy.md", "skills/deploy-v2.md"})
        self.assertEqual(pair["reasons"], ["name"])

    def test_family_ignores_marks_of_a_copy_and_a_version(self):
        for name in (
            "Deploy.md",
            "deploy copy.md",
            "deploy (1).md",
            "deploy_old.md",
            "deploy-v10.md",
            "Deploy-Final.md",
        ):
            self.assertEqual(skill_merge.family(name), "deploy", name)
        for name in ("a.md", "v2.md", "docker-compose.md"):
            self.assertNotEqual(skill_merge.family(name), "deploy")
        self.assertEqual(skill_merge.family("v2.md"), "", "nothing of three letters is left of a bare mark")

    def test_near_identical_texts_are_duplicates_under_any_name(self):
        self.flat("release.md", DEPLOY)
        self.flat("ship-it.md", DEPLOY.replace("part 3 of the job", "part 3 of the work"))
        result = curator.run(dry_run=True)
        (pair,) = result["duplicates"]
        self.assertEqual(pair["reasons"], ["text"])
        self.assertGreaterEqual(pair["similarity"], skill_merge.SIMILAR)

    def test_texts_that_differ_or_are_short_are_not_compared(self):
        self.flat("release.md", DEPLOY)
        self.flat(
            "ship-it.md",
            sheet("Something else", *(f"write the chapter {n} about topic {n} for readers" for n in range(8))),
        )
        self.flat("short-a.md", "# Tiny\n\nDo it.\n")
        self.flat("short-b.md", "# Tiny\n\nDo it.\n")
        self.assertEqual(self.pairs(), [])

    def test_the_kept_skill_is_the_one_used_or_changed_last(self):
        self.flat("deploy.md", DEPLOY, age=300 * 86400)
        self.flat("deploy-v2.md", DEPLOY + "\nExtra.\n", age=1 * 86400)
        (pair,) = curator.run(dry_run=True)["duplicates"]
        self.assertEqual((pair["keep"], pair["other"]), ("skills/deploy-v2.md", "skills/deploy.md"))
        # a read of the model counts as much as a change
        (A.DATA / "skill_usage.json").write_bytes(
            json.dumps({"skills": {"skills/deploy.md": {"count": 1, "last": "2999-01-01T00:00:00"}}}).encode()
        )
        (pair,) = curator.run(dry_run=True)["duplicates"]
        self.assertEqual((pair["keep"], pair["other"]), ("skills/deploy.md", "skills/deploy-v2.md"))

    def test_what_is_left_aside_and_why(self):
        self.flat("deploy.md", DEPLOY)
        self.flat("deploy-v2.md", DEPLOY)
        self.flat("ship.md", sheet("Ship", "go"))
        self.flat("ship-v2.md", sheet("Ship", "go"))
        self.flat("plan.md", sheet("Plan", "a"))
        self.flat("plan-v2.md", sheet("Plan", "b"))
        A.save_settings({"competences_verrouillees": ["skills/deploy.md"]})
        with mock.patch.object(scheduled_tasks, "read", lambda: [{"id": "x", "prompt": "Read skills/ship.md first"}]):
            result = curator.run(dry_run=True)
        reasons = {item["skill"]: item["reason"] for item in result["skipped"]}
        self.assertEqual((reasons["skills/deploy.md"], reasons["skills/ship.md"]), ("locked", "scheduled"))
        self.assertEqual({tuple(sorted(p)) for p in self.pairs(result)}, {("skills/plan-v2.md", "skills/plan.md")})

    def test_a_skill_is_in_one_merge_at_a_time(self):
        for name in ("deploy.md", "deploy-v2.md", "deploy-copy.md"):
            self.flat(name, DEPLOY)
        result = curator.run()
        self.assertEqual(len(result["duplicates"]), 1, "the third waits for the next look")
        self.assertEqual(len(result["proposals"]), 1)
        again = curator.run()
        self.assertEqual(again["duplicates"], [], "the skills of the waiting proposal are left aside")
        (waiting,) = proposals.listing("proposed")
        reasons = {item["skill"]: item["reason"] for item in again["skipped"]}
        self.assertEqual(
            {skill for skill, reason in reasons.items() if reason == "waiting"},
            {waiting["target"]["skill"], waiting["target"]["other"]},
        )

    def test_a_dry_run_changes_nothing(self):
        self.flat("deploy.md", DEPLOY)
        self.flat("deploy-v2.md", DEPLOY)
        before = sorted(p.name for p in (self.root / "skills").rglob("*"))
        result = curator.run(dry_run=True)
        self.assertEqual((len(result["duplicates"]), result["proposals"]), (1, []))
        self.assertEqual(proposals.listing("proposed"), [])
        self.assertEqual(before, sorted(p.name for p in (self.root / "skills").rglob("*")))

    def test_a_skill_in_a_merge_is_not_proposed_for_an_archive_too(self):
        self.flat("deploy.md", DEPLOY, age=300 * 86400)
        self.flat("deploy-v2.md", DEPLOY, age=250 * 86400)
        self.flat("lonely.md", sheet("Lonely", "idle"), age=300 * 86400)
        result = curator.run()
        self.assertEqual([item["skill"] for item in result["found"]], ["skills/lonely.md"])
        kinds = sorted(found["kind"] for found in proposals.listing("proposed"))
        self.assertEqual(kinds, ["skill_archive", "skill_merge"])
        reasons = {item["skill"]: item["reason"] for item in result["skipped"]}
        self.assertEqual(reasons["skills/deploy.md"], "merging")

    def test_the_proposal_says_what_it_does_and_holds_the_merged_text(self):
        self.flat("deploy.md", DEPLOY, age=5 * 86400)
        self.flat("deploy-v2.md", DEPLOY + "\nAlways tell the team before the release.\n", age=300 * 86400)
        curator.run()
        (found,) = proposals.listing("proposed")
        self.assertEqual(
            (found["kind"], found["target"], found["job"], found["origin"]),
            ("skill_merge", {"skill": "skills/deploy.md", "other": "skills/deploy-v2.md"}, "curator", "observed"),
        )
        self.assertIn(
            "Always tell the team", found["change"]["skill_text"], "the block the kept skill lacks is carried"
        )
        self.assertIn("deploy-v2.md", found["change"]["text"])
        self.assertEqual(sorted(found["evidence"]["reasons"]), ["name", "text"])

    def test_a_merge_is_never_automatic(self):
        # the settings keep only the memory kinds: the setting is forced here to prove the proposals refuse it too
        chosen = {"apprentissage_auto": ["skill_merge", "skill_archive", "fact"], "competences_verrouillees": []}
        self.flat("deploy.md", DEPLOY)
        self.flat("deploy-v2.md", DEPLOY + "\nMore.\n")
        with mock.patch.object(A, "settings", lambda: chosen):
            self.assertFalse(proposals.automatic("skill_merge"))
            self.assertFalse(proposals.automatic("skill_archive"))
            self.assertTrue(proposals.automatic("fact"))
            curator.run()
            (found,) = proposals.listing("proposed")
            self.assertEqual(found["status"], "proposed")
            with self.assertRaises(ValueError):
                proposals.accept(found["id"], by="auto")
        self.assertTrue((self.root / "skills" / "deploy-v2.md").exists(), "nothing moved")

    def test_an_archive_name_that_is_taken_makes_the_pair_impossible(self):
        (self.root / "skills" / "archive").mkdir()
        (self.root / "skills" / "archive" / "deploy-v2.md").write_bytes(b"# Older\n")
        self.flat("deploy.md", DEPLOY, age=1 * 86400)
        self.flat("deploy-v2.md", DEPLOY, age=2 * 86400)
        result = curator.run()
        self.assertEqual((result["duplicates"], result["proposals"]), ([], []))
        (refused,) = result["refused"]
        self.assertEqual((refused["reason"], refused["other"]), ("archive_exists", "skills/deploy-v2.md"))

    def test_a_text_with_a_key_does_not_become_a_proposal(self):
        self.flat("deploy.md", DEPLOY)
        self.flat("deploy-v2.md", DEPLOY + "\napi key sk-ant-api03-" + "A1b2C3d4E5f6G7h8I9j0" * 3 + "\n")
        result = curator.run()
        self.assertEqual(result["proposals"], [])
        self.assertEqual([item["reason"] for item in result["refused"]], ["unsafe"])


class MergingSheets(Base):
    def setUp(self):
        super().setUp()
        self.keep_bytes = DEPLOY.replace("\n", "\r\n").encode("utf-8")  # a file written on Windows
        keep = self.root / "skills" / "deploy.md"
        keep.write_bytes(self.keep_bytes)
        self.flat("deploy-v2.md", DEPLOY + "\n## Pitfalls\n\nNever deploy on a Friday evening.\n", age=300 * 86400)
        curator.run()
        (self.found,) = proposals.listing("proposed")
        self.keep, self.other = keep, self.root / "skills" / "deploy-v2.md"

    def test_accepting_merges_archives_and_loses_nothing(self):
        other_text = self.other.read_bytes()
        done = proposals.accept(self.found["id"], by="user")
        self.assertEqual(done["status"], "validated")
        merged = self.keep.read_bytes().decode("utf-8")
        self.assertIn("Never deploy on a Friday evening.", merged)
        self.assertIn("## Pitfalls", merged)
        self.assertFalse(self.other.exists(), "out of the list the model sees")
        self.assertEqual((self.root / "skills" / "archive" / "deploy-v2.md").read_bytes(), other_text, "kept whole")
        version = skill_versions.versions("skills/deploy.md")[0]
        self.assertEqual((version["author"], version["source"]), ("user", "proposal:" + self.found["id"]))
        self.assertEqual(version["text"], merged.replace("\r\n", "\n"))

    def test_undoing_gives_back_the_exact_bytes_of_both(self):
        other_text = self.other.read_bytes()
        proposals.accept(self.found["id"], by="user")
        undone = proposals.undo(self.found["id"], by="user")
        self.assertEqual(undone["status"], "undone")
        self.assertEqual(self.keep.read_bytes(), self.keep_bytes, "even the line ends")
        self.assertEqual(self.other.read_bytes(), other_text)
        self.assertFalse((self.root / "skills" / "archive" / "deploy-v2.md").exists())

    def test_accepting_an_edited_text(self):
        edited = DEPLOY + "\nMy own last word.\n"
        proposals.accept(self.found["id"], by="user", text=edited)
        self.assertEqual(self.keep.read_bytes().decode("utf-8").replace("\r\n", "\n"), edited)

    def test_an_edited_text_with_a_key_or_a_hidden_character_or_nothing_is_refused_and_nothing_moves(self):
        for bad in ("   ", "x" * 60001, "key sk-ant-api03-" + "A1b2C3d4E5f6G7h8I9j0" * 3, "hidden\u202etext " * 3):
            with self.subTest(bad[:20]), self.assertRaises(ValueError):
                proposals.accept(self.found["id"], by="user", text=bad)
            self.assertEqual(self.keep.read_bytes(), self.keep_bytes)
            self.assertTrue(self.other.exists())
        self.assertEqual(proposals.get(self.found["id"])["status"], "proposed")

    def test_a_skill_changed_since_the_proposal_stops_the_merge(self):
        self.other.write_bytes(self.other.read_bytes() + b"\nChanged afterwards.\n")
        with self.assertRaises(ValueError):
            proposals.accept(self.found["id"], by="user")
        self.assertEqual(self.keep.read_bytes(), self.keep_bytes)
        self.assertTrue(self.other.exists())
        self.assertEqual(proposals.get(self.found["id"])["status"], "proposed")

    def test_the_kept_skill_changed_since_the_proposal_stops_the_merge(self):
        self.keep.write_bytes(self.keep_bytes + b"\nChanged afterwards.\n")
        with self.assertRaises(ValueError):
            proposals.accept(self.found["id"], by="user")
        self.assertTrue(self.other.exists())

    def test_a_skill_locked_meanwhile_is_not_merged(self):
        for key in ("skills/deploy.md", "skills/deploy-v2.md"):
            A.save_settings({"competences_verrouillees": [key]})
            with self.subTest(key), self.assertRaises(ValueError):
                proposals.accept(self.found["id"], by="user")
            self.assertEqual(self.keep.read_bytes(), self.keep_bytes)
            self.assertTrue(self.other.exists())

    def test_an_archive_that_exists_stops_the_merge(self):
        (self.root / "skills" / "archive").mkdir()
        (self.root / "skills" / "archive" / "deploy-v2.md").write_bytes(b"# Older\n")
        with self.assertRaises(ValueError):
            proposals.accept(self.found["id"], by="user")
        self.assertEqual(self.keep.read_bytes(), self.keep_bytes)
        self.assertTrue(self.other.exists())

    def test_a_failure_rolls_back_the_text(self):
        with mock.patch.object(curator, "archive", side_effect=OSError("disk")), self.assertRaises(OSError):
            proposals.accept(self.found["id"], by="user")
        self.assertEqual(self.keep.read_bytes(), self.keep_bytes, "the text is put back")
        self.assertTrue(self.other.exists())
        self.assertEqual(proposals.get(self.found["id"])["status"], "proposed")
        self.assertEqual(skill_versions.versions("skills/deploy.md"), [], "no version for a merge that did not happen")

    def test_undoing_is_refused_when_the_kept_skill_changed_since(self):
        proposals.accept(self.found["id"], by="user")
        self.keep.write_bytes(self.keep.read_bytes() + b"\nEdited by hand.\n")
        with self.assertRaises(ValueError):
            proposals.undo(self.found["id"], by="user")
        self.assertFalse(self.other.exists(), "nothing was moved by the refused undo")
        self.assertEqual(proposals.get(self.found["id"])["status"], "validated")

    def test_undoing_is_refused_while_the_other_skill_cannot_come_back(self):
        proposals.accept(self.found["id"], by="user")
        self.other.write_bytes(b"# A new skill of the same name\n")
        with self.assertRaises(ValueError):
            proposals.undo(self.found["id"], by="user")
        self.assertEqual(self.other.read_bytes(), b"# A new skill of the same name\n")

    def test_putting_the_archived_skill_back_undoes_the_merge(self):
        proposals.accept(self.found["id"], by="user")
        learning.put_back("deploy-v2.md")
        self.assertEqual(proposals.get(self.found["id"])["status"], "undone")
        self.assertEqual(self.keep.read_bytes(), self.keep_bytes)
        self.assertTrue(self.other.exists())

    def test_putting_it_back_still_works_when_the_merge_cannot_be_undone(self):
        proposals.accept(self.found["id"], by="user")
        self.keep.write_bytes(self.keep.read_bytes() + b"\nEdited by hand.\n")
        learning.put_back("deploy-v2.md")
        self.assertTrue(self.other.exists())
        self.assertIn(b"Edited by hand.", self.keep.read_bytes(), "the text of the person is untouched")

    def test_a_merge_that_adds_nothing_leaves_the_text_and_still_undoes(self):
        self.other.write_bytes(DEPLOY.encode("utf-8"))
        os.utime(self.other, (OLD, OLD))
        proposals.refuse(self.found["id"], by="user")
        curator.run()
        (found,) = proposals.listing("proposed")
        self.assertEqual(found["change"]["skill_text"], self.keep_bytes.decode("utf-8").replace("\r\n", "\n"))
        proposals.accept(found["id"], by="user")
        self.assertFalse(self.other.exists())
        proposals.undo(found["id"], by="user")
        self.assertEqual(self.keep.read_bytes(), self.keep_bytes)
        self.assertTrue(self.other.exists())

    def test_the_stored_proposal_is_checked(self):
        for target, change in (
            ({"skill": "skills/a.md", "other": "skills/a.md"}, {"skill_text": "x"}),
            ({"skill": "skills/a.md", "other": ".claude/skills/b/SKILL.md"}, {"skill_text": "x"}),
            ({"skill": "skills/a.md", "other": "src/lutin/b.md"}, {"skill_text": "x"}),
            ({"skill": "skills/a.md", "other": "skills/b.md"}, {"skill_text": "  "}),
        ):
            with self.subTest(target), self.assertRaises(ValueError):
                proposals.propose("skill_merge", target, change)

    def test_a_refused_proposal_writes_nothing(self):
        proposals.refuse(self.found["id"], by="user")
        self.assertEqual(self.keep.read_bytes(), self.keep_bytes)
        self.assertTrue(self.other.exists())


class MergingFolders(Base):
    def setUp(self):
        super().setUp()
        self.keep_dir = self.folder(
            "deploy", DEPLOY, {"scripts/build.sh": b"echo build\n", "references/guide.md": b"# Guide\n"}, age=5 * 86400
        )
        self.other_dir = self.folder(
            "deploy-v2",
            DEPLOY + "\n## Pitfalls\n\nCheck the disk first.\n",
            {
                "scripts/build.sh": b"echo build\n",  # the same file in both: no clash
                "scripts/push.sh": b"echo push\n",
                "templates/notes/release.txt": b"Release notes\n",
                "assets/logo.bin": bytes(range(256)),
            },
            age=300 * 86400,
        )

    def proposal(self):
        curator.run()
        (found,) = proposals.listing("proposed")
        return found

    def test_the_proposal_names_the_files_it_brings(self):
        found = self.proposal()
        self.assertEqual(found["target"]["skill"], skill_versions.key_of(self.keep_dir / "SKILL.md"))
        self.assertEqual(found["target"]["other"], skill_versions.key_of(self.other_dir / "SKILL.md"))
        self.assertEqual(
            sorted(found["evidence"]["files"]), ["assets/logo.bin", "scripts/push.sh", "templates/notes/release.txt"]
        )

    def test_accepting_brings_every_file_and_archives_the_other_folder_whole(self):
        found = self.proposal()
        before = {
            p.relative_to(self.other_dir).as_posix(): p.read_bytes() for p in self.other_dir.rglob("*") if p.is_file()
        }
        proposals.accept(found["id"], by="user")
        for relative in (
            "scripts/push.sh",
            "templates/notes/release.txt",
            "assets/logo.bin",
            "scripts/build.sh",
            "references/guide.md",
        ):
            self.assertTrue((self.keep_dir / relative).is_file(), relative)
        self.assertEqual((self.keep_dir / "assets" / "logo.bin").read_bytes(), bytes(range(256)))
        self.assertIn("Check the disk first.", (self.keep_dir / "SKILL.md").read_text(encoding="utf-8"))
        self.assertFalse(self.other_dir.exists())
        archived = self.root / ".claude" / "skills-archive" / "deploy-v2"
        after = {p.relative_to(archived).as_posix(): p.read_bytes() for p in archived.rglob("*") if p.is_file()}
        self.assertEqual(after, before, "the other folder is kept whole in the archive")

    def test_undoing_removes_what_came_and_brings_the_folder_back(self):
        found = self.proposal()
        keep_before = {
            p.relative_to(self.keep_dir).as_posix(): p.read_bytes() for p in self.keep_dir.rglob("*") if p.is_file()
        }
        other_before = {
            p.relative_to(self.other_dir).as_posix(): p.read_bytes() for p in self.other_dir.rglob("*") if p.is_file()
        }
        proposals.accept(found["id"], by="user")
        proposals.undo(found["id"], by="user")
        keep_after = {
            p.relative_to(self.keep_dir).as_posix(): p.read_bytes() for p in self.keep_dir.rglob("*") if p.is_file()
        }
        other_after = {
            p.relative_to(self.other_dir).as_posix(): p.read_bytes() for p in self.other_dir.rglob("*") if p.is_file()
        }
        self.assertEqual(keep_after, keep_before)
        self.assertEqual(other_after, other_before)
        self.assertFalse((self.keep_dir / "templates").exists(), "the folders the merge made are removed")
        self.assertTrue((self.keep_dir / "scripts").is_dir(), "the folders that were there stay")

    def test_a_file_of_one_name_with_two_contents_makes_the_merge_impossible(self):
        (self.other_dir / "scripts" / "build.sh").write_bytes(b"echo another build\n")
        result = curator.run()
        self.assertEqual((result["duplicates"], result["proposals"]), ([], []))
        (refused,) = result["refused"]
        self.assertEqual((refused["reason"], refused["files"]), ("file_conflict", ["scripts/build.sh"]))
        self.assertTrue(self.other_dir.exists())

    def test_a_file_that_appeared_since_the_proposal_stops_the_merge(self):
        found = self.proposal()
        (self.keep_dir / "scripts" / "push.sh").write_bytes(b"echo mine\n")
        with self.assertRaises(ValueError):
            proposals.accept(found["id"], by="user")
        self.assertEqual((self.keep_dir / "scripts" / "push.sh").read_bytes(), b"echo mine\n")
        self.assertTrue(self.other_dir.exists())

    def test_a_folder_in_the_way_stops_the_merge(self):
        found = self.proposal()
        (self.keep_dir / "scripts" / "push.sh").mkdir()  # not a file: the lists of files do not see it
        with self.assertRaises(ValueError):
            proposals.accept(found["id"], by="user")
        self.assertTrue(self.other_dir.exists())
        self.assertFalse((self.keep_dir / "templates").exists(), "nothing was copied")

    def test_a_file_edited_since_the_merge_stops_the_undo(self):
        found = self.proposal()
        proposals.accept(found["id"], by="user")
        (self.keep_dir / "scripts" / "push.sh").write_bytes(b"echo edited\n")
        with self.assertRaises(ValueError):
            proposals.undo(found["id"], by="user")
        self.assertTrue((self.keep_dir / "templates" / "notes" / "release.txt").is_file(), "nothing was removed")
        self.assertFalse(self.other_dir.exists())

    def test_a_failure_in_the_middle_removes_the_copied_files(self):
        found = self.proposal()
        with mock.patch.object(skill_merge, "_moved", side_effect=OSError("disk")), self.assertRaises(OSError):
            proposals.accept(found["id"], by="user")
        self.assertFalse((self.keep_dir / "scripts" / "push.sh").exists())
        self.assertFalse((self.keep_dir / "templates").exists())
        self.assertEqual((self.keep_dir / "SKILL.md").read_bytes(), DEPLOY.encode("utf-8"))
        self.assertTrue(self.other_dir.exists())

    def test_a_folder_and_a_sheet_are_never_paired(self):
        self.other_dir = None
        shutil.rmtree(self.root / ".claude" / "skills" / "deploy-v2")
        self.flat("deploy-v2.md", DEPLOY)
        self.assertEqual(self.pairs(), [])

    def test_a_folder_with_a_link_is_left_aside(self):
        # a real link needs a privilege on Windows: the check is made on the name the folder holds
        with mock.patch.object(Path, "is_symlink", lambda path: path.name == "push.sh"):
            result = curator.run(dry_run=True)
        self.assertEqual(result["duplicates"], [])
        self.assertIn("unsafe", [item["reason"] for item in result["skipped"]])

    def test_a_folder_too_big_is_left_aside(self):
        with mock.patch.object(skill_merge, "MAX_FILES", 2):
            result = curator.run(dry_run=True)
        self.assertEqual(result["duplicates"], [])
        self.assertIn("too_big", [item["reason"] for item in result["skipped"]])


class MergedText(unittest.TestCase):
    def test_blocks_are_cut_at_empty_lines_but_not_inside_a_fence(self):
        text = "# T\n\n```bash\nA\n\nB\n```\n\n~~~\nC\n\nD\n~~~\n\nE\n"
        self.assertEqual(skill_merge._blocks(text), ["# T", "```bash\nA\n\nB\n```", "~~~\nC\n\nD\n~~~", "E"])

    def test_blocks_of_the_other_are_carried_once_under_one_heading(self):
        keep = "# Deploy\n\nBuild it.\n\nShip it.\n"
        other = "---\nname: other\n---\n# Other deploy\n\nBuild it.\n\nTest it.\n\nShip it.\n"
        merged = skill_merge.merged_text(keep, other, "Other deploy")
        self.assertEqual(merged.count("Build it."), 1)
        self.assertEqual(merged.count("Ship it."), 1)
        self.assertIn("Test it.", merged)
        self.assertNotIn("name: other", merged, "the front matter of the other is not copied")
        self.assertIn("Other deploy", merged.split("\n\n## ")[1], "the heading says where the blocks come from")
        self.assertTrue(merged.startswith(keep.rstrip("\n")))

    def test_a_fenced_block_stays_whole_with_its_empty_lines(self):
        keep = "# Deploy\n\nBuild it.\n"
        other = "# Other\n\n```bash\nmake build\n\nmake ship\n```\n"
        merged = skill_merge.merged_text(keep, other, "Other")
        self.assertIn("```bash\nmake build\n\nmake ship\n```", merged)

    def test_the_same_blocks_in_other_words_of_spacing_add_nothing(self):
        keep = "# Deploy\n\nBuild   it\nnow.\n"
        self.assertEqual(skill_merge.merged_text(keep, "# Other\n\nBuild it now.\n", "Other"), keep)


if __name__ == "__main__":
    unittest.main()
