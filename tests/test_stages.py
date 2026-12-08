"""The fixed stages of a turn (lutin.stages, OBS-005): each event belongs to one named stage of the runtime, so that two
traces can be compared stage by stage.

Fixed here: every event type the agent emits, as the v1 table lists them, has a stage, and every stage is used; the
envelope the log makes carries the stage of its type (a type this version does not know has none, and a given stage is
kept); the stream the page reads is the same as before (no `stage` in it); a stored event gives its stage back; the replay
and the metrics show the stages (a turn's path, the events per stage in the fixed order); two turns are compared by their
stage paths.
"""

import json
import unittest
from pathlib import Path

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import api_v1, events, metrics, replay, stages, traces  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def stored(name="replay_stored_events.json"):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Table(unittest.TestCase):
    def test_every_event_type_of_the_stream_has_a_stage(self):
        missing = sorted(set(api_v1.EVENTS) - set(stages.BY_TYPE))
        self.assertEqual(missing, [], "an event type the agent emits has no stage (src/lutin/stages.py)")

    def test_every_streamed_trace_type_has_a_stage(self):
        self.assertEqual([t for t in traces.STREAMED if not stages.of(t)], [])

    def test_the_stages_of_the_table_are_the_fixed_ones_and_each_is_used(self):
        self.assertEqual(set(stages.BY_TYPE.values()), set(stages.STAGES))
        self.assertEqual(len(set(stages.STAGES)), len(stages.STAGES))

    def test_the_names_are_fixed(self):
        self.assertEqual(
            stages.STAGES, ("accept", "prepare", "model", "security", "tool", "plan", "notice", "failure", "close")
        )

    def test_the_stage_of_the_events_that_matter(self):
        pairs = {
            "debut": "accept",
            "contexte": "prepare",
            "texte": "model",
            "outil": "tool",
            "resultat": "tool",
            "approbation": "security",
            "erreur": "failure",
            "fin": "close",
        }
        self.assertEqual({t: stages.of(t) for t in pairs}, pairs)

    def test_an_unknown_type_has_no_stage(self):
        self.assertEqual(stages.of("from-the-future"), "")


class Envelope(unittest.TestCase):
    def test_the_envelope_carries_the_stage_of_its_type(self):
        log = events.Log()
        e = log.append("c1", {"type": "outil", "nom": "lire"})
        self.assertEqual(e.stage, "tool")
        self.assertEqual(log.append("c1", {"type": "fin"}).stage, "close")

    def test_an_unknown_type_has_an_empty_stage_and_a_given_stage_is_kept(self):
        log = events.Log()
        self.assertEqual(log.append("c1", {"type": "from-the-future"}).stage, "")
        self.assertEqual(log.append("c1", {"type": "outil"}, stage="security").stage, "security")

    def test_the_event_the_page_reads_does_not_change(self):
        e = events.Log().append("c1", {"type": "texte", "texte": "Hello"})
        self.assertEqual(e.event(), {"type": "texte", "texte": "Hello", "seq": 1})
        self.assertNotIn("stage", e.payload)


class Stored(unittest.TestCase):
    def test_the_page_stream_has_no_stage_and_the_stored_trace_gives_it_back(self):
        conv = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        seen = T.chat(
            "Read it", conv, reponses=[[T.appel_outil("lire", chemin="missing.txt")], [{"content": "Not there."}]]
        )
        self.assertFalse([e for e in seen if "stage" in e], "the stream the page reads is unchanged")
        trace = T.appel("GET", f"/conversations/{conv}/trace")["events"]
        self.assertTrue(all("stage" in e for e in trace))
        by_type = {e["type"]: e["stage"] for e in trace}
        self.assertEqual(
            (by_type["start"], by_type["tool_call"], by_type["text"], by_type["end"]),
            ("accept", "tool", "model", "close"),
        )
        self.assertEqual([e["stage"] for e in traces.read(conv)], [stages.of(e["type"]) for e in traces.read(conv)])

    def test_a_damaged_event_keeps_the_stage_of_the_type_it_had(self):
        broken = {"type": "texte", "payload": "not json", "id": "x", "seq": 1}
        self.assertEqual(traces._decoded(broken)["stage"], "model")
        self.assertEqual(traces._decoded(broken)["type"], "damaged")


class Reading(unittest.TestCase):
    def test_a_replayed_turn_shows_its_stages_in_order(self):
        turn = replay.build(stored(), "c1")["turns"][0]
        self.assertEqual(turn["stages"], ["accept", "prepare", "tool", "model", "close"])
        self.assertEqual([s["stage"] for s in turn["steps"]][:3], ["accept", "prepare", "tool"])

    def test_a_failed_turn_goes_through_the_failure_stage(self):
        turn = replay.build(stored(), "c1")["turns"][1]
        self.assertEqual(turn["stages"], ["accept", "failure", "close"])

    def test_a_recorded_turn_has_stages_too(self):
        recorded = json.loads(
            (Path(__file__).resolve().parent / "eval" / "recordings" / "command_with_approval.json").read_text(
                encoding="utf-8"
            )
        )
        turn = replay.build(recorded["events"])["turns"][0]
        self.assertEqual(turn["stages"], ["prepare", "tool", "security", "notice", "tool", "prepare", "model", "close"])

    def test_the_metrics_count_the_events_of_each_stage_in_the_fixed_order(self):
        found = metrics.compute(stored("metrics_stored_events.json"))["stages"]
        self.assertEqual(list(found), list(stages.STAGES))
        self.assertEqual(found["tool"], 7)
        self.assertEqual(found["failure"], 1)
        self.assertEqual(found["security"], 0, "a stage nothing went through is there, at zero")
        self.assertEqual(sum(found.values()), 23)

    def test_two_turns_are_compared_by_their_stages(self):
        done = replay.build(stored(), "c1")["turns"]
        same = replay.compare(done[0], done[0])
        self.assertEqual((same["same"], same["first_difference"]), (True, None))
        other = replay.compare(done[0], done[1])
        self.assertFalse(other["same"])
        self.assertEqual(other["first_difference"], 1)
        self.assertEqual((other["stages_a"][1], other["stages_b"][1]), ("prepare", "failure"))
        shorter = replay.compare(done[1], {"stages": ["accept"]})
        self.assertEqual(shorter["first_difference"], 1, "one trace ends where the other goes on")


if __name__ == "__main__":
    unittest.main()
