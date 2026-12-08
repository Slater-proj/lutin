"""A worker of the task board in its own process that takes a card and dies (RUNTIME-020).

    python -B tests/fixtures/crash_claim.py <worker name> <ttl seconds> <card id or ->

The environment (LUTIN_DONNEES and the others) is the caller's. The process claims a card, prints `claimed <id> <token>`
and dies at once (exit code 9) without a heartbeat, a result or a failure: the worker that was killed. The claim stays in the
stored record until its expiry.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lutin import task_board  # noqa: E402

NAME, TTL, CARD = sys.argv[1], int(sys.argv[2]), sys.argv[3]
taken = task_board.claim(NAME, None if CARD == "-" else CARD, ttl=TTL)
print("claimed", taken["id"], taken["token"], flush=True)
os._exit(9)
