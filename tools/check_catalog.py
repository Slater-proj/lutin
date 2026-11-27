"""Check that every model of the catalog still exists in the Ollama registry.

    python tools/check_catalog.py

Exit code 1 if at least one model has disappeared (the weekly CI then opens an alert). Network errors do not count as
disappearances: a model is declared missing only when the registry explicitly answers "not found".
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lutin import model_catalog, updates  # noqa: E402


def disparus(cat, http=updates.http_get):
    """[(model id, reason)] for the models the registry no longer knows."""
    missing, uncertain = [], []
    for m in cat["modeles"]:
        namespace, name, tag = updates.split_model_name(m["id"])
        try:
            status, _, _ = http(
                f"{updates.REGISTRY}/{namespace}/{name}/manifests/{tag}", {"Accept": updates.ACCEPT_MANIFEST}
            )
        except OSError as e:
            uncertain.append((m["id"], f"réseau : {e}"))
            continue
        if status in (404, 400):
            missing.append((m["id"], "introuvable dans le registre"))
        elif status != 200:
            uncertain.append((m["id"], f"réponse {status}"))
    return missing, uncertain


def principal():
    """Print the models that disappeared and those that could not be checked; returns the exit code."""
    missing, uncertain = disparus(model_catalog.load())
    for model_id, reason in uncertain:
        print(f"? {model_id} : {reason} (ignoré)")
    for model_id, reason in missing:
        print(f"✘ {model_id} : {reason}")
    if not missing:
        print(
            "✔ tous les modèles du catalogue existent ({} vérifiés, {} incertains)".format(
                len(model_catalog.load()["modeles"]), len(uncertain)
            )
        )
    return 1 if missing else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(principal())
