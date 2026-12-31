"""What happened on this machine, in lanes (3.0 C.5): read from the records that exist, on the real server of tests/test_api_v1.py."""

import time
import unittest
from datetime import datetime
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import mission, observatory, outbound_log, scheduled_tasks, store, timeline  # noqa: E402

A = V.A
NOW = 1_766_600_000.0


def setUpModule():
    V.setUpModule()


def at(seconds, form="%Y-%m-%d %H:%M:%S"):
    """The date of `seconds` before NOW, as the records write it."""
    return datetime.fromtimestamp(NOW - seconds).strftime(form)


class Timeline(unittest.TestCase):
    def setUp(self):
        self.kept = {"turns": [], "missions": [], "tasks": [], "actions": [], "sends": []}
        for target, name, value in (
            (observatory, "read", lambda n=400: self.kept["turns"]),
            (mission, "read", lambda: self.kept["missions"]),
            (scheduled_tasks, "read", lambda: self.kept["tasks"]),
            (A, "read_log", lambda n=200: self.kept["actions"]),
            (outbound_log, "entries", lambda *a, **k: self.kept["sends"]),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        store.write({"id": "0000c501", "titre": "Tri des photos", "messages": [{"role": "user", "content": "x"}]})
        self.addCleanup(store.delete, "0000c501")

    def lanes(self, hours=24):
        return {lane["id"]: lane["blocks"] for lane in timeline.read(hours, NOW)["lanes"]}

    def test_the_calls_of_one_answer_are_one_block_and_two_answers_are_two(self):
        call = {"type": "tour", "conv": "0000c501", "modele": "qwen", "jetons": 10, "duree_s": 20}
        self.kept["turns"] = [
            {**call, "quand": at(100)},
            {**call, "quand": at(160)},
            {**call, "quand": at(4000)},
            {**call, "quand": at(100), "conv": "gone"},
            {"type": "outil", "conv": "0000c501", "quand": at(90)},
            {**call, "quand": at(3600 * 30)},
        ]
        blocks = self.lanes()["answers"]
        self.assertEqual([(b["count"], b["tokens"], b["conversation"]) for b in blocks][:1], [(1, 10, "0000c501")])
        last = next(b for b in blocks if b["count"] == 2)
        self.assertEqual((last["start"], last["end"]), (NOW - 180, NOW - 100))
        self.assertEqual((last["title"], last["model"], last["state"]), ("Tri des photos", "qwen", "done"))
        gone = next(b for b in blocks if b["title"] == "")
        self.assertEqual(gone["conversation"], "", "a conversation deleted since has no link")
        self.assertEqual(len(blocks), 3, "what is older than the time asked for is left out")

    def test_over_a_week_what_happened_within_half_an_hour_is_one_block(self):
        call = {"type": "tour", "conv": "0000c501", "modele": "qwen", "jetons": 10, "duree_s": 1}
        self.kept["turns"] = [{**call, "quand": at(5000)}, {**call, "quand": at(6000)}]
        self.assertEqual([len(self.lanes(hours)["answers"]) for hours in (24, 168)], [2, 1])

    def test_the_missions_say_how_they_ended_and_one_that_works_goes_up_to_now(self):
        base = {"id": "a", "nom": "Mission", "conv": "", "tours": 3}
        self.kept["missions"] = [
            {**base, "etat": "en_cours", "debut": NOW - 600, "fin": 0},
            {**base, "etat": "terminee", "debut": NOW - 5000, "fin": NOW - 4000, "bilan": "fini"},
            {**base, "etat": "en_cours", "debut": 0},
            {**base, "etat": "terminee", "debut": NOW - 200_000, "fin": NOW - 190_000},
        ]
        blocks = self.lanes()["agents"]
        self.assertEqual([(b["start"], b["end"]) for b in blocks], [(NOW - 5000, NOW - 4000), (NOW - 600, NOW)])
        self.assertEqual(blocks[1]["state"], "running")

    def test_the_runs_of_the_tasks_the_actions_and_the_sends(self):
        self.kept["tasks"] = [
            {
                "nom": "Veille",
                "historique": [
                    {"date": at(3000, "%Y-%m-%dT%H:%M:%S"), "etat": "ok", "duree_s": 60},
                    {"date": at(7000, "%Y-%m-%dT%H:%M:%S"), "etat": "erreur", "duree_s": 5, "erreur": "x"},
                    {"date": "not a date", "etat": "ok"},
                ],
            }
        ]
        action = {"conversation": "0000c501", "outil": "modifier", "cible": "src/a.py", "issue": "ok"}
        self.kept["actions"] = [
            {**action, "ts": at(50, "%Y-%m-%dT%H:%M:%S")},
            {**action, "ts": at(60, "%Y-%m-%dT%H:%M:%S")},
            {**action, "ts": at(70, "%Y-%m-%dT%H:%M:%S"), "outil": "executer", "cible": "make", "issue": "erreur : 2"},
        ]
        send = {"service": "Mistral", "place": "internet", "conversation": "0000c501", "status": "done", "seconds": 4}
        self.kept["sends"] = [
            {**send, "id": "s2", "at": at(40, "%Y-%m-%dT%H:%M:%S"), "cost": 0.02},
            {**send, "id": "s1", "at": at(60, "%Y-%m-%dT%H:%M:%S"), "cost": 0.01},
            {
                **send,
                "id": "s0",
                "at": at(9000, "%Y-%m-%dT%H:%M:%S"),
                "service": "",
                "host": "example.org",
                "status": "failed",
            },
        ]
        lanes = self.lanes()
        self.assertEqual(
            [(b["title"], b["state"]) for b in lanes["automations"]], [("Veille", "failed"), ("Veille", "done")]
        )
        (change,) = lanes["changes"]
        self.assertEqual((change["targets"], change["count"], change["state"]), (["make", "src/a.py"], 3, "failed"))
        failed, sent = lanes["outside"]
        self.assertEqual((failed["title"], failed["state"]), ("example.org", "failed"))
        self.assertEqual((sent["count"], sent["cost"], sent["send"], sent["place"]), (2, 0.03, "s2", "internet"))

    def test_a_send_stopped_cut_or_under_way_is_not_said_done(self):
        send = {"service": "Mistral", "place": "internet", "seconds": 1}
        self.kept["sends"] = [
            {**send, "id": status + str(ago), "at": at(ago, "%Y-%m-%dT%H:%M:%S"), "status": status}
            for ago, status in ((30, "unfinished"), (3000, "stopped"), (9000, "unfinished"), (15000, "done"))
        ]
        self.assertEqual([b["state"] for b in self.lanes()["outside"]], ["done", "stopped", "stopped", "running"])

    def test_a_record_cut_short_of_the_time_asked_for_says_where_it_begins(self):
        call = {"type": "outil", "conv": "", "quand": at(500)}
        self.kept["turns"] = [{**call, "quand": at(7200)}, *([call] * (timeline.ANSWERS_READ - 1))]
        begins = {lane["id"]: lane["begins"] for lane in timeline.read(24, NOW)["lanes"]}
        self.assertEqual(begins, {**dict.fromkeys(timeline.LANES), "answers": NOW - 7200})
        self.assertIsNone(timeline.read(1, NOW)["lanes"][0]["begins"], "it covers the hour asked for")
        self.kept["turns"].pop()
        self.assertIsNone(timeline.read(24, NOW)["lanes"][0]["begins"], "a short record is whole")

    def test_the_most_recent_blocks_are_kept_and_the_rest_counted(self):
        self.kept["missions"] = [
            {"id": "a", "nom": str(n), "etat": "terminee", "debut": NOW - 10_000 + n, "fin": NOW - 5000}
            for n in range(timeline.MAX_BLOCKS + 5)
        ]
        lane = next(one for one in timeline.read(24, NOW)["lanes"] if one["id"] == "agents")
        self.assertEqual((len(lane["blocks"]), lane["more"], lane["blocks"][0]["title"]), (timeline.MAX_BLOCKS, 5, "5"))

    def test_the_route_answers_and_refuses_a_time_out_of_range(self):
        status, said = V.call("GET", "/api/v1/timeline", V.OWNER)
        self.assertEqual(status, 200, said)
        self.assertEqual([lane["id"] for lane in said["lanes"]], list(timeline.LANES))
        self.assertAlmostEqual(said["to"] - said["from"], 24 * 3600, delta=1)
        self.assertAlmostEqual(said["to"], time.time(), delta=60)
        for value in ("0", "169", "x", "-3"):
            self.assertEqual(V.call("GET", "/api/v1/timeline?hours=" + value, V.OWNER)[0], 400, value)


if __name__ == "__main__":
    unittest.main()
