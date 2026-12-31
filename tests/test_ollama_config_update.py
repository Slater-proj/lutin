import copy
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401
from lutin import model_catalog, config, updates, ollama_client
from lutin.hardware import Gpu, Profile
from lutin.ollama_client import OllamaError, Ollama

CAT = model_catalog.load()


class Paths(unittest.TestCase):
    def test_windows(self):
        d = config.folders(
            {"APPDATA": r"C:\U\AppData\Roaming", "LOCALAPPDATA": r"C:\U\AppData\Local", "USERPROFILE": r"C:\U"},
            "windows",
        )
        self.assertEqual(d["config"], Path(r"C:\U\AppData\Roaming") / "Lutin")
        self.assertEqual(d["cache"], Path(r"C:\U\AppData\Local") / "Lutin" / "cache")
        self.assertEqual(d["memoire"].parent, d["config"], "mémoire et données avec la configuration, le cache à part")

    def test_linux_respects_xdg(self):
        d = config.folders(
            {"HOME": "/home/a", "XDG_DATA_HOME": "/d", "XDG_CONFIG_HOME": "/c", "XDG_CACHE_HOME": "/k"}, "linux"
        )
        self.assertEqual(
            (d["config"], d["donnees"], d["cache"]), (Path("/c/lutin"), Path("/d/lutin"), Path("/k/lutin"))
        )
        d = config.folders({"HOME": "/home/a"}, "linux")
        self.assertEqual(d["donnees"], Path("/home/a/.local/share/lutin"))

    def test_macos(self):
        d = config.folders({"HOME": "/Users/a"}, "macos")
        self.assertIn("Application Support", str(d["donnees"]))

    def test_portable_mode(self):
        d = config.folders({"LUTIN_HOME": "/portable"}, "windows")
        self.assertTrue(all(str(v).replace("\\", "/").startswith("/portable") for v in d.values()))

    def test_the_data_folder_set_by_its_variable_wins_as_in_app_context(self):
        """Before, LUTIN_DONNEES moved the conversations (app_context) but not uv, Node.js, ExLlamaV3, Colibri nor the backup (config.folders): a test that set it
        still read the real %APPDATA%\\Lutin\\donnees\\outils."""
        from lutin import app_context

        env = {
            "APPDATA": r"C:\U\AppData\Roaming",
            "LOCALAPPDATA": r"C:\U\AppData\Local",
            "USERPROFILE": r"C:\U",
            "LUTIN_DONNEES": r"D:\L\donnees",
        }
        d = config.folders(env, "windows")
        settings = app_context.Settings.from_env(env)
        self.assertEqual((d["donnees"], d["memoire"]), (settings.data, settings.memory))
        self.assertEqual(
            d["config"], Path(r"C:\U\AppData\Roaming") / "Lutin", "the configuration does not move with the data"
        )
        self.assertEqual(config.folders(dict(env, LUTIN_MEMOIRE=r"E:\M"), "windows")["memoire"], Path(r"E:\M"))
        self.assertEqual(
            config.folders({"HOME": "/h", "LUTIN_DATA": "/x/donnees"}, "linux")["donnees"],
            Path("/x/donnees"),
            "the English name too",
        )
        portable = config.folders({"LUTIN_HOME": "/p", "LUTIN_DONNEES": "/inherited/donnees"}, "linux")
        self.assertEqual(
            (portable["donnees"], portable["memoire"]),
            (Path("/p/donnees"), Path("/p/memoire")),
            "LUTIN_HOME given on purpose wins over a LUTIN_DONNEES a program inherited (the demo server of tools/captures.py, `lutin export`)",
        )


class Configuration(unittest.TestCase):
    def test_missing_damaged_or_unexpected_file_gives_the_default_values(self):
        with tempfile.TemporaryDirectory() as t:
            d = config.folders({"LUTIN_HOME": t})
            self.assertEqual(config.load(d), config.DEFAULTS)
            d["config"].mkdir(parents=True)
            for contenu in ("{pas du json", "[1,2]", "null", '"texte"'):
                (d["config"] / "config.json").write_text(contenu, encoding="utf-8")
                self.assertEqual(config.load(d), config.DEFAULTS, contenu)

    def test_round_trip_and_copy_of_the_previous_version(self):
        with tempfile.TemporaryDirectory() as t:
            d = config.folders({"LUTIN_HOME": t})
            cfg = config.load(d)
            cfg["securite"]["niveau"] = "reseau"
            config.save(d, cfg)
            cfg["installe"] = True
            config.save(d, cfg)
            self.assertEqual(config.load(d)["securite"]["niveau"], "reseau")
            self.assertFalse(
                json.loads((d["config"] / "config.json.bak").read_text(encoding="utf-8"))["installe"],
                "la version précédente est gardée",
            )

    def test_a_file_held_for_a_moment_or_two_writes_at_once_do_not_fail(self):
        """Windows CI: "Access is denied" when replacing config.json that an antivirus (or another thread) held open at that moment. The
        replacement is retried; two writes at once no longer trample each other (same temporary file, .bak copy during the replacement)."""
        from unittest import mock

        with tempfile.TemporaryDirectory() as t:
            d = config.folders({"LUTIN_HOME": t})
            cfg = config.load(d)
            real, refus = config.os.replace, []

            def held(src, dst):
                if len(refus) < 2:
                    refus.append(dst)
                    raise PermissionError(13, "Access is denied")
                return real(src, dst)

            with mock.patch.object(config.os, "replace", held):
                config.save(d, cfg)
            self.assertEqual(len(refus), 2, "refusé deux fois, réussi au troisième essai")
            self.assertEqual(config.load(d)["schema"], cfg["schema"])
            errors = []

            def record(n):
                try:
                    for i in range(20):
                        config.save(d, dict(cfg, installe=bool((n + i) % 2)))
                except OSError as e:
                    errors.append(e)

            fils = [threading.Thread(target=record, args=(n,)) for n in range(4)]
            for f in fils:
                f.start()
            for f in fils:
                f.join()
            self.assertEqual(errors, [])
            self.assertEqual(
                sorted(p.name for p in d["config"].iterdir()),
                ["config.json", "config.json.bak"],
                "aucun fichier temporaire ne reste",
            )
            with (
                mock.patch.object(config.os, "replace", side_effect=PermissionError(13, "Access is denied")),
                mock.patch.object(config.time, "sleep"),
                self.assertRaises(
                    PermissionError, msg="un fichier tenu pour de bon finit par faire échouer, sans boucler"
                ),
            ):
                config.save(d, cfg)
            self.assertEqual(sorted(p.name for p in d["config"].iterdir()), ["config.json", "config.json.bak"])

    def test_migration_keeps_the_known_ignores_the_unknown_completes_the_missing(self):
        old = {"securite": {"niveau": "reseau"}, "inconnu": 1, "installe": True}
        n = config.migrate_config(old)
        self.assertEqual(
            (n["schema"], n["securite"]["niveau"], n["securite"]["port"], n["installe"]),
            (config.SCHEMA, "reseau", 8777, True),
        )
        self.assertNotIn("inconnu", n)
        self.assertNotIn("schema", old, "l'entrée n'est pas modifiée")

    def test_prepare_sets_the_memory_without_overwriting(self):
        with tempfile.TemporaryDirectory() as t:
            d = config.folders({"LUTIN_HOME": t})
            config.prepare(d)
            self.assertTrue((d["memoire"] / "CONTEXTE.md").is_file() and (d["memoire"] / "MEMOIRE.md").is_file())
            (d["memoire"] / "CONTEXTE.md").write_text("à moi", encoding="utf-8")
            config.prepare(d)
            self.assertEqual((d["memoire"] / "CONTEXTE.md").read_text(encoding="utf-8"), "à moi")


# ---------------------------------------------------------------- faux Ollama
INSTALLED = {"qwen3:8b": "aaa111"}
PULLS = []


class FakeServer(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, o):
        d = json.dumps(o).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def do_GET(self):
        if self.path == "/api/version":
            return self._json(200, {"version": "0.12.0"})
        if self.path == "/api/tags":
            return self._json(
                200, {"models": [{"name": n, "digest": d, "size": 5_000_000_000} for n, d in INSTALLED.items()]}
            )
        self._json(404, {})
        return None

    def do_POST(self):
        corps = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            return self._json(200, {"capabilities": ["completion", "tools"]} if corps["model"] != "ancien" else {})
        if self.path == "/api/pull":
            PULLS.append(corps["model"])
            self.send_response(200)
            self.end_headers()
            for e in (
                {"status": "pulling", "completed": 10, "total": 100},
                {"status": "pulling", "completed": 100, "total": 100},
            ) + (({"error": "boom"},) if corps["model"] == "casse" else ({"status": "success"},)):
                self.wfile.write((json.dumps(e) + "\n").encode())
                self.wfile.flush()
            return None
        self._json(404, {})
        return None


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
OLLAMA = Ollama("http://127.0.0.1:%d" % SERVER.server_address[1])


class ClientOllama(unittest.TestCase):
    def test_state(self):
        self.assertTrue(OLLAMA.is_active())
        self.assertEqual(OLLAMA.version(), "0.12.0")
        self.assertEqual(OLLAMA.installed()["qwen3:8b"]["digest"], "aaa111")
        self.assertFalse(Ollama("http://127.0.0.1:9").is_active())
        with self.assertRaises(OllamaError):
            Ollama("http://127.0.0.1:9").installed()

    def test_an_http_error_from_ollama_is_not_a_stopped_ollama(self):
        import http.server
        import threading

        class Repond404(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(
                    int(self.headers.get("Content-Length") or 0)
                )  # read the request BEFORE answering: under Windows, closing with unread data resets the connection and the client no longer sees the answer
                corps = b'{"error":"model absent not found"}'
                self.send_response(404)
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Repond404)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with self.assertRaises(OllamaError) as cm:
                Ollama("http://127.0.0.1:%d" % srv.server_port).json("/api/chat", {"model": "absent", "messages": []})
            self.assertIn("n'est pas installé", str(cm.exception))
            self.assertNotIn("ne répond pas", str(cm.exception))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_ollama_started_by_lutin_is_not_detached_from_any_console_under_windows(self):
        """Without any console at all (DETACHED_PROCESS), each model engine that Ollama starts opens its own flashing black window: a HIDDEN console is needed (CREATE_NO_WINDOW)."""
        from lutin import ollama_client

        calls = []
        ollama_client.start_server("ollama.exe", {}, "windows", launcher=lambda cmd, **kw: calls.append(kw))
        drapeaux = calls[0]["creationflags"]
        self.assertTrue(drapeaux & 0x08000000, "console cachée")
        self.assertFalse(drapeaux & 0x00000008, "pas de DETACHED_PROCESS")
        calls.clear()
        ollama_client.start_server("ollama", {}, "linux", launcher=lambda cmd, **kw: calls.append(kw))
        self.assertTrue(calls[0]["start_new_session"])

    def test_capabilities(self):
        self.assertEqual(OLLAMA.model_capabilities("qwen3:8b"), ["completion", "tools"])
        self.assertIsNone(OLLAMA.model_capabilities("ancien"), "ancienne version d'Ollama : on ne sait pas")
        self.assertIsNone(Ollama("http://127.0.0.1:9").model_capabilities("x"))

    def test_download_with_progress_and_error(self):
        vu = []
        OLLAMA.download("qwen3:4b", lambda t, f, tot: vu.append((t, f, tot)))
        self.assertEqual(vu[0], ("pulling", 10, 100))
        self.assertEqual(vu[-1][0], "success")
        with self.assertRaises(OllamaError):
            OLLAMA.download("casse")

    def test_variables_per_machine(self):
        gros = Profile(ram_go=32, gpus=[Gpu("x", "nvidia", 24)])
        v = ollama_client.variables_server(gros, "D:\\modeles")
        self.assertEqual(
            (v["OLLAMA_FLASH_ATTENTION"], v["OLLAMA_KV_CACHE_TYPE"], v["OLLAMA_MODELS"]), ("1", "q8_0", "D:\\modeles")
        )
        without = ollama_client.variables_server(Profile(ram_go=8))
        self.assertNotIn("OLLAMA_FLASH_ATTENTION", without)
        self.assertNotIn("OLLAMA_MODELS", without)

    def test_find_executable(self):
        self.assertEqual(
            ollama_client.find_executable("linux", {}, quelle=lambda n: "/usr/bin/ollama"), "/usr/bin/ollama"
        )
        with tempfile.TemporaryDirectory() as t:
            exe = Path(t) / "Programs" / "Ollama" / "ollama.exe"
            exe.parent.mkdir(parents=True)
            exe.write_text("x")
            self.assertEqual(
                ollama_client.find_executable("windows", {"LOCALAPPDATA": t}, quelle=lambda n: None), str(exe)
            )
        self.assertEqual(
            ollama_client.find_executable("windows", {"LOCALAPPDATA": "/nulle/part"}, quelle=lambda n: None), ""
        )


class Response:
    def __init__(self, body, statut=200):
        self.corps, self.status, self.headers, self.pos = body, statut, {"Content-Length": str(len(body))}, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        bloc = self.corps[self.pos :] if n < 0 else self.corps[self.pos : self.pos + n]
        self.pos += len(bloc)
        return bloc


class OllamaInstall(unittest.TestCase):
    def test_refuses_http_and_files_too_small(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(OllamaError):
                ollama_client.download_file("http://exemple.org/x.exe", Path(t) / "x.exe")
            with self.assertRaises(OllamaError):
                ollama_client.download_file(
                    "https://exemple.org/x.exe", Path(t) / "x.exe", opener=lambda r, timeout: Response(b"petit")
                )
            self.assertFalse((Path(t) / "x.exe").exists())

    def test_download_and_resume(self):
        with tempfile.TemporaryDirectory() as t:
            destination = Path(t) / "x.exe"
            vu = []
            ollama_client.download_file(
                "https://exemple.org/x.exe",
                destination,
                lambda *a: vu.append(a),
                lambda r, timeout: Response(b"a" * 100),
                taille_min=10,
            )
            self.assertEqual(destination.read_bytes(), b"a" * 100)
            self.assertEqual(vu[-1], ("téléchargement", 100, 100))
            destination2 = Path(t) / "y.exe"
            (Path(t) / "y.exe.part").write_bytes(b"a" * 40)
            requetes = []

            def opener(req, timeout):
                requetes.append(req.headers.get("Range"))
                return Response(b"b" * 60, 206)

            ollama_client.download_file("https://exemple.org/y.exe", destination2, opener=opener, taille_min=10)
            self.assertEqual(requetes, ["bytes=40-"])
            self.assertEqual(destination2.read_bytes(), b"a" * 40 + b"b" * 60)

    def test_a_cut_is_resumed_by_itself_then_given_up_after_three_attempts(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as t:
            destination = Path(t) / "z.exe"
            essais = []

            def cut_then_works(req, timeout):
                essais.append(req.headers.get("Range"))
                if len(essais) < 3:
                    raise OSError("coupure")
                return Response(b"c" * 60, 200)

            with mock.patch.object(ollama_client.time, "sleep") as dormir:
                ollama_client.download_file(
                    "https://exemple.org/z.exe", destination, opener=cut_then_works, taille_min=10
                )
            self.assertEqual(len(essais), 3)
            self.assertEqual([c.args[0] for c in dormir.call_args_list], [3, 8])
            self.assertEqual(destination.read_bytes(), b"c" * 60)
            with mock.patch.object(ollama_client.time, "sleep"), self.assertRaises(ollama_client.OllamaError):
                ollama_client.download_file(
                    "https://exemple.org/w.exe",
                    Path(t) / "w.exe",
                    opener=lambda req, timeout: (_ for _ in ()).throw(OSError("hors ligne")),
                    taille_min=10,
                )

    def test_signature(self):
        ok, _ = ollama_client.check_signature_windows("x.exe", lambda cmd, timeout=0: "Valid|CN=Ollama Inc, O=Ollama")
        self.assertTrue(ok)
        for output in ("Valid|CN=Pirate", "NotSigned|", "HashMismatch|CN=Ollama", ""):
            self.assertFalse(
                ollama_client.check_signature_windows("x.exe", lambda cmd, timeout=0, s=output: s)[0], output
            )

    def test_windows_install_cancelled_if_the_signature_is_wrong(self):
        with tempfile.TemporaryDirectory() as t:
            lance = []
            with self.assertRaises(OllamaError):
                ollama_client.install_windows(
                    t,
                    opener=lambda r, timeout: Response(b"x" * 100),
                    lanceur_sortie=lambda c, d=0: "NotSigned|",
                    executor=lambda *a, **k: lance.append(a),
                    taille_min=10,
                )
            self.assertEqual(lance, [], "l'installateur n'est jamais exécuté")
            self.assertFalse((Path(t) / "OllamaSetup.exe").exists(), "et il est supprimé")


# ---------------------------------------------------------------- updates
def fake_http(routes):
    calls = []

    def http(url, headers=None, timeout=10):
        calls.append((url, headers))
        for start, rep in routes.items():
            if url.startswith(start):
                if isinstance(rep, Exception):
                    raise rep
                return rep
        return 404, {}, b""

    http.appels = calls
    return http


class Updates(unittest.TestCase):
    def test_split(self):
        self.assertEqual(updates.split_model_name("qwen3:8b"), ("library", "qwen3", "8b"))
        self.assertEqual(
            updates.split_model_name("huihui_ai/Qwen3.8-abliterated:27b"), ("huihui_ai", "Qwen3.8-abliterated", "27b")
        )
        self.assertEqual(updates.split_model_name("llama3"), ("library", "llama3", "latest"))

    def test_registry_digest(self):
        h = fake_http({updates.REGISTRY: (200, {"docker-content-digest": "sha256:abc"}, b"{}")})
        self.assertEqual(updates.registry_digest("qwen3:8b", h), "abc")
        self.assertIn("/library/qwen3/manifests/8b", h.appels[0][0])
        self.assertIsNone(updates.registry_digest("x", fake_http({})))
        self.assertIsNone(updates.registry_digest("x", fake_http({updates.REGISTRY: OSError("hors ligne")})))

    def test_detects_an_update(self):
        h = fake_http({updates.REGISTRY: (200, {"docker-content-digest": "sha256:nouveau"}, b"")})
        p = updates.available_updates({"qwen3:8b": {"digest": "ancien"}}, h)
        self.assertEqual([x["type"] for x in p], ["maj"])
        h = fake_http({updates.REGISTRY: (200, {"docker-content-digest": "sha256:ancien"}, b"")})
        self.assertEqual(
            updates.available_updates({"qwen3:8b": {"digest": "ancien"}}, h), [], "même empreinte : rien à proposer"
        )

    def test_novelty_when_a_better_rated_model_fits(self):
        machine = Profile(ram_go=32, ram_libre_go=20, gpus=[Gpu("x", "nvidia", 24)])
        p = updates.news(machine, CAT, {"code": "qwen2.5-coder:7b"}, {"qwen2.5-coder:7b": {}})
        self.assertEqual(len(p), 1)
        self.assertEqual((p[0]["role"], p[0]["ancien"]), ("code", "qwen2.5-coder:7b"))
        self.assertGreater(CAT and next(m for m in CAT["modeles"] if m["id"] == p[0]["modele"])["notes"]["code"], 7)

    def test_no_offer_if_already_at_the_best_ignored_or_useless(self):
        machine = Profile(ram_go=32, ram_libre_go=20, gpus=[Gpu("x", "nvidia", 24)])
        best = __import__("lutin.model_selection", fromlist=["x"]).choose(machine, CAT)["code"].id
        self.assertEqual(updates.news(machine, CAT, {"code": best}, {best: {}}), [])
        already = updates.news(machine, CAT, {"code": "qwen2.5-coder:7b"}, {"qwen2.5-coder:7b": {}})[0]["cle"]
        self.assertEqual(
            updates.news(machine, CAT, {"code": "qwen2.5-coder:7b"}, {"qwen2.5-coder:7b": {}}, ignores=[already]), []
        )
        self.assertEqual(
            updates.news(machine, CAT, {"code": "qwen2.5-coder:7b"}, {}),
            [],
            "le modèle n'est plus installé : on ne propose pas de le remplacer",
        )

    def test_old_model_replaced_and_already_installed_is_offered_for_deletion(self):
        cat = copy.deepcopy(CAT)
        cat["modeles"][0]["remplace_par"] = cat["modeles"][1]["id"]
        vieux, neuf = cat["modeles"][0]["id"], cat["modeles"][1]["id"]
        p = updates.obsolete(cat, {vieux: {}, neuf: {}})
        self.assertEqual([(x["type"], x["modele"], x["remplace_par"]) for x in p], [("obsolete", vieux, neuf)])
        self.assertEqual(
            updates.obsolete(cat, {vieux: {}}),
            [],
            "le remplaçant n'est pas installé : on ne propose pas de retirer le seul modèle",
        )
        self.assertEqual(
            updates.obsolete(cat, {vieux: {}, neuf: {}}, ignores=[p[0]["cle"]]), [], "« le garder » est respecté"
        )

    def test_model_that_no_longer_fits_is_flagged(self):
        petite = Profile(ram_go=16, ram_libre_go=8, gpus=[Gpu("x", "nvidia", 8)])
        p = updates.news(petite, CAT, {"polyvalent": "llama3.3:70b"}, {"llama3.3:70b": {}})
        self.assertTrue(p and "ne tient plus" in p[0]["raison"])

    def test_catalogue_download(self):
        with tempfile.TemporaryDirectory() as t:
            new = copy.deepcopy(CAT)
            new["version"] += 1
            corps = json.dumps(new).encode()
            h = fake_http({"https://ex.org/c.json": (200, {"etag": "v2"}, corps)})
            self.assertEqual(updates.download_catalogue("https://ex.org/c.json", t, h), "maj")
            self.assertEqual(model_catalog.load(Path(t) / "catalogue.json")["version"], CAT["version"] + 1)
            h2 = fake_http({"https://ex.org/c.json": (304, {}, b"")})
            self.assertEqual(updates.download_catalogue("https://ex.org/c.json", t, h2), "inchange")
            self.assertEqual(h2.appels[0][1].get("If-None-Match"), "v2")
            self.assertEqual(updates.download_catalogue("", t, h), "absent")

    def test_invalid_catalogue_or_no_network_never_applied(self):
        with tempfile.TemporaryDirectory() as t:
            for rep in (
                (200, {}, b"{pas du json"),
                (200, {}, b'{"version":1,"modeles":[{}]}'),
                (500, {}, b""),
                (200, {}, b"x" * (updates.MAX_SIZE + 1)),
                OSError("hors ligne"),
            ):
                self.assertEqual(
                    updates.download_catalogue("https://ex.org/c.json", t, fake_http({"https://ex.org/c.json": rep})),
                    "echec",
                )
            self.assertFalse((Path(t) / "catalogue.json").exists())

    def test_full_check_limited_to_once_a_day_and_safe_offline(self):
        with tempfile.TemporaryDirectory() as t:
            d = {"cache": Path(t)}
            machine = Profile(ram_go=32, ram_libre_go=20, gpus=[Gpu("x", "nvidia", 24)])
            cfg = {"modeles": {"choisis": {"code": "qwen2.5-coder:7b"}, "ignores": []}, "catalogue_url": ""}
            INSTALLED.clear()
            INSTALLED.update({"qwen2.5-coder:7b": "d1"})
            offline = fake_http({"https://": OSError("hors ligne")})
            r = updates.check(machine, cfg, d, OLLAMA, offline, now=lambda: 1000.0)
            self.assertEqual(
                [p["type"] for p in r["propositions"]], ["nouveau"], "le catalogue livré suffit même sans réseau"
            )
            calls = len(offline.appels)
            updates.check(machine, cfg, d, OLLAMA, offline, now=lambda: 2000.0)
            self.assertEqual(len(offline.appels), calls, "pas de nouvelle vérification avant 24 h")
            updates.check(machine, cfg, d, OLLAMA, offline, now=lambda: 1000.0 + updates.INTERVAL_S + 1)
            self.assertGreater(len(offline.appels), calls)
            self.assertEqual(len(updates.read_proposals(d)["propositions"]), 1)
            INSTALLED.clear()
            INSTALLED.update({"qwen3:8b": "aaa111"})

    def test_stopped_ollama_raises_no_exception(self):
        with tempfile.TemporaryDirectory() as t:
            r = updates.check(
                Profile(ram_go=8),
                {"modeles": {}},
                {"cache": Path(t)},
                Ollama("http://127.0.0.1:9"),
                fake_http({}),
                force=True,
            )
            self.assertEqual(r["propositions"], [])
            self.assertTrue(r["erreurs"])


class GithubReleases(unittest.TestCase):
    CORPS = json.dumps(
        {
            "tag_name": "v1.4.2",
            "assets": [
                {"name": "lutin-1.4.2.tar.gz", "browser_download_url": "https://x/lutin-1.4.2.tar.gz"},
                {
                    "name": "lutin-1.4.2-py3-none-any.whl",
                    "browser_download_url": "https://x/lutin-1.4.2-py3-none-any.whl",
                },
            ],
        }
    ).encode()

    def test_latest_release(self):
        h = fake_http({"https://api.github.com/repos/Slater-proj/lutin/releases/latest": (200, {}, self.CORPS)})
        self.assertEqual(
            updates.latest_release("Slater-proj/lutin", h), ("1.4.2", "https://x/lutin-1.4.2-py3-none-any.whl")
        )
        self.assertIn("application/vnd.github+json", h.appels[0][1]["Accept"])

    def test_no_release_no_network_or_broken_answer(self):
        for rep in (
            (404, {}, b""),
            (200, {}, b"{pas du json"),
            (200, {}, b'{"tag_name": "v1"}'),
            OSError("hors ligne"),
        ):
            r = updates.latest_release("a/b", fake_http({"https://api.github.com": rep}))
            self.assertTrue(r == (None, None) or r[1] is None, rep)

    def test_version_comparison(self):
        self.assertEqual(updates.numbers("1.2.3rc4+x"), (1, 2, 3))
        self.assertEqual(updates.numbers("n'importe quoi"), ())
        self.assertTrue(updates.newer("0.10.0", "0.9.9"), "comparaison numérique, pas alphabétique")
        self.assertTrue(updates.newer("1.0.0", "0.0.0+source"))
        self.assertTrue(updates.newer("1.0.0", "illisible"))
        self.assertFalse(updates.newer("1.2.3", "1.2.3"))
        self.assertFalse(updates.newer("1.2.2", "1.2.3"), "jamais de retour en arrière")
        self.assertFalse(updates.newer("", "1.0.0"))
        self.assertFalse(updates.newer(None, "1.0.0"))
        for candidate in ("3.0.0rc2", "3.0.0a1", "3.0.0b1"):
            self.assertTrue(updates.newer("3.0.0", candidate), "who tries a pre-release is offered its release")
            self.assertFalse(updates.newer(candidate, "3.0.0"), "never back to a pre-release")
            self.assertFalse(updates.newer("2.9.9", candidate))
        self.assertFalse(updates.newer("3.0.0rc3", "3.0.0rc2"), "only a release is offered")
        for build in ("3.0.0+source", "3.0.0rc4+branch", "3.0.0.dev4+branch"):
            self.assertFalse(updates.newer("3.0.0", build), "the build of a branch is not late")


class Scope(unittest.TestCase):
    """The "look for updates" / "look for new models" buttons: each recomputes only its half and keeps the other."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.d = {"cache": Path(self.t.name)}
        self.machine = Profile(ram_go=32, ram_libre_go=20, gpus=[Gpu("x", "nvidia", 24)])
        self.cfg = {"modeles": {"choisis": {"code": "qwen2.5-coder:7b"}, "ignores": []}, "catalogue_url": ""}
        INSTALLED.clear()
        INSTALLED.update({"qwen2.5-coder:7b": "ancien"})
        self.http = fake_http({updates.REGISTRY: (200, {"docker-content-digest": "sha256:nouveau"}, b"")})

    def tearDown(self):
        INSTALLED.clear()
        INSTALLED.update({"qwen3:8b": "aaa111"})
        self.t.cleanup()

    def test_each_scope_keeps_the_other_half(self):
        everything = updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True)
        self.assertEqual(sorted(p["type"] for p in everything["propositions"]), ["maj", "nouveau"])
        INSTALLED["qwen2.5-coder:7b"] = "nouveau"  # the model has just been updated
        seulement_maj = updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True, portee="maj")
        self.assertEqual(
            [p["type"] for p in seulement_maj["propositions"]],
            ["nouveau"],
            "plus de mise à jour, mais la proposition de nouveau modèle est conservée",
        )
        self.assertEqual(seulement_maj["portee"], "maj")
        only_new = updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True, portee="nouveaux")
        self.assertEqual([p["type"] for p in only_new["propositions"]], ["nouveau"])

    def test_update_scope_does_not_touch_the_online_catalogue(self):
        self.cfg["catalogue_url"] = "https://ex.org/c.json"
        updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True, portee="maj")
        self.assertFalse([u for u, _ in self.http.appels if "ex.org" in u])
        r = updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True, portee="nouveaux")
        self.assertTrue([u for u, _ in self.http.appels if "ex.org" in u])
        self.assertEqual(r["catalogue"], "echec", "adresse injoignable ici : signalé, copie locale utilisée")

    def test_missing_catalogue_is_reported(self):
        self.assertEqual(
            updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True, portee="nouveaux")[
                "catalogue"
            ],
            "absent",
        )

    def test_a_manual_check_does_not_move_the_daily_check(self):
        updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True, portee="maj")
        self.assertFalse((self.d["cache"] / "derniere-verification.json").exists())
        updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True)
        self.assertTrue((self.d["cache"] / "derniere-verification.json").exists())

    def test_unknown_scope(self):
        with self.assertRaises(ValueError):
            updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True, portee="n'importe quoi")

    def test_an_outage_keeps_the_old_offers(self):
        updates.check(self.machine, self.cfg, self.d, OLLAMA, self.http, force=True)
        r = updates.check(self.machine, self.cfg, self.d, Ollama("http://127.0.0.1:9"), self.http, force=True)
        self.assertTrue(r["erreurs"])
        self.assertEqual(len(r["propositions"]), 2, "le réseau ou Ollama tombe : on n'efface pas ce qu'on savait")


if __name__ == "__main__":
    unittest.main()
