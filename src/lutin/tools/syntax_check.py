"""Syntax check after a write: Python and JSON in process, JavaScript (files and inline page scripts) with
`node --check` when node is installed."""

import json
import re
import secrets
import shutil
import subprocess

from .. import child_env
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .paths import rel
from .. import app_context as _context


# path -> True when a check really took place (no node = no JS check, and we do not pretend otherwise)
CHECK_DONE = {}


def check_syntax(f, texte):
    """Return a description of the syntax error, or "" when all is well (or the file type cannot be checked).

    Python: compile() without running. JSON: json.loads. JavaScript and inline scripts of HTML pages: "node --check"
    when node is installed.
    """
    suffix = f.suffix.lower()
    CHECK_DONE[rel(f)] = False
    try:
        if suffix == ".py":
            compile(texte, rel(f), "exec")
            CHECK_DONE[rel(f)] = True
        elif suffix == ".json":
            read_json(f.name, texte.lstrip("\ufeff"))
            CHECK_DONE[rel(f)] = True
        elif suffix in (".js", ".html"):
            return check_js(f, texte, suffix)
    except SyntaxError as error:
        return "ligne {} : {}{}".format(
            error.lineno, error.msg, (_t(" — « ") + error.text.strip()[:100] + " »") if error.text else ""
        ) + (around(texte, error.lineno) if error.lineno else "")
    except json.JSONDecodeError as error:
        return f"JSON invalide : {error}" + around(texte, error.lineno)
    except ValueError as error:
        return ("JSON invalide : {}" if suffix == ".json" else _t("Fichier illisible par Python : {}")).format(error)
    return ""


# JSON files whose own programs take comments and a comma too many.
WITH_COMMENTS = re.compile(
    r"^(?:tsconfig|jsconfig)[\w.-]*\.json$|^(?:settings|launch|tasks|extensions|devcontainer|\.eslintrc|\.babelrc)\.json$"
)
_NOT_JSON = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.S)
# What a program turns into JavaScript or into a page before a browser reads it: node would refuse it, wrongly.
_JSX = re.compile(r"(?:\breturn\s*\(?|=>\s*\(?|[=(?:]\s*)<(?:[A-Za-z][\w.]*[\s/>]|>)")
# A value put in by a template: {{ name }}, {{ data | tojson }}; not ${{a: 1}} nor style={{color: x}}.
TEMPLATE = re.compile(r"(?<![$=])\{\{-?\s*[\w.]+(?:\s*\|[^{}]*)?\s*-?\}\}|\{%|<%|<\?(?:php|=)")
_MODULE = re.compile(r"^\s*(?:import\s*[\w*{\"']|export\s+(?:default|const|let|var|function|class|async|\{|\*))", re.M)


def read_json(name, text):
    """Raise when this JSON cannot be read by the program it is for."""
    try:
        json.loads(text)
    except json.JSONDecodeError:
        if not WITH_COMMENTS.match(name):
            raise
        bare = _NOT_JSON.sub(lambda found: found.group(1) or " ", text)
        json.loads(re.sub(r",(\s*[}\]])", r"\1", bare))


def around(texte, number, before=6, after=3):
    """The numbered lines around an error, so that the model corrects what is there and not what it remembers."""
    lines = texte.split("\n")
    number = max(1, min(len(lines), int(number or 1)))
    shown = range(max(1, number - before), min(len(lines), number + after) + 1)
    return "\n" + "\n".join(
        "{} {:>4} | {}".format(">" if n == number else " ", n, lines[n - 1].rstrip()[:200]) for n in shown
    )


def check_js(f, texte, suffixe):
    """Check JavaScript (a .js file or the inline scripts of an .html page) with `node --check`.

    Return "" when all is well or when node is not installed.
    """
    node = shutil.which("node")
    if not node:
        return ""
    if suffixe == ".js":
        pieces = [(1, texte)]
    else:
        # inline scripts of an HTML page (not those that load a file)
        pieces = []
        for m in re.finditer(r"<script(?P<attrs>[^>]*)>(?P<code>.*?)</script>", texte, re.S | re.I):
            if (
                "src=" not in m.group("attrs").lower()
                and "json" not in m.group("attrs").lower()
                and m.group("code").strip()
            ):
                pieces.append((texte.count("\n", 0, m.start("code")) + 1, m.group("code")))
    pieces = [(line, code) for line, code in pieces if not TEMPLATE.search(code) and not _JSX.search(code)]
    if not pieces:
        return ""
    for first_line, code in pieces:
        # by its name, node knows a script from a module whatever its version
        tmp = _m.DATA / ("verif-" + secrets.token_hex(3) + (".mjs" if _MODULE.search(code) else ".js"))
        try:
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(code, encoding="utf-8")
            result = subprocess.run(
                [node, "--check", str(tmp)], capture_output=True, timeout=20, env=child_env.minimal()
            )
        except (OSError, subprocess.TimeoutExpired):
            return ""
        finally:
            tmp.unlink(missing_ok=True)
        if result.returncode != 0:
            stderr_text = result.stderr.decode("utf-8", "replace")
            m = re.search(r":(\d+)\s*\n", stderr_text)
            line_number = (int(m.group(1)) + first_line - 1) if m else first_line
            detail = next((line.strip() for line in stderr_text.splitlines() if "Error" in line), "erreur JavaScript")
            return _t("JavaScript, vers la ligne {} : {}").format(line_number, detail[:160]) + around(
                texte, line_number
            )
    CHECK_DONE[rel(f)] = True
    return ""


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CHECK_DONE)
