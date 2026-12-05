"""Measure the four llama.cpp options of V2 E-5 on this machine, before any of them is kept (each is kept only if measured).

    python tools/llamacpp_measure.py --server PATH/llama-server --model MODEL.gguf [--draft SMALL.gguf] [--moe N]

Each option is played against the same server and model with the same fixed prompts (temperature 0), and compared with
the plain run: speculative decoding (`--model-draft`), the KV cache in q8_0 (`-ctk/-ctv q8_0`, already used by Lutin
1.x when flash attention works), mixture-of-experts offload (`--n-cpu-moe`, already in 1.x) and slot save and restore
(`--slot-save-path`, `POST /slots/0?action=save|restore`). It prints a verdict per option against the thresholds below
and writes the measures as JSON with `--out`. An option it cannot play (no draft model, a model that is not a mixture
of experts) is « non mesuré ». It starts llama-server on 127.0.0.1 only and changes nothing in Lutin's settings.

Thresholds (V2 E-5, written before the first measure):
- draft model: median generation speed at least 1.2 times the plain run, and the same text (it is lossless at
  temperature 0);
- KV cache q8_0: generation speed at least 0.9 times the plain run (it saves memory, it may cost a little speed);
- MoE offload: starts where the plain run does not, or is at least as fast;
- slot restore: the prompt of a long conversation read again in at most half the time of a cold read.
"""

import argparse
import json
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

NOT_MEASURED = "non mesuré"
PROMPTS = [
    "Write a Python function that returns the n-th Fibonacci number iteratively, with a docstring.",
    "Write a Python function that checks whether a string is a palindrome, ignoring case and spaces.",
    "Write a Python class for a stack with push, pop and peek, raising IndexError when empty.",
]
LONG_PROMPT = "Summarise this log in one line.\n" + "\n".join(
    f"2026-12-05 10:{i // 60:02d}:{i % 60:02d} INFO worker {i % 7} processed item {i} in {i % 13} ms"
    for i in range(400)
)
DRAFT_MIN_SPEEDUP, Q8_MIN_RATIO, SLOT_MAX_RATIO = 1.2, 0.9, 0.5
SLOT_FILE = "lutin-measure.bin"


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _post(port, path, body, timeout=600):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class Server:
    """llama-server started with `args` on a free local port, stopped on exit. `started` False when it did not answer.
    `exe` is the argument list that starts it (its path, or an interpreter and a script for the tests)."""

    def __init__(self, exe, args, wait=300):
        self.exe, self.args, self.wait, self.port, self.proc, self.started = (
            exe,
            list(args),
            wait,
            free_port(),
            None,
            False,
        )

    def __enter__(self):
        self.log = tempfile.TemporaryFile()
        self.proc = subprocess.Popen(
            [*self.exe, *self.args, "--host", "127.0.0.1", "--port", str(self.port)],
            stdout=self.log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
        deadline = time.time() + self.wait
        while time.time() < deadline and self.proc.poll() is None:
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                    f"http://127.0.0.1:{self.port}/health", timeout=2
                ) as response:
                    if response.status == 200:
                        self.started = True
                        break
            except (urllib.error.URLError, OSError):
                time.sleep(0.2)
        return self

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()

    def ask(self, prompt, max_tokens=256, slot=None):
        body = {
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0,
            "seed": 1,
            "cache_prompt": True,
        }
        if slot is not None:
            body["id_slot"] = slot
        answer = _post(self.port, "/v1/chat/completions", body)
        timings = answer.get("timings") or {}
        text = ((answer.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return {
            "text": text,
            "speed": float(timings.get("predicted_per_second") or 0),
            "prompt_ms": float(timings.get("prompt_ms") or 0),
        }


def run(exe, args):
    """The plain prompts on a server started with `args`: None when it does not start."""
    with Server(exe, args) as server:
        if not server.started:
            return None
        answers = [server.ask(p) for p in PROMPTS]
    return {"speed": statistics.median(a["speed"] for a in answers), "texts": [a["text"] for a in answers]}


def slot_measure(exe, base):
    """Cold read of a long prompt, then the same prompt after a restart and a slot restore: (cold ms, restored ms)."""
    folder = Path(tempfile.mkdtemp(prefix="lutin-slots-"))
    args = [*base, "--slot-save-path", str(folder) + "/"]
    with Server(exe, args) as server:
        if not server.started:
            return None
        cold = server.ask(LONG_PROMPT, max_tokens=16, slot=0)["prompt_ms"]
        _post(server.port, "/slots/0?action=save", {"filename": SLOT_FILE})
    with Server(exe, args) as server:
        if not server.started:
            return None
        _post(server.port, "/slots/0?action=restore", {"filename": SLOT_FILE})
        restored = server.ask(LONG_PROMPT, max_tokens=16, slot=0)["prompt_ms"]
    return cold, restored


def measure(exe, model, draft=None, moe=0, ctx=8192):
    """Every option against the plain run: {option: {verdict, ...}}."""
    base = ["-m", str(model), "-c", str(ctx), "-ngl", "99"]
    out = {}
    plain = run(exe, base)
    out["plain"] = {"verdict": "reference" if plain else "did not start", "speed": plain and plain["speed"]}
    if draft and plain:
        with_draft = run(exe, [*base, "-md", str(draft), "-ngld", "99", "--draft-max", "16", "--draft-min", "1"])
        if with_draft:
            ratio = with_draft["speed"] / plain["speed"] if plain["speed"] else 0
            same = with_draft["texts"] == plain["texts"]
            verdict = "keep" if ratio >= DRAFT_MIN_SPEEDUP and same else "drop"
            out["draft"] = {"verdict": verdict, "speedup": round(ratio, 2), "same_text": same}
        else:
            out["draft"] = {"verdict": "drop", "detail": "did not start with the draft model"}
    else:
        out["draft"] = {"verdict": NOT_MEASURED, "detail": "no draft model given" if not draft else "plain run failed"}
    if plain:
        q8 = run(exe, [*base, "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0"])
        ratio = q8["speed"] / plain["speed"] if q8 and plain["speed"] else 0
        out["kv_q8"] = {"verdict": "keep" if ratio >= Q8_MIN_RATIO else "drop", "ratio": round(ratio, 2)}
    else:
        out["kv_q8"] = {"verdict": NOT_MEASURED, "detail": "plain run failed"}
    if moe:
        offload = run(exe, [*base, "--n-cpu-moe", str(int(moe))])
        if offload and (not plain or offload["speed"] >= plain["speed"]):
            out["moe"] = {"verdict": "keep", "speed": offload["speed"], "plain_started": bool(plain)}
        else:
            out["moe"] = {"verdict": "drop", "speed": offload and offload["speed"], "plain_started": bool(plain)}
    else:
        out["moe"] = {"verdict": NOT_MEASURED, "detail": "no --moe given (not a mixture-of-experts model)"}
    slots = slot_measure(exe, base) if plain else None
    if slots and slots[0]:
        ratio = slots[1] / slots[0]
        out["slot"] = {
            "verdict": "keep" if ratio <= SLOT_MAX_RATIO else "drop",
            "cold_ms": slots[0],
            "restored_ms": slots[1],
        }
    else:
        out["slot"] = {"verdict": NOT_MEASURED, "detail": "the server did not start or gave no timing"}
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server", required=True, help="path of llama-server")
    parser.add_argument("--model", required=True)
    parser.add_argument("--draft")
    parser.add_argument("--moe", type=int, default=0, help="layers whose experts stay on the processor")
    parser.add_argument("--ctx", type=int, default=8192)
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    results = measure([args.server], args.model, args.draft, args.moe, args.ctx)
    for option, result in results.items():
        detail = ", ".join(f"{k} {v}" for k, v in result.items() if k != "verdict")
        print(f"{option:<6} {result['verdict']:<14} {detail}")
    if args.out:
        Path(args.out).write_bytes(json.dumps(results, indent=1).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
