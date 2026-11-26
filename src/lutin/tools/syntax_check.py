"""Syntax check after a write: Python and JSON in process, JavaScript (files and inline page scripts) with
`node --check` when node is installed."""

import json
import re
import secrets
import shutil
import subprocess

from .. import core as _m
from ..i18n import t as _t
from .paths import rel


CHECK_DONE = {}  # chemin -> True si un contrôle a vraiment eu lieu (node absent = pas de contrôle JS, on ne le prétend pas)


def check_syntax(f, texte):
    """Renvoie une description de l'erreur de syntaxe, ou « » si tout va bien (ou si on ne sait pas vérifier ce type de fichier).
    Python : compile() sans exécuter. JSON : json.loads. JavaScript et scripts de pages HTML : « node --check » si node est installé."""
    suffixe = f.suffix.lower()
    CHECK_DONE[rel(f)] = False
    try:
        if suffixe == ".py":
            compile(texte, rel(f), "exec")
            CHECK_DONE[rel(f)] = True
        elif suffixe == ".json":
            json.loads(texte.lstrip("﻿"))
            CHECK_DONE[rel(f)] = True
        elif suffixe in (".js", ".html"):
            return check_js(f, texte, suffixe)
    except SyntaxError as e:
        return "ligne {} : {}{}".format(e.lineno, e.msg, (_t(" — « ") + e.text.strip()[:100] + " »") if e.text else "")
    except ValueError as e:
        return ("JSON invalide : {}" if suffixe == ".json" else _t("Fichier illisible par Python : {}")).format(e)
    return ""


def check_js(f, texte, suffixe):
    node = shutil.which("node")
    if not node:
        return ""
    if suffixe == ".js":
        morceaux = [(1, texte)]
    else:  # scripts en ligne d'une page HTML (pas ceux qui chargent un fichier)
        morceaux = []
        for m in re.finditer(r"<script(?P<attrs>[^>]*)>(?P<code>.*?)</script>", texte, re.S | re.I):
            if (
                "src=" not in m.group("attrs").lower()
                and "json" not in m.group("attrs").lower()
                and m.group("code").strip()
            ):
                morceaux.append((texte.count("\n", 0, m.start("code")) + 1, m.group("code")))
    if not morceaux:
        return ""
    for debut, code in morceaux:
        tmp = _m.DATA / ("verif-" + secrets.token_hex(3) + ".js")
        try:
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(code, encoding="utf-8")
            r = subprocess.run([node, "--check", str(tmp)], capture_output=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        finally:
            tmp.unlink(missing_ok=True)
        if r.returncode != 0:
            sortie = r.stderr.decode("utf-8", "replace")
            m = re.search(r":(\d+)\s*\n", sortie)
            ligne = (int(m.group(1)) + debut - 1) if m else debut
            detail = next((l.strip() for l in sortie.splitlines() if "Error" in l), "erreur JavaScript")
            return _t("JavaScript, vers la ligne {} : {}").format(ligne, detail[:160])
    CHECK_DONE[rel(f)] = True
    return ""
