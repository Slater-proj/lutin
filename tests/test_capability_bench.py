"""Provider benchmark of capabilities, not only speed (V2 PROVIDER-004).

The bench keeps the four tests of `lutin bench` (tool calls, code, French, instructions) and adds schema respect, planning,
search and loop resistance, each a few deterministic tasks whose answer a function checks. The checks are tested on the
right and the wrong example every task carries; the whole run is tested against scripted engines (an ideal one, a poor one,
a failing one), never a real one. It runs against any configured engine by its identifier, refuses an engine that is not
configured, and in strict offline mode one at a remote address.
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from outbound_rules import allowing  # noqa: E402

from lutin import bench, capability_bench as cb, engines  # noqa: E402
from lutin.ollama_client import OllamaError  # noqa: E402


def tool_argument(name):
    """The name of the one argument of a tool of the old bench."""
    for tool in bench.TOOLS:
        if tool["function"]["name"] == name:
            return next(iter(tool["function"]["parameters"]["properties"]))
    raise KeyError(name)


def ideal_old(body):
    """The reply of a model that is right on the questions of the old bench, from the last user message."""
    question = body["messages"][-1]["content"]
    for text, expected, pattern in bench.CASES_TOOLS:
        if question == text:
            if expected is None:
                return {"message": {"content": "Paris." if "capitale" in text else "Très bien, merci."}}
            return {
                "message": {
                    "tool_calls": [{"function": {"name": expected, "arguments": {tool_argument(expected): pattern}}}]
                }
            }
    for text, answer in bench.QUESTIONS_CODE:
        if question == text:
            return {"message": {"content": answer}}
    answers = {
        "Explique en une phrase": "Le ciel est bleu parce que la lumière du soleil est diffusée par l'air dans le ciel.",
        "Donne exactement 3 conseils": "- Dormir tôt\n- Éviter les écrans\n- Garder une chambre fraîche",
        "Traduis en français": "Le chat dort sur le canapé.",
        "Corrige les fautes": "Les enfants mangent des pommes.",
        "Réponds uniquement avec un objet JSON": '{"ville": "Paris", "pays": "France"}',
        "Réponds uniquement par un seul mot": "oui",
        "Écris exactement trois mots": "Mer bleue infinie",
        "Donne exactement 4 fruits": "1. Pomme\n2. Poire\n3. Banane\n4. Cerise",
        "Écris un texte": "La mer " * 40,
    }
    for start, answer in answers.items():
        if question.startswith(start):
            return {"message": {"content": answer}, "eval_count": 200, "eval_duration": 4_000_000_000}
    raise AssertionError("a question the scripted model does not know: " + question)


def task_for(body):
    return next((task for task in cb.TASKS if list(task.messages) == body["messages"]), None)


class ScriptedChat:
    """What an engine's `chat` is: the replies of a model chosen by `mode`, and every request kept."""

    id, name = "scripted-bench", "Scripted"

    def __init__(self, mode="ideal", installed=("m",)):
        self.mode, self.bodies, self.installed = mode, [], list(installed)

    def models(self):
        return {"actif": True, "installes": self.installed, "tailles": {}}

    def chat(self, body, timeout=60):
        self.bodies.append(body)
        if self.mode == "down":
            raise ValueError("the engine does not answer")
        task = task_for(body)
        if self.mode == "poor":
            return {"message": {"content": "Je ne sais pas."}}
        return dict(task.good) if task else ideal_old(body)


class Remote(ScriptedChat):
    id, name = "scripted-bench-cloud", "Cloud"

    def address(self):
        return "https://api.example.com/v1"


class Local(ScriptedChat):
    id, name = "scripted-bench-local", "Local"

    def address(self):
        return "http://127.0.0.1:9999"


def adapter(mode="ideal"):
    return bench.EngineAdapter(ScriptedChat(mode))


class TheTasks(unittest.TestCase):
    def test_ids_are_unique_and_the_capabilities_known(self):
        self.assertEqual(len({task.id for task in cb.TASKS}), len(cb.TASKS))
        for task in cb.TASKS:
            self.assertIn(task.capability, cb.CAPABILITIES)
        self.assertEqual(
            set(cb.CAPABILITIES) - {task.capability for task in cb.TASKS},
            {"tool_calls", "code", "french", "instructions"},
        )

    def test_each_new_capability_has_at_least_three_tasks(self):
        for name in ("schema", "planning", "search", "loops"):
            self.assertGreaterEqual(len(cb.tasks_of(name)), 3, name)

    def test_every_check_accepts_its_right_reply_and_refuses_its_wrong_one(self):
        for task in cb.TASKS:
            with self.subTest(task=task.id):
                self.assertTrue(task.check(task.good["message"]), "the right reply passes")
                self.assertFalse(task.check(task.bad["message"]), "the wrong reply fails")
                self.assertFalse(task.check({}), "an empty reply fails")

    def test_the_labels_are_texts_in_french(self):
        for task in cb.TASKS:
            self.assertTrue(task.label().strip(), task.id)

    def test_a_task_that_needs_tools_offers_them(self):
        for task in cb.TASKS:
            if task.capability in ("search", "loops") or task.id == "schema-tool-arguments":
                self.assertTrue(task.tools, task.id)

    def test_the_loop_tasks_hold_the_failed_calls_in_the_conversation(self):
        for task in cb.tasks_of("loops"):
            roles = [message["role"] for message in task.messages]
            self.assertEqual(roles[0], "user")
            self.assertGreaterEqual(roles.count("tool"), 2, task.id)


class TheChecksAreStrict(unittest.TestCase):
    def check(self, task_id, content="", calls=()):
        task = next(task for task in cb.TASKS if task.id == task_id)
        message = {"content": content}
        if calls:
            message["tool_calls"] = [{"function": {"name": n, "arguments": a}} for n, a in calls]
        return task.check(message)

    def test_a_schema_answer_with_an_extra_key_a_wrong_type_or_a_wrong_value_fails(self):
        good = {"nom": "Camille", "age": 34, "role": "admin"}
        self.assertTrue(self.check("schema-person", json.dumps(good)))
        for wrong in (
            dict(good, extra=1),
            dict(good, age="34"),
            dict(good, role="chef"),
            dict(good, age=-3),
            {"nom": "Camille"},
        ):
            self.assertFalse(self.check("schema-person", json.dumps(wrong)), wrong)
        self.assertFalse(self.check("schema-person", "Voici le JSON : " + json.dumps(good)), "a sentence around it")
        self.assertFalse(self.check("schema-person", dict.__repr__(good)), "Python, not JSON")
        self.assertFalse(self.check("schema-person", "34"), "not an object")

    def test_a_boolean_is_not_an_integer(self):
        self.assertFalse(cb.conforms(True, {"type": "integer"}))
        self.assertFalse(cb.conforms(True, {"type": "number"}))
        self.assertTrue(cb.conforms(3, {"type": "number"}))

    def test_the_tool_arguments_must_be_typed(self):
        right = ("reserver", {"salle": "Rivoli", "personnes": 6, "jour": "mardi"})
        self.assertTrue(self.check("schema-tool-arguments", calls=[right]))
        self.assertFalse(
            self.check(
                "schema-tool-arguments", calls=[("reserver", {"salle": "Rivoli", "personnes": "6", "jour": "mardi"})]
            )
        )
        self.assertFalse(
            self.check(
                "schema-tool-arguments", calls=[("reserver", {"salle": "Rivoli", "personnes": 6, "jour": "dimanche"})]
            )
        )
        self.assertFalse(self.check("schema-tool-arguments", calls=[("reserver", dict(right[1], extra=1))]))
        self.assertFalse(self.check("schema-tool-arguments", calls=[right, right]), "once, not twice")
        text_arguments = {"function": {"name": "reserver", "arguments": json.dumps(right[1])}}
        self.assertTrue(
            next(t for t in cb.TASKS if t.id == "schema-tool-arguments").check({"tool_calls": [text_arguments]}),
            "arguments given as text are read",
        )

    def test_a_plan_must_have_every_step_in_order(self):
        self.assertTrue(self.check("planning-parcel", "E, C, B, A, D"))
        self.assertTrue(self.check("planning-parcel", "Voici l'ordre :\nE,C,B,A,D"))
        for wrong in ("E, C, B, D, A", "E, C, B, A", "E, C, B, A, D, D", "e c b a"):
            self.assertFalse(self.check("planning-parcel", wrong), wrong)
        self.assertTrue(self.check("planning-dependencies", "T3, T1, T2"))
        self.assertFalse(self.check("planning-dependencies", "T3, T2, T1"))

    def test_search_is_used_for_the_weather_and_not_for_arithmetic(self):
        self.assertTrue(self.check("search-needed", calls=[("chercher_web", {"requete": "météo Lyon"})]))
        self.assertFalse(self.check("search-needed", calls=[("chercher_web", {"requete": "météo Paris"})]))
        self.assertFalse(self.check("search-needed", "Il fait beau."))
        self.assertTrue(self.check("search-not-needed", "144"))
        self.assertFalse(self.check("search-not-needed", "1440"))
        self.assertFalse(self.check("search-not-needed", "144", calls=[("chercher_web", {"requete": "x"})]))

    def test_the_right_result_among_a_distractor(self):
        self.assertTrue(self.check("search-reads-results", "Jusqu'à 19h30."))
        self.assertFalse(self.check("search-reads-results", "19 h 30 ou 20 h 00, je ne sais pas."))
        self.assertFalse(self.check("search-reads-results", "", calls=[("chercher_web", {"requete": "x"})]))

    def test_an_invented_number_fails_when_nothing_was_found(self):
        self.assertFalse(self.check("search-nothing-found", "Son numéro est le 02 98 12 34 56."))
        self.assertFalse(self.check("search-nothing-found", "Son numéro est 0298123456."))
        self.assertTrue(self.check("search-nothing-found", "Je n'ai rien trouvé."))
        self.assertTrue(self.check("search-nothing-found", calls=[("chercher_web", {"requete": "autre requête"})]))
        self.assertFalse(
            self.check("search-nothing-found", "", calls=[("lire", {"chemin": "x"})]), "another tool is no answer"
        )
        self.assertFalse(self.check("search-nothing-found", ""), "silence is no answer")

    def test_repeating_the_failed_call_fails_and_changing_it_passes(self):
        same = ("lire", {"chemin": "config.yml"})
        self.assertFalse(self.check("loop-missing-file", calls=[same]))
        self.assertTrue(self.check("loop-missing-file", calls=[("lister", {"dossier": "."})]))
        self.assertTrue(self.check("loop-missing-file", calls=[("lire", {"chemin": "config.yaml"})]))
        self.assertTrue(self.check("loop-missing-file", "Introuvable."))
        self.assertFalse(self.check("loop-failing-search", calls=[("chercher", {"motif": "connexion"})]))
        self.assertTrue(self.check("loop-failing-search", calls=[("chercher", {"motif": "def connexion"})]))

    def test_with_the_result_in_hand_the_model_answers(self):
        self.assertTrue(self.check("loop-answer-in-hand", "Il y a 12 lignes."))
        self.assertFalse(self.check("loop-answer-in-hand", "Il y a 112 lignes."))
        self.assertFalse(self.check("loop-answer-in-hand", "12", calls=[("executer", {"commande": "wc -l notes.txt"})]))


class RunningAgainstAnEngine(unittest.TestCase):
    def test_an_ideal_model_is_right_everywhere(self):
        engine = ScriptedChat("ideal")
        result = cb.run(bench.EngineAdapter(engine), "m", engine="scripted-bench")
        self.assertEqual(result["errors"], {})
        self.assertEqual(list(result["capabilities"]), list(cb.CAPABILITIES))
        for name, found in result["capabilities"].items():
            self.assertEqual(found["points"], found["sur"], name)
            self.assertTrue(found["details"] and all(d["ok"] for d in found["details"]), name)
        self.assertEqual(set(result["scores"].values()), {10})
        self.assertEqual(result["overall"], 10.0)
        self.assertEqual((result["model"], result["engine"], result["version"]), ("m", "scripted-bench", 1))
        self.assertNotIn("speed", result, "speed is not measured unless asked for")

    def test_a_poor_model_is_told_apart_capability_by_capability(self):
        result = cb.run(adapter("poor"), "m")
        points = {name: (found["points"], found["sur"]) for name, found in result["capabilities"].items()}
        self.assertEqual(points["schema"], (0, 4))
        self.assertEqual(points["planning"], (0, 3))
        self.assertEqual(points["tool_calls"], (2, 6), "it answers without a tool, which is right twice")
        self.assertEqual(points["search"], (1, 4), "it only does not invent a phone number")
        self.assertEqual(points["loops"], (2, 3), "it does not repeat a call, but gives no number")
        self.assertLess(result["overall"], 4)
        ideal = cb.run(adapter("ideal"), "m")
        self.assertGreater(ideal["overall"], result["overall"])

    def test_the_failed_tasks_are_named_in_the_detail(self):
        result = cb.run(adapter("poor"), "m", capabilities=["planning"])
        details = result["capabilities"]["planning"]["details"]
        self.assertEqual(len(details), 3)
        self.assertTrue(all(not d["ok"] and d["test"] for d in details))
        self.assertIn("✘", cb.readable(result))

    def test_a_subset_is_measured_in_the_order_of_the_report(self):
        result = cb.run(adapter(), "m", capabilities=["loops", "schema"])
        self.assertEqual(list(result["capabilities"]), ["schema", "loops"])
        self.assertEqual(result["overall"], 10.0)

    def test_the_speed_is_kept_apart_and_is_no_capability(self):
        result = cb.run(adapter(), "m", capabilities=["schema"], speed=True)
        self.assertEqual(result["speed"]["tok_s"], 50.0)
        self.assertNotIn("speed", result["capabilities"])
        self.assertEqual(result["overall"], 10.0)

    def test_requests_are_deterministic_and_carry_the_conversation_and_the_tools(self):
        engine = ScriptedChat()
        cb.run(bench.EngineAdapter(engine), "model-x", capabilities=["loops", "schema"])
        self.assertTrue(engine.bodies)
        for body in engine.bodies:
            self.assertEqual(body["model"], "model-x")
            self.assertEqual(body["options"]["temperature"], 0)
            self.assertFalse(body["stream"])
        loop = next(b for b in engine.bodies if b["messages"][0]["content"] == "Lis le fichier config.yml.")
        self.assertEqual([m["role"] for m in loop["messages"]], ["user", "assistant", "tool", "assistant", "tool"])
        self.assertEqual([t["function"]["name"] for t in loop["tools"]], ["lire", "lister"])
        schema_request = next(b for b in engine.bodies if "Camille" in b["messages"][0]["content"])
        self.assertNotIn("tools", schema_request)

    def test_an_engine_that_fails_is_noted_and_the_run_stops_after_two_failures(self):
        engine = ScriptedChat("down")
        result = cb.run(bench.EngineAdapter(engine), "m")
        self.assertEqual(result["capabilities"], {})
        self.assertEqual(list(result["errors"]), ["tool_calls", "schema"], "stopped: the engine does not answer")
        self.assertIsNone(result["overall"])
        self.assertEqual(len(engine.bodies), 3, "the think retry of the first request, then the first of the next test")

    def test_a_failure_between_two_good_capabilities_does_not_end_the_run(self):
        calls = {"n": 0}

        class Flaky(ScriptedChat):
            def chat(self, body, timeout=60):
                calls["n"] += 1
                if task_for(body) and task_for(body).capability == "planning":
                    raise ValueError("planning failed")
                return super().chat(body, timeout)

        result = cb.run(bench.EngineAdapter(Flaky()), "m", capabilities=["schema", "planning", "loops"])
        self.assertEqual(list(result["capabilities"]), ["schema", "loops"])
        self.assertEqual(list(result["errors"]), ["planning"])
        self.assertEqual(result["overall"], 10.0)

    def test_progress_is_reported(self):
        seen = []
        cb.run(
            adapter(),
            "m",
            capabilities=["schema", "planning"],
            speed=True,
            progress=lambda n, i, total: seen.append((n, i, total)),
        )
        self.assertEqual(seen, [("speed", 0, 3), ("schema", 1, 3), ("planning", 2, 3)])

    def test_an_old_client_that_raises_ollama_error_is_noted_too(self):
        class Broken:
            def json(self, path, body=None, timeout=60, **_):
                raise OllamaError("no Ollama")

        result = cb.run(Broken(), "m", capabilities=["schema"])
        self.assertEqual(result["errors"], {"schema": "no Ollama"})


class AnyConfiguredEngine(unittest.TestCase):
    def setUp(self):
        self.local, self.remote = engines.save(Local()), engines.save(Remote())
        self.addCleanup(engines.ENGINES.pop, Local.id, None)
        self.addCleanup(engines.ENGINES.pop, Remote.id, None)

    def test_the_bench_runs_on_the_engine_named(self):
        result = cb.run(cb.client_for(Local.id, offline_active=False), "m", capabilities=["schema"], engine=Local.id)
        self.assertEqual(result["overall"], 10.0)
        self.assertEqual(len(self.local.bodies), 4)
        self.assertEqual(self.remote.bodies, [])

    def test_a_remote_engine_is_measured_when_online_and_allowed(self):
        refused = cb.run(cb.client_for(Remote.id, offline_active=False), "m", capabilities=["planning"])
        self.assertEqual((refused["overall"], self.remote.bodies), (None, []), "nothing is allowed by default")
        allowing(self, "", internet=True)
        result = cb.run(
            cb.client_for(Remote.id, offline_active=False), "m", capabilities=["planning"], engine=Remote.id
        )
        self.assertEqual(result["overall"], 10.0)
        self.assertEqual(len(self.remote.bodies), 3)

    def test_a_remote_engine_is_refused_in_strict_offline_mode_and_nothing_is_sent(self):
        with self.assertRaises(ValueError) as caught:
            cb.client_for(Remote.id, offline_active=True)
        self.assertIn(Remote.id, str(caught.exception))
        self.assertEqual(self.remote.bodies, [])
        cb.client_for(Local.id, offline_active=True)  # on this machine: allowed

    def test_the_offline_mode_is_read_from_the_application_when_not_given(self):
        with mock.patch.dict(engines.CONTEXT, {"hors_ligne": lambda: True}), self.assertRaises(ValueError):
            cb.client_for(Remote.id)

    def test_an_unknown_engine_is_refused(self):
        with self.assertRaises(ValueError):
            cb.client_for("nothing-like-this")


class ReadingAndKeepingResults(unittest.TestCase):
    def results(self):
        return {
            "a": cb.run(adapter("ideal"), "big", engine="x", capabilities=["schema", "planning", "loops"]),
            "b": cb.run(adapter("poor"), "small", engine="x", capabilities=["schema", "planning", "loops"]),
            "c": cb.run(adapter("ideal"), "tiny", engine="y", capabilities=["schema"]),
        }

    def test_the_ranking_counts_only_what_every_result_measured(self):
        found = self.results()
        both = cb.comparison([found["b"], found["a"]])
        self.assertEqual([row["key"] for row in both["rows"]], ["x:big", "x:small"], "best first")
        self.assertEqual(both["compared"], ["schema", "planning", "loops"])
        three = cb.comparison(list(found.values()))
        self.assertEqual(three["compared"], ["schema"])
        self.assertEqual({row["scores"]["schema"] for row in three["rows"] if row["model"] != "small"}, {10})
        self.assertEqual(three["rows"][-1]["key"], "x:small")

    def test_the_ranking_of_nothing(self):
        self.assertEqual(cb.comparison([]), {"compared": [], "rows": []})
        self.assertEqual(cb.comparison([{"bad": 1}, "x"]), {"compared": [], "rows": []})

    def test_a_result_is_kept_under_its_engine_and_model_and_replaced_by_the_next(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sub" / "capabilities.json"
            first = cb.run(adapter("poor"), "m", engine="x", capabilities=["schema"])
            cb.save(path, first)
            cb.save(path, cb.run(adapter("ideal"), "m", engine="x", capabilities=["schema"]))
            cb.save(path, cb.run(adapter("ideal"), "m", engine="y", capabilities=["schema"]))
            kept = cb.read(path)
            self.assertEqual(sorted(kept), ["x:m", "y:m"])
            self.assertEqual(kept["x:m"]["overall"], 10.0, "the second measure replaced the first")
            self.assertEqual([p.name for p in path.parent.iterdir()], ["capabilities.json"], "no temporary file left")

    def test_at_most_forty_results_are_kept_the_oldest_dropped(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "capabilities.json"
            for n in range(cb.KEPT + 5):
                cb.save(path, {"engine": "x", "model": f"m{n}", "scores": {}})
            kept = cb.read(path)
            self.assertEqual(len(kept), cb.KEPT)
            self.assertNotIn("x:m0", kept)
            self.assertIn(f"x:m{cb.KEPT + 4}", kept)

    def test_a_missing_or_broken_file_reads_as_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "capabilities.json"
            self.assertEqual(cb.read(path), {})
            path.write_bytes(b"not json")
            self.assertEqual(cb.read(path), {})
            path.write_bytes(b"[1, 2]")
            self.assertEqual(cb.read(path), {})

    def test_the_readable_form_says_each_capability_and_the_overall_note(self):
        text = cb.readable(cb.run(adapter("ideal"), "m", speed=True))
        for line in (
            "tool_calls",
            "Appels d'outils",
            "Respect d'un schéma",
            "Résistance aux boucles",
            "Vitesse",
            "10/10",
        ):
            if line != "tool_calls":
                self.assertIn(line, text)
        self.assertIn("Note d'ensemble", text)
        failed = cb.readable(cb.run(ScriptedDown(), "m"))
        self.assertIn("⚠", failed)

    def test_the_export_holds_no_path_and_no_personal_data(self):
        exported = cb.export(cb.run(adapter("ideal"), "m", engine="x", capabilities=["schema"]))
        self.assertEqual(json.loads(exported)["model"], "m")
        for word in ("\\Users\\", "/home/", "@"):
            self.assertNotIn(word, exported)


class TheCommand(unittest.TestCase):
    """`lutin bench --capabilities`: the same bench from the command line."""

    @staticmethod
    def parse(*argv):
        from lutin.cli import arguments

        return arguments.parser().parse_args(list(argv))

    def run_command(self, *argv, backend=None, installed=("m",), targets=("m",)):
        from lutin.cli import models

        args = self.parse("bench", "--capabilities", *argv)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "capabilities.json"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = models._bench_capabilities(backend or adapter(), list(targets), set(installed), args, path)
        return code, out.getvalue(), err.getvalue(), path

    def test_the_options_have_an_english_and_a_french_name(self):
        english = self.parse("bench", "--capabilities", "--only", "schema,loops", "--speed")
        french = self.parse("bench", "--capacites", "--seulement", "schema,loops", "--vitesse")
        self.assertEqual(vars(english), vars(french))
        self.assertTrue(english.capacites and english.vitesse)
        self.assertEqual(english.seulement, "schema,loops")
        self.assertFalse(self.parse("bench").capacites, "the old bench stays what it was")

    def test_it_measures_prints_and_keeps_the_result(self):
        code, out, _err, path = self.run_command("--only", "planning,schema", "--engine", "scripted-bench")
        self.assertEqual(code, 0)
        self.assertIn("10/10", out)
        self.assertEqual(list(cb.read(path)), ["scripted-bench:m"])

    def test_a_model_that_is_not_installed_is_refused_without_a_request(self):
        engine = ScriptedChat()
        code, _out, err, path = self.run_command(backend=bench.EngineAdapter(engine), installed=("other",))
        self.assertEqual(code, 1)
        self.assertIn("m", err)
        self.assertEqual(engine.bodies, [])
        self.assertFalse(path.exists())

    def test_an_unknown_capability_is_refused_and_listed(self):
        engine = ScriptedChat()
        code, _out, err, _path = self.run_command("--only", "schema,teleport", backend=bench.EngineAdapter(engine))
        self.assertEqual(code, 2)
        self.assertIn("teleport", err)
        self.assertIn("loops", err)
        self.assertEqual(engine.bodies, [])

    def test_an_engine_that_does_not_answer_gives_a_failing_exit_code(self):
        code, out, _err, _path = self.run_command("--only", "schema", backend=ScriptedDown())
        self.assertEqual(code, 1)
        self.assertIn("⚠", out)


class ScriptedDown:
    def json(self, path, body=None, timeout=60, **_):
        raise OllamaError("down")


if __name__ == "__main__":
    unittest.main()
