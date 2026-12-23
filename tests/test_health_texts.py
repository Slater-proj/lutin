"""The French texts of the health measures and of the self-test, pinned before they went through `_t` (1.2).

French users must see exactly these sentences; the English ones are checked in the second class.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-health-texts-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402  (imported first: otherwise import cycle)
from lutin import health, i18n  # noqa: E402

GB = 1024**3


def measures(**changes):
    base = {
        "ram": {"total": 64 * GB, "libre": 40 * GB, "engagement_libre": 60 * GB},
        "vram": {"nom": "RTX 4090", "total": 24 * GB, "utilise": 7 * GB, "libre": 17 * GB},
        "comfy": {},
        "disques": {},
        "donnees_octets": 0,
    }
    base.update(changes)
    return base


def lines(m, need=0, charge=None, partial=False):
    r = _m.settings()
    return {
        i["id"]: (i["nom"], i["niveau"], i["valeur"], i["conseil"])
        for i in health.assess_health(m, r, need, charge, partial)["items"]
    }


def check_details(state):
    """The `detail` of every check of the self-test, by name, in the given state."""
    patches = [
        mock.patch.object(
            _m, "engine_state", return_value={"actif": True, "installes": state.get("installed", ["m1", "m2"])}
        ),
        mock.patch.object(_m, "capabilities", return_value=state.get("caps")),
        mock.patch.object(_m, "git_state", return_value={"dispo": True, "branche": "main", "total": 3}),
        mock.patch.object(_m, "tool_web_search", return_value=state.get("web_result", "resultats")),
        mock.patch.object(health.offline, "is_active", return_value=state.get("offline", False)),
        mock.patch.object(_m, "system_measures", return_value=state.get("measures", measures())),
        mock.patch.object(_m, "model_ps", return_value=None),
        # the deep check asks the chosen engine (Ollama here, the default)
        mock.patch.object(
            type(_m.current_engine()), "chat", return_value={"message": {"content": "OK"}, "eval_count": 10}
        ),
        mock.patch.object(_m, "compute_speed", return_value=state.get("speed")),
    ]
    settings = dict(_m.settings(), modele="m1", web=state.get("web", True))
    patches.append(mock.patch.object(_m, "settings", return_value=settings))
    for p in patches:
        p.start()
    try:
        done = health.run_selftest(True)
    finally:
        mock.patch.stopall()
    return {x["nom"]: (x["ok"], x["detail"]) for x in done["resultats"]}


FIXTURE = Path(__file__).parent / "fixtures" / "health_texts_fr.json"


def render():
    """Every pinned state, rendered with the current code."""
    out = {}
    out["ram_missing"] = lines(measures(ram=None))
    out["ram_low"] = lines(measures(ram={"total": 8 * GB, "libre": 1 * GB, "engagement_libre": 3 * GB}))
    out["commit_loaded"] = lines(
        measures(ram={"total": 64 * GB, "libre": 40 * GB, "engagement_libre": 1 * GB}), 0, {"taille": 0, "vram": 0}
    )
    out["vram_nosize"] = lines(measures(), 0, {"taille": 0, "vram": 0})
    out["vram_partial"] = lines(measures(), 0, {"taille": 10 * GB, "vram": 5 * GB})
    out["vram_full"] = lines(measures(), 0, {"taille": 10 * GB, "vram": 10 * GB})
    out["vram_toobig"] = lines(measures(), int(19.5 * GB))
    out["vram_toobig_partial"] = lines(measures(), int(19.5 * GB), None, True)
    out["vram_ok"] = lines(measures(), 2 * GB)
    out["comfy_busy"] = lines(measures(comfy={"actif": True, "en_cours": 2, "attente": 1}))
    out["comfy_idle"] = lines(measures(comfy={"actif": True, "en_cours": 0, "attente": 0}))
    out["disks"] = lines(
        measures(
            disques={
                "Ollama (modèles)": {"libre": 1 * GB, "total": 100 * GB, "racine": "C:\\"},
                "Projet": None,
                "Données de l'assistant": {"libre": 90 * GB, "total": 100 * GB, "racine": "D:\\"},
            }
        )
    )
    out["data_big"] = lines(measures(donnees_octets=500 * GB))
    out["data_ok"] = lines(measures(donnees_octets=1 * GB))
    out["st_default"] = check_details({})
    out["st_caps"] = check_details(
        {"caps": ["tools", "vision"], "speed": {"ecriture": 42.5, "chargement": 1.2}, "web": False}
    )
    out["st_offline"] = check_details({"offline": True})
    out["st_bad"] = check_details({"installed": ["m2"], "web_result": "Aucun résultat"})
    out["st_watch"] = check_details(
        {"measures": measures(ram={"total": 8 * GB, "libre": 2 * GB, "engagement_libre": 30 * GB})}
    )
    out["st_critical"] = check_details(
        {"measures": measures(ram={"total": 8 * GB, "libre": 1 * GB, "engagement_libre": 30 * GB})}
    )
    return {key: json.loads(json.dumps(value)) for key, value in out.items()}


class FrenchTexts(unittest.TestCase):
    """The expected file was produced by the code BEFORE the texts went through `_t`: the French must not change."""

    def test_french_texts_are_unchanged(self):
        self.assertEqual(i18n.language(), "fr")
        expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
        got = render()
        self.assertEqual(sorted(got), sorted(expected))
        for state in expected:
            with self.subTest(state=state):
                self.assertEqual(got[state], expected[state])


class EnglishTexts(unittest.TestCase):
    def test_the_fragments_read_as_english_sentences(self):
        with mock.patch.object(i18n, "language", return_value="en"):
            details = check_details({"caps": ["tools"], "speed": {"ecriture": 42.5, "chargement": 1.2}, "web": False})
            vram = lines(measures(), int(19.5 * GB))["vram"]
            watch = check_details(
                {"measures": measures(ram={"total": 8 * GB, "libre": 2 * GB, "engagement_libre": 30 * GB})}
            )
        self.assertEqual(details["Active model installed"][1], "m1 installed; capabilities: tools")
        self.assertEqual(details["The model really answers"][1], "answer received (42.5 tokens/s, loading 1.2 s)")
        self.assertEqual(details["Web search"][1], "disabled in the options")
        self.assertEqual(details["Git"][1], "branch main, 3 pending change(s)")
        self.assertEqual(watch["Memory, graphics card, disks"][1], "to watch: Memory (RAM) (2.0 GB free of 8.0 GB)")
        self.assertEqual(vram[2], "17.0 GB free of 24.0 GB (7.0 GB already used); the chosen model needs about 19.5 GB")


class OtherEngine(unittest.TestCase):
    """The self-test names the engine a conversation talks to, and its deep check asks that engine, not Ollama."""

    def selftest(self, active):
        engine = mock.Mock(id="llamacpp")
        engine.name = "llama.cpp"
        engine.destination.return_value = "http://127.0.0.1:9"  # the outbound gate asks where it is
        engine.chat.return_value = {"message": {"content": "OK"}, "eval_count": 10}
        with (
            mock.patch.object(_m, "current_engine", return_value=engine),
            mock.patch.object(_m, "engine_state", return_value={"actif": active, "installes": ["m1"]}),
            mock.patch.object(_m, "ollama_json", side_effect=AssertionError("Ollama must not be asked")),
            mock.patch.object(
                _m, "settings", return_value=dict(_m.settings(), modele="m1", moteur="llamacpp", web=False)
            ),
        ):
            done = health.run_selftest(True)
        return engine, {x["nom"]: x for x in done["resultats"]}

    def test_the_check_names_and_asks_the_chosen_engine(self):
        engine, checks = self.selftest(active=True)
        self.assertNotIn("Ollama répond", checks)
        self.assertTrue(checks["llama.cpp répond"]["ok"], checks["llama.cpp répond"])
        self.assertTrue(checks["Le modèle répond vraiment"]["ok"], checks["Le modèle répond vraiment"])
        self.assertEqual(engine.chat.call_args.args[0]["model"], "m1")

    def test_a_silent_engine_is_named_in_the_failure(self):
        _engine, checks = self.selftest(active=False)
        self.assertFalse(checks["llama.cpp répond"]["ok"])
        self.assertIn("« llama.cpp » ne répond pas", checks["llama.cpp répond"]["detail"])

    def test_the_english_label_names_the_engine(self):
        with mock.patch.object(i18n, "language", return_value="en"):
            _engine, checks = self.selftest(active=True)
        self.assertIn("llama.cpp responds", checks)


if __name__ == "__main__":
    unittest.main()
