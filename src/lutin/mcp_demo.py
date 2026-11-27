"""Demonstration MCP server (stdio), to try the connectors without installing anything: `python -m lutin.mcp_demo`.

Three tools: "heure" (read-only), "additionner" (read-only) and "noter" (writes a line into a file: it changes
something, so it asks for your agreement).
"""

import json
import os
import sys
import time
from pathlib import Path

TOOLS = [
    {
        "name": "heure",
        "description": "Donne la date et l'heure du serveur.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "additionner",
        "description": "Additionne deux nombres.",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "noter",
        "description": "Ajoute une ligne de texte dans le fichier de notes de démonstration.",
        "inputSchema": {"type": "object", "properties": {"texte": {"type": "string"}}, "required": ["texte"]},
        "annotations": {"readOnlyHint": False},
    },
]


def call(name, args):
    """Run the tool called `name` with its arguments and return its text. Raise KeyError for an unknown tool."""
    if name == "heure":
        return time.strftime("%Y-%m-%d %H:%M:%S")
    if name == "additionner":
        return str(float(args["a"]) + float(args["b"]))
    if name == "noter":
        f = Path(os.environ.get("LUTIN_DEMO_FICHIER") or Path.home() / "lutin-mcp-demo.txt")
        with open(f, "a", encoding="utf-8") as handle:
            handle.write(str(args.get("texte", "")) + "\n")
        return "Noté dans " + str(f)
    raise KeyError(name)


def answer(message):
    """Return the result of one JSON-RPC message, or None for a notification (a message without id)."""
    method, ident = message.get("method"), message.get("id")
    if ident is None:
        return None
    if method == "initialize":
        return {
            "protocolVersion": "2025-03-26",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "lutin-demo", "version": "1"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        p = message.get("params") or {}
        try:
            return {"content": [{"type": "text", "text": call(p.get("name"), p.get("arguments") or {})}]}
        except (KeyError, ValueError, TypeError) as e:
            return {"content": [{"type": "text", "text": "Erreur : " + str(e)}], "isError": True}
    return {"__erreur__": "méthode inconnue : " + str(method)}


def main():
    """Read the JSON-RPC messages on stdin, one per line, and write the answers on stdout."""
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        result = answer(message)
        if result is None:
            continue
        if "__erreur__" in result:
            out = {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": result["__erreur__"]}}
        else:
            out = {"jsonrpc": "2.0", "id": message["id"], "result": result}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
