"""The addresses of the page that an ad blocker would cut, and the names it would hide.

A page of Lutin is a page like another for a blocker: EasyPrivacy, on by default in several of them, holds the rule
`/api/v1/activity|$~third-party,xmlhttprequest`, which cut the reading behind the banner of the downloads for every
person with such a blocker, without a word (3.0.0rc5). The lists change: run this before a release.

    python tools/blocking_lists.py            reads the public lists (network) and says what they would cut
    python tools/blocking_lists.py FILE...    the same with lists already on disk

Exit code 1 when something the page uses is cut or hidden. `tests/test_blocking_lists.py` checks the reading of the rules.
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "frontend" / "src"
LISTS = (
    "https://easylist.to/easylist/easylist.txt",
    "https://easylist.to/easylist/easyprivacy.txt",
    "https://ublockorigin.github.io/uAssets/filters/privacy.txt",
)
HOST = "http://127.0.0.1:8777"
# A rule kept for some sites, or for the requests sent to another site than the page: never about a page of Lutin.
ELSEWHERE = ("domain=", "from=", "to=", "removeparam", "csp", "badfilter", "denyallow=")
OPTIONS = re.compile(r"\$[~a-z0-9_,=|.\-*]+$")


def rule(line):
    """The pattern of a rule that may cut a request of a page of this machine, or None."""
    line = line.strip()
    if not line or line[0] in "![" or line.startswith(("@@", "||")) or re.search(r"#[@?$%]?#", line):
        return None
    found = OPTIONS.search(line)
    options = found[0][1:].split(",") if found else []
    body = line[: found.start()] if found else line
    if len(body) < 4 or (body[0] == body[-1] == "/" and re.search(r"[\\\[(]", body)):
        return None  # a regular expression of the list: long ones, made for one advertiser
    if {"third-party", "3p"} & set(options) or any(one.startswith(ELSEWHERE) for one in options):
        return None
    text = re.escape(body).replace(r"\*", ".*").replace(r"\^", r"(?:[^\w.%-]|$)")
    return re.compile(re.sub(r"\\\|$", "$", re.sub(r"^\\\|", "^", text)), re.IGNORECASE)


def hidden(line):
    """The class (`.name`) or the identifier (`#name`) a rule hides on every site, or None."""
    found = re.fullmatch(r"##([.#][\w-]+)", line.strip())
    return found[1] if found else None


def addresses(page=PAGE):
    """What the page asks the server for: the paths written in its sources, their variable parts filled."""
    paths = set()
    for source in [*page.rglob("*.ts"), *page.rglob("*.svelte")]:
        if source.name.endswith(".test.ts"):
            continue
        for path in re.findall(r"""["`](/[a-z][\w./${}()\-?=&]*)""", source.read_text(encoding="utf-8")):
            paths.add(re.sub(r"\$\{.*$", "abc123", path))
    outside = {"/open/0123abcd?path=site/index.html", f"/shown/{'k' * 32}/index.html"}  # a file shown (shown_files.py)
    return sorted([*(HOST + "/api/v1" + path for path in paths), *(HOST + path for path in outside)])


def names(page=PAGE):
    """The classes and the identifiers of the page, as a rule writes them."""
    text = "".join(source.read_text(encoding="utf-8") for source in page.rglob("*.svelte"))
    classes = {one for group in re.findall(r'class="([^"{]*)"', text) for one in group.split()}
    classes |= set(re.findall(r"class:([\w-]+)", text))
    return {"." + one for one in classes} | {"#" + one for one in re.findall(r'\bid="([\w-]+)"', text)}


def found(lines, asked, shown):
    """[(what is cut or hidden, the rule)]."""
    result = []
    for line in lines:
        name = hidden(line)
        if name in shown:
            result.append((name, line.strip()))
        pattern = None if name else rule(line)
        if pattern:
            result += [(address[len(HOST) :], line.strip()) for address in asked if pattern.search(address)]
    return result


def main(files):
    lines = []
    for where in files or LISTS:
        if where.startswith("https://"):
            asked = urllib.request.Request(where, headers={"User-Agent": "lutin-blocking-lists"})  # no name: refused
            with urllib.request.urlopen(asked, timeout=60) as answer:
                text = answer.read().decode("utf-8", "replace")
        else:
            text = Path(where).read_text(encoding="utf-8", errors="replace")
        lines += text.splitlines()
    asked = addresses()
    problems = found(lines, asked, names())
    print(json.dumps({"addresses": len(asked), "rules": len(lines), "cut": problems}, indent=1, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
