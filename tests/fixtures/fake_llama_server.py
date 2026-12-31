"""A fake llama-server for the tests: same arguments (-m, --port, -c); serves /health, /v1/models and /v1/chat/completions
(all at once or as a stream, with a tool call when tools are given).

For tools/llamacpp_measure.py (V2 E-5): a whole answer carries `timings` whose speed depends on the options (`-md` 2.5
times, `-ctk` 0.95 times, `--n-cpu-moe` 0.8 times the plain 10 tokens/s; `LUTIN_FAUX_DRAFT_SPEED` sets the draft's,
`LUTIN_FAUX_DRAFT_TEXT` makes the draft run answer another text),
`--slot-save-path` enables POST /slots/0?action=save|restore, and a prompt read after a restore costs a tenth.
`LUTIN_FAUX_SLOTS` logs every slot request; `LUTIN_FAUX_SLOT_FAIL` answers them with an error.
`LUTIN_FAUX_MOE_ONLY` makes the server exit unless `--n-cpu-moe` is given (a model too big for the card).
`LUTIN_FAUX_CTX_CHECK` refuses (400, as llama-server) a request longer than a slot's share of `-c` (`--parallel`
slots), counting 2 characters a token (logs and numbers cut into short tokens).
2.1: a whole answer also carries `prompt_n` and `cache_n`: each slot keeps the last prompt it read (one character, one
token), a request goes to the slot it names (`id_slot`) or else to slot 0, as if a side request took the slot of the
conversation; `--help` lists `--spec-type` (`LUTIN_FAUX_SPEC_HELP` replaces the line, empty for an older build), and
`--spec-type ngram-mod` writes 1.6 times faster, `ngram-simple` 1.1 times; `LUTIN_FAUX_SPEC_ORDINARY` multiplies that
speed on a prompt that does not ask to copy or repeat (where nothing in the prompt can be guessed from).
3.0: `--spec-draft-model` counts as `-md`; `--lora` enables POST /lora-adapters, whose body `LUTIN_FAUX_LORA` logs;
`LUTIN_FAUX_SANS_LORA` makes the server exit as llama-server does on an adapter made for another model.
For lutin.llamacpp_tuning: `LUTIN_FAUX_MOE_SPEEDS`, a JSON object {"auto" or N: tokens/s}, sets the speed of a run
without `--n-cpu-moe` ("auto") or with `--n-cpu-moe N`; 0 makes that run exit (the model does not fit on the card).
A whole answer then also carries `predicted_ms`."""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

args = sys.argv[1:]
if "--help" in args:
    print("usage: llama-server [options]")
    print(
        os.environ.get(
            "LUTIN_FAUX_SPEC_HELP", "--spec-type [none|ngram-cache|ngram-simple|ngram-mod]  speculative decoding"
        )
    )
    sys.exit(0)
port = int(args[args.index("--port") + 1])

if os.environ.get("LUTIN_FAUX_ARGS"):
    with open(os.environ["LUTIN_FAUX_ARGS"], "a", encoding="utf-8") as args_log:
        args_log.write(json.dumps(args) + chr(10))
if os.environ.get("LUTIN_FAUX_SANS_FA") and "-ctk" in args:
    print("flash_attn requested but not supported by this model")
    sys.exit(1)  # a model or a card that refuses flash attention
if os.environ.get("LUTIN_FAUX_SANS_SPEC") and "--spec-type" in args:
    print("error: invalid argument: --spec-type")
    sys.exit(1)  # a build that refuses the n-gram speculation
if os.environ.get("LUTIN_FAUX_MOE_ONLY") and "--n-cpu-moe" not in args:
    print("cudaMalloc failed: out of memory")
    sys.exit(1)
if os.environ.get("LUTIN_FAUX_SANS_LORA") and "--lora" in args:
    print("common_init_from_params: failed to apply lora adapter 'x.gguf'")
    sys.exit(1)
SPEED = 10.0
DRAFTED = "-md" in args or "--spec-draft-model" in args
if DRAFTED:
    SPEED *= float(os.environ.get("LUTIN_FAUX_DRAFT_SPEED") or 2.5)
if "-ctk" in args:
    SPEED *= 0.95
if "--n-cpu-moe" in args:
    SPEED *= 0.8
if os.environ.get("LUTIN_FAUX_MOE_SPEEDS"):
    _speeds = json.loads(os.environ["LUTIN_FAUX_MOE_SPEEDS"])
    SPEED = float(_speeds.get(args[args.index("--n-cpu-moe") + 1] if "--n-cpu-moe" in args else "auto", 10.0))
    if SPEED <= 0:
        print("cudaMalloc failed: out of memory")
        sys.exit(1)
if "--spec-type" in args:
    SPEED *= {"ngram-mod": 1.6, "ngram-simple": 1.1}.get(args[args.index("--spec-type") + 1], 1.0)
CACHED = {}  # slot: the last prompt it read
SLOTS = args[args.index("--slot-save-path") + 1] if "--slot-save-path" in args else ""
RESTORED = []
ROUTEUR = "--models-preset" in args
if ROUTEUR:
    with open(args[args.index("--models-preset") + 1], encoding="utf-8") as preset:
        NAMES = [line.strip()[1:-1] for line in preset if line.strip().startswith("[") and line.strip() != "[*]"]
    model = "?"
else:
    model = args[args.index("-m") + 1].replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
ctx = args[args.index("-c") + 1] if "-c" in args else "?"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, o):
        d = json.dumps(o).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def do_GET(self):
        if self.path.endswith("/health"):
            return self._json({"status": "ok"})
        self._json({"data": [{"id": n} for n in NAMES] if ROUTEUR else [{"id": model}]})
        return None

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        if os.environ.get("LUTIN_FAUX_BODIES"):
            # every request body, one JSON line each, for the tests that look at what Lutin sent
            with open(os.environ["LUTIN_FAUX_BODIES"], "a", encoding="utf-8") as bodies_log:
                bodies_log.write(json.dumps(body) + chr(10))
        if self.path == "/lora-adapters":
            if os.environ.get("LUTIN_FAUX_LORA"):
                with open(os.environ["LUTIN_FAUX_LORA"], "a", encoding="utf-8") as lora_log:
                    lora_log.write(json.dumps(body) + chr(10))
            return self._json({"success": True})
        global model
        if ROUTEUR:
            if body.get("model") not in NAMES:
                d = json.dumps({"error": {"message": "model not found"}}).encode()
                self.send_response(404)
                self.send_header("Content-Length", str(len(d)))
                self.end_headers()
                self.wfile.write(d)
                return None
            model = body["model"]
        if self.path.startswith("/slots/0?action="):
            if os.environ.get("LUTIN_FAUX_SLOTS"):
                # every slot request, one JSON line each: the action, the file, whether the server key came with it
                with open(os.environ["LUTIN_FAUX_SLOTS"], "a", encoding="utf-8") as slots_log:
                    line = {
                        "action": self.path.rsplit("=", 1)[1],
                        "filename": body.get("filename"),
                        "key": str(self.headers.get("Authorization") or "").startswith("Bearer "),
                    }
                    slots_log.write(json.dumps(line) + chr(10))
            if os.environ.get("LUTIN_FAUX_SLOT_FAIL"):
                return self._json({"error": {"code": 500, "message": "failed to save slot"}})
            if not SLOTS:
                return self._json({"error": "slot saving is disabled"})
            target = os.path.join(SLOTS, os.path.basename(str(body.get("filename") or "")))
            if self.path.endswith("save"):
                with open(target, "wb") as saved:
                    saved.write(b"slot")
            elif os.path.exists(target):
                RESTORED.append(target)
            return self._json({"id_slot": 0, "filename": os.path.basename(target)})
        if self.path.endswith("/embeddings"):
            inputs = body.get("input") or []
            return self._json(
                {"data": [{"index": i, "embedding": [float(len(t)), 1.0, 0.5]} for i, t in enumerate(inputs)]}
            )
        messages = body.get("messages") or []
        speed = SPEED
        asked = str((messages[-1] if messages else {}).get("content") or "")
        if "--spec-type" in args and not asked.startswith(("Copy", "Repeat")):
            speed *= float(os.environ.get("LUTIN_FAUX_SPEC_ORDINARY") or 1.0)
        if os.environ.get("LUTIN_FAUX_CTX_CHECK") and ctx != "?":
            share = int(ctx) / (int(args[args.index("--parallel") + 1]) if "--parallel" in args else 1)
            if sum(len(str(m.get("content") or "")) for m in messages) / 2 > share:
                refused = {
                    "error": {
                        "code": 400,
                        "message": "the request exceeds the available context size, try increasing it",
                        "type": "exceed_context_size_error",
                    }
                }
                d = json.dumps(refused).encode()
                self.send_response(400)
                self.send_header("Content-Length", str(len(d)))
                self.end_headers()
                self.wfile.write(d)
                return None
        last_role = (messages[-1] if messages else {}).get("role")
        calls_tool = bool(body.get("tools")) and last_role == "user"
        text = "Il est 14 h 32." if last_role == "tool" else "réponse de %s (contexte %s)" % (model, ctx)
        if DRAFTED and os.environ.get("LUTIN_FAUX_DRAFT_TEXT"):
            text = os.environ["LUTIN_FAUX_DRAFT_TEXT"]
        prompt = json.dumps(messages)
        slot = int(body["id_slot"]) if isinstance(body.get("id_slot"), int) else 0
        before = CACHED.get(slot, "")
        common = 0
        while common < min(len(before), len(prompt)) and before[common] == prompt[common]:
            common += 1
        CACHED[slot] = prompt
        if not body.get("stream"):
            return self._json(
                {
                    "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 4},
                    "timings": {
                        "predicted_n": 4,
                        "predicted_per_second": speed,
                        "predicted_ms": 4 / speed * 1000,
                        "prompt_ms": 100.0 if RESTORED else 1000.0,
                        "prompt_n": len(prompt) - common,
                        "cache_n": common,
                    },
                }
            )
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if calls_tool:
            chunks = [
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {"index": 0, "id": "c1", "function": {"name": "heure", "arguments": "{}"}}
                                ]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                }
            ]
        else:
            chunks = [{"choices": [{"delta": {"content": word + " "}}]} for word in text.split()]
        chunks.append(
            {
                "choices": [],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8},
                "timings": {"predicted_n": 8, "predicted_ms": 400.0, "prompt_ms": 50.0, "cache_n": common},
            }
        )
        for chunk in chunks:
            self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        return None


HTTPServer(("127.0.0.1", port), H).serve_forever()
