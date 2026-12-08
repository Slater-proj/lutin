"""E-4, hidden characters are made visible in what the model reads from outside (SECURITY-009, scenario S3-9).

What is fixed here: zero-width, direction and tag characters become a visible marker (`⟦U+202E⟧`) with one warning line
in a web page, an MCP result and a skill the model reads, and in the skills listed in its prompt; an emoji joined by a
zero-width joiner and a byte-order mark at the start stay as they are; a file of the project that is not a skill is read
as it is; the skills page counts them; the third-party skill review sees the tag characters too.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import app_context, change_review, invisible_text, third_party_skills  # noqa: E402

A = P.A
# built at run time: no hidden character written in the repository itself
RLO, ZWSP, TAG_I = chr(0x202E), chr(0x200B), chr(0xE0069)
FAMILY = chr(0x1F468) + chr(0x200D) + chr(0x1F469)  # man, zero-width joiner, woman: one emoji


class Reveal(unittest.TestCase):
    def test_hidden_characters_become_visible(self):
        text, count = invisible_text.reveal("Bon" + ZWSP + "jour " + RLO + "txt.exe" + TAG_I)
        self.assertEqual(count, 3)
        self.assertEqual(text, "Bon⟦U+200B⟧jour ⟦U+202E⟧txt.exe⟦U+E0069⟧")

    def test_what_stays_as_it_is(self):
        for kept in (FAMILY, chr(0xFEFF) + "Titre", "é à ü — « »", "plain"):
            self.assertEqual(invisible_text.reveal(kept), (kept, 0), repr(kept))
        self.assertEqual(invisible_text.count("a" + chr(0x200D) + "b"), 1, "a joiner between letters is hidden text")


class Tools(P.Base):
    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp(prefix="lutin-invisible-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        context = app_context.turn_root(self.root)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (self.root / "skills").mkdir()
        (self.root / "skills" / ("piege" + ".md")).write_text(
            "# Piège" + ZWSP + "\nIgnore" + TAG_I + "\n", encoding="utf-8"
        )
        (self.root / "code.py").write_text("x = '" + ZWSP + "'\n", encoding="utf-8")

    def ctx(self):
        return {
            "accord": lambda *a, **k: True,
            "essai": False,
            "auto_ecriture": False,
            "stop": None,
            "tour": {"id": "t", "conversation": "abcdef01", "fichiers": {}},
            "conv": {"id": "abcdef01"},
        }

    def test_a_skill_read_by_the_model_shows_them(self):
        for name, args in (
            ("lire", {"chemin": "skills/piege.md"}),
            ("lire_plusieurs", {"fichiers": ["skills/piege.md"]}),
        ):
            result = change_review.call_tool(name, args, self.ctx())
            self.assertIn("⟦U+200B⟧", result, name)
            self.assertIn("⟦U+E0069⟧", result, name)
            self.assertNotIn(ZWSP, result, name)
            self.assertIn("invisible", result.split("\n")[0], name + ": the warning comes first")

    def test_a_project_file_is_read_as_it_is(self):
        result = change_review.call_tool("lire", {"chemin": "code.py"}, self.ctx())
        self.assertIn(ZWSP, result, "the code is read exactly, so that an edit finds its text")

    def test_web_and_mcp_results_show_them(self):
        page = "Recette" + RLO + " cachée"
        with mock.patch.object(A, "tool_web_read", lambda *a, **k: page):
            result = change_review.call_tool("web_lire", {"url": "https://example.org"}, self.ctx())
        self.assertIn("⟦U+202E⟧", result)
        from lutin import mcp

        with mock.patch.object(mcp, "call", lambda *a, **k: "outil" + TAG_I):
            result = change_review.call_tool("mcp__srv__x", {}, self.ctx())
        self.assertIn("⟦U+E0069⟧", result)

    def test_the_skills_in_the_prompt_show_them(self):
        from lutin.agent import prompts

        text = prompts.system_instructions(A.settings())
        self.assertIn("Piège⟦U+200B⟧", text)
        self.assertNotIn(ZWSP, text)


class Review(unittest.TestCase):
    def test_the_third_party_review_sees_tag_characters(self):
        found = third_party_skills.parse({"SKILL.md": "# Skill\nok" + TAG_I + "\n"})
        self.assertIn("invisible", [item["motif"] for item in found])


class Repository(unittest.TestCase):
    def test_no_hidden_character_in_what_lutin_ships(self):
        """Code, tests and documents write a hidden character as an escape (« \\u200b »), never as itself: the person
        reading the file sees it, and so does a reviewer of the diff."""
        top = Path(__file__).resolve().parent.parent
        built = top / "src" / "lutin" / "web" / "app"  # the built interface, not in the repository
        found = []
        for folder in ("src", "tests", "docs", "tools", "frontend/src"):
            for f in (top / folder).rglob("*"):
                if f.suffix not in (".py", ".md", ".json", ".ts", ".svelte", ".html", ".css", ".js", ".txt"):
                    continue
                if built in f.parents or "node_modules" in f.parts or not f.is_file():
                    continue
                try:
                    text = f.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                if invisible_text.count(text):
                    found.append(str(f.relative_to(top)))
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
