"""The tool `carte` in a real turn (2.2 step 2, ADR 0038), on a real server with the fake engine of tests/test_engine.py.

A conversation of a project whose map is on and written is offered `carte`; the model opens the root, then a topic; a
project whose map is off, or not written yet, is not offered the tool.
"""

import json
import unittest
from unittest import mock

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import map_jobs, projects, store  # noqa: E402

T, A, api = U.T, U.A, U.api


def run(conversation, message, *steps):
    scenario = [list(step) if isinstance(step, (list, tuple)) else [{"content": step}] for step in steps]
    status, _, events = U.turn(conversation, {"message": message}, scenario, approve=lambda event: True)
    assert status == 200 and events[-1]["type"] == "end", (status, events if status != 200 else events[-3:])
    return events


def offered(request):
    return {tool["function"]["name"] for tool in request.get("tools") or ()}


def model(messages):
    text = messages[-1]["content"]
    word = "pompe" if "pompe" in text else "divers"
    return "Résumé sur %s.\nMots-clés : %s" % (word, word)


class MapTool(unittest.TestCase):
    def setUp(self):
        # the work folder of the test server as the main folder, and its project in the test's own database (the test
        # server has no configuration file to add one through the API)
        patch = mock.patch.object(A, "read_config", lambda: {"emplacements": {"travail": str(T.PROJET)}})
        patch.start()
        self.addCleanup(patch.stop)
        self.project = "principal"
        for conversation in store.ids():  # the conversations other tests of this server left
            store.delete(conversation)
        with store.LOCK:
            store.connection().execute(
                "INSERT OR IGNORE INTO projects (id, name, created) VALUES (?, 'Carte', '2026-12-10')", (self.project,)
            )
        self.conversation = U.new_conversation()
        self.addCleanup(store.delete, self.conversation)
        conversation = A.conv_read(self.conversation)
        conversation["travail"] = self.project
        store.write(conversation)
        self.assertEqual(projects.of_conversation_id(self.conversation), self.project)
        for ident in ("0000map1", "0000map2"):
            store.write(
                {
                    "id": ident,
                    "titre": "Réglage de la pompe",
                    "maj": "2026-12-01 10:00",
                    "travail": self.project,
                    "messages": [
                        {"role": "user", "content": "Règle la pompe à 3 bars"},
                        {"role": "assistant", "content": "La pompe est réglée à 3 bars."},
                    ],
                }
            )
            self.addCleanup(store.delete, ident)
        self.addCleanup(map_jobs.clear, self.project)
        self.addCleanup(map_jobs.set_state, self.project, map_jobs.OFF)

    def write_the_map(self):
        map_jobs.set_state(self.project, map_jobs.ON)
        while map_jobs.run_one(self.project, model) is not None:
            pass

    def test_the_model_opens_the_map_then_a_topic(self):
        self.write_the_map()
        start = len(T.RECUES)
        topic = "topic:%s:pompe" % self.project
        events = run(
            self.conversation,
            "Qu'avons-nous décidé pour la pompe ?",
            [T.appel_outil("carte")],
            [T.appel_outil("carte", noeud=topic)],
            "Elle est réglée à 3 bars.",
        )
        self.assertIn("carte", offered(T.RECUES[start]))
        results = [e["text"] for e in events if e["type"] == "tool_result" and e["name"] == "carte"]
        self.assertEqual(len(results), 2, [e["type"] for e in events])
        self.assertIn("project:" + self.project, results[0])
        self.assertIn(topic, results[0])
        self.assertIn("conv:0000map1", results[1])
        self.assertIn("Résumé sur pompe", results[1])

    def test_not_offered_when_the_map_is_off_or_empty(self):
        map_jobs.set_state(self.project, map_jobs.ON)
        start = len(T.RECUES)
        run(self.conversation, "Et alors ?", "Rien.")
        self.assertNotIn("carte", offered(T.RECUES[start]), "on, but nothing written yet")
        self.write_the_map()
        map_jobs.set_state(self.project, map_jobs.OFF)
        start = len(T.RECUES)
        run(self.conversation, "Et alors ?", "Rien.")
        self.assertNotIn("carte", offered(T.RECUES[start]), "written, but off")
        self.assertIn("project:" + self.project, json.dumps([n["id"] for n in map_jobs.nodes(self.project)]))


class Routes(MapTool):
    """The Map tab's routes."""

    def url(self, rest=""):
        return "/api/v1/projects/%s/map%s" % (self.project, rest)

    def test_the_map_its_state_and_its_nodes(self):
        status, view = api("GET", self.url())
        self.assertEqual((status, view["state"], view["nodes"]), (200, "off", []))
        self.assertGreater(view["pending"], 0, "the work left is counted even when the map is off")
        status, view = api("PUT", self.url("/state"), {"state": "on"})
        self.assertEqual((status, view["state"]), (200, "on"))
        self.write_the_map()
        view = api("GET", self.url())[1]
        self.assertEqual(view["pending"], 0)
        by_id = {node["id"]: node for node in view["nodes"]}
        part = by_id["part:0000map1:0"]
        self.assertEqual((part["level"], part["parent"], part["fresh"]), ("part", "conv:0000map1", True))
        self.assertEqual(part["sources"], [{"conversation": "0000map1", "first": 0, "last": 1}])
        self.assertEqual(by_id["project:" + self.project]["parent"], "")

    def test_what_is_refused(self):
        self.assertEqual(api("GET", "/api/v1/projects/nowhere/map")[0], 404)
        status, answer = api("PUT", self.url("/state"), {"state": "maybe"})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertEqual(api("PUT", self.url("/state"), {"state": "on", "more": 1})[0], 400)
        status, answer = api("POST", self.url("/run"), {})
        self.assertEqual((status, answer["error"]["code"]), (409, "map_off"))
        status, answer = api("POST", self.url("/nodes/conv:nowhere/regenerate"), {})
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"))

    def test_run_now_and_regenerate(self):
        api("PUT", self.url("/state"), {"state": "paused"})
        self.write_the_map()
        map_jobs.set_state(self.project, map_jobs.PAUSED)
        status, answer = api("POST", self.url("/run"), {})
        self.assertEqual(status, 202, answer)
        status, view = api("POST", self.url("/nodes/%s/regenerate" % "part%3A0000map1%3A0"), {})
        self.assertEqual(status, 200, view)
        stale = sorted(node["id"] for node in view["nodes"] if not node["fresh"])
        self.assertEqual(
            stale,
            sorted(["part:0000map1:0", "conv:0000map1", "topic:%s:pompe" % self.project, "project:" + self.project]),
        )
        self.assertEqual(view["pending"], 4, [job.node for job in map_jobs.pending(self.project)])


if __name__ == "__main__":
    unittest.main()
