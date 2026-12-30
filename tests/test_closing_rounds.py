"""Before a model says that its work is done: what was written is looked at, whatever the project, and goes back to it while
something is still to do. A large project goes on by itself, and one that no longer advances stops."""

import shutil
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import app_context, core, creation_brief, loop_detection, project_permissions, web
from lutin.agent import closing_rounds, loop, model_call, room
from lutin.tools import backups, commands, page_check, reading, work_check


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

    def test_what_was_already_so_is_not_the_work_of_this_turn(self):
        page = self.root / "old.py"
        page.write_text("def f(:\n", encoding="utf-8")
        self.ctx["tour"] = {"id": "turn-before", "fichiers": {}}
        backups.back_up(page, self.ctx)
        self.addCleanup(shutil.rmtree, core.DATA / "sauvegardes" / "turn-before", True)
        self.wrote("old.py", "def f(:\n# one more line\n")
        self.assertEqual(self.look(can_run=False), "", "Python 2, a template: the person's way of writing it")
        self.wrote("new.py", "def f(:\n")
        self.assertIn("new.py", self.look(can_run=False))

    def test_files_only_their_own_programs_read(self):
        self.wrote("tsconfig.json", '{\n  // strict\n  "a": "http://x", /* y */\n  "b": [1, 2,],\n}')
        self.wrote("App.js", "export default function App() {\n  return <div className='x'>hi</div>;\n}\n")
        self.wrote("templates/page.html", "<script>const user = {{ user | tojson }};</script>")
        self.wrote("lib/tool.js", "import fs from 'node:fs';\nexport const a = 1;\n")
        self.assertEqual(self.look(can_run=False), "")
        self.wrote("package.json", '{"a": 1,}')
        self.assertIn("package.json", self.look(can_run=False))

    def test_the_scripts_of_a_served_page_are_tried_by_the_program(self):
        (self.root / "app.py").write_text("from flask import Flask\n", encoding="utf-8")
        (self.root / "index.html").write_text('<script src="app.js"></script>', encoding="utf-8")
        self.wrote("app.js", "const a = 1;\n")
        self.assertIn("app.js", self.look())
        (self.root / "app.py").write_text("print(1)\n", encoding="utf-8")
        self.assertEqual(self.look(), "", "the page is opened by Lutin")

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

    def test_the_list_is_never_lost_by_the_way_it_is_sent(self):
        known = [{"texte": name, "etat": "a_faire"} for name in ("a", "b", "c")]
        self.assertEqual(len(web.tasks_given({"taches": '[{"texte": "a"}]'})), 1)
        self.assertEqual(web.tasks_given({"liste": []}), [], "an empty list, said so, ends the tasks")
        for args in ({}, {"texte": "a", "etat": "fait"}, {"liste": ""}, {"liste": None}):
            self.assertRaises(core.ToolError, web.tasks_given, args)
        told = web.normalize_tasks([{"id": 2, "status": "done"}], known)
        self.assertEqual(
            [(one["texte"], one["etat"]) for one in told], [("a", "a_faire"), ("b", "fait"), ("c", "a_faire")]
        )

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

    def test_a_turn_that_only_reads_ends_and_so_does_one_nobody_watches(self):
        usual = core.DEFAULT_SETTINGS["tours_max"]
        asked, *_ = self.turn(lambda n, _ctx: self.call(chemin=f"f{n}.txt"), tours_max=usual)
        self.assertEqual(len(asked), usual * loop.READING_BLOCKS)

        def writes(n, _ctx):
            return self.call(chemin=f"f{n}.txt", contenu="x")

        asked, *_ = self.turn(writes, tours_max=usual, _sans_personne=True)
        self.assertEqual(len(asked), usual)

    def test_a_stop_while_lutin_looks_keeps_the_answer(self):
        conv = {"id": "", "messages": [{"role": "user", "content": "q"}]}
        with (
            mock.patch.object(loop, "_call_model", return_value=(True, False, "Here it is.", "", [])),
            mock.patch.object(closing_rounds.ClosingRounds, "goes_on", side_effect=core.TurnStopped),
        ):
            self.assertRaises(
                core.TurnStopped,
                loop.agent_loop,
                conv,
                {**core.settings(), "mode": "technique"},
                lambda _e: None,
                {"conv": conv},
                threading.Event(),
            )
        self.assertEqual(conv["messages"][-1]["content"], "Here it is.")

    def test_a_file_too_long_for_one_answer_is_asked_once_in_smaller_ones(self):
        def steps(n, ctx):
            ctx["length_reached"] = True
            return "```html fichier=big.html\n<p>", "", []

        asked, said, conv = self.turn(steps)
        self.assertEqual(len(asked), 2)
        self.assertIn("Découpe", asked[1][-1])
        self.assertIn("big.html", said[-1])
        self.assertEqual(conv["messages"][-1][model_call.UNFINISHED], "length")
        asked, *_ = self.turn(steps, mode="discussion")
        self.assertEqual(len(asked), 1, "a mode that writes nothing asks for no file")

    def test_the_file_that_is_not_sure_is_asked_again_after_the_others(self):
        played = [
            ("```python fichier=a.txt\none\n```\n```markdown fichier=b.md\n# b", "", []),
            ("Done.", "", []),
        ]
        asked, _said, conv = self.turn(lambda n, _ctx: played[min(n, 2) - 1])
        self.assertTrue((self.root / "a.txt").is_file())
        self.assertIn("QUATRE", asked[1][-1])
        self.assertIn("b.md", asked[1][-1])
        self.assertEqual(conv["messages"][-1]["content"], "Done.")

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
        files, rest, _unsure = creation_brief.files_in(self.ANSWER)
        self.assertEqual(files, [("src/a.py", "print('a \"b\"')\n"), ("README.md", "# x\n```\ncode\n```\n")])
        self.assertEqual(rest, "Two files.\n\nAnd\n\nRun it.\n```bash\npython src/a.py\n```")
        for cut in (
            "```python fichier=a.py\nprint(1)",  # cut short
            "```markdown fichier=README.md\n# x\n```\npip install x\n```\nThe end.\n```",  # which fence ends it?
        ):
            files, rest, unsure = creation_brief.files_in(cut)
            self.assertEqual(
                (files, rest, unsure),
                ([], cut, [cut.split("=")[1].split("\n")[0]]),
                "half a file never replaces a whole one",
            )

    def test_the_sure_files_do_not_wait_for_the_one_that_is_not(self):
        code, readme = "```python fichier=app.py\nprint(1)\n```", "markdown fichier=README.md\n# x\n"
        launch = "To run it:\n```\npython app.py\n```"
        files, rest, unsure = creation_brief.files_in(f"{code}\n```{readme}```\n{launch}")
        self.assertEqual((files, unsure), ([("app.py", "print(1)\n")], ["README.md"]))
        self.assertEqual(rest, f"```{readme}```\n{launch}")
        # what the model was asked to write is taken
        files, rest, unsure = creation_brief.files_in(f"{code}\n````{readme}````\n{launch}")
        self.assertEqual(([one[0] for one in files], rest, unsure), (["app.py", "README.md"], launch, []))
        # cut in the middle of the second file, then of an explanation
        self.assertEqual(
            creation_brief.files_in(f"{code}\n```python fichier=b.py\nprint(")[::2],
            ([("app.py", "print(1)\n")], ["b.py"]),
        )
        self.assertEqual(creation_brief.files_in(f"{code}\n```bash\npython")[::2], ([], ["app.py"]))

    def test_a_readme_with_its_own_blocks(self):
        inside = "# x\n```bash\npip install x\n```\n## Use\n```python\nimport x\n```\nThe end."
        files, rest, unsure = creation_brief.files_in(f"Here.\n```markdown fichier=README.md\n{inside}\n```\nDone.")
        self.assertEqual((files, rest, unsure), ([("README.md", inside + "\n")], "Here.\n\nDone.", []))

    def test_they_are_saved_by_the_tool_but_not_when_they_are_quoted(self):
        conv = {"id": "", "messages": [{"role": "user", "content": "q"}]}
        calls, _rest = loop._written_in_the_answer(conv, {}, self.ANSWER, lambda _e: None, [])
        self.assertEqual([c["function"]["arguments"]["chemin"] for c in calls], ["src/a.py", "README.md"])
        read = [{"role": "user", "content": "A document: " + self.ANSWER}]
        self.assertEqual(loop._written_in_the_answer(conv, {}, self.ANSWER, lambda _e: None, read), ([], self.ANSWER))
        # what the person typed is theirs to have saved, and one quotation does not lose the other files
        typed = "Save this for me: " + self.ANSWER
        conv["messages"][0]["content"] = typed
        asked = [{"role": "user", "content": typed}]
        self.assertEqual(len(loop._written_in_the_answer(conv, {}, self.ANSWER, lambda _e: None, asked)[0]), 2)
        asked.append({"role": "user", "content": "A document: # x\n```\ncode\n```\n"})
        calls, _rest = loop._written_in_the_answer(conv, {}, self.ANSWER, lambda _e: None, asked)
        self.assertEqual([c["function"]["arguments"]["chemin"] for c in calls], ["src/a.py"])

    def test_a_word_typed_by_the_person_does_not_hide_a_quotation(self):
        conv = {"id": "", "messages": [{"role": "user", "content": "ok"}]}
        script = "```bash fichier=a.sh\necho ok\n```"
        read = [{"role": "user", "content": "ok"}, {"role": "tool", "content": "A page: echo ok"}]
        self.assertEqual(loop._written_in_the_answer(conv, {}, script, lambda _e: None, read)[0], [])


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

    def test_a_long_window_is_not_a_model_larger_than_the_card(self):
        from lutin import model_fit

        card = types.SimpleNamespace(vram_go=24)
        gb = 1024**3
        with (
            mock.patch.object(model_fit, "ready_profile", return_value=types.SimpleNamespace(gpus=[card])),
            mock.patch("lutin.hardware.integrated_is", return_value=False),
            mock.patch.object(core, "engine_state", return_value={"tailles": {"wide": 20 * gb, "large": 40 * gb}}),
        ):
            self.assertFalse(model_call._larger_than_the_card("wide", 26 * gb), "a smaller window brings it back whole")
            self.assertTrue(model_call._larger_than_the_card("large", 45 * gb))
            self.assertTrue(model_call._larger_than_the_card("unknown", 26 * gb))

    def test_the_longer_window_stays_with_the_model(self):
        self.addCleanup(room.GIVEN.clear)
        usual = core.DEFAULT_SETTINGS["num_ctx"]
        work = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "modifier"}}]}
        settings = {"num_ctx": usual, "modele": "m", "moteur": "e"}
        with mock.patch.object(room.fit_assistant, "roomier_window", lambda *_a: 49152):
            self.assertFalse(room.give({"messages": [{"role": "user", "content": "hello"}]}, dict(settings)))
            self.assertEqual(room.wanted(settings, usual), usual)
            made = {"messages": [{"role": "user", "content": "correct it"}, work]}
            self.assertTrue(room.give(made, dict(settings)))
            self.assertFalse(room.give(made, dict(settings)), "given once")
        # the next turn, another conversation, a title: the same window, or the engine loads the model again
        self.assertEqual(room.wanted(settings, usual), 49152)
        self.assertEqual(room.wanted(dict(settings, modele="other"), usual), usual)
        self.assertEqual(room.wanted(dict(settings, num_ctx=8192), 8192), 8192, "the person's own choice")
        room.forget(settings)  # it ran out of memory
        with mock.patch.object(room.fit_assistant, "roomier_window", lambda *_a: 49152):
            self.assertFalse(room.give(made, dict(settings)))
        self.assertEqual(room.wanted(settings, usual), usual)


class WhatTheThoughtsHold(unittest.TestCase):
    PAGE = "<!DOCTYPE html>\n<html><body>" + "<p>a line of the game</p>\n" * 150 + "</body></html>"

    def call(self, reasoning, **ctx):
        self.said = []
        return types.SimpleNamespace(
            content="",
            calls=[],
            reasoning=reasoning,
            ctx=ctx,
            conv={"messages": []},
            retry_write="",
            emit=self.said.append,
        )

    def test_a_whole_page_becomes_the_answer(self):
        current = model_call._Attempt({})
        call = self.call("Plan.\n```html fichier=game.html\n" + self.PAGE, **{page_check.CREATION: "game"})
        self.assertTrue(model_call._thought_enough(call, current))
        self.assertEqual(creation_brief.files_in(call.content)[0], [("game.html", self.PAGE + "\n")])
        self.assertNotIn("a line of the game", call.reasoning)
        self.assertEqual(len(self.said), 1)

    def test_a_sketch_and_an_ordinary_question_do_not(self):
        current = model_call._Attempt({})
        for reasoning, kind in (
            (self.PAGE, ""),
            (self.PAGE[:900] + "</html>", "game"),
            (self.PAGE.replace("<body>", "<body>\n<!-- ... the rest -->"), "game"),
            (self.PAGE + "\nNow I check it.", "game"),
        ):
            self.assertFalse(model_call._thought_enough(self.call(reasoning, **{page_check.CREATION: kind}), current))

    def test_long_thoughts_are_cut_once_and_given_back(self):
        current = model_call._Attempt({}, thinking_since=time.monotonic() - 400, thoughts=2000)
        ctx = {model_call.THINKS_AT_MOST: 300}
        call = self.call("x" * 9000, **ctx)
        self.assertTrue(model_call._thought_enough(call, current))
        self.assertTrue(current.thought_long)
        call.retry_write = "my plan"
        self.assertIn("my plan", model_call._write_now(call)["content"])
        self.assertFalse(model_call._thought_enough(call, current), "once")
        self.assertFalse(model_call._thought_enough(self.call("x"), current), "no limit was set")
        long = [{"role": "user", "content": "q"}, *({"role": "tool", "content": "x" * 9000} for _ in range(30))]
        sent = types.SimpleNamespace(
            body={"messages": long, "options": {}, "think": True}, base_messages=long, r={"num_ctx": 8192}, tools=[]
        )
        sent.retry_write, sent.retry_tool, sent.retry_empty, sent.retry_repetition = "my plan", "", False, False
        sent.flat = False
        retried = model_call._attempt_body(sent, 1)["messages"]
        self.assertLess(sum(len(str(m["content"])) for m in retried), 8192 * 3, "it fits the window like the first one")
        current.thoughts = 12000
        self.assertFalse(
            model_call._thought_enough(self.call("x", **ctx), current), "a machine that writes fast may think"
        )


if __name__ == "__main__":
    unittest.main()
