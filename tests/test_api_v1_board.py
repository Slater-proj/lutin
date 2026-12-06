"""`/api/v1/board`: the durable task board on the real server of tests/test_api_v1.py (RUNTIME-020). What is fixed here: reading
is the session's and every change is the configurator's (a paired device may look, not take, finish or review a card); a
card goes through its routes from triage to completed; a claim another worker holds, a token the board took back and a review
by the worker who did the work are refused with their code and a 409; the bodies are checked."""

import unittest

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import task_board, task_tree, tasks  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Board(unittest.TestCase):
    def setUp(self):
        for kind in (*task_tree.NODE_KINDS, "mission"):
            tasks.save(kind, [])
        self.addCleanup(lambda: [tasks.save(kind, []) for kind in (*task_tree.NODE_KINDS, "mission")])

    def add(self, title="Card", **more):
        status, answer = call("POST", "/api/v1/board/cards", dict({"title": title}, **more))
        self.assertEqual(status, 201, answer)
        return answer["id"]

    def columns(self, who=None):
        return {
            n: [c["title"] for c in cards] for n, cards in call("GET", "/api/v1/board", who=who)[1]["columns"].items()
        }

    def test_a_card_goes_from_triage_to_completed_through_its_routes(self):
        ident = self.add("Write the page", triage=True)
        self.assertEqual(self.columns()["triage"], ["Write the page"])
        self.assertEqual(
            call("POST", "/api/v1/board/claim", {"worker": "w1"})[1], {"claim": None}, "triage is out of reach"
        )
        self.assertEqual(call("POST", f"/api/v1/board/cards/{ident}/accept", {})[0], 200)
        taken = call("POST", "/api/v1/board/claim", {"worker": "w1", "ttl": 60})[1]
        self.assertEqual((taken["id"], taken["owner"]), (ident, "w1"))
        self.assertEqual(self.columns()["running"], ["Write the page"])
        beat = call("POST", f"/api/v1/board/cards/{ident}/heartbeat", {"token": taken["token"], "ttl": 120})
        self.assertEqual(beat[0], 200)
        self.assertGreater(beat[1]["expires"], taken["expires"])
        done = call("POST", f"/api/v1/board/cards/{ident}/submit", {"token": taken["token"], "result": "written"})[1]
        self.assertEqual(done["state"], "waiting_approval")
        self.assertEqual(self.columns()["review"], ["Write the page"])
        status, answer = call("POST", f"/api/v1/board/cards/{ident}/review", {"reviewer": "w1", "approve": True})
        self.assertEqual((status, answer["error"]["code"]), (409, "not_independent"))
        status, answer = call("POST", f"/api/v1/board/cards/{ident}/review", {"reviewer": "someone", "approve": True})
        self.assertEqual((status, answer["state"]), (200, "completed"))
        self.assertEqual(self.columns()["completed"], ["Write the page"])

    def test_a_held_card_a_lost_token_and_a_second_claim_are_refused_with_a_409(self):
        ident = self.add("One")
        first = call("POST", "/api/v1/board/claim", {"worker": "w1", "card": ident, "ttl": 10})[1]
        status, answer = call("POST", "/api/v1/board/claim", {"worker": "w2", "card": ident})
        self.assertEqual((status, answer["error"]["code"]), (409, "claimed"))
        task_board.reclaim_expired(first["expires"] + 1)  # the worker went silent
        self.assertEqual(call("POST", "/api/v1/board/reclaim", {})[1], {"reclaimed": []})
        status, answer = call("POST", f"/api/v1/board/cards/{ident}/heartbeat", {"token": first["token"]})
        self.assertEqual((status, answer["error"]["code"]), (409, "lost_claim"))
        status, answer = call("POST", f"/api/v1/board/cards/{ident}/submit", {"token": first["token"]})
        self.assertEqual((status, answer["error"]["code"]), (409, "lost_claim"))
        self.assertEqual(self.columns()["ready"], ["One"], "back on the board")

    def test_reading_is_the_sessions_and_every_change_is_the_configurators(self):
        ident = self.add("One")
        device = V.DEVICE
        self.assertEqual(call("GET", "/api/v1/board", who=device)[0], 200)
        changes = (
            ("POST", "/api/v1/board/cards", {"title": "x"}),
            ("POST", f"/api/v1/board/cards/{ident}/accept", {}),
            ("POST", "/api/v1/board/claim", {"worker": "w"}),
            ("POST", f"/api/v1/board/cards/{ident}/heartbeat", {"token": "t"}),
            ("POST", f"/api/v1/board/cards/{ident}/submit", {"token": "t"}),
            ("POST", f"/api/v1/board/cards/{ident}/fail", {"token": "t"}),
            ("POST", f"/api/v1/board/cards/{ident}/review", {"reviewer": "r", "approve": True}),
            ("POST", "/api/v1/board/reclaim", {}),
        )
        for method, path, body in changes:
            status, answer = call(method, path, body, who=device)
            self.assertEqual((status, answer["error"]["code"]), (403, "configurator"), path)
        self.assertEqual(self.columns()["ready"], ["One"], "nothing moved")

    def test_the_bodies_are_checked(self):
        ident = self.add("One")
        for method, path, body, code in (
            ("POST", "/api/v1/board/cards", {}, "invalid_request"),
            ("POST", "/api/v1/board/cards", {"title": "x", "depends": "a"}, "invalid_request"),
            ("POST", "/api/v1/board/cards", {"title": "x", "owner": "agent"}, "invalid_request"),
            ("POST", "/api/v1/board/claim", {}, "invalid_request"),
            ("POST", "/api/v1/board/claim", {"worker": "w", "ttl": 1}, "invalid_request"),
            ("POST", "/api/v1/board/claim", {"worker": "w", "ttl": True}, "invalid_request"),
            ("POST", "/api/v1/board/claim", {"worker": "w", "card": "task-ffffffff"}, "not_found"),
            ("POST", f"/api/v1/board/cards/{ident}/review", {"reviewer": "r", "approve": "yes"}, "invalid_request"),
            ("POST", f"/api/v1/board/cards/{ident}/review", {"reviewer": "r", "approve": True}, "not_ready"),
            ("POST", f"/api/v1/board/cards/{ident}/accept", {}, "not_ready"),
            ("POST", f"/api/v1/board/cards/{ident}/heartbeat", {}, "invalid_request"),
        ):
            status, answer = call(method, path, body)
            self.assertEqual(answer["error"]["code"], code, (path, body))
            self.assertIn(status, (400, 404, 409))


if __name__ == "__main__":
    unittest.main()
