"""Two small read-only tools that every reference assistant has: find files by NAME (like a glob), and calculate exactly.

A small model gets arithmetic wrong, and it cannot list "all the test_*.py" with `lister` (one folder at a time).
Here the answer is exact and immediate. No approval is asked (nothing is changed) and no code is run: the calculation
goes through an expression parser that accepts only numbers, operators and a few mathematical functions.
"""

import ast
import fnmatch
import math
import operator
import os
import re

from . import app_context as _context
from . import fs_guard
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

MAX_FOUND = 200

# --- Find files ---------------------------------------------------------------------------------------------------


def tool_find(pattern, folder="."):
    """The files whose NAME matches `pattern` ("*.py", "test_*.py", "docs/*.md"), in `folder` and below, newest first.

    Raises `ToolError` for an empty pattern or a folder that is not one.
    """
    from .tools import safe_path, rel

    pattern = str(pattern or "").strip().replace("\\", "/")
    if not pattern:
        raise _m.ToolError(_t("Motif vide : donne un nom ou un motif comme « *.py » ou « test_*.json »."))
    root = safe_path(folder)
    if not root.is_dir():
        raise _m.ToolError(_t("Ce n'est pas un dossier : ") + str(folder))
    patterns = [p.strip() for p in pattern.replace(",", " ").split() if p.strip()]
    if not any(c in pattern for c in "*?["):
        # A word without a wildcard is a piece of a name: "univers" finds univers.md and mon_univers.txt.
        patterns = [f"*{p}*" for p in patterns]
    found, cut = [], False
    for current, subfolders, files in os.walk(str(root)):
        subfolders[:] = sorted(
            d
            for d in subfolders
            if d not in _m.IGNORED_FOLDERS
            and not _m.path_ignored(os.path.join(current, d))
            and not fs_guard.skipped_in_walk(os.path.join(current, d), _context.root())
        )
        for name in files:
            path = os.path.join(current, name)
            relative = os.path.relpath(path, str(_context.root())).replace("\\", "/")
            if any(
                fnmatch.fnmatch(name.lower(), p.lower()) or fnmatch.fnmatch(relative.lower(), p.lower())
                for p in patterns
            ):
                if fs_guard.skipped_in_walk(path, _context.root()):
                    continue  # a link to a file outside the project, or a special file
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                found.append((st.st_mtime, relative, st.st_size))
        # Stop walking: too many files, so the pattern is too broad.
        if len(found) >= MAX_FOUND * 5:
            cut = True
            break
    if not found:
        return _t(
            "Aucun fichier ne correspond à « {} » dans {}. Essaie un motif plus large (par exemple « *.md ») ou un autre dossier."
        ).format(pattern, rel(root))
    found.sort(reverse=True)
    lines = [f"{r}  ({t} octets)" for _, r, t in found[:MAX_FOUND]]
    if len(found) > MAX_FOUND or cut:
        lines.append(_t("... (liste coupée : {} fichiers ou plus, précise le motif ou le dossier)").format(MAX_FOUND))
    return "\n".join(lines)


# --- Calculate ----------------------------------------------------------------------------------------------------
OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
FUNCTIONS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "floor": math.floor,
    "ceil": math.ceil,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "radians": math.radians,
    "degrees": math.degrees,
    "factorial": math.factorial,
    "gcd": math.gcd,
    "sum": lambda *a: sum(a),
    "pow": pow,
}
CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
POWER_LIMIT = 10_000
DIGITS_LIMIT = 400
DEPTH_LIMIT = 40


def _eval(node, depth=0):
    """Evaluates a parsed expression node, allowing only the operators, constants and functions listed above.

    Raises `ValueError` for anything else, and for nesting deeper than `DEPTH_LIMIT`.
    """
    if depth > DEPTH_LIMIT:
        raise ValueError(_t("expression trop imbriquée"))
    child_depth = depth + 1
    if isinstance(node, ast.Expression):
        return _eval(node.body, child_depth)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in CONSTANTS:
        return CONSTANTS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
        left, right = _eval(node.left, child_depth), _eval(node.right, child_depth)
        # Power is the only operation that can explode: limit the exponent, and the digit count for integers.
        if isinstance(node.op, ast.Pow) and (
            abs(right) > POWER_LIMIT
            or (
                isinstance(left, int)
                and isinstance(right, int)
                and right > 0
                and abs(left) > 1
                and right * math.log10(abs(left)) > DIGITS_LIMIT
            )
        ):
            raise ValueError(_t("puissance trop grande"))
        return OPERATORS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY:
        return UNARY[type(node.op)](_eval(node.operand, child_depth))
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in FUNCTIONS
        and not node.keywords
        and len(node.args) <= 8
    ):
        args = [_eval(arg, child_depth) for arg in node.args]
        if node.func.id == "factorial" and (len(args) != 1 or not isinstance(args[0], int) or args[0] > 500):
            raise ValueError(_t("factorielle trop grande"))
        return FUNCTIONS[node.func.id](*args)
    raise ValueError(
        _t(
            "élément non autorisé (seuls les nombres, + - * / // % **, les parenthèses et les fonctions mathématiques courantes sont permis)"
        )
    )


def _format_value(value):
    """Shows a number exactly: integers and short floats in full, long integers cut with their digit count."""
    if isinstance(value, float):
        if value != value or value in (math.inf, -math.inf):
            return str(value)
        if value == int(value) and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.12g}"
    text = str(value)
    return text if len(text) <= 60 else "{} ({} chiffres)".format(text[:20] + "…" + text[-10:], len(text.lstrip("-")))


def tool_calculate(expression):
    """The exact result of an arithmetic expression ("17 * 23 + 4", "sqrt(2) * 10"; "15% of 80" is written "80 * 0.15").

    Raises `ToolError` for an empty or too long expression, a division by zero, or anything it does not accept.
    """
    text = str(expression or "").strip().replace("×", "*").replace("÷", "/").replace("^", "**")
    if not re.search(r"[A-Za-z]", text):
        # "3,5 * 2": a French decimal comma. Not when it is a call argument, as in max(1,2).
        text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    if not text or len(text) > 300:
        raise _m.ToolError(_t("Expression vide ou trop longue (300 caractères au plus)."))
    try:
        result = _eval(ast.parse(text, mode="eval"))
    except ZeroDivisionError:
        raise _m.ToolError(_t("Division par zéro.")) from None
    except (ValueError, SyntaxError, TypeError, OverflowError) as error:
        raise _m.ToolError(
            _t("Calcul impossible : {}.").format(str(error)[:150] or _t("expression invalide"))
        ) from error
    return f"{text} = {_format_value(result)}"
