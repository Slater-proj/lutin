"""The state that the modules of Lutin keep is declared (ADR 0014, item 5: the conformance test of stage 3).

Every module of `src/lutin` is imported. Each object it defines at module level that can hold state between two uses (a
dict, list, set, deque, `threading.Event` or `threading.local`) must be either declared with `app_context.register` or
never changed after import: no function anywhere in `src/lutin` changes it (no `NAME[...] = `, `del NAME[...]`,
`NAME += `, `NAME.append(...)`, `.update`, `.clear`, `.set`...). The reading is by name, so it can only find too much:
a name changed anywhere counts as changed. It cannot see a change made through another name (`cache = CACHE; cache[k] =
v`): the registry relies on the habit of the code, which names its module state.

Locks, conditions and semaphores are not state: they guard it, and carry nothing from one use to the next.

Also checked: a registered container that holds values right after import gives its own `reset` (emptying it would lose
them), and `reset_parts` brings every registered state back to that state.
"""

import ast
import collections
import importlib
import pkgutil
import threading
import unittest
from pathlib import Path

import context  # noqa: F401

import lutin  # noqa: E402
from lutin import app_context  # noqa: E402

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)

SRC = Path(lutin.__file__).resolve().parent
STATEFUL = (dict, list, set, collections.deque, threading.Event, type(threading.local()))
MUTATORS = frozenset(
    {
        "append", "extend", "insert", "pop", "popitem", "clear", "update", "setdefault", "add", "discard", "remove",
        "appendleft", "popleft", "extendleft", "rotate", "sort", "reverse", "difference_update", "intersection_update",
        "symmetric_difference_update", "move_to_end", "set", "__setitem__", "__delitem__",
    }
)  # fmt: skip
SKIPPED_MODULES = frozenset({"lutin.__main__", "lutin.cli.__main__"})  # they run Lutin when imported
# Programs of their own (ADR 0034): Lutin starts them with `python -I` and never imports them, so their state belongs to
# their process and no Lutin context can share it. The package itself (its docstring) is still read.
OWN_PROGRAMS = "lutin.mcp_servers."


def modules():
    names = [
        info.name
        for info in pkgutil.walk_packages(lutin.__path__, "lutin.")
        if info.name not in SKIPPED_MODULES and not info.name.startswith(OWN_PROGRAMS)
    ]
    return [lutin, *(importlib.import_module(name) for name in names)]


def _root_name(node):
    """`X` for `X`, `X[...]`, `mod.X`, `self.X`, `X.attr` is not followed (a field of X is not X)."""
    while isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


class _Changes(ast.NodeVisitor):
    """The names changed inside a function or a method, anywhere: statements at module or class level run at import."""

    def __init__(self):
        self.depth, self.changed = 0, collections.defaultdict(list)

    def _note(self, node, where):
        name = _root_name(node)
        if name:
            self.changed[name].append(where)

    def visit_FunctionDef(self, node):
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1

    visit_AsyncFunctionDef = visit_Lambda = visit_FunctionDef

    def visit_Assign(self, node):
        if self.depth:
            for target in node.targets:
                if isinstance(target, ast.Subscript):
                    self._note(target, node.lineno)
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        if self.depth:
            self._note(node.target, node.lineno)
        self.generic_visit(node)

    def visit_Delete(self, node):
        if self.depth:
            for target in node.targets:
                if isinstance(target, ast.Subscript):
                    self._note(target, node.lineno)
        self.generic_visit(node)

    def visit_Call(self, node):
        if self.depth and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATORS:
            self._note(node.func.value, node.lineno)
        self.generic_visit(node)


def changed_names():
    """name -> ["module.py:line", ...] where a function changes something by that name."""
    found = collections.defaultdict(list)
    for path in sorted(SRC.rglob("*.py")):
        visitor = _Changes()
        visitor.visit(ast.parse(path.read_text(encoding="utf-8")))
        for name, lines in visitor.changed.items():
            found[name].extend(f"{path.relative_to(SRC).as_posix()}:{line}" for line in lines)
    return found


def defined_at_module_level(module):
    """The names a module assigns at its own top level (not those it imports from another)."""
    try:
        source = Path(module.__file__).read_text(encoding="utf-8")
    except (OSError, TypeError):
        return set()
    names = set()
    for node in ast.parse(source).body:
        targets = (
            node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        for target in targets:
            for element in target.elts if isinstance(target, ast.Tuple) else [target]:
                if isinstance(element, ast.Name):
                    names.add(element.id)
    return names


def module_state():
    """(module, name, object) for each stateful object defined at module level. The names bound to the context
    (`app_context.bind`: `core.ACTIVE_TURNS`...) are not module state: they read the context, which a new one replaces."""
    found = []
    for module in modules():
        bound = app_context._BOUND.get(module.__name__, {})
        for name in sorted(defined_at_module_level(module) - set(bound)):
            value = module.__dict__.get(name)
            if isinstance(value, STATEFUL):
                found.append((module.__name__, name, value))
    return found


class ModuleState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = module_state()
        cls.changed = changed_names()
        cls.parts = app_context.registered()
        cls.declared = {id(obj): part for part in cls.parts for obj in part.objects}

    def test_the_reading_finds_the_module_state(self):
        self.assertGreater(len(self.state), 100, "the walk imported the modules and read their top level")
        self.assertIn("ROUTES", self.changed, "the reading sees a change made by a function (api_v1.routing.route)")

    def test_every_state_changed_after_import_is_declared(self):
        missing = [
            f"{module}.{name} (changed at {', '.join(self.changed[name][:3])})"
            for module, name, value in self.state
            if id(value) not in self.declared and name in self.changed
        ]
        self.assertEqual(missing, [], "declare it with app_context.register(__name__, ...) in its module")

    def test_what_is_declared_is_module_state(self):
        known = {id(value) for _, _, value in self.state}
        for part in self.parts:
            for obj in part.objects:
                self.assertIn(id(obj), known, f"{part.name}: a registered object is not a module-level state object")

    def test_a_state_that_starts_with_values_gives_its_reset(self):
        filled = [
            f"{part.name}: {type(obj).__name__} of {len(obj)}"
            for part in self.parts
            if part.reset is None and not part.keep
            for obj in part.objects
            if isinstance(obj, (dict, list, set, collections.deque)) and len(obj)
        ]
        self.assertEqual(
            filled, [], "emptying it would lose what it holds at import: give reset=, or keep= when it is read only"
        )

    def test_initial_puts_back_fresh_objects_every_time(self):
        state = {"lines": [], "stop": threading.Event(), "name": "x"}
        app_context.register("test_module_state", state, initial=True)
        part = app_context.registered()[-1]
        self.addCleanup(app_context._REGISTERED.remove, part)
        for _ in range(2):  # a second time: what the first reset put back was used, and must not come back dirty
            state["lines"].append(1)
            state["stop"].set()
            state["name"] = "y"
            part.reset()
            self.assertEqual((state["lines"], state["stop"].is_set(), state["name"]), ([], False, "x"))

    def test_reset_parts_brings_the_state_back_to_import(self):
        def contents(obj):
            return list(obj.items()) if isinstance(obj, dict) else list(obj)

        containers = (dict, list, set, collections.deque)
        before = {
            id(obj): len(contents(obj)) for part in self.parts for obj in part.objects if isinstance(obj, containers)
        }
        for part in self.parts:
            if part.keep:
                continue  # a kept table is never touched, here either
            for obj in part.objects:
                if isinstance(obj, dict):
                    obj["__test_marker__"] = 1
                elif isinstance(obj, (list, collections.deque)):
                    obj.append("__test_marker__")
                elif isinstance(obj, set):
                    obj.add("__test_marker__")
                elif isinstance(obj, threading.Event):
                    obj.set()
        app_context.reset_parts()
        for part in self.parts:
            for obj in part.objects:
                if isinstance(obj, threading.Event):
                    self.assertFalse(obj.is_set(), part.name)
                elif isinstance(obj, containers):
                    now = contents(obj)
                    self.assertNotIn("__test_marker__", repr(now), part.name)
                    self.assertEqual(len(now), before[id(obj)], f"{part.name}: back to its state at import")


if __name__ == "__main__":
    unittest.main()
