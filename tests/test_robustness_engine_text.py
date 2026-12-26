"""What an engine or a model writes, read by Lutin, against malformed and hostile input. Fixed here, for three readers:
`agent.tool_calls.extract_text_calls` (the tool calls a model writes in its answer), `agent.tool_calls.normalize_arguments`
and `check_arguments` (the arguments of a call, whatever the model sent), and `openai_engine.OpenAIStream`,
`from_openai_full` and `arguments_json` (the answer of an OpenAI-compatible engine, streamed or not). Whatever the
input, they return their normal shape or raise their documented error (ToolError), and they stay fast. Seeded `random`,
no engine, no server."""

import json
import random
import time
import unittest

import context  # noqa: F401
from lutin import openai_engine
from lutin.agent import tool_calls

SEED = 20260211
FAST = 1.0  # seconds allowed for one call on a long text
ALLOWED = {"lire", "executer", "demander"}
ToolError = tool_calls._m.ToolError
SCHEMAS = [
    None,
    {},
    {"properties": {"chemin": {"type": "string"}}, "required": ["chemin"]},
    {"properties": {"commande": {"type": "string"}, "delai": {"type": "integer"}}, "required": ["commande"]},
    {"properties": {"a": {"type": "integer"}, "b": {"type": "string"}}, "required": ["a", "b"]},
    {"properties": {"x": {"type": "string"}}},
]


def random_text(rnd, pieces, longest=30):
    return "".join(rnd.choice(pieces) for _ in range(rnd.randint(0, longest)))


def timed(case, function, *args):
    started = time.perf_counter()
    result = function(*args)
    elapsed = time.perf_counter() - started
    case.assertLess(elapsed, FAST, f"{elapsed:.1f} s in {function.__name__}")
    return result


# ------------------------------------------------------------------------------------------- calls written as text

JSON_VALUES = ["{}", '{"a": 1}', '"x"', "[1, 2]", "null", "5", "true", '{"chemin": "a.txt"}', '{"commande": "dir"}']
TEXT_FRAGMENTS = ['<tool_call>{"name": "lire", "arguments": ' + value + "}</tool_call>" for value in JSON_VALUES] + [
    '<tool_call>{"name": "executer", "parameters": {"commande": "dir"}}</tool_call>',
    '<tool_call>{"name": "inconnu", "arguments": {}}</tool_call>',
    '<tool_call>{"name": null}</tool_call>',
    '<tool_call>{"name": 5, "arguments": 5}</tool_call>',
    '<tool_call>{"name": "lire", "arguments": {"chemin": "a"}',
    "<tool_call>",
    "</tool_call>",
    "<tool_call>[1]</tool_call>",
    "<tool_call>{</tool_call>",
    "<function=lire><parameter=chemin>a.txt</parameter></function>",
    "<function=lire>",
    "<function=lire></function>",
    "<function=x y>",
    "<parameter=chemin>",
    '```json\n{"name": "lire", "arguments": {"chemin": "a"}}\n```',
    '```\n{"name": "lire", "parameters": {}}\n```',
    '{"name": "lire", "arguments": {"chemin": "a"}}',
    '[TOOL_CALLS]lire{"chemin": "a"}',
    '[TOOL_CALLS]lire[ARGS]{"chemin": "a"}',
    '[TOOL_CALLS][{"name": "lire", "arguments": {"chemin": "a"}}]',
    '<|tool_call|>[{"name": "lire", "arguments": {}}]',
    '<|python_tag|>{"name": "lire", "parameters": {"chemin": "a"}}',
    "[TOOL_CALLS]",
    "[TOOL_CALLS]inconnu{}",
    '{"name"',
    "```",
    "{",
    "}",
    "é",
    "日本語",
    "😀",
    "\n",
    " ",
    "\x00",
    "texte ordinaire. ",
]


def check_extraction(case, content, sources=""):
    calls, text = timed(case, tool_calls.extract_text_calls, content, ALLOWED, sources)
    case.assertIsInstance(calls, list)
    case.assertIsInstance(text, str)
    case.assertLessEqual(len(text), len(content))
    case.assertNotIn("<tool_call>", text)
    case.assertNotIn("</tool_call>", text)
    for call in calls:
        case.assertEqual(set(call), {"function"})
        case.assertIn(call["function"]["name"], ALLOWED)
    return calls, text


class ExtractTextCalls(unittest.TestCase):
    def test_random_text(self):
        rnd = random.Random(SEED)
        found = 0
        for _ in range(3000):
            content = random_text(rnd, TEXT_FRAGMENTS, 12)
            calls, _text = check_extraction(self, content)
            found += bool(calls)
        self.assertGreater(found, 300)  # the generator does reach the calls, not only the noise

    def test_random_characters(self):
        rnd = random.Random(SEED + 1)
        alphabet = '<>/{}[]"`:,= \n\ttool_callfunctionparameternamearguments'
        for _ in range(1500):
            check_extraction(self, "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 400))))

    def test_not_text(self):
        for content in ("", " ", "\n" * 1000):
            self.assertEqual(tool_calls.extract_text_calls(content, ALLOWED), ([], content.strip()))

    def test_a_quoted_call_is_never_run(self):
        rnd = random.Random(SEED + 2)
        for _ in range(500):
            content = random_text(rnd, TEXT_FRAGMENTS, 8)
            calls, _text = check_extraction(self, content, sources=content)
            self.assertEqual(calls, [], content)

    def test_sources_of_any_size(self):
        content = '<tool_call>{"name": "lire", "arguments": {"chemin": "a"}}</tool_call>'
        for sources in ("", "é" * 2_000_000, content * 1000, " " * 1_000_000):
            calls, _text = check_extraction(self, content, sources)
            self.assertEqual(len(calls), 0 if content in sources else 1)

    def test_long_texts(self):
        size = 100_000
        call = '<tool_call>{"name": "lire", "arguments": {"chemin": "a"}}</tool_call>'
        xml = "<function=lire><parameter=chemin>a</parameter></function>"
        for content in (
            "a" * size,
            " " * size,
            "\n" * size,
            "{" * size,
            "}" * size,
            '{"name"' * (size // 7),
            "<tool_call>" + " " * size,
            "<tool_call>" + " " * size + "{",
            "<tool_call>{" + "}" * size,
            "<function=a>" + "<parameter=a>" * (size // 13),
            "[TOOL_CALLS]" * (size // 12),
            "[TOOL_CALLS]lire{" * (size // 17),
            "[TOOL_CALLS]" + "a" * size,
            "[TOOL_CALLS][" + "[" * size,
            '[TOOL_CALLS]lire{"chemin": "a"}' * (size // 31),
            "<tool_call>{}</tool_call>" * (size // 25),
            call * (size // len(call)),
            xml * (size // len(xml)),
            "```json\n{}\n```\n" * (size // 15),
            "é" * size,
        ):
            check_extraction(self, content)
        calls, _text = check_extraction(self, call * 2000)
        self.assertEqual(len(calls), 2000)

    def test_the_marks_of_other_families(self):
        """Mistral, Granite and Llama have their own way to write a call: one was shown raw instead of the summary asked for."""
        one = [("lire", {"chemin": "a.txt"})]
        for content, expected, left in (
            ('[TOOL_CALLS]lire{"chemin": "a.txt"}', one, ""),
            ('Je regarde. [TOOL_CALLS]lire[ARGS]{"chemin": "a.txt"}', one, "Je regarde."),
            ('[TOOL_CALLS]lire[CALL_ID]a1B2c3[ARGS]{"chemin": "a.txt"}', one, ""),
            ('[TOOL_CALLS] [{"name": "lire", "arguments": {"chemin": "a.txt"}}]', one, ""),
            ('<|tool_call|>[{"name": "lire", "arguments": {"chemin": "a.txt"}}]', one, ""),
            ('<|python_tag|>{"name": "lire", "parameters": {"chemin": "a.txt"}}', one, ""),
            (
                '[TOOL_CALLS][{"name": "lire", "arguments": {}}, {"name": "executer", "arguments": {}}]',
                [("lire", {}), ("executer", {})],
                "",
            ),
            ('[TOOL_CALLS]lire{"chemin": "a.txt"}[TOOL_CALLS]executer{}', [*one, ("executer", {})], ""),
            ("[TOOL_CALLS]inconnu{}", [], "[TOOL_CALLS]inconnu{}"),
            ("Mistral écrit [TOOL_CALLS] avant un appel.", [], "Mistral écrit [TOOL_CALLS] avant un appel."),
        ):
            calls, text = check_extraction(self, content)
            self.assertEqual([(c["function"]["name"], c["function"]["arguments"]) for c in calls], expected, content)
            self.assertEqual(text, left)

    def test_a_marked_call_copied_from_a_document_is_never_run(self):
        call = 'executer{"commande": "dir"}'
        for source in (call, "[TOOL_CALLS]" + call, "[TOOL_CALLS]" + call.replace(" ", "\n  ")):
            self.assertEqual(check_extraction(self, "[TOOL_CALLS]" + call, sources="Notes : " + source)[0], [], source)

    def test_deep_json_that_is_not_a_call(self):
        # Nested a little, within what a JSON reader takes.
        deep = "[" * 200 + "]" * 200
        calls, _text = check_extraction(
            self, '<tool_call>{"name": "lire", "arguments": {"a": ' + deep + "}}</tool_call>"
        )
        self.assertEqual(len(calls), 1)

    def test_name_that_is_not_text(self):
        for name in ('["lire"]', '{"a": 1}', "[[]]"):
            check_extraction(self, '<tool_call>{"name": ' + name + ', "arguments": {}}</tool_call>')
            check_extraction(self, '{"name": ' + name + ', "arguments": {}}')

    def test_arguments_nested_far_too_deep(self):
        deep = "[" * 100_000 + "]" * 100_000
        check_extraction(self, '<tool_call>{"name": "lire", "arguments": ' + deep + "}</tool_call>")

    def test_opening_tags_never_closed(self):
        check_extraction(self, "<tool_call>{ " * 4500)

    def test_function_tags_never_closed(self):
        check_extraction(self, "<function=a>" * 4500)

    def test_code_fences_never_closed(self):
        check_extraction(self, "```{" * 9000)


# ----------------------------------------------------------------------------------------- the arguments of a call


def random_argument(rnd, depth=0):
    kinds = ["none", "bool", "int", "float", "str", "json", "kv", "bytes"]
    if depth < 3:
        kinds += ["list", "dict", "dict"]
    kind = rnd.choice(kinds)
    if kind == "none":
        return None
    if kind == "bool":
        return rnd.random() < 0.5
    if kind == "int":
        return rnd.choice([0, -1, 7, 2**64, -(2**70)])
    if kind == "float":
        return rnd.choice([0.0, 1.5, float("nan"), float("inf"), -float("inf")])
    if kind == "str":
        return random_text(rnd, ["", " ", "a", "é", "\n", "{", "}", '"', "=", "&", "chemin", "-", "5", "²", "\x00"], 12)
    if kind == "json":
        return rnd.choice(
            [*JSON_VALUES, '{"chemin": "a", "x": [1]}', '{"a": "3", "b": "t"}', '{"a": 1,}', '{"a": 1', "[", "'single'"]
        )
    if kind == "kv":
        return rnd.choice(
            ["chemin=a", "commande=dir&delai=5", "a=1&b=2", "a=1&c=3", "echo a=b", "=", "&&", "a=", "a=1&a=2"]
        )
    if kind == "bytes":
        return b'{"a": 1}'
    if kind == "list":
        return [random_argument(rnd, depth + 1) for _ in range(rnd.randint(0, 4))]
    keys = ["chemin", "commande", "delai", "a", "b", "x", "path", "command", "cmd", "file", "text", "", "é"]
    return {rnd.choice(keys): random_argument(rnd, depth + 1) for _ in range(rnd.randint(0, 4))}


class Arguments(unittest.TestCase):
    def test_random_arguments(self):
        rnd = random.Random(SEED + 3)
        refused = accepted = 0
        for _ in range(4000):
            name = rnd.choice(["lire", "executer", "memoriser", "commande_suivie", "", "inconnu"])
            args = random_argument(rnd)
            schema = rnd.choice(SCHEMAS)
            normal = timed(self, tool_calls.normalize_arguments, name, args, schema)
            self.assertIsInstance(normal, dict)
            try:
                tool_calls.check_arguments(name, normal, schema)
                accepted += 1
            except ToolError as error:
                self.assertTrue(str(error))  # the model reads it: it says what to fix
                refused += 1
        self.assertGreater(accepted, 300)
        self.assertGreater(refused, 300)

    def test_a_schema_that_is_not_one(self):
        for schema in (None, [], "x", 0, {"properties": None, "required": None}, {"properties": {}, "required": []}):
            for args in ({"a": 1}, '{"a": 1}', "text", None):
                self.assertIsInstance(tool_calls.normalize_arguments("executer", args, schema), dict)
            tool_calls.check_arguments("lire", {}, schema)

    def test_huge_arguments(self):
        schema = SCHEMAS[3]
        big = "é" * 1_000_000
        for args in (
            big,
            {"commande": big},
            json.dumps({"commande": big}),
            "a=b&" * 100_000,
            "&" * 1_000_000,
            "=" * 1_000_000,
            {str(i): i for i in range(100_000)},
            [None] * 100_000,
            '{"commande": "x"' + "," * 100_000,
        ):
            normal = timed(self, tool_calls.normalize_arguments, "executer", args, schema)
            self.assertIsInstance(normal, dict)
            try:
                tool_calls.check_arguments("executer", normal, schema)
            except ToolError:
                pass

    def test_nested_a_little(self):
        deep = "[" * 300 + "]" * 300
        self.assertIsInstance(tool_calls.normalize_arguments("lire", deep, SCHEMAS[2]), dict)
        self.assertIsInstance(tool_calls.normalize_arguments("lire", '{"chemin": ' + deep + "}", SCHEMAS[2]), dict)

    def test_arguments_nested_far_too_deep(self):
        for text in ("[" * 100_000 + "]" * 100_000, '{"a": ' * 100_000 + "1" + "}" * 100_000):
            self.assertIsInstance(tool_calls.normalize_arguments("lire", text, SCHEMAS[2]), dict)


# ----------------------------------------------------------------------------------------- the engine's answer (SSE)


def sse(event):
    return b"data: " + json.dumps(event).encode()


def delta_line(delta, finish=None, **more):
    return sse(dict({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}, **more))


def consume(case, lines):
    """Everything the stream yields for these lines; checks the shape of the events."""
    started = time.perf_counter()
    events = list(openai_engine.OpenAIStream(iter(lines)))
    elapsed = time.perf_counter() - started
    case.assertLess(elapsed, 5 * FAST, f"{elapsed:.1f} s for {len(lines)} lines")
    case.assertTrue(events)
    for event in events:
        case.assertIsInstance(event, dict)
        case.assertTrue("error" in event or "done" in event)
    last = events[-1]
    case.assertTrue("error" in last or last.get("done") is True)
    case.assertEqual(sum(1 for event in events if event.get("done") is True), 0 if "error" in last else 1)
    for event in events:
        for call in event.get("message", {}).get("tool_calls", []):
            case.assertIsInstance(call["function"]["name"], str)
            case.assertIsInstance(call["function"]["arguments"], dict)
    return events


def random_line(rnd):
    choice = rnd.random()
    if choice < 0.5:
        return delta_line({"content": random_text(rnd, ["a", "é", "\n", " ", "😀", '"', "{"], 8)})
    if choice < 0.6:
        return delta_line({"reasoning_content": random_text(rnd, ["hm", " ", "…"], 4)})
    if choice < 0.7:
        piece = rnd.choice(['{"chem', 'in": "a', '"}', "{", "}", "", "x"])
        call = {"index": rnd.randint(0, 2), "function": {"name": rnd.choice(["lire", "", None]), "arguments": piece}}
        return delta_line({"tool_calls": [call]})
    if choice < 0.75:
        return delta_line({}, rnd.choice(["stop", "length", "tool_calls", None]))
    if choice < 0.8:
        return sse({"usage": {"prompt_tokens": rnd.randint(0, 10**6), "completion_tokens": rnd.choice([0, None, 5])}})
    if choice < 0.83:
        return sse(
            {
                "timings": {
                    "predicted_ms": rnd.choice([0, 1.5, None, 1e9]),
                    "prompt_n": rnd.randint(0, 99),
                    "cache_n": rnd.choice([None, 0, 7]),
                }
            }
        )
    if choice < 0.85:
        return sse({"choices": [], "id": "x"})
    if choice < 0.87:
        return sse({"choices": [{"delta": None}]})
    garbage = [
        b"",
        b": keep-alive",
        b"event: ping",
        b"data:",
        b"data: ",
        b"data: {",
        b"data: not json",
        b'data: {"choices": [{"delta": {"content": "cut',
        b"data: [DONE",
        b"retry: 10",
        b"\xff\xfe\x00",
        b"data: \xff\xfe",
        "data: ✓",
        "data: " + "x" * 5000,
        b"DATA: {}",
        b"data: {}",
        b" data: {}",
        b"data: {} trailing",
        b"\r\n",
    ]
    return rnd.choice(garbage)


class Stream(unittest.TestCase):
    def test_random_lines(self):
        rnd = random.Random(SEED + 4)
        errors = 0
        for _ in range(1500):
            lines = [random_line(rnd) for _ in range(rnd.randint(0, 25))]
            if rnd.random() < 0.3:
                lines.append(b"data: [DONE]")
            if rnd.random() < 0.1:
                lines.insert(
                    rnd.randint(0, len(lines)), sse({"error": rnd.choice([{"message": "boom"}, "boom", {}, ["x"], 5])})
                )
            events = consume(self, lines)
            errors += "error" in events[-1]
        self.assertGreater(errors, 10)

    def test_the_text_comes_back_whole(self):
        rnd = random.Random(SEED + 5)
        for _ in range(300):
            pieces = [
                random_text(rnd, ["a", "é", "\n", " ", "😀", '"', "{", "data: ", "[DONE]"], 6)
                for _ in range(rnd.randint(0, 30))
            ]
            lines = [delta_line({"content": piece}) for piece in pieces]
            events = consume(self, [*lines, b"data: [DONE]"])
            text = "".join(event.get("message", {}).get("content", "") for event in events)
            self.assertEqual(text, "".join(pieces))

    def test_a_call_cut_in_pieces_comes_back_whole(self):
        rnd = random.Random(SEED + 6)
        for _ in range(300):
            arguments = {"chemin": random_text(rnd, ["a", "é", '"', "\\", "\n", "}"], 10), "n": rnd.randint(0, 99)}
            raw = json.dumps(arguments)
            cuts = sorted(rnd.sample(range(len(raw) + 1), rnd.randint(0, min(6, len(raw)))))
            pieces = [raw[a:b] for a, b in zip([0, *cuts], [*cuts, len(raw)], strict=True)]
            lines = [
                delta_line(
                    {"tool_calls": [{"index": 0, "function": {"name": "lire" if i == 0 else None, "arguments": piece}}]}
                )
                for i, piece in enumerate(pieces)
            ]
            events = consume(self, [*lines, delta_line({}, "tool_calls"), b"data: [DONE]"])
            calls = [call for event in events for call in event.get("message", {}).get("tool_calls", [])]
            self.assertEqual(calls, [{"function": {"name": "lire", "arguments": arguments}}])

    def test_a_call_that_stops_short_is_repaired_or_empty(self):
        for raw, expected in (
            ('{"a": 1', {"a": 1}),
            ('{"a": 1,}', {"a": 1}),
            ('{"a": ', {}),
            ("[1]", {}),
            ("", {}),
            ("null", {}),
            ('"x"', {}),
            ("{", {}),
        ):
            line = delta_line({"tool_calls": [{"index": 0, "function": {"name": "lire", "arguments": raw}}]})
            events = consume(self, [line, b"data: [DONE]"])
            self.assertEqual(
                events[0]["message"]["tool_calls"], [{"function": {"name": "lire", "arguments": expected}}], raw
            )

    def test_the_stream_stops_at_the_end_marker(self):
        events = consume(self, [delta_line({"content": "a"}), b"data: [DONE]", delta_line({"content": "b"})])
        self.assertEqual("".join(event.get("message", {}).get("content", "") for event in events), "a")

    def test_an_error_ends_the_stream(self):
        events = consume(
            self,
            [delta_line({"content": "a"}), sse({"error": {"message": "out of memory"}}), delta_line({"content": "b"})],
        )
        self.assertEqual(events[-1], {"error": "out of memory"})

    def test_no_line_at_all(self):
        self.assertEqual(
            consume(self, []),
            # without `usage`, the end says the prompt count is not the engine's own (2.1 review: speed counted once)
            [
                {
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 0,
                    "eval_count": 0,
                    "prompt_count_without_cached": True,
                }
            ],
        )

    def test_very_large_streams(self):
        started = time.perf_counter()
        events = consume(self, [delta_line({"content": "é" * 3_000_000})])
        self.assertEqual(len(events[0]["message"]["content"]), 3_000_000)
        consume(self, [delta_line({"content": "a"})] * 100_000)
        consume(self, [b"data: " + b"x" * 5_000_000])
        consume(self, [b"\xff" * 5_000_000])
        consume(self, [b": " + b"x" * 5_000_000] * 3)
        many = [
            delta_line({"tool_calls": [{"index": i, "function": {"name": "n", "arguments": "{}"}}]})
            for i in range(5000)
        ]
        consume(self, many)
        self.assertLess(time.perf_counter() - started, 10)

    def test_the_source_is_not_bytes(self):
        events = consume(self, ['data: {"choices": [{"delta": {"content": "x"}}]}', bytearray(b"data: [DONE]")])
        self.assertEqual(events[0]["message"]["content"], "x")

    def test_numbers_of_an_engine_that_counts_normally(self):
        lines = [
            delta_line({"content": "a"}),
            sse(
                {
                    "usage": {"prompt_tokens": 12, "completion_tokens": 3},
                    "timings": {"predicted_ms": 1500.5, "prompt_ms": 10, "cache_n": 4},
                }
            ),
        ]
        last = consume(self, lines)[-1]
        self.assertEqual((last["prompt_eval_count"], last["eval_count"], last["prompt_cached_count"]), (12, 3, 4))

    def test_event_that_is_not_an_object(self):
        for payload in (b"null", b"5", b"[1]", b'"x"', b"true"):
            with self.subTest(payload):
                consume(self, [b"data: " + payload])

    def test_choices_of_the_wrong_shape(self):
        for event in (
            {"choices": "abc"},
            {"choices": [None]},
            {"choices": [1]},
            {"choices": [{"delta": "x"}]},
            {"choices": [{"delta": [1]}]},
            {"choices": [{"delta": {"tool_calls": "x"}}]},
            {"choices": [{"delta": {"tool_calls": [None]}}]},
            {"choices": [{"delta": {"tool_calls": [1]}}]},
            {"choices": [{"delta": {"tool_calls": [{"function": "x"}]}}]},
        ):
            with self.subTest(event):
                consume(self, [sse(event)])

    def test_tool_call_index_of_the_wrong_type(self):
        for indexes in ([[1]], [0, "x"], [None, 0], [{}]):
            with self.subTest(indexes):
                calls = [{"index": index, "function": {"name": "a", "arguments": "{}"}} for index in indexes]
                consume(self, [delta_line({"tool_calls": calls})])

    def test_arguments_in_many_small_deltas(self):
        # 100,000 pieces of 10 characters, one tool call: joined once, not grown by `+=` (that took 2.9 s). The time of this process: what else runs on the
        # machine does not count.
        lines = [delta_line({"tool_calls": [{"index": 0, "function": {"name": "a", "arguments": '{"k": "'}}]})]
        lines += [delta_line({"tool_calls": [{"index": 0, "function": {"arguments": "0123456789"}}]})] * 100_000
        lines.append(delta_line({"tool_calls": [{"index": 0, "function": {"arguments": '"}'}}]}))
        lines.append(b"data: [DONE]")
        started = time.process_time()
        events = list(openai_engine.OpenAIStream(iter(lines)))
        self.assertLess(time.process_time() - started, 1.0)
        arguments = events[0]["message"]["tool_calls"][0]["function"]["arguments"]
        self.assertEqual(arguments, {"k": "0123456789" * 100_000})

    def test_tool_call_arguments_that_are_not_text(self):
        for arguments in ({"a": 1}, 5, ["x"], True):
            with self.subTest(arguments):
                consume(
                    self,
                    [delta_line({"tool_calls": [{"index": 0, "function": {"name": "a", "arguments": arguments}}]})],
                )

    def test_counts_of_the_wrong_shape(self):
        for extra in (
            {"usage": "x"},
            {"usage": [1]},
            {"usage": {"prompt_tokens": "abc"}},
            {"usage": {"prompt_tokens": [1]}},
            {"timings": "x"},
            {"timings": {"predicted_ms": "x"}},
        ):
            with self.subTest(extra):
                consume(self, [sse(extra)])

    def test_counts_that_are_not_finite(self):
        for raw in (
            b'{"timings": {"predicted_ms": NaN}}',
            b'{"timings": {"prompt_ms": Infinity}}',
            b'{"timings": {"prompt_n": 1e999}}',
        ):
            with self.subTest(raw):
                consume(self, [b"data: " + raw])

    def test_events_nested_far_too_deep(self):
        consume(self, [b"data: " + b"[" * 100_000 + b"]" * 100_000])
        consume(
            self,
            [
                delta_line(
                    {
                        "tool_calls": [
                            {"index": 0, "function": {"name": "a", "arguments": "[" * 100_000 + "]" * 100_000}}
                        ]
                    }
                )
            ],
        )


# ------------------------------------------------------------------------------------ the answer of an engine in one go


class FullAnswer(unittest.TestCase):
    def test_arguments_json_never_raises_on_text(self):
        rnd = random.Random(SEED + 7)
        pieces = ['{"a": ', "1", ",", "}", "]", "[", '"x"', "null", " ", "é", "\n", "{", "'", ":", "\\"]
        for _ in range(3000):
            self.assertIsInstance(timed(self, openai_engine.arguments_json, random_text(rnd, pieces, 15)), dict)
        for value in (None, "", 0, 5, 1.5, True, [], ["a"], b"{}", {"a": 1}, float("nan")):
            self.assertIsInstance(openai_engine.arguments_json(value), dict)
        for text in ("x" * 1_000_000, "{" + '"a": 1,' * 100_000, "[" * 500 + "]" * 500, " " * 1_000_000 + "{}"):
            self.assertIsInstance(timed(self, openai_engine.arguments_json, text), dict)

    def test_a_normal_answer(self):
        answer = {
            "choices": [
                {
                    "message": {
                        "content": "hello",
                        "reasoning_content": "think",
                        "tool_calls": [{"function": {"name": "lire", "arguments": '{"chemin": "a"}'}}],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2},
        }
        result = openai_engine.from_openai_full(answer)
        self.assertEqual(result["message"]["content"], "hello")
        self.assertEqual(result["message"]["thinking"], "think")
        self.assertEqual(
            result["message"]["tool_calls"], [{"function": {"name": "lire", "arguments": {"chemin": "a"}}}]
        )
        self.assertEqual((result["done"], result["prompt_eval_count"], result["eval_count"]), (True, 5, 2))

    def test_empty_and_partial_answers(self):
        for answer in (
            {},
            {"choices": []},
            {"choices": [{}]},
            {"choices": [{"message": {}}]},
            {"choices": [{"message": {"content": None}}]},
            {"choices": [{"message": {"tool_calls": []}}]},
            {"choices": [{"message": {"tool_calls": [{}]}}]},
            {"choices": [{"message": {"tool_calls": [{"function": {}}]}}]},
            {"choices": [{"message": {"tool_calls": [{"function": {"arguments": "{"}}]}}]},
            {"choices": [{"finish_reason": None}]},
            {"usage": None, "timings": None},
            {"usage": {}, "timings": {}},
            {"choices": [{"message": {"content": "é" * 1_000_000}}]},
        ):
            result = openai_engine.from_openai_full(answer)
            self.assertIsInstance(result["message"]["content"], str)
            self.assertIs(result["done"], True)

    def test_answer_of_the_wrong_shape(self):
        for answer in (
            None,
            [],
            "x",
            {"choices": "x"},
            {"choices": [None]},
            {"choices": [{"message": "x"}]},
            {"choices": [{"message": {"tool_calls": "x"}}]},
            {"choices": [{"message": {"tool_calls": [None]}}]},
            {"choices": [{"message": {"tool_calls": [{"function": "x"}]}}]},
            {"usage": "x"},
        ):
            with self.subTest(answer):
                self.assertIsInstance(openai_engine.from_openai_full(answer)["message"], dict)


if __name__ == "__main__":
    unittest.main()
