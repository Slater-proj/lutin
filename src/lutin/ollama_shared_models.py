"""The models already downloaded by Ollama, usable as they are by another engine (llama.cpp).

Ollama stores a model in two places: a small "manifest" file (`manifests/registry.ollama.ai/library/qwen3/8b`) that
lists the pieces, and the pieces themselves in `blobs/sha256-...`. The "model" piece IS a GGUF file (llama.cpp's
format), without an extension. So no copy is made: llama.cpp reads the same bytes, under the same names (`qwen3:8b`,
`huihui_ai/qwen3-abliterated:4b`). Ollama's "unfiltered" models are therefore available under llama.cpp too, without
downloading anything again.

Nothing is ever written or deleted here: read-only. Ollama's chat template and system text (other pieces) are not
taken over: llama.cpp uses those the GGUF file contains.
"""

import json
import re
from pathlib import Path

OFFICIAL_HOST = "registry.ollama.ai"
MODEL_TYPE = "application/vnd.ollama.image.model"
PROJECTOR_TYPE = "application/vnd.ollama.image.projector"
RE_DIGEST = re.compile(r"^sha256[:-]([0-9a-f]{64})$")
RE_PART = re.compile(r"^[A-Za-z0-9][\w.-]*$")


def _blob(folder, digest):
    match = RE_DIGEST.match(str(digest or ""))
    if not match:
        return None
    path = Path(folder) / "blobs" / ("sha256-" + match.group(1))
    return path if path.is_file() else None


def read_shared(dossier_ollama):
    """{name: {fichier, taille, projecteur}} for each model of the Ollama installation in `dossier_ollama`.

    `dossier_ollama` is its "models" folder. Empty if the folder does not exist or is not readable. Models hosted
    elsewhere than on Ollama's official registry are ignored. An unreadable manifest, or one whose file is missing, is
    ignored silently.
    """
    result = {}
    if not dossier_ollama:
        return result
    base = Path(dossier_ollama) / "manifests" / OFFICIAL_HOST
    try:
        manifest_files = [path for path in base.rglob("*") if path.is_file()]
    except OSError:
        return result
    for manifest_file in manifest_files:
        parts = manifest_file.relative_to(base).parts
        if len(parts) < 3 or not all(RE_PART.match(part) for part in parts):
            continue
        namespace, name, tag = parts[0], "/".join(parts[1:-1]), parts[-1]
        ident = "{}:{}".format(name if namespace == "library" else f"{namespace}/{name}", tag)
        if namespace == "library" and len(parts) > 3:
            continue
        try:
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        layers = manifest.get("layers") if isinstance(manifest, dict) else None
        model = projector = None
        files = 0
        for layer in layers or []:
            if not isinstance(layer, dict):
                continue
            if layer.get("mediaType") == MODEL_TYPE:
                model = _blob(dossier_ollama, layer.get("digest"))
                files += 1
            elif layer.get("mediaType") == PROJECTOR_TYPE:
                projector = _blob(dossier_ollama, layer.get("digest"))
        if model is None or files > 1:
            continue  # in several files: they lost the names by which llama.cpp finds one from the other
        try:
            size = model.stat().st_size
        except OSError:
            continue
        result[ident] = {"fichier": model, "taille": size, "projecteur": projector}
    return result
