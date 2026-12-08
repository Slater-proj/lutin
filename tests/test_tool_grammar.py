"""Grammar-constrained tool calls on llama.cpp (V2 PROVIDER-007), experimental and opt-in.

The grammar is checked by what it accepts and refuses: a small GBNF recognizer (written here, only for the subset the
grammar uses) runs the grammar built from the tools of a request against calls that are right and calls that are not. The
loop is checked on the request it builds (the setting off by default, on only for the local llama.cpp, tools described in
the instruction, no `tools` field, the grammar following the live list of tools), and the fake llama-server of
tests/fixtures shows what really reaches the server. A server that refuses the grammar must not stop the turn.

What this does not prove: that a real llama-server accepts every rule the way this recognizer reads it. The setting is
experimental for that reason, and off by default.
"""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_agent_model_call as MC  # its temporary folders and scripted engine (its tests do not run here)

from lutin import agent, engines, openai_engine, tool_grammar  # noqa: E402
from lutin import llamacpp_engine as ml  # noqa: E402
from lutin.agent import loop  # noqa: E402

_m = MC._m
REAL_POPEN = subprocess.Popen
FAKE_SERVER = str(Path(__file__).resolve().parent / "fixtures" / "fake_llama_server.py")


# ------------------------------------------------------------------------------------- a recognizer for the GBNF used


class Grammar:
    """The GBNF subset `tool_grammar` writes: rules, alternatives, sequences, groups, literals, character classes
    (ranges, negation, escapes), references, `* + ?` and `{m,n}`. `accepts(text)` says whether the whole text is in the
    language of `root`."""

    TOKEN = re.compile(
        r'\s*(?:(?P<lit>"(?:[^"\\]|\\.)*")|(?P<cls>\[(?:[^\]\\]|\\.)*\])|(?P<name>[a-z][a-z0-9-]*)|'
        r"(?P<rep>\{\d+,\d+\})|(?P<op>[|()*+?]))"
    )

    def __init__(self, text):
        self.rules = {}
        for line in text.strip().splitlines():
            name, _, body = line.partition(" ::= ")
            assert name and name not in self.rules, "a rule is defined once: " + name
            self.tokens, self.at = self.tokenize(body), 0
            self.rules[name] = self.alternatives()
            assert self.at == len(self.tokens), "the whole rule is read: " + line[:80]
        self.check_references()

    def tokenize(self, body):
        tokens, position = [], 0
        while position < len(body):
            if not body[position:].strip():
                break
            found = self.TOKEN.match(body, position)
            assert found, "cannot read GBNF at: " + body[position : position + 30]
            tokens.append((found.lastgroup, found.group(found.lastgroup)))
            position = found.end()
        return tokens

    def peek(self):
        return self.tokens[self.at] if self.at < len(self.tokens) else (None, None)

    def alternatives(self):
        choices = [self.sequence()]
        while self.peek() == ("op", "|"):
            self.at += 1
            choices.append(self.sequence())
        return ("alt", choices)

    def sequence(self):
        items = []
        while self.peek()[0] in ("lit", "cls", "name") or self.peek() == ("op", "("):
            items.append(self.repeated())
        return ("seq", items)

    def repeated(self):
        kind, value = self.peek()
        self.at += 1
        if (kind, value) == ("op", "("):
            node = self.alternatives()
            assert self.peek() == ("op", ")")
            self.at += 1
        else:
            node = (kind, value)
        while self.peek()[0] == "rep" or self.peek() in (("op", "*"), ("op", "+"), ("op", "?")):
            kind, value = self.peek()
            self.at += 1
            if kind == "rep":
                low, high = (int(n) for n in value[1:-1].split(","))
            else:
                low, high = {"*": (0, None), "+": (1, None), "?": (0, 1)}[value]
            node = ("rep", node, low, high)
        return node

    def check_references(self):
        def walk(node):
            if node[0] == "name":
                assert node[1] in self.rules, "an undefined rule: " + node[1]
            elif node[0] in ("alt", "seq"):
                for part in node[1]:
                    walk(part)
            elif node[0] == "rep":
                walk(node[1])

        for body in self.rules.values():
            walk(body)
        assert "root" in self.rules

    @staticmethod
    def unescape(text):
        out, i = [], 0
        while i < len(text):
            if text[i] == "\\":
                nxt = text[i + 1]
                if nxt == "x":
                    out.append(chr(int(text[i + 2 : i + 4], 16)))
                    i += 4
                    continue
                out.append({"n": "\n", "r": "\r", "t": "\t"}.get(nxt, nxt))
                i += 2
            else:
                out.append(text[i])
                i += 1
        return "".join(out)

    def class_matches(self, spec, char):
        body = spec[1:-1]
        negated = body.startswith("^")
        body = body[1:] if negated else body
        members, i = [], 0
        while i < len(body):
            start = i
            if body[i] == "\\":
                i += 4 if body[i + 1] == "x" else 2
            else:
                i += 1
            first = self.unescape(body[start:i])
            if i < len(body) - 1 and body[i] == "-":
                i += 1
                start = i
                i += (4 if body[i + 1] == "x" else 2) if body[i] == "\\" else 1
                members.append((first, self.unescape(body[start:i])))
            else:
                members.append((first, first))
        inside = any(low <= char <= high for low, high in members)
        return inside != negated

    def match(self, node, text, position):
        """Every position where `node` can end when it starts at `position`."""
        kind = node[0]
        if kind == "lit":
            literal = self.unescape(node[1][1:-1])
            if text.startswith(literal, position):
                yield position + len(literal)
        elif kind == "cls":
            if position < len(text) and self.class_matches(node[1], text[position]):
                yield position + 1
        elif kind == "name":
            yield from self.match(self.rules[node[1]], text, position)
        elif kind == "alt":
            for choice in node[1]:
                yield from self.match(choice, text, position)
        elif kind == "seq":
            yield from self.sequence_match(node[1], text, position)
        elif kind == "rep":
            yield from self.repeat_match(node[1], node[2], node[3], text, position, 0)

    def sequence_match(self, items, text, position):
        if not items:
            yield position
            return
        for middle in self.match(items[0], text, position):
            yield from self.sequence_match(items[1:], text, middle)

    def repeat_match(self, node, low, high, text, position, done):
        if done >= low:
            yield position
        if high is not None and done >= high:
            return
        for middle in self.match(node, text, position):
            if middle == position:
                continue  # an empty repetition adds nothing
            yield from self.repeat_match(node, low, high, text, middle, done + 1)

    def accepts(self, text):
        return any(end == len(text) for end in self.match(("name", "root"), text, 0))


# ------------------------------------------------------------------------------------------------------------ the tools

READ = {
    "type": "function",
    "function": {
        "name": "lire",
        "description": "Lit un fichier.",
        "parameters": {"type": "object", "properties": {"chemin": {"type": "string"}}, "required": ["chemin"]},
    },
}
BOOK = {
    "type": "function",
    "function": {
        "name": "reserver",
        "description": "Réserve une salle.",
        "parameters": {
            "type": "object",
            "properties": {
                "salle": {"type": "string"},
                "personnes": {"type": "integer"},
                "jour": {"type": "string", "enum": ["lundi", "mardi"]},
                "options": {"type": "array", "items": {"type": "string"}},
                "visio": {"type": "boolean"},
                "note": {"type": "string"},
            },
            "required": ["salle", "personnes", "jour"],
        },
    },
}
SEARCH = {
    "type": "function",
    "function": {
        "name": "mcp__demo__chercher_web",
        "description": "Cherche.",
        "parameters": {
            "type": "object",
            "properties": {"requete": {"type": "string"}, "max": {"type": "integer"}, "filtre": {"type": "object"}},
        },
    },
}
NO_ARGUMENTS = {
    "type": "function",
    "function": {"name": "heure", "description": "L'heure.", "parameters": {"type": "object"}},
}
TOOLS = [READ, BOOK, SEARCH, NO_ARGUMENTS]


def call(name, arguments, spacing=""):
    return '<tool_call>{"name": %s, %s"arguments": %s}</tool_call>' % (
        json.dumps(name),
        spacing,
        json.dumps(arguments),
    )


class TheGrammarAcceptsAndRefuses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = tool_grammar.build(TOOLS)
        cls.grammar = Grammar(cls.text)

    def test_a_valid_call_of_each_tool_is_accepted(self):
        for text in (
            call("lire", {"chemin": "src/app.py"}),
            call("reserver", {"salle": "Rivoli", "personnes": 6, "jour": "mardi"}),
            call(
                "reserver", {"salle": "Rivoli", "personnes": 6, "jour": "mardi", "visio": True, "options": ["a", "b"]}
            ),
            call("reserver", {"salle": "R", "personnes": -1, "jour": "lundi", "note": 'dit "oui"\n'}),
            call("mcp__demo__chercher_web", {}),
            call(
                "mcp__demo__chercher_web", {"requete": "météo", "max": 3, "filtre": {"a": [1, 2.5, None, {"b": "c"}]}}
            ),
            call("heure", {}),
        ):
            with self.subTest(text=text):
                self.assertTrue(self.grammar.accepts(text))

    def test_the_spacing_a_model_writes_is_accepted(self):
        self.assertTrue(
            self.grammar.accepts('<tool_call>\n{ "name" : "lire", "arguments" : { "chemin" : "a" } }\n</tool_call>')
        )
        self.assertTrue(
            self.grammar.accepts(
                '<tool_call>{\n  "name": "lire",\n  "arguments": {\n    "chemin": "a"\n  }\n}</tool_call>'
            )
        )

    def test_several_calls_in_a_row_are_accepted(self):
        self.assertTrue(self.grammar.accepts(call("lire", {"chemin": "a"}) + "\n" + call("heure", {})))

    def test_a_call_is_refused_when_it_cannot_be_read(self):
        refused = {
            "an unknown tool": call("effacer", {"chemin": "a"}),
            "a tool that is not offered": call("executer", {"commande": "ls"}),
            "a missing required argument": call("lire", {}),
            "a missing required argument of three": call("reserver", {"salle": "R", "personnes": 2}),
            "a number for a string": call("lire", {"chemin": 3}),
            "text for an integer": call("reserver", {"salle": "R", "personnes": "six", "jour": "mardi"}),
            "a decimal for an integer": call("reserver", {"salle": "R", "personnes": 2.5, "jour": "mardi"}),
            "a value outside the enumeration": call("reserver", {"salle": "R", "personnes": 2, "jour": "samedi"}),
            "a string for a list": call("reserver", {"salle": "R", "personnes": 2, "jour": "lundi", "options": "a"}),
            "a number for a boolean": call("reserver", {"salle": "R", "personnes": 2, "jour": "lundi", "visio": 1}),
            "a key the tool does not have": call("lire", {"chemin": "a", "force": True}),
            "arguments before the name": '<tool_call>{"arguments": {"chemin": "a"}, "name": "lire"}</tool_call>',
            "the arguments of another tool": call("lire", {"salle": "R"}),
            "a call that is not closed": '<tool_call>{"name": "lire", "arguments": {"chemin": "a"}}',
            "JSON that is not": '<tool_call>{"name": "lire", "arguments": {chemin: "a"}}</tool_call>',
            "a sentence around the call": "Je lis : " + call("lire", {"chemin": "a"}),
            "a sentence after the call": call("lire", {"chemin": "a"}) + " Voilà.",
            "an empty call": "<tool_call></tool_call>",
            "a call to a tool with the arguments of the wrong shape": '<tool_call>{"name": "lire", "arguments": []}</tool_call>',
        }
        for why, text in refused.items():
            with self.subTest(why=why):
                self.assertFalse(self.grammar.accepts(text))

    def test_a_text_answer_is_accepted(self):
        for text in ("Voici la réponse.", "42", "<b>gras</b> et du texte", "a\nb quote cité", "<t", "<tx>"):
            with self.subTest(text=text):
                self.assertTrue(self.grammar.accepts(text))

    def test_a_call_cannot_hide_in_an_answer(self):
        for text in (
            "Je lis : <tool_call>{pas du JSON}</tool_call>",
            "<<tool_call>{}</tool_call>",
            "Voilà <tool_call>",
            "<think>r</think><tool_call>x",
        ):
            with self.subTest(text=text):
                self.assertFalse(self.grammar.accepts(text))
        for text in (
            "a <tool_cal> b",
            "<tool_calls>",
            "if a < b and c < d",
            "List<String>",
            "<<",
            "x <tool_call",
            "<tool",
        ):
            with self.subTest(text=text):
                self.assertTrue(self.grammar.accepts(text), "only the tag itself is out")

    def test_an_answer_cannot_begin_like_a_call_that_is_not_one(self):
        self.assertFalse(self.grammar.accepts("<tool_call>pas du JSON</tool_call>"))
        self.assertFalse(self.grammar.accepts(""), "silence is not an answer")

    def test_a_thinking_may_come_first(self):
        self.assertTrue(self.grammar.accepts("<think>Il faut lire a < b ?</think>\n" + call("lire", {"chemin": "a"})))
        self.assertTrue(self.grammar.accepts("<think>réflexion</think>Voici."))
        self.assertFalse(
            self.grammar.accepts("<think>r</think>" + call("effacer", {})), "the call after it is checked too"
        )

    def test_the_grammar_follows_the_live_list_of_tools(self):
        without_read = Grammar(tool_grammar.build([BOOK, NO_ARGUMENTS]))
        self.assertFalse(without_read.accepts(call("lire", {"chemin": "a"})), "a disabled tool cannot be called")
        self.assertTrue(without_read.accepts(call("heure", {})))
        self.assertNotIn('"lire"', tool_grammar.build([BOOK, NO_ARGUMENTS]))
        self.assertTrue(Grammar(tool_grammar.build([READ])).accepts(call("lire", {"chemin": "a"})))

    def test_a_schema_it_cannot_follow_becomes_any_json_value(self):
        odd = {
            "type": "function",
            "function": {
                "name": "x",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "a": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
                        "b": {"$ref": "#/defs/b"},
                    },
                    "required": ["a", "b"],
                },
            },
        }
        grammar = Grammar(tool_grammar.build([odd]))
        self.assertTrue(grammar.accepts(call("x", {"a": 1, "b": {"c": [True]}})))
        self.assertTrue(grammar.accepts(call("x", {"a": "s", "b": None})))

    def test_nesting_is_followed_down_to_a_depth_then_any_value(self):
        deep = {"type": "string"}
        for _ in range(tool_grammar.MAX_DEPTH + 2):
            deep = {"type": "object", "properties": {"k": deep}, "required": ["k"]}
        tool = {"type": "function", "function": {"name": "d", "parameters": deep}}
        grammar = Grammar(tool_grammar.build([tool]))
        self.assertTrue(grammar.accepts(call("d", {"k": {"k": {"k": {"k": {"k": {"k": "x"}}}}}})))
        self.assertFalse(grammar.accepts(call("d", {"j": 1})), "the first levels are still followed")

    def test_names_are_written_as_a_gbnf_accepts_them(self):
        names = set(re.findall(r"^([^ ]+) ::=", self.text, re.M))
        for name in names:
            self.assertRegex(name, r"^[a-z][a-z0-9-]*$")
        self.assertNotIn("mcp__demo", " ".join(names), "a tool's name is only ever a literal, never a rule name")

    def test_a_name_with_a_quote_or_a_backslash_is_a_valid_literal(self):
        weird = {"type": "function", "function": {"name": 'a"b\\c', "parameters": {"type": "object"}}}
        grammar = Grammar(tool_grammar.build([weird]))
        self.assertTrue(grammar.accepts(call('a"b\\c', {})))


class WhenThereIsNoGrammar(unittest.TestCase):
    def test_no_tool_no_grammar(self):
        self.assertIsNone(tool_grammar.build([]))
        self.assertIsNone(tool_grammar.build(None))
        self.assertIsNone(
            tool_grammar.build([{"type": "function", "function": {"parameters": {}}}]), "a tool with no name"
        )

    def test_too_many_tools_or_too_big_a_grammar_is_not_sent(self):
        many = [
            {"type": "function", "function": {"name": f"t{i}", "parameters": {"type": "object"}}}
            for i in range(tool_grammar.MAX_TOOLS + 1)
        ]
        self.assertIsNone(tool_grammar.build(many))
        self.assertIsNotNone(tool_grammar.build(many[:-1]))
        with mock.patch.object(tool_grammar, "MAX_CHARS", 500):
            self.assertIsNone(tool_grammar.build(TOOLS))

    def test_it_applies_only_when_on_with_the_local_llama_cpp_and_tools(self):
        on = {"outils_grammaire": True, "moteur": "llamacpp", "machine": ""}
        self.assertTrue(tool_grammar.applies(on, TOOLS))
        self.assertFalse(tool_grammar.applies(dict(on, outils_grammaire=False), TOOLS), "off")
        self.assertFalse(tool_grammar.applies({"moteur": "llamacpp"}, TOOLS), "off by default")
        self.assertFalse(tool_grammar.applies(dict(on, moteur="ollama"), TOOLS), "not llama.cpp")
        self.assertFalse(tool_grammar.applies(dict(on, moteur="openai"), TOOLS), "an unknown server")
        self.assertFalse(tool_grammar.applies(dict(on, machine="m-1"), TOOLS), "a lent machine")
        self.assertFalse(tool_grammar.applies(on, []), "no tool")


class TheSetting(unittest.TestCase):
    def test_off_by_default_and_a_boolean(self):
        self.assertIs(_m.DEFAULT_SETTINGS["outils_grammaire"], False)
        before = _m.settings()
        self.addCleanup(_m.save_settings, {"outils_grammaire": before["outils_grammaire"]})
        _m.save_settings({"outils_grammaire": 1})
        self.assertIs(_m.settings()["outils_grammaire"], True)
        _m.save_settings({"outils_grammaire": ""})
        self.assertIs(_m.settings()["outils_grammaire"], False)

    def test_its_v1_name(self):
        from lutin.api_v1 import configuration

        self.assertEqual(configuration.SETTINGS["tool_grammar"], ("outils_grammaire", "boolean"))


# ----------------------------------------------------------------------------------------------- the request of a step


class Stub:
    """An engine for `_prepare_request`: it announces tools and holds a model in memory."""

    id = "stub"

    def model_capabilities(self, model):
        return ["tools"]

    def in_memory(self, model):
        return {}


class TheRequestOfAStep(unittest.TestCase):
    def prepare(self, **settings):
        r = dict(_m.settings(), modele="small", num_ctx=8192, reflexion=False, **settings)
        events = []
        msgs = [{"role": "system", "content": "Tu es Lutin."}, {"role": "user", "content": "Lis a.txt"}]
        ctx = {}
        with mock.patch.object(agent, "current_engine", lambda r=None: Stub()):
            body, _caps, flat = loop._prepare_request(
                {"id": "c", "messages": msgs[1:]},
                r,
                events.append,
                ctx,
                msgs,
                TOOLS,
                1,
                settings.pop("_last", False),
                "Lis a.txt",
            )
        return body, flat, ctx, events

    def test_by_default_the_request_is_what_it_was(self):
        body, flat, ctx, _events = self.prepare(moteur="llamacpp")
        self.assertNotIn("grammar", body)
        self.assertEqual([t["function"]["name"] for t in body["tools"]], [t["function"]["name"] for t in TOOLS])
        self.assertFalse(flat or ctx["outils_texte"])

    def test_on_with_llama_cpp_the_tools_go_in_the_instruction_with_a_grammar(self):
        body, flat, ctx, _events = self.prepare(moteur="llamacpp", outils_grammaire=True)
        self.assertEqual(body["grammar"], tool_grammar.build(TOOLS))
        self.assertNotIn("tools", body)
        self.assertTrue(
            flat and ctx["outils_texte"], "calls are read in the text, as for a model without announced tools"
        )
        system = body["messages"][0]["content"]
        for tool in TOOLS:
            self.assertIn(tool["function"]["name"], system)
        self.assertIn("<tool_call>", system)

    def test_on_with_another_engine_nothing_changes(self):
        body, flat, _ctx, _events = self.prepare(moteur="ollama", outils_grammaire=True)
        self.assertNotIn("grammar", body)
        self.assertIn("tools", body)
        self.assertFalse(flat)

    def test_the_first_step_says_so(self):
        r = dict(_m.settings(), modele="small", num_ctx=8192, reflexion=False, moteur="llamacpp", outils_grammaire=True)
        events = []
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "x"}]
        with (
            mock.patch.object(agent, "current_engine", lambda r=None: Stub()),
            mock.patch.object(loop, "route_request", lambda *a: False),
        ):
            loop._prepare_request({"id": "c", "messages": msgs[1:]}, r, events.append, {}, msgs, TOOLS, 0, False, "x")
        notices = [e["texte"] for e in events if e.get("type") == "info"]
        self.assertTrue(any("grammaire" in text for text in notices), notices)

    def test_the_last_step_has_no_tools_and_no_grammar(self):
        r = dict(_m.settings(), modele="small", num_ctx=8192, reflexion=False, moteur="llamacpp", outils_grammaire=True)
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "x"}]
        with mock.patch.object(agent, "current_engine", lambda r=None: Stub()):
            body, _caps, _flat = loop._prepare_request(
                {"id": "c", "messages": msgs[1:]}, r, lambda e: None, {}, msgs, TOOLS, 1, True, "x"
            )
        self.assertNotIn("grammar", body)
        self.assertNotIn("tools", body)

    def test_a_disabled_tool_is_not_in_the_grammar(self):
        r = dict(_m.settings(), modele="small", num_ctx=8192, reflexion=False, moteur="llamacpp", outils_grammaire=True)
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "x"}]
        with mock.patch.object(agent, "current_engine", lambda r=None: Stub()):
            body, _caps, _flat = loop._prepare_request(
                {"id": "c", "messages": msgs[1:]}, r, lambda e: None, {}, msgs, [BOOK], 1, False, "x"
            )
        self.assertNotIn('"lire"', body["grammar"])
        self.assertFalse(Grammar(body["grammar"]).accepts(call("lire", {"chemin": "a"})))


# ------------------------------------------------------------------------------------------------- what the server gets


class TheOpenAIRequest(unittest.TestCase):
    def test_the_grammar_is_forwarded_when_there_is_one(self):
        self.assertEqual(openai_engine.to_openai({"messages": [], "grammar": "root ::= x"})["grammar"], "root ::= x")

    def test_and_not_otherwise(self):
        for body in (
            {"messages": []},
            {"messages": [], "grammar": ""},
            {"messages": [], "grammar": None},
            {"messages": [], "grammar": {"a": 1}},
        ):
            self.assertNotIn("grammar", openai_engine.to_openai(body))


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class TheServerReceivesTheGrammar(unittest.TestCase):
    """llama.cpp, started by Lutin as a fake llama-server that writes down every request it gets."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-grammar-"))
        self.log = self.tmp / "bodies.jsonl"
        self.saved = dict(engines.CONTEXT)
        engines.CONTEXT.update(
            donnees=lambda: self.tmp, en_docker=lambda: False, hors_ligne=lambda: False, profil=lambda: None
        )
        self.engine = ml.LlamaCppEngine()
        self.addCleanup(self.stop)
        folder = self.engine.models_folder()
        folder.mkdir(parents=True)
        (folder / "un.gguf").write_bytes(b"GGUF")
        ml.configure("llamacpp", port=free_port(), variante_installee="cpu")

    def stop(self):
        self.engine.stop()
        engines.CONTEXT.clear()
        engines.CONTEXT.update(self.saved)

    def launch(self, command, **kwargs):
        return REAL_POPEN([sys.executable, FAKE_SERVER, *command[1:]], **kwargs)

    def sent(self, body):
        with (
            mock.patch.dict(os.environ, {"LUTIN_FAUX_BODIES": str(self.log)}),
            mock.patch.object(self.engine, "server_ready", lambda: Path("llama-server")),
            mock.patch.object(ml.subprocess, "Popen", self.launch),
            self.engine.chat_stream(body, 30) as events,
        ):
            list(events)
        lines = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        return [line for line in lines if "messages" in line][-1]

    def request(self, **settings):
        r = dict(_m.settings(), modele="un", num_ctx=4096, reflexion=False, moteur="llamacpp", **settings)
        msgs = [{"role": "system", "content": "Tu es Lutin."}, {"role": "user", "content": "Quelle heure est-il ?"}]
        with mock.patch.object(agent, "current_engine", lambda r=None: Stub()):
            body, _caps, _flat = loop._prepare_request(
                {"id": "c", "messages": msgs[1:]}, r, lambda e: None, {}, msgs, TOOLS, 1, False, "x"
            )
        return body

    def test_with_the_setting_on_the_server_gets_the_grammar_and_no_tools(self):
        received = self.sent(self.request(outils_grammaire=True))
        self.assertEqual(received["grammar"], tool_grammar.build(TOOLS))
        self.assertNotIn("tools", received)
        self.assertIn("lire", received["messages"][0]["content"])
        Grammar(received["grammar"])  # what arrived is a grammar the recognizer reads

    def test_with_the_setting_off_the_server_gets_the_tools_and_no_grammar(self):
        received = self.sent(self.request(outils_grammaire=False))
        self.assertNotIn("grammar", received)
        self.assertEqual([t["function"]["name"] for t in received["tools"]], [t["function"]["name"] for t in TOOLS])


# ------------------------------------------------------------------------------------- a server that refuses the grammar


class AServerThatRefusesTheGrammar(MC.Base):
    def run_call(self, engine, body):
        events = []
        r = {"modele": "small", "num_ctx": 4096}
        with (
            mock.patch.object(agent, "current_engine", lambda r=None: engine),
            mock.patch.object(_m, "AUTO_START", False),
        ):
            result = agent._call_model(
                {"id": "c", "messages": []},
                r,
                events.append,
                {},
                MC.InstantStop(),
                body,
                body["messages"],
                [],
                None,
                True,
            )
        return result, events

    def body(self):
        return {
            "model": "small",
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": True,
            "options": {"temperature": 0.7},
            "think": False,
            "grammar": "root ::= x",
        }

    def test_the_turn_goes_on_without_the_grammar(self):
        engine = MC.Scripted([MC.http_error(400, "error: failed to parse grammar"), [MC.chunk("Bonjour"), MC.done()]])
        result, events = self.run_call(engine, self.body())
        self.assertEqual(result[2], "Bonjour")
        self.assertEqual(len(engine.bodies), 2)
        self.assertIn("grammar", engine.bodies[0])
        self.assertNotIn("grammar", engine.bodies[1])
        self.assertTrue(any("grammaire" in e.get("texte", "") for e in events if e.get("type") == "info"))

    def test_another_error_does_not_drop_the_grammar(self):
        engine = MC.Scripted([MC.http_error(400, "bad option"), MC.http_error(400, "bad option")])
        result, _events = self.run_call(engine, self.body())
        self.assertFalse(result[0] if isinstance(result[0], bool) and result[0] else False)
        for sent in engine.bodies:
            self.assertIn("grammar", sent)


if __name__ == "__main__":
    unittest.main()
