"""The action log: who changed what, ran which command, with which approval (`journal-actions.jsonl` in the data folder).

Re-exported by `core` under the same names. The data folder and the work folder are read from `core` at call time.
"""

import json
import os
from datetime import datetime

from . import core as _m

ACTION_LOG_MAX = 5_000_000  # its own name: as a second LOG_MAX it replaced the limit of lutin.log (core.LOG_MAX, 1 MB)
LOGGED_TOOLS = {"ecrire", "modifier", "modifier_plusieurs", "executer", "installer_module", "comfy_generer"}


def log_path():
    return _m.DATA / "journal-actions.jsonl"


def record_action(ctx, outil, args, issue):
    """Une ligne par action qui modifie quelque chose. Jamais le contenu des fichiers ni la sortie des commandes : seulement quoi, où, avec quel accord, pour qui. Ne plante jamais."""
    try:
        cible = ""
        if outil in ("ecrire", "modifier", "modifier_plusieurs"):
            cible = str(args.get("chemin", ""))
        elif outil == "executer":
            cible = str(args.get("commande", ""))
        elif outil == "installer_module":
            cible = str(args.get("module", ""))
        elif outil.startswith("mcp__"):
            cible = outil  # un outil d'un connecteur MCP : on garde son nom, jamais ses arguments
        entree = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "conversation": (ctx.get("conv") or {}).get("id", ""),
            "dossier": str(_m.ROOT),
            "outil": outil,
            "cible": cible[:300],
            "issue": issue[:200],
            "accord": ctx.pop("dernier_accord", "aucun"),
            "qui": ctx.get("identite", ""),
        }
        f = log_path()
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.is_file() and f.stat().st_size > ACTION_LOG_MAX:
            os.replace(str(f), str(f.with_name(f.name + ".1")))
        with open(f, "a", encoding="utf-8") as h:
            h.write(json.dumps(entree, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_log(n=200):
    n = max(1, min(2000, int(n)))
    try:
        lignes = log_path().read_text(encoding="utf-8").splitlines()[-n:]
    except OSError:
        return []
    sortie = []
    for ligne in lignes:
        try:
            sortie.append(json.loads(ligne))
        except ValueError:
            continue
    return sortie[::-1]  # la plus récente d'abord
