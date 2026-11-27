"""Download a model from the Ollama library without Ollama, and find the models already downloaded elsewhere."""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401
from lutin import core as _m  # noqa: E402,F401  (before dialogue: otherwise a circular import)
from lutin import agent  # noqa: E402,F401  (registers the engines)
from lutin import engines, ollama_shared_models, ollama_registry  # noqa: E402
from lutin import llamacpp_engine as llamacpp  # noqa: E402


def piece(content):
    return content, "sha256:" + hashlib.sha256(content).hexdigest()


GGUF, DIGEST_GGUF = piece(b"GGUF" + b"x" * 400)
TEMPLATE, DIGEST_TEMPLATE = piece(b"{{ .Prompt }}")
CONF, DIGEST_CONF = piece(b"{}")


def manifest():
    return json.dumps(
        {
            "config": {
                "mediaType": "application/vnd.docker.container.image.v1+json",
                "digest": DIGEST_CONF,
                "size": len(CONF),
            },
            "layers": [
                {"mediaType": "application/vnd.ollama.image.model", "digest": DIGEST_GGUF, "size": len(GGUF)},
                {
                    "mediaType": "application/vnd.ollama.image.template",
                    "digest": DIGEST_TEMPLATE,
                    "size": len(TEMPLATE),
                },
            ],
        }
    ).encode()


def fake_http(status=200, body=None):
    calls = []

    def http(url, entetes=None, delai=10):
        calls.append(url)
        return status, {}, body if body is not None else manifest()

    http.appels = calls
    return http


def fake_fetch(contents, damaged=False):
    taken = []

    def recuperer(url, destination, progression=None, ouvrir=None, taille_min=0):
        hexa = url.rsplit("sha256:", 1)[1]
        taken.append(hexa)
        data = contents["sha256:" + hexa]
        if damaged:
            data = data[:-1] + b"?"
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(data)
        if progression:
            progression("téléchargement", len(data), len(data))
        return Path(destination)

    recuperer.pris = taken
    return recuperer


ALL_BLOBS = {DIGEST_GGUF: GGUF, DIGEST_TEMPLATE: TEMPLATE, DIGEST_CONF: CONF}


class Download(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="lutin-registre-"))
        self.addCleanup(shutil.rmtree, self.folder, True)

    def test_names(self):
        self.assertEqual(ollama_registry.decompose("qwen3:8b"), ("library", "qwen3", "8b"))
        self.assertEqual(
            ollama_registry.decompose("huihui_ai/qwen3-abliterated:4b"), ("huihui_ai", "qwen3-abliterated", "4b")
        )
        self.assertEqual(ollama_registry.decompose("qwen3"), ("library", "qwen3", "latest"))
        for bad in ("", "../x", "a b", "x/../y:1", "a/b/c:1"):
            with self.assertRaises(ollama_registry.RegistryError):
                ollama_registry.decompose(bad)

    def test_a_model_is_stored_like_ollama_and_read_back_under_the_same_name(self):
        http = fake_http()
        progress = []
        ollama_registry.download(
            "huihui_ai/qwen3-abliterated:4b",
            self.folder,
            lambda t, f, tot: progress.append((f, tot)),
            http=http,
            recuperer=fake_fetch(ALL_BLOBS),
        )
        self.assertIn("/v2/huihui_ai/qwen3-abliterated/manifests/4b", http.appels[0])
        read = ollama_shared_models.read_shared(self.folder)
        self.assertEqual(list(read), ["huihui_ai/qwen3-abliterated:4b"], "le même nom que dans Ollama")
        self.assertEqual(read["huihui_ai/qwen3-abliterated:4b"]["fichier"].read_bytes(), GGUF)
        self.assertEqual(progress[-1][0], progress[-1][1], "la progression va jusqu'au bout")

    def test_missing_model_corrupt_piece_and_resume(self):
        with self.assertRaises(ollama_registry.RegistryError) as e:
            ollama_registry.download(
                "nexiste:pas", self.folder, http=fake_http(404, b""), recuperer=fake_fetch(ALL_BLOBS)
            )
        self.assertIn(
            "does not exist", str(e.exception), "le message est reconnu par la page (modèle retiré de la liste)"
        )
        with self.assertRaises(ollama_registry.RegistryError) as e:
            ollama_registry.download(
                "qwen3:8b", self.folder, http=fake_http(), recuperer=fake_fetch(ALL_BLOBS, damaged=True)
            )
        self.assertIn("corrompu", str(e.exception))
        self.assertEqual(
            ollama_shared_models.read_shared(self.folder), {}, "rien n'est annoncé tant que le modèle n'est pas entier"
        )
        self.assertFalse(
            list((self.folder / "blobs").glob("sha256-*"))
            and any(
                f.stat().st_size == len(GGUF) and f.read_bytes() != GGUF
                for f in (self.folder / "blobs").glob("sha256-*")
            ),
            "le morceau abîmé est supprimé",
        )
        two = fake_fetch(ALL_BLOBS)
        ollama_registry.download("qwen3:8b", self.folder, http=fake_http(), recuperer=two)
        another = fake_fetch(ALL_BLOBS)
        ollama_registry.download("qwen3:4b", self.folder, http=fake_http(), recuperer=another)
        self.assertEqual(another.pris, [], "les morceaux déjà présents ne sont pas retéléchargés")

    def test_a_manifest_without_model_or_unreadable_is_refused(self):
        without = json.dumps(
            {"layers": [{"mediaType": "application/vnd.ollama.image.template", "digest": DIGEST_TEMPLATE, "size": 3}]}
        ).encode()
        with self.assertRaises(ollama_registry.RegistryError):
            ollama_registry.download("x:1", self.folder, http=fake_http(200, without), recuperer=fake_fetch(ALL_BLOBS))
        with self.assertRaises(ollama_registry.RegistryError):
            ollama_registry.download(
                "x:1", self.folder, http=fake_http(200, b"pas du json"), recuperer=fake_fetch(ALL_BLOBS)
            )

    def test_removal_keeps_the_pieces_still_used(self):
        for nom in ("qwen3:8b", "qwen3:4b"):
            ollama_registry.download(nom, self.folder, http=fake_http(), recuperer=fake_fetch(ALL_BLOBS))
        freed = ollama_registry.remove("qwen3:8b", self.folder)
        self.assertEqual(freed, 0, "le même fichier sert encore au modèle 4b")
        self.assertEqual(list(ollama_shared_models.read_shared(self.folder)), ["qwen3:4b"])
        ollama_registry.remove("qwen3:4b", self.folder)
        self.assertEqual(list((self.folder / "blobs").glob("sha256-*")), [], "plus aucun modèle : plus aucun morceau")
        self.assertEqual(ollama_registry.remove("absent:1", self.folder), 0)


class InLlamaCpp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-registre-llama-"))
        self.previous = dict(engines.CONTEXT)
        engines.CONTEXT.update(
            donnees=lambda: self.tmp,
            en_docker=lambda: False,
            hors_ligne=lambda: False,
            profil=lambda: None,
            profil_attendu=None,
            dossier_ollama=lambda: None,
        )
        llamacpp.SHARED_CACHE.clear()
        self.engine = llamacpp.LlamaCppEngine()
        self.addCleanup(
            lambda: (
                engines.CONTEXT.update(self.previous),
                llamacpp.SHARED_CACHE.clear(),
                shutil.rmtree(self.tmp, ignore_errors=True),
            )
        )

    def test_download_then_list_then_remove(self):
        real_download = ollama_registry.download
        ollama_registry.download = lambda modele, dossier, progression=None: real_download(
            modele, dossier, progression, http=fake_http(), recuperer=fake_fetch(ALL_BLOBS)
        )
        self.addCleanup(setattr, ollama_registry, "download", real_download)
        self.engine.telecharger_ollama("qwen3:8b", lambda *a: None)
        r = self.engine.modeles()
        self.assertEqual(r["installes"], ["qwen3:8b"])
        self.assertEqual(r["partages"], [], "téléchargé par Lutin pour llama.cpp : pas « d'Ollama »")
        self.assertEqual(self.engine._model_file("qwen3:8b").read_bytes(), GGUF)
        self.engine.supprimer_modele("qwen3:8b")
        self.assertEqual(self.engine.modeles()["installes"], [])

    def test_external_server_does_not_download(self):
        llamacpp.configure("llamacpp", "http://127.0.0.1:9999")
        with self.assertRaises(llamacpp.EngineError):
            self.engine.telecharger_ollama("qwen3:8b", lambda *a: None)


if __name__ == "__main__":
    unittest.main()
