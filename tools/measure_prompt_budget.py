"""Measure what a heavy project adds to the request, on three windows (ADR 0018: measure before changing).

A project with 40 skill sheets, an 8,000-character AGENTS.md and 25 connector tools is built in a temporary folder, and
the system message and the tool list Lutin would send are measured in tokens (Lutin's own estimate: three characters a
token) against the window. Nothing is sent to a model and no real folder is read.

Usage: python tools/measure_prompt_budget.py

Measured on 2026-12-06 (before the skill list, the project files and the connector tools were bound to the window):
    ctx=  4096 tools=32 tools_tok=  6902 system_tok=  5285 total= 12187 = 297.5% of window
    ctx=  8192 tools=40 tools_tok=  8868 system_tok=  5285 total= 14153 = 172.8% of window
    ctx= 24576 tools=43 tools_tok=  9515 system_tok=  5285 total= 14800 =  60.2% of window
(`tests/test_prompt_budget.py` holds the rules this measure led to.)
"""

import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

TEMP = Path(tempfile.mkdtemp(prefix="lutin-measure-budget-"))
atexit.register(shutil.rmtree, TEMP, ignore_errors=True)
for key in [k for k in os.environ if k.startswith("LUTIN_")]:
    del os.environ[key]
for key, folder in (
    ("LUTIN_HOME", "home"),
    ("LUTIN_DONNEES", "home/donnees"),
    ("LUTIN_MEMOIRE", "home/memoire"),
    ("LUTIN_RACINE", "project"),
):
    (TEMP / folder).mkdir(parents=True)
    os.environ[key] = str(TEMP / folder)
for key in ("LUTIN_SANS_DEMARRAGE", "LUTIN_SANS_GARDE", "LUTIN_TESTS"):
    os.environ[key] = "1"
os.environ["LUTIN_LANGUE"] = "fr"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lutin import core as _m  # noqa: E402  (first: the modules below import it)
from lutin import agent, mcp  # noqa: E402

project = TEMP / "project"
(project / "skills").mkdir()
for i in range(40):
    (project / "skills" / f"fiche_{i:02d}.md").write_text(
        f"# Fiche numero {i} sur un sujet assez precis du projet\n\n"
        f"À lire quand on parle du sujet {i} et de ses cas particuliers dans le projet\n\ncorps\n",
        encoding="utf-8",
    )
(project / "AGENTS.md").write_text(("Regle de travail du depot : " + "x" * 60 + "\n") * 110, encoding="utf-8")
tools = {
    f"outil_{i:02d}": {
        "description": "Description assez longue d'un outil de connecteur qui explique ce qu'il fait " * 3,
        "schema": {
            "type": "object",
            "properties": {
                name: {"type": "string", "description": "le parametre " + name + " de l'outil"}
                for name in ("owner", "repo", "query", "page")
            },
            "required": ["query"],
        },
        "lecture": True,
        "autorise": True,
    }
    for i in range(25)
}
mcp.write(
    {
        "serveurs": {
            "gh": {
                "nom": "GitHub",
                "type": "stdio",
                "commande": ["x"],
                "actif": True,
                "lecture_seule": True,
                "outils": tools,
            }
        }
    }
)
base = dict(_m.settings())
for num_ctx in (4096, 8192, 24576):
    r = dict(base, num_ctx=num_ctx, modele="m", mode="polyvalent")
    sent = agent.mode_tools(r)
    system = agent.system_instructions(r)
    tool_tokens = len(json.dumps(sent, ensure_ascii=False)) // 3
    total = tool_tokens + len(system) // 3
    print(
        f"ctx={num_ctx:6} tools={len(sent):2} tools_tok={tool_tokens:6} system_tok={len(system) // 3:6} "
        f"total={total:6} = {100 * total / num_ctx:5.1f}% of window"
    )
