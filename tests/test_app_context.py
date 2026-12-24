"""ADR 0014, stages 1 and 2: the environment is read once, by the application context, and the old module names (core.ROOT, core.OLLAMA, web.DDG_URL…)
read and write it. A patch, a plain assignment and a change of context leave the context, the module attribute and the bare name inside the module equal."""

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import app_context, core, turn_runner, web, web_search

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


def built(**environ):
    return app_context.AppContext.from_env(
        environ, cwd=tempfile.mkdtemp(prefix="lutin-ctx-"), home=tempfile.mkdtemp(prefix="lutin-home-")
    )


class ReadOnce(unittest.TestCase):
    def test_each_variable_is_read_into_its_setting(self):
        root = tempfile.mkdtemp(prefix="lutin-root-")
        s = app_context.Settings.from_env(
            {
                "LUTIN_RACINE": root,
                "LUTIN_DONNEES": "/d/donnees",
                "LUTIN_MEMOIRE": "/m",
                "OLLAMA_URL": "http://o:1/",
                "LUTIN_OUTIL_URL": "http://t:2/",
                "LUTIN_PORT": "9001",
                "LUTIN_CATALOGUE": "/c.json",
                "LUTIN_MODELE": "x:1b",
                "LUTIN_SANS_GARDE": "1",
                "LUTIN_SANS_DEMARRAGE": "1",
                "LUTIN_RECHERCHE_URL": "http://ddg/",
                "LUTIN_BRAVE_URL": "http://b/",
                "LUTIN_TAVILY_URL": "http://t/",
                "LUTIN_EXA_URL": "http://e/",
                "LUTIN_PERPLEXITY_URL": "http://p/",
            }
        )
        self.assertEqual(s.root, Path(root).resolve())
        self.assertEqual((s.data, s.memory), (Path("/d/donnees"), Path("/m")))
        self.assertEqual(
            (s.ollama_url, s.tool_url), ("http://o:1", "http://t:2"), "the trailing slash is dropped, as before"
        )
        self.assertEqual((s.port, s.catalogue, s.default_model), (9001, "/c.json", "x:1b"))
        self.assertEqual((s.resource_guard, s.auto_start), (False, False))
        self.assertEqual(
            (s.search_ddg_url, s.search_brave_url, s.search_tavily_url, s.search_exa_url, s.search_perplexity_url),
            ("http://ddg/", "http://b/", "http://t/", "http://e/", "http://p/"),
        )

    def test_the_defaults_are_those_of_before(self):
        cwd, home = tempfile.mkdtemp(prefix="lutin-cwd-"), tempfile.mkdtemp(prefix="lutin-home-")
        s = app_context.Settings.from_env({}, cwd=cwd, home=home)
        self.assertEqual(s.root, Path(cwd).resolve())
        self.assertEqual(s.data, Path(home) / ".lutin" / "donnees")
        self.assertEqual(s.memory, Path(home) / ".lutin" / "memoire")
        self.assertEqual(
            (s.ollama_url, s.tool_url, s.port, s.catalogue, s.default_model),
            ("http://127.0.0.1:11434", "", 8777, None, "qwen3:8b"),
        )
        self.assertEqual((s.resource_guard, s.auto_start), (True, True))
        self.assertEqual(s.search_ddg_url, "https://html.duckduckgo.com/html/")

    def test_a_test_that_names_no_folder_never_gets_the_persons_own(self):
        with mock.patch.dict(os.environ, {"LUTIN_TESTS": "1", "LUTIN_DONNEES": "", "LUTIN_MEMOIRE": ""}):
            s = app_context.Settings.from_env()
        self.assertFalse(s.data.is_relative_to(Path.home() / ".lutin"))
        self.assertFalse(s.memory.is_relative_to(Path.home() / ".lutin"))

    def test_the_home_folder_given_holds_the_data_without_the_command_line(self):
        """A script that imports Lutin with LUTIN_HOME wrote in the person's own folder: only the command line set LUTIN_DONNEES."""
        s = app_context.Settings.from_env({"LUTIN_HOME": "/x/home"})
        self.assertEqual((s.data, s.memory), (Path("/x/home/donnees"), Path("/x/home/memoire")))
        s = app_context.Settings.from_env({"LUTIN_HOME": "/x/home", "LUTIN_DONNEES": "/y/donnees"})
        self.assertEqual(s.data, Path("/x/home/donnees"), "as config.folders: an inherited folder does not move it")
        s = app_context.Settings.from_env({"LUTIN_HOME": "/x/home", "LUTIN_MEMOIRE": "/y/memoire"})
        self.assertEqual(s.memory, Path("/x/home/memoire"))

    def test_the_memory_folder_follows_the_data_folder_when_it_is_not_given(self):
        self.assertEqual(app_context.Settings.from_env({"LUTIN_DONNEES": "/x/donnees"}).memory, Path("/x/memoire"))

    def test_the_settings_cannot_be_changed_in_place(self):
        with self.assertRaises(AttributeError):
            app_context.current().settings.port = (
                1  # a change goes through app_context.change, which keeps the mirrors right
            )


class TheNamesReadTheContext(unittest.TestCase):
    def assertSame(self, name, value):
        self.assertEqual(getattr(core, name), value, "read through the module")
        self.assertEqual(core.__dict__[name], value, "the bare name inside core reads the same")

    def test_the_names_of_core_are_those_of_the_context(self):
        s = app_context.current().settings
        for name, value in (
            ("ROOT", s.root),
            ("DATA", s.data),
            ("MEMORY", s.memory),
            ("OLLAMA", s.ollama_url),
            ("TOOL_URL", s.tool_url),
            ("PORT", s.port),
            ("RESOURCE_GUARD", s.resource_guard),
            ("AUTO_START", s.auto_start),
        ):
            self.assertSame(name, value)
        self.assertEqual(web.DDG_URL, s.search_ddg_url)
        self.assertEqual(web_search.BRAVE_URL, s.search_brave_url)

    def test_an_assignment_writes_the_context(self):
        before = core.OLLAMA
        try:
            core.OLLAMA = "http://127.0.0.1:1234"
            self.assertEqual(app_context.current().settings.ollama_url, "http://127.0.0.1:1234")
            self.assertSame("OLLAMA", "http://127.0.0.1:1234")
        finally:
            core.OLLAMA = before
        self.assertSame("OLLAMA", before)

    def test_a_patch_is_seen_everywhere_and_put_back(self):
        before = core.PORT
        with mock.patch.object(core, "PORT", 4321):
            self.assertEqual(app_context.current().settings.port, 4321)
            self.assertSame("PORT", 4321)
        self.assertEqual(app_context.current().settings.port, before)
        self.assertSame("PORT", before)
        with mock.patch.object(web_search, "EXA_URL", "http://127.0.0.1:5/"):
            self.assertEqual(app_context.current().settings.search_exa_url, "http://127.0.0.1:5/")
            self.assertEqual(web_search.__dict__["EXA_URL"], "http://127.0.0.1:5/")
        self.assertEqual(web_search.EXA_URL, app_context.current().settings.search_exa_url)

    def test_a_new_context_changes_every_name_and_the_old_one_comes_back(self):
        before = app_context.current()
        other = built(
            OLLAMA_URL="http://127.0.0.1:7",
            LUTIN_PORT="7000",
            LUTIN_DONNEES="/elsewhere/donnees",
            LUTIN_RECHERCHE_URL="http://127.0.0.1:8/",
        )
        with app_context.scope(other):
            self.assertIs(app_context.current(), other)
            self.assertSame("OLLAMA", "http://127.0.0.1:7")
            self.assertSame("PORT", 7000)
            self.assertSame("MEMORY", Path("/elsewhere/memoire"))
            self.assertEqual(web.__dict__["DDG_URL"], "http://127.0.0.1:8/")
            self.assertIn(Path("/elsewhere/donnees"), core.lutin_folders(), "a function of core reads the new folders")
        self.assertIs(app_context.current(), before)
        self.assertSame("OLLAMA", before.settings.ollama_url)
        self.assertSame("PORT", before.settings.port)

    def test_another_thread_reads_the_same_context(self):
        seen = []
        with mock.patch.object(core, "OLLAMA", "http://127.0.0.1:2"):
            worker = threading.Thread(
                target=lambda: seen.append(core.OLLAMA)
            )  # the server answers each request in a new thread
            worker.start()
            worker.join(5)
        self.assertEqual(seen, ["http://127.0.0.1:2"])

    def test_a_new_working_folder_goes_through_the_context(self):
        before = core.ROOT
        elsewhere = Path(tempfile.mkdtemp(prefix="lutin-root-"))
        try:
            core.set_root(elsewhere)
            self.assertEqual(app_context.current().settings.root, elsewhere.resolve())
            self.assertSame("ROOT", elsewhere.resolve())
        finally:
            core.set_root(before)
        self.assertSame("ROOT", before)

    def test_only_a_setting_can_be_bound(self):
        with self.assertRaises(ValueError):
            app_context.bind(__name__, {"X": "not_a_setting"})
        with self.assertRaises(ValueError):
            app_context.bind(__name__, {"X": "not_a_registry"}, part="turns")


REGISTRY = {
    "ACTIVE_TURNS": "active",
    "TURNS_ROOT": "roots",
    "TURNS_LOCK": "lock",
    "BACKGROUND_TASKS": "background",
    "TASKS_LOCK": "background_lock",
}


class TheRunningTurnsAreTheContexts(unittest.TestCase):
    """ADR 0014, stage 2: the registry of running turns is the context's (`AppContext.turns`); the names of core read it."""

    def conv(self, ident):
        return {"id": ident, "messages": []}

    def assertRegistryOf(self, ctx):
        for name, field in REGISTRY.items():
            self.assertIs(getattr(core, name), getattr(ctx.turns, field), name)
            self.assertIs(core.__dict__[name], getattr(ctx.turns, field), name + " (the mirror)")

    def test_the_names_of_core_are_the_registry_of_the_context(self):
        self.assertRegistryOf(app_context.current())

    def test_a_new_context_starts_with_no_turn_and_the_old_ones_come_back(self):
        before = app_context.current()
        seat = turn_runner.reserve(self.conv("ctx-1"))
        try:
            other = built()
            with app_context.scope(other):
                self.assertRegistryOf(other)
                self.assertEqual(turn_runner.active(), {})
                with turn_runner.reserve(self.conv("ctx-1")) as inner:
                    self.assertEqual(set(other.turns.active), {"ctx-1"})
                    self.assertIsNot(inner.stop, seat.stop)
                self.assertEqual(other.turns.active, {})
            self.assertRegistryOf(before)
            self.assertIs(turn_runner.active()["ctx-1"], seat.stop)
        finally:
            seat.release()
        self.assertNotIn("ctx-1", core.ACTIVE_TURNS)

    def test_stop_reaches_the_turn_of_the_context(self):
        with app_context.scope(built()), turn_runner.reserve(self.conv("ctx-2")) as seat:
            self.assertEqual(core.stop_conversation("ctx-2"), {"ok": True, "actif": True})
            self.assertTrue(seat.stop.is_set())
        self.assertEqual(core.stop_conversation("ctx-2"), {"ok": True, "actif": False})

    def test_a_patch_of_the_registry_is_seen_by_the_seats(self):
        with (
            mock.patch.dict(core.ACTIVE_TURNS, {"elsewhere": object()}),
            mock.patch.object(core, "CONCURRENT_TURNS", 1),
        ):
            self.assertTrue(turn_runner.full())
            with self.assertRaises(turn_runner.TurnRefused):
                turn_runner.reserve(self.conv("ctx-3"))
        self.assertFalse(turn_runner.full())

    def test_a_direct_read_follows_a_new_context(self):
        """CPython 3.14 reads a module attribute from the module's dictionary after the first run: the mirror must follow."""

        def read():
            return core.ACTIVE_TURNS

        first = [read() for _ in range(4)]
        other = built()
        with app_context.scope(other):
            inside = [read() for _ in range(4)]
        self.assertTrue(all(found is other.turns.active for found in inside))
        self.assertTrue(all(found is app_context.current().turns.active for found in [*first, read()]))

    def test_the_background_tasks_are_the_context_s(self):
        other = built()
        with app_context.scope(other), core.background_task("fiche:1", "Mise à jour"):
            self.assertEqual(other.turns.background, {"fiche:1": "Mise à jour"})
        self.assertEqual(other.turns.background, {})


if __name__ == "__main__":
    unittest.main()
