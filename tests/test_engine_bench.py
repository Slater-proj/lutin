"""Engine comparison bench and recommendation: measures on fake engines, rule "keep the simplest under a 10% gap", result kept and to redo when hardware changes."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-bancmoteurs-"))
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
from lutin import engine_bench as bm  # noqa: E402
from lutin import hardware, engines  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class Flux:
    def __init__(self, evenements):
        self.evenements = evenements

    def __enter__(self):
        return iter(self.evenements)

    def __exit__(self, *_):
        return False


class Fake:
    """A test engine: answers `tok_s` tokens per second (the engine's figures), or fails."""

    kind = "x"

    def __init__(self, ident, nom, tok_s=50.0, version="1.0", modeles=("m",), echec=None, installe=True, actif=True):
        self.id, self.name, self.tok_s, self.version, self.modeles_, self.echec, self.installe, self.actif_ = (
            ident,
            nom,
            tok_s,
            version,
            list(modeles),
            echec,
            installe,
            actif,
        )
        self.appels = 0

    def status(self):
        return {"installe": self.installe, "actif": self.actif_, "version": self.version}

    def models(self):
        return {"actif": self.actif_, "installes": self.modeles_}

    def chat_stream(self, body, timeout=900):
        self.appels += 1
        if self.echec:
            raise RuntimeError(self.echec)
        n = 100
        return Flux(
            [
                {"message": {"role": "assistant", "content": "mot "}, "done": False},
                {
                    "done": True,
                    "eval_count": n,
                    "eval_duration": int(n / self.tok_s * 1e9),
                    "prompt_eval_count": 40,
                    "prompt_eval_duration": int(0.05 * 1e9),
                },
            ]
        )


class Horloge:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.5
        return self.t


class Profil:
    def __init__(self, gpu=None, integrees=False, cpu="CPU test", ram=32, gpus=()):
        self._gpu, self._integrees, self.cpu, self.ram_go, self.gpus = gpu, integrees, cpu, ram, list(gpus)

    def gpu_principal(self):
        return self._gpu

    def gpus_integrees(self):
        return [1] if self._integrees else []

    def resume(self):
        return "machine de test"


def carte(fabricant, vram, nom="Carte"):
    return hardware.Gpu(nom=nom, fabricant=fabricant, vram_go=vram, source="test")


class Base(unittest.TestCase):
    def setUp(self):
        self.ancien = dict(engines.ENGINES)
        self.addCleanup(lambda: (engines.ENGINES.clear(), engines.ENGINES.update(self.ancien)))

    def installer(self, ollama, llama):
        """Only the engines a test installs take part: the servers Lutin manages (ADR 0020, engines of their own) would probe this machine."""
        engines.ENGINES["ollama"], engines.ENGINES["llamacpp"] = ollama, llama
        for identifier in engines.MANAGED_SERVERS:
            engines.ENGINES.pop(identifier, None)


class Mesure(Base):
    def test_engine_figures_give_speed(self):
        r = bm.measure(
            Fake("ollama", "Ollama", tok_s=40), "m", "rapide", horloge=Horloge(), memoire=lambda: {"ram": 1, "vram": 2}
        )
        self.assertTrue(r["ok"])
        self.assertEqual((r["tok_s"], r["passes"], r["ram"], r["vram"]), (40.0, 3, 1, 2))
        self.assertEqual(r["lecture_tok_s"], 800)
        self.assertIsNotNone(r["charge_s"])

    def test_deep_mode_makes_more_passes(self):
        f = Fake("ollama", "Ollama")
        bm.measure(f, "m", "approfondi", horloge=Horloge())
        self.assertEqual(f.appels, 1 + bm.PASSES["approfondi"])

    def test_a_failure_is_a_result_not_an_exception(self):
        r = bm.measure(Fake("llamacpp", "llama.cpp", echec="le serveur ne démarre pas"), "m", horloge=Horloge())
        self.assertFalse(r["ok"])
        self.assertIn("ne démarre pas", r["erreurs"][0])
        self.assertIsNone(r["tok_s"])

    def test_without_engine_figures_speed_is_timed_by_clock(self):
        class SansChiffres(Fake):
            def chat_stream(self, body, timeout=900):
                return Flux([{"message": {"content": "a"}, "done": False}] * 30 + [{"done": True}])

        r = bm.measure(SansChiffres("openai", "X"), "m", horloge=Horloge())
        self.assertTrue(r["ok"])
        self.assertGreater(r["tok_s"], 0)


class Equivalence(unittest.TestCase):
    """The same model has a different name from one engine to another: the comparison matches them by family and size, never at random."""

    def test_same_name_always_wins(self):
        self.assertEqual(bm.equivalent("qwen3:8b", ["autre", "qwen3:8b"]), "qwen3:8b")

    def test_gguf_file_lm_studio_repo_and_ollama_name_match(self):
        self.assertEqual(
            bm.equivalent("qwen3:8b", ["Qwen3-8B-Q4_K_M", "Qwen3-14B-Q4_K_M", "llama3.1-8b"]), "Qwen3-8B-Q4_K_M"
        )
        self.assertEqual(bm.equivalent("qwen3:8b", ["qwen/qwen3-8b", "qwen/qwen3-4b"]), "qwen/qwen3-8b")
        self.assertEqual(bm.equivalent("qwen3:8b", ["Qwen3-8B-Instruct-exl3-4.0bpw"]), "Qwen3-8B-Instruct-exl3-4.0bpw")

    def test_other_size_or_family_is_never_taken(self):
        self.assertIsNone(bm.equivalent("qwen3:8b", ["Qwen3-14B-Q4_K_M", "llama3.1-8b", "qwen2.5-8b-x"][:2]))
        self.assertIsNone(bm.equivalent("qwen3-coder:30b", ["Qwen3-30B-Q4_K_M"]), "qwen3-coder n'est pas qwen3")
        self.assertIsNone(bm.equivalent("monmodele", ["monmodele-q4"]), "sans taille dans le nom on ne devine pas")
        self.assertIsNone(bm.equivalent("", []))


class Comparaison(Base):
    def lancer(self, o, second, **kw):
        self.installer(o, second)
        liberes = []
        r = bm.compare(
            "m",
            "rapide",
            Profil(),
            horloge=Horloge(),
            memoire=lambda i, m: None,
            liberer_autres=lambda a, m: liberes.append(list(a)),
            date="2026-11-07T10:00:00",
            **kw,
        )
        return r, liberes

    def test_gap_under_ten_percent_keeps_simplest(self):
        r, liberes = self.lancer(Fake("ollama", "Ollama", 100), Fake("llamacpp", "llama.cpp", 105))
        self.assertEqual(r["recommandation"]["moteur"], "ollama")
        self.assertEqual(r["recommandation"]["source"], "banc")
        self.assertIn("plus simple", r["recommandation"]["raison"])
        self.assertEqual(liberes, [["llamacpp"], ["ollama"]], "chaque moteur est mesuré après avoir déchargé l'autre")

    def test_clearly_better_engine_recommended_with_reason(self):
        r, _ = self.lancer(Fake("ollama", "Ollama", 100), Fake("llamacpp", "llama.cpp", 130))
        rec = r["recommandation"]
        self.assertEqual(rec["moteur"], "llamacpp")
        self.assertIn("130", rec["raison"])
        self.assertIn("100", rec["raison"])
        self.assertIn("+30", rec["raison"])

    def test_unstable_engine_is_never_recommended(self):
        r, _ = self.lancer(Fake("ollama", "Ollama", 100), Fake("llamacpp", "llama.cpp", 300, echec="plantage"))
        self.assertEqual(
            r["recommandation"]["source"],
            "regles",
            "un seul moteur a réussi : pas de comparaison, on retombe sur les règles",
        )
        self.assertEqual(r["recommandation"]["moteur"], "ollama")

    def test_engine_without_model_is_ignored_with_reason(self):
        r, liberes = self.lancer(Fake("ollama", "Ollama", 100), Fake("llamacpp", "llama.cpp", modeles=("autre",)))
        self.assertEqual([m["id"] for m in r["moteurs"]], ["ollama"])
        self.assertEqual(
            [(i["id"], i["raison"]) for i in r["ignores"]], [("llamacpp", "n'a ni ce modèle ni un équivalent")]
        )
        self.assertEqual(liberes, [], "un seul moteur : rien à décharger")

    def test_no_engine_ready(self):
        r, _ = self.lancer(
            Fake("ollama", "Ollama", installe=False), Fake("llamacpp", "llama.cpp", actif=False, installe=False)
        )
        self.assertEqual(r["moteurs"], [])
        self.assertEqual(len(r["ignores"]), 2)

    def test_readable_text_says_everything(self):
        r, _ = self.lancer(Fake("ollama", "Ollama", 100), Fake("llamacpp", "llama.cpp", 130))
        t = bm.readable(r)
        for attendu in ("Ollama", "llama.cpp", "jetons/s", "Recommandation"):
            self.assertIn(attendu, t)


class Recommandation(unittest.TestCase):
    def test_rules_marked_as_not_measured(self):
        cas = [
            (Profil(carte("nvidia", 12)), "ollama"),
            (Profil(carte("amd", 8)), "llamacpp"),
            (Profil(None, integrees=True), "ollama"),
            (Profil(None), "ollama"),
        ]
        for profil, attendu in cas:
            r = bm.recommend(profil)
            self.assertEqual(r["moteur"], attendu)
            self.assertEqual(r["source"], "regles")
            self.assertIn("pas encore mesuré", r["raison"])
            self.assertTrue(r["limites"])

    def test_docker_follows_same_rules_as_engines_installed_from_page(self):
        r = bm.recommend(Profil(carte("nvidia", 24)), docker=True)
        self.assertEqual(r["moteur"], "ollama")
        self.assertNotIn("image", r["raison"])  # no more Ollama in the image: the page installs it

    def test_without_installed_model_recommendation_is_theoretical(self):
        self.assertTrue(bm.recommend(Profil(), modele_installe=False)["theorique"])
        self.assertFalse(bm.recommend(Profil(), modele_installe=True)["theorique"])

    def test_without_profile_no_exception(self):
        self.assertEqual(bm.recommend(None)["moteur"], "ollama")


class Conservation(Base):
    def resultat(self, version="1.0", cpu="CPU A"):
        self.installer(Fake("ollama", "Ollama", version=version), Fake("llamacpp", "llama.cpp", version="b100"))
        return bm.compare(
            "m",
            "rapide",
            Profil(cpu=cpu),
            horloge=Horloge(),
            memoire=lambda i, m: None,
            liberer_autres=lambda a, m: None,
        )

    def test_save_read_and_keep_last_per_model(self):
        d = Path(tempfile.mkdtemp(dir=_TEMP))
        r = self.resultat()
        bm.save(d, r)
        bm.save(d, dict(r, modele="autre"))
        self.assertEqual(set(bm.read(d)), {"m", "autre"})
        self.assertEqual(bm.read(d)["m"]["moteurs"][0]["id"], "ollama")
        self.assertEqual(bm.read(_TEMP / "absent"), {})

    def test_redo_when_hardware_or_version_changes(self):
        r = self.resultat()
        versions = {"ollama": "1.0", "llamacpp": "b100"}
        self.assertFalse(bm.needs_rerun(r, Profil(cpu="CPU A"), versions))
        self.assertTrue(bm.needs_rerun(r, Profil(cpu="CPU B"), versions), "autre processeur")
        self.assertTrue(
            bm.needs_rerun(r, Profil(cpu="CPU A"), dict(versions, ollama="2.0")), "nouvelle version d'Ollama"
        )
        self.assertTrue(bm.needs_rerun(r, Profil(cpu="CPU A", ram=64), versions), "autre quantité de mémoire")
        self.assertTrue(bm.needs_rerun(None, Profil(), versions))

    def test_shared_file_contains_nothing_personal(self):
        r = self.resultat()
        text = bm.export(r)
        d = json.loads(text)
        self.assertNotIn("recommandation", d)
        self.assertEqual(d["modele"], "m")
        for interdit in (
            os.path.expanduser("~"),
            os.environ.get("USERNAME", "\0"),
            os.environ.get("COMPUTERNAME", "\0"),
            str(_TEMP),
        ):
            self.assertNotIn(interdit, text)

    def test_view_flags_outdated_result_and_does_not_use_it_to_recommend(self):
        d = Path(tempfile.mkdtemp(dir=_TEMP))
        r = self.resultat()
        r["moteurs"][1]["tok_s"] = 500  # a flattering result for llama.cpp
        bm.save(d, r)
        self.installer(Fake("ollama", "Ollama", version="1.0"), Fake("llamacpp", "llama.cpp", version="b100"))
        v = bm.view(d, "m", Profil(cpu="CPU A"))
        self.assertFalse(v["a_refaire"])
        self.assertEqual(v["recommandation"]["moteur"], "llamacpp")
        self.installer(Fake("ollama", "Ollama", version="9.9"), Fake("llamacpp", "llama.cpp", version="b100"))
        v = bm.view(d, "m", Profil(cpu="CPU A"))
        self.assertTrue(v["a_refaire"])
        self.assertEqual(v["recommandation"]["source"], "regles", "un résultat périmé ne décide plus")


class Lancement(Base):
    def test_running_openai_server_joins_comparison_with_own_model_name(self):
        class Serveur(Fake):
            def address(self):
                return "http://127.0.0.1:1234/v1"

        self.installer(
            Fake("ollama", "Ollama", 100, modeles=("qwen3:8b",)), Fake("llamacpp", "llama.cpp", 100, installe=False)
        )
        engines.ENGINES["lmstudio"] = Serveur(
            "lmstudio", "LM Studio", 60, modeles=("qwen/qwen3-8b", "autre-70b")
        )  # an engine of its own since ADR 0020
        utilises = []
        r = bm.compare(
            "qwen3:8b",
            "rapide",
            Profil(),
            horloge=Horloge(),
            memoire=lambda i, m: utilises.append((i, m)) or None,
            liberer_autres=lambda a, m: None,
            date="2026-11-09T10:00:00",
        )
        self.assertEqual(
            [(m["nom"], m["modele"]) for m in r["moteurs"]], [("Ollama", "qwen3:8b"), ("LM Studio", "qwen/qwen3-8b")]
        )
        self.assertIn(
            ("lmstudio", "qwen/qwen3-8b"), utilises, "la mémoire est lue avec le nom de modèle PROPRE à ce moteur"
        )
        self.assertEqual([i["id"] for i in r["ignores"]], ["llamacpp"])

    def test_stopped_openai_server_flagged_not_started_and_without_address_absent(self):
        self.installer(Fake("ollama", "Ollama", 100), Fake("llamacpp", "llama.cpp", 100))
        arrete = Fake("openai", "Serveur compatible OpenAI", 60, actif=False)
        arrete.address = lambda: "http://127.0.0.1:1234/v1"
        engines.ENGINES["openai"] = arrete
        raisons = {mo.id: raison for mo, raison, _ in bm.available("m")}
        self.assertEqual(raisons["openai"], "pas démarré")
        without_address = Fake("openai", "Serveur compatible OpenAI", 60)
        without_address.address = lambda: ""
        engines.ENGINES["openai"] = without_address
        self.assertNotIn("openai", [mo.id for mo, _, _ in bm.available("m")])

    def test_compare_asks_two_engines(self):
        self.installer(Fake("ollama", "Ollama", 100), Fake("llamacpp", "llama.cpp", installe=False))
        d = Path(tempfile.mkdtemp(dir=_TEMP))
        with self.assertRaises(ValueError) as e:
            bm.launch("m", "rapide", d, Profil())
        self.assertIn("au moins deux", str(e.exception))
        v = bm.view(d, "m", Profil())
        self.assertEqual(v["comparables"], 1)
        self.assertTrue(any(x["raison"] for x in v["disponibilite"]))

    def test_one_comparison_at_a_time_and_result_kept(self):
        self.installer(Fake("ollama", "Ollama", 100), Fake("llamacpp", "llama.cpp", 100))
        d = Path(tempfile.mkdtemp(dir=_TEMP))
        with self.assertRaises(ValueError):
            bm.launch("", "rapide", d, Profil())
        with self.assertRaises(ValueError):
            bm.launch("m", "bizarre", d, Profil())
        opened, entre = threading.Event(), threading.Event()

        def retenir(
            autres, modele
        ):  # the first comparison stays "in progress" until released: the test no longer depends on the machine's speed
            entre.set()
            opened.wait(10)

        bm.launch("m", "rapide", d, Profil(), liberer_autres=retenir, memoire=lambda i, m: None)
        self.assertTrue(entre.wait(10))
        with self.assertRaises(ValueError):
            bm.launch("m", "rapide", d, Profil())
        opened.set()
        end = time.time() + 20
        while bm.STATE["en_cours"] and time.time() < end:
            time.sleep(0.05)
        self.assertFalse(bm.STATE["en_cours"])
        self.assertEqual(bm.STATE["erreur"], "")
        self.assertIn("m", bm.read(d))

    def test_no_engine_ready_gives_clear_error(self):
        self.installer(Fake("ollama", "Ollama", installe=False), Fake("llamacpp", "llama.cpp", installe=False))
        d = Path(tempfile.mkdtemp(dir=_TEMP))
        with self.assertRaises(
            ValueError
        ) as e:  # refused at once, with each engine's reason (before: started for nothing)
            bm.launch("m", "rapide", d, Profil())
        self.assertIn("pas installé", str(e.exception))
        self.assertFalse(bm.STATE["en_cours"])
        self.assertEqual(bm.read(d), {})


class Branchement(unittest.TestCase):
    def test_la_commande_existe(self):
        r = subprocess.run(
            [sys.executable, "-m", "lutin", "bench-moteurs", "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(ROOT),
            env=dict(os.environ, PYTHONPATH=str(ROOT / "src"), LUTIN_LANGUE="fr"),
            timeout=60,
        )
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        self.assertIn("--mode", r.stdout)
        self.assertIn("--sortie", r.stdout)

    def test_routes_and_page(self):
        from lutin import api_v1

        routes = {(r["method"], r["path"]) for r in api_v1.table()}
        self.assertTrue({("GET", "/api/v1/engines/comparison"), ("POST", "/api/v1/engines/comparison")} <= routes)
        ecrans = ROOT / "frontend" / "src"
        self.assertTrue(
            any("/engines/comparison" in f.read_text(encoding="utf-8") for f in ecrans.rglob("*.svelte")),
            "the interface shows the comparison",
        )


if __name__ == "__main__":
    unittest.main()
