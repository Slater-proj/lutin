"""An ephemeral merge in its own process that dies in the middle (ADR 0028 gap G-2).

    python -B tests/fixtures/crash_merge.py <workspace id> <files to place before dying>

The environment (LUTIN_DONNEES and the others) is the caller's. The process places `n` files, then dies with exit code 9
right after the next file was written under its temporary name and before it was put in place: the worst moment of a merge.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lutin import ephemeral  # noqa: E402

IDENT, LIMIT = sys.argv[1], int(sys.argv[2])
placed = []
real_replace = os.replace


def replace(source, target, *args, **kwargs):
    if not str(source).endswith(ephemeral.TMP_SUFFIX):  # the meta, the journal, a snapshot: not a merged file
        return real_replace(source, target, *args, **kwargs)
    if len(placed) >= LIMIT:
        os._exit(9)
    placed.append(str(target))
    return real_replace(source, target, *args, **kwargs)


os.replace = replace
ephemeral.merge(IDENT)
