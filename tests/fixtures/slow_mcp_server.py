"""A stdio MCP server for the stop tests (RUNTIME-004): it starts a child process at once, writes its own process id and
the child's into the file named by SLOW_MCP_PIDS, and never answers a call of its tool `attendre` (a hung tool). A
`notifications/cancelled` is written to the file named by SLOW_MCP_CANCELLED."""

import json
import os
import subprocess
import sys

PIDS = os.environ["SLOW_MCP_PIDS"]
CANCELLED = os.environ.get("SLOW_MCP_CANCELLED", "")

TOOLS = [
    {
        "name": "attendre",
        "description": "Waits forever.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    }
]


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def main():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    with open(PIDS, "a", encoding="utf-8") as handle:
        handle.write(f"{os.getpid()}\n{child.pid}\n")
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method, ident = message.get("method"), message.get("id")
        if method == "notifications/cancelled" and CANCELLED:
            with open(CANCELLED, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(message.get("params") or {}) + "\n")
        if ident is None:
            continue
        if method == "initialize":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": ident,
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "slow", "version": "1"},
                    },
                }
            )
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": ident, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            continue  # never answered
        else:
            send({"jsonrpc": "2.0", "id": ident, "result": {}})


if __name__ == "__main__":
    main()
