"""The code map ranked by references (V2 E-6, `docs/v2/TECH_WATCH.md`: Aider's repository map, Tree-sitter optional).

What is fixed here: Python is read by `ast` (exact definitions, names and attributes), other languages by Tree-sitter
when it is installed and by the expressions otherwise, and a file Python cannot parse still gives its definitions; a
file the others use ranks above the ones nobody uses, and its most used symbol comes first; private names and names
defined everywhere make no edge; in the project map, a folder too big for the budget keeps its best-ranked files and
the most used symbols of a file come first; a tree from Tree-sitter is read the same way (fake nodes: the package is not
installed in the tests); the ranking of a large project stays fast.
"""

import os
import tempfile
import time
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-code-map-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import app_context  # noqa: E402
from lutin import code_map  # noqa: E402
from lutin import project_map  # noqa: E402


class Reading(unittest.TestCase):
    def test_python_is_read_by_ast(self):
        text = "import os\n\nclass Store:\n    def save(self):\n        return helper(os.sep, load())\n\nasync def load():\n    pass\n"
        definitions, references, how = code_map.read(".py", text)
        self.assertEqual(how, "ast")
        self.assertEqual(definitions, [("Store", 3), ("save", 4), ("load", 7)])
        self.assertEqual((references["helper"], references["sep"]), (1, 1))
        self.assertEqual(
            (references["load"], references["os"]), (0, 0), "its own names and names of two letters are not kept"
        )

    def test_a_python_file_that_does_not_parse_still_gives_its_definitions(self):
        definitions, _references, how = code_map.read(".py", "def kept(:\n    pass\nclass Other:\n")
        self.assertEqual(how, "expressions")
        self.assertEqual([name for name, _line in definitions], ["kept", "Other"])

    def test_other_languages_by_the_expressions(self):
        for suffix, text, expected in (
            (
                ".js",
                "export function start() {}\nconst stop = async () => 1;\nclass Box {}\n",
                ["start", "stop", "Box"],
            ),
            (
                ".ts",
                "export interface Shape {}\ntype Id = string;\nexport default function main() {}\n",
                ["Shape", "Id", "main"],
            ),
            (
                ".go",
                "package x\nfunc (s *Server) Serve() {}\nfunc helper() {}\ntype Server struct{}\n",
                ["Serve", "helper", "Server"],
            ),
            (
                ".rs",
                "pub fn parse() {}\npub(crate) struct Token;\nenum Kind {}\nimpl Token {}\n",
                ["parse", "Token", "Kind"],
            ),
        ):
            with self.subTest(suffix=suffix):
                definitions, references, how = code_map.read(suffix, text)
                if code_map.TREE_SITTER is None:
                    self.assertEqual(how, "expressions")
                self.assertEqual([name for name, _line in definitions], expected)
        _definitions, references, _how = code_map.read(".js", "if (x) { return start(y); }")
        self.assertEqual((references["start"], references["return"]), (1, 0), "keywords are not references")

    def test_a_tree_from_tree_sitter_is_read(self):
        class Node:
            def __init__(self, type_, start, end, line, children=(), name=None):
                self.type, self.start_byte, self.end_byte, self.start_point = type_, start, end, (line, 0)
                self.children, self._name = list(children), name

            def child_by_field_name(self, field):
                return self._name if field == "name" else None

        source = b"function start() { helper(); }"
        name = Node("identifier", 9, 14, 0)
        call = Node("identifier", 19, 25, 0)
        root = Node("program", 0, len(source), 0, [Node("function_declaration", 0, len(source), 0, [name, call], name)])
        definitions, references = code_map.walk_tree(root, source)
        self.assertEqual(definitions, [("start", 1)])
        self.assertEqual(references["helper"], 1)


def files(**texts):
    return {path: code_map.read(Path(path).suffix, text)[:2] for path, text in texts.items()}


class Ranking(unittest.TestCase):
    def test_the_used_file_and_its_used_symbol_come_first(self):
        found = files(
            **{
                "core.py": "def unused():\n    pass\n\ndef helper():\n    pass\n",
                "a.py": "from core import helper\n\ndef only_a():\n    return helper()\n",
                "b.py": "import core\n\ndef only_b():\n    return core.helper() + core.helper()\n",
                "c.py": "def lonely():\n    pass\n",
            }
        )
        ranks, uses = code_map.rank(found)
        self.assertAlmostEqual(sum(ranks.values()), 1.0, places=6)
        self.assertEqual(max(ranks, key=ranks.get), "core.py")
        self.assertGreater(ranks["core.py"], 2 * ranks["c.py"])
        self.assertEqual(code_map.ordered_symbols(found["core.py"][0], uses["core.py"]), ["helper", "unused"])
        self.assertEqual(code_map.ordered_symbols(found["c.py"][0], uses["c.py"]), ["lonely"])

    def test_private_names_and_names_defined_everywhere_make_no_edge(self):
        common = {f"m{i}.py": "def run():\n    pass\n" for i in range(code_map.MAX_DEFINERS + 1)}
        found = files(
            **common,
            **{"lib.py": "def _private():\n    pass\n", "user.py": "from lib import _private\n_private()\nrun()\n"},
        )
        _ranks, uses = code_map.rank(found)
        self.assertEqual(uses["lib.py"], {})
        self.assertEqual(sum(sum(u.values()) for u in uses.values()), 0)

    def test_ranking_a_large_project_stays_fast(self):
        found = {}
        for i in range(2000):
            text = f"def f{i}():\n    return " + " + ".join(f"f{(i * 7 + k) % 2000}()" for k in range(1, 6)) + "\n"
            found[f"pkg/m{i}.py"] = code_map.read(".py", text)[:2]
        began = time.perf_counter()
        ranks, _uses = code_map.rank(found)
        self.assertEqual(len(ranks), 2000)
        self.assertLess(time.perf_counter() - began, 10, "2,000 files ranked in seconds, not minutes")


class ProjectMap(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lutin-code-map-root-"))
        project_map.PLAN_CACHE.clear()

    def build(self):
        with app_context.turn_root(self.root):
            return project_map.build_plan()

    def test_a_big_folder_keeps_its_most_used_files_when_it_is_cut(self):
        src = self.root / "src"
        src.mkdir()
        for i in range(30):
            (src / f"a{i:02d}.py").write_bytes(f"def thing{i}():\n    return zz_core()\n".encode())
        (src / "zz_core.py").write_bytes(b"def zz_core():\n    return 1\n")
        sections = self.build()
        text = project_map.plan_text(400, sections=sections)
        self.assertIn("zz_core.py", text, "the file every other file uses survives the cut")
        listed = [line.strip().split(" ")[0] for line in sections["src"] if line.startswith("  ")]
        self.assertEqual(listed[0], "zz_core.py")

    def test_the_most_used_symbols_of_a_file_come_first(self):
        (self.root / "lib.py").write_bytes(
            b"def first():\n    pass\n\ndef second():\n    pass\n\ndef third():\n    pass\n"
        )
        (self.root / "app.py").write_bytes(b"from lib import third, second\nthird()\nthird()\nsecond()\n")
        sections = self.build()
        (line,) = [line for line in sections["."] if "lib.py" in line]
        self.assertIn("third, second, first", line)

    def test_without_references_the_map_keeps_the_names_order(self):
        for name in ("b.py", "a.py", "c.md"):
            (self.root / name).write_bytes(
                b"def one():\n    pass\n\ndef two():\n    pass\n" if name.endswith(".py") else b"# C\n"
            )
        sections = self.build()
        self.assertEqual(
            [line.strip().split(" ")[0] for line in sections["."] if line.startswith("  ")], ["a.py", "b.py", "c.md"]
        )
        self.assertIn("one, two", sections["."][1])

    def test_more_languages_are_listed(self):
        (self.root / "main.go").write_bytes(b"package main\nfunc Serve() {}\n")
        (self.root / "view.tsx").write_bytes(b"export function Panel() { return null; }\n")
        text = "\n".join(self.build()["."])
        self.assertIn("main.go", text)
        self.assertIn("Serve", text)
        self.assertIn("Panel", text)


if __name__ == "__main__":
    unittest.main()
