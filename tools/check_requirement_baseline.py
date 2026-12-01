"""Check the « Base in 1.0 » column of docs/v2/MASTER_REQUIREMENTS.md against the code, and recount the table.

    python tools/check_requirement_baseline.py           prints the rows to look at, then the counts (Markdown)
    python tools/check_requirement_baseline.py --strict  exits 1 while a row is still flagged

Why: the column was first filled from the ADRs, the plan and the module headers, not from the code (V2 study 4). This
script checks what can be checked without judgement, so that a person only reads the rows it flags.

For each requirement row it reads the base cell (`1.0`, `Partial`, `Absent`, `?`, `n/a`, `rule`) and every name in
backticks there, and resolves each name against the repository:
  `x` or `x/`          a top-level module or package of src/lutin, else a word of the Python sources or workflows
  `METHOD /api/v1/x`   a route of tests/fixtures/api_v1_routes.json starting with that path (the query is ignored)
  `path/file.ext`      a file of the repository (a bare `ci.yml` is looked for in .github/workflows/), else a file
                       name written as a literal in the sources (`secrets.json`)
  ADR NNNN             a record of docs/adr/README.md, with its status
It flags: a `?` left in the cell, a name it cannot find, an ADR that is not accepted, and a « Covered » verdict whose
base cites no code at all (an ADR alone is not evidence that the code does it), unless the base is a rule or n/a.
A name that resolves proves that the code exists, not that it does all the requirement says: the flagged rows and
the « Covered » ones are still read by a person.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "lutin"
REQUIREMENTS = ROOT / "docs" / "v2" / "MASTER_REQUIREMENTS.md"
BASES = ("1.0", "Partial", "Absent", "?", "n/a", "rule")
VERDICTS = ("Covered", "Retain", "Adapt", "Defer", "Reject")


def requirement_rows(text):
    """(id, base cell, verdict cell) of every requirement row (the PROC rows have fewer cells and are skipped)."""
    rows = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) >= 8 and re.fullmatch(r"[A-Z]+-\d{3}", cells[0]):
            rows.append((cells[0], cells[4], cells[5]))
    return rows


def first_word(cell, words):
    return next((w for w in words if cell.startswith(w)), "other")


class Code:
    """What the references of a base cell are resolved against."""

    def __init__(self):
        self.modules = {
            p.stem if p.suffix == ".py" else p.name for p in SRC.iterdir() if p.suffix == ".py" or p.is_dir()
        }
        files = [*SRC.rglob("*.py"), *(ROOT / ".github" / "workflows").glob("*.yml")]
        self.sources = "\n".join(p.read_text(encoding="utf-8") for p in files)
        routes = json.loads((ROOT / "tests" / "fixtures" / "api_v1_routes.json").read_text(encoding="utf-8"))
        self.routes = [(r["method"], r["path"]) for r in routes]
        self.adrs = {}
        for line in (ROOT / "docs" / "adr" / "README.md").read_text(encoding="utf-8").splitlines():
            found = re.match(r"\| \[(\d{4})\]\([^)]+\) \| .* \| ([^|]+) \|$", line)
            if found:
                self.adrs[found.group(1)] = found.group(2).strip()

    def resolve(self, name):
        """A short note when the name is found, None when it is not."""
        name = name.strip()
        route = re.fullmatch(r"(?:(GET|POST|PATCH|PUT|DELETE) )?(/api/v1[^?\s]*)\S*", name)
        if route:
            method, path = route.groups()
            hits = [r for r in self.routes if r[1].startswith(path) and (method is None or r[0] == method)]
            return f"{len(hits)} routes" if hits else None
        if "/" in name.rstrip("/") or re.search(r"\.\w{1,4}$", name):
            candidates = [ROOT / name, ROOT / ".github" / "workflows" / name]
            if any(c.exists() for c in candidates):
                return "file"
            return "named in code" if f'"{name}"' in self.sources else None
        word = name.rstrip("/")
        if word in self.modules:
            return "module"
        return "in code" if re.search(r"(?<![\w.])" + re.escape(word) + r"(?!\w)", self.sources) else None


def check(rows, code):
    flags = []
    for ident, base, verdict in rows:
        notes = []
        if "?" in base.replace("?q=", ""):
            notes.append("« ? » left")
        names = re.findall(r"`([^`]+)`", base)
        notes += [f"`{n}` not found" for n in names if code.resolve(n) is None]
        for number in re.findall(r"ADRs? (\d{4})", base):
            status = code.adrs.get(number)
            if status is None:
                notes.append(f"ADR {number} unknown")
            elif not status.startswith("Accepted"):
                notes.append(f"ADR {number} is « {status} »")
        if verdict.startswith("Covered") and not names and not base.startswith(("rule", "n/a")):
            notes.append("Covered with no code cited")
        if notes:
            flags.append((ident, base, notes))
    return flags


def counts(rows):
    table = defaultdict(Counter)
    for ident, base, verdict in rows:
        domain = ident.split("-")[0]
        table[domain]["requirements"] += 1
        table[domain]["base " + first_word(base, BASES)] += 1
        table[domain][first_word(verdict, VERDICTS)] += 1
    columns = ["requirements", *VERDICTS, *("base " + b for b in BASES)]
    out = [
        "| Domain | " + " | ".join(c.replace("base ", "Base ") for c in columns) + " |",
        "|---" * (len(columns) + 1) + "|",
    ]
    total = Counter()
    for domain, counter in table.items():
        total.update(counter)
        out.append(f"| {domain} | " + " | ".join(str(counter[c]) for c in columns) + " |")
    out.append("| **Total** | " + " | ".join(f"**{total[c]}**" for c in columns) + " |")
    return out, total


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    rows = requirement_rows(REQUIREMENTS.read_text(encoding="utf-8"))
    flags = check(rows, Code())
    print(f"{len(rows)} requirement rows, {len(flags)} flagged.\n")
    for ident, base, notes in flags:
        print(f"- {ident}: {'; '.join(notes)} — base: {base}")
    table, total = counts(rows)
    print("\n" + "\n".join(table))
    other = total["other"]
    if other:
        print(f"\n{other} cells start with a word that is neither a base nor a verdict.")
    return 1 if "--strict" in argv and (flags or other) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
