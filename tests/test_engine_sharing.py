"""The engine of a lent machine is shared between its user and the other machines: no imaginary failure when it is busy, long wait accepted, visible load; one Lutin per port; the old startup task is removed; a llama-server is recognised by its command line."""

import os
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-partage-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (imported first: otherwise import cycle)
from lutin import power, machines  # noqa: E402
from lutin import loaded_resources as rc  # noqa: E402
import quiet_node  # noqa: E402  (what a node reads of this computer, replaced)


class Local:
    id, name = "ollama", "Ollama"

    def __init__(self, installes):
        self.installes, self.appels = installes, 0

    def models(self):
        return {"actif": True, "installes": self.installes}

    def chat(self, body, timeout=60):
        self.appels += 1
        return {"message": {"role": "assistant", "content": "réponse locale"}, "done": True}


def operationnelle(modeles):
    return lambda m, model="", *a, **kw: {"etat": "operationnel", "detail": "", "modeles": modeles}


def erreur_http(code):
    return urllib.error.HTTPError("http://x", code, "occupée", {}, None)


class PartageDuMoteur(unittest.TestCase):
    def setUp(self):
        quiet_node.quiet(self)
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-partage-t-"))
        machines.state.FOLDER = self.tmp
        machines.REGISTRY.update(t=0.0)
        machines.PROBES.clear()
        machines.REMOTES.update(t=0.0, v=[], en_cours=False)
        self.addCleanup(setattr, machines, "DOSSIER", None)
        self.m = {
            "id": "b" * 32,
            "nom": "Gros PC",
            "adresse": "http://192.168.1.20:8777",
            "jeton": "t",
            "mac": "",
            "ajoutee": "x",
        }
        machines._write_registry([self.m])

    def test_busy_machine_429_is_not_a_failure_local_answers(self):
        r = machines.Routing(Local(["petit:8b"]), self.m)
        with (
            mock.patch.object(machines.probing, "probe", operationnelle(["petit:8b"])),
            mock.patch.object(machines.client, "request", side_effect=erreur_http(429)),
        ):
            rep = r.chat({"model": "petit:8b", "messages": []})
        self.assertEqual(rep["message"]["content"], "réponse locale")
        self.assertEqual(
            [k for k, v in machines.PROBES.items() if v[1]["etat"] == "injoignable"],
            [],
            "occupée n'est pas injoignable",
        )

    def test_model_only_there_and_busy_machine_clear_message(self):
        machines.REMOTES.update(
            t=machines.time.monotonic(),
            v=[{"id": self.m["id"], "nom": "Gros PC", "etat": "operationnel", "modeles": ["gros:70b"]}],
        )
        r = machines.Routing(Local(["petit:8b"]), self.m)
        with (
            mock.patch.object(machines.probing, "probe", operationnelle(["gros:70b"])),
            mock.patch.object(machines.client, "request", side_effect=erreur_http(429)),
            self.assertRaises(ValueError) as e,
        ):
            r.chat({"model": "gros:70b", "messages": []})
        self.assertIn("répond déjà à d'autres demandes", str(e.exception))

    def test_request_waits_for_engine_long_not_30_seconds(self):
        r = machines.Routing(Local(["petit:8b"]), self.m)
        delais = []

        def requete(m, path, body=None, token="", timeout=0, opener=None):
            delais.append(timeout)
            raise OSError("fin du test")

        with (
            mock.patch.object(machines.probing, "probe", operationnelle(["petit:8b"])),
            mock.patch.object(machines.client, "request", requete),
        ):
            r.chat({"model": "petit:8b", "messages": []}, 600)
        self.assertEqual(delais, [600])

    def test_node_load_is_reported_to_the_other_machine(self):
        c = machines.node_load(True, 2)
        self.assertEqual((c["locale_occupee"], c["distantes"]), (True, 2))
        self.assertIn("ram", c)
        with mock.patch.object(
            machines.client,
            "_json",
            lambda m, path, body=None, **kw: {
                "id": self.m["id"],
                "actif": True,
                "modeles": ["a"],
                "moteur_nom": "Ollama",
                "charge": c,
            },
        ):
            r = machines.probe(self.m, "", force=True)
        self.assertEqual(r["charge"]["distantes"], 2)


class DemarrageSansDoublon(unittest.TestCase):
    def test_install_startup_removes_old_scheduled_task(self):
        class Registre:
            def __init__(self):
                self.v = {}

            def lire(self, nom):
                return self.v.get(nom, "")

            def ecrire(self, nom, value):
                self.v[nom] = value

            def supprimer(self, nom):
                self.v.pop(nom, None)

        appels = []
        power.install_startup(
            launcher=lambda cmd, **kw: appels.append(cmd) or type("R", (), {"returncode": 0})(),
            systeme_actuel="windows",
            commande=["python", "-m", "lutin"],
            registre=Registre(),
        )
        self.assertTrue(
            any(c[:2] == ["schtasks", "/Delete"] for c in appels),
            "sinon deux Lutin se lanceraient à l'ouverture de session",
        )

    def test_second_lutin_on_same_port_stops_before_launching_anything(self):
        occupe = socket.socket()
        occupe.bind(("127.0.0.1", 0))
        occupe.listen(1)
        port = occupe.getsockname()[1]
        avant = (sys.excepthook, threading.excepthook)
        lances = []
        try:
            with (
                mock.patch.object(_m, "PORT", port),
                mock.patch.object(_m, "watch_loop", lambda: lances.append("surveillance")),
                mock.patch.object(_m, "purge_backups", lambda: lances.append("purge")),
                self.assertRaises(SystemExit) as e,
            ):
                _m.main()
        finally:
            occupe.close()
            sys.excepthook, threading.excepthook = avant
        self.assertIn("déjà pris", str(e.exception), "message clair, pas une trace")
        self.assertEqual(lances, [], "rien (surveillance, missions, tâches planifiées) n'est lancé par un second Lutin")

    def test_a_burst_of_connections_waits_its_turn_instead_of_being_refused(self):
        # the page opens a connection per request (HTTP/1.0): its first load asks for a dozen files and calls at once. With Python's
        # queue of 5, Windows refuses the rest on a slow machine and the page misses a style sheet or a screen ("Unable to preload CSS")
        self.assertGreaterEqual(_m.LutinServer.request_queue_size, 64)
        server = _m.LutinServer(("127.0.0.1", 0), _m.Handler)
        try:
            waiting = [socket.create_connection(server.server_address, timeout=5) for _ in range(40)]
            self.assertEqual(
                len(waiting), 40, "every connection is queued, none refused, while the server has not accepted any"
            )
            for c in waiting:
                c.close()
        finally:
            server.server_close()

    def test_port_is_exclusive_under_windows_and_restarts_absorbed(self):
        if os.name == "nt":
            self.assertFalse(_m.LutinServer.allow_reuse_address, "sinon deux Lutin peuvent écouter sur le même port")
        occupe = socket.socket()
        occupe.bind(("127.0.0.1", 0))
        occupe.listen(1)
        port = occupe.getsockname()[1]
        pauses = []
        try:
            with mock.patch.object(_m, "PORT", port):
                if os.name == "nt":
                    with self.assertRaises(OSError):
                        _m.bind_port("127.0.0.1", essais=3, sleeper=pauses.append)
                    self.assertEqual(len(pauses), 2, "quelques essais rapprochés avant de renoncer")
        finally:
            occupe.close()
        with mock.patch.object(_m, "PORT", port):
            s = _m.bind_port("127.0.0.1", essais=1)  # the port was freed: the opening succeeds
            s.server_close()


class GardeFousDesTests(unittest.TestCase):
    """A test must never change the development machine: neither the real Windows registry, nor install a real program."""

    def test_real_registry_forbidden_to_tests(self):
        self.assertEqual(os.environ.get("LUTIN_TESTS"), "1")
        with self.assertRaises(OSError):
            power.WindowsRegistry().ecrire("Lutin", "x")
        with self.assertRaises(OSError):
            power.WindowsRegistry().supprimer("Lutin")

    def test_real_ollama_install_forbidden_to_tests(self):
        from lutin import ollama_client

        with self.assertRaises(ollama_client.OllamaError):
            ollama_client.install_windows(tempfile.mkdtemp(prefix="lutin-garde-"))


class JetonGitHub(unittest.TestCase):
    """A GITHUB_TOKEN (the CI) is only sent to the GitHub API, never anywhere else."""

    def test_token_only_goes_to_github_api(self):
        from lutin import llamacpp_engine as ml

        seen = []

        class Reponse:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b"{}"

        with (
            mock.patch.dict(os.environ, {"GITHUB_TOKEN": "jeton-secret"}),
            mock.patch.object(ml.urllib.request, "urlopen", lambda req, timeout=0: seen.append(req) or Reponse()),
        ):
            ml._http_json("https://api.github.com/repos/ggml-org/llama.cpp/releases")
            ml._http_json("https://huggingface.co/api/models")
        self.assertEqual(seen[0].get_header("Authorization"), "Bearer jeton-secret")
        self.assertIsNone(seen[1].get_header("Authorization"), "pas de jeton envoyé à un autre site")
        with (
            mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}),
            mock.patch.object(ml.urllib.request, "urlopen", lambda req, timeout=0: seen.append(req) or Reponse()),
        ):
            ml._http_json("https://api.github.com/x")
        self.assertIsNone(seen[2].get_header("Authorization"))


class ReconnaitreUnLlamaServer(unittest.TestCase):
    def test_port_and_model_come_from_command_line(self):
        self.assertEqual(
            rc.describe_command(
                '"E:/IA/llama.cpp/bin/llama-server.exe" -m "E:/IA/modeles/qwen3-27b.gguf" -c 8192 --port 8081'
            ),
            "sur le port 8081, modèle qwen3-27b.gguf",
        )
        self.assertEqual(
            rc.describe_command("llama-server --models-preset C:/x/modeles.ini --port 8080"),
            "sur le port 8080, modèle modeles.ini",
        )
        self.assertEqual(rc.describe_command(""), "")

    def test_program_without_known_path_recognised_by_command_line(self):
        folder = Path(tempfile.mkdtemp(prefix="lutin-llama-cmd-")).resolve()
        with mock.patch.object(rc, "folders_lutin", lambda: [folder]):
            self.assertFalse(rc._at_lutin("", "llama-server -m x.gguf --port 8081"))
            self.assertTrue(
                rc._at_lutin("", 'llama-server --models-preset "{}/modeles.ini"'.format(str(folder).replace("\\", "/")))
            )
            self.assertTrue(rc._at_lutin(str(folder / "bin" / "llama-server.exe"), ""))

    def test_command_line_read_from_windows_json(self):
        r = rc.parse_snapshot(
            '[{"pid": 5, "ppid": 1, "nom": "llama-server.exe", "exe": null, "cmd": "llama-server --port 8081", "ram": 10, "vram": null}]'
        )
        self.assertEqual((r[0]["cmd"], r[0]["exe"]), ("llama-server --port 8081", ""))


if __name__ == "__main__":
    unittest.main()
