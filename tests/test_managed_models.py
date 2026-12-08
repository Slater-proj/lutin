"""The LM Studio and Colibri model pages, server side: GGUF catalogue (simulated Hugging Face), quantisations, installed models,
safe deletion, Colibri's catalogue in the same shape.
No network, no real program."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-mg-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (before the others: otherwise a circular import)
from lutin import colibri  # noqa: E402
from lutin import exllamav3_catalog  # noqa: E402
from lutin import lmstudio  # noqa: E402
from lutin import lmstudio_catalog  # noqa: E402
from lutin import llamacpp_engine as llamacpp  # noqa: E402
from lutin import engines, managed_models  # noqa: E402


def fake_hf(files=None, repos=None, calls=None):
    def f(url, headers=None):
        if calls is not None:
            calls.append(url)
        if "/tree/" in url:
            return 200, {}, json.dumps(files or []).encode()
        if "/api/models?" in url:
            return 200, {}, json.dumps(repos or []).encode()
        return 404, {}, b""

    return f


def file_entry(name, go):
    return {"type": "file", "path": name, "size": int(go * 1e9)}


class GgufCatalogue(unittest.TestCase):
    def setUp(self):
        exllamav3_catalog.CACHE.clear()

    def test_the_official_community_is_the_default_and_every_author_is_a_choice(self):
        calls = []
        repo = {
            "id": "lmstudio-community/Qwen3-8B-GGUF",
            "downloads": 900,
            "likes": 12,
            "lastModified": "2026-11-05T10:00:00Z",
            "pipeline_tag": "text-generation",
            "tags": ["gguf", "license:apache-2.0"],
        }
        r = lmstudio_catalog.search(
            "qwen",
            "recent",
            False,
            1,
            fake_hf(repos=[repo, {"id": "x/autre-modele", "tags": ["exl3"]}], calls=calls),
        )
        lmstudio_catalog.search("qwen", "populaire", True, 1, fake_hf(repos=[repo], calls=calls))
        self.assertIn("author=lmstudio-community", calls[0])
        self.assertIn("filter=gguf", calls[1])
        self.assertNotIn("author=", calls[1])
        self.assertEqual([m["id"] for m in r["modeles"]], ["lmstudio-community/Qwen3-8B-GGUF"])
        self.assertGreater(r["modeles"][0]["estimation_go"], 5, "8B à environ 4,85 bits")

    def test_files_are_grouped_by_quantisation_without_the_image_projectors(self):
        tree = [
            file_entry("Qwen3-8B-Q8_0.gguf", 8.7),
            file_entry("Qwen3-8B-Q4_K_M.gguf", 5.0),
            file_entry("mmproj-Qwen3-8B-F16.gguf", 1.2),
            file_entry("Qwen3-8B.imatrix.gguf", 0.4),
            file_entry("mtp-Qwen3-8B-Q8_0.gguf", 2.0),  # a multi-token prediction head: not a model
            file_entry("README.md", 0.00001),
            file_entry("Gros-Q4_K_M-00001-of-00002.gguf", 20),
            file_entry("Gros-Q4_K_M-00002-of-00002.gguf", 18),
            {"type": "directory", "path": "sous-dossier"},
        ]
        q = lmstudio_catalog.quantizations("lmstudio-community/Qwen3-8B-GGUF", fake_hf(tree))
        self.assertEqual([(x["revision"], x["go"], x["fichiers"]) for x in q], [("Q8_0", 8.7, 1), ("Q4_K_M", 43.0, 3)])
        with self.assertRaises(ValueError):
            lmstudio_catalog.quantizations("--help", fake_hf())


class Deletion(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-mg-s-"))

    def test_lm_studio_deletes_only_the_file_of_a_model_from_its_list(self):
        root = self.tmp / "models"
        (root / "pub" / "modele").mkdir(parents=True)
        (root / "pub" / "modele" / "a.gguf").write_bytes(b"x")
        (self.tmp / "ailleurs.txt").write_text("à garder", encoding="utf-8")

        def listing():
            return [
                {"nom": "a", "chemin": "pub/modele/a.gguf"},
                {"nom": "piege", "chemin": "../ailleurs.txt"},
                {"nom": "vide", "chemin": ""},
            ]

        with mock.patch.object(lmstudio, "models_folder", lambda: root):
            for bad in ("inconnu", "piege", "vide"):
                with self.assertRaises(ValueError, msg=bad):
                    lmstudio.remove_model(bad, listing)
            self.assertTrue((self.tmp / "ailleurs.txt").is_file())
            self.assertTrue(lmstudio.remove_model("a", listing))
        self.assertFalse((root / "pub").exists(), "les dossiers laissés vides disparaissent aussi")
        self.assertTrue(root.is_dir(), "mais pas le dossier des modèles lui-même")

    def test_colibri_lists_its_models_and_deletes_only_those_of_its_folder(self):
        d = {"donnees": self.tmp}
        root = colibri.folder_models(d)
        (root / "deepseek-v4").mkdir(parents=True)
        (root / "deepseek-v4" / "poids.bin").write_bytes(b"x" * 2000)
        other = self.tmp / "ailleurs" / "mon-modele"
        other.mkdir(parents=True)
        (other / "poids.bin").write_bytes(b"y")
        listing = colibri.installed_models(d, str(other))
        self.assertEqual(
            [(m["nom"], m["supprimable"]) for m in listing], [("deepseek-v4", True), ("mon-modele", False)]
        )
        for bad in ("", "..", "../ailleurs", "a/b", "mon-modele"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                colibri.remove_model(bad, d)
        self.assertTrue(other.is_dir())
        self.assertTrue(colibri.remove_model("deepseek-v4", d))
        self.assertEqual([m["nom"] for m in colibri.installed_models(d, "")], [])


class Engine(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-mg-m-"))
        self.previous = dict(engines.CONTEXT)
        engines.CONTEXT["donnees"] = lambda: self.tmp
        self.engine = engines.ENGINES["openai"]
        self.addCleanup(self.restore)

    def restore(self):
        cfg = llamacpp.read_config()
        for identifier in ("openai", "lmstudio", "colibri"):
            cfg.pop(identifier, None)
        llamacpp.write_config(cfg)
        engines.CONTEXT.clear()
        engines.CONTEXT.update(self.previous)

    def test_deleting_an_lm_studio_model_goes_through_lutin(self):
        self.engine = engines.ENGINES["lmstudio"]  # an engine of its own since ADR 0020
        calls = []
        with mock.patch.object(lmstudio, "remove_model", lambda nom: calls.append(nom)):
            self.engine.delete_model("a")
        self.assertEqual(calls, ["a"])
        with (
            mock.patch.object(lmstudio, "remove_model", mock.Mock(side_effect=PermissionError())),
            self.assertRaises(llamacpp.EngineError) as e,
        ):
            self.engine.delete_model("a")
        self.assertIn("arrête LM Studio", str(e.exception))

    def test_colibri_is_stopped_before_its_model_is_erased(self):
        self.engine = engines.ENGINES["colibri"]
        trail = []
        with (
            mock.patch.object(llamacpp.OpenAIEngine, "is_active", lambda self: True),
            mock.patch.object(colibri, "stop", lambda *a, **k: trail.append("arret") or True),
            mock.patch.object(colibri, "remove_model", lambda nom, d: trail.append(("supprime", nom))),
        ):
            self.engine.delete_model("m")
        self.assertEqual(trail, ["arret", ("supprime", "m")])

    def test_an_unmanaged_server_deletes_nothing(self):
        with self.assertRaises(llamacpp.EngineError):  # "openai": a server reached by its address
            self.engine.delete_model("x")


class ColibriCatalogue(unittest.TestCase):
    def test_colibris_catalogue_has_the_shape_of_the_others(self):
        raw = [
            {
                "id": "enorme-1t",
                "go": 900.0,
                "ok": False,
                "statut": "needs-disk",
                "raison": "il manque 400 Go de disque",
            },
            {"id": "moyen-200b", "go": 120.0, "ok": True, "statut": "ready", "raison": ""},
            {"id": "petit-70b", "go": 40.0, "ok": True, "statut": "ready", "raison": ""},
        ]
        fake_self = mock.Mock(_folders=dict)
        with mock.patch.object(colibri, "catalogue", lambda d: raw):
            r = managed_models.colibri_catalog(fake_self, [{"nom": "petit-70b-q4"}], "")
            self.assertEqual(
                [m["id"] for m in r["modeles"]],
                ["petit-70b", "moyen-200b", "enorme-1t"],
                "ce qui tient d'abord, du plus petit au plus gros",
            )
            self.assertEqual([m["adequation"]["niveau"] for m in r["modeles"]], ["bien", "bien", "trop_gros"])
            self.assertIn(
                "400 Go", r["modeles"][2]["adequation"]["texte"], "la raison de Colibri est montrée telle quelle"
            )
            self.assertEqual([bool(m["installes"]) for m in r["modeles"]], [True, False, False])
            self.assertTrue(all(m["direct"] for m in r["modeles"]) and r["suite"] is False)
            self.assertEqual(
                [m["id"] for m in managed_models.colibri_catalog(fake_self, [], "moyen")["modeles"]], ["moyen-200b"]
            )


class Routes(unittest.TestCase):
    def test_the_three_managed_servers_have_the_same_routes(self):
        """ADR 0020: one family of routes for every engine, its identifier in the path; the three managed servers are among the engines it serves."""
        from lutin import api_v1, engines

        family = {r["path"] for r in api_v1.table() if r["path"].startswith("/api/v1/engines/{id}/models")}
        self.assertTrue(
            {
                "/api/v1/engines/{id}/models",
                "/api/v1/engines/{id}/models/search",
                "/api/v1/engines/{id}/models/variants",
            }
            <= family
        )
        for managed_server in ("exllamav3", "lmstudio", "colibri"):
            self.assertIn(managed_server, engines.ENGINES)


if __name__ == "__main__":
    unittest.main()
