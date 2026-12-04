"""The `trouver` (find files by name) and `calculer` (exact calculation, without running code) tools."""

import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401
from lutin import core as _m
from lutin import find_tools

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


class Calculate(unittest.TestCase):
    def test_exact_calculations(self):
        for expr, expected in [
            ("17 * 23 + 4", "395"),
            ("(1250 * 1.2) / 3", "500"),
            ("2 ** 10", "1024"),
            ("sqrt(144)", "12"),
            ("80 * 0.15", "12"),
            ("10 / 4", "2.5"),
            ("7 // 2", "3"),
            ("7 % 3", "1"),
            ("3,5 * 2", "7"),
            ("2^8", "256"),
            ("max(1, 9, 4)", "9"),
            ("round(3.14159, 2)", "3.14"),
            ("0.1 + 0.2", "0.3"),
            ("-(2 + 3)", "-5"),
            ("pi", "3.14159265359"),
            ("5 × 6", "30"),
            ("9 ÷ 3", "3"),
        ]:
            self.assertTrue(
                find_tools.tool_calculate(expr).endswith("= " + expected),
                expr + " -> " + find_tools.tool_calculate(expr),
            )

    def test_large_numbers_are_summarised(self):
        self.assertIn("chiffres", find_tools.tool_calculate("factorial(200)"))
        self.assertTrue(find_tools.tool_calculate("2 ** 100").endswith("= 1267650600228229401496703205376"))

    def test_nothing_but_calculations(self):
        for bad in [
            "__import__('os').system('dir')",
            "open('x')",
            "[1,2][0]",
            "'a' * 3",
            "x + 1",
            "lambda: 1",
            "(1).__class__",
            "sqrt(1, key=2)",
            "True + 1",
            "",
            "1 +",
            "abs.__call__(1)",
            "9" * 400,
        ]:
            with self.assertRaises(_m.ToolError, msg=bad[:30]):
                find_tools.tool_calculate(bad)

    def test_guard_rails(self):
        for abuse in ["9 ** 9 ** 9", "10 ** 100000", "factorial(100000)", "2 ** 100000", "-" * 60 + "1"]:
            with self.assertRaises(_m.ToolError, msg=abuse[:30]):
                find_tools.tool_calculate(abuse)
        with self.assertRaises(_m.ToolError):
            find_tools.tool_calculate("1 / 0")
        self.assertTrue(find_tools.tool_calculate("1e300 * 10").endswith("= 1e+301"))


class Find(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=str(_m.ROOT))
        self.folder = Path(self.tmp.name)
        (self.folder / "sous" / "profond").mkdir(parents=True)
        (self.folder / "node_modules").mkdir()
        for f in (
            "a.py",
            "test_un.py",
            "sous/test_deux.py",
            "sous/profond/Notes.MD",
            "sous/univers.md",
            "node_modules/test_cache.py",
        ):
            (self.folder / f).write_text("x", encoding="utf-8")
        self.rel = self.folder.relative_to(_m.ROOT).as_posix()

    def tearDown(self):
        self.tmp.cleanup()

    def test_patterns(self):
        r = find_tools.tool_find("test_*.py", self.rel)
        self.assertIn("test_un.py", r)
        self.assertIn("sous/test_deux.py", r)
        self.assertNotIn("test_cache.py", r, "les dossiers techniques sont ignorés")
        self.assertIn(
            "univers.md", find_tools.tool_find("univers", self.rel), "un mot sans joker est un morceau de nom"
        )
        self.assertIn("Notes.MD", find_tools.tool_find("*.md", self.rel), "la casse ne compte pas")
        self.assertEqual(len(find_tools.tool_find("*.py", self.rel).splitlines()), 3)

    def test_no_result_and_errors(self):
        self.assertIn("Aucun fichier", find_tools.tool_find("*.zzz", self.rel))
        for bad in [("", "."), ("*.py", "../.."), ("*.py", self.rel + "/a.py")]:
            with self.assertRaises(_m.ToolError, msg=str(bad)):
                find_tools.tool_find(*bad)

    def test_list_is_cut(self):
        for i in range(find_tools.MAX_FOUND + 20):
            (self.folder / "sous" / f"f{i}.txt").write_text("x", encoding="utf-8")
        r = find_tools.tool_find("*.txt", self.rel)
        self.assertEqual(len(r.splitlines()), find_tools.MAX_FOUND + 1)
        self.assertIn("liste coupée", r)


if __name__ == "__main__":
    unittest.main()
