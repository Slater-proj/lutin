"""The figures of a catalogue entry, read in the files its repository publishes.

    python tools/catalogue_facts.py unsloth/Qwen4-35B-A3B-GGUF [more repositories]

For each repository of Hugging Face: the layers, the length and the memory of a conversation, and the precisions worth a
line in `modeles.json` (`precisions`): the file to take, its size, what is read for every token (`coeur_go`) and the
table that can stay on the disk (`table_go`). Only the headers of the files are downloaded (a few megabytes each).
Paste the result in the entry, with the version and the date of the catalogue changed.
"""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lutin import fit_assistant, gguf_model  # noqa: E402
from lutin.llamacpp_engine import LlamaCppEngine  # noqa: E402

# One precision per step of quality, the best made first: the list of a card stays short.
STEPS = (
    ("Q2", ("UD-IQ2_M", "UD-Q2_K_XL", "UD-IQ2_XXS", "Q2_K")),
    ("Q3", ("UD-Q3_K_XL", "UD-IQ3_XXS", "Q3_K_M")),
    ("IQ4", ("UD-IQ4_XS",)),
    ("Q4", ("UD-Q4_K_XL", "UD-Q4_K_M", "Q4_K_M")),
    ("Q5", ("UD-Q5_K_XL", "UD-Q5_K_M", "Q5_K_M")),
    ("Q6", ("UD-Q6_K_XL", "UD-Q6_K", "Q6_K")),
    ("Q8", ("Q8_0", "UD-Q8_K_XL")),
)


def chosen(files):
    """[(precision, file)] of `files` (the answer of `repo_files`), one per step."""
    names = {}
    for item in files:
        found = re.search(r"((?:UD-)?I?Q\d[A-Z0-9_]*)(?:-\d{5}-of-\d{5})?\.gguf$", item["fichier"], re.IGNORECASE)
        if found:
            names.setdefault(found.group(1), item)
    picked = []
    for _step, wanted in STEPS:
        name = next((name for name in wanted if name in names), None)
        if name:
            picked.append((name, names[name]))
    return picked


def facts(repo):
    """The part of an entry that comes from the files of `repo`."""
    engine = LlamaCppEngine()
    picked = chosen(engine.repo_files(repo))
    with ThreadPoolExecutor(4) as pool:
        read = list(pool.map(lambda one: fit_assistant.of_remote(engine, repo, one[1]["fichier"]), picked))
    if not picked or not all(read):
        raise SystemExit(f"{repo}: a header could not be read")
    gb = fit_assistant.GB
    return {
        "depot": repo,
        "couches": read[0]["layers"],
        "ctx_max": read[0]["context"],
        "kv_mo_1k": round((gguf_model.cache_bytes(read[0], 1000) or 0) / (1 << 20), 1),
        "experts": [read[0]["experts"], read[0]["experts_used"]],
        "precisions": [
            {
                "nom": name,
                "fichier": item["fichier"],
                "go": round(item["taille"] / gb, 1),
                "coeur_go": round((one["bytes"]["dense"] + one["bytes"]["draft"]) / gb, 1),
                "table_go": round(one["bytes"]["lazy"] / gb, 1),
            }
            for (name, item), one in zip(picked, read, strict=True)
        ],
    }


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as repositories:
        for found in repositories.map(facts, sys.argv[1:]):
            print(json.dumps(found, ensure_ascii=False))
