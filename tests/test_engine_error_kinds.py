"""How the engine's error messages are classified: template, repetition, malformed tool call, full context, crash.

The messages are the realistic ones of Ollama and of OpenAI-compatible servers (llama.cpp, vLLM, LM Studio). The order
matters: a context or crash error that happens to mention a tool or a parser is not a badly written call.
"""

import os
import tempfile
import unittest
import urllib.error
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-error-kinds-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402,F401  (before agent: they import each other)
from lutin.agent import model_call  # noqa: E402

MALFORMED_CALL = (
    'error parsing tool call: raw=\'{"name": "read_file", "arguments": {"path": \', err=unexpected end of JSON input',
    "XML syntax error on line 1: unexpected EOF",
    "XML syntax error on line 3: element <parameter> closed by </function>",
    "Failed to parse tool call arguments as JSON: [json.exception.parse_error.101] parse error at line 1, column 20",
    'Failed to parse input at pos 12: <tool_call>{"name":',
    "error parsing tool call: invalid character '}' looking for beginning of value",
    "json: cannot unmarshal string into Go struct field ToolCall.arguments of type api.ToolCallFunctionArguments",
    "tool call parse error: unterminated string",
    "Invalid tool call: arguments is not valid JSON",
    "failed to parse tool calls: syntax error",
)
CONTEXT_FULL = (
    "the request exceeds the available context size, try increasing it",
    "request (5210 tokens) exceeds the available context size (4096 tokens), try increasing it",
    "This model's maximum context length is 4096 tokens. However, you requested 5210 tokens (4210 in the messages, 1000 in the completion).",
    "prompt is too long: 9000 tokens > 8192 maximum",
    "truncating input prompt limit=4096 prompt=5210 keep=4 new=4096",
    "the request exceeds the available context size: the tool definitions and messages are too long",
    "failed to parse the request: the prompt with the tool results exceeds the context length",
    "tool output too long: input is too large for n_ctx",
    "the request exceeds the available context size: the prompt template adds 300 tokens",
)
CRASH = (
    "llama runner process has terminated: exit status 2",
    "llama runner process has terminated: cudaMalloc failed: out of memory",
    "model runner has unexpectedly stopped, this may be due to resource limitations or an internal error",
    "llama-server process terminated: exit status 1",
    "CUDA error: out of memory (while loading the tool graph)",
    "llama runner process has terminated: error parsing tool call buffer: exit status 3",
    "failed to parse model output, llama runner terminated unexpectedly",
    "connection reset by peer",
)
TEMPLATE_REFUSES_TOOLS = (
    "Unable to generate parser for this template. Automatic parser generation failed: tools are not supported",
    "Only user, system and assistant roles are supported!",
    "jinja2.exceptions.TemplateError: Conversation roles must alternate user/assistant/user/assistant/...",
    "raise_exception('Tool role is not supported')",
    "Error rendering chat template: roles must alternate",
    'template: :1:44: executing "" at <.Tools>: can\'t evaluate field Tools',
    "model prompt template invalid",
)
REPETITION = ("prediction aborted, token repeat limit reached",)
UNKNOWN = (
    "invalid value for parameter",
    "model not found",
    "unknown option prompt_format",
    "the template cache is empty",
)


def kind(message, *, http=True, code=500, flat=False):
    if http:
        error = urllib.error.HTTPError("http://127.0.0.1:11434/api/chat", code, message, {}, None)
    else:
        error = RuntimeError(message)
    return model_call._error_kind(error, http, message, flat)


class ErrorKinds(unittest.TestCase):
    def check(self, messages, expected):
        for message in messages:
            for http in (True, False):
                with self.subTest(message=message, http=http):
                    self.assertEqual(kind(message, http=http), expected)

    def test_a_malformed_tool_call(self):
        self.check(MALFORMED_CALL, "outil")

    def test_a_context_too_long(self):
        self.check(CONTEXT_FULL, "contexte")

    def test_a_crash_or_an_out_of_memory(self):
        self.check(CRASH, "plantage")

    def test_a_template_that_refuses_tools(self):
        self.check(TEMPLATE_REFUSES_TOOLS, "gabarit")

    def test_a_template_error_is_not_retried_once_the_call_is_flat(self):
        for message in TEMPLATE_REFUSES_TOOLS:
            with self.subTest(message=message):
                self.assertNotEqual(kind(message, flat=True), "gabarit")

    def test_a_repetition_loop(self):
        self.check(REPETITION, "repetition")

    def test_an_error_about_nothing_known(self):
        self.check(UNKNOWN, "")

    def test_only_a_server_error_is_classified_besides_the_template(self):
        self.assertEqual(kind(MALFORMED_CALL[0], code=404), "")
        self.assertEqual(kind(CRASH[0], code=503), "")
        self.assertEqual(kind(TEMPLATE_REFUSES_TOOLS[0], code=400), "gabarit")


if __name__ == "__main__":
    unittest.main()
