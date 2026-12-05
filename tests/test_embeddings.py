"""Search by meaning (optional): finds a passage without a common word, falls back on words when the model is missing, keeps its vectors, installs in the background."""

import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-sens-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import embeddings, recall, vector_store  # noqa: E402
from lutin import core as _m  # noqa: E402

# « families of meaning »: the words of one family give the same vector, no common word needed
FAMILIES = [
    ("prison", "détention", "cellule", "incarcération"),
    ("musique", "guitare", "concert"),
    ("cuisine", "recette", "four"),
]
MODE, CALLS, PULL = {"v": "ok"}, [], []
MODEL = "nomic-embed-text"


def kept(conv_id):
    """The vectors of a conversation are kept: in the store after M-5 (V2 P-7), which a new database gets at once."""
    return bool(vector_store.load("conversation:" + conv_id, MODEL))


def vector(text):
    t = text.lower()
    return [float(sum(word in t for word in family)) + 0.01 for family in FAMILIES]


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8"))
        if self.path == "/api/embed":
            CALLS.append(body["input"])
            if MODE["v"] == "absent":
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b'{"error": "model not found"}')
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"embeddings": [vector(t) for t in body["input"]]}).encode("utf-8"))
        elif self.path == "/api/pull":
            PULL.append(body)
            self.send_response(200)
            self.end_headers()
            for done in (100, 400, 1000):
                self.wfile.write(
                    (json.dumps({"status": "pulling", "total": 1000, "completed": done}) + "\n").encode("utf-8")
                )
                self.wfile.flush()
            self.wfile.write(b'{"status": "success"}\n')


class Semantic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.real_ollama, _m.OLLAMA = _m.OLLAMA, "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.real_settings = _m.settings
        cls.semantic = {"recherche_sens": True, "modele_embeddings": "nomic-embed-text"}
        _m.settings = lambda: dict(cls.real_settings(), **cls.semantic)

    @classmethod
    def tearDownClass(cls):
        _m.OLLAMA, _m.settings = cls.real_ollama, cls.real_settings
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        MODE["v"] = "ok"
        CALLS.clear()
        PULL.clear()
        embeddings.FAILURE.update(jusqua=0.0, vu=False)
        self.semantic["recherche_sens"] = True
        c = _m.conv_new()
        padding = (
            " Voici un long développement quelconque, sans rapport avec le reste." * 12
        )  # each topic makes its own chunk (about 800 characters)
        c["messages"] = [
            {
                "role": "user",
                "content": "Parle-moi de la grande prison et de ses cellules. La détention y dure des années, personne ne quitte les lieux avant la fin de sa peine."
                + padding,
            },
            {
                "role": "user",
                "content": "Et pour la guitare de Paul ? Il joue un concert ce soir, c'est sa seule sortie." + padding,
            },
            {"role": "user", "content": "Quelle recette pour le dîner ? Un plat au four avec des légumes." + padding},
        ]
        _m.conv_write(c)
        self.conv_id = c["id"]
        recall.THREAD.clear()

    def test_passage_without_common_word_found_by_meaning(self):
        passages = recall.thread_passages(self.conv_id, "Durée d une incarcération ?", 1)
        self.assertTrue(passages and "détention" in passages[0]["m"]["texte"], passages)
        self.semantic["recherche_sens"] = False  # without meaning, no useful word in common with « personne ne sort »
        without = recall.thread_passages(self.conv_id, "Durée d une incarcération ?", 1)
        self.assertFalse(without and "détention" in without[0]["m"]["texte"])

    def test_vectors_kept_on_disk_not_recomputed(self):
        recall.thread_passages(self.conv_id, "détention", 1)
        first_count = sum(len(a) for a in CALLS)
        self.assertEqual(
            first_count, 1 + len(recall.thread_chunks(self.conv_id)[0])
        )  # the question + each passage, once
        self.assertTrue(kept(self.conv_id), "the vectors are kept (in the store since M-5)")
        CALLS.clear()
        recall.THREAD.clear()
        recall.thread_passages(self.conv_id, "concert", 1)
        self.assertEqual(sum(len(a) for a in CALLS), 1)  # only the question is vectorised
        embeddings.remove(self.conv_id)
        self.assertFalse(kept(self.conv_id))

    def test_without_model_falls_back_on_words(self):
        MODE["v"] = "absent"
        passages = recall.thread_passages(self.conv_id, "guitare", 1)
        self.assertTrue(passages and "guitare" in passages[0]["m"]["texte"].lower())
        n = len(CALLS)
        recall.thread_passages(self.conv_id, "guitare", 1)
        self.assertEqual(len(CALLS), n, "pas de nouvelle tentative pendant la pause")

    def test_cut_off_does_not_contact_ollama(self):
        self.semantic["recherche_sens"] = False
        recall.thread_passages(self.conv_id, "prison", 1)
        self.assertEqual(CALLS, [])

    def test_time_budget_bounds_vectorisation(self):
        self.assertEqual(
            embeddings.similarities(self.conv_id, recall.thread_chunks(self.conv_id)[0], "prison", budget=-1).__class__,
            dict,
        )
        self.assertFalse(kept(self.conv_id), "budget épuisé : rien n'a été vectorisé")

    def test_vectors_of_another_model_not_used(self):
        recall.thread_passages(self.conv_id, "prison", 1)
        self.semantic["modele_embeddings"] = "autre-modele"
        try:
            self.assertEqual(embeddings._load(self.conv_id, "autre-modele"), {})
        finally:
            self.semantic["modele_embeddings"] = "nomic-embed-text"

    def test_orphan_cleanup(self):
        recall.thread_passages(self.conv_id, "prison", 1)
        vector_store.save("conversation:zzzzzzzz", MODEL, {"k": embeddings._normalize([1.0, 0.0])}, {"k"})
        embeddings._path("zzzzzzzz").parent.mkdir(parents=True, exist_ok=True)
        embeddings._path("zzzzzzzz").write_text("{}", encoding="utf-8")  # a file left by 1.x
        embeddings.clean_orphans({self.conv_id})
        self.assertTrue(kept(self.conv_id))
        self.assertFalse(kept("zzzzzzzz"), "the vectors of a conversation gone are removed from the store")
        self.assertFalse(embeddings._path("zzzzzzzz").exists(), "and its 1.x file")

    def test_install_downloads_in_background_with_progress(self):
        """The download goes through the same tracking as the models of the Models tab: progress, entry in the list, removal possible."""
        embeddings._m.PULLS.pop("nomic-embed-text", None)
        self.assertEqual(embeddings.installation_state()["etat"], "")
        embeddings.start_installation()
        for _ in range(100):
            if embeddings.installation_state()["etat"] != "en cours":
                break
            time.sleep(0.05)
        i = embeddings.installation_state()
        self.assertEqual(i["etat"], "fini", i)
        self.assertEqual(i["fait"], 1000)
        self.assertEqual(PULL[0]["model"], "nomic-embed-text")
        self.assertIn(
            "nomic-embed-text",
            embeddings._m.read_model_registry()["perso"],
            "le modèle est dans la liste de l'onglet Modèles",
        )
        embeddings._m.PULLS.pop("nomic-embed-text", None)

    def test_download_error_is_shown_and_can_retry(self):
        embeddings._m.PULLS["nomic-embed-text"] = {"statut": "erreur", "fait": 0, "total": 0, "texte": "pas de réseau"}
        try:
            i = embeddings.installation_state()
            self.assertEqual((i["etat"], i["erreur"]), ("erreur", "pas de réseau"))
        finally:
            embeddings._m.PULLS.pop("nomic-embed-text", None)


if __name__ == "__main__":
    unittest.main()
