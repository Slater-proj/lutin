"""The bench that measures the project map (2.2 step 5, ADR 0041): tools/map_measure.py.

It proves the bench, not the map: on the fake engine of tests/test_engine.py a naive player plays the questions (with
the map: `carte`, then the closest node, then `lire_source`; without it: `rappeler`). The verdict that turns the map on
is the one of a real model on the maintainer's machine."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1_turns as U  # its server and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import map_measure as M  # noqa: E402
from lutin import map_jobs, project_index, store  # noqa: E402

T, A = U.T, U.A
ROOT = Path(__file__).resolve().parent.parent
SET = M.load_set()
FIXTURE_IDS = {c["id"] for p in SET["projects"] for c in p["conversations"]}


def words(text):
    return set(re.findall(r"\w{4,}", M.normalised(text)))


def summarise(text):
    """The fake summary of a node: its text as it is, cut, and its four most frequent long words as keywords."""
    body = " ".join(text.replace("<texte>", "").replace("</texte>", "").split())
    counts = {}
    for word in re.findall(r"\w{5,}", M.normalised(body)):
        counts[word] = counts.get(word, 0) + 1
    keywords = sorted(counts, key=lambda w: (-counts[w], w))[:4]
    return body[:700] + "\nMots-clés : " + ", ".join(keywords)


def call(tool, **args):
    return [T.appel_outil(tool, **args)]


def player(body, writer=None):
    """The naive player of the fake engine: summaries, decisions, and the two ways to look for an answer."""
    messages = body.get("messages") or []
    first = str((messages[0] if messages else {}).get("content") or "")
    last = str((messages[-1] if messages else {}).get("content") or "")
    if "<texte>" in last:
        return [{"content": '{"decisions": []}'}] if "JSON" in first else [{"content": summarise(last)}]
    offered = {tool["function"]["name"] for tool in body.get("tools") or ()}
    if not offered:
        return [{"content": "."}]  # the scribe's sheet, or another call without tools
    start = max(i for i, m in enumerate(messages) if m.get("role") == "user")
    question = str(messages[start].get("content") or "")
    results = [str(m.get("content") or "") for m in messages[start + 1 :] if m.get("role") == "tool"]
    if writer and not results:
        return call("ecrire", chemin=writer, contenu="non")
    if not results:
        return call("carte") if "carte" in offered else call("rappeler", requete=question)
    if "carte" in offered and len(results) < 4:
        lines = re.findall(r"^- \[([^\]]+)\] (.*)$", results[-1], re.MULTILINE)
        if lines:
            asked = words(question)
            best, line = max(lines, key=lambda item: len(asked & words(item[1])))
            if not asked & words(line):
                return call("rappeler", requete=question)
            return call("carte", noeud=best) if best.startswith("topic:") else call("lire_source", id=best)
    return [{"content": results[-1][:400]}]


class Pure(unittest.TestCase):
    def test_evidence_is_compared_without_case_accents_or_spaces(self):
        self.assertTrue(M.is_found("On a pris la LAINE  de bois.", {"evidence": ["laine de bois"]}))
        self.assertTrue(M.is_found("décalée en Semaine 17", {"evidence": ["semaine 17"]}))
        self.assertTrue(M.is_found("Electricite;6200", {"evidence": ["électricité;6200"]}))
        self.assertFalse(M.is_found("rien de tel", {"evidence": ["laine de bois"]}))

    def test_an_overview_needs_its_count_and_alternatives_count_once(self):
        question = {"evidence": ["SHT31", ["3,2 bars", "3.2 bars"], "8765"], "need": 3}
        self.assertFalse(M.is_found("3,2 bars puis 3.2 bars, SHT31", question), "one fact said twice is one")
        self.assertTrue(M.is_found("3.2 bars, SHT31, port 8765", question))
        self.assertEqual(M.evidence_found("SHT31", question["evidence"]), 1)

    def test_a_turn_is_read_from_its_events(self):
        events = [
            {"type": "tool_call", "name": "carte"},
            {"type": "tool_result", "name": "carte", "text": "a" * 40},
            {"type": "tool_call", "name": "lire_source"},
            {"type": "tool_result", "name": "lire_source", "text": "b" * 60},
            {"type": "text", "text": "Ré"},
            {"type": "text", "text": "ponse"},
            {"type": "error", "message": "boom"},
        ]
        turn = M.read_turn(events, "c" * 20)
        self.assertEqual(turn["tools"], ["carte", "lire_source"])
        self.assertEqual(turn["tool_calls"], 2)
        self.assertEqual(turn["answer"], "Réponse")
        self.assertEqual(turn["errors"], ["boom"])
        self.assertEqual(
            turn["tokens"], M.estimate_tokens(41 + 60 + 20), "the results, the line between them, the index line"
        )
        self.assertGreater(M.read_turn(events, "c" * 400)["tokens"], turn["tokens"])
        self.assertEqual(M.read_turn([])["tokens"], 0)

    def test_found_is_what_a_tool_returned_and_answered_is_what_the_model_said(self):
        question = {"evidence": ["SHT31"]}
        said = M.score(question, M.read_turn([{"type": "text", "text": "La SHT31."}]))
        self.assertEqual((said["found"], said["answered"]), (False, True))
        read = M.score(question, M.read_turn([{"type": "tool_result", "text": "sonde SHT31"}]))
        self.assertEqual((read["found"], read["answered"]), (True, False))

    def test_the_verdict_keeps_only_better_and_not_dearer(self):
        def arm(found, tokens):
            return {"found_rate": found, "mean_tokens": tokens}

        self.assertTrue(M.verdict(arm(0.8, 120), arm(0.5, 100))["keep"], "20 % more is allowed")
        self.assertFalse(M.verdict(arm(0.8, 121), arm(0.5, 100))["keep"], "more than 20 % is not")
        self.assertFalse(M.verdict(arm(0.5, 50), arm(0.5, 100))["keep"], "as good is not better")
        self.assertFalse(M.verdict(arm(0.4, 50), arm(0.5, 100))["keep"])
        self.assertTrue(M.verdict(arm(0.6, 0), arm(0.5, 0))["keep"])
        self.assertFalse(M.verdict(arm(0.6, 1), arm(0.5, 0))["keep"])
        self.assertEqual(len(M.verdict(arm(0.8, 120), arm(0.5, 100))["why"]), 2)

    def test_the_summary_counts_each_run(self):
        rows = [
            {
                "map": {"found": True, "answered": False, "tool_calls": 3, "tokens": 30},
                "plain": {"found": False, "answered": False, "tool_calls": 1, "tokens": 10},
            },
            {
                "map": {"found": False, "answered": True, "tool_calls": 1, "tokens": 10},
                "plain": {"found": True, "answered": True, "tool_calls": 1, "tokens": 20},
            },
        ]
        self.assertEqual(
            M.summary(rows, "map"),
            {"questions": 2, "found_rate": 0.5, "answered_rate": 0.5, "mean_calls": 2.0, "mean_tokens": 20.0},
        )
        self.assertEqual(M.summary(rows, "plain")["answered_rate"], 0.5)
        self.assertEqual(M.summary(rows, "plain")["mean_tokens"], 15.0)
        self.assertEqual(M.summary([], "map")["questions"], 0)


class TheSet(unittest.TestCase):
    def test_two_projects_and_every_kind_in_both_languages(self):
        self.assertEqual({p["id"] for p in SET["projects"]}, {"serre", "longere"})
        cells = {(q["project"], q["kind"], q["lang"]) for q in SET["questions"]}
        self.assertEqual(len(SET["questions"]), 16)
        self.assertEqual(len(cells), 16, "each project asks each kind once in each language")
        self.assertEqual({q["kind"] for q in SET["questions"]}, {"decision", "where", "changed", "overview"})
        self.assertEqual(len({q["id"] for q in SET["questions"]}), 16)

    def test_every_question_can_be_answered_from_its_sources(self):
        projects = {p["id"]: p for p in SET["projects"]}
        for question in SET["questions"]:
            project = projects[question["project"]]
            texts = []
            for source in question["sources"]:
                kind, _, key = source.partition(":")
                if kind == "conv":
                    found = [c for c in project["conversations"] if c["id"] == key]
                    self.assertEqual(len(found), 1, source)
                    texts += [m["content"] for m in found[0]["messages"]]
                elif kind == "file":
                    self.assertIn(key, project["files"], source)
                    texts.append(project["files"][key])
                else:
                    self.assertEqual(source, "project:" + project["id"])
                    texts += [m["content"] for c in project["conversations"] for m in c["messages"]]
            self.assertTrue(M.is_found("\n".join(texts), question), question["id"])
            if question["kind"] == "overview":
                self.assertGreaterEqual(question["need"], 3)


class Bench(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="map-measure-"))
        self.bench = M.Bench(M.Client(T.BASE, A.TOKEN), SET, self.root, num_ctx=32768, log=lambda *_: None)
        for patch in (
            mock.patch.object(A, "read_config", lambda: {"emplacements": self.bench.workspaces()}),
            mock.patch.object(A, "settings", lambda real=A.settings: dict(real(), index_fichiers_projet=True)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        for conversation in store.ids():
            store.delete(conversation)
        T.REPONDEUR[:] = [player]
        self.addCleanup(T.REPONDEUR.clear)
        for project in ("serre", "longere"):
            self.addCleanup(project_index.clear, project)
            self.addCleanup(map_jobs.clear, project)
            self.addCleanup(map_jobs.set_state, project, map_jobs.OFF)
        self.addCleanup(lambda: [store.delete(c) for c in store.ids()])

    def test_the_two_runs_are_played_and_counted(self):
        report = self.bench.run()
        self.assertEqual(set(report["nodes"]), {"serre", "longere"})
        self.assertTrue(all(count > 0 for count in report["nodes"].values()), report["nodes"])
        self.assertEqual(len(report["questions"]), 16)
        for row in report["questions"]:
            with_map, without = row[M.WITH], row[M.WITHOUT]
            self.assertEqual(with_map["tools"][0], "carte", row["id"])
            self.assertEqual(without["tools"], ["rappeler"], row["id"])
            self.assertEqual(with_map["tool_calls"], len(with_map["tools"]))
            self.assertGreater(without["tokens"], 0, row["id"])
            self.assertEqual(with_map["errors"], [], row["id"])
        read = [row[M.WITH] for row in report["questions"] if "lire_source" in row[M.WITH]["tools"]]
        self.assertTrue(read, "the player opens sources through the map")
        self.assertEqual(report["summary"][M.WITH], M.summary(report["questions"], M.WITH))
        self.assertEqual(report["summary"][M.WITHOUT], M.summary(report["questions"], M.WITHOUT))
        self.assertEqual(report["verdict"], M.verdict(report["summary"][M.WITH], report["summary"][M.WITHOUT]))
        self.assertEqual(set(store.ids()), FIXTURE_IDS, "the conversations of the questions are gone")
        text = M.markdown(report)
        self.assertIn("**Verdict: ", text)
        self.assertEqual(text.count("| serre-") + text.count("| longere-"), 16)

    def test_the_index_line_is_counted_only_with_the_map(self):
        self.bench.install()
        self.bench.write_map("serre")
        question = next(q for q in SET["questions"] if q["id"] == "serre-decision-fr")
        line = map_jobs.index_line("serre", 32768)
        self.assertTrue(line)
        with mock.patch.object(M, "read_turn", wraps=M.read_turn) as read:
            self.bench.ask(question, M.WITH)
            self.assertEqual(read.call_args_list[0].args[1], line)
            map_jobs.set_state("serre", map_jobs.OFF)
            self.bench.ask(question, M.WITHOUT)
            self.assertEqual(read.call_args_list[2].args[1], "")

    def test_an_approval_is_refused_and_nothing_is_written(self):
        self.bench.install()
        T.REPONDEUR[:] = [lambda body: player(body, writer="ecrit.txt")]
        question = next(q for q in SET["questions"] if q["id"] == "serre-decision-fr")
        row = self.bench.ask(question, M.WITHOUT)
        self.assertEqual(row["tools"][0], "ecrire")
        self.assertFalse((self.root / "serre" / "ecrit.txt").exists())
        self.assertEqual(set(store.ids()), FIXTURE_IDS)


class Command(unittest.TestCase):
    def test_the_command_measures_on_its_own_folder_and_leaves_the_persons_data_alone(self):
        work = Path(tempfile.mkdtemp(prefix="map-measure-cmd-"))
        person, temporary, out = work / "donnees-personne", work / "tmp", work / "rapport"
        person.mkdir()
        temporary.mkdir()
        (person / "reglages.json").write_text('{"modele": "a-moi"}', encoding="utf-8")
        mini = dict(
            SET, questions=[q for q in SET["questions"] if q["id"] in ("serre-decision-fr", "longere-where-fr")]
        )
        (work / "set.json").write_text(json.dumps(mini), encoding="utf-8")
        env = dict(
            os.environ,
            LUTIN_DONNEES=str(person),
            LUTIN_HOME="",
            TMPDIR=str(temporary),
            TMP=str(temporary),
            TEMP=str(temporary),
        )
        T.REPONDEUR[:] = [player]
        self.addCleanup(T.REPONDEUR.clear)
        done = subprocess.run(
            [
                sys.executable,
                str(ROOT / "tools" / "map_measure.py"),
                "--model",
                T.INSTALLES[0],
                "--url",
                "http://127.0.0.1:%d" % T.S_OLLAMA.server_address[1],
                "--out",
                str(out),
                "--set",
                str(work / "set.json"),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-3000:])
        self.assertIn("Verdict: ", done.stdout)
        report = json.loads((out / "map_measure.json").read_text(encoding="utf-8"))
        self.assertEqual([row["id"] for row in report["questions"]], ["serre-decision-fr", "longere-where-fr"])
        self.assertTrue(
            report["questions"][1]["plain"]["found"], "only budget.csv holds it: the files are in the recall"
        )
        self.assertEqual(report["meta"]["model"], T.INSTALLES[0])
        self.assertTrue((out / "map_measure.md").read_text(encoding="utf-8").startswith("# Measure of the project map"))
        self.assertEqual([p.name for p in person.iterdir()], ["reglages.json"], "the person's data folder is untouched")
        self.assertEqual(json.loads((person / "reglages.json").read_text(encoding="utf-8")), {"modele": "a-moi"})
        self.assertEqual(list(temporary.glob("lutin-map-measure-*")), [], "the temporary folder is removed")


if __name__ == "__main__":
    unittest.main()
