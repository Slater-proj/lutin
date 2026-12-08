"""A local MCP server (stdio) for ACE-Step 1.5, the music service (ADR 0034, trial path of V2 E-1).

Run it with `python -I acestep.py`: it imports nothing but the standard library, so it works in any MCP client. It
talks to ACE-Step's REST API on this machine only (127.0.0.1, the port of `ACESTEP_PORT`, 8001 by default): POST
/release_task queues a piece and gives a `task_id`, POST /query_result says its state (0 running, 1 done, 2 failed),
GET /v1/audio?path=... gives the file. Every answer is wrapped in `{data, code, error}`.

Two tools: `health` (read-only) and `compose`, which writes the audio file into `ACESTEP_OUTPUT_DIR` under the plain
file name it is given and answers with its path. The caller asks for approval before `compose`; this server does not.
Rules kept from the add-on: no address but 127.0.0.1; a file only from the `/v1/audio?path=` path ACE-Step gave; the
API key (`ACESTEP_API_KEY`) never appears in a message. A failure is a tool error whose `structuredContent` holds a
`code` and its `args`, so that a client can say it in its own words (Lutin says it as its add-on does).
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

NAME, VERSION, PROTOCOL = "lutin-acestep", "1", "2025-03-26"
FORMATS = ("mp3", "wav", "flac")
MIN_DURATION, MAX_DURATION = 10, 600
MAX_TEXT = 4000
OUTPUT_MAX_BYTES = 200_000_000
INSTRUMENTAL = "[Instrumental]"
AUDIO_PATH = "/v1/audio?path="
FILE_NAME = re.compile(r"^[\w.-]{1,120}\.(mp3|wav|flac)$")
TOOLS = [
    {
        "name": "health",
        "description": "Says whether ACE-Step answers on this machine, and its version.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "compose",
        "description": "Composes a piece with ACE-Step and writes it into the output folder. Without lyrics it is instrumental.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "style: genre, instruments, mood"},
                "lyrics": {"type": "string"},
                "duration": {"type": "integer", "minimum": MIN_DURATION, "maximum": MAX_DURATION},
                "format": {"type": "string", "enum": list(FORMATS)},
                "language": {"type": "string"},
                "file_name": {"type": "string", "description": "plain name of the file to write, with its extension"},
            },
            "required": ["prompt", "file_name"],
        },
        "annotations": {"readOnlyHint": False},
    },
]


class Failure(Exception):
    """A failure told to the caller as the tool's error: an English text, a code and the code's arguments."""

    def __init__(self, text, code="bad_request", *args):
        super().__init__(text)
        self.code, self.args_ = code, [str(a)[:300] for a in args]


def _setting(name, default=""):
    return str(os.environ.get(name) or default).strip()


def _port():
    try:
        port = int(_setting("ACESTEP_PORT", "8001"))
    except ValueError:
        port = 0
    if not 1 <= port <= 65535:
        raise Failure("ACESTEP_PORT is not a port (a number from 1 to 65535).", "bad_port")
    return port


def _mask(text):
    key = _setting("ACESTEP_API_KEY")
    return text.replace(key, "***") if key else text


def _summary(body):
    """The message of an ACE-Step error: {"error"}, {"detail"} or {"message"}, else the start of the text."""
    try:
        data = json.loads(body)
    except ValueError:
        return body.strip()[:300]
    if isinstance(data, dict):
        for key in ("error", "detail", "message"):
            if data.get(key):
                return str(data[key])[:300]
    return body.strip()[:300]


def _open(method, path, body=None, timeout=60):
    """An HTTP response from ACE-Step on 127.0.0.1. Failure on a refusal or when nothing answers."""
    headers = {"User-Agent": NAME, "Accept": "*/*"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if _setting("ACESTEP_API_KEY"):
        headers["Authorization"] = "Bearer " + _setting("ACESTEP_API_KEY")
    request = urllib.request.Request(f"http://127.0.0.1:{_port()}{path}", data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # this machine only, never a proxy
    try:
        return opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        text = error.read(3000).decode("utf-8", "replace")
        error.close()
        if error.code == 401:
            raise Failure("ACE-Step asks for an API key (ACESTEP_API_KEY).", "needs_key") from None
        summary = _mask(_summary(text))
        raise Failure(f"ACE-Step refused (HTTP {error.code}): {summary}", "http_refused", error.code, summary) from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        reason = _mask(str(error))
        raise Failure(
            f"ACE-Step does not answer on port {_port()} ({reason}).", "unreachable", _port(), reason
        ) from None


def _data(method, path, body=None, timeout=60):
    """The `data` of a wrapped answer. Failure when `code` is not 200 or `error` is set."""
    with _open(method, path, body, timeout) as response:
        raw = response.read(2_000_001)
    try:
        answer = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        raise Failure("ACE-Step did not answer as expected (has the service changed?).", "unexpected_answer") from None
    if not isinstance(answer, dict) or "data" not in answer:
        raise Failure("ACE-Step did not answer as expected (has the service changed?).", "unexpected_answer")
    if answer.get("error") or int(answer.get("code") or 200) != 200:
        said = _mask(str(answer.get("error") or answer.get("code"))[:300])
        raise Failure("ACE-Step refused: " + said, "refused", said)
    return answer["data"]


def health():
    data = _data("GET", "/health", timeout=15)
    version = str(data.get("version") or "?") if isinstance(data, dict) else "?"
    return f"ACE-Step answers (version {version}).", {"version": version}


def _reason(entry):
    try:
        results = json.loads(entry.get("result") or "[]")
        if isinstance(results, list) and results and isinstance(results[0], dict):
            return str(results[0].get("generation_info") or results[0].get("error") or "?")[:300]
    except (TypeError, ValueError):
        pass
    return "?"


def _wait_for(task_id):
    """The `/v1/audio?path=` path of the finished piece. Failure when the task fails or runs too long."""
    wait, poll = float(_setting("ACESTEP_WAIT_S", "1800")), float(_setting("ACESTEP_POLL_S", "2"))
    end = time.monotonic() + wait
    while time.monotonic() < end:
        data = _data("POST", "/query_result", {"task_id_list": [task_id]})
        entry = (
            next((x for x in data if isinstance(x, dict) and x.get("task_id") == task_id), None)
            if isinstance(data, list)
            else None
        )
        status = int(entry.get("status") or 0) if entry else 0
        if status == 2:
            raise Failure("ACE-Step could not compose this piece: " + _reason(entry), "failed", _reason(entry))
        if status == 1:
            try:
                results = json.loads(entry.get("result") or "[]")
            except (TypeError, ValueError):
                results = []
            path = (
                next((str(x.get("file") or "") for x in results if isinstance(x, dict) and x.get("file")), "")
                if isinstance(results, list)
                else ""
            )
            if not path:
                raise Failure("ACE-Step finished without an audio file.", "no_file")
            return path
        time.sleep(poll)
    minutes = int(wait) // 60
    raise Failure(f"ACE-Step did not finish in {minutes} minutes: the work may go on on its side.", "too_long", minutes)


def compose(args):
    prompt = str(args.get("prompt") or "").strip()
    lyrics = str(args.get("lyrics") or "").strip()
    if not prompt:
        raise Failure("The style of the piece is missing (prompt).")
    if len(prompt) > MAX_TEXT or len(lyrics) > MAX_TEXT:
        raise Failure(f"Style or lyrics too long ({MAX_TEXT} characters at most).")
    try:
        duration = max(MIN_DURATION, min(MAX_DURATION, int(args.get("duration") or 60)))
    except (TypeError, ValueError):
        duration = 60
    form = str(args.get("format") or "mp3").lower()
    if form not in FORMATS:
        raise Failure("Unknown format: " + form)
    file_name = str(args.get("file_name") or "")
    if not FILE_NAME.match(file_name) or not file_name.endswith("." + form):
        raise Failure("file_name must be a plain file name ending in ." + form)
    folder = _setting("ACESTEP_OUTPUT_DIR")
    if not folder or not Path(folder).is_dir():
        raise Failure("ACESTEP_OUTPUT_DIR is not a folder.")
    body = {
        "prompt": prompt,
        "lyrics": lyrics or INSTRUMENTAL,
        "audio_duration": duration,
        "audio_format": form,
        "vocal_language": re.sub(r"[^A-Za-z-]", "", str(args.get("language") or "en"))[:10] or "en",
    }
    task_id = str((_data("POST", "/release_task", body) or {}).get("task_id") or "")
    if not task_id:
        raise Failure("ACE-Step did not take the request (no task number).", "no_task")
    path = _wait_for(task_id)
    if not path.startswith(AUDIO_PATH):
        raise Failure("ACE-Step named a file at an unexpected place: refused.", "unexpected_place")
    target = Path(folder) / file_name
    size = 0
    with _open("GET", path, timeout=300) as response:
        kind = response.headers.get("Content-Type", "")
        first = response.read(65536)
        if "json" in kind.lower() or first[:1] == b"{":
            said = _mask(_summary(first.decode("utf-8", "replace")))
            raise Failure("ACE-Step gave no audio: " + said, "no_audio", said)
        with open(target, "wb") as out:
            chunk = first
            while chunk:
                size += len(chunk)
                if size > OUTPUT_MAX_BYTES:
                    break
                out.write(chunk)
                chunk = response.read(1 << 20)
    if size > OUTPUT_MAX_BYTES or size < 100:
        target.unlink(missing_ok=True)
        if size > OUTPUT_MAX_BYTES:
            raise Failure("ACE-Step's file is too big.", "too_big")
        raise Failure("ACE-Step gave no audio.", "no_audio", "")
    return f"Written: {target} ({size} bytes).", {"file": str(target), "bytes": size, "duration": duration}


def answer(message):
    """The result of one JSON-RPC request, or None for a notification."""
    method, ident = message.get("method"), message.get("id")
    if ident is None:
        return None
    if method == "initialize":
        return {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": NAME, "version": VERSION},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        params = message.get("params") or {}
        run = {"health": lambda _args: health(), "compose": compose}.get(params.get("name"))
        if run is None:
            return {"content": [{"type": "text", "text": "Unknown tool."}], "isError": True}
        try:
            text, data = run(params.get("arguments") or {})
        except Failure as failure:
            return {
                "content": [{"type": "text", "text": str(failure)}],
                "structuredContent": {"code": failure.code, "args": failure.args_},
                "isError": True,
            }
        return {"content": [{"type": "text", "text": text}], "structuredContent": data}
    return {"__error__": "unknown method: " + str(method)}


def main():
    """JSON-RPC messages on stdin, one per line; the answers on stdout."""
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict):
            continue
        result = answer(message)
        if result is None:
            continue
        if "__error__" in result:
            out = {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": result["__error__"]}}
        else:
            out = {"jsonrpc": "2.0", "id": message["id"], "result": result}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
