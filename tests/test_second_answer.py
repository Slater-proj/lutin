"""The last request answered by another model of this machine, beside the first answer (3.0 C.2): what that model reads, that nothing is saved before
the person chooses, that one can go back, and that closing stops it. A real server and the fake engine of tests/test_engine.py; then the panel in a
real Chrome (skipped without one or without a build)."""

import json
import threading
import time
import unittest

import test_api_v1_turns as U  # its callers and the fake engine (imported as a module: its tests do not run here)
import test_web_app_online as W  # the helpers of a page, on the same server

from lutin.agent import second_answer  # noqa: E402

T, A, api = U.T, U.A, U.api
OTHER = "gemma4:12b"
FIRST, SECOND = "La capitale est Paris.", "C'est Paris, sur la Seine."


def answering(body):
    """The fake engine answers by model, whatever the order of the requests."""
    return [{"content": SECOND if body.get("model") == OTHER else FIRST}]


class WithTwoModels(unittest.TestCase):
    def setUp(self):
        T.INSTALLES.append(OTHER)
        self.addCleanup(T.INSTALLES.remove, OTHER)
        T.REPONDEUR[:] = [answering]
        self.addCleanup(T.REPONDEUR.clear)
        self.addCleanup(T.SCENARIO.clear)
        self.addCleanup(second_answer._close)
        T.RECUES.clear()


class SecondAnswer(WithTwoModels):
    def setUp(self):
        super().setUp()
        self.id = U.new_conversation()
        self.path = "/api/v1/conversations/%s" % self.id
        U.turn(self.id, {"message": "Quelle est la capitale de la France ?"})

    def ended(self, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            status, view = api("GET", self.path + "/second-answer")[:2]
            if status != 200 or view["state"] != "running":
                return status, view
            time.sleep(0.02)
        raise AssertionError("the second answer did not end")

    def said(self):
        return [m["content"] for m in A.conv_read(self.id)["messages"] if m["role"] == "assistant"]

    def test_it_reads_the_conversation_alone_and_changes_nothing(self):
        T.RECUES.clear()
        status, view = api("POST", self.path + "/second-answer", {"model": OTHER})[:2]
        self.assertEqual((status, view["model"], view["first"]), (202, OTHER, FIRST))
        status, view = self.ended()
        self.assertEqual((status, view["state"], view["text"], view["kept"]), (200, "done", SECOND, False))
        asked = [body for body in T.RECUES if body.get("model") == OTHER]
        self.assertEqual(len(asked), 1)
        self.assertNotIn("tools", asked[0])
        self.assertEqual([m["role"] for m in asked[0]["messages"]], ["system", "user"])
        self.assertIn("capitale de la France", asked[0]["messages"][-1]["content"])
        self.assertNotIn(
            FIRST, json.dumps(asked[0], ensure_ascii=False), "it does not see the answer it is compared with"
        )
        self.assertEqual(self.said(), [FIRST], "nothing is saved before the person chooses")

    def test_the_kept_one_takes_the_place_and_the_first_can_come_back(self):
        api("POST", self.path + "/second-answer", {"model": OTHER})
        self.ended()
        for second, text in ((True, SECOND), (True, SECOND), (False, FIRST), (True, SECOND)):
            status, view = api("POST", self.path + "/second-answer/keep", {"second": second})[:2]
            self.assertEqual((status, view["kept"], self.said()), (200, second, [text]))
        U.turn(self.id, {"message": "Et celle de l'Italie ?"})
        status, refused = api("POST", self.path + "/second-answer/keep", {"second": False})[:2]
        self.assertEqual((status, refused["error"]["code"]), (409, "conflict"), "the conversation went on")
        self.assertEqual(self.said(), [SECOND, FIRST])

    def test_what_cannot_be_compared_is_said(self):
        self.assertEqual(api("GET", self.path + "/second-answer")[0], 404)
        self.assertEqual(api("POST", self.path + "/second-answer", {})[0], 400)
        self.assertEqual(api("POST", self.path + "/second-answer", {"model": "absent:1b"})[0], 404)
        self.assertEqual(api("POST", self.path + "/second-answer/keep", {"second": True})[0], 409)
        self.assertEqual(api("POST", self.path + "/second-answer/keep", {"second": "oui"})[0], 400)
        empty = "/api/v1/conversations/%s/second-answer" % U.new_conversation()
        self.assertEqual(api("POST", empty, {"model": OTHER})[0], 400, "nothing was asked yet")

    def test_closing_stops_it(self):
        began, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def slow(body):
            if body.get("model") == OTHER:
                began.set()
                go.wait(5)
            return answering(body)

        T.REPONDEUR[:] = [slow]
        api("POST", self.path + "/second-answer", {"model": OTHER})
        self.assertTrue(began.wait(5))
        held = second_answer.HELD[self.id]
        self.assertEqual(api("DELETE", self.path + "/second-answer")[0], 200)
        go.set()
        self.assertEqual(api("GET", self.path + "/second-answer")[0], 404)
        end = time.monotonic() + 5
        while held["state"] == "running" and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual((held["state"], held["text"]), ("stopped", ""))

    def test_an_answer_that_fails_is_said(self):
        T.REPONDEUR[:] = [lambda body: [{"content": ""}]]
        api("POST", self.path + "/second-answer", {"model": OTHER})
        _status, view = self.ended()
        self.assertEqual(view["state"], "failed")
        self.assertTrue(view["error"])

    def test_only_the_last_comparisons_are_held(self):
        for number in range(second_answer.MOST_HELD + 3):
            second_answer.HELD[f"old{number}"] = {"state": "done", "stop": threading.Event()}
        api("POST", self.path + "/second-answer", {"model": OTHER})
        self.ended()
        self.assertEqual(len(second_answer.HELD), second_answer.MOST_HELD)
        self.assertIn(self.id, second_answer.HELD)


class Panel(WithTwoModels, W.Online):
    """In a real Chrome: the panel over the conversation, both themes, then on a phone."""

    PANEL = "document.querySelector('.second-panel')"

    def setUp(self):
        W.Online.setUp(self)
        WithTwoModels.setUp(self)

    def compare(self):
        self.click("document.querySelector('.thread .beside')")
        self.click(f"[...document.querySelectorAll('[role=menuitem]')].find(e => e.innerText.includes('{OTHER}'))")
        self.page.attendre("%s?.innerText.includes(%s)" % (self.PANEL, json.dumps(SECOND)))

    def test_two_answers_side_by_side_then_one_is_kept(self):
        self.open("/chat", ".pick-model")
        self.say("Quelle est la capitale de la France ?")
        self.answer(FIRST)
        self.compare()
        self.page.attendre("!!%s" % self.button("Garder celle-ci", self.PANEL))
        self.assertIn(FIRST, self.js(self.PANEL + ".innerText"))
        boxes = (
            "[...document.querySelectorAll('.second-panel section')].map(s => Math.round(s.getBoundingClientRect().%s))"
        )
        self.assertEqual(len(set(self.js(boxes % "top"))), 1, "side by side")
        self.assertIn("capitale de la France", self.js(self.PANEL + ".querySelector('h2').innerText"))
        heads = "[...document.querySelectorAll('.second-panel section header')].map(s => Math.round(s.offsetHeight))"
        self.assertEqual(len(set(self.js(heads))), 1, "two heads of the same height")
        self.clean("second")
        self.click(self.button("Garder celle-ci", self.PANEL))
        self.answer(SECOND)
        self.click(self.button("Reprendre celle-ci", self.PANEL))
        self.answer(FIRST)
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True
        )
        self.page.attendre("new Set(%s).size === 2" % (boxes % "top"))
        self.assertLessEqual(self.js("document.documentElement.scrollWidth"), 390)
        self.shot("second-phone")
        self.click("document.querySelector('.second-panel .close')")
        self.page.attendre("!%s && document.activeElement?.classList.contains('beside')" % self.PANEL)
        end = time.monotonic() + 5
        while second_answer.HELD and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(second_answer.HELD, {}, "closing forgets it")


# The tests of the page helpers are run by their own file.
for _name in [name for name in dir(W.Online) if name.startswith("test_")]:
    setattr(Panel, _name, None)


if __name__ == "__main__":
    unittest.main()
