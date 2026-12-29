"""Before a model says that its work is done: what was written is looked at, whatever the project, and goes back to it while
something is still to do. A large project goes on by itself, and one that no longer advances stops."""

import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import app_context, core, creation_brief, loop_detection, project_permissions
from lutin.agent import closing_rounds, loop
from lutin.tools import commands, page_check, reading, work_check


class InAFolder(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lutin-work-")).resolve() / "project"
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root.parent, True)
        before = mock.patch.object(app_context, "root", lambda: self.root)
        before.start()
        self.addCleanup(before.stop)
        self.ctx = {}

    def wrote(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        work_check.wrote(self.ctx, path)
        return path


class WhatIsKnownOfTheWork(InAFolder):
    def look(self, can_run=True):
        return work_check.last_look(self.ctx, can_run)

    def test_nothing_written_nothing_said(self):
        self.assertEqual(self.look(), "")
        work_check.ran(self.ctx, "pytest", 1, "boom")
        self.assertEqual(self.look(), "", "a command that fails in a turn that changed nothing is the answer itself")

    def test_a_file_that_cannot_be_read_by_its_language_comes_first(self):
        self.wrote("app.py", "def f(:\n    pass\n")
        self.wrote("data.json", '{"a": }')
        told = self.look(can_run=False)
        self.assertIn("app.py", told)
        self.assertIn("data.json", told)

    def test_code_nobody_ran_is_said_until_a_command_runs(self):
        self.wrote("app.py", "print(1)\n")
        self.assertIn("app.py", self.look())
        self.assertEqual(self.look(can_run=False), "", "a mode without commands")
        work_check.ran(self.ctx, "python app.py", 0, "1")
        self.assertEqual(self.look(), "")
        self.wrote("app.py", "print(2)\n")
        self.assertIn("rien n'a été lancé depuis", self.look(), "changed since")

    def test_the_commands_of_the_project_are_named(self):
        (self.root / "package.json").write_text('{"scripts": {"test": "x"}}', encoding="utf-8")
        self.wrote("src/index.ts", "export const a = 1;\n")
        self.assertIn("`npm test`", self.look())

    def test_a_command_that_failed_comes_back_with_the_end_of_what_it_said(self):
        self.wrote("app.py", "print(1)\n")
        work_check.ran(self.ctx, "python -m unittest", 1, "x" * 5000 + "AssertionError: 1 != 2")
        told = self.look()
        self.assertIn("AssertionError: 1 != 2", told)
        self.assertLess(len(told), 2500)
        self.wrote("app.py", "print(2)\n")
        self.assertIn("`python -m unittest`", self.look(), "corrected: the same command is run again")

    def test_what_is_not_a_failure(self):
        self.wrote("app.py", "print(1)\n")
        for command, code in (("findstr /s x *.py", 1), ("git diff --exit-code", 1), ("npm start", None)):
            work_check.ran(self.ctx, command, code, "")
            self.assertEqual(self.look(), "", command)

    def test_texts_and_pages_are_not_code_to_run(self):
        self.wrote("notes.md", "# x")
        self.wrote("style.css", "a{}")
        self.wrote("index.html", '<script src="game.js"></script>')
        self.wrote("game.js", "var a = 1;")
        self.assertEqual(self.look(), "", "the page is played with its scripts")

    def test_a_person_who_refused_a_command_is_not_asked_again(self):
        self.wrote("app.py", "print(1)\n")
        work_check.refused(self.ctx)
        self.assertEqual(self.look(), "")

    def test_the_command_tool_says_how_it_ended(self):
        self.wrote("app.py", "print(1)\n")
        ended = [(3, b"boom", "")]
        with mock.patch.object(commands.process, "start_process", lambda *_a, **_k: ended[0]):
            commands.run_tool("make it", {**self.ctx, "accord": lambda *_a, **_k: True})
            self.assertIn("code 3", self.look())
            commands.run_tool("make it", {**self.ctx, "accord": lambda *_a, **_k: False})
        self.assertEqual(self.look(), "", "refused")

    def test_tasks_of_its_own_list(self):
        conv = {"taches": [{"texte": "a", "etat": "fait"}, {"texte": "the menu", "etat": "a_faire"}]}
        self.assertEqual(work_check.tasks_left(conv, self.ctx), "", "nothing done: a plan is shown, not carried out")
        self.wrote("a.txt", "x")
        self.assertEqual(work_check.tasks_left(conv, self.ctx), "", "a list left by another turn")
        self.ctx["taches_maj"] = True
        self.assertIn("the menu", work_check.tasks_left(conv, self.ctx))
        conv["taches"][1]["etat"] = "fait"
        self.assertEqual(work_check.tasks_left(conv, self.ctx), "")

    def test_the_folder_that_is_not_there_yet(self):
        self.wrote("src/app.py", "x = 1\n")
        told = reading.list_tool("conversations/x")
        self.assertIn("conversations/x", told)
        self.assertIn("src/", told, "what is really there")


class TheRounds(InAFolder):
    """The whole loop, with a model played by the test."""

    def turn(self, steps, request="Write a script that prints one.", **settings):
        asked, events = [], []
        conv = {"id": "", "messages": [{"role": "user", "content": request}]}

        def call_model(conv, r, emit, ctx, stop, body, msgs, tools, caps, flat):
            asked.append([str(m.get("content")) for m in msgs])
            return True, False, *steps(len(asked), ctx)

        def run_calls(conv, r, emit, ctx, stop, calls, tools, guard):
            for call in calls:
                args = call["function"]["arguments"]
                guard.noter_resultat("x", args, f"result {args}")
                if "contenu" in args:
                    path = self.root / args["chemin"]
                    path.write_text(args["contenu"], encoding="utf-8")
                    work_check.wrote(ctx, path)
                if "code" in args:
                    work_check.ran(ctx, args["commande"], args["code"], "out")
                conv["messages"].append({"role": "tool", "tool_name": "x", "content": "ok"})

        r = {**core.settings(), "mode": "technique", **settings}
        with (
            mock.patch.object(loop, "_call_model", call_model),
            mock.patch.object(loop, "_run_calls", run_calls),
            mock.patch.object(core, "conv_write"),
        ):
            loop.agent_loop(conv, r, events.append, {"conv": conv, **self.ctx}, threading.Event())
        return asked, [e["texte"] for e in events if e.get("type") == "info"], conv

    @staticmethod
    def call(**args):
        return "", "", [{"function": {"name": "x", "arguments": args}}]

    def test_write_try_correct_try_then_answer(self):
        played = [
            self.call(chemin="one.py", contenu="print(1\n"),
            ("Here is your script.", "", []),  # it does not parse
            self.call(chemin="one.py", contenu="print(2)\n"),
            ("Here is your script.", "", []),  # nobody ran it
            self.call(commande="python one.py", code=1),
            ("Here is your script.", "", []),  # it failed
            self.call(chemin="one.py", contenu="print(1)\n"),
            self.call(commande="python one.py", code=0),
            ("It prints one.", "", []),
        ]
        asked, said, conv = self.turn(lambda n, _ctx: played[n - 1])
        self.assertEqual(len(asked), len(played))
        self.assertIn("erreur de syntaxe", asked[2][-1])
        self.assertIn("rien n'a été lancé depuis", " ".join(asked[4]))
        self.assertIn("a échoué (code 1)", " ".join(asked[6]))
        self.assertEqual(conv["messages"][-1]["content"], "It prints one.")
        self.assertEqual(len([line for line in said if "vérifié" in line]), 3)

    def test_an_honest_answer_is_kept_the_second_time(self):
        def steps(n, _ctx):
            return self.call(chemin="one.py", contenu="print(1)\n") if n == 1 else ("I could not try it.", "", [])

        asked, _said, _conv = self.turn(steps)
        self.assertEqual(len(asked), 3)

    def test_a_large_work_goes_on_by_itself_and_a_chosen_number_is_a_limit(self):
        def steps(n, _ctx):
            return self.call(chemin=f"f{n}.txt", contenu="x") if n <= 40 else ("Done.", "", [])

        usual = core.DEFAULT_SETTINGS["tours_max"]
        asked, said, conv = self.turn(steps, tours_max=usual)
        self.assertEqual((len(asked), conv["messages"][-1]["content"]), (41, "Done."))
        self.assertFalse([line for line in said if "continue" in line])
        asked, said, _conv = self.turn(steps, tours_max=20)
        self.assertEqual(len(asked), 20)
        self.assertIn("continue", said[-1])

    def test_a_turn_that_learns_nothing_more_stops_at_the_usual_number(self):
        usual = core.DEFAULT_SETTINGS["tours_max"]
        asked, *_ = self.turn(lambda n, _ctx: self.call(chemin="same"), tours_max=usual)
        self.assertLessEqual(len(asked), usual)

    def test_a_page_stopped_half_way_goes_back_to_the_one_that_worked(self):
        page = self.root / "index.html"
        page.write_text("<p>good</p>", encoding="utf-8")
        ctx = {page_check.GOOD: {page: page.read_bytes()}, page_check.PAGES: [page]}
        page.write_text("<script>new THREE.Scene();</script>", encoding="utf-8")
        closing_rounds.ClosingRounds({"id": "", "messages": []}, {}, lambda _e: None, ctx).interrupted()
        self.assertEqual(page.read_text(encoding="utf-8"), "<p>good</p>")


class FilesInTheAnswer(InAFolder):
    ANSWER = (
        "Two files.\n```python fichier=src/a.py\nprint('a \"b\"')\n```\nAnd\n"
        '````markdown file="README.md"\n# x\n```\ncode\n```\n````\nRun it.\n```bash\npython src/a.py\n```'
    )

    def test_each_one_is_found_and_the_rest_stays(self):
        files, rest = creation_brief.files_in(self.ANSWER)
        self.assertEqual(files, [("src/a.py", "print('a \"b\"')\n"), ("README.md", "# x\n```\ncode\n```\n")])
        self.assertEqual(rest, "Two files.\n\nAnd\n\nRun it.\n```bash\npython src/a.py\n```")
        self.assertEqual(creation_brief.files_in("```python fichier=a.py\nprint(1)")[0], [], "cut short: not saved")

    def test_they_are_saved_by_the_tool_but_not_when_they_are_quoted(self):
        conv = {"id": "", "messages": [{"role": "user", "content": "q"}]}
        calls, _rest = loop._written_in_the_answer(conv, {}, self.ANSWER, lambda _e: None, [])
        self.assertEqual([c["function"]["arguments"]["chemin"] for c in calls], ["src/a.py", "README.md"])
        read = [{"role": "user", "content": "A document: " + self.ANSWER}]
        self.assertEqual(loop._written_in_the_answer(conv, {}, self.ANSWER, lambda _e: None, read), ([], self.ANSWER))


class Around(InAFolder):
    def test_a_long_reflection_only_where_it_is_not_an_hour(self):
        r = {"modele": "m", "num_ctx": 8192}
        for known, guessed, fast in (
            ({"speed": 40}, None, True),
            ({"speed": 6}, {"tok_s": 40}, False),
            (None, {"tok_s": 6}, False),
            (None, None, True),
        ):
            with (
                mock.patch.object(loop.measured_speed, "of_model", lambda *_a, known=known: known),
                mock.patch.object(loop.measured_speed, "predict", lambda *_a, guessed=guessed: guessed),
            ):
                self.assertEqual(loop._writes_fast(r), fast, (known, guessed))

    def test_what_gives_something_new(self):
        guard = loop_detection.Guard()
        for result in ("a", "a", "b", "Erreur : x"):
            guard.noter_resultat("lire", {"chemin": "x"}, result)
        self.assertEqual(guard.learnt, 2)

    def test_the_commands_of_other_projects(self):
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_a.py").write_text("", encoding="utf-8")
        (self.root / "app.csproj").write_text("<Project/>", encoding="utf-8")
        found = project_permissions.proposals(self.root)
        self.assertIn("python -m unittest discover -s tests", found)
        self.assertIn("dotnet test", found)

    def test_the_longer_window_stays_with_the_model(self):
        self.addCleanup(loop.ROOMY.clear)
        usual = core.DEFAULT_SETTINGS["num_ctx"]
        work = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "modifier"}}]}
        with (
            mock.patch.object(loop.fit_assistant, "roomier_window", lambda *_a: 49152),
            mock.patch.object(loop, "fit_window"),
        ):
            for messages, expected in (
                ([{"role": "user", "content": "hello"}], usual),
                ([{"role": "user", "content": "correct it"}, work], 49152),
                ([{"role": "user", "content": "hello"}], 49152),  # no reload when going back to this conversation
            ):
                r = {"num_ctx": usual, "modele": "m"}
                loop._room_to_work({"id": "c", "messages": messages}, r, lambda _e: None)
                self.assertEqual(r["num_ctx"], expected)


if __name__ == "__main__":
    unittest.main()
