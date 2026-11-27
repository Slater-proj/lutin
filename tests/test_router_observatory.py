"""Model router (choice according to the request, resumption with a bigger model), observatory (what the models and tools did) and lab (history of the measures, regressions)."""

import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-routeur-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "LUTIN_BENCH": str(_TEMP / "donnees" / "bench.json"),
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402
from lutin import bench, agent, observatory, model_router  # noqa: E402

CATALOGUE = [
    {"id": "qwen3:1.7b", "role": "rapide", "go": 1.4, "capacites": ["outils", "reflexion"]},
    {"id": "granite4:3b", "role": "rapide", "go": 2.1, "capacites": ["outils"]},
    {"id": "qwen3:8b", "role": "polyvalent", "go": 5.2, "capacites": ["outils", "reflexion"]},
    {"id": "qwen3-coder:30b", "role": "code", "go": 18.0, "capacites": ["outils"]},
    {"id": "qwen3:32b", "role": "polyvalent", "go": 20.0, "capacites": ["outils", "reflexion"]},
]
TOUS = ["qwen3:1.7b", "qwen3:8b", "qwen3-coder:30b", "qwen3:32b"]


class Classify(unittest.TestCase):
    def test_profiles(self):
        cases = [
            ("salut, ça va ?", "rapide"),
            ("quelle heure est-il à Tokyo", "rapide"),
            ("Écris un script python qui renomme des fichiers", "code"),
            ("pourquoi le ciel est bleu ?", "raisonnement"),
            ("compare ces deux approches et analyse les compromis", "raisonnement"),
            ("lis le fichier notes.txt et résume", "defaut"),
            ("x" * 800, "raisonnement"),
            ("```py\nprint(1)\n```", "code"),
            ("corrige ce bug dans app.js", "code"),
        ]
        for text, expected in cases:
            self.assertEqual(model_router.classify(text)[0], expected, text)
        self.assertEqual(model_router.classify("regarde cette photo", images=True)[0], "images")
        self.assertEqual(model_router.classify("")[0], "defaut")

    def test_size_known_or_deduced_from_the_name(self):
        self.assertEqual(model_router.size_gb("qwen3:8b", CATALOGUE), 5.2)
        self.assertEqual(model_router.size_gb("inconnu:70b", CATALOGUE), 42.0)
        self.assertIsNone(model_router.size_gb("sans-taille", CATALOGUE))


class Choose(unittest.TestCase):
    def test_code_takes_the_code_model(self):
        c = model_router.choose("écris une fonction python", TOUS, "qwen3:8b", CATALOGUE)
        self.assertEqual((c["modele"], c["profil"]), ("qwen3-coder:30b", "code"))
        self.assertIsNone(
            model_router.choose("écris une fonction python", TOUS, "qwen3-coder:30b", CATALOGUE), "déjà un modèle code"
        )

    def test_reasoning_takes_the_biggest_that_can_reason_if_the_gain_is_clear(self):
        c = model_router.choose("pourquoi la mer est salée ?", TOUS, "qwen3:8b", CATALOGUE)
        self.assertEqual(c["modele"], "qwen3:32b")
        self.assertIsNone(model_router.choose("pourquoi la mer est salée ?", TOUS, "qwen3:32b", CATALOGUE))
        self.assertIsNone(
            model_router.choose("pourquoi la mer est salée ?", ["qwen3:8b", "granite4:3b"], "qwen3:8b", CATALOGUE),
            "granite ne sait pas réfléchir : rien à gagner",
        )

    def test_a_model_too_big_for_the_machine_is_never_offered(self):
        self.assertIsNone(
            model_router.choose("pourquoi la mer est salée ?", TOUS, "qwen3:8b", CATALOGUE, trop_gros={"qwen3:32b"})
        )
        self.assertIsNone(
            model_router.choose("écris une fonction python", TOUS, "qwen3:8b", CATALOGUE, trop_gros={"qwen3-coder:30b"})
        )

    def test_a_short_question_takes_a_small_model_only_if_clear(self):
        c = model_router.choose("quelle est la capitale de l'Italie ?", TOUS, "qwen3:8b", CATALOGUE)
        self.assertEqual(c["modele"], "qwen3:1.7b")
        self.assertIsNone(
            model_router.choose(
                "quelle est la capitale de l'Italie ?", ["granite4:3b", "qwen3:1.7b"], "granite4:3b", CATALOGUE
            ),
            "1,4 contre 2,1 Go : pas deux fois plus petit",
        )
        self.assertIsNone(
            model_router.choose("salut", TOUS, "modele-inconnu", CATALOGUE),
            "un modèle inconnu n'est pas rétrogradé à l'aveugle",
        )

    def test_a_single_installed_model_has_nothing_to_choose(self):
        self.assertIsNone(model_router.choose("écris une fonction python", ["qwen3:8b"], "qwen3:8b", CATALOGUE))

    def test_images_left_to_the_existing_mechanism(self):
        self.assertIsNone(model_router.choose("décris", TOUS, "qwen3:8b", CATALOGUE, images=True))

    def test_a_paired_machine_can_carry_the_big_model(self):
        distants = [{"id": "m" * 32, "nom": "Gros PC", "etat": "operationnel", "modeles": ["llama3.3:70b"]}]
        c = model_router.choose(
            "analyse en détail les compromis de cette architecture",
            ["qwen3:8b", "granite4:3b"],
            "qwen3:8b",
            CATALOGUE,
            distants=distants,
        )
        self.assertEqual((c["modele"], c["machine"], c["machine_nom"]), ("llama3.3:70b", "m" * 32, "Gros PC"))
        off = [dict(distants[0], etat="injoignable")]
        self.assertIsNone(
            model_router.choose(
                "analyse en détail les compromis de cette architecture",
                ["qwen3:8b", "granite4:3b"],
                "qwen3:8b",
                CATALOGUE,
                distants=off,
            ),
            "une machine éteinte n'est pas proposée",
        )

    def test_biggest_for_the_resumption(self):
        self.assertEqual(
            model_router.biggest("qwen3:1.7b", TOUS, CATALOGUE, exiger_reflexion=False)["modele"], "qwen3:32b"
        )
        self.assertIsNone(model_router.biggest("qwen3:32b", TOUS, CATALOGUE, exiger_reflexion=False))


class BranchedInDialogue(unittest.TestCase):
    def test_routing_is_off_by_default_and_does_not_change_the_setting(self):
        self.assertFalse(A.DEFAULT_SETTINGS["routage"])
        r = {"modele": "qwen3:8b", "machine": ""}
        events = []
        self.assertFalse(agent.route_request(r, "écris une fonction python", False, events.append, "c1"))
        self.assertEqual(r["modele"], "qwen3:8b")
        self.assertEqual(events, [])

    def test_active_routing_changes_the_model_of_this_request_and_says_so(self):
        r = {"modele": "qwen3:8b", "machine": "", "routage": True}
        events = []
        with (
            mock.patch.object(agent, "routing_context", lambda: (TOUS, set(), [])),
            mock.patch.object(A, "MODELS", CATALOGUE),
        ):
            self.assertTrue(agent.route_request(r, "écris une fonction python", False, events.append, "c1"))
        self.assertEqual(r["modele"], "qwen3-coder:30b")
        self.assertIn("Modèle choisi pour cette demande", events[0]["texte"])
        self.assertEqual(observatory.read(5)[0]["type"], "routage")

    def test_never_during_a_mission_and_never_an_error(self):
        r = {"modele": "qwen3:8b", "machine": "", "routage": True, "_mission": True}
        self.assertFalse(agent.route_request(r, "écris une fonction python", False, lambda e: None, "c1"))
        r = {"modele": "qwen3:8b", "machine": "", "routage": True}
        with mock.patch.object(agent, "routing_context", side_effect=RuntimeError("boum")):
            self.assertFalse(agent.route_request(r, "écris une fonction python", False, lambda e: None, "c1"))
        self.assertEqual(r["modele"], "qwen3:8b")

    def test_resumption_with_a_bigger_model_only_once(self):
        r = {"modele": "qwen3:1.7b", "machine": "", "routage": True}
        body = {"model": "qwen3:1.7b"}
        events = []
        with (
            mock.patch.object(agent, "routing_context", lambda: (TOUS, set(), [])),
            mock.patch.object(A, "MODELS", CATALOGUE),
        ):
            self.assertTrue(agent.step_up(r, body, events.append, "c1", "le modèle n'a rien écrit"))
            self.assertEqual((r["modele"], body["model"]), ("qwen3:32b", "qwen3:32b"))
            self.assertFalse(agent.step_up(r, body, events.append, "c1", "encore"), "une seule montée par demande")
        self.assertFalse(
            agent.step_up({"modele": "qwen3:1.7b", "machine": "", "routage": False}, {}, events.append, "c1", "x")
        )


class ObservatoryTests(unittest.TestCase):
    def setUp(self):
        observatory.clear()

    def test_record_read_summarise(self):
        observatory.record("tour", "c1", modele="qwen3:8b", machine="", jetons=100, tok_s=50.0, duree_s=2.0)
        observatory.record("tour", "c1", modele="qwen3:8b", machine="", jetons=100, tok_s=25.0, duree_s=4.0)
        observatory.record("tour", "c2", modele="gros:70b", machine="m1", jetons=10, tok_s=None)
        observatory.record("outil", "c1", outil="lire", duree_ms=40, ok=True, modele="qwen3:8b")
        observatory.record("outil", "c1", outil="lire", duree_ms=60, ok=False, detail="Erreur : introuvable")
        observatory.record("relance", "c1", motif="réponse vide")
        observatory.record("routage", "c1", profil="code", modele="x", raison="code")
        observatory.record("inconnu", "c1")  # ignored
        s = observatory.summary()
        m = {x["modele"]: x for x in s["modeles"]}
        self.assertEqual(
            (m["qwen3:8b"]["tours"], m["qwen3:8b"]["jetons"], m["qwen3:8b"]["tok_s"]),
            (2, 200, 33.3),
            "vitesse moyenne pondérée par les jetons",
        )
        self.assertIsNone(m["gros:70b"]["tok_s"])
        self.assertEqual(m["gros:70b"]["machine"], "m1")
        o = s["outils"][0]
        self.assertEqual((o["outil"], o["appels"], o["echecs"], o["duree_ms"]), ("lire", 2, 1, 50))
        self.assertEqual((s["relances"], s["routages"]), ({"réponse vide": 1}, 1))
        self.assertEqual(len(observatory.read()), 7)

    def test_never_the_content_of_messages_and_bounded_values(self):
        observatory.record("outil", "c1", outil="x" * 500, ok=True, args={"secret": 1}, detail="y" * 500)
        e = observatory.read()[0]
        self.assertLessEqual(len(e["outil"]), 160)
        self.assertLessEqual(len(e["detail"]), 160)

    def test_bounded_and_damaged_file(self):
        for i in range(observatory.MAX_EVENTS + 100):
            observatory.record("relance", "c", motif="m%d" % i)
        self.assertLessEqual(len(observatory.read(10**6)), observatory.MAX_EVENTS)
        observatory._path().write_text('pas du json\n{"type": "relance", "motif": "ok"}\n', encoding="utf-8")
        self.assertEqual([e["motif"] for e in observatory.read()], ["ok"])

    def test_writing_never_raises(self):
        with mock.patch.object(observatory, "_path", side_effect=OSError("disque plein")):
            observatory.record("relance", "c", motif="x")


class Lab(unittest.TestCase):
    def measure(self, tok_s, outils=(4, 4), code=(3, 3), moteur=("ollama", "0.12"), date="2026-11-01T10:00:00"):
        return {
            "modele": "qwen3:8b",
            "date": date,
            "moteur": {"id": moteur[0], "version": moteur[1]},
            "machine": "x",
            "resultats": {
                "vitesse": {"tok_s": tok_s},
                "outils": {"points": outils[0], "sur": outils[1]},
                "code": {"points": code[0], "sur": code[1]},
            },
            "notes": {},
        }

    def setUp(self):
        self.path = _TEMP / "donnees" / "bench-lab.json"
        bench.path_history(self.path).unlink(missing_ok=True)

    def test_each_measure_is_kept_and_the_last_replaces_the_previous_in_bench_json(self):
        bench.save(self.path, self.measure(40))
        bench.save(self.path, self.measure(41))
        self.assertEqual(len(bench.read_history(self.path)["qwen3:8b"]), 2)
        self.assertEqual(bench.read(self.path)["qwen3:8b"]["resultats"]["vitesse"]["tok_s"], 41)

    def test_a_clear_speed_drop_is_a_regression_and_says_whether_the_engine_changed(self):
        bench.save(self.path, self.measure(40))
        bench.save(self.path, self.measure(25, moteur=("ollama", "0.13"), date="2026-11-08T10:00:00"))
        g = bench.regressions(self.path)
        self.assertEqual(
            [(x["genre"], x["avant"], x["apres"], x["moteur_change"]) for x in g], [("vitesse", 40, 25, True)]
        )

    def test_a_failing_test_is_flagged_a_small_variation_is_not(self):
        bench.save(self.path, self.measure(40, outils=(4, 4)))
        bench.save(self.path, self.measure(38, outils=(2, 4), code=(3, 3)))
        self.assertEqual(
            [(x["genre"], x["avant"], x["apres"]) for x in bench.regressions(self.path)], [("outils", 1.0, 0.5)]
        )

    def test_a_single_measure_or_an_improvement_flags_nothing(self):
        bench.save(self.path, self.measure(30))
        self.assertEqual(bench.regressions(self.path), [])
        bench.save(self.path, self.measure(45))
        self.assertEqual(bench.regressions(self.path), [])

    def test_bounded_and_damaged_history(self):
        bench.path_history(self.path).write_text("pas du json\n", encoding="utf-8")
        bench.save(self.path, self.measure(40))
        self.assertEqual(len(bench.read_history(self.path)["qwen3:8b"]), 1)
        bench.note_history(self.path, {"pas": "une mesure"})  # does not raise


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from lutin import security as S

        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.port = cls.serveur.server_address[1]
        cls.avant = A.SECURITY
        A.SECURITY = S.Security(niveau=S.LOCAL)

    @classmethod
    def tearDownClass(cls):
        A.SECURITY = cls.avant
        cls.serveur.shutdown()

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": "127.0.0.1:%d" % self.port, "X-Token": A.TOKEN}
        donnees = json.dumps(body).encode() if body is not None else None
        if donnees:
            h["Content-Type"] = "application/json"
        c.request(method, path, body=donnees, headers=h)
        r = c.getresponse()
        text = r.read().decode("utf-8")
        c.close()
        return r.status, json.loads(text) if text else {}

    def test_observatory_through_the_api(self):
        observatory.clear()
        observatory.record("tour", "c1", modele="qwen3:8b", machine="", jetons=50, tok_s=25.0)
        observatory.record("outil", "c1", outil="lire", duree_ms=10, ok=True)
        statut, r = self.call("GET", "/api/v1/health/activity")
        self.assertEqual(statut, 200)
        self.assertEqual(r["models"][0]["model"], "qwen3:8b")
        self.assertEqual([(o["tool"], o["calls"]) for o in r["tools"]], [("lire", 1)])
        self.assertEqual(self.call("DELETE", "/api/v1/health/activity")[0], 200)
        self.assertEqual(self.call("GET", "/api/v1/health/activity")[1]["models"], [])

    def test_measure_history_through_the_api(self):
        path = A.bench_path()
        bench.path_history(path).unlink(missing_ok=True)
        lab = Lab()
        bench.save(path, lab.measure(40))
        bench.save(path, lab.measure(20, date="2026-11-08T10:00:00"))
        from lutin import api_v1

        statut, r = self.call("GET", "/api/v1/bench")
        self.assertEqual(statut, 200)
        self.assertEqual(r["regressions"][0]["kind"], api_v1.BENCH_KINDS["vitesse"])
        self.assertEqual(len(r["history"][0]["measures"]), 2)

    def test_the_routing_setting_is_saved(self):
        statut, r = self.call("PATCH", "/api/v1/settings", {"routing": True})
        self.assertEqual((statut, r.get("routing")), (200, True))
        self.assertTrue(self.call("GET", "/api/v1/settings")[1]["routing"])
        self.assertTrue(A.settings()["routage"])
        self.call("PATCH", "/api/v1/settings", {"routing": False})


if __name__ == "__main__":
    unittest.main()
