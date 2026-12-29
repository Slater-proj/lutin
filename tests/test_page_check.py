"""A page the assistant writes is read again: what keeps it from working goes back to the model, and is never followed by
« it is fixed »."""

import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import app_context, core, page_preview
from lutin.agent import loop
from lutin.tools import page_check, paths, syntax_check, writing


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


class WhatTheModelIsTold(InAFolder):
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

    def test_the_browser_only_opens_for_a_person_who_lets_commands_run(self):
        page = self.page("<p>x</p>")
        with (
            mock.patch.object(page_preview, "browser", lambda: ["browser"]),
            mock.patch.object(
                page_preview, "screenshot", return_value=(b"", "", "", ["Uncaught TypeError: x", "ok"])
            ) as shot,
        ):
            tools = {"apercu_page"}
            self.assertEqual(page_check.last_look({page_check.PAGES: [page], "outils_autorises": tools}), [])
            shot.assert_not_called()
            ctx = {page_check.PAGES: [page], "outils_autorises": tools, "auto_commandes": True}
            self.assertEqual(page_check.last_look(ctx), [("index.html", ["Uncaught TypeError: x"])])
            self.assertEqual(page_check.last_look(dict(ctx, essai=True, **{page_check.PAGES: [page]})), [])


class BeforeTheAnswer(InAFolder):
    """The loop: a page that does not work goes back to the model, twice at most, then the person is told."""

    def answers(self, bodies):
        page, told, events = self.root / "index.html", [], []
        conv = {"id": "page-1", "messages": [{"role": "user", "content": "Make a page."}]}

        def call_model(conv, r, emit, ctx, stop, body, msgs, tools, caps, flat):
            told.append(str(msgs))
            page.write_text(bodies[min(len(told), len(bodies)) - 1], encoding="utf-8")
            ctx[page_check.PAGES] = [page]
            return True, False, "It is done.", "", []

        with mock.patch.object(loop, "_call_model", call_model):
            loop.agent_loop(conv, dict(core.settings()), events.append, {"conv": conv}, threading.Event())
        return told, [e["texte"] for e in events if e.get("type") == "info"]

    BROKEN, GOOD = "<script>new THREE.Scene();</script>", "<p>Hello</p>"

    def test_the_model_repairs_what_it_is_shown(self):
        told, said = self.answers([self.BROKEN, self.GOOD])
        self.assertEqual(len(told), 2)
        self.assertIn("THREE", told[1])
        self.assertFalse([line for line in said if "a encore un problème" in line])

    def test_a_page_never_repaired_is_said_to_the_person(self):
        told, said = self.answers([self.BROKEN])
        self.assertEqual(len(told), 1 + loop.PAGE_LOOKS)
        self.assertIn("a encore un problème", said[-1])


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
