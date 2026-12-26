"""Measure llama.cpp options on this machine, before any of them is kept (each is kept only if measured): V2 E-5, and 2.1.

    python tools/llamacpp_measure.py --server PATH/llama-server --model MODEL.gguf [--draft SMALL.gguf] [--moe N]

Each option is played against the same server and model with the same fixed prompts (temperature 0), and compared with
the plain run: speculative decoding (`--model-draft`), the KV cache in q8_0 (`-ctk/-ctv q8_0`, already used by Lutin
1.x when flash attention works), mixture-of-experts offload (`--n-cpu-moe`, already in 1.x) and slot save and restore
(`--slot-save-path`, `POST /slots/0?action=save|restore`). It prints a verdict per option against the thresholds below
and writes the measures as JSON with `--out`. An option it cannot play (no draft model, a model that is not a mixture
of experts) is « non mesuré ». It starts llama-server on 127.0.0.1 only and changes nothing in Lutin's settings.

2.1 adds two measures. `prefix`: a conversation of two turns with a side request between them (what Lutin sends for a
title or the progress sheet), on a server with two slots, read with `timings.cache_n` (the tokens taken from the cache):
once as Lutin sends today (no slot named) and once with the conversation pinned to slot 0 and the side request to slot
1 (`id_slot`). `ngram`: speculative decoding without a draft model (`--spec-type`, the values this llama-server lists in
its `--help` that contain « ngram »), on prompts that repeat what they read.

Thresholds (V2 E-5, written before the first measure):
- draft model: median generation speed at least 1.2 times the plain run, and the same text (it is lossless at
  temperature 0);
- KV cache q8_0: generation speed at least 0.9 times the plain run (it saves memory, it may cost a little speed);
- MoE offload: starts where the plain run does not, or is at least as fast;
- slot restore: the prompt of a long conversation read again in at most half the time of a cold read;
- slot pinning (2.1): kept when the second turn takes from the cache at least PIN_MIN_GAIN of its first turn's prompt
  more than without pinning (below, llama-server already keeps the prefix by itself and pinning adds nothing);
- n-gram speculation (2.1): median generation speed at least NGRAM_MIN_SPEEDUP times the plain run, and the same text,
  on the prompts that repeat; and on the ordinary prompts, at least NGRAM_ORDINARY_MIN times the plain run with the
  same text (Lutin turns it on for every answer: the answers that copy nothing must not pay for the others).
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
# About 5 000 tokens where a tokenizer cuts every digit apart: it fits in the default context (8192); 400 lines did not
# (llama-server answered 400 on a real machine, 2.1.0rc4).
LONG_PROMPT = "Summarise this log in one line.\n" + "\n".join(
    f"2026-12-05 10:{i // 60:02d}:{i % 60:02d} INFO worker {i % 7} processed item {i} in {i % 13} ms"
    for i in range(150)
)
DRAFT_MIN_SPEEDUP, Q8_MIN_RATIO, SLOT_MAX_RATIO = 1.2, 0.9, 0.5
PIN_MIN_GAIN, NGRAM_MIN_SPEEDUP = 0.3, 1.15
NGRAM_ORDINARY_MIN = 0.95  # written before the measure on ordinary prompts (2026-12-09)
# A conversation whose start stays (a long system message), and a side request that shares nothing with it.
SYSTEM = "You are a careful assistant for a software project.\n" + "\n".join(
    f"Rule {i}: keep function {i} short, typed and tested; never change its public name." for i in range(150)
)
SIDE = "Give a title of 3 to 6 words to: " + "a talk about gardening tomatoes in pots " * 20
# Prompts that repeat what they read: where a draft from the prompt itself (n-grams) can guess the next tokens.
REPEAT_PROMPTS = [
    "Copy this function exactly, only renaming `total` to `amount`:\n"
    + "\n".join(f"def step_{i}(total):\n    return total + {i}\n" for i in range(12)),
    "Repeat this list in the same order, adding a full stop at the end of each line:\n"
    + "\n".join(f"- item number {i} is ready" for i in range(30)),
]
SLOT_FILE = "lutin-measure.bin"


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Refused(Exception):
    """llama-server refused a request, or did not answer it: the option is « non mesuré », with its message."""


def _post(port, path, body, timeout=600):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        said = error.read().decode("utf-8", "replace")
        try:
            said = json.loads(said)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            pass
        raise Refused(f"HTTP {error.code} on {path}: {str(said)[:300]}") from None
    except (urllib.error.URLError, OSError, ValueError) as error:  # no answer, cut, or not JSON
        raise Refused(f"no usable answer on {path}: {error}") from None


def _with_context(args, ctx):
    """`args` with `-c ctx` in place of the context they had."""
    out = list(args)
    out[out.index("-c") + 1] = str(ctx)
    return out


# Why the last server did not start: the end of its log (a model that does not fit, a file that is not a model...).
LAST_FAILURE = {"log": ""}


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
            # as Lutin starts it: from its own folder, next to its libraries
            cwd=str(Path(self.exe[0]).parent) if len(self.exe) == 1 else None,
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
        if not self.started:
            if self.proc.poll() is None:
                self.proc.terminate()  # alive but never ready: its log is read once it has stopped writing
                try:
                    self.proc.wait(15)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            self.log.seek(0)
            lines = [line.strip() for line in self.log.read().decode("utf-8", "replace").splitlines() if line.strip()]
            LAST_FAILURE["log"] = " | ".join(lines[-3:])[-400:] or "no output (exit code %s)" % self.proc.poll()
        return self

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()

    def ask(self, prompt, max_tokens=256, slot=None, messages=None):
        body = {
            "messages": messages or [{"role": "user", "content": prompt}],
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
            "prompt_n": int(timings.get("prompt_n") or 0),
            "cache_n": int(timings.get("cache_n") or 0),
        }


def run(exe, args, prompts=PROMPTS):
    """The prompts on a server started with `args`: None when it does not start."""
    with Server(exe, args) as server:
        if not server.started:
            return None
        answers = [server.ask(p) for p in prompts]
    return {"speed": statistics.median(a["speed"] for a in answers), "texts": [a["text"] for a in answers]}


def prefix_run(server, pinned):
    """A turn, a side request, the next turn: (tokens of the first turn's prompt, tokens the next turn took from the
    cache)."""
    first = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "Which rule is about names?"}]
    one = server.ask("", max_tokens=32, slot=0 if pinned else None, messages=first)
    server.ask(SIDE, max_tokens=16, slot=1 if pinned else None)
    second = [*first, {"role": "assistant", "content": one["text"]}, {"role": "user", "content": "And rule 7?"}]
    two = server.ask("", max_tokens=32, slot=0 if pinned else None, messages=second)
    return one["prompt_n"] + one["cache_n"], two["cache_n"]


def prefix_measure(exe, base):
    """{verdict, ...} for pinning the conversation to a slot, against what llama-server does by itself."""
    measured = {}
    ctx = int(base[base.index("-c") + 1])
    for pinned in (False, True):
        # two slots share the context: each gets the whole of `ctx`
        with Server(exe, [*_with_context(base, 2 * ctx), "--parallel", "2"]) as server:
            if not server.started:
                return {"verdict": NOT_MEASURED, "detail": "did not start with --parallel 2"}
            measured[pinned] = prefix_run(server, pinned)
    total = measured[False][0] or measured[True][0]
    if not total:
        return {"verdict": NOT_MEASURED, "detail": "the server gave no prompt_n/cache_n timings"}
    unpinned, pinned = measured[False][1] / total, measured[True][1] / total
    verdict = "keep" if pinned - unpinned >= PIN_MIN_GAIN else "drop"
    return {"verdict": verdict, "reused_unpinned": round(unpinned, 2), "reused_pinned": round(pinned, 2)}


def spec_types(exe):
    """The values of `--spec-type` this llama-server lists in its help that contain « ngram » ([] when none)."""
    try:
        text = subprocess.run([*exe, "--help"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    for line in text.splitlines():
        if "--spec-type" in line:
            return [
                word.strip("[]{}(),|'\"")
                for word in line.replace("|", " ").replace(",", " ").split()
                if "ngram" in word
            ]
    return []


def ngram_measure(exe, base, ordinary=None):
    """{verdict, ...} for the best n-gram speculation this llama-server knows, on the prompts that repeat, then checked
    on the ordinary prompts against `ordinary` (the plain run of PROMPTS)."""
    types = [kind for kind in spec_types(exe) if kind]
    if not types:
        return {"verdict": NOT_MEASURED, "detail": "this llama-server lists no ngram value for --spec-type"}
    plain = run(exe, base, REPEAT_PROMPTS)
    if not plain or not plain["speed"]:
        return {"verdict": NOT_MEASURED, "detail": "plain run failed"}
    best = None
    for kind in types:
        tried = run(exe, [*base, "--spec-type", kind], REPEAT_PROMPTS)
        if tried:
            ratio = tried["speed"] / plain["speed"]
            if best is None or ratio > best["speedup"]:
                best = {"type": kind, "speedup": round(ratio, 2), "same_text": tried["texts"] == plain["texts"]}
    if best is None:
        return {"verdict": "drop", "detail": "did not start with --spec-type " + "/".join(types)}
    keep = best["speedup"] >= NGRAM_MIN_SPEEDUP and best["same_text"]
    if ordinary and ordinary["speed"]:
        usual = run(exe, [*base, "--spec-type", best["type"]])
        best["ordinary_ratio"] = round(usual["speed"] / ordinary["speed"], 2) if usual else 0
        best["ordinary_same_text"] = bool(usual) and usual["texts"] == ordinary["texts"]
        keep = keep and best["ordinary_ratio"] >= NGRAM_ORDINARY_MIN and best["ordinary_same_text"]
    else:
        keep, best["detail"] = False, "not checked on the ordinary prompts"
    return dict(best, verdict="keep" if keep else "drop")


def slot_measure(exe, base):
    """Cold read of a long prompt, then the same prompt after a restart and a slot restore: (cold ms, restored ms)."""
    with tempfile.TemporaryDirectory(prefix="lutin-slots-", ignore_cleanup_errors=True) as folder:
        args = [*base, "--slot-save-path", folder + "/"]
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


def _option(out, name, compute):
    """out[name] = compute(), or « non mesuré » with llama-server's message when it refused a request: one refusal never
    stops the other measures."""
    try:
        out[name] = compute()
    except Refused as error:
        out[name] = {"verdict": NOT_MEASURED, "detail": "llama-server refused a request: %s" % error}


def measure(exe, model, draft=None, moe=0, ctx=8192):
    """Every option against the plain run: {option: {verdict, ...}}."""
    base = ["-m", str(model), "-c", str(ctx), "-ngl", "99"]
    out = {}
    LAST_FAILURE["log"] = ""
    try:
        plain = run(exe, base)
    except Refused as error:
        plain, LAST_FAILURE["log"] = None, str(error)
    out["plain"] = {"verdict": "reference" if plain else "did not start", "speed": plain and plain["speed"]}
    if not plain:
        out["plain"]["detail"] = LAST_FAILURE["log"]
    _option(out, "draft", lambda: _draft(exe, base, draft, plain))
    _option(out, "kv_q8", lambda: _kv_q8(exe, base, plain))
    _option(out, "moe", lambda: _moe(exe, base, moe, plain))
    _option(out, "slot", lambda: _slot(exe, base, plain))
    _option(
        out,
        "prefix",
        lambda: prefix_measure(exe, base) if plain else {"verdict": NOT_MEASURED, "detail": "plain run failed"},
    )
    _option(
        out,
        "ngram",
        lambda: ngram_measure(exe, base, plain) if plain else {"verdict": NOT_MEASURED, "detail": "plain run failed"},
    )
    return out


def _draft(exe, base, draft, plain):
    out = {}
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
    return out["draft"]


def _kv_q8(exe, base, plain):
    if not plain:
        return {"verdict": NOT_MEASURED, "detail": "plain run failed"}
    q8 = run(exe, [*base, "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0"])
    ratio = q8["speed"] / plain["speed"] if q8 and plain["speed"] else 0
    return {"verdict": "keep" if ratio >= Q8_MIN_RATIO else "drop", "ratio": round(ratio, 2)}


def _moe(exe, base, moe, plain):
    if not moe:
        return {"verdict": NOT_MEASURED, "detail": "no --moe given (not a mixture-of-experts model)"}
    offload = run(exe, [*base, "--n-cpu-moe", str(int(moe))])
    if offload and (not plain or offload["speed"] >= plain["speed"]):
        return {"verdict": "keep", "speed": offload["speed"], "plain_started": bool(plain)}
    return {"verdict": "drop", "speed": offload and offload["speed"], "plain_started": bool(plain)}


def _slot(exe, base, plain):
    slots = slot_measure(exe, base) if plain else None
    if slots and slots[0]:
        ratio = slots[1] / slots[0]
        return {"verdict": "keep" if ratio <= SLOT_MAX_RATIO else "drop", "cold_ms": slots[0], "restored_ms": slots[1]}
    return {"verdict": NOT_MEASURED, "detail": "the server did not start or gave no timing"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server", required=True, help="path of llama-server")
    parser.add_argument("--model", required=True)
    parser.add_argument("--draft")
    parser.add_argument("--moe", type=int, default=0, help="layers whose experts stay on the processor")
    parser.add_argument("--ctx", type=int, default=8192)
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    for name in ("server", "model", "draft"):
        if getattr(args, name) and not Path(getattr(args, name)).is_file():
            parser.error(f"--{name} {getattr(args, name)} is not a file")
        if getattr(args, name):
            setattr(args, name, str(Path(getattr(args, name)).resolve()))  # the server starts from its own folder
    results = measure([args.server], args.model, args.draft, args.moe, args.ctx)
    for option, result in results.items():
        detail = ", ".join(f"{k} {v}" for k, v in result.items() if k != "verdict")
        print(f"{option:<7} {result['verdict']:<14} {detail}")
    if args.out:
        Path(args.out).write_bytes(json.dumps(results, indent=1).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
