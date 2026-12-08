"""The code map's ranking: which files and symbols of a project the others use most (V2 E-6, `docs/v2/TECH_WATCH.md`).

The method is the one of Aider's repository map: each file defines names and references names; a file that references a
name another file defines points to it; the files are ranked by PageRank on that graph, and the symbols of a file by how
much the other files use them. The project map (`project_map`) lists the best-ranked files and symbols first, so that the
part of the map that fits a small window is the most useful one, instead of the first files by name.

Reading a file:
- Python: `ast` of the standard library (exact definitions, every name and attribute read);
- other languages: Tree-sitter when the optional package `tree_sitter_language_pack` is installed (exact definitions and
  identifiers, about thirty languages); it is never a dependency, and a parse that fails falls back to:
- regular expressions: the definitions of the usual forms (`def`, `class`, `function`, `func`, `fn`, `const x = () =>`)
  and every identifier as a reference.

Pure functions, no state: the project map caches what a file gave by its modification time and size.
"""

from __future__ import annotations

import ast
import math
import re
from collections import Counter

# The extensions read as code; the language name is Tree-sitter's.
LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".svelte": "javascript",
    ".vue": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".cs": "csharp",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cc": "cpp",
    ".rb": "ruby",
    ".php": "php",
    ".swift": "swift",
    ".lua": "lua",
}
MAX_DEFINITIONS = 400  # per file
MAX_REFERENCES = 300  # distinct names kept per file, the most read first (the map's cache keeps them)
MAX_FILE = 800_000  # bytes: a bigger file is not read (as the project map)
# A name defined in more files than this says nothing about who uses whom (`main`, `run`, `get`).
MAX_DEFINERS = 4
ITERATIONS, DAMPING = 30, 0.85

_IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*")
_DEFINITION = re.compile(
    r"^[ \t]*(?:export\s+)?(?:default\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:static\s+)?"
    r"(?:def|class|function\*?|func|fn|interface|struct|enum|trait|type|module)\s+(?:\([^)]*\)\s*)?([A-Za-z_$][\w$]*)"
    r"|^[ \t]*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)\n]*\)|[A-Za-z_$][\w$]*)\s*=>",
    re.M,
)
# Words of the languages themselves: never a reference to a project's name.
_KEYWORDS = frozenset(
    [
        "and",
        "as",
        "assert",
        "async",
        "await",
        "break",
        "case",
        "catch",
        "class",
        "const",
        "continue",
        "def",
        "default",
        "del",
        "do",
        "elif",
        "else",
        "enum",
        "except",
        "export",
        "extends",
        "false",
        "final",
        "finally",
        "fn",
        "for",
        "from",
        "func",
        "function",
        "global",
        "if",
        "impl",
        "import",
        "in",
        "interface",
        "is",
        "lambda",
        "let",
        "match",
        "mod",
        "module",
        "new",
        "nil",
        "none",
        "not",
        "null",
        "or",
        "package",
        "pass",
        "private",
        "protected",
        "pub",
        "public",
        "raise",
        "return",
        "self",
        "static",
        "struct",
        "super",
        "switch",
        "this",
        "throw",
        "trait",
        "true",
        "try",
        "type",
        "typeof",
        "use",
        "var",
        "void",
        "while",
        "with",
        "yield",
        "None",
        "True",
        "False",
    ]
)
# Tree-sitter node types that define a name (their `name` field), and those that are a name.
_TS_DEFINITIONS = frozenset(
    {
        "function_declaration",
        "function_definition",
        "function_item",
        "method_definition",
        "method_declaration",
        "class_declaration",
        "class_definition",
        "class_specifier",
        "struct_item",
        "struct_specifier",
        "enum_item",
        "enum_declaration",
        "interface_declaration",
        "trait_item",
        "type_declaration",
        "type_spec",
        "type_alias_declaration",
        "module",
        "method",
        "singleton_method",
        "generator_function_declaration",
        "object_declaration",
        "protocol_declaration",
    }
)
_TS_NAMES = frozenset(
    {"identifier", "type_identifier", "property_identifier", "field_identifier", "constant", "simple_identifier"}
)


def _tree_sitter():
    """The parser factory of `tree_sitter_language_pack`, or None when it is not installed (the usual case)."""
    try:
        from tree_sitter_language_pack import get_parser  # optional, never a dependency
    except Exception:  # noqa: BLE001  (absent, or broken: the expressions read the file)
        return None
    return get_parser


TREE_SITTER = _tree_sitter()


def _python(text: str):
    tree = ast.parse(text)
    definitions, references = [], Counter()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            definitions.append((node.name, node.lineno))
        elif isinstance(node, ast.Name):
            references[node.id] += 1
        elif isinstance(node, ast.Attribute):
            references[node.attr] += 1
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                references[alias.name] += 1
    definitions.sort(key=lambda item: item[1])
    return definitions, references


def walk_tree(root, source: bytes):
    """Definitions and references from a Tree-sitter tree (`root`: its root node; nodes have `type`, `children`,
    `child_by_field_name`, `start_byte`, `end_byte`, `start_point`)."""
    definitions, references, stack = [], Counter(), [root]
    while stack:
        node = stack.pop()
        if node.type in _TS_DEFINITIONS:
            name = node.child_by_field_name("name")
            if name is not None:
                definitions.append(
                    (source[name.start_byte : name.end_byte].decode("utf-8", "replace"), name.start_point[0] + 1)
                )
        elif node.type in _TS_NAMES:
            references[source[node.start_byte : node.end_byte].decode("utf-8", "replace")] += 1
        stack.extend(reversed(node.children))
    definitions.sort(key=lambda item: item[1])
    return definitions, references


def _expressions(text: str):
    definitions = []
    for match in _DEFINITION.finditer(text):
        name = match.group(1) or match.group(2)
        if name:
            definitions.append((name, text.count("\n", 0, match.start()) + 1))
    references = Counter(word for word in _IDENTIFIER.findall(text) if word not in _KEYWORDS)
    return definitions, references


def read(suffix: str, text: str):
    """(definitions [(name, line)] in source order, references Counter, how: "ast" | "tree-sitter" | "expressions")
    of a file's text. A name a file defines is not counted as its own reference."""
    suffix = suffix.lower()
    found, how = None, "expressions"
    if suffix == ".py":
        try:
            found, how = _python(text), "ast"
        except (SyntaxError, ValueError, RecursionError):
            found = None
    elif TREE_SITTER is not None and suffix in LANGUAGES:
        try:
            source = text.encode("utf-8")
            found, how = walk_tree(TREE_SITTER(LANGUAGES[suffix]).parse(source).root_node, source), "tree-sitter"
        except Exception:  # noqa: BLE001  (a grammar missing or failing: the expressions read it)
            found, how = None, "expressions"
    if found is None:
        found, how = _expressions(text), "expressions"
    definitions, references = found
    seen, kept = set(), []
    for name, line in definitions:
        if name not in seen:
            seen.add(name)
            kept.append((name, line))
    references = Counter(
        dict(
            Counter(
                {name: count for name, count in references.items() if name not in seen and len(name) > 2}
            ).most_common(MAX_REFERENCES)
        )
    )
    return kept[:MAX_DEFINITIONS], references, how


def rank(files: dict) -> tuple[dict, dict]:
    """`files`: {path: (definitions, references)}. Returns ({path: rank}, {path: {name: uses}}).

    A file that references a name another file defines gives it an edge, weighted by the square root of the count (a
    name read a hundred times is not a hundred times more important) and shared between the files defining it. A
    private name (`_x`) or one defined in more than MAX_DEFINERS files makes no edge. The ranks sum to 1; a file
    nobody uses keeps the base rank. `uses` of a symbol: the weight of the other files that reference it."""
    definers: dict[str, list] = {}
    for path, (definitions, _references) in files.items():
        for name, _line in definitions:
            if not name.startswith("_"):
                definers.setdefault(name, []).append(path)
    paths = sorted(files)
    if not paths:
        return {}, {}
    edges = {path: Counter() for path in paths}
    uses = {path: Counter() for path in paths}
    for path in paths:
        for name, count in files[path][1].items():
            targets = [target for target in definers.get(name, ()) if target != path]
            if not targets or len(definers[name]) > MAX_DEFINERS:
                continue
            weight = math.sqrt(count) / len(targets)
            for target in targets:
                edges[path][target] += weight
                uses[target][name] += weight
    size = len(paths)
    ranks = dict.fromkeys(paths, 1.0 / size)
    for _ in range(ITERATIONS):
        dangling = sum(ranks[path] for path in paths if not edges[path])
        new = dict.fromkeys(paths, (1 - DAMPING) / size + DAMPING * dangling / size)
        for path in paths:
            total = sum(edges[path].values())
            if total:
                for target, weight in edges[path].items():
                    new[target] += DAMPING * ranks[path] * weight / total
        ranks = new
    return ranks, {path: dict(counter) for path, counter in uses.items()}


def ordered_symbols(definitions, uses: dict) -> list[str]:
    """The public names a file defines, the most used by the other files first, then in source order."""
    order = {name: index for index, (name, _line) in enumerate(definitions)}
    names = [name for name, _line in definitions if not name.startswith("_")]
    return sorted(names, key=lambda name: (-round(uses.get(name, 0.0), 6), order[name]))
