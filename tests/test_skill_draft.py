"""`/learn` (LEARNING-004, ADR 0024): a skill drafted from a document, as a proposal the person validates.

What is fixed here: the draft has the seven sections in order (When to use, Requirements, Procedure, Pitfalls, Security,
Verification, Examples); EVERY command it names is checked on this machine (a builtin, a program found on the PATH, or a
script of the project) and a draft naming one that does not exist is REFUSED, so is one a hardline rule names, one that
holds a secret or hidden characters; the drafting is a model turn with no tool, read-only, whose conversation is not
kept; the draft is a proposal and the file is written only when the person accepts (the commands are checked again
then), never automatic; accepting makes a version of the skill and undoing removes it unless it changed meanwhile. The
model is a fake turn; `shutil.which` is replaced so that no result depends on the machine."""

import random
import shutil
import string
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import app_context, proposals, skill_draft, skill_versions, storage, turn_runner  # noqa: E402

A = P.A
# shaped like a key, drawn when the test runs: no key-like text in the repository (gitleaks reads it)
KEY = "".join(("gh", "p_", "".join(random.Random(21).choice(string.ascii_letters + string.digits) for _ in range(36))))
ON_THIS_MACHINE = {"git", "python", "npm", "sudo"}

GOOD = """# Release the site

## When to use
When the site must be published after the content changed.

## Requirements
- `git` is installed
- the script `scripts/build.py` exists

## Procedure
1. Build the pages:

```bash
python scripts/build.py --clean
git status --short
```

2. Publish with `npm run publish`.

## Pitfalls
Never publish from a dirty tree.

## Security
Nothing is sent anywhere by these steps.

## Verification
```bash
$ git log -1
```

## Examples
```text
frobnicate --all   (this is output, not a command)
```
"""


def draft(**swap):
    """GOOD with one text replaced."""
    text = GOOD
    for old, new in swap.items():
        key = old.replace("__", " ")
        assert key in text, key
        text = text.replace(key, new)
    return text


def fake_which(name, *a, **k):
    return "/usr/bin/" + name if name in ON_THIS_MACHINE else None


class Base(P.Base):
    def setUp(self):
        super().setUp()
        # a work folder outside Lutin's data (the tools refuse that one)
        self.root = Path(tempfile.mkdtemp(prefix="lutin-learn-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        context = app_context.turn_root(self.root)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (self.root / "skills").mkdir()
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "build.py").write_text("print('built')\n", encoding="utf-8")
        (self.root / "docs").mkdir()
        (self.root / "docs" / "release-notes.md").write_text("How we release: build, then publish.\n", encoding="utf-8")
        patch = mock.patch.object(skill_draft.shutil, "which", fake_which)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(A.save_settings, {"apprentissage_auto": []})


class Parsing(Base):
    def test_a_good_draft_passes_and_names_its_commands(self):
        checked = skill_draft.check(GOOD)
        self.assertEqual(checked["title"], "Release the site")
        self.assertEqual(list(checked["sections"]), list(skill_draft.SECTIONS))
        found = {item["command"] for item in checked["commands"]}
        self.assertEqual(found, {"git", "python", "scripts/build.py"})
        self.assertTrue(all(item["found"] for item in checked["commands"]))

    def test_a_fence_around_the_whole_draft_is_taken_off(self):
        checked = skill_draft.check("```markdown\n" + GOOD + "```\n")
        self.assertEqual(checked["title"], "Release the site")

    def test_the_description_line_the_model_lists_is_added(self):
        checked = skill_draft.check(GOOD)
        self.assertRegex(checked["text"], r"(?m)^À lire quand .*site must be published")
        again = skill_draft.check(checked["text"])
        self.assertEqual(again["text"].count("À lire quand"), 1, "not added twice")

    def test_a_draft_that_is_not_in_the_format_is_refused(self):
        for bad in (
            "no title\n" + GOOD.split("\n", 1)[1],
            GOOD.replace("## Security\nNothing is sent anywhere by these steps.\n\n", ""),
            GOOD.replace("## Pitfalls", "## Warnings"),
            GOOD.replace(
                "## When to use\nWhen the site must be published after the content changed.\n", "## When to use\n"
            ),
            GOOD + "\n## Extra\nmore\n",
            GOOD.replace("## Requirements", "## Zeta")
            .replace("## Procedure", "## Requirements")
            .replace("## Zeta", "## Procedure"),
            "",
            "   ",
            "x" * (skill_draft.MAX_DRAFT + 1),
        ):
            with self.subTest(bad=bad[:40]), self.assertRaises(skill_draft.DraftError) as caught:
                skill_draft.check(bad)
            self.assertEqual(caught.exception.code, "invalid_draft")

    def test_a_secret_or_a_hidden_character_is_refused(self):
        with self.assertRaises(skill_draft.DraftError) as caught:
            skill_draft.check(draft(Never__publish="Use the token " + KEY + " to publish"))
        self.assertEqual(caught.exception.code, "secret")
        with self.assertRaises(skill_draft.DraftError) as caught:
            skill_draft.check(draft(Never__publish="Never" + chr(0x202E) + " publish"))
        self.assertEqual(caught.exception.code, "hidden_characters")


class Commands(Base):
    def block(self, *lines):
        return draft(**{"git status --short": "git status --short\n" + "\n".join(lines)})

    def missing(self, text):
        with self.assertRaises(skill_draft.DraftError) as caught:
            skill_draft.check(text)
        self.assertEqual(caught.exception.code, "missing_commands")
        return [item["command"] for item in caught.exception.details]

    def test_a_command_that_does_not_exist_refuses_the_draft(self):
        self.assertEqual(self.missing(self.block("lutin-frobnicate --all")), ["lutin-frobnicate"])

    def test_every_missing_command_is_listed_once(self):
        found = self.missing(self.block("nopeone a", "nopetwo b", "nopeone c"))
        self.assertEqual(sorted(found), ["nopeone", "nopetwo"])

    def test_chains_pipes_prompts_comments_and_variables_are_read(self):
        self.assertEqual(self.missing(self.block("git log | nopepipe && echo ok; nopesemi")), ["nopepipe", "nopesemi"])
        self.assertEqual(self.missing(self.block("$ nopeprompt --x")), ["nopeprompt"])
        self.assertEqual(self.missing(self.block("FLAG=1 NAME=a nopeenv run")), ["nopeenv"])
        skill_draft.check(self.block("# a comment with nopecomment inside", "echo $HOME", "cd scripts", "export A=1"))

    def test_a_wrapper_hands_over_to_the_program_it_runs(self):
        self.assertEqual(self.missing(self.block("sudo nopewrapped --now")), ["nopewrapped"])
        skill_draft.check(self.block("sudo git status"))

    def test_a_script_of_the_project_is_found_and_a_missing_one_is_not(self):
        skill_draft.check(self.block("./scripts/build.py", "python scripts/build.py"))
        self.assertEqual(self.missing(self.block("./scripts/missing.sh")), ["./scripts/missing.sh"])
        self.assertEqual(self.missing(self.block("python scripts/missing.py")), ["scripts/missing.py"])

    def test_a_path_that_leaves_the_project_is_not_a_project_script(self):
        outside = self.root.parent / "outside-script.sh"
        outside.write_text("echo hi\n", encoding="utf-8")
        self.addCleanup(outside.unlink)
        self.assertEqual(self.missing(self.block("../outside-script.sh")), ["../outside-script.sh"])

    def test_only_shell_blocks_hold_commands_and_requirements_name_programs(self):
        skill_draft.check(
            draft(
                **{
                    "```text\nfrobnicate --all": '```json\n{"run": "frobnicate --all"}\n```\n\n```text\nfrobnicate --all'
                }
            )
        )
        self.assertEqual(self.missing(draft(**{"- `git` is installed": "- `nopetool` is installed"})), ["nopetool"])
        skill_draft.check(
            draft(**{"Publish with `npm run publish`": "Publish with `nopeinline run`"})
        )  # inline code of a procedure is prose

    def test_a_command_the_hardline_rules_name_is_refused_even_if_it_exists(self):
        with (
            mock.patch.object(skill_draft.shutil, "which", lambda name, *a, **k: "/bin/" + name),
            self.assertRaises(skill_draft.DraftError) as caught,
        ):
            skill_draft.check(self.block("rm -rf /"))
        self.assertEqual(caught.exception.code, "unsafe_command")


class Source(Base):
    def test_a_file_of_the_project_is_read(self):
        text, label = skill_draft.read_source(path="docs/release-notes.md")
        self.assertIn("build, then publish", text)
        self.assertIn("release-notes.md", label)

    def test_pasted_text_is_taken_and_a_choice_is_required(self):
        self.assertEqual(skill_draft.read_source(text="  some steps  ")[0], "some steps")
        for kwargs in ({}, {"text": "  "}, {"path": "docs/release-notes.md", "text": "x"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(skill_draft.DraftError) as caught:
                skill_draft.read_source(**kwargs)
            self.assertEqual(caught.exception.code, "no_source")

    def test_what_is_outside_the_project_or_missing_or_hidden_is_refused(self):
        outside = self.root.parent / "outside-doc.md"
        outside.write_text("secret plan\n", encoding="utf-8")
        self.addCleanup(outside.unlink)
        for kwargs, code in (
            ({"path": "../outside-doc.md"}, "bad_source"),
            ({"path": "docs/nope.md"}, "bad_source"),
            ({"path": "docs"}, "bad_source"),
            ({"text": "steps" + chr(0x200B) + " here"}, "hidden_characters"),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(skill_draft.DraftError) as caught:
                skill_draft.read_source(**kwargs)
            self.assertEqual(caught.exception.code, code)

    def test_a_long_document_is_cut_and_says_so(self):
        text, _label = skill_draft.read_source(text="a" * (skill_draft.MAX_SOURCE + 500))
        self.assertLessEqual(len(text), skill_draft.MAX_SOURCE + 200)
        self.assertIn("…", text[-200:])


class Drafting(Base):
    """The model is a fake turn that answers with a draft."""

    def fake_turn(self, answer, seen):
        def turn(conv, request, emit, settings=None, stop=None, replace=None, identity="", read_only=False, **options):
            seen.append({"request": request, "mode": (settings or {}).get("mode"), "read_only": read_only})
            if answer is not None:
                conv["messages"] += [{"role": "user", "content": request}, {"role": "assistant", "content": answer}]
                storage.conv_write(conv)

        return turn

    def learn(self, answer, **kwargs):
        seen = []
        with mock.patch.object(A, "turn", self.fake_turn(answer, seen)):
            result = skill_draft.propose_from(**({"path": "docs/release-notes.md"} | kwargs))
        self.seen = seen
        return result

    def test_a_draft_from_a_fixture_document_with_a_missing_command_is_refused(self):
        bad = GOOD.replace("git status --short", "lutin-frobnicate --all")
        with self.assertRaises(skill_draft.DraftError) as caught:
            self.learn(bad)
        self.assertEqual(caught.exception.code, "missing_commands")
        self.assertEqual([item["command"] for item in caught.exception.details], ["lutin-frobnicate"])
        self.assertEqual(proposals.listing("proposed", kind=proposals.SKILL_NEW), [], "no proposal")
        self.assertEqual(list((self.root / "skills").iterdir()), [], "nothing written")

    def test_a_good_draft_becomes_a_proposal_and_writes_nothing(self):
        found = self.learn(GOOD)
        self.assertEqual(
            (found["kind"], found["target"], found["status"], found["job"]),
            ("skill_new", {"skill": "skills/release-the-site.md"}, "proposed", "learn"),
        )
        self.assertIn("Release the site", found["change"]["text"])
        self.assertIn("## Examples", found["change"]["skill_text"])
        self.assertEqual(found["evidence"]["source"], "docs/release-notes.md")
        self.assertEqual(
            sorted(item["command"] for item in found["evidence"]["commands"]), ["git", "python", "scripts/build.py"]
        )
        self.assertEqual(list((self.root / "skills").iterdir()), [], "the file is written when the person accepts")

    def test_the_drafting_turn_has_no_tool_is_read_only_and_leaves_no_conversation(self):
        before = {c["id"] for c in storage.conv_list()}
        self.learn(GOOD)
        (call,) = self.seen
        self.assertEqual((call["mode"], call["read_only"]), ("discussion", True))
        self.assertIn("build, then publish", call["request"], "the document is given to the model")
        self.assertIn("When to use", call["request"], "so is the format")
        self.assertEqual({c["id"] for c in storage.conv_list()}, before)

    def test_pasted_text_and_a_chosen_name(self):
        found = self.learn(GOOD, path=None, text="Steps: build then publish.", name="release.md")
        self.assertEqual(found["target"], {"skill": "skills/release.md"})
        self.assertEqual(found["evidence"]["source"], "texte collé")

    def test_a_name_that_is_taken_or_not_a_skill_name_is_refused(self):
        (self.root / "skills" / "release.md").write_text("# Mine\n", encoding="utf-8")
        for name in ("release.md", "../x.md", "no extension"):
            with self.subTest(name=name), self.assertRaises(skill_draft.DraftError) as caught:
                self.learn(GOOD, name=name)
            self.assertIn(caught.exception.code, ("exists", "invalid_name"))
        self.assertEqual((self.root / "skills" / "release.md").read_text(encoding="utf-8"), "# Mine\n")

    def test_a_model_that_says_nothing_or_a_busy_machine_is_said(self):
        with self.assertRaises(skill_draft.DraftError) as caught:
            self.learn(None)
        self.assertEqual(caught.exception.code, "no_answer")
        with (
            mock.patch.object(turn_runner, "run_turn", side_effect=turn_runner.TurnRefused(turn_runner.TOO_MANY_TURNS)),
            self.assertRaises(skill_draft.DraftError) as caught,
        ):
            skill_draft.propose_from(path="docs/release-notes.md")
        self.assertEqual(caught.exception.code, "busy")

    def test_a_skill_is_never_automatic(self):
        A.save_settings({"apprentissage_auto": ["skill_new", "fact"]})
        self.assertFalse(proposals.automatic("skill_new"))
        self.assertEqual(self.learn(GOOD)["status"], "proposed")
        self.assertEqual(list((self.root / "skills").iterdir()), [])


class Deciding(Base):
    def proposal(self):
        seen = []
        with mock.patch.object(A, "turn", Drafting.fake_turn(self, GOOD, seen)):
            return skill_draft.propose_from(path="docs/release-notes.md")

    def test_accepting_writes_the_skill_as_a_version(self):
        found = self.proposal()
        done = proposals.accept(found["id"], by="user")
        self.assertEqual(done["status"], "validated")
        f = self.root / "skills" / "release-the-site.md"
        self.assertIn("## Verification", f.read_text(encoding="utf-8"))
        self.assertIn("release-the-site.md", [name for name, _title in storage.list_skills()])
        versions = skill_versions.versions("skills/release-the-site.md")
        self.assertEqual((versions[0]["author"], versions[0]["source"]), ("user", "proposal:" + found["id"]))

    def test_the_commands_are_checked_again_when_the_person_accepts(self):
        found = self.proposal()
        with (
            mock.patch.object(skill_draft.shutil, "which", lambda name, *a, **k: None),
            self.assertRaises(skill_draft.DraftError),
        ):
            proposals.accept(found["id"], by="user")
        self.assertEqual(proposals.get(found["id"])["status"], "proposed")
        self.assertFalse((self.root / "skills" / "release-the-site.md").exists())

    def test_the_person_may_edit_the_draft_and_the_edit_is_checked_too(self):
        found = self.proposal()
        with self.assertRaises(skill_draft.DraftError):
            proposals.accept(found["id"], by="user", text=GOOD.replace("git status --short", "nopeedit now"))
        done = proposals.accept(found["id"], by="user", text=GOOD.replace("Never publish", "Do not publish"))
        self.assertEqual(done["status"], "validated")
        self.assertIn("Do not publish", (self.root / "skills" / "release-the-site.md").read_text(encoding="utf-8"))

    def test_a_skill_that_appeared_meanwhile_is_not_overwritten(self):
        found = self.proposal()
        (self.root / "skills" / "release-the-site.md").write_text("# Mine\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            proposals.accept(found["id"], by="user")
        self.assertEqual((self.root / "skills" / "release-the-site.md").read_text(encoding="utf-8"), "# Mine\n")
        self.assertEqual(proposals.get(found["id"])["status"], "proposed")

    def test_refusing_writes_nothing(self):
        found = self.proposal()
        proposals.refuse(found["id"], by="user")
        self.assertEqual(list((self.root / "skills").iterdir()), [])

    def test_undo_removes_the_skill_unless_it_changed_meanwhile(self):
        found = self.proposal()
        proposals.accept(found["id"], by="user")
        proposals.undo(found["id"], by="user")
        self.assertFalse((self.root / "skills" / "release-the-site.md").exists())
        self.assertEqual(skill_versions.versions("skills/release-the-site.md")[0]["text"], "", "it can come back")
        again = self.proposal()
        proposals.accept(again["id"], by="user")
        f = self.root / "skills" / "release-the-site.md"
        f.write_text(f.read_text(encoding="utf-8") + "\nMy own note.\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            proposals.undo(again["id"], by="user")
        self.assertTrue(f.is_file(), "what the person added is not deleted")

    def test_a_skill_proposal_cannot_target_anything_but_skills(self):
        for target in ({"skill": "src/lutin/x.md"}, {"skill": "../skills/x.md"}, {"skill": "skills/a/b.md"}, {}):
            with self.subTest(target=target), self.assertRaises(ValueError):
                proposals.propose("skill_new", target, {"text": "x", "skill_text": GOOD})


if __name__ == "__main__":
    unittest.main()
