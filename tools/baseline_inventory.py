"""Inventory of the released 1.x line, read from the source without running it (V2 study 2, docs/v2/).

    python tools/baseline_inventory.py                      prints the inventory (Markdown)
    python tools/baseline_inventory.py --check-mapping F    checks that the feature mapping in F names every module once

Why: V2 starts from what 1.x really has, not from what the ADRs and module headers say. This script counts the modules, the
`/api/v1` routes, the tests, the stores and the interface files, so that `docs/v2/BASELINE_AND_FEATURE_MAPPING.md` can be
regenerated on any commit and compared.

What it reads:
  modules   every top-level module or package of src/lutin: files, lines, first sentence of its docstring
  routes    tests/fixtures/api_v1_routes.json (kept equal to the route table by tests/test_api_v1_*), by resource and right
  tests     tests/test_*.py files and the `def test_` methods in them
  stores    SQLite tables created in src/lutin, the store's SCHEMA_VERSION, and the JSON/JSONL file names written as literals
  interface frontend/src files by folder, and the Vitest files (*.test.ts)
What it does not do: judge a feature. The status of each feature (kept, improved, ...) is written by hand in the mapping
table, and --check-mapping only verifies that this table covers every module exactly once and counts the statuses.
"""

import ast
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "lutin"
TOOLING_FILES = {"package.json", "package-lock.json", "tsconfig.json"}
STATUSES = ("Kept", "Improved", "Refactored", "Replaced", "Deprecated", "Postponed", "Experimental")


def top_level_modules():
    """{name: [files]} for every top-level module (x.py) and package (folder holding .py files) of src/lutin."""
    modules = {}
    for path in sorted(SRC.iterdir()):
        if path.suffix == ".py":
            modules[path.stem] = [path]
        elif path.is_dir():
            files = sorted(path.rglob("*.py"))
            if files:
                modules[path.name] = files
    return modules


def summary(files):
    """First sentence of the module's docstring (the package's __init__.py for a package)."""
    head = next((f for f in files if f.name == "__init__.py"), files[0])
    try:
        doc = ast.get_docstring(ast.parse(head.read_text(encoding="utf-8"))) or ""
    except SyntaxError:
        return "(does not parse)"
    first = re.split(r"(?<=[.!?])\s", " ".join(doc.split()), maxsplit=1)[0]
    return (first[:117] + "...") if len(first) > 120 else first


def lines(path):
    return sum(1 for _ in path.open(encoding="utf-8"))


def section_modules(modules):
    total_files = sum(len(f) for f in modules.values())
    total_lines = sum(lines(p) for f in modules.values() for p in f)
    out = [
        "## Modules",
        "",
        f"{len(modules)} top-level modules and packages, {total_files} files, {total_lines:,} lines.",
        "",
        "| Module | Files | Lines | What its docstring says |",
        "|---|---|---|---|",
    ]
    for name, files in modules.items():
        kind = f"`{name}/`" if (SRC / name).is_dir() else f"`{name}`"
        text = summary(files).replace("|", "\\|")
        out.append(f"| {kind} | {len(files)} | {sum(lines(p) for p in files):,} | {text} |")
    return out


def section_routes():
    routes = json.loads((ROOT / "tests" / "fixtures" / "api_v1_routes.json").read_text(encoding="utf-8"))
    by_resource = defaultdict(Counter)
    for route in routes:
        resource = route["path"].split("/")[3] if route["path"].count("/") >= 3 else "(root)"
        by_resource[resource][route["method"]] += 1
    rights = Counter(route["right"] for route in routes)
    out = [
        "## Routes `/api/v1`",
        "",
        f"{len(routes)} routes in {len(by_resource)} resources. Rights: "
        + ", ".join(f"{k} {v}" for k, v in sorted(rights.items(), key=lambda kv: -kv[1]))
        + ".",
        "",
        "| Resource | Routes | Methods |",
        "|---|---|---|",
    ]
    for resource, methods in sorted(by_resource.items()):
        out.append(
            f"| `{resource}` | {sum(methods.values())} | {', '.join(f'{m} {n}' for m, n in sorted(methods.items()))} |"
        )
    return out


def section_tests():
    files = sorted((ROOT / "tests").glob("test_*.py"))
    methods = sum(len(re.findall(r"^\s+def test_", f.read_text(encoding="utf-8"), re.M)) for f in files)
    browser = [f.name for f in files if "chrome" in f.read_text(encoding="utf-8").lower()]
    return [
        "## Tests",
        "",
        f"{len(files)} test files (one process each, `tests/lancer_tests.py`), {methods} `test_` methods; "
        f"{len(browser)} files mention a real browser (Chrome).",
    ]


def section_stores():
    tables = defaultdict(list)
    names = defaultdict(set)
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        module = path.relative_to(SRC).with_suffix("").as_posix().replace("/", ".")
        for table in re.findall(r"CREATE (?:VIRTUAL )?TABLE IF NOT EXISTS (\w+)", text):
            tables[module].append(table)
        for name in re.findall(r"[\"']([A-Za-z0-9_.-]+\.(?:jsonl?|db|sqlite))[\"']", text):
            if name not in TOOLING_FILES:
                names[name].add(module.split(".")[0])
    version = re.search(r"^SCHEMA_VERSION = (\d+)", (SRC / "store.py").read_text(encoding="utf-8"), re.M)
    out = ["## Stores", "", f"SQLite (`store`, schema version {version.group(1) if version else '?'}):"]
    out += [f"- `{module}`: {', '.join(f'`{t}`' for t in found)}" for module, found in sorted(tables.items())]
    out += [
        "",
        f"{len(names)} JSON, JSONL or database file names written as literals (settings, state, catalogues, logs):",
        "",
        "| File | Modules that name it |",
        "|---|---|",
    ]
    out += [f"| `{name}` | {', '.join(f'`{m}`' for m in sorted(mods))} |" for name, mods in sorted(names.items())]
    return out


def section_interface():
    src = ROOT / "frontend" / "src"
    if not src.is_dir():
        return ["## Interface", "", "No `frontend/src` folder."]
    counts = Counter(
        p.relative_to(src).parts[0] if len(p.relative_to(src).parts) > 1 else "(top)"
        for p in src.rglob("*")
        if p.is_file()
    )
    tests = len(list(src.rglob("*.test.ts")))
    return [
        "## Interface",
        "",
        "Files under `frontend/src`: "
        + ", ".join(f"`{k}` {v}" for k, v in sorted(counts.items()))
        + f"; {tests} Vitest files (`*.test.ts`).",
    ]


def dependencies():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    found = re.search(r"^dependencies = (\[[^\]]*\])", text, re.M)
    return ["## Runtime dependencies", "", f"`dependencies = {found.group(1) if found else '?'}` in `pyproject.toml`."]


def check_mapping(path):
    """Every top-level module appears in exactly one row of the mapping table.

    A mapping row is `| feature | modules in backticks | status | ... |`, its status one of STATUSES.
    """
    seen = Counter()
    statuses = Counter()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        cells = line.split("|")
        if len(cells) > 4 and line.startswith("| ") and cells[3].strip() in STATUSES:
            statuses[cells[3].strip()] += 1
            seen.update(m.rstrip("/") for m in re.findall(r"`([A-Za-z0-9_]+/?)`", cells[2]))
    modules = set(top_level_modules())
    missing = sorted(modules - set(seen))
    unknown = sorted(set(seen) - modules)
    twice = sorted(m for m, n in seen.items() if n > 1)
    for label, items in (("not mapped", missing), ("not a module", unknown), ("mapped twice", twice)):
        if items:
            print(f"{label}: {', '.join(items)}")
    print(
        f"{len(modules)} modules, {len(set(seen) & modules)} mapped; {sum(statuses.values())} features: "
        + ", ".join(f"{s} {statuses[s]}" for s in STATUSES)
    )
    return 1 if missing or unknown or twice else 0


def main(argv):
    if len(argv) == 3 and argv[1] == "--check-mapping":
        return check_mapping(argv[2])
    if len(argv) != 1:
        print(__doc__)
        return 2
    parts = [
        section_modules(top_level_modules()),
        section_routes(),
        section_tests(),
        section_stores(),
        section_interface(),
        dependencies(),
    ]
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n\n".join("\n".join(p) for p in parts))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
