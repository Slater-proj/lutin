"""Experimental engines (Colibri, Strata): external presets labelled "experimental", never offered by default, independent, tried with a fake server."""

import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-exper-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (imported first: otherwise import cycle)
from lutin import engine_bench, engine_catalog as cm, llamacpp_engine as ml, engines  # noqa: E402
from test_engine_conformance import FauxOpenAI  # noqa: E402

EXPERIMENTAUX = ("colibri", "strata")
RACINE = Path(__file__).resolve().parent.parent


class Catalogue(unittest.TestCase):
    def entrees(self):
        return {m["id"]: m for m in cm.load()["moteurs"]}

    def test_colibri_and_strata_are_experimental_external_presets(self):
        e = self.entrees()
        for ident in EXPERIMENTAUX:
            self.assertIn(ident, e)
            self.assertTrue(e[ident]["experimental"])
            self.assertEqual(e[ident].get("type", "externe"), "externe", "pas d'intégration gérée sans l'essai S3")
            self.assertEqual(e[ident]["genre"], "openai")

    def test_no_experimental_engine_has_its_own_adapter(self):
        for ident in EXPERIMENTAUX:
            if ident in engines.MANAGED_SERVERS:
                # ADR 0020 (accepted 2026-11-21, « finish the integration of Colibri »): Colibri is an engine of its own that Lutin installs and starts, as it
                # already was behind the « openai » card. It speaks the OpenAI interface through the same class as any other server: no adapter of its own.
                self.assertIsInstance(engines.ENGINES[ident], ml.ManagedServerEngine)
                for classe in type(engines.ENGINES[ident]).__mro__[:2]:
                    self.assertFalse({"chat", "chat_flux", "modeles"} & set(vars(classe)), classe)
            else:
                self.assertNotIn(ident, engines.ENGINES)
            self.assertNotIn(ident, cm.MANAGED)

    def test_they_are_in_presets_list_but_marked(self):
        pre = {p["id"]: p for p in cm.presets()}
        for ident in EXPERIMENTAUX:
            self.assertTrue(pre[ident]["experimental"])
        self.assertFalse(pre["lmstudio"]["experimental"])

    def test_limits_are_stated(self):
        pre = {p["id"]: p for p in cm.presets()}
        self.assertTrue(any("recherche" in t for t in pre["colibri"]["points_faibles"]))
        self.assertTrue(any("ni ne le démarre" in t for t in pre["colibri"]["points_faibles"]))
        self.assertIn("recommandation", pre["strata"]["remarque"])

    def test_schema_refuses_non_boolean_experimental(self):
        c = json.loads(json.dumps(cm.load()))
        for m in c["moteurs"]:
            if m["id"] == "colibri":
                m["experimental"] = "oui"
        with self.assertRaises(cm.CatalogueError):
            cm.validate(c)

    def test_shipped_catalogue_is_well_signed(self):
        enveloppe = json.loads((RACINE / "src" / "lutin" / "data" / "moteurs.json").read_text(encoding="utf-8"))
        cm.check(enveloppe)


class JamaisParDefaut(unittest.TestCase):
    def test_bench_and_recommendation_do_not_know_them(self):
        for ident in EXPERIMENTAUX:
            self.assertNotIn(ident, engine_bench.ENGINES_BENCH)
        for docker in (False, True):
            r = engine_bench.recommend(None, docker=docker)
            self.assertNotIn(r["moteur"], EXPERIMENTAUX)

    def test_default_engine_stays_ollama(self):
        self.assertEqual(_m.DEFAULT_SETTINGS["moteur"], "ollama")


class AvecUnFauxServeur(unittest.TestCase):
    """Each experimental engine is set like any external server: an address, and that is all. Independent of the others."""

    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FauxOpenAI)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.adresse = "http://127.0.0.1:%d/v1" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.ancien = dict(engines.CONTEXT)
        folder = Path(tempfile.mkdtemp(prefix="lutin-exper-d-"))
        engines.CONTEXT.update(
            donnees=lambda: folder, en_docker=lambda: False, hors_ligne=lambda: False, profil=lambda: None
        )
        self.addCleanup(engines.CONTEXT.update, self.ancien)

    def test_experimental_server_answers_like_external_server(self):
        mo = engines.ENGINES["openai"]
        ml.configure("openai", self.adresse, None)
        self.assertEqual(mo.modeles()["installes"], ["modele-test"])
        rep = mo.chat({"model": "modele-test", "messages": [{"role": "user", "content": "Salut"}], "stream": False}, 20)
        self.assertEqual(rep["message"]["content"], "réponse complète")

    def test_setting_experimental_engine_does_not_touch_llama_cpp(self):
        before = json.dumps(ml.read_config().get("llamacpp", {}), sort_keys=True)
        ml.configure("openai", self.adresse, None)
        self.assertEqual(json.dumps(ml.read_config().get("llamacpp", {}), sort_keys=True), before)


if __name__ == "__main__":
    unittest.main()
