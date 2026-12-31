"""One way out (ADR 0048): the source is read, nothing is imported.

Two proofs. A model is called by the outbound gate only: no other place refers to an engine's `chat`, `chat_stream`,
`embeddings` or `transcribe` (a voice, which never leaves), except the engines themselves. And every place that opens a network connection is listed with the reason it
may: a new one, one more in a listed function, or a listed one that no longer opens anything fails until this table says
why. The reasons that start with « model » carry a request to a model: they are the engines the gate calls, and the
relay to a paired machine."""

import ast
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "lutin"

CALLS = {"chat", "chat_stream", "embeddings", "transcribe"}
# Where an engine's own methods may be named: (file, function) -> reason.
CALLERS = {
    ("gate.py", "chat"): "the gate",
    ("gate.py", "chat_stream"): "the gate",
    ("gate.py", "embeddings"): "the gate",
    ("gate.py", "transcribe"): "the gate",
    ("llamacpp_engine/llamacpp.py", "LlamaCppEngine.chat"): "the engine's own parent method",
    ("llamacpp_engine/llamacpp.py", "LlamaCppEngine.chat_stream"): "the engine's own parent method",
    ("llamacpp_engine/llamacpp.py", "LlamaCppEngine.embeddings"): "the engine's own parent method",
    ("llamacpp_engine/llamacpp.py", "LlamaCppEngine.transcribe"): "the engine's own parent method",
    ("providers/anthropic.py", "AnthropicEngine.embeddings"): "the engine's own parent method: it has none",
    ("map_jobs.py", "Runner.tick"): "its own function, `_PersonChat`, which goes through side_chat",
    (
        "llamacpp_sweep.py",
        "_figures.ask",
    ): "the llama-server Lutin has just started here, with a fixed or a random text",
    ("llamacpp_tuning.py", "_speed"): "the llama-server Lutin has just started here, with a fixed text",
}

# What opens a connection: attributes of these modules, and any `.connect` of a socket.
OPENERS = {
    "request": {"urlopen", "build_opener", "OpenerDirector", "urlretrieve", "install_opener"},
    "client": {"HTTPConnection", "HTTPSConnection"},
    "socket": {"create_connection"},
    "smtplib": {"SMTP", "SMTP_SSL", "LMTP"},
    "imaplib": {"IMAP4", "IMAP4_SSL"},
    "poplib": {"POP3", "POP3_SSL"},
    "ftplib": {"FTP", "FTP_TLS"},
    "asyncio": {"open_connection"},
}
# (file, function) -> (references, reason).
LISTED = {
    ("addons.py", ""): (
        1,
        "the opener of the extensions, whose requests are declared, approved, and logged (`_log_send`)",
    ),
    ("addons.py", "_port_open"): (1, "is a local port open? nothing is sent"),
    ("addons_comfyui/download.py", "_download"): (1, "a model file from the listed hosts, asked by the person"),
    ("addons_mail.py", ""): (3, "the mail classes, kept by name for the tests"),
    ("addons_mail.py", "check"): (2, "the exceptions of the mail libraries"),
    ("addons_mail.py", "one_read"): (3, "the exceptions of the mail libraries"),
    ("agent/models.py", "delete_model"): (1, "Ollama's own API: a model's name"),
    ("agent/models.py", "_pull_once"): (1, "Ollama's own API: a model's name"),
    ("agent/ollama.py", "OllamaEngine.chat_stream"): (1, "model: an engine, called by the gate"),
    ("agent/ollama.py", "OllamaEngine.embeddings"): (1, "model: an engine, called by the gate"),
    ("agent/ollama.py", "OllamaEngine.transcribe"): (1, "model: an engine, called by the gate, on this machine only"),
    ("agent/ollama.py", "ollama_json"): (
        1,
        "model: an engine, called by the gate (`chat`); its other paths carry names only",
    ),
    ("client.py", "LocalClient.__init__"): (1, "the command line talking to Lutin's own server here"),
    ("colibri.py", "install"): (1, "the engine's program, checked by its hash"),
    ("colibri.py", "responds"): (1, "does the engine answer here?"),
    ("core.py", "comfy_state"): (1, "does ComfyUI answer? nothing is sent"),
    ("cut_calls.py", "_HTTP"): (1, "the connection class of `urllib`, noted so that a call can be cut"),
    ("cut_calls.py", "_HTTPS"): (1, "the same, encrypted"),
    ("cut_calls.py", "_install"): (2, "puts these classes behind `urllib.request.urlopen`; opens nothing"),
    ("docker_doctor.py", "check_container"): (1, "does a service of the installation answer?"),
    ("docker_doctor.py", "joined"): (1, "does a service of the installation answer?"),
    ("engine_memory.py", "_ollama_listens"): (1, "is the port open? nothing is sent"),
    ("engine_memory.py", "free_vram"): (1, "asks ComfyUI to free the card"),
    ("exllamav3.py", "_download_zip"): (1, "the engine's program, checked by its hash"),
    ("exllamav3.py", "install"): (1, "the engine's program, checked by its hash"),
    ("exllamav3.py", "responds"): (1, "does the engine answer here?"),
    ("health.py", "run_selftest.other_tools"): (1, "do the optional tools answer?"),
    ("llamacpp_engine/common.py", "_http_json"): (
        1,
        "the release list of llama.cpp and the model search of Hugging Face",
    ),
    ("llamacpp_engine/llamacpp.py", "LlamaCppEngine._slot_action"): (
        1,
        "the server started here: save or restore its cache",
    ),
    ("llamacpp_engine/llamacpp.py", "LlamaCppEngine._set_strengths"): (
        1,
        "the server started here: the strength of its LoRA adapters",
    ),
    ("lmstudio.py", "_script"): (1, "the engine's installer"),
    ("lmstudio.py", "install"): (1, "the engine's installer"),
    ("lmstudio.py", "responds"): (1, "does the engine answer here?"),
    ("loaded_resources.py", "_request_json"): (1, "what the services have loaded"),
    ("local_ports.py", "down"): (1, "is a local port open? nothing is sent"),
    ("machines/client.py", "open_relay"): (1, "the page driving a conversation on a paired machine: it lives there"),
    ("machines/client.py", "request"): (
        1,
        "model: a paired machine, through `gate.paired`; its other paths carry the machine's state",
    ),
    ("mcp.py", "Connection._poster"): (
        1,
        "a connector the person added; each call of a tool is logged (`_logged_call`)",
    ),
    ("mcp_servers/acestep.py", "_open"): (1, "this machine only, no proxy"),
    ("mcp_servers/comfyui.py", "_call"): (1, "this machine only, no proxy"),
    ("net_guard.py", "_GuardedHTTPConnection"): (1, "the web guard (ADR 0008): searches and pages, both logged"),
    ("net_guard.py", "_GuardedHTTPSConnection"): (1, "the web guard"),
    ("net_guard.py", "build_opener"): (2, "the web guard"),
    ("net_guard.py", "connect_checked"): (1, "the web guard"),
    ("notifications.py", "_post"): (1, "a channel the person added; each message is redacted and logged"),
    ("ollama_client.py", "Ollama.__init__"): (
        1,
        "the engine's own API, for its management and the bench of `lutin bench`",
    ),
    ("ollama_client.py", "download_file"): (1, "a program or a model, asked by the person"),
    ("ollama_client.py", "install_windows"): (1, "the engine's signed installer"),
    ("openai_engine.py", "OpenAIEngine._get_json"): (1, "what the server says of itself"),
    ("openai_engine.py", "OpenAIEngine._listening"): (1, "is the port open? nothing is sent"),
    ("openai_engine.py", "OpenAIEngine._open"): (1, "model: an engine, called by the gate"),
    ("page_player.py", "_Socket.__init__"): (1, "the browser Lutin has just started, on this machine: its own orders"),
    ("page_player.py", "_tab"): (1, "the browser Lutin has just started, on this machine: the list of its tabs"),
    ("providers/base.py", "OnlineEngine"): (1, "model: an engine, called by the gate; its other paths list its models"),
    ("providers/prices.py", "refresh"): (
        1,
        "the public list of prices, asked as a whole: it says nothing of the person",
    ),
    ("optional_engines.py", "health"): (
        1,
        "does Strata or Basalt answer here, and is its model loaded? nothing is sent",
    ),
    ("otlp_export.py", "_post"): (1, "traces to the collector the person set, never on the Internet, redacted"),
    ("power.py", "_tcp"): (1, "does a machine answer? nothing is sent"),
    ("power.py", "local_addresses"): (1, "a datagram socket that sends nothing: which address is mine"),
    ("serving.py", "local_ip"): (1, "a datagram socket that sends nothing: which address is mine"),
    ("tools/image_tool.py", "install_module_tool"): (1, "the image tool of this installation"),
    ("tools/image_tool.py", "state_tool"): (2, "the image tool of this installation"),
    ("tools/image_tool.py", "tool_token"): (1, "the image tool of this installation"),
    ("updates.py", "download_verified_wheel"): (1, "Lutin's own update, checked by its hash"),
    ("updates.py", "http_get"): (1, "Lutin's releases, the signed catalogue"),
}


def modules():
    return sorted(SRC.rglob("*.py"))


def places(tree, wanted):
    """(qualified function, node) for each node `wanted` accepts."""

    def visit(node, stack):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stack = [*stack, node.name]
        if wanted(node):
            yield ".".join(stack), node
        for child in ast.iter_child_nodes(node):
            yield from visit(child, stack)

    return visit(tree, [])


def _names_a_call(node):
    """`x.chat`, or `getattr(x, "chat")`; `gate.chat` is the way in."""
    if isinstance(node, ast.Attribute) and node.attr in CALLS and isinstance(node.ctx, ast.Load):
        return not (isinstance(node.value, ast.Name) and node.value.id == "gate")
    return (
        isinstance(node, ast.Call)
        and getattr(node.func, "id", "") == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value in CALLS
    )


def _opens(node):
    if isinstance(node, ast.ImportFrom) and node.module:
        return any(alias.name in OPENERS.get(node.module.split(".")[-1], ()) for alias in node.names)
    if not isinstance(node, ast.Attribute):
        return False
    owner = node.value.attr if isinstance(node.value, ast.Attribute) else getattr(node.value, "id", "")
    if node.attr == "connect":
        return owner in ("s", "sock", "socket", "connection_socket")
    return node.attr in OPENERS.get(owner, ())


def found(wanted):
    counts = {}
    for path in modules():
        name = path.relative_to(SRC).as_posix()
        for function, _node in places(ast.parse(path.read_text(encoding="utf-8")), wanted):
            counts[name, function] = counts.get((name, function), 0) + 1
    return counts


class OneWayOut(unittest.TestCase):
    maxDiff = None

    def test_only_the_gate_calls_a_model(self):
        self.assertEqual(sorted(set(found(_names_a_call)) - set(CALLERS)), [], "go through lutin.gate")
        self.assertEqual(sorted(set(CALLERS) - set(found(_names_a_call))), [], "listed, but calls nothing any more")

    def test_every_place_that_opens_a_connection_is_known(self):
        here = found(_opens)
        self.assertEqual(
            {k: n for k, n in here.items() if LISTED.get(k, (0,))[0] != n}, {}, "say here why it opens one"
        )
        self.assertEqual(sorted(set(LISTED) - set(here)), [], "listed, but opens nothing any more")


if __name__ == "__main__":
    unittest.main()
