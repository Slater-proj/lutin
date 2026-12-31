"""Provider retries and the fallback chain (V2 RUNTIME-012).

A request to the model is sent again only when it cannot have done anything: the connection was refused (nothing
reached the engine), the engine said 429 (too many requests) or 503 with a Retry-After (come back later), and in every
case before the first byte of an answer. The pauses grow (exponential backoff), are drawn at random below their bound
(jitter), follow the server's Retry-After, and stop at a number of attempts and a total time; Stop ends a pause at once.

When the engine stays out of reach, the request goes to the next engine of the fallback chain, only if the person
listed it in the settings (`fallback_chain`), only if it is configured, and never to a remote engine in offline mode;
an event says which engine answers instead. The failure matrix runs on the scripted engine of test_agent_model_call.
"""

import random
import threading
import unittest
import urllib.error
from io import BytesIO
from unittest import mock

import test_agent_model_call as MC  # the scripted engine and its temporary folders (its tests do not run here)

from outbound_rules import allowing  # noqa: E402

from lutin import engines, failures, openai_engine, provider_retry  # noqa: E402

REFUSED = ConnectionRefusedError(10061, "connection refused")


def refused():
    return urllib.error.URLError(ConnectionRefusedError(10061, "connection refused"))


def http_error(code, retry_after=None, text="busy"):
    headers = {"Retry-After": str(retry_after)} if retry_after is not None else {}
    return urllib.error.HTTPError("http://x", code, "err", headers, BytesIO(text.encode("utf-8")))


class Clock:
    """A clock the test moves by hand."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class RecordingStop(threading.Event):
    """A Stop event whose wait returns at once and keeps the times asked for (or reports a click)."""

    def __init__(self, clicked=False):
        super().__init__()
        self.clicked, self.waits = clicked, []

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return self.clicked


class WhatMayBeRetried(unittest.TestCase):
    def test_only_what_cannot_have_acted(self):
        cases = [
            (refused(), True, "the connection was refused: nothing reached the engine"),
            (REFUSED, True, "the same, raised as it is"),
            (http_error(429), True, "too many requests: refused before doing anything"),
            (http_error(429, 2), True, "with the time to wait"),
            (http_error(503, 5), True, "the engine says when to come back"),
            (http_error(503), False, "503 without Retry-After: an engine that is down, not one that asks to wait"),
            (http_error(500), False, "the engine failed while working"),
            (http_error(400), False, "the request was refused as written"),
            (http_error(404), False, "the model is missing"),
            (TimeoutError("timed out"), False, "a timeout: the engine may be working on it"),
            (urllib.error.URLError(TimeoutError("timed out")), False, "the same, through urllib"),
            (ConnectionResetError(), False, "cut: the request may have been read"),
            (urllib.error.URLError("refused"), False, "a reason that does not say nothing was sent"),
            (urllib.error.URLError(engines_offline_error()), False, "offline mode: never retried"),
            (RuntimeError("error inside the stream"), False, "an answer had begun"),
        ]
        for error, expected, why in cases:
            with self.subTest(error=repr(error)):
                self.assertEqual(provider_retry.may_retry(error), expected, why)

    def test_retry_after_in_seconds_or_as_a_date(self):
        self.assertEqual(provider_retry.retry_after(http_error(429, 3)), 3.0)
        self.assertEqual(provider_retry.retry_after(http_error(429, "0")), 0.0)
        self.assertIsNone(provider_retry.retry_after(http_error(429)))
        self.assertIsNone(provider_retry.retry_after(http_error(429, "soon")))
        self.assertIsNone(provider_retry.retry_after(http_error(429, -4)))
        date = http_error(429, "Wed, 21 Oct 2015 07:28:00 GMT")
        self.assertEqual(provider_retry.retry_after(date, now=1445412475.0), 5.0)
        self.assertIsNone(provider_retry.retry_after(refused()))


def engines_offline_error():
    from lutin import offline

    return offline.OfflineError("mode hors ligne")


class TheBackoff(unittest.TestCase):
    def backoff(self, **policy):
        clock = Clock()
        return provider_retry.Backoff(provider_retry.Policy(**policy), random.Random(7), clock), clock

    def test_pauses_grow_with_jitter_below_their_bound(self):
        backoff, _clock = self.backoff(attempts=6, base_s=0.5, cap_s=4.0, total_s=1000)
        waits = [backoff.next_wait(refused()) for _ in range(5)]
        bounds = [0.5, 1.0, 2.0, 4.0, 4.0]
        for wait, bound in zip(waits, bounds, strict=True):
            self.assertGreaterEqual(wait, 0)
            self.assertLessEqual(wait, bound)
        self.assertEqual(len(set(waits)), 5, "jitter: no two pauses alike")
        self.assertIsNone(backoff.next_wait(refused()), "six attempts in all, then no more")

    def test_the_bound_doubles_at_each_attempt_up_to_the_cap(self):
        class Highest:
            @staticmethod
            def uniform(low, high):
                return high

        backoff = provider_retry.Backoff(
            provider_retry.Policy(attempts=6, base_s=0.5, cap_s=4.0, total_s=1000), Highest()
        )
        self.assertEqual([backoff.next_wait(refused()) for _ in range(5)], [0.5, 1.0, 2.0, 4.0, 4.0])

    def test_two_clients_do_not_wait_the_same_time(self):
        first = provider_retry.Backoff(provider_retry.Policy(), random.Random(1), Clock())
        second = provider_retry.Backoff(provider_retry.Policy(), random.Random(2), Clock())
        self.assertNotEqual(first.next_wait(refused()), second.next_wait(refused()))

    def test_the_retry_after_of_the_server_is_followed(self):
        backoff, _clock = self.backoff(attempts=3, base_s=0.5, cap_s=8.0, total_s=60)
        wait = backoff.next_wait(http_error(429, 3))
        self.assertGreaterEqual(wait, 3.0)
        self.assertLessEqual(wait, 3.5)

    def test_a_retry_after_longer_than_the_bound_is_not_waited(self):
        backoff, _clock = self.backoff(attempts=3, cap_s=8.0, total_s=100000)
        self.assertIsNone(backoff.next_wait(http_error(429, 3600)), "the person is told instead of waiting an hour")
        self.assertIsNone(backoff.next_wait(http_error(503, 9)), "a little longer than the bound is still too long")

    def test_the_total_time_is_bounded(self):
        backoff, clock = self.backoff(attempts=10, base_s=1.0, cap_s=8.0, total_s=10)
        self.assertIsNotNone(backoff.next_wait(refused()))
        clock.now += 9.9
        self.assertIsNone(backoff.next_wait(http_error(429, 1)), "a pause past the total time is not taken")

    def test_what_may_not_be_retried_gets_no_pause(self):
        backoff, _clock = self.backoff()
        for error in (http_error(500), TimeoutError(), ConnectionResetError(), RuntimeError("x")):
            self.assertIsNone(backoff.next_wait(error), repr(error))

    def test_the_defaults_are_bounded(self):
        policy = provider_retry.DEFAULT
        self.assertLessEqual(policy.attempts, 4)
        self.assertLessEqual(policy.total_s, 30)
        self.assertLessEqual(policy.cap_s, policy.total_s)


class Scripted(MC.Scripted):
    """The scripted engine; `id` is set per test so that the chain can name it."""


class FailureMatrix(MC.Base):
    """The model call against the scripted engine: what is sent again, how often, and what the person reads."""

    def run_matrix_case(self, script, **call):
        engine = Scripted(script)
        stop = call.pop("stop", None) or RecordingStop()
        with mock.patch.object(provider_retry, "_random", random.Random(3)):
            result, events, _conv, r, ctx = self.call(engine, stop=stop, **call)
        return engine, stop, result, events, r, ctx

    def test_the_matrix(self):
        ok = [MC.chunk("ok"), MC.done()]
        # (name, script, requests sent, finished, pauses taken, category of the final error or None)
        matrix = [
            ("refused once, then answers", [refused(), ok], 2, True, 1, None),
            ("refused every time", [refused(), refused(), refused()], 3, False, 2, failures.TRANSPORT),
            ("429 then answers", [http_error(429), ok], 2, True, 1, None),
            ("429 with Retry-After then answers", [http_error(429, 1), ok], 2, True, 1, None),
            ("429 every time", [http_error(429), http_error(429), http_error(429)], 3, False, 2, failures.RATE_LIMIT),
            ("429 asking for an hour", [http_error(429, 3600)], 1, False, 0, failures.RATE_LIMIT),
            ("503 with Retry-After then answers", [http_error(503, 1), ok], 2, True, 1, None),
            ("503 without Retry-After", [http_error(503)], 1, False, 0, failures.PROVIDER),
            ("timeout", [TimeoutError("timed out")], 1, False, 0, failures.TIMEOUT),
            ("timeout through urllib", [urllib.error.URLError(TimeoutError("t"))], 1, False, 0, failures.TIMEOUT),
            ("cut after the first words", [[MC.chunk("Hel"), ConnectionResetError()]], 1, False, 0, failures.TRANSPORT),
            ("refused after the first words", [[MC.chunk("Hel"), REFUSED]], 1, False, 0, failures.TRANSPORT),
            ("offline refusal", [urllib.error.URLError(engines_offline_error())], 1, False, 0, failures.SECURITY),
        ]
        for name, script, sent, finished, pauses, category in matrix:
            with self.subTest(case=name):
                engine, stop, result, events, _r, _ctx = self.run_matrix_case(list(script))
                self.assertEqual(len(engine.bodies), sent, "requests sent")
                self.assertEqual(result[0], finished)
                self.assertEqual(len(stop.waits), pauses, "pauses taken")
                errors = [e for e in events if e.get("type") == "erreur"]
                if category is None:
                    self.assertEqual(errors, [])
                else:
                    self.assertEqual([e.get("category") for e in errors], [category])

    def test_the_same_request_is_sent_again(self):
        engine, *_ = self.run_matrix_case([refused(), [MC.chunk("ok"), MC.done()]])
        self.assertEqual(engine.bodies[0], engine.bodies[1], "nothing changed: the request had not been read")

    def test_the_person_is_told_of_each_new_attempt(self):
        _engine, _stop, _result, events, *_ = self.run_matrix_case([http_error(429, 2), [MC.chunk("ok"), MC.done()]])
        notices = [e for e in events if e.get("type") == "info" and e.get("category") == failures.RATE_LIMIT]
        self.assertEqual(len(notices), 1)
        self.assertIn("2", notices[0]["texte"])

    def test_the_pause_follows_retry_after(self):
        _engine, stop, *_ = self.run_matrix_case([http_error(429, 2), [MC.chunk("ok"), MC.done()]])
        self.assertGreaterEqual(stop.waits[0], 2.0)

    def test_stop_during_a_pause_ends_the_call(self):
        engine = Scripted([refused(), [MC.chunk("ok"), MC.done()]])
        with self.assertRaises(MC._m.TurnStopped):
            self.call(engine, stop=RecordingStop(clicked=True))
        self.assertEqual(len(engine.bodies), 1, "no request after Stop")


class Cloud(openai_engine.OpenAIEngine):
    """An engine reached at a remote address (a cloud provider)."""

    id, name = "cloud-test", "Cloud"

    def address(self):
        return "https://api.example.com/v1"


class Elsewhere(Scripted):
    id, name = "fallback-test", "Fallback"


class FallbackChain(MC.Base):
    def setUp(self):
        super().setUp()
        self.fallback = engines.save(Elsewhere([]))
        self.cloud = engines.save(Cloud())
        self.addCleanup(engines.ENGINES.pop, Elsewhere.id, None)
        self.addCleanup(engines.ENGINES.pop, Cloud.id, None)

    def run_chain(self, chain, script=None, offline=False, primary=None):
        engine = primary or Scripted(script or [refused(), refused(), refused()])
        r = {"modele": "small", "num_ctx": 4096, "moteur": "fake", "repli_fournisseurs": chain, "machine": ""}
        with (
            mock.patch.object(provider_retry, "_random", random.Random(3)),
            mock.patch.dict(engines.CONTEXT, {"hors_ligne": lambda: offline}),
        ):
            result, events, _conv, r, ctx = self.call(engine, stop=RecordingStop(), r=r)
        return result, events, r, ctx

    def notices(self, events):
        return [e["texte"] for e in events if e.get("type") == "info"]

    def test_no_chain_means_no_fallback(self):
        result, events, r, _ctx = self.run_chain([])
        self.assertEqual(result[:2], (False, False))
        self.assertEqual(r["moteur"], "fake")
        self.assertEqual([e.get("category") for e in events if e.get("type") == "erreur"], [failures.TRANSPORT])

    def test_the_next_engine_of_the_chain_answers_and_an_event_says_so(self):
        result, events, r, _ctx = self.run_chain([f"{Elsewhere.id}:other-model"])
        self.assertEqual(result[:2], (False, True), "the step is redone with the fallback")
        self.assertEqual((r["moteur"], r["modele"]), (Elsewhere.id, "other-model"))
        said = [e for e in events if e.get("type") == "fournisseur"]
        self.assertEqual(len(said), 1, "never silently: an event names the engine that answers")
        self.assertEqual((said[0]["moteur"], said[0]["modele"]), (Elsewhere.id, "other-model"))
        self.assertTrue(any("Fallback" in text and "other-model" in text for text in self.notices(events)))
        self.assertEqual([e for e in events if e.get("type") == "erreur"], [], "the failure is a notice, not the end")

    def test_the_request_is_fitted_to_the_window_of_the_engine_that_takes_over(self):
        # the harness gives the same engine for every setting: it answers here for the two models
        primary = Scripted([refused(), refused(), refused()])
        primary.window_limit = lambda model: 2048 if model == "other-model" else None
        _result, _events, r, ctx = self.run_chain([f"{Elsewhere.id}:other-model"], primary=primary)
        self.assertEqual(r["num_ctx"], 2048, "it was fitted to 4096, the window of the engine that stopped")
        self.assertIs(ctx["requete"], r, "what the tools may return follows that window")

    def test_each_engine_of_the_chain_is_tried_once_per_turn(self):
        chain = [f"{Elsewhere.id}:other-model"]
        _result, _events, r, ctx = self.run_chain(chain)
        r2 = dict(r, moteur="fake", modele="small")
        result, *_ = self.call(Scripted([refused(), refused(), refused()]), stop=RecordingStop(), r=r2, ctx=ctx)
        self.assertEqual(result[:2], (False, False), "already tried in this turn: no loop between engines")

    def test_an_engine_that_is_not_configured_is_skipped_and_said(self):
        _result, events, r, _ctx = self.run_chain(["no-such-engine:m", f"{Elsewhere.id}:other-model"])
        self.assertEqual(r["moteur"], Elsewhere.id)
        self.assertTrue(any("no-such-engine" in text for text in self.notices(events)))

    def test_an_engine_without_an_address_is_not_configured(self):
        class Blank(openai_engine.OpenAIEngine):
            id, name = "blank-test", "Blank"

        engines.save(Blank())
        self.addCleanup(engines.ENGINES.pop, Blank.id, None)
        result, _events, r, _ctx = self.run_chain([f"{Blank.id}:m"])
        self.assertEqual((result[1], r["moteur"]), (False, "fake"))

    def test_offline_mode_forbids_a_cloud_fallback(self):
        result, events, r, _ctx = self.run_chain([f"{Cloud.id}:big-model"], offline=True)
        self.assertEqual(result[:2], (False, False))
        self.assertEqual(r["moteur"], "fake", "never a remote engine in offline mode")
        self.assertEqual([e for e in events if e.get("type") == "fournisseur"], [])
        refusals = [e for e in events if e.get("type") == "info" and e.get("category") == failures.SECURITY]
        self.assertEqual(len(refusals), 1, "the person is told why the chain stopped")
        self.assertEqual([e.get("category") for e in events if e.get("type") == "erreur"], [failures.TRANSPORT])

    def test_offline_mode_still_allows_a_local_engine(self):
        _result, _events, r, _ctx = self.run_chain([f"{Cloud.id}:big-model", f"{Elsewhere.id}:m"], offline=True)
        self.assertEqual(r["moteur"], Elsewhere.id)

    def refusals(self, events):
        return [e["texte"] for e in events if e.get("type") == "info" and e.get("category") == failures.SECURITY]

    def test_a_project_that_lets_nothing_leave_gets_no_cloud_fallback(self):
        result, events, r, _ctx = self.run_chain([f"{Cloud.id}:big-model"])
        self.assertEqual((result[:2], r["moteur"]), ((False, False), "fake"))
        self.assertEqual(len(self.refusals(events)), 1, "the person is told why")
        self.assertIn("ne laisse rien sortir", self.refusals(events)[0])

    def test_a_request_never_goes_farther_by_itself(self):
        # the project allows the Internet, the chain names the cloud: the engine that failed was here, so going there is
        # the person's choice, said and not taken (ADR 0048)
        allowing(self, "", internet=True)
        result, events, r, _ctx = self.run_chain([f"{Cloud.id}:big-model"])
        self.assertEqual((result[:2], r["moteur"]), ((False, False), "fake"))
        self.assertEqual(len(self.refusals(events)), 1)
        self.assertIn("choisis-le toi-même", self.refusals(events)[0])

    def test_online_a_cloud_engine_the_person_listed_answers_for_another_cloud_engine(self):
        allowing(self, "", internet=True)

        class First(Scripted):
            id, name = "cloud-first", "First cloud"

            def address(self):
                return "https://203.0.113.7/v1"

        primary = engines.save(First([refused(), refused(), refused()]))
        self.addCleanup(engines.ENGINES.pop, First.id, None)
        r = {"modele": "small", "num_ctx": 4096, "moteur": First.id, "machine": ""}
        r["repli_fournisseurs"] = [f"{Cloud.id}:big-model"]
        with (
            mock.patch.object(provider_retry, "_random", random.Random(3)),
            mock.patch.dict(engines.CONTEXT, {"hors_ligne": lambda: False}),
        ):
            result, _events, _conv, r, _ctx = self.call(primary, stop=RecordingStop(), r=r)
        self.assertEqual(result[:2], (False, True))
        self.assertEqual((r["moteur"], r["modele"]), (Cloud.id, "big-model"))

    def test_a_failure_of_the_model_does_not_change_engine(self):
        empty = [MC.done()]
        result, _events, r, _ctx = self.run_chain([f"{Elsewhere.id}:m"], script=[empty, empty, empty])
        self.assertEqual((result[1], r["moteur"]), (False, "fake"), "an empty answer is the model's, not the engine's")

    def test_a_missing_model_a_malformed_call_or_an_offline_refusal_does_not_change_engine(self):
        bad = RuntimeError("error parsing tool call: unexpected end")
        for name, script in (
            ("missing model", [http_error(404, text="model not found")]),
            ("malformed calls", [bad, RuntimeError(str(bad)), RuntimeError(str(bad))]),
            ("offline refusal", [urllib.error.URLError(engines_offline_error())]),
        ):
            with self.subTest(case=name):
                result, _events, r, _ctx = self.run_chain([f"{Elsewhere.id}:m"], script=script)
                self.assertEqual((result[1], r["moteur"]), (False, "fake"))

    def test_the_engine_that_failed_is_not_taken_again_from_the_chain(self):
        primary = engines.save(Scripted([refused(), refused(), refused()]))
        self.addCleanup(engines.ENGINES.pop, primary.id, None)
        _result, events, r, _ctx = self.run_chain(["fake:small", f"{Elsewhere.id}:m"], primary=primary)
        self.assertEqual(r["moteur"], Elsewhere.id)
        self.assertFalse(any("fake:small" in text for text in self.notices(events)), "not skipped: already tried")

    def test_a_refusal_of_the_request_does_not_change_engine(self):
        result, _events, r, _ctx = self.run_chain([f"{Elsewhere.id}:m"], script=[http_error(400, text="bad option")])
        self.assertEqual((result[1], r["moteur"]), (False, "fake"))

    def test_a_badly_written_entry_is_skipped(self):
        _result, _events, r, _ctx = self.run_chain(["", ":m", "nomodel", 42, f"{Elsewhere.id}:m"])
        self.assertEqual(r["moteur"], Elsewhere.id)

    def test_the_machine_is_left_for_the_engine_of_the_chain(self):
        engine = Scripted([refused(), refused(), refused()])
        r = {"modele": "small", "num_ctx": 4096, "moteur": "fake", "repli_fournisseurs": [f"{Elsewhere.id}:m"]}
        r["machine"] = "m-1"
        with mock.patch.object(provider_retry, "_random", random.Random(3)):
            _result, _events, _conv, r, _ctx = self.call(engine, stop=RecordingStop(), r=r)
        self.assertEqual(r["machine"], "", "the engine named in the chain answers here, not through the machine")


class TheSetting(unittest.TestCase):
    def test_the_chain_is_empty_by_default_and_kept_as_the_person_wrote_it(self):
        self.assertEqual(MC._m.DEFAULT_SETTINGS["repli_fournisseurs"], [])
        before = MC._m.settings()
        self.addCleanup(MC._m.save_settings, {"repli_fournisseurs": before["repli_fournisseurs"]})
        MC._m.save_settings({"repli_fournisseurs": [" llamacpp:qwen3:8b ", "", "ollama:small"]})
        self.assertEqual(MC._m.settings()["repli_fournisseurs"], ["llamacpp:qwen3:8b", "ollama:small"])

    def test_a_chain_is_bounded(self):
        before = MC._m.settings()
        self.addCleanup(MC._m.save_settings, {"repli_fournisseurs": before["repli_fournisseurs"]})
        MC._m.save_settings({"repli_fournisseurs": [f"ollama:m{i}" for i in range(20)]})
        self.assertEqual(len(MC._m.settings()["repli_fournisseurs"]), 8)

    def test_its_v1_name(self):
        from lutin.api_v1 import configuration

        self.assertEqual(configuration.SETTINGS["fallback_chain"], ("repli_fournisseurs", "strings"))

    def test_a_model_name_with_a_colon_is_kept_whole(self):
        self.assertEqual(provider_retry._parse("ollama:qwen3:8b"), ("ollama", "qwen3:8b"))
        self.assertIsNone(provider_retry._parse("ollama"))
        self.assertIsNone(provider_retry._parse("ollama:"))
        self.assertIsNone(provider_retry._parse(None))


if __name__ == "__main__":
    unittest.main()
