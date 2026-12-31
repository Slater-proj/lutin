"""When Lutin offers to do an answer again with an online model (roadmap D.2): the rule, the model it picks, the route. And the
precision of the filing of requests it rests on, measured on a frozen set."""

import json
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from lutin import api_v1, engines, model_router, offline, online_advice
from lutin import core as _m
from lutin.api_v1.routing import ApiError, Request
from lutin.providers import IDS, prices

REQUESTS = json.loads((Path(__file__).parent / "fixtures" / "routing_requests.json").read_text(encoding="utf-8"))
CATALOGUE = [{"id": "small:8b", "go": 5.2}, {"id": "large:32b", "go": 20.0}, {"id": "huge:120b", "go": 65.0}]


def offer(model, output, capabilities=("tools",)):
    price = {"input": output / 5, "output": output} if output else None
    return {"engine": "e", "name": "E", "model": model, "price": price, "capabilities": list(capabilities)}


OFFERS = [offer("middle", 10), offer("cheap", 0.5), offer("dear", 40, ("tools", "vision")), offer("unknown", None)]


def advise(text="compare ces deux architectures", **more):
    given = {
        "answer": "Voici.",
        "again": False,
        "images": False,
        "model": "small:8b",
        "catalogue": CATALOGUE,
        "preset": "balanced",
        "offers": OFFERS,
        "characters": 3500,
    }
    return online_advice.advise(text, **{**given, **more})


class TheRule(unittest.TestCase):
    def test_a_hard_request_answered_by_a_small_model(self):
        self.assertEqual((advise()["model"], advise()["kind"]), ("middle", "reasoning"))
        self.assertEqual(advise("corrige ce bug dans app.js")["kind"], "code")
        self.assertIn("5", advise()["reason"], "the size of the model is said")

    def test_nothing_is_said_when_the_answer_is_good_enough(self):
        self.assertIsNone(advise("salut, ça va ?"))
        self.assertIsNone(advise("lis le fichier notes.txt et résume"))
        self.assertIsNone(advise(model="large:32b"))
        self.assertIsNone(advise(model="no-size-known"), "a size that is not known is not a small one")
        self.assertIsNone(advise(preset="off"))
        self.assertIsNone(advise(preset="off", answer=""))
        self.assertIsNone(advise(offers=[]))
        self.assertIsNone(advise(offers=[offer("unknown", None)]), "a model without a price is never sent anything")

    def test_a_measured_score_replaces_the_size(self):
        self.assertIsNone(advise("corrige ce bug dans app.js", score=lambda kind: 0.75), "small, and good here")
        found = advise("corrige ce bug dans app.js", score=lambda kind: 0.25, model="large:32b")
        self.assertEqual(found["kind"], "code")
        self.assertIn("25", found["reason"], "the score is said, not the size")
        self.assertIsNotNone(advise(score=lambda kind: 0.75, preset="quality"))
        self.assertIsNone(advise(score=lambda kind: 0.0, preset="economy"), "economy waits for a weak answer")

    def test_where_the_score_comes_from(self):
        full = {"ollama:m": {"capabilities": {"planning": {"points": 1, "sur": 4}, "code": {"points": 3, "sur": 4}}}}
        quick = {"m": {"resultats": {"code": {"points": 2, "sur": 4}}}}
        self.assertEqual(online_advice.measured("code", "ollama", "m", full, quick), 0.75)
        self.assertEqual(online_advice.measured("raisonnement", "ollama", "m", full, quick), 0.25)
        self.assertEqual(online_advice.measured("code", "llamacpp", "m", full, quick), 0.5, "the quick bench instead")
        self.assertIsNone(online_advice.measured("raisonnement", "llamacpp", "m", full, quick))
        self.assertIsNone(online_advice.measured("code", "ollama", "other", full, quick))

    def test_economy_waits_for_a_weak_answer(self):
        self.assertIsNone(advise(preset="economy"))
        self.assertEqual(advise("salut", preset="economy", answer=" ")["model"], "cheap")
        self.assertEqual(advise("salut", preset="economy", again=True)["kind"], "weak")

    def test_quality_asks_more_of_the_local_model_and_offers_the_strongest(self):
        self.assertEqual(advise(model="large:32b", preset="quality")["model"], "dear")
        self.assertIsNone(advise(model="huge:120b", preset="quality"))

    def test_a_picture_needs_a_model_that_sees(self):
        self.assertEqual(advise(answer="", images=True)["model"], "dear")
        self.assertIsNone(advise(answer="", images=True, offers=[offer("blind", 1)]))

    def test_the_cost_follows_the_length(self):
        self.assertAlmostEqual(advise()["cost"], (1000 * 2 + 1500 * 10) / 1_000_000, places=4)


class TheFiling(unittest.TestCase):
    def test_precision_on_the_frozen_set(self):
        """Offering an online model for nothing is the costly mistake: what is filed as hard has to be hard."""
        hard = {"code", "raisonnement"}
        filed = [(entry, model_router.classify(entry["text"])[0]) for entry in REQUESTS]
        offered = [entry for entry, kind in filed if kind in hard]
        right = [entry for entry in offered if entry["hard"]]
        missed = [entry["text"] for entry, kind in filed if entry["hard"] and kind not in hard]
        precision, recall = len(right) / len(offered), len(right) / sum(entry["hard"] for entry in REQUESTS)
        wrong = [entry["text"] for entry in offered if not entry["hard"]]
        print(f"precision {precision:.2f}, recall {recall:.2f}, wrong {wrong}, missed {missed}")
        self.assertGreaterEqual(precision, 0.8, wrong)
        self.assertGreaterEqual(recall, 0.7, missed)


class TheRoute(unittest.TestCase):
    def setUp(self):
        for name in ("moteurs.json", prices.TYPED_FILE):
            (_m.DATA / name).unlink(missing_ok=True)
        claude = engines.ENGINES["anthropic"]
        self.claude = claude
        claude.set_key("test-key-not-a-real-one")
        self.addCleanup(claude.set_key, "")
        for patch in (
            mock.patch.object(type(claude), "chosen", lambda engine: ["big"] if engine.id == "anthropic" else []),
            mock.patch.object(type(claude), "_entry", lambda *a, **k: None),
            mock.patch.object(offline, "is_active", lambda *a: False),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        prices.put("anthropic", "big", 5, 25)
        self.conversation = _m.conv_new()
        self.addCleanup(_m.conv_delete, self.conversation["id"])

    def ask(self, *messages, **query):
        self.conversation["messages"] = list(messages)
        _m.conv_write(self.conversation)
        request = Request(None, params={"id": self.conversation["id"]}, query=query)
        return api_v1.conversation_online_advice(request)["advice"]

    def test_the_last_request_of_the_conversation(self):
        said = {"role": "assistant", "content": "Voilà."}
        first = {"role": "user", "content": "salut"}
        found = self.ask(first, said, {"role": "user", "content": "x"}, said, again="1")
        self.assertEqual((found["engine"], found["model"], found["kind"]), ("anthropic", "big", "weak"))
        self.assertIsNone(self.ask({"role": "user", "content": "salut"}, said))
        far = dict(said, sent_to={"id": "s", "place": "internet"})
        self.assertIsNone(self.ask({"role": "user", "content": "x"}, far, again="1"), "it came from there already")
        self.assertIsNone(self.ask())

    def test_nothing_in_strict_offline_mode_nor_without_a_key(self):
        request = {"role": "user", "content": "x"}
        self.assertIsNotNone(self.ask(request))
        with mock.patch.object(offline, "is_active", lambda *a: True):
            self.assertIsNone(self.ask(request))
        for ident in IDS:
            engines.ENGINES[ident].set_key("")
        self.assertIsNone(self.ask(request))

    def test_an_unknown_conversation(self):
        with self.assertRaises(ApiError) as caught:
            api_v1.conversation_online_advice(Request(None, params={"id": "0" * 12}, query={}))
        self.assertEqual(caught.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
