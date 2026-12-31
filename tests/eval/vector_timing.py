"""How long the meaning search takes over many passages in the store (V2 P-7 acceptance): run by hand, not in the suite.

    python -B tests/eval/vector_timing.py [passages] [dimensions]

Writes `passages` random vectors (768 dimensions by default, nomic-embed-text's size) under one source in a temporary
data folder, then times what a search does once they are all computed: `vector_store.load` (read and decode every row)
and `embeddings.similarities` (one cosine per passage; the question's vector comes from a fake engine, nothing else is
computed). Nothing of the person's data is read or written.
"""

import random
import shutil
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "src"))


def main(count=50_000, size=768):
    from lutin import core, embeddings, store, vector_store

    folder = Path(tempfile.mkdtemp(prefix="lutin-vector-timing-"))
    try:
        with mock.patch.object(core, "DATA", folder):
            store.close()
            store.connection()  # a new database: every migration, M-5 included
            rng = random.Random(7)
            pieces = [{"texte": f"passage {i}"} for i in range(count)]
            cache = {
                embeddings._key(p["texte"]): embeddings._normalize([rng.random() - 0.5 for _ in range(size)])
                for p in pieces
            }
            start = time.perf_counter()
            vector_store.save("conversation:timing", "timing", cache, set(cache))
            written = time.perf_counter() - start
            start = time.perf_counter()
            loaded = vector_store.load("conversation:timing", "timing")
            read = time.perf_counter() - start
            question = embeddings._normalize([rng.random() - 0.5 for _ in range(size)])
            with (
                mock.patch.object(embeddings, "active", lambda: True),
                mock.patch.object(embeddings, "model_name", lambda: "timing"),
                mock.patch.object(
                    embeddings, "vectors", lambda texts, model=None, timeout=60, project="": [question] * len(texts)
                ),
            ):
                start = time.perf_counter()
                sims = embeddings.similarities("timing", pieces, "question")
                search = time.perf_counter() - start
            store.close()
        print(
            f"{len(loaded)} passages x {size} dimensions: written in {written:.2f} s, read in {read:.2f} s, one search (read + cosines) in {search:.2f} s"
        )
        assert len(sims) == count
        return {
            "passages": len(loaded),
            "vector_write_s": round(written, 3),
            "vector_read_s": round(read, 3),
            "vector_search_s": round(search, 3),
        }
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main(*(int(a) for a in sys.argv[1:3]))  # the figures are printed; nightly.py reads the returned ones
