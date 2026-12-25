"""Where answers come from (lutin.answer_place, ADR 0049): the four choices of the person, what each does when an online
model cannot answer, and that « only this machine » holds at the gate, not only on the page."""

import unittest
from unittest import mock

import test_online_advice as O  # its conversation and its provider (imported as a module: its tests do not run here)
from outbound_rules import allowing

from lutin import answer_place, api_v1, engines, gate, locality, offline, outbound_policy
from lutin import core as _m
from lutin.api_v1.routing import ApiError, Request
from lutin.providers import budget

OPEN = {"offline_now": False, "has_key": True, "budget_state": budget.OK, "project_open": True}


def decide(chosen, offers=O.OFFERS, wanted="", **more):
    return answer_place.decide(chosen, offers, wanted, **{**OPEN, **more})


class TheChoice(unittest.TestCase):
    def test_who_answers_first(self):
        first = {chosen: decide(chosen)["first"] for chosen in answer_place.MODES}
        self.assertEqual(
            first, {"local_only": "here", "prefer_local": "here", "prefer_online": "online", "online_only": "online"}
        )

    def test_only_this_machine_names_no_online_model(self):
        self.assertIsNone(decide("local_only")["online"])

    def test_the_model_chosen_answers_and_another_one_when_it_left_the_menus(self):
        self.assertEqual(decide("prefer_online", wanted="e|dear")["online"]["model"], "dear")
        self.assertEqual(decide("prefer_online", wanted="e|gone")["online"]["model"], "middle")
        self.assertEqual(decide("prefer_online", offers=[O.offer("unknown", None)])["online"]["model"], "unknown")

    def test_what_keeps_an_online_model_from_answering(self):
        cases = {
            "offline": {"offline_now": True},
            "no_key": {"has_key": False, "offers": []},
            "no_model": {"offers": []},
            "budget": {"budget_state": budget.REACHED},
            "project": {"project_open": False},
        }
        for why, given in cases.items():
            preferred, only = decide("prefer_online", **given), decide("online_only", **given)
            self.assertEqual((preferred["first"], preferred["why"]), ("here", why))
            # a closed project or a spent budget is asked about by the card; without a model there is nothing to ask
            self.assertEqual(
                (only["first"], only["why"]), ("online" if why in ("budget", "project") else "nowhere", why)
            )

    def test_an_alert_on_the_budget_does_not_stop_it(self):
        self.assertEqual(decide("prefer_online", budget_state=budget.ALERTED)["first"], "online")


class Kept(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.choose, "prefer_local")

    def choose(self, place):
        _m.save_settings({"lieu_reponses": place, "modele_en_ligne": ""})


class TheSetting(Kept):
    def test_an_unknown_place_is_refused_and_one_written_by_hand_is_the_default(self):
        with self.assertRaises(ValueError):
            self.choose("elsewhere")
        self.assertEqual(answer_place.mode({"lieu_reponses": "elsewhere"}), "prefer_local")
        self.assertEqual(answer_place.mode({}), "prefer_local")


class TheGate(Kept):
    def refusal(self, place, project="open"):
        return gate.refusal(place, "https://api.example.com", project)

    def test_only_this_machine_refuses_the_internet_whatever_a_project_allows(self):
        allowing(self, "open", internet=True, local_network=True)
        self.assertIsNone(self.refusal(locality.INTERNET))
        self.choose("local_only")
        self.assertEqual(self.refusal(locality.INTERNET).rule, gate.LOCAL_ONLY)
        self.assertIsNone(self.refusal(locality.LOCAL_NETWORK))
        self.assertIsNone(self.refusal(locality.THIS_MACHINE))

    def test_the_other_places_open_no_project(self):
        for place in ("prefer_online", "online_only"):
            self.choose(place)
            self.assertEqual(self.refusal(locality.INTERNET, "closed").rule, gate.POLICY)


class TheRoutes(Kept):
    setUp_route = O.TheRoute.setUp

    def setUp(self):
        super().setUp()
        self.setUp_route()
        budget.put(10)
        self.addCleanup(budget.put, None)

    def place(self, **query):
        return api_v1.online_place(Request(None, params={}, query=query))

    def turn(self, **body):
        request = Request(None, params={"id": self.conversation["id"]}, query={}, body={"message": "x", **body})
        request.handler = mock.Mock()
        return api_v1.create_turn(request)

    def test_a_project_that_keeps_everything_here_is_answered_here(self):
        self.choose("prefer_online")
        found = self.place(conversation=self.conversation["id"])
        self.assertEqual((found["first"], found["why"], found["online"]["model"]), ("here", "project", "big"))
        with mock.patch.object(outbound_policy, "get", lambda _project: {"internet": True}):
            self.assertEqual(self.place(conversation=self.conversation["id"])["first"], "online")
            self.assertEqual(self.place()["first"], "online", "the next conversation too")

    def test_an_unknown_conversation(self):
        with self.assertRaises(ApiError) as caught:
            self.place(conversation="0" * 12)
        self.assertEqual(caught.exception.status, 404)

    def test_only_online_loads_nothing_here(self):
        self.choose("online_only")
        with mock.patch.object(gate, "place_of", lambda engine: locality.THIS_MACHINE):
            with self.assertRaises(ApiError) as caught:
                self.turn()
            self.assertEqual((caught.exception.status, caught.exception.code), (409, "online_only"))
            self.assertIsNotNone(self.turn(engine="anthropic", model="big"))
        self.choose("prefer_online")
        self.assertIsNotNone(self.turn())

    def test_only_this_machine_offers_nothing(self):
        self.conversation["messages"] = [{"role": "user", "content": "x"}]
        _m.conv_write(self.conversation)
        request = Request(None, params={"id": self.conversation["id"]}, query={"again": "1"})
        self.assertIsNotNone(api_v1.conversation_online_advice(request)["advice"])
        self.choose("local_only")
        self.assertIsNone(api_v1.conversation_online_advice(request)["advice"])
        self.assertIsNone(self.place()["online"])

    def test_no_key_and_offline(self):
        self.choose("online_only")
        with mock.patch.object(offline, "is_active", lambda *a: True):
            self.assertEqual((self.place()["first"], self.place()["why"]), ("nowhere", "offline"))
        engines.ENGINES["anthropic"].set_key("")
        self.assertEqual((self.place()["first"], self.place()["why"]), ("nowhere", "no_key"))


if __name__ == "__main__":
    unittest.main()
