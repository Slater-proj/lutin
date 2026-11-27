"""What the check at start-up found (see lutin.updates): a newer Lutin and model proposals, read from cache files,
never from the network.

Re-exported by `core` under the same names.
"""

import json
import os
from pathlib import Path

from . import core as _m


def new_lutin_version():
    """La version de Lutin annoncée par la vérification au lancement (un fichier du cache, jamais le réseau) ; None s'il n'y en a pas de nouvelle ou si tu l'as ignorée."""
    chemin = os.environ.get("LUTIN_VERSION_CACHE")
    if not chemin:
        return None
    from . import updates

    return updates.new_version(chemin, _m.VERSION)


def read_proposals():
    """Nouveautés de modèles trouvées par la vérification au lancement (voir lutin.updates) : un fichier du cache, jamais le réseau."""
    chemin = os.environ.get("LUTIN_PROPOSITIONS")
    d = _m.read_json(Path(chemin), None) if chemin else None
    return d if isinstance(d, dict) else {"propositions": [], "erreurs": [], "date": 0}


def handle_proposal(cle, appliquer):
    """« Ne plus proposer » (appliquer=False) ou « installé : c'est maintenant mon modèle pour ce rôle » (appliquer=True). Les deux retirent la proposition de la liste."""
    config_f = os.environ.get("LUTIN_CONFIG")
    prop = next((p for p in read_proposals().get("propositions", []) if p.get("cle") == cle), None)
    if not config_f or not prop:
        raise ValueError("Proposition introuvable.")
    cfg = _m.read_json(Path(config_f), {})
    modeles = cfg.setdefault("modeles", {})
    modeles.setdefault("ignores", [])
    if cle not in modeles["ignores"] and not (
        appliquer and prop.get("type") == "maj"
    ):  # une mise à jour installée ne doit pas faire taire les suivantes
        modeles["ignores"].append(cle)
    if appliquer and prop.get("role"):
        modeles.setdefault("choisis", {})[prop["role"]] = prop["modele"]
    _m.write_atomic(Path(config_f), json.dumps(cfg, ensure_ascii=False, indent=1))
    chemin = os.environ.get("LUTIN_PROPOSITIONS")
    if chemin:
        d = read_proposals()
        d["propositions"] = [p for p in d.get("propositions", []) if p.get("cle") != cle]
        _m.write_atomic(Path(chemin), json.dumps(d, ensure_ascii=False, indent=1))
    return {"ok": True}
