"""Managed engine cards from the signed catalogue, and a weekly watch of new versions (a merge request to re-read, never published by itself)."""

import importlib.util
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from typing import ClassVar

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-veille-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (imported first: otherwise import cycle; it registers the engines)
from lutin import engine_catalog as cm  # noqa: E402
from lutin import ed25519, engines  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("engine_watch", RACINE / "tools" / "engine_watch.py")
veille = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(veille)
GRAINE = bytes(range(32))


def bloc(**plus):
    base = {
        "id": "ollama",
        "nom": "Ollama",
        "genre": "ollama",
        "type": "gere",
        "description": {"fr": "Fiche du catalogue."},
    }
    base.update(plus)
    return base


class Fiches(unittest.TestCase):
    def test_ollama_and_llamacpp_cards_come_from_catalogue(self):
        for ident in ("ollama", "llamacpp"):
            f = cm.engine_card(ident)
            self.assertIsNotNone(f, ident)
            vue = engines.ENGINES[ident].view()
            self.assertEqual(vue["source_fiche"], "catalogue")
            self.assertEqual(vue["description"], f["description"])
            self.assertEqual(vue["points_forts"], f["points_forts"])
            self.assertTrue(vue["points_faibles"] and vue["site"].startswith("https://"))

    def test_language_and_fallback_to_code(self):
        os.environ["LUTIN_LANGUE"] = "en"
        try:
            self.assertIn("Ollama", engines.ENGINES["ollama"].view()["description"])
            self.assertIn("managed by Lutin", engines.ENGINES["ollama"].view()["description"])
        finally:
            os.environ.pop("LUTIN_LANGUE", None)
        self.assertIsNone(
            cm.engine_card("ollama", {"moteurs": []}), "pas dans le catalogue : la page garde les textes du code"
        )
        self.assertEqual(
            engines.ENGINES["openai"].view()["source_fiche"], "code", "le serveur externe n'est pas un moteur géré"
        )

    def test_managed_engines_are_not_presets(self):
        ids = [p["id"] for p in cm.presets()]
        self.assertNotIn("ollama", ids)
        self.assertNotIn("llamacpp", ids)
        self.assertIn("lmstudio", ids)

    def test_managed_engines_schema(self):
        def ok(m):
            return cm.validate({"version": 1, "moteurs": [m]})

        ok(bloc(depot="ollama/ollama", version_testee="0.12.0"))
        ok(bloc(id="llamacpp", genre="openai", nom="llama.cpp", etiquette="^b[0-9]+$"))
        for bad in (
            bloc(type="gere", id="vllm"),  # a managed engine carries a reserved identifier
            bloc(type="externe"),  # and a reserved identifier is not for an external server
            bloc(genre="ollama", id="llamacpp"),  # only Ollama has the "ollama" kind
            bloc(depot="pas un depot"),
            bloc(depot="a/b/c"),
            bloc(version_testee=""),
            bloc(version_testee="x" * 50),
            bloc(etiquette="(["),
            bloc(etiquette=3),
            bloc(type="autre"),
        ):
            with self.assertRaises(cm.CatalogueError, msg=str(bad)):
                ok(bad)

    def test_tampered_catalogue_does_not_change_cards(self):
        old = dict(cm.PUBLIC_KEYS)
        cm.PUBLIC_KEYS["test"] = ed25519.public_key(GRAINE).hex()
        try:
            e = cm.sign({"version": 99, "moteurs": [bloc(description={"fr": "Pirate."})]}, GRAINE, "test")
            e["catalogue"]["moteurs"][0]["description"] = {"fr": "Autre texte, signature périmée."}
            f = _TEMP / "falsifie.json"
            f.write_text(json.dumps(e), encoding="utf-8")
            self.assertLess(cm.load(f)["version"], 99)
        finally:
            cm.PUBLIC_KEYS.clear()
            cm.PUBLIC_KEYS.update(old)


class Veille(unittest.TestCase):
    MOTEURS: ClassVar = [
        {
            "id": "llamacpp",
            "nom": "llama.cpp",
            "depot": "ggml-org/llama.cpp",
            "etiquette": "^b[0-9]+$",
            "version_testee": "b100",
        },
        {"id": "vllm", "nom": "vLLM", "depot": "vllm-project/vllm"},
        {"id": "lmstudio", "nom": "LM Studio"},
    ]

    @staticmethod
    def depots(versions):
        """A fake GitHub: {repo: [(label, pre-release)]}."""

        def lire(url):
            depot = url.split("/repos/")[1].split("/releases")[0]
            if depot not in versions:
                raise urllib.error.URLError("pas de réseau")
            return [
                {"tag_name": t, "prerelease": pre, "html_url": "https://github.com/%s/releases/%s" % (depot, t)}
                for t, pre in versions[depot]
            ]

        return lire

    def test_new_version_announced_and_first_sighting_is_not(self):
        lire = self.depots(
            {
                "ggml-org/llama.cpp": [("v0.9.0", True), ("b200", True), ("b199", True)],
                "vllm-project/vllm": [("v0.34.0rc1", False), ("v0.33.0", False)],
            }
        )
        neuf, changements = veille.surveiller(self.MOTEURS, {}, lire)
        self.assertEqual(
            (neuf["llamacpp"]["vue"], neuf["vllm"]["vue"]),
            ("b200", "v0.33.0"),
            "motif d'étiquette respecté, rc ignorée",
        )
        self.assertEqual(changements, [], "premier passage : rien à annoncer")
        lire = self.depots(
            {"ggml-org/llama.cpp": [("b210", True), ("b200", True)], "vllm-project/vllm": [("v0.33.0", False)]}
        )
        neuf2, changements = veille.surveiller(self.MOTEURS, neuf, lire)
        self.assertEqual([(c["id"], c["ancienne"], c["nouvelle"]) for c in changements], [("llamacpp", "b200", "b210")])
        self.assertEqual(changements[0]["testee"], "b100")
        self.assertEqual(neuf2["llamacpp"]["vue"], "b210")
        _, encore = veille.surveiller(self.MOTEURS, neuf2, lire)
        self.assertEqual(encore, [], "annoncée une seule fois")

    def test_network_failure_is_not_a_new_version(self):
        etat = {"llamacpp": {"depot": "ggml-org/llama.cpp", "vue": "b200"}}
        neuf, changements = veille.surveiller(self.MOTEURS, etat, self.depots({}))
        self.assertEqual(neuf, etat)
        self.assertEqual(changements, [])

    def test_older_version_is_never_news(self):
        etat = {"vllm": {"depot": "vllm-project/vllm", "vue": "v0.40.0"}}
        _, changements = veille.surveiller(self.MOTEURS, etat, self.depots({"vllm-project/vllm": [("v0.33.0", False)]}))
        self.assertEqual(changements, [])

    def test_report_says_nothing_is_signed_or_published(self):
        self.assertIn("Aucune nouvelle version", veille.rapport([]))
        t = veille.rapport(
            [
                {
                    "id": "vllm",
                    "nom": "vLLM",
                    "depot": "x/y",
                    "ancienne": "v1",
                    "nouvelle": "v2",
                    "adresse": "https://github.com/x/y/releases/v2",
                    "testee": "",
                }
            ]
        )
        self.assertIn("vLLM", t)
        self.assertIn("Rien n'a été testé, signé ni publié", t)

    def test_shipped_state_covers_all_engines_with_repo(self):
        source = json.loads((RACINE / "tools" / "moteurs.source.json").read_text(encoding="utf-8"))["moteurs"]
        etat = json.loads((RACINE / "tools" / "veille_moteurs.json").read_text(encoding="utf-8"))
        self.assertEqual({m["id"] for m in source if m.get("depot")}, set(etat))

    def test_workflow_signs_merges_and_publishes_nothing(self):
        w = (RACINE / ".github" / "workflows" / "veille.yml").read_text(encoding="utf-8")
        self.assertIn("gh pr create", w)
        for interdit in ("gh pr merge", "sign_engine_catalog", "gh release", "git push origin main", "--auto"):
            self.assertNotIn(interdit, w)


if __name__ == "__main__":
    unittest.main()
