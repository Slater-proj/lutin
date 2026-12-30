"""The online providers (ADR 0047), their prices and the month's budget (ADR 0050), against fake servers that speak each
provider's format. No real key, no real address: a provider is pointed at this machine and said to be on the Internet."""

import json
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar
from unittest import mock

import context  # noqa: F401

from lutin import core as _m
from lutin import (
    engines,
    gate,
    locality,
    offline,
    outbound_log,
    outbound_policy,
    outbound_preview,
    privacy_filter,
    turn_runner,
)
from lutin.agent import model_call
from lutin.providers import IDS, anthropic, base, budget, openai_like, prices

KEY = "test-key-not-a-real-one"
FAR = locality.INTERNET
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Reads",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
        },
    }
]
CLAUDE = {
    "id": "claude-opus-5-6",
    "display_name": "Claude Opus 5.6",
    "max_input_tokens": 1_000_000,
    "max_tokens": 128_000,
    "capabilities": {
        "image_input": {"supported": True},
        "structured_outputs": {"supported": True},
        "thinking": {"supported": True, "types": {"adaptive": {"supported": True}}},
        "effort": {"supported": True, "low": {"supported": True}},
    },
}
LISTS = {
    "/v1/models": {"data": [CLAUDE, {"id": "claude-old-1", "capabilities": None}], "has_more": False},
    "/openai/models": {
        "data": [{"id": "gpt-9"}, {"id": "gpt-9-2026-01-02"}, {"id": "gpt-9-audio"}, {"id": "whisper-1"}]
    },
    "/router/key": {"data": {"label": "x"}},
    "/router/models": {"data": []},
    "/mistral/models": {
        "data": [
            {
                "id": "mistral-small-9",
                "aliases": ["mistral-small-latest"],
                "max_context_length": 128000,
                "capabilities": {"completion_chat": True, "function_calling": True, "vision": False},
            },
            {"id": "mistral-embed", "capabilities": {"completion_chat": False}},
            {"id": "mistral-old", "capabilities": {"completion_chat": True}, "deprecation": "2026-01-01"},
        ]
    },
    "/gemini/models": {"data": [{"id": "models/gemini-9-flash"}, {"id": "models/gemini-9-flash-image"}]},
}
PUBLIC = [
    {
        "id": "openai/gpt-9",
        "name": "GPT 9",
        "context_length": 400000,
        "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
        "pricing": {"prompt": "0.000002", "completion": "0.00001", "input_cache_read": "0.0000002"},
        "top_provider": {"max_completion_tokens": 64000},
        "supported_parameters": ["tools", "reasoning"],
    },
    {
        "id": "google/gemini-9-flash",
        "pricing": {
            "prompt": "0.000001",
            "completion": "0.000004",
            "overrides": [{"min_prompt_tokens": 200000, "prompt": "0.000002", "completion": "0.000008"}],
        },
    },
    {"id": "mistralai/mistral-small-latest", "pricing": {"prompt": "0.0000001", "completion": "0.0000003"}},
    {"id": "maker/varies", "pricing": {"prompt": "-1", "completion": "-1"}},
]
LISTS["/router/models"]["data"] = PUBLIC


def claude_events(*blocks, stop="end_turn", usage=None):
    """The events of a streamed answer of the Messages API."""
    yield {"type": "message_start", "message": {"usage": {"input_tokens": 100, "cache_read_input_tokens": 900}}}
    for index, (block, deltas) in enumerate(blocks):
        yield {"type": "content_block_start", "index": index, "content_block": block}
        for delta in deltas:
            yield {"type": "content_block_delta", "index": index, "delta": delta}
        yield {"type": "content_block_stop", "index": index}
    yield {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": usage or {"output_tokens": 50}}
    yield {"type": "message_stop"}


def text_block(*pieces):
    return ({"type": "text", "text": ""}, [{"type": "text_delta", "text": piece} for piece in pieces])


class Provider(BaseHTTPRequestHandler):
    """Every provider at once: the path says which. Keeps what it receives; `answer` is what it says next."""

    received: ClassVar[list] = []
    asked: ClassVar[list] = []
    events: ClassVar[list] = []
    whole: ClassVar[dict] = {}
    code = 200

    def log_message(self, *args):
        pass

    def _json(self, value, code=200):
        data = json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        type(self).asked.append((path, self.headers))
        given = self.headers.get("x-api-key") or self.headers.get("Authorization", "").removeprefix("Bearer ")
        if given != KEY:
            self._json({"error": {"message": "bad key"}}, 401)
        else:
            self._json(LISTS[path])

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        type(self).received.append((self.path, body, dict(self.headers)))
        if self.code == 302:
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
        elif self.code != 200:
            self._json({"error": {"message": "refused"}}, self.code)
        elif not body.get("stream"):
            self._json(self.whole)
        else:
            self.send_response(200)
            self.end_headers()
            try:
                for event in self.events:
                    self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
            except OSError:
                pass  # a test that stops the answer


PATHS = {
    "anthropic": "/v1",
    "openai_online": "/openai",
    "openrouter": "/router",
    "mistral": "/mistral",
    "gemini": "/gemini",
}


class Base(unittest.TestCase):
    def setUp(self):
        Provider.received, Provider.asked, Provider.events, Provider.whole, Provider.code = [], [], [], {}, 200
        server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = str(server.server_address[1])
        self.offline = False
        real = locality.of
        patches = [
            mock.patch.object(locality, "of", lambda a, **k: FAR if port in str(a) else real(a, **k)),
            mock.patch.dict(engines.CONTEXT, {"hors_ligne": lambda: self.offline}),
        ]
        for ident in IDS:
            engine = engines.ENGINES[ident]
            patches.append(mock.patch.object(type(engine), "base", f"http://127.0.0.1:{port}{PATHS[ident]}"))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        for name in (budget.FILE, budget.SPENDING, prices.TYPED_FILE, "moteurs.json"):
            (_m.DATA / name).unlink(missing_ok=True)
        outbound_policy.put("open", local_network=False, internet=True)
        self.public_list(PUBLIC)
        for ident in IDS:
            engines.ENGINES[ident].set_key("")

    def public_list(self, entries):
        path = _m.DATA / "cache" / prices.LIST_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"data": entries}), encoding="utf-8")
        prices._READ["stamp"] = None

    def engine(self, ident):
        engine = engines.ENGINES[ident]
        engine.set_key(KEY)
        engine.forget_list()
        return engine

    def origin(self, project="open", **more):
        return gate.Origin(project, gate.CONVERSATION, more.pop("conversation", "c0a1b2c3"), **more)

    def ask(self, engine, model, text="hello", **more):
        body = {"model": model, "messages": [{"role": "user", "content": text}], "options": {}}
        return gate.chat(engine, dict(body, **more), 10, self.origin())


class TheKeyAndTheModels(Base):
    def test_nothing_is_asked_without_a_key(self):
        for ident in IDS:
            engine = engines.ENGINES[ident]
            self.assertEqual(engine.models(), {"actif": False, "installes": [], "tailles": {}})
            self.assertFalse(engine.status()["installe"])
        self.assertEqual(Provider.asked, [])

    def test_the_key_is_not_in_the_settings_file(self):
        self.engine("anthropic")
        self.assertNotIn(KEY, (_m.DATA / "moteurs.json").read_text(encoding="utf-8"))
        self.assertEqual(engines.ENGINES["anthropic"].api_key(), KEY)

    def test_each_list_keeps_what_chats(self):
        expected = {
            "anthropic": ["claude-opus-5-6", "claude-old-1"],
            "openai_online": ["gpt-9", "gpt-9-2026-01-02"],
            "openrouter": [entry["id"] for entry in PUBLIC],
            "mistral": ["mistral-small-9"],
            "gemini": ["gemini-9-flash"],
        }
        for ident, names in expected.items():
            with self.subTest(ident):
                self.assertEqual([entry["id"] for entry in self.engine(ident).catalogue()], names)

    def test_the_list_is_asked_once(self):
        engine = self.engine("anthropic")
        for _ in range(5):
            engine.models()
            engine.status()
            engine.model_capabilities("claude-opus-5-6")
        self.assertEqual(len(Provider.asked), 1)
        self.assertEqual(Provider.asked[0][1]["anthropic-version"], anthropic.VERSION)

    def test_only_the_chosen_models_fill_the_menus(self):
        engine = self.engine("openai_online")
        self.assertEqual(engine.models()["installes"], [])
        engine.choose(["gpt-9"])
        self.assertEqual(engine.models(), {"actif": True, "installes": ["gpt-9"], "tailles": {}})
        with self.assertRaises(ValueError):
            engine.choose(["whisper-1"])

    def test_capabilities_and_window_come_from_the_lists(self):
        claude = self.engine("anthropic")
        self.assertEqual(claude.model_capabilities("claude-opus-5-6"), {"tools", "vision", "thinking"})
        self.assertEqual(claude.window_limit("claude-opus-5-6"), 1_000_000)
        gpt = self.engine("openai_online")
        self.assertEqual(gpt.model_capabilities("gpt-9-2026-01-02"), {"tools", "vision", "thinking"})
        self.assertIsNone(self.engine("gemini").window_limit("gemini-9-flash"), "not said, not invented")

    def test_a_refused_key_says_so_and_is_not_asked_again_at_once(self):
        engine = engines.ENGINES["mistral"]
        engine.set_key("another")
        self.assertFalse(engine.is_active())
        self.assertIn("Mistral", engine.error())
        self.assertEqual(len(Provider.asked), 1)

    def test_strict_offline_mode_asks_nothing(self):
        engine = self.engine("mistral")
        self.offline = True
        self.assertFalse(engine.is_active())
        self.assertEqual(Provider.asked, [])

    def test_a_redirection_does_not_carry_the_key_away(self):
        engine = self.engine("anthropic")
        budget.put(10)
        Provider.code = 302
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.ask(engine, "claude-opus-5-6")
        caught.exception.close()
        self.assertEqual([path for path, *_ in Provider.received], ["/v1/messages"])


class ThePrices(Base):
    def test_where_each_price_comes_from(self):
        self.assertEqual(prices.of("anthropic", "claude-opus-5-6")["source"], prices.ANTHROPIC)
        self.assertEqual(prices.of("anthropic", "claude-haiku-4-5-20251001")["output"], 5)
        listed = prices.of("openai_online", "gpt-9-2026-01-02")
        self.assertEqual((listed["input"], listed["output"], listed["source"]), (2, 10, prices.OPENROUTER))
        self.assertAlmostEqual(self.engine("mistral").catalogue()[0]["price"]["output"], 0.3)

    def test_a_price_nobody_gave_is_unknown(self):
        for provider, model in (("anthropic", "claude-9"), ("openai_online", "gpt-10"), ("openrouter", "maker/varies")):
            self.assertIsNone(prices.of(provider, model))

    def test_the_persons_price_wins_and_can_be_forgotten(self):
        prices.put("anthropic", "claude-opus-5-6", 1, 2)
        self.assertEqual(prices.of("anthropic", "claude-opus-5-6")["source"], prices.PERSON)
        prices.put("anthropic", "claude-opus-5-6", None, None)
        self.assertEqual(prices.of("anthropic", "claude-opus-5-6")["source"], prices.ANTHROPIC)
        for bad in ((True, 1), ("x", 1), (-1, 1), (float("nan"), 1), (1, None)):
            with self.subTest(bad), self.assertRaises(ValueError):
                prices.put("anthropic", "m", *bad)

    def test_the_cost_counts_the_cache_and_the_long_requests(self):
        price = prices.of("anthropic", "claude-opus-5-6")
        self.assertAlmostEqual(prices.cost(price, 1_000_000, 0), 4)
        self.assertAlmostEqual(prices.cost(price, 1_000_000, 1_000_000, cached=1_000_000), 20.2)
        self.assertAlmostEqual(prices.cost(price, 1_000_000, 0, cached=500_000, stored=500_000), 0.1 + 2.5)
        flash = prices.of("gemini", "gemini-9-flash")
        self.assertAlmostEqual(prices.cost(flash, 100_000, 0), 0.1)
        self.assertAlmostEqual(prices.cost(flash, 300_000, 0), 0.6)

    def test_reading_the_list_again(self):
        class Reply:
            def __init__(self, raw):
                self.raw = raw

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, _limit):
                return self.raw

        entry = dict(PUBLIC[0], id="openai/gpt-11", description="long")
        prices.refresh(lambda request, timeout: Reply(json.dumps({"data": [entry]}).encode()))
        self.assertEqual(prices.of("openai_online", "gpt-11")["input"], 2)
        self.assertNotIn("description", prices.public_list()["openai/gpt-11"])
        for raw in (b"no", b"{}", b'{"data": []}'):
            with self.subTest(raw), self.assertRaises(ValueError):
                prices.refresh(lambda request, timeout, raw=raw: Reply(raw))
        self.assertIsNotNone(prices.of("openai_online", "gpt-11"), "a failure keeps the list already read")
        with mock.patch.object(offline, "is_active", return_value=True), self.assertRaises(ValueError):
            prices.refresh(lambda *_, **__: self.fail("asked in offline mode"))


class TheBudget(Base):
    WHOLE: ClassVar[dict] = {
        "content": [{"type": "text", "text": "hi"}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000},
    }

    def setUp(self):
        super().setUp()
        self.claude = self.engine("anthropic")
        Provider.whole = self.WHOLE

    def refused(self, *arguments, **more):
        with self.assertRaises(gate.Refused) as caught:
            self.ask(*arguments, **more)
        self.assertEqual(Provider.received, [], "nothing left")
        return caught.exception

    def test_no_budget_no_send(self):
        self.assertEqual(self.refused(self.claude, "claude-opus-5-6").rule, gate.BUDGET)
        self.assertEqual(budget.state()["state"], budget.MISSING)

    def test_no_price_no_send(self):
        budget.put(10)
        error = self.refused(self.claude, "claude-9")
        self.assertEqual(error.rule, gate.PRICE)
        self.assertIn("claude-9", str(error))

    def test_what_was_spent_is_counted_and_a_reached_budget_blocks(self):
        budget.put(7)
        self.ask(self.claude, "claude-opus-5-6")
        state = budget.state()
        self.assertAlmostEqual(state["spent"], 6)  # 1 M read at 4 $, 0.1 M written at 20 $
        self.assertEqual(state["state"], budget.ALERTED)
        self.assertEqual(state["projects"]["open"]["sends"], 1)
        self.assertAlmostEqual(outbound_log.entries(1)[0]["cost"], 6)
        self.ask(self.claude, "claude-opus-5-6")
        self.assertEqual(budget.state()["state"], budget.REACHED)
        Provider.received = []
        self.assertIn("il reste 0,00 $ sur les 7,00 $", str(self.refused(self.claude, "claude-opus-5-6")))

    def test_what_claude_puts_in_its_cache_is_counted_at_its_price(self):
        budget.put(100)
        usage = {"input_tokens": 0, "cache_creation_input_tokens": 1_000_000, "output_tokens": 0}
        Provider.whole = dict(self.WHOLE, usage=usage)
        self.ask(self.claude, "claude-opus-5-6")
        self.assertAlmostEqual(budget.state()["spent"], 5)  # 1 M at 4 $, and a quarter more to be kept
        body = {"model": "claude-opus-5-6", "messages": [{"role": "user", "content": "b" * 300_000}], "options": {}}
        ready = gate._ready(self.claude, self.origin(), FAR, "chat", body)
        least = prices.cost(ready.price, ready.read, base.ANSWER_MAX) + ready.read * 4 * 0.25 / 1e6
        self.assertAlmostEqual(ready.estimate, least, msg="the reservation counts it too")

    def test_a_smaller_budget_for_one_provider(self):
        budget.put(100, {"anthropic": 0.01})
        self.refused(self.claude, "claude-opus-5-6")
        budget.put(100, {})
        self.ask(self.claude, "claude-opus-5-6")

    def test_a_task_stops_at_its_own_limit_until_the_person_asks_again(self):
        budget.put(100, task=10)
        self.ask(self.claude, "claude-opus-5-6")  # 6 $
        Provider.received = []
        error = self.refused(self.claude, "claude-opus-5-6", text="x" * 4_000_000)  # 4 $ to read, before any answer
        self.assertEqual(error.rule, gate.BUDGET)
        self.assertIn("6,00", str(error), "what this task has spent")
        budget.new_task("c0a1b2c3")
        self.ask(self.claude, "claude-opus-5-6", text="x" * 4_000_000)
        self.assertAlmostEqual(budget.state()["spent"], 12, msg="the month forgets nothing")

    def test_a_task_does_not_count_the_other_conversations(self):
        budget.put(100, task=5)
        for number, conversation in enumerate(("a", "b", "")):
            budget.reserve(f"id{number}", "anthropic", 4, conversation)
        with self.assertRaises(budget.Exceeded):
            budget.reserve("id3", "anthropic", 4, "a")  # the first is under way: it counts too
        budget.settle("id0", "anthropic", "", 0.5)
        budget.reserve("id4", "anthropic", 4, "a")
        for number in range(5, 9):
            budget.reserve(f"id{number}", "anthropic", 4)  # what belongs to no conversation has the month's limit only

    def test_a_request_dearer_than_the_limit_of_a_task_says_so(self):
        budget.put(100, task=1)
        self.assertIn("à elle seule", str(self.refused(self.claude, "claude-opus-5-6", text="x" * 4_000_000)))

    def test_the_limit_of_a_task_is_kept_unless_it_is_given(self):
        budget.put(100, task=2)
        budget.put(50)
        self.assertEqual(budget.get()["task"], 2)
        self.assertEqual(budget.state()["task_budget"], 2)
        budget.put(50, task=None)
        self.assertIsNone(budget.get()["task"])
        with self.assertRaises(ValueError):
            budget.put(50, task=-1)

    def test_only_so_many_tasks_are_remembered(self):
        budget.put(100)
        with mock.patch.object(budget, "TASKS_KEPT", 2):
            for name in ("a", "b", "a", "c"):
                budget.reserve(name, "anthropic", 1, name)
                budget.settle(name, "anthropic", "", 1)
        kept = budget._spending()[budget.month_now()]["tasks"]
        self.assertEqual(kept, {"a": 2, "c": 1}, "the one that has not moved for the longest leaves")

    def test_a_message_starts_a_task_and_the_next_turn_of_a_mission_goes_on_with_it(self):
        seat = turn_runner.Seat({"id": "c0a1b2c3"}, threading.Event())
        with mock.patch.object(_m, "turn"), mock.patch.object(budget, "new_task") as started:
            for identity in ("mission", "goal"):
                seat.run("go on", lambda event: None, identity=identity)
            self.assertEqual(started.call_count, 0)
            seat.run("hello", lambda event: None)
            seat.run("hello", lambda event: None, identity="telegram")
        self.assertEqual(started.call_count, 2)

    def test_clearing_the_log_does_not_give_the_money_back(self):
        budget.put(7)
        self.ask(self.claude, "claude-opus-5-6")
        outbound_log.clear()
        self.assertAlmostEqual(budget.state()["spent"], 6)

    def test_a_refused_request_costs_nothing(self):
        budget.put(10)
        Provider.code = 400
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.ask(self.claude, "claude-opus-5-6")
        caught.exception.close()
        self.assertEqual(budget.state()["spent"], 0)

    def test_a_crash_leaves_the_estimate_counted(self):
        budget.put(10)
        budget.reserve("20261223-101010-aaaaaaaa", "anthropic", 4)
        self.assertEqual(budget.state()["spent"], 4)
        with self.assertRaises(budget.Exceeded):
            budget.reserve("20261223-101010-bbbbbbbb", "anthropic", 7)
        budget.settle("20261223-101010-aaaaaaaa", "anthropic", "", 1)
        self.assertEqual(budget.state()["spent"], 1)

    def test_two_requests_at_once_do_not_pass_together(self):
        budget.put(1)
        passed, refused = [], []

        def one(number):
            try:
                budget.reserve(f"id{number}", "anthropic", 0.4)
                passed.append(number)
            except budget.Exceeded:
                refused.append(number)

        threads = [threading.Thread(target=one, args=(number,)) for number in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual((len(passed), len(refused)), (2, 6))

    def test_a_new_month_starts_at_zero(self):
        budget.put(10)
        with mock.patch.object(budget, "month_now", return_value="2026-01"):
            budget.reserve("a", "anthropic", 3)
        with mock.patch.object(budget, "month_now", return_value="2026-02"):
            budget.settle("a", "anthropic", "", 2)
            state = budget.state()
        self.assertEqual(state["spent"], 0)
        self.assertEqual(state["months"], [{"month": "2026-01", "spent": 2}])

    def test_a_file_that_does_not_read_sends_nothing_and_loses_nothing(self):
        budget.put(10)
        (_m.DATA / budget.SPENDING).write_text("{ damaged", encoding="utf-8")
        self.assertEqual(self.refused(self.claude, "claude-opus-5-6").rule, gate.BUDGET)
        self.assertEqual((_m.DATA / budget.SPENDING).read_text(encoding="utf-8"), "{ damaged")

    def test_bad_amounts(self):
        for bad in (0, -1, True, "10", float("inf"), 1e9):
            with self.subTest(bad), self.assertRaises(ValueError):
                budget.put(bad)

    def test_a_stopped_answer_is_counted_from_what_came(self):
        budget.put(10)
        Provider.events = [*claude_events(text_block("a" * 3000))]
        body = {"model": "claude-opus-5-6", "messages": [{"role": "user", "content": "b" * 3000}], "options": {}}
        with gate.chat_stream(self.claude, body, 10, self.origin()) as stream:
            next(iter(stream))
        entry = outbound_log.entries(1)[0]
        self.assertEqual(entry["status"], outbound_log.STOPPED)
        self.assertGreaterEqual(entry["tokens_in"], 1000)
        self.assertEqual(entry["tokens_out"], 1000)
        self.assertGreater(entry["cost"], 0)


class Claude(Base):
    def setUp(self):
        super().setUp()
        self.claude = self.engine("anthropic")
        budget.put(100)

    def wire(self, messages, **more):
        return self.claude.wire(
            "chat_stream", {"model": "claude-opus-5-6", "messages": messages, "options": {}, **more}
        )

    def stream(self, *events, **more):
        Provider.events = list(events)
        body = {"model": "claude-opus-5-6", "messages": [{"role": "user", "content": "hello"}], "options": {}, **more}
        with gate.chat_stream(self.claude, body, 10, self.origin()) as stream:
            return list(stream)

    def test_the_request(self):
        sent = self.wire(
            [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi", "images": ["iVBORw0KGgo="]}],
            tools=TOOLS,
            options={"temperature": 0.3, "top_p": 0.9, "num_ctx": 8192, "seed": 1},
        )
        self.assertEqual(sent["system"], "Be brief.")
        self.assertEqual(sent["messages"][0]["content"][0]["source"]["media_type"], "image/png")
        self.assertEqual(sent["tools"][0]["input_schema"], TOOLS[0]["function"]["parameters"])
        self.assertEqual(sent["thinking"], {"type": "adaptive", "display": "summarized"})
        self.assertEqual(sent["max_tokens"], base.ANSWER_MAX)
        self.assertFalse({"temperature", "top_p", "top_k", "seed", "options"} & set(sent))

    def test_no_reflection_is_the_lowest_effort_with_room_for_it(self):
        sent = self.wire([{"role": "user", "content": "title?"}], think=False, options={"num_predict": 40})
        self.assertEqual(sent["output_config"]["effort"], "low")
        self.assertEqual(sent["max_tokens"], 40 + anthropic.THINKING_ROOM)

    def test_the_turns_of_a_conversation_with_tools(self):
        call = {"function": {"name": "read_file", "arguments": {"path": "a"}}}
        turns = self.wire(
            [
                {"role": "user", "content": "read"},
                {"role": "assistant", "content": "", "tool_calls": [call, call]},
                {"role": "tool", "tool_name": "read_file", "content": "A"},
                {"role": "tool", "tool_name": "read_file", "content": ""},
                {"role": "system", "content": "a reminder"},
                {"role": "assistant", "content": "ok", "tool_calls": [call]},
                {"role": "user", "content": "stop"},
                {"role": "assistant", "content": "done"},
            ]
        )["messages"]
        self.assertEqual([turn["role"] for turn in turns], ["user", "assistant"] * 3 + ["user"])
        results = turns[2]["content"]
        self.assertEqual([block["type"] for block in results], ["tool_result", "tool_result", "text"])
        self.assertEqual(
            [block["tool_use_id"] for block in results[:2]], [block["id"] for block in turns[1]["content"]]
        )
        self.assertEqual(turns[4]["content"][0]["type"], "tool_result", "a call that was cut has a result all the same")
        texts = [block.get("text", "x") for turn in turns for block in turn["content"]]
        self.assertTrue(all(text.strip() for text in texts), "an empty text is refused by the API")

    def test_a_conversation_whose_start_was_removed(self):
        turns = self.wire([{"role": "tool", "tool_name": "x", "content": "R"}, {"role": "assistant", "content": "a"}])
        self.assertEqual([turn["role"] for turn in turns["messages"]], ["user", "assistant", "user"])
        turns = self.wire([{"role": "assistant", "content": "a"}, {"role": "user", "content": "b"}])
        self.assertEqual(turns["messages"][0]["role"], "user")

    def test_a_schema_the_api_takes(self):
        schema = {
            "type": "object",
            "properties": {
                "n": {"type": "integer", "minimum": 1},
                "l": {"type": "array", "items": {"type": "string", "maxLength": 3}},
            },
            "required": ["n"],
        }
        plain = self.wire([{"role": "user", "content": "x"}], format=schema)["output_config"]["format"]["schema"]
        self.assertEqual(plain["properties"]["n"], {"type": "integer"})
        self.assertIs(plain["additionalProperties"], False)
        self.assertIsNone(anthropic.plain_schema({"type": "object", "additionalProperties": {"type": "string"}}))

    def test_the_stream(self):
        thinking = ({"type": "thinking", "thinking": ""}, [{"type": "thinking_delta", "thinking": "hmm"}])
        tool = (
            {"type": "tool_use", "id": "t", "name": "read_file", "input": {}},
            [{"type": "input_json_delta", "partial_json": piece} for piece in ('{"pa', 'th": "a"}')],
        )
        events = self.stream(*claude_events(thinking, text_block("he", "llo"), tool, stop="tool_use"))
        self.assertEqual("".join(e.get("message", {}).get("thinking", "") for e in events), "hmm")
        self.assertEqual("".join(e.get("message", {}).get("content", "") for e in events), "hello")
        self.assertEqual(
            events[-2]["message"]["tool_calls"], [{"function": {"name": "read_file", "arguments": {"path": "a"}}}]
        )
        self.assertEqual(
            {key: events[-1][key] for key in ("done_reason", "prompt_eval_count", "eval_count", "prompt_cached_count")},
            {"done_reason": "stop", "prompt_eval_count": 1000, "eval_count": 50, "prompt_cached_count": 900},
        )

    def test_a_tool_call_cut_by_the_length_is_not_run(self):
        tool = (
            {"type": "tool_use", "id": "t", "name": "read_file"},
            [{"type": "input_json_delta", "partial_json": '{"p'}],
        )
        events = self.stream(*claude_events(tool, stop="max_tokens"))
        self.assertFalse([e for e in events if (e.get("message") or {}).get("tool_calls")])
        self.assertEqual(events[-1]["done_reason"], "length")
        self.assertIs(events[-1]["cut_calls"], True)

    def test_an_answer_cut_by_the_network_is_an_error_and_its_half_call_is_dropped(self):
        tool = (
            {"type": "tool_use", "id": "t", "name": "read_file"},
            [{"type": "input_json_delta", "partial_json": '{"path": "a"'}],
        )
        events = self.stream(*list(claude_events(text_block("I read"), tool))[:-3])
        self.assertEqual("".join(e.get("message", {}).get("content", "") for e in events), "I read")
        self.assertFalse([e for e in events if (e.get("message") or {}).get("tool_calls")])
        self.assertTrue(events[-1]["error"] and events[-1]["cut"])
        entry = outbound_log.entries(1)[0]
        self.assertEqual(entry["status"], outbound_log.STOPPED)
        self.assertGreater(entry["cost"], 0, "what came is counted")

    def test_a_refusal_and_an_error_are_said(self):
        self.assertIn("error", self.stream(*claude_events(stop="refusal"))[-1])
        self.assertGreater(budget.state()["spent"], 0, "a refusal is billed")
        self.assertEqual(self.stream({"type": "error", "error": {"message": "Overloaded"}})[-1]["error"], "Overloaded")


class TheOthers(Base):
    def wire(self, ident, model, **more):
        return self.engine(ident).wire(
            "chat_stream",
            {
                "model": model,
                "messages": [{"role": "user", "content": "hi"}],
                "options": {"temperature": 0.3, "top_k": 5, "seed": 7, "repeat_penalty": 1.1},
                **more,
            },
        )

    def test_each_one_gets_only_what_it_takes(self):
        common = {"model", "messages", "stream"}
        expected = {
            "openai_online": common | {"max_completion_tokens", "stream_options"},
            "openrouter": common | {"max_tokens", "stream_options", "temperature", "top_k", "seed"},
            "mistral": common | {"max_tokens", "temperature", "random_seed"},
            "gemini": common | {"max_tokens", "stream_options", "temperature"},
        }
        for ident, fields in expected.items():
            with self.subTest(ident):
                self.assertEqual(set(self.wire(ident, "m")), fields)

    def test_mistral_gets_tool_call_ids_of_the_form_it_takes(self):
        call = {"function": {"name": "read_file", "arguments": {}}}
        messages = [
            {"role": "assistant", "content": "", "tool_calls": [call, call]},
            {"role": "tool", "content": "A"},
            {"role": "tool", "content": "B"},
            {"role": "assistant", "content": "", "tool_calls": [call]},
            {"role": "tool", "content": "C"},
        ]
        sent = self.wire("mistral", "m", messages=messages)["messages"]
        asked = [one["id"] for message in sent for one in message.get("tool_calls", [])]
        self.assertEqual(asked, [message["tool_call_id"] for message in sent if message["role"] == "tool"])
        self.assertEqual(len(set(asked)), 3)
        for ident in asked:
            self.assertRegex(ident, r"^[a-zA-Z0-9]{9}$")

    def test_the_longest_answer_stays_within_the_models_own(self):
        self.assertEqual(
            self.wire("openai_online", "gpt-9", options={"num_predict": 999_999})["max_completion_tokens"], 64000
        )

    def test_gemini_gets_the_signature_of_its_calls_back(self):
        extra = {"google": {"thought_signature": "abc"}}
        piece = {"index": 0, "function": {"name": "read_file", "arguments": "{}"}, "extra_content": extra}
        Provider.events = [
            {"choices": [{"delta": {"tool_calls": [piece]}}]},
            {"choices": [], "usage": {"prompt_tokens": 1}},
        ]
        gemini = self.engine("gemini")
        with gemini.chat_stream({"model": "gemini-9-flash", "messages": []}, 10) as stream:
            calls = next(e["message"]["tool_calls"] for e in stream if (e.get("message") or {}).get("tool_calls"))
        self.assertEqual(calls[0]["extra_content"], extra)
        messages = [{"role": "assistant", "content": "", "tool_calls": calls}, {"role": "tool", "content": "R"}]
        self.assertEqual(
            self.wire("gemini", "m", messages=messages)["messages"][0]["tool_calls"][0]["extra_content"], extra
        )
        # a call it did not make (a local model, or the file Lutin saves from the answer) says so: without a word, 400
        mine = {"function": {"name": "ecrire", "arguments": {"chemin": "a.html"}}}
        later = [*messages, {"role": "assistant", "content": "", "tool_calls": [mine, mine]}, *[{"role": "tool"}] * 2]
        first, foreign = [one for one in self.wire("gemini", "m", messages=later)["messages"] if one.get("tool_calls")]
        self.assertEqual(first["tool_calls"][0]["extra_content"], extra)
        self.assertEqual(
            foreign["tool_calls"][0]["extra_content"],
            {"google": {"thought_signature": "skip_thought_signature_validator"}},
        )
        self.assertNotIn("extra_content", foreign["tool_calls"][1])
        self.assertNotIn("extra_content", mine)  # the stored conversation is left alone
        sent = self.wire("mistral", "m", messages=messages)["messages"]  # it opens with a message of the person
        [other] = [call for message in sent for call in message.get("tool_calls", [])]
        self.assertNotIn("extra_content", other)


class AFreeKey(Base):
    """The key of a provider on its free plan: nothing is billed, so no budget is asked for."""

    def ask_gemini(self):
        Provider.whole = {"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 9}}
        return self.ask(self.engine("gemini"), "gemini-9-flash")

    def test_it_needs_no_budget_and_costs_nothing(self):
        gemini = self.engine("gemini")
        with self.assertRaises(gate.Refused) as caught:
            self.ask_gemini()
        self.assertEqual(caught.exception.rule, gate.BUDGET)
        gemini.set_free(True)
        self.assertEqual(self.ask_gemini()["message"]["content"], "ok")
        entry = outbound_log.entries(1)[0]
        self.assertEqual((entry["cost"], budget.state()["spent"]), (0, 0), "counted, for nothing")
        gemini.set_free(False)
        with self.assertRaises(gate.Refused):
            self.ask_gemini()

    def test_only_where_there_is_a_free_plan(self):
        for ident in IDS:
            engine = engines.ENGINES[ident]
            engine.set_free(True)
            self.assertEqual(engine.is_free(), engine.free_plan, ident)
        self.assertEqual({i for i in IDS if engines.ENGINES[i].is_free()}, {"openrouter", "mistral", "gemini"})
        Provider.whole = {"content": [], "usage": {}}
        with self.assertRaises(gate.Refused):
            self.ask(self.engine("anthropic"), "claude-opus-5-6")


class WhatAProviderSays(Base):
    """The words of an account without credit and of the limit of a free plan (`agent.model_call`)."""

    def said(self, ident, code, detail):
        events = []
        call = mock.Mock(r={"moteur": ident, "modele": "m"}, emit=events.append)
        error = urllib.error.HTTPError("https://example.org", code, "x", {}, None)
        self.addCleanup(error.close)
        model_call._report_online_failure(call, error, True, detail, "Claude")
        return events[-1]["texte"]

    def test_no_credit_is_the_account_not_the_budget_of_lutin(self):
        for code, detail in (
            (400, "Your credit balance is too low to access the API"),
            (402, ""),
            (429, "insufficient_quota"),
        ):
            self.assertIn("n'a plus de crédit", self.said("anthropic", code, detail), detail)

    def test_the_limit_of_a_free_plan_comes_back_by_itself(self):
        detail = "Quota exceeded for metric generate_content_free_tier_requests"
        self.assertIn("offre gratuite", self.said("gemini", 429, detail))
        self.assertNotIn("offre gratuite", self.said("anthropic", 429, "rate limit"))


class PersonalData(Base):
    TEXT = "Write to ann.example@example.org or 06 12 34 56 78, see C:\\Users\\annx\\doc"

    def setUp(self):
        super().setUp()
        self.claude = self.engine("anthropic")
        budget.put(100)
        privacy_filter._TABLES.clear()

    def test_it_stays_here_and_comes_back_in_the_answer(self):
        tool = (
            {"type": "tool_use", "id": "t", "name": "read_file", "input": {}},
            [{"type": "input_json_delta", "partial_json": '{"path": "C:/[ACCOUNT_1]"}'}],
        )
        Provider.events = list(claude_events(text_block("Sent to [EM", "AIL_1], [", "x]"), tool, stop="tool_use"))
        body = {"model": "claude-opus-5-6", "messages": [{"role": "user", "content": self.TEXT}], "options": {}}
        with gate.chat_stream(self.claude, body, 10, self.origin()) as stream:
            events = list(stream)
        left = json.dumps(Provider.received[-1][1])
        for value in ("ann.example", "06 12", "annx"):
            self.assertNotIn(value, left)
        self.assertIn("[EMAIL_1]", left)
        text = "".join(e.get("message", {}).get("content", "") for e in events)
        self.assertEqual(text, "Sent to ann.example@example.org, [x]")
        calls = next(e["message"]["tool_calls"] for e in events if (e.get("message") or {}).get("tool_calls"))
        self.assertEqual(calls[0]["function"]["arguments"], {"path": "C:/annx"})
        entry = outbound_log.entries(1)[0]
        self.assertEqual(entry["hidden"], 3)
        self.assertNotIn("ann.example", outbound_log.payload(entry["id"]))

    def test_a_whole_answer_too(self):
        Provider.whole = {"content": [{"type": "text", "text": "To [EMAIL_1]"}], "stop_reason": "end_turn", "usage": {}}
        self.assertEqual(
            self.ask(self.claude, "claude-opus-5-6", self.TEXT)["message"]["content"], "To ann.example@example.org"
        )

    def test_the_same_value_keeps_its_stand_in_in_a_conversation_only(self):
        first, second = privacy_filter.table("a"), privacy_filter.table("b")
        self.assertEqual(
            first.hide("x@example.org y@example.org x@example.org", set()), "[EMAIL_1] [EMAIL_2] [EMAIL_1]"
        )
        self.assertEqual(second.hide("y@example.org", set()), "[EMAIL_1]")
        self.assertIs(privacy_filter.table("a"), first)

    def test_what_only_looks_like_it_is_left_alone(self):
        text = "v1.2.3, 2026-12-23, 1234 5678 9012 3456, C:\\Users\\Public\\x, arr[EMAIL_9]"
        self.assertEqual(privacy_filter.Table().hide(text, set()), text)
        self.assertEqual(privacy_filter.Table().restore(text), text)


class AskedFirst(Base):
    def test_the_exact_request_is_kept_to_be_read_then_leaves_once(self):
        claude = self.engine("anthropic")
        budget.put(100)
        body = {
            "model": "claude-opus-5-6",
            "messages": [{"role": "user", "content": "for x@example.org"}],
            "options": {},
        }
        with self.assertRaises(gate.Refused) as caught:
            gate.chat_stream(claude, body, 10, self.origin("closed"))
        self.assertEqual(Provider.received, [])
        kept = outbound_preview.get(caught.exception.preview)
        self.assertIn("[EMAIL_1]", kept["text"])
        self.assertGreater(kept["estimate"], 0)
        self.assertFalse(outbound_preview.take_permission("c0a1b2c3"))
        self.assertEqual(outbound_preview.allow(kept["id"]), "c0a1b2c3")
        self.assertTrue(outbound_preview.take_permission("c0a1b2c3"))
        self.assertFalse(outbound_preview.take_permission("c0a1b2c3"), "used up")
        Provider.events = list(claude_events(text_block("ok")))
        with gate.chat_stream(claude, body, 10, self.origin("closed", once=True)) as stream:
            list(stream)
        self.assertEqual(outbound_log.entries(1)[0]["consent"], "once")
        self.assertEqual(json.loads(kept["text"]), Provider.received[-1][1], "what was read is what left")

    def test_once_opens_neither_the_offline_mode_nor_an_unknown_project(self):
        claude = self.engine("anthropic")
        budget.put(100)
        body = {"model": "claude-opus-5-6", "messages": [], "options": {}}
        with self.assertRaises(gate.Refused):
            gate.chat(claude, body, 10, gate.Origin(None, gate.CONVERSATION, "c", once=True))
        self.offline = True
        with self.assertRaises(gate.Refused) as caught:
            gate.chat(claude, body, 10, self.origin("closed", once=True))
        self.assertEqual(caught.exception.rule, gate.OFFLINE)
        self.assertEqual(Provider.received, [])

    def test_a_conversation_allowed_as_a_whole_is_not_asked_again_until_it_is_told_to_stay(self):
        def kept():
            return outbound_preview.keep(
                conversation="c7", service="", host="", model="", wire={}, masked=0, hidden=[], estimate=None
            )

        outbound_preview.allow(kept(), whole=True)
        self.assertEqual([outbound_preview.take_permission("c7") for _ in range(3)], [True] * 3)
        self.assertFalse(outbound_preview.take_permission("c8"), "this conversation only")
        outbound_preview.forget("c7")
        self.assertFalse(outbound_preview.take_permission("c7"))
        self.assertIsNone(outbound_preview.allow("unknown", whole=True))

    def test_a_permission_does_not_last(self):
        ident = outbound_preview.keep(
            conversation="c1", service="", host="", model="", wire={}, masked=0, hidden=[], estimate=None
        )
        outbound_preview.allow(ident)
        with mock.patch.object(time, "monotonic", return_value=time.monotonic() + outbound_preview.ALLOWED_FOR + 1):
            self.assertFalse(outbound_preview.take_permission("c1"))


class Declared(unittest.TestCase):
    def test_each_provider_is_an_engine_that_bills(self):
        self.assertEqual(set(IDS), {ident for ident, engine in engines.ENGINES.items() if engine.online})
        for ident in IDS:
            engine = engines.ENGINES[ident]
            self.assertTrue(engine.bills)
            self.assertTrue(type(engine).base.startswith("https://"))
            self.assertTrue(engine.key_page.startswith("https://"))
        self.assertIsNot(openai_like.OpenAIOnlineEngine.id, engines.OPENAI)


if __name__ == "__main__":
    unittest.main()
