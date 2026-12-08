"""Test traceability (V2 QUALITY-003, decision C-16: tests are tagged by area, not moved).

    python tools/test_traceability.py            checks the mapping against the tests and the sources; prints the problems
    python tools/test_traceability.py --write    also rewrites docs/v2/TEST_TRACEABILITY.md from the mapping

The mapping is `docs/v2/test_traceability.json`, kept by hand:

  files       {test file without .py: [areas]}: every file of `tests/test_*.py`, tagged by what it mostly protects (read from
              its docstring and its cases; a file may carry several areas). The areas are `AREAS` below.
  scenarios   [{id, short, tests, gap}]: every numbered scenario of `docs/v2/MASTER_REQUIREMENTS.md` (S2-1 to S6-10) and
              every surface and cross-cutting check of `docs/v2/TEST_AND_SECURITY_PLAN.md` (P4-n: the rows of its section 4,
              P5-n: those of its section 5, numbered here in table order). `tests` lists what covers it, as `test_file`,
              or `test_file::Class::method`; `gap` says, in a sentence, what the listed tests do not prove. A scenario with
              tests and no gap is covered; with both it is partial; with no test it is not covered and `gap` says why.

`tests/test_traceability.py` fails when a test file is not tagged, when a tagged file or a mapped class or method no longer
exists, when a scenario of the sources is missing from the mapping (or the mapping names one the sources do not have), and
when the page is not what this tool writes. Nothing here runs a test: it only says which test is said to cover what.
"""

import ast
import functools
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
DOCS = ROOT / "docs" / "v2"
MAPPING = DOCS / "test_traceability.json"
PAGE = DOCS / "TEST_TRACEABILITY.md"
REQUIREMENTS = DOCS / "MASTER_REQUIREMENTS.md"
PLAN = DOCS / "TEST_AND_SECURITY_PLAN.md"
AREAS = (
    "unit",
    "integration",
    "end to end",
    "concurrency",
    "security",
    "memory",
    "learning",
    "execution",
    "Docker",
    "API",
    "offline",
    "migration",
    "recovery",
    "stress",
)
MEANING = {
    "unit": "a pure function or one module on its own",
    "integration": "several modules together, on a fake engine, a fake server or the real HTTP server",
    "end to end": "a whole run: a real `lutin serve`, a real Chrome, a real turn on the scripted engine",
    "concurrency": "threads, queues, seats, one connection shared, two runs at once",
    "security": "rights, approvals, command decisions, secrets, outbound guards, signatures",
    "memory": "notes, versions, recall, projects' notes, the context a turn is given",
    "learning": "proposals, skills, versions of skills, the curator",
    "execution": "tools, commands, followed jobs, missions, tasks, workspaces, undo",
    "Docker": "containers, Compose profiles, volumes, images",
    "API": "the HTTP routes: contract, rights, errors, fields",
    "offline": "strict offline mode and what never leaves the machine",
    "migration": "data migrations, backups before them, updates and rollback",
    "recovery": "a killed process, an interrupted migration, a restart: resume or report, never repeat",
    "stress": "absurd or large inputs, long runs, benchmarks with a baseline",
}


def test_files():
    """{stem: path} of every tests/test_*.py."""
    return {p.stem: p for p in sorted(TESTS.glob("test_*.py"))}


@functools.cache
def definitions(path):
    """(classes, functions): {class: {test method names}} and the names of the module's test functions."""
    tree = ast.parse(path.read_bytes().decode("utf-8"))
    classes = {
        node.name: {m.name for m in node.body if isinstance(m, ast.FunctionDef)}
        for node in tree.body
        if isinstance(node, ast.ClassDef)
    }
    functions = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    return classes, functions


def resolve(ref, files):
    """None when `ref` exists, else why it does not: `test_x`, `test_x::method` or `test_x::Class::method`."""
    parts = ref.split("::")
    if len(parts) > 3 or not parts[0] or parts[0] not in files:
        return f"no test file {parts[0]!r}"
    if len(parts) == 1:
        return None
    classes, functions = definitions(files[parts[0]])
    if len(parts) == 2:
        found = parts[1] in functions or any(parts[1] in methods for methods in classes.values())
        return None if found else f"{parts[0]} has no test {parts[1]!r}"
    if parts[1] not in classes:
        return f"{parts[0]} has no class {parts[1]!r}"
    return None if parts[2] in classes[parts[1]] else f"{parts[0]}::{parts[1]} has no test {parts[2]!r}"


def status(scenario):
    if not scenario["tests"]:
        return "not covered"
    return "partial" if scenario["gap"] else "covered"


def table_rows(text, heading):
    """The data rows of the first table under the heading that starts with `heading`."""
    section = text.split(heading, 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("|")]
    return rows[2:]  # the header and its separator


def expected_ids():
    """The scenario ids the sources hold: the rows of the traceability table and the rows of the plan's sections 4 and 5."""
    requirements = REQUIREMENTS.read_bytes().decode("utf-8")
    scenarios = re.findall(r"^\| (S[1-6]-\d+) \|", requirements, re.M)
    plan = PLAN.read_bytes().decode("utf-8")
    surfaces = len(table_rows(plan, "## 4. "))
    checks = len(table_rows(plan, "## 5. "))
    return scenarios + [f"P4-{i}" for i in range(1, surfaces + 1)] + [f"P5-{i}" for i in range(1, checks + 1)]


def problems(mapping=None):
    """Every way the mapping disagrees with the tests and the sources, as sentences (empty when it agrees)."""
    mapping = mapping or json.loads(MAPPING.read_bytes().decode("utf-8"))
    files, found = test_files(), []
    tagged = mapping["files"]
    found += [
        f"{stem}.py is not tagged by area: add it to `files` in {MAPPING.name}"
        for stem in sorted(set(files) - set(tagged))
    ]
    found += [f"{stem} is tagged but tests/{stem}.py does not exist" for stem in sorted(set(tagged) - set(files))]
    found += [
        f"{stem}: areas must be one or more of {AREAS}, each once; got {areas}"
        for stem, areas in tagged.items()
        if not areas or any(a not in AREAS for a in areas) or len(set(areas)) != len(areas)
    ]
    ids = [s["id"] for s in mapping["scenarios"]]
    wanted = set(expected_ids())
    found += [f"{ident} is mapped but the sources have no such scenario" for ident in sorted(set(ids) - wanted)]
    found += [f"{ident} is in the sources but not in the mapping" for ident in sorted(wanted - set(ids))]
    found += [f"{ident} is mapped twice" for ident in sorted({i for i in ids if ids.count(i) > 1})]
    for scenario in mapping["scenarios"]:
        for ref in scenario["tests"]:
            why = resolve(ref, files)
            if why:
                found.append(f"{scenario['id']}: {why}")
        if not scenario["tests"] and not scenario["gap"]:
            found.append(f"{scenario['id']}: no test and no reason: say what is missing in `gap`")
    return found


HEAD = """# Lutin V2 — tests by area and traceability of the scenarios

QUALITY-003, decision C-16: the flat layout and `tests/run_tests.py` stay, tests are **tagged**, not moved. This page is written by
`tools/test_traceability.py` from `docs/v2/test_traceability.json` (do not edit it by hand: change the mapping and run
`python tools/test_traceability.py --write`). `tests/test_traceability.py` fails when a test file is not tagged, when a tagged
file, class or method no longer exists, when a scenario of the sources is missing, and when this page is out of date.

What the page claims, and what it does not: a tag says what a file mostly protects, read from its docstring and its cases, not
measured; a scenario's tests are the ones that prove part or all of it, chosen by reading them. « Covered » means the listed tests
prove the whole scenario as the sources word it, on the fake engine and on this code; « partial » says in the last column what
they leave out; « not covered » means nothing can be tested yet or nothing is, and says why. A green test here says nothing about a
real model, Linux, Docker or the installers unless the scenario's own row says so (see `COMPATIBILITY.md` for what ran
where).

Scenario numbers: `S2-1` to `S6-10` are those of the traceability table of `MASTER_REQUIREMENTS.md` (study 1 has no numbered
scenario); `P4-n` are the rows of section 4 of `TEST_AND_SECURITY_PLAN.md` (new surfaces and their bypass tests), `P5-n` the rows
of its section 5 (cross-cutting checks), numbered in table order.
"""


def render(mapping=None):
    mapping = mapping or json.loads(MAPPING.read_bytes().decode("utf-8"))
    tagged = mapping["files"]
    scenarios = mapping["scenarios"]
    counts = {s: sum(1 for x in scenarios if status(x) == s) for s in ("covered", "partial", "not covered")}
    out = [HEAD, "## Areas\n"]
    out.append(f"{len(tagged)} test files. A file can carry several areas, so the counts add up to more than that.\n")
    out.append("| Area | Files | What it holds |\n|---|---|---|")
    for area in AREAS:
        names = [stem for stem, areas in tagged.items() if area in areas]
        out.append(f"| {area} | {len(names)} | {MEANING[area]} |")
    out.append("\n## Test files by area\n")
    for area in AREAS:
        names = sorted(stem for stem, areas in tagged.items() if area in areas)
        out.append(f"**{area}** ({len(names)}): " + ", ".join(f"`{n}`" for n in names) + "\n")
    out.append("## Scenarios\n")
    out.append(
        f"{len(scenarios)} scenarios: {counts['covered']} covered, {counts['partial']} partial, "
        f"{counts['not covered']} not covered.\n"
    )
    out.append("| Scenario | What | Status | Tests | What the tests leave out |\n|---|---|---|---|---|")
    for s in scenarios:
        tests = "<br>".join(f"`{t}`" for t in s["tests"]) or "none"
        out.append(f"| {s['id']} | {s['short']} | {status(s)} | {tests} | {s['gap'] or '—'} |")
    out.append("")
    gaps = [s for s in scenarios if status(s) == "not covered"]
    out.append("## Scenarios with no test\n")
    out.append("\n".join(f"- **{s['id']}** {s['short']}: {s['gap']}" for s in gaps) + "\n")
    return "\n".join(out)


def main(argv):
    found = problems()
    for line in found:
        print(line)
    if "--write" in argv:
        PAGE.write_bytes(render().encode("utf-8"))
        print(f"written: {PAGE.relative_to(ROOT)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
