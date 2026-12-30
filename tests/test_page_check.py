"""A page the assistant writes is read again: what keeps it from working goes back to the model, and is never followed by
« it is fixed »."""

import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import app_context, core, page_player
from lutin.agent import closing_rounds, loop, room
from lutin.tools import backups, page_check, paths, syntax_check, writing


class InAFolder(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lutin-page-")).resolve() / "notes"
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root.parent, True)
        before = mock.patch.object(app_context, "root", lambda: self.root)
        before.start()
        self.addCleanup(before.stop)

    def page(self, body, name="index.html"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path


class WhatIsSeen(InAFolder):
    def seen(self, body):
        return " / ".join(page_check.problems(self.page(body)))

    def test_a_library_used_and_never_loaded(self):
        (self.root / "game.js").write_text("const scene = new THREE.Scene();", encoding="utf-8")
        self.assertIn("THREE is not defined", self.seen('<script src="game.js"></script>'))

    def test_a_library_loaded_whatever_the_way(self):
        use = "<script>const scene = new THREE.Scene();</script>"
        for loaded in (
            '<script src="https://cdn.example/three.min.js"></script>' + use,
            "<script>var THREE = {Scene: function () {}};</script>" + use,
            "<script>(function (THREE) { new THREE.Scene(); })(window.x);</script>",
            '<script type="importmap">{"imports": {"three": "https://cdn.example/three.module.js"}}</script>'
            '<script type="module">import * as THREE from "three"; new THREE.Scene();</script>',
            "<script>if (typeof THREE !== 'undefined') { new THREE.Scene(); }</script>",
            "<script>// new THREE.Scene()\nconst text = 'THREE.Scene';</script>",
        ):
            self.assertEqual(self.seen(loaded), "", loaded)

    def test_a_file_that_is_not_there(self):
        self.assertIn("lib/ammo.js", self.seen('<script src="lib/ammo.js"></script>'))
        self.assertIn("style.css", self.seen('<link rel="stylesheet" href="style.css?v=2">'))
        self.page("body{}", "style.css")
        self.assertEqual(self.seen('<link rel="stylesheet" href="style.css?v=2"><a href="#top">x</a>'), "")

    def test_what_a_browser_refuses_after_a_double_click(self):
        self.page("[1]", "table.json")
        self.assertIn("fetch", self.seen("<script>fetch('table.json').then(r => r.json())</script>"))
        self.assertEqual(self.seen("<script>fetch('https://example.org/table.json')</script>"), "")
        self.page("export const a = 1;", "a.js")
        self.assertIn("module", self.seen('<script type="module" src="a.js"></script>'))
        self.assertIn("importmap", self.seen('<script type="module">import x from "three";</script>'))

    def test_an_element_the_page_does_not_have(self):
        script = "<script>document.getElementById('score').textContent = 1;</script>"
        self.assertIn("score", self.seen("<p id=points></p>" + script))
        self.assertEqual(self.seen('<p id="score"></p>' + script), "")

    def test_an_ordinary_page_has_nothing_to_say(self):
        self.assertEqual(
            self.seen(
                "<!doctype html><title>x</title><canvas id='c'></canvas><script>"
                "const g = document.getElementById('c').getContext('2d'); g.fillRect(0, 0, 9, 9);</script>"
            ),
            "",
        )


class WhatIsLeftAlone(InAFolder):
    """A page that a program makes or sends does not open by a double-click: nothing is said about it."""

    BODY = '<script type="module" src="/src/main.js"></script><script>fetch("/api/list"); new THREE.Scene();</script>'

    def test_the_pages_of_a_project_with_its_own_server(self):
        page = self.page(self.BODY.replace("/src", "src"))
        self.assertTrue(page_check.problems(page))
        for name, body in (
            ("package.json", '{"devDependencies": {"vite": "^7.0.0"}}'),
            ("requirements.txt", "Flask==3.1\n"),
            ("manage.py", ""),
        ):
            self.page(body, name)
            self.assertEqual(page_check.problems(page), [], name)
            self.assertTrue(
                page_check.problems(page, finished=True), "what was asked for on its own is still looked at"
            )
            (self.root / name).unlink()

    def test_a_template_and_addresses_from_the_root(self):
        self.assertEqual(page_check.problems(self.page("<p>{{ name }}</p>" + self.BODY, "a.html")), [])
        self.assertEqual(page_check.problems(self.page(self.BODY, "views/b.html")), [])
        self.assertEqual(page_check.problems(self.page(self.BODY, "c.html")), [])

    def test_a_page_filled_in_by_the_browser_is_not_a_template(self):
        vue = '<script src="https://cdn.example/vue.global.js"></script><p>{{ name }}</p><script>new THREE.Scene();</script>'
        self.assertTrue(page_check.problems(self.page(vue)))

    def test_what_was_already_wrong_belongs_to_the_person(self):
        page = self.page("<script>new THREE.Scene();</script>")
        ctx = {"tour": {"id": "page-before", "fichiers": {}}}
        backups.back_up(page, ctx)
        self.addCleanup(shutil.rmtree, core.DATA / "sauvegardes" / "page-before", True)
        self.page("<script>new THREE.Scene(); new PIXI.Application();</script>")
        ((_name, told),) = page_check.last_look(dict(ctx, **{page_check.PAGES: [page]}))
        self.assertEqual(len(told), 1)
        self.assertIn("PIXI", told[0])
        self.assertTrue(page_check.were_there([("index.html", told)], ctx))

    def test_the_version_that_worked_never_replaces_the_work_of_the_person(self):
        page = self.page("good")
        ctx = {"tour": {"id": "page-hand", "conversation": "", "fichiers": {}}, page_check.GOOD: {page: b"good"}}
        self.addCleanup(shutil.rmtree, core.DATA / "sauvegardes" / "page-hand", True)
        backups.back_up(page, ctx)
        self.page("worse")
        backups.record_after(ctx, page)
        self.page("written by hand meanwhile")
        self.assertFalse(page_check.put_back(ctx))
        self.assertEqual(page.read_text(encoding="utf-8"), "written by hand meanwhile")

    def test_a_style_of_the_person_beside_the_page_is_theirs(self):
        page, style = self.page("good"), self.page("p{}", "style.css")
        ctx = {"tour": {"id": "page-style", "conversation": "", "fichiers": {}}}
        self.addCleanup(shutil.rmtree, core.DATA / "sauvegardes" / "page-style", True)
        ctx[page_check.GOOD] = {page: b"good", style: b"p{}"}
        backups.back_up(page, ctx)
        self.page("worse")
        backups.record_after(ctx, page)
        self.page("p{color:red}", "style.css")  # the turn never wrote this one
        self.assertFalse(page_check.put_back(ctx))
        self.assertEqual(style.read_text(encoding="utf-8"), "p{color:red}")

    def test_a_page_with_libraries_from_the_internet_is_not_judged_in_strict_offline_mode(self):
        page = self.page('<script src="https://code.jquery.com/jquery.js"></script><script>$("p");</script>')
        ctx = {"tour": {"id": "page-away", "fichiers": {}}, "outils_autorises": {"apercu_page"}}
        self.addCleanup(shutil.rmtree, core.DATA / "sauvegardes" / "page-away", True)
        backups.back_up(page, ctx)
        broken = page_player.Seen(errors_playing=["$ is not defined"])
        for strict, plays in ((True, 0), (False, 1)):
            ctx[page_check.PAGES], ctx[page_check.PLAYED] = [page], {page}
            with (
                mock.patch.object(page_player, "play", return_value=broken) as play,
                mock.patch.object(page_check.offline, "is_active", return_value=strict),
            ):
                found = page_check.last_look(ctx)
            self.assertEqual((play.call_count, len(found)), (plays, plays))

    def test_a_library_kept_in_the_folder_is_not_unfinished_work(self):
        self.page("function a(){}" * 300, "lib/three.min.js")
        page = self.page('<script src="lib/three.min.js"></script>')
        self.assertEqual(page_check.problems(page, finished=True), [])


class WhatTheModelIsTold(InAFolder):
    def test_a_colour_changed_is_not_played_and_a_stop_is_heard(self):
        page = self.page('<link rel="stylesheet" href="a.css"><script src="a.js"></script>')
        style, script = self.page("p{}", "a.css"), self.page("var a;", "a.js")
        ctx = {"outils_autorises": {"apercu_page"}, "stop": threading.Event()}
        with mock.patch.object(page_player, "play", return_value=page_player.Seen()) as play:
            page_check.noted(style, "p{}", ctx)
            page_check.last_look(ctx)
            play.assert_not_called()
            page_check.noted(script, "var a;", ctx)
            page_check.last_look(ctx)
            self.assertIs(play.call_args.kwargs["stop"], ctx["stop"])
        page_check.noted(page, page.read_text(encoding="utf-8"), ctx)
        ctx["stop"].set()
        with mock.patch.object(page_player, "play", side_effect=page_player.PlayerError("stopped")):
            self.assertRaises(core.TurnStopped, page_check.last_look, ctx)
        self.assertEqual(ctx[page_check.PAGES], [page], "not looked at yet: what comes after a stop knows it")

    def test_the_result_of_a_write_says_it_for_the_page_and_for_its_script(self):
        page = self.page('<script src="game.js"></script>')
        ctx = {}
        script = self.root / "game.js"
        script.write_text("new THREE.Scene();", encoding="utf-8")
        told = page_check.noted(script, script.read_text(encoding="utf-8"), ctx)
        self.assertIn("index.html", told)
        self.assertIn("THREE", told)
        self.assertEqual(ctx[page_check.PAGES], [page])
        self.assertEqual(page_check.noted(self.root / "notes.md", "x", ctx), "")

    def test_the_last_look_speaks_once_for_each_write(self):
        page = self.page("<script>new THREE.Scene();</script>")
        ctx = {page_check.PAGES: [page]}
        found = page_check.last_look(ctx)
        self.assertEqual(found[0][0], "index.html")
        self.assertIn("THREE", page_check.reminder(found))
        self.assertEqual(page_check.last_look(ctx), [], "nothing was written since")

    def test_every_page_is_played_unless_the_person_took_the_tool_away(self):
        page = self.page("<p>x</p>")
        seen = page_player.Seen(errors=["TypeError: x"], keys=("KeyA",))
        with mock.patch.object(page_player, "play", return_value=seen) as play:
            tools = {"apercu_page"}
            self.assertEqual(page_check.last_look({page_check.PAGES: [page], "outils_autorises": {"ecrire"}}), [])
            play.assert_not_called()
            ctx = {page_check.PAGES: [page], "outils_autorises": tools}
            ((name, told),) = page_check.last_look(ctx)
            self.assertEqual((name, len(told)), ("index.html", 1))
            self.assertIn("TypeError: x", told[0])
            self.assertIn("KeyA", page_check.reminder([(name, told)], ctx[page_check.LOOK]))
            self.assertEqual(page_check.last_look(dict(ctx, essai=True, **{page_check.PAGES: [page]})), [])

    def test_a_page_the_browser_cannot_open_is_not_a_page_that_is_broken(self):
        ctx = {page_check.PAGES: [self.page("<p>x</p>")], "outils_autorises": {"apercu_page"}}
        with mock.patch.object(page_player, "play", side_effect=page_player.PlayerError("no browser")):
            self.assertEqual(page_check.last_look(ctx), [])
        self.assertNotIn(page_check.LOOK, ctx)

    def test_what_is_left_undone_counts_only_in_what_was_asked_for(self):
        page = self.page(
            "<script>// TODO: collisions\nfunction score() { }\nfunction noop() {}\n/* la physique, à implémenter */\n"
            "// TODO list of the person\nconst text = 'TODO: x';</script>"
        )
        self.assertEqual(page_check.problems(page), [], "a project may hold such notes")
        ((told),) = page_check.problems(page, finished=True)
        for word in ("collisions", "score() { }", "à implémenter"):
            self.assertIn(word, told)
        for word in ("noop", "list of the person", "x »"):
            self.assertNotIn(word, told)


class BeforeTheAnswer(InAFolder):
    """The loop: a page that does not work goes back to the model, a few times at most, then the person is told."""

    def answers(self, bodies, request="Make a page.", **more):
        page, told, events = self.root / "index.html", [], []
        conv = {"id": "page-1", "messages": [{"role": "user", "content": request}]}

        def call_model(conv, r, emit, ctx, stop, body, msgs, tools, caps, flat):
            told.append(str(msgs))
            page.write_text(bodies[min(len(told), len(bodies)) - 1], encoding="utf-8")
            ctx[page_check.PAGES] = [page]
            return True, False, "It is done.", "", []

        with mock.patch.object(loop, "_call_model", call_model):
            loop.agent_loop(conv, dict(core.settings()), events.append, {"conv": conv, **more}, threading.Event())
        return told, [e["texte"] for e in events if e.get("type") == "info"]

    BROKEN, GOOD = "<script>new THREE.Scene();</script>", "<p>Hello</p>"

    def test_the_model_repairs_what_it_is_shown(self):
        told, said = self.answers([self.BROKEN, self.GOOD])
        self.assertEqual(len(told), 2)
        self.assertIn("THREE", told[1])
        self.assertFalse([line for line in said if "a encore un problème" in line])

    def test_a_page_never_repaired_is_said_to_the_person(self):
        told, said = self.answers([self.BROKEN])
        self.assertEqual(len(told), 1 + closing_rounds.REPAIRS)
        self.assertIn("a encore un problème", said[-1])

    def test_a_creation_that_works_is_finished_once_and_never_left_broken(self):
        game = "<canvas></canvas><script>play();function play(){return 1}</script>"
        look = page_player.Seen(canvas=True, moves=True, keys=("Space",))
        with mock.patch.object(page_player, "play", return_value=look):
            told, said = self.answers([game, game + "<!-- nicer -->"], "Make a pinball game.")
            self.assertEqual(len(told), 2, "one more look at a page that works, not two")
            self.assertIn("Pour un jeu", told[0], "the bar is said beside the request")
            self.assertIn("Space", told[1], "what was seen is said")
            told, said = self.answers([game, self.BROKEN], "Make a pinball game.")
        self.assertEqual((self.root / "index.html").read_text(encoding="utf-8"), game, "the version that worked")
        self.assertIn("remis la version", said[-1])

    def test_a_creation_gets_a_longer_window_unless_the_person_chose_theirs(self):
        from lutin import fit_assistant

        usual = core.DEFAULT_SETTINGS["num_ctx"]
        for request, chosen, expected in (
            ("Make a pinball game.", usual, 65536),
            ("Make a pinball game.", 8192, 8192),
            ("What time is it?", usual, usual),
        ):
            r = {"num_ctx": chosen, "modele": "m"}
            conv = {
                "id": "c",
                "messages": [{"role": "user", "content": request}, {"role": "user", "content": "thanks"}],
            }
            with mock.patch.object(fit_assistant, "roomier_window", lambda *_a: 65536):
                room.give(conv, r)
            given = room.wanted(r, chosen)
            room.GIVEN.clear()
            self.assertEqual(given, expected, request)

    def test_a_page_written_in_the_answer_is_saved_not_asked_again(self):
        page, asked, rounds = "<!doctype html><html>" + "<p>x</p>" * 100 + "</html>", [], []

        def call_model(*_a):
            rounds.append(1)
            return True, False, f"Here it is.\n```html\n{page}\n```" if len(rounds) == 1 else "It is done.", "", []

        def run_calls(conv, _r, _emit, _ctx, _stop, calls, *_a):
            asked.extend(calls)
            conv["messages"].append({"role": "tool", "tool_name": "ecrire", "content": "ok"})

        conv = {"id": "", "messages": [{"role": "user", "content": "Make a snake game."}]}
        with (
            mock.patch.object(loop, "_call_model", call_model),
            mock.patch.object(loop, "_run_calls", run_calls),
            mock.patch.object(core, "conv_write"),
        ):
            loop.agent_loop(conv, dict(core.settings()), lambda _e: None, {"conv": conv}, threading.Event())
        self.assertEqual(len(rounds), 2)
        self.assertEqual(asked[0]["function"]["arguments"], {"chemin": "index.html", "contenu": page + "\n"})
        self.assertEqual(conv["messages"][1]["content"], "Here it is.", "the code is not kept twice")

    def test_an_ordinary_page_is_not_sent_back_when_it_works(self):
        with mock.patch.object(page_player, "play", return_value=page_player.Seen()):
            told, _said = self.answers([self.GOOD], "Write the notes of the meeting.")
        self.assertEqual(len(told), 1)

    def test_what_was_said_stays_at_its_place_while_the_model_repairs(self):
        conv = {"id": "c", "messages": [{"role": "user", "content": "q"}]}
        rounds = closing_rounds.ClosingRounds(conv, {"modele": "m"}, lambda _e: None, {})
        rounds._say("done", "broken: line 3", None)
        conv["messages"] += [
            {"role": "assistant", "content": "", "tool_calls": [{}]},
            {"role": "tool", "content": "ok"},
        ]
        messages = [{"role": "system", "content": "s"}, *conv["messages"]]
        self.assertEqual(
            [m["content"] for m in rounds.add_to(messages)],
            ["s", "q", "done", "broken: line 3" + closing_rounds.UNSEEN, "", "ok"],
        )

    def test_the_picture_goes_only_to_a_model_that_sees(self):
        conv = {"id": "c", "messages": []}
        for caps, seen in ((["vision"], True), (["tools"], False), (None, False)):
            rounds = closing_rounds.ClosingRounds(conv, {"modele": "m"}, lambda _e: None, {})
            rounds._say("done", "x", caps, "0" * 20 + ".png")
            self.assertEqual("images" in rounds.said[0][1][1], seen)


class Errors(InAFolder):
    def test_a_syntax_error_comes_with_its_lines(self):
        text = "a = 1\nb = 2\nc = (3))\nd = 4\n"
        told = syntax_check.check_syntax(self.root / "x.py", text)
        self.assertIn(">    3 | c = (3))", told)
        self.assertIn("     2 | b = 2", told)
        self.assertIn(">    2 | b", syntax_check.check_syntax(self.root / "x.json", '{"a": 1,\nb}'))

    def test_a_refused_file_is_tried_again_then_said_plainly(self):
        path, real, tries = self.root / "x.txt", Path.write_bytes, []

        def busy(self, data, until=3):
            tries.append(1)
            if len(tries) < until:
                raise PermissionError(13, "Permission denied")
            return real(self, data)

        with mock.patch.object(writing, "WRITE_RETRIES", (0, 0, 0)):
            with mock.patch.object(Path, "write_bytes", busy):
                writing.write_exact(path, "ok", "\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "ok")
            refused = mock.patch.object(Path, "write_bytes", side_effect=PermissionError(13, "x"))
            with refused, self.assertRaises(core.ToolError) as raised:
                writing.write_exact(path, "no", "\n")
        self.assertEqual(raised.exception.category, "permission")
        self.assertNotIn("Errno", str(raised.exception))


class TheProjectsOwnName(InAFolder):
    def test_a_file_named_with_the_project_in_front(self):
        self.page("x", "game/index.html")
        real = self.root / "game" / "index.html"
        self.assertEqual(paths.safe_path("notes/game/index.html"), real)
        self.assertEqual(paths.safe_path("notes/game/index.html", ecriture=True), real)
        self.assertEqual(paths.safe_path("Notes/game/new.js", ecriture=True), self.root / "game" / "new.js")

    def test_a_package_that_has_the_name_of_its_project(self):
        self.assertEqual(paths.safe_path("notes/__init__.py", ecriture=True), self.root / "notes" / "__init__.py")
        (self.root / "notes").mkdir()
        self.page("x", "game/index.html")
        self.assertEqual(
            paths.safe_path("notes/game/index.html", ecriture=True), self.root / "notes" / "game" / "index.html"
        )

    def test_nothing_leaves_the_project(self):
        with self.assertRaises(core.ToolError):
            paths.safe_path("notes/../../outside.txt")


if __name__ == "__main__":
    unittest.main()
