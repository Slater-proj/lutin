"""The LM Studio models: where to find them, how to judge them for this machine.

LM Studio reads GGUF files. Its official community (lmstudio-community) publishes some on Hugging Face, one repository
per model and one file per quantization ("Q4_K_M": small and fast, "Q8_0": more faithful, bigger). Same mechanism as
for ExLlamaV3 (see exllamav3_catalog.py): search through Hugging Face's public API, exact size of each file, estimate
from the name. Nothing is downloaded here: `lms get <repository>@<quantization>` does it, on click.
"""

import re
import urllib.parse

from . import exllamav3_catalog as base
from . import gguf_parts
from . import updates
from .i18n import t as _t

OFFICIAL_AUTHOR = "lmstudio-community"
ESTIMATED_BPW = 4.85  # Q4_K_M, the most common quantization
RE_QUANT = re.compile(r"[-_.]((?:IQ|Q)\d\w*?|BF16|F16|F32|MXFP4)(?:-\d{5}-of-\d{5})?\.gguf$", re.I)


def search(q="", tri="recent", communaute=False, page=1, http=updates.http_get):
    """Search the GGUF repositories (the official community's, or all of them when `communaute`)."""
    return base.search(q, tri, communaute, page, http, auteur=OFFICIAL_AUTHOR, etiquette="gguf", bpw=ESTIMATED_BPW)


def quantizations(depot, http=updates.http_get):
    """The GGUF files of a repository grouped by quantization, from the lightest to the heaviest.

    Returns [{revision (the quantization), go, fichiers, premier (its first file)}]. The parts of a model (image projector, importance matrix, multi-token prediction head) are not models.
    """
    if not base.RE_REPO.match(str(depot)):
        raise ValueError(_t("Nom de dépôt invalide : écris « propriétaire/modèle » (Hugging Face)."))
    files = base._json(base.API + "/" + urllib.parse.quote(depot, safe="/") + "/tree/main", http)
    groups = {}
    for entry in files if isinstance(files, list) else []:
        name = str(entry.get("path", ""))
        if entry.get("type") != "file" or not name.lower().endswith(".gguf") or not gguf_parts.is_model_file(name):
            # Neither the image projectors, nor the importance matrix of the i1 repositories, nor the head of
            # multi-token prediction: they are not models (gguf_parts).
            continue
        match = RE_QUANT.search(name)
        quant = match.group(1).upper() if match else name[:-5]
        group = groups.setdefault(quant, {"revision": quant, "fichiers": 0, "octets": 0, "premier": name})
        group["fichiers"] += 1
        group["octets"] += int(entry.get("size") or 0)
    result = [
        {
            "revision": group["revision"],
            "go": round(group["octets"] / 1e9, 1) or None,
            "fichiers": group["fichiers"],
            "premier": group["premier"],
        }
        for group in groups.values()
    ]
    return sorted(result, key=lambda item: (item["go"] is None, item["go"] or 0))
