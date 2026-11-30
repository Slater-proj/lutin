"""What the check at start-up found (see lutin.updates): a newer Lutin and model proposals, read from cache files,
never from the network.

Re-exported by `core` under the same names.
"""

import json
import os
from pathlib import Path

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy


def new_lutin_version():
    """The Lutin version announced by the start-up check (a cache file, never the network).

    None when there is no newer one or when it was dismissed.
    """
    path = os.environ.get("LUTIN_VERSION_CACHE")
    if not path:
        return None
    from . import updates

    return updates.new_version(path, _m.VERSION)


def read_proposals():
    """Model news found by the start-up check (see lutin.updates): a cache file, never the network."""
    path = os.environ.get("LUTIN_PROPOSITIONS")
    d = _m.read_json(Path(path), None) if path else None
    return d if isinstance(d, dict) else {"propositions": [], "erreurs": [], "date": 0}


def handle_proposal(cle, apply):
    """Handle a proposal: "stop proposing" (apply=False) or "installed, now my model for this role" (apply=True).

    Both remove the proposal from the list.
    """
    config_file = os.environ.get("LUTIN_CONFIG")
    prop = next((p for p in read_proposals().get("propositions", []) if p.get("cle") == cle), None)
    if not config_file or not prop:
        raise ValueError("Proposition introuvable.")
    cfg = _m.read_json(Path(config_file), {})
    models = cfg.setdefault("modeles", {})
    models.setdefault("ignores", [])
    # An installed update must not silence the following ones.
    if cle not in models["ignores"] and not (apply and prop.get("type") == "maj"):
        models["ignores"].append(cle)
    if apply and prop.get("role"):
        models.setdefault("choisis", {})[prop["role"]] = prop["modele"]
    _m.write_atomic(Path(config_file), json.dumps(cfg, ensure_ascii=False, indent=1))
    path = os.environ.get("LUTIN_PROPOSITIONS")
    if path:
        d = read_proposals()
        d["propositions"] = [p for p in d.get("propositions", []) if p.get("cle") != cle]
        _m.write_atomic(Path(path), json.dumps(d, ensure_ascii=False, indent=1))
    return {"ok": True}
