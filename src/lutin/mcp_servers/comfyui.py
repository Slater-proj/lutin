"""A local MCP server (stdio) for ComfyUI's jobs (ADR 0034, trial path of V2 E-1).

Run it with `python -I comfyui.py`: standard library only, so it works in any MCP client. It talks to ComfyUI on this
machine only (127.0.0.1, the port of `COMFYUI_PORT`, 8188 by default): POST /prompt submits a workflow and gives a
`prompt_id`, GET /history/<id> says how the job went, POST /interrupt stops the running job.

Three tools: `health` (read-only), `run_workflow` (submits a workflow already filled and waits for its end) and
`interrupt`. The caller does the rest: it asks for approval, chooses the model, fills the workflow, frees the graphics
memory, starts ComfyUI and stops it afterwards (Lutin does all that on both paths of the trial). Each tool call runs in
its own thread, so `interrupt` is heard while `run_workflow` waits; an interrupt also ends that wait.

`run_workflow` answers with `structuredContent` {status, ...}: `done` (files), `refused` (the body ComfyUI gave with its
refusal, or the reason nothing answered), `no_id`, `error` (ComfyUI's execution messages), `timeout`, `interrupted`.
"""

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

NAME, VERSION, PROTOCOL = "lutin-comfyui", "1", "2025-03-26"
MEDIA = ("images", "gifs", "videos", "audio")
MAX_ANSWER = 20_000_000
TOOLS = [
    {
        "name": "health",
        "description": "Says whether ComfyUI answers on this machine, and its version.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "run_workflow",
        "description": "Submits a filled ComfyUI workflow (API format) and waits for its end; gives the output files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workflow": {"type": "object"},
                "timeout": {"type": "number", "description": "seconds to wait for the end"},
            },
            "required": ["workflow"],
        },
        "annotations": {"readOnlyHint": False},
    },
    {
        "name": "interrupt",
        "description": "Stops the job ComfyUI is running.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": False},
    },
]
INTERRUPTED = threading.Event()
OUT = threading.Lock()


class Unreachable(Exception):
    """ComfyUI did not answer, or answered with an error status: the text, and the body it gave if any."""

    def __init__(self, text, body=None):
        super().__init__(text)
        self.body = body


def _port():
    try:
        port = int(str(os.environ.get("COMFYUI_PORT") or "8188").strip())
    except ValueError:
        port = 0
    if not 1 <= port <= 65535:
        raise Unreachable("COMFYUI_PORT is not a port (a number from 1 to 65535).")
    return port


def _call(method, path, body=None, timeout=30):
    """The JSON ComfyUI answers on 127.0.0.1. Unreachable on a refusal (with its body) or when nothing answers."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{_port()}{path}",
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": NAME},
        method=method,
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # this machine only, never a proxy
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(MAX_ANSWER + 1)
    except urllib.error.HTTPError as error:
        text = error.read(200_000).decode("utf-8", "replace")
        error.close()
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = text[:2000]
        raise Unreachable(f"HTTP {error.code}", parsed) from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise Unreachable(f"ComfyUI does not answer on port {_port()} ({error}).") from None
    if len(raw) > MAX_ANSWER:
        raise Unreachable("ComfyUI's answer is too big.")
    try:
        return json.loads(raw.decode("utf-8", "replace") or "{}")
    except ValueError:
        raise Unreachable("ComfyUI did not answer JSON.") from None


def health(_args):
    stats = _call("GET", "/system_stats", timeout=15)
    version = str(((stats or {}).get("system") or {}).get("comfyui_version") or "?")
    return f"ComfyUI answers (version {version}).", {"version": version}


def _files(entry):
    files = []
    for output in (entry.get("outputs") or {}).values():
        for kind in MEDIA:
            files.extend(
                "/".join(p for p in (item.get("subfolder"), item["filename"]) if p)
                for item in (output or {}).get(kind, []) or []
                if isinstance(item, dict) and item.get("filename") and item.get("type", "output") == "output"
            )
    return files


def run_workflow(args):
    workflow = args.get("workflow")
    if not isinstance(workflow, dict) or not workflow:
        return "The workflow is missing.", {"status": "refused", "reason": "no workflow"}
    try:
        timeout = max(1.0, float(args.get("timeout") or 600))
    except (TypeError, ValueError):
        timeout = 600.0
    poll = float(os.environ.get("COMFYUI_POLL_S") or 2)
    INTERRUPTED.clear()
    try:
        submitted = _call("POST", "/prompt", {"prompt": workflow}, timeout=30)
    except Unreachable as failure:
        return f"ComfyUI refused the job: {failure}", {
            "status": "refused",
            "reason": str(failure),
            "body": failure.body,
        }
    job = str((submitted or {}).get("prompt_id") or "")
    if not job:
        return "ComfyUI gave no job id.", {"status": "no_id"}
    deadline = time.time() + timeout
    while time.time() < deadline:
        if INTERRUPTED.is_set():
            return "Interrupted.", {"status": "interrupted", "id": job}
        try:
            history = _call("GET", "/history/" + urllib.parse.quote(job, safe=""), timeout=15)
        except Unreachable:
            history = {}
        entry = (history or {}).get(job) or {}
        if entry:
            status = (entry.get("status") or {}).get("status_str")
            if status == "error":
                messages = (entry.get("status") or {}).get("messages", [])
                return "ComfyUI failed.", {"status": "error", "messages": messages, "id": job}
            files = _files(entry)
            if files or status == "success":
                return f"Done: {len(files)} " + ("file." if len(files) == 1 else "files."), {
                    "status": "done",
                    "files": files,
                    "id": job,
                }
        INTERRUPTED.wait(poll)
    return f"ComfyUI did not finish within {int(timeout)} s.", {"status": "timeout", "id": job}


def interrupt(_args):
    INTERRUPTED.set()
    _call("POST", "/interrupt", {}, timeout=5)
    return "Interrupted.", {"interrupted": True}


def _result(message):
    params = message.get("params") or {}
    run = {"health": health, "run_workflow": run_workflow, "interrupt": interrupt}.get(params.get("name"))
    if run is None:
        return {"content": [{"type": "text", "text": "Unknown tool."}], "isError": True}
    try:
        text, data = run(params.get("arguments") or {})
    except Unreachable as failure:
        return {
            "content": [{"type": "text", "text": str(failure)}],
            "structuredContent": {"status": "refused", "reason": str(failure), "body": failure.body},
            "isError": True,
        }
    return {"content": [{"type": "text", "text": text}], "structuredContent": data}


def answer(message):
    """The result of one JSON-RPC request other than tools/call, or None for a notification."""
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
        return _result(message)
    return {"__error__": "unknown method: " + str(method)}


def _send(message, result):
    if "__error__" in result:
        out = {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": result["__error__"]}}
    else:
        out = {"jsonrpc": "2.0", "id": message["id"], "result": result}
    with OUT:
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


def main():
    """JSON-RPC messages on stdin, one per line; a tool call answers from its own thread."""
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict) or message.get("id") is None:
            continue
        if message.get("method") == "tools/call":
            threading.Thread(target=lambda m=message: _send(m, answer(m)), daemon=True).start()
            continue
        _send(message, answer(message))


if __name__ == "__main__":
    main()
