"""Grammar-constrained tool calls on llama.cpp (V2 PROVIDER-007), experimental and opt-in.

A small model that fails its template writes a tool call that cannot be read: an unknown tool, a missing argument, a
sentence in the middle of the JSON. With the setting `outils_grammaire` (v1 `tool_grammar`, off by default) and the engine
llama.cpp (the one Lutin starts, on this machine), a request that offers tools is sent the way a model without announced
tools gets it (the tools described in the instruction, no `tools` field: `agent.loop._prepare_request`), plus a GBNF
grammar that llama-server applies while the model writes. What the model can write is then one of

    [<think>...</think>] one or more   <tool_call>{"name": "...", "arguments": {...}}</tool_call>
    [<think>...</think>] a text answer (any text that does not hold the tag <tool_call>: a call cannot hide in it)

where `name` is one of the tools offered in this very request (so the grammar follows the live list: a disabled tool is
not in it, a connector's tool is) and `arguments` has the keys of that tool, the required ones first, each with the type
its schema says (string, integer, number, boolean, one of an enumeration, a list, an object). The call is read afterwards
by the usual `extract_text_calls`, checked by `check_arguments` and approved as any other: the grammar guarantees the
shape of a call, never its meaning (a wrong tool, a wrong value or a repeated call stay possible), and it is no security
control: nothing is run that the command safety and the approval would not have let through.

Nothing here runs a program or reaches the network. `build` returns None when the tools make a grammar too big to send:
the request then goes as it did without the setting.
"""

import json

SETTING = "outils_grammaire"
# The engine the grammar is sent to: the llama.cpp that Lutin starts on this machine (the others do not document `grammar`).
ENGINE = "llamacpp"
# A grammar of more than this many characters, or for more tools, is not sent (a connector with hundreds of tools).
MAX_CHARS = 120_000
MAX_TOOLS = 64
# Nesting of objects and lists followed in an argument; deeper is any JSON value.
MAX_DEPTH = 4

TAG = "<tool_call>"
# What no character of a text answer may be after the start of the tag: a `<` (it may start the tag) or NUL.
NEVER = r"<\x00"


def _answer_rules():
    """The rules of a text answer: any text that does not hold the tag of a call, so a malformed call cannot hide inside an
    answer. A `<` is fine (code, a comparison, a thinking block): only `<tool_call>` is not. `<tool_call` followed by another
    `<` is refused too, a limit of a grammar without look-ahead that only touches a text nobody writes."""
    prefix = TAG[1:]
    lines = [
        "answer ::= unit+ ending? | ending",
        'unit ::= [^<\\x00] | "<"+ tag-0',
        # a text may end on a part of the tag: "<", "<t", "<to"...
        'ending ::= "<"+ ' + "".join('("%s" ' % char for char in prefix[:-1]) + ")?" * (len(prefix) - 1),
    ]
    for index, char in enumerate(prefix):
        if index < len(prefix) - 1:
            lines.append('tag-%d ::= [^%s%s] | "%s" tag-%d' % (index, char, NEVER, char, index + 1))
        else:
            lines.append("tag-%d ::= [^%s%s]" % (index, char, NEVER))
    return "\n".join(lines) + "\n"


FIXED = r"""root ::= think? ws (calls | answer)
think ::= "<think>" thought "</think>"
thought ::= ([^<] | "<" [^/])*
calls ::= call (ws call)*
ws ::= | " " | "\n" [ \t]{0,20}
string ::= "\"" char* "\""
char ::= [^"\\\x00-\x1f] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F])
integer ::= "-"? ([0-9] | [1-9] [0-9]*)
number ::= integer ("." [0-9]+)? ([eE] [-+]? [0-9]+)?
boolean ::= "true" | "false"
null ::= "null"
value ::= object | array | string | number | boolean | null
object ::= "{" ws (pair (ws "," ws pair)*)? ws "}"
pair ::= string ws ":" ws value
array ::= "[" ws (value (ws "," ws value)*)? ws "]"
"""


def applies(settings, tools):
    """True when this request is sent with a grammar: the setting is on, the engine is the local llama.cpp, and tools are
    offered."""
    return bool(
        tools
        and settings.get(SETTING)
        and (settings.get("moteur") or "") == ENGINE
        and not settings.get("machine")  # a lent machine runs its own engine, which this setting does not know
    )


def _literal(text):
    """A GBNF literal (in double quotes) for this text."""
    out = []
    for char in text:
        if char == '"':
            out.append('\\"')
        elif char == "\\":
            out.append("\\\\")
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif ord(char) < 0x20 or ord(char) == 0x7F:
            out.append("\\x%02x" % ord(char))
        else:
            out.append(char)
    return '"' + "".join(out) + '"'


def _json_literal(value):
    """A GBNF literal for the JSON text of a value (a key, an enumeration member)."""
    return _literal(json.dumps(value, ensure_ascii=False))


class _Rules:
    """The rules added for the tools, under names a GBNF accepts (letters, digits and dashes)."""

    def __init__(self):
        self.lines, self.count = [], 0

    def add(self, prefix, body):
        self.count += 1
        name = "%s-%d" % (prefix, self.count)
        self.lines.append("%s ::= %s" % (name, body))
        return name

    def value(self, schema, depth):
        """The name of a rule for a value that fits this schema (a generic JSON value when it says too little)."""
        if not isinstance(schema, dict) or depth > MAX_DEPTH:
            return "value"
        if "$ref" in schema or "oneOf" in schema or "anyOf" in schema or "allOf" in schema:
            return "value"
        members = schema.get("enum")
        if isinstance(members, list) and members and all(isinstance(m, (str, int, float, bool)) for m in members):
            return self.add("enum", " | ".join(_json_literal(m) for m in members))
        kind = schema.get("type")
        if kind in ("string", "integer", "number", "boolean", "null"):
            return kind
        if kind == "array":
            item = self.value(schema.get("items"), depth + 1)
            return self.add("list", '"[" ws (%s (ws "," ws %s)*)? ws "]"' % (item, item))
        if kind == "object" and isinstance(schema.get("properties"), dict) and schema["properties"]:
            return self.object(schema, depth + 1)
        return "value"

    def object(self, schema, depth):
        """An object with the keys of the schema: the required ones first in order, then the others in any order."""
        properties = schema["properties"]
        required_names = schema.get("required") if isinstance(schema.get("required"), list) else []
        required = [k for k in properties if k in required_names]
        optional = [k for k in properties if k not in required_names]

        def pair(key):
            return self.add("pair", '%s ws ":" ws %s' % (_json_literal(key), self.value(properties[key], depth)))

        parts = [pair(k) for k in required]
        others = self.add("other", " | ".join(pair(k) for k in optional)) if optional else ""
        if parts:
            inside = ' ws "," ws '.join(parts) + (' (ws "," ws %s)*' % others if others else "")
        elif others:
            inside = '(%s (ws "," ws %s)*)?' % (others, others)
        else:
            inside = ""
        return self.add("object", '"{" ws %s ws "}"' % inside if inside else '"{" ws "}"')


def build(tools):
    """The GBNF text for these tools (those of the request), or None when there is none or the grammar would be too big."""
    named = [t.get("function") or {} for t in tools or []]
    named = [f for f in named if isinstance(f.get("name"), str) and f["name"]]
    if not named or len(named) > MAX_TOOLS:
        return None
    rules = _Rules()
    calls = []
    for function in named:
        parameters = function.get("parameters")
        if isinstance(parameters, dict) and isinstance(parameters.get("properties"), dict) and parameters["properties"]:
            arguments = rules.object(parameters, 1)
        else:
            arguments = rules.add("object", '"{" ws "}"')
        calls.append(
            rules.add(
                "call",
                '"{" ws %s ws ":" ws %s ws "," ws %s ws ":" ws %s ws "}"'
                % (_json_literal("name"), _json_literal(function["name"]), _json_literal("arguments"), arguments),
            )
        )
    text = (
        FIXED
        + _answer_rules()
        + 'call ::= "<tool_call>" ws (%s) ws "</tool_call>"\n' % " | ".join(calls)
        + "\n".join(rules.lines)
        + "\n"
    )
    return text if len(text) <= MAX_CHARS else None
