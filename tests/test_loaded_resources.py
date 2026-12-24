"""What is loaded in memory (Health page): Ollama models, llama.cpp server, ComfyUI, greedy programs; unload each thing on click, nothing else."""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-ressources-"))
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
from lutin import llamacpp_engine as ml  # noqa: E402
from lutin import engines, loaded_resources as rc  # noqa: E402

APPELS = []


class FauxOutils(BaseHTTPRequestHandler):
    """Handles both Ollama (/api/ps, /api/generate) and ComfyUI (/system_stats, /queue, /free)."""

    en_cours = 0

    def log_message(self, *a):
        pass

    def _json(self, o):
        d = json.dumps(o).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def do_GET(self):
        if self.path == "/api/ps":
            return self._json(
                {
                    "models": [
                        {
                            "name": "qwen3:8b",
                            "size": 6 * 1024**3,
                            "size_vram": 5 * 1024**3,
                            "expires_at": "2026-11-07T15:42:10+01:00",
                        },
                        {
                            "name": "nomic-embed-text:latest",
                            "size": 300 * 1024**2,
                            "size_vram": 0,
                            "expires_at": "0001-01-01T00:00:00Z",
                        },
                    ]
                }
            )
        if self.path == "/system_stats":
            return self._json(
                {
                    "devices": [
                        {
                            "name": "cuda:0",
                            "vram_total": 12 * 1024**3,
                            "vram_free": 4 * 1024**3,
                            "torch_vram_total": 7 * 1024**3,
                            "torch_vram_free": 1 * 1024**3,
                        }
                    ]
                }
            )
        if self.path == "/queue":
            return self._json({"queue_running": [1] * FauxOutils.en_cours, "queue_pending": []})
        self._json({})
        return None

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        APPELS.append((self.path, body))
        self._json({})


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = ThreadingHTTPServer(("127.0.0.1", 0), FauxOutils)
        threading.Thread(target=cls.s.serve_forever, daemon=True).start()
        url = "http://127.0.0.1:%d" % cls.s.server_address[1]
        cls.ancien = _m.OLLAMA
        _m.OLLAMA = url
        os.environ["COMFY_URL"] = url

    @classmethod
    def tearDownClass(cls):
        _m.OLLAMA = cls.ancien
        os.environ.pop("COMFY_URL", None)
        cls.s.shutdown()

    def setUp(self):
        APPELS.clear()
        FauxOutils.en_cours = 0


class Charges(Base):
    def test_ollama_models_with_their_share_on_card(self):
        c = rc.loaded_ollama()
        self.assertEqual([x["id"] for x in c], ["ollama:qwen3:8b", "ollama:nomic-embed-text:latest"])
        q = c[0]
        self.assertEqual((q["vram"], q["ram"]), (5 * 1024**3, 1024**3))
        self.assertIn("15:42", q["detail"])
        self.assertEqual(c[1]["detail"], "", "une expiration « zéro » n'est pas affichée")
        self.assertTrue(all(x["dechargeable"] for x in c))

    def test_comfyui_shows_its_cache_and_does_not_unload_mid_work(self):
        c = rc.loaded_comfy()
        self.assertEqual(c[0]["vram"], 6 * 1024**3)
        self.assertTrue(c[0]["dechargeable"])
        FauxOutils.en_cours = 1
        c = rc.loaded_comfy()
        self.assertFalse(c[0]["dechargeable"])
        self.assertIn("génère 1", c[0]["detail"])

    def test_missing_tools_nothing_to_show(self):
        ancien = _m.OLLAMA
        _m.OLLAMA = "http://127.0.0.1:9"
        os.environ["COMFY_URL"] = "http://127.0.0.1:9"
        try:
            self.assertEqual(rc.loaded_ollama(), [])
            self.assertEqual(rc.loaded_comfy(), [])
        finally:
            _m.OLLAMA = ancien
            os.environ["COMFY_URL"] = "http://127.0.0.1:%d" % self.s.server_address[1]

    def test_managed_llamacpp_server_listed_with_its_memory(self):
        class Proc:
            pid = os.getpid()

            def poll(self):
                return None

        ancien = dict(ml.SERVER)
        ml.SERVER.update(proc=Proc(), modele="un", noms=())
        try:
            c = rc.loaded_llamacpp()
            self.assertEqual(c[0]["id"], "llamacpp")
            self.assertEqual(c[0]["nom"], "un")
            self.assertGreater(c[0]["ram"] or 0, 1_000_000, "la mémoire de ce processus Python se lit")
            ml.SERVER.update(modele=ml.ROUTER, noms=("a", "b"))
            self.assertIn("2 modèles", rc.loaded_llamacpp()[0]["nom"])
        finally:
            ml.SERVER.update(ancien)
        self.assertEqual(rc.loaded_llamacpp(), [], "arrêté : rien à décharger")

    def test_full_state(self):
        with (
            mock.patch.object(
                _m, "system_memory", lambda: {"total": 32 * 1024**3, "libre": 10 * 1024**3, "engagement_libre": 0}
            ),
            mock.patch.object(
                _m,
                "video_memory",
                lambda: {"nom": "Carte", "total": 12 * 1024**3, "utilise": 8 * 1024**3, "libre": 4 * 1024**3},
            ),
            mock.patch.object(rc, "list_process", lambda: [("ollama", 500), ("chrome", 900), ("chrome", 800)]),
        ):
            rc.MEMO["t"] = 0
            e = rc.state()
        self.assertEqual(e["ram"]["total"], 32 * 1024**3)
        self.assertGreaterEqual(len(e["charges"]), 3)
        self.assertEqual([g["nom"] for g in e["programmes"]], ["chrome", "ollama"])
        self.assertEqual(
            (e["programmes"][0]["nombre"], e["programmes"][0]["octets"], e["programmes"][0]["ia"]), (2, 1700, False)
        )
        self.assertTrue(e["programmes"][1]["ia"])


class Decharger(Base):
    def test_ollama_model_unloaded_with_keep_alive_zero(self):
        r = rc.unload("ollama:qwen3:8b")
        self.assertTrue(r["ok"])
        self.assertEqual(APPELS, [("/api/generate", {"model": "qwen3:8b", "prompt": "", "keep_alive": 0})])

    def test_comfyui_frees_its_models(self):
        rc.unload("comfyui")
        self.assertEqual(APPELS, [("/free", {"unload_models": True, "free_memory": True})])

    def test_llamacpp_stops(self):
        arrete = []
        with mock.patch.object(engines.ENGINES["llamacpp"], "stop", lambda save=False: arrete.append(save)):
            rc.unload("llamacpp")
        self.assertEqual(arrete, [True], "stopped once, the conversation cache kept first (2.1)")

    def test_invalid_requests_refused_without_sending_anything(self):
        for ident in (
            "",
            None,
            "ollama:",
            "ollama:a b",
            "ollama:x;y",
            "ollama:../../etc",
            "kill:1234",
            "chrome",
            "comfyui2",
        ):
            with self.assertRaises(ValueError, msg=repr(ident)):
                rc.unload(ident)
        self.assertEqual(APPELS, [])

    def test_tool_not_answering_gives_clear_error(self):
        ancien = _m.OLLAMA
        _m.OLLAMA = "http://127.0.0.1:9"
        try:
            with self.assertRaises(ValueError) as e:
                rc.unload("ollama:qwen3:8b")
            self.assertIn("qwen3:8b", str(e.exception))
        finally:
            _m.OLLAMA = ancien


class Programmes(unittest.TestCase):
    def test_tasklist_french_and_english(self):
        fr = '"chrome.exe","1234","Console","1","412 356 Ko"\n"ollama.exe","77","Console","1","85 000 Ko"\nligne illisible\n'
        en = '"Code.exe","9","Console","1","1,024,000 K"\n'
        self.assertEqual(rc.parse_tasklist(fr), [("chrome", 412356 * 1024), ("ollama", 85000 * 1024)])
        self.assertEqual(rc.parse_tasklist(en), [("Code", 1024000 * 1024)])

    def test_ps_and_proc(self):
        self.assertEqual(
            rc.parse_ps("  2048 /usr/bin/python3\n  100 ollama\nbof\n"),
            [("python3", 2048 * 1024), ("ollama", 100 * 1024)],
        )
        proc = Path(tempfile.mkdtemp(dir=_TEMP))
        for pid, nom, rss in ((12, "llama-server", 4096), (13, "bash", 100)):
            (proc / str(pid)).mkdir()
            (proc / str(pid) / "status").write_text("Name:\t%s\nVmRSS:\t %d kB\n" % (nom, rss), encoding="utf-8")
        (proc / "self").mkdir()
        self.assertEqual(sorted(rc.read_proc(str(proc))), [("bash", 100 * 1024), ("llama-server", 4096 * 1024)])

    def test_grouping_and_marking_of_ai_tools(self):
        g = rc.group([("llama-server", 5000), ("python", 100), ("python", 200), ("firefox", 9000)], count=3)
        self.assertEqual([x["nom"] for x in g], ["firefox", "llama-server", "python"])
        self.assertEqual([x["ia"] for x in g], [False, True, True])
        self.assertEqual(g[2]["nombre"], 2)

    def test_this_process_memory_is_read(self):
        self.assertGreater(rc.memory_process(os.getpid()) or 0, 1_000_000)
        self.assertIsNone(rc.memory_process(2**30))


class Page(Base):
    def test_routes_answer(self):
        from lutin import api_v1

        routes = {(r["method"], r["path"]) for r in api_v1.table()}
        self.assertTrue(
            {("GET", "/api/v1/models/loaded"), ("POST", "/api/v1/health/unload"), ("GET", "/api/v1/health")} <= routes,
            "what is loaded, and unloading it",
        )


GO = 1024**3
FULL_CARD = {"nom": "RTX 4070", "total": 12 * GO, "utilise": 11.8 * GO, "libre": 0.2 * GO}


class Overflow(unittest.TestCase):
    """The NVIDIA driver of Windows moves to the memory what overflows the card, without a word (3.0, E.9)."""

    def test_what_the_engine_put_in_memory_itself_is_not_an_overflow(self):
        self.assertEqual(rc.overflow(14 * GO, 13.5 * GO, FULL_CARD), 0, "experts kept in memory")
        self.assertEqual(rc.overflow(5 * GO, 1 * GO, FULL_CARD), 4 * GO)

    def test_nothing_is_said_without_the_figures(self):
        self.assertEqual(rc.overflow(None, 0, FULL_CARD), 0)
        self.assertEqual(rc.overflow(5 * GO, None, FULL_CARD), 0)
        self.assertEqual(rc.overflow(5 * GO, 0, None), 0)
        self.assertEqual(rc.overflow(5 * GO, 0, dict(FULL_CARD, libre=4 * GO)), 0, "the card has room")

    def test_the_entry_of_the_engine_says_what_to_do_for_its_very_program(self):
        shared = {"pid": 5, "nom": "llama-server", "exe": r"C:\\bin\\llama-server.exe", "shared": 5 * GO}
        cards = [
            {"genre": "ollama", "ram": 0},
            {"genre": "llamacpp", "pids": [5], "garde_en_ram": 1 * GO, "ram": 1 * GO},
        ]
        with mock.patch.object(rc, "snapshot_process", lambda **kw: [shared]), mock.patch.object(rc.os, "name", "nt"):
            rc._watch_overflow(cards, FULL_CARD)
        self.assertNotIn("debordement", cards[0])
        self.assertIn("llama-server.exe", cards[1]["debordement"])
        self.assertIn("4.0", cards[1]["debordement"])

    def test_the_shared_memory_is_read_in_the_answer_of_windows(self):
        read = rc.parse_snapshot('[{"pid": 5, "nom": "a.exe", "vram": 7, "shared": 9}, {"pid": 6, "nom": "b.exe"}]')
        self.assertEqual([one["shared"] for one in read], [9, None])


if __name__ == "__main__":
    unittest.main()


class TestOuEstLeModele(unittest.TestCase):
    """Graphics card or RAM? The llama-server log and nvidia-smi say so."""

    def test_llamacpp_log_on_card(self):
        j = "load_tensors: offloaded 33/33 layers to GPU\nload_tensors:        CUDA0 model buffer size =  4403.49 MiB\nload_tensors:   CPU_Mapped model buffer size =   281.81 MiB\n"
        r = rc.parse_log_llamacpp(j)
        self.assertEqual((r["couches_gpu"], r["couches"]), (33, 33))
        self.assertEqual(r["gpu"], int(4403.49 * 1024**2))
        self.assertEqual(r["cpu"], int(281.81 * 1024**2))

    def test_llamacpp_log_on_processor(self):
        r = rc.parse_log_llamacpp(
            "load_tensors: offloaded 0/33 layers to GPU\nload_tensors:   CPU_Mapped model buffer size =  4685.30 MiB\n"
        )
        self.assertEqual(r["couches_gpu"], 0)
        self.assertEqual(r["gpu"], 0)

    def test_empty_log(self):
        self.assertIsNone(rc.parse_log_llamacpp("rien d'utile"))

    def test_video_memory_per_process_under_windows_via_counters(self):
        class Sortie:
            returncode, stdout = 0, b"19327352832"

        calls = []
        with mock.patch.object(rc.os, "name", "nt"):
            octets = rc.vram_windows_process(4242, launcher=lambda cmd, **kw: calls.append(cmd) or Sortie())
        self.assertEqual(octets, 19327352832)
        self.assertIn("pid_4242_", calls[0][-1])
        self.assertIn("Dedicated Usage", calls[0][-1])

    def test_missing_counter_or_not_windows_is_unknown_not_zero(self):
        class Echec:
            returncode, stdout = 1, b""

        with mock.patch.object(rc.os, "name", "nt"):
            self.assertIsNone(rc.vram_windows_process(1, launcher=lambda cmd, **kw: Echec()))
        with mock.patch.object(rc.os, "name", "posix"):
            self.assertIsNone(rc.vram_windows_process(1, launcher=lambda cmd, **kw: self.fail("ne doit rien lancer")))

    def test_nvidia_smi_per_process(self):
        r = rc.parse_gpu_process("1234, C:\\llama\\llama-server.exe, 4500\n99, python.exe, [N/A]\n")
        self.assertEqual(r[1234], ("llama-server.exe", 4500 * 1024**2))
        self.assertEqual(r[99], ("python.exe", None))
