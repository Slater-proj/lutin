import contextlib
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import model_catalog, terminal_chat, cli, client, config, setup_wizard, hardware, updates, ollama_client
from lutin.hardware import Disk, Gpu, Profile

# The core keeps the database of the folder it is first loaded with: one of its own, not the one a test deletes at its end.
with mock.patch.dict(os.environ, {"LUTIN_HOME": tempfile.mkdtemp(prefix="lutin-install-")}):
    from lutin import core  # noqa: F401

PULLS, INSTALLES = [], {}


class Fake(BaseHTTPRequestHandler):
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
            return self._json(200, {"models": [{"name": n, "digest": d} for n, d in INSTALLES.items()]})
        self._json(404, {})
        return None

    def do_POST(self):
        corps = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/pull":
            PULLS.append(corps["model"])
            INSTALLES[corps["model"]] = "d"
            self.send_response(200)
            self.end_headers()
            for e in ({"status": "pulling", "completed": 50, "total": 100}, {"status": "success"}):
                self.wfile.write((json.dumps(e) + "\n").encode())
                self.wfile.flush()
            return
        self._json(404, {})


SERVEUR = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=SERVEUR.serve_forever, daemon=True).start()
os.environ["OLLAMA_URL"] = "http://127.0.0.1:%d" % SERVEUR.server_address[1]

DISQUE_LARGE = mock.Mock(
    free=800 * 1024**3, total=1000 * 1024**3, used=200 * 1024**3
)  # the tests do not depend on the free space of the PC running them
GROS = Profile(
    systeme="linux", ram_go=32, ram_libre_go=20, gpus=[Gpu("RTX", "nvidia", 24)], disques=[Disk("/", 500, 1000)]
)


def es(reponses=None, oui=False):
    sortie, file = [], list(reponses or [])
    return setup_wizard.Es(entree=lambda q: (sortie.append(q), file.pop(0))[1], sortie=sortie.append, oui=oui), sortie


class Parcours(unittest.TestCase):
    def setUp(self):
        PULLS.clear()
        INSTALLES.clear()
        self.t = tempfile.TemporaryDirectory()
        self.d = config.folders({"LUTIN_HOME": self.t.name})
        self.cfg = config.load(self.d)
        self.travail = str(Path(self.t.name) / "travail")
        # Safety net: no test must ever run a real install script.
        self.garde = mock.patch.object(
            setup_wizard, "_launch", side_effect=AssertionError("un test a tenté d'exécuter une commande système")
        )
        self.garde.start()

    def tearDown(self):
        self.garde.stop()
        self.t.cleanup()

    def lancer(self, e, disque=DISQUE_LARGE, **options):
        options.setdefault("travail", self.travail)
        with (
            mock.patch.object(setup_wizard, "set_variables_user"),
            mock.patch.object(setup_wizard.shutil, "disk_usage", return_value=disque),
        ):
            return setup_wizard.run(self.cfg, self.d, e, options, profil=GROS)

    def test_a_first_start_asks_one_question_and_goes_on_in_the_browser(self):
        e, asked = es(["1"])
        self.assertTrue(setup_wizard.in_the_browser(e, {"niveau": None, "sans_modeles": False}, True))
        self.assertEqual(sum("1" in line and "[" in line for line in asked), 1, "one question, with its answer ready")
        self.assertFalse(setup_wizard.in_the_browser(es(["2"])[0], {}, True), "everything here, in the terminal")
        never = es([])[0]  # a question would find no answer and raise
        self.assertFalse(setup_wizard.in_the_browser(es(oui=True)[0], {}, True), "--yes")
        self.assertFalse(setup_wizard.in_the_browser(never, {}, False), "no screen, or nobody to answer")
        self.assertFalse(setup_wizard.in_the_browser(never, {"niveau": "reseau"}, True), "the command line answers")

    def test_where_a_browser_can_open(self):
        for system, env, expected in (
            ("win32", {}, True),
            ("darwin", {}, True),
            ("linux", {}, False),
            ("linux", {"DISPLAY": ":0"}, True),
            ("linux", {"WAYLAND_DISPLAY": "wayland-0"}, True),
            ("linux", {"DISPLAY": ":0", "SSH_CONNECTION": "a b"}, False),
        ):
            self.assertIs(setup_wizard.has_a_screen(env, system), expected, (system, env))

    def test_the_browser_finds_careful_defaults_and_nothing_downloaded(self):
        with mock.patch.object(setup_wizard.shutil, "disk_usage", return_value=DISQUE_LARGE):
            cfg = setup_wizard.keep_defaults(self.cfg, self.d, GROS)
        self.assertEqual((cfg["installe"], cfg["securite"]["niveau"], PULLS), (True, "local", []))
        self.assertTrue(config.load(self.d)["installe"])

    def test_a_port_and_a_folder_already_chosen_are_kept(self):
        cfg = config.load(self.d)
        cfg["securite"]["port"] = 8899
        cfg["emplacements"]["travail"] = self.travail
        config.save(self.d, cfg)
        with mock.patch.object(setup_wizard.shutil, "disk_usage", return_value=DISQUE_LARGE):
            setup_wizard.keep_defaults(config.load(self.d), self.d, GROS)
        kept = config.load(self.d)
        self.assertEqual(
            (kept["installe"], kept["securite"]["port"], kept["emplacements"]["travail"], PULLS),
            (True, 8899, self.travail, []),
        )

    def test_lutin_starts_when_the_browser_was_chosen(self):
        from lutin.cli import serve

        args = mock.Mock(
            roles=None, oui=False, spec_set=["roles", "oui", *(["niveau", "port", "url", "proxy_ips", "travail"])]
        )
        for chosen, started in ((True, 1), (False, 0)):
            with (
                mock.patch.object(serve, "_set_up", return_value=(0, chosen)),
                mock.patch.object(serve, "command_serve", return_value=0) as server,
            ):
                self.assertEqual(serve.command_setup(args), 0)
            self.assertEqual(server.call_count, started)

    def test_a_first_start_without_a_terminal_asks_nothing_and_downloads_nothing(self):
        """A service or a script: the questions were written where nobody looks, and an input left open waited for ever."""
        from lutin.cli import serve

        written = []
        with (
            mock.patch.object(serve, "context", lambda: (self.d, config.load(self.d))),
            mock.patch.object(serve.sys, "stdin", mock.Mock(isatty=lambda: False)),
            mock.patch.object(serve, "_set_up", side_effect=AssertionError("a question nobody sees")),
            mock.patch.object(setup_wizard.shutil, "disk_usage", return_value=DISQUE_LARGE),
            mock.patch("lutin.startup.start_server") as started,
            mock.patch("builtins.print", lambda *text, **_kw: written.append(" ".join(map(str, text)))),
        ):
            code = serve.command_serve(mock.Mock(spec_set=["sans_navigateur", "sans_superviseur"]))
        self.assertEqual((code, started.call_count, PULLS), (0, 1, []))
        self.assertTrue(config.load(self.d)["installe"])
        self.assertIn("navigateur", "\n".join(written))

    def test_automatic_mode_installs_only_the_general_model(self):
        e, sortie = es(oui=True)
        cfg = self.lancer(e)
        self.assertEqual(len(PULLS), 1)
        self.assertEqual(cfg["modeles"]["choisis"], {"polyvalent": PULLS[0]})
        self.assertTrue(cfg["installe"])
        self.assertEqual(cfg["securite"]["niveau"], "local")
        self.assertTrue(Path(self.travail).is_dir())
        self.assertTrue(config.load(self.d)["installe"], "la configuration est enregistrée")
        texte = "\n".join(map(str, sortie))
        self.assertIn("Ta machine", texte)
        self.assertIn("lutin chat", texte)

    def test_chosen_roles_share_one_model_without_duplicate(self):
        e, _ = es(oui=True)
        cfg = self.lancer(e, roles=["polyvalent", "code"])
        self.assertEqual(len(PULLS), len(set(PULLS)))
        self.assertEqual(set(cfg["modeles"]["choisis"]), {"polyvalent", "code"})

    def test_without_models_downloads_nothing(self):
        e, _ = es(oui=True)
        cfg = self.lancer(e, sans_modeles=True, sans_ollama=True)
        self.assertEqual(PULLS, [])
        self.assertTrue(cfg["installe"])

    def test_interactive_path_network_level_with_warning(self):
        e, sortie = es(
            ["2", "", "", ""]
        )  # level 2; recommended models (Enter); download (Enter = yes); speed test (Enter = no)
        cfg = self.lancer(e)
        self.assertEqual(cfg["securite"]["niveau"], "reseau")
        self.assertIn("code PIN", "\n".join(map(str, sortie)))
        self.assertEqual(len(PULLS), 1)

    def test_no_model_if_0(self):
        e, _ = es(["1", "0"])
        self.lancer(e)
        self.assertEqual(PULLS, [])

    def test_proxy_requires_url_address_and_confirmation(self):
        with self.assertRaises(ValueError):
            self.lancer(es(oui=True)[0], niveau="proxy")
        cfg = self.lancer(
            es(oui=True)[0],
            niveau="proxy",
            url="https://lutin.exemple.fr",
            proxy_ips=["192.168.1.10"],
            sans_modeles=True,
            sans_ollama=True,
        )
        self.assertEqual(
            (cfg["securite"]["niveau"], cfg["securite"]["url_publique"], cfg["securite"]["proxy_ips"]),
            ("proxy", "https://lutin.exemple.fr", ["192.168.1.10"]),
        )

    def test_refusing_risks_returns_to_local_level(self):
        e, sortie = es(["3", "https://lutin.exemple.fr", "192.168.1.10", "n", "0"])
        cfg = self.lancer(e)
        self.assertEqual(cfg["securite"]["niveau"], "local")
        self.assertIn("risqué", "\n".join(map(str, sortie)))

    def test_disk_too_small_downloads_nothing(self):
        e, sortie = es(oui=True)
        self.lancer(e, disque=mock.Mock(free=1 * 1024**3, total=10 * 1024**3, used=0))
        self.assertEqual(PULLS, [])
        self.assertIn("Pas assez de place", "\n".join(map(str, sortie)))

    def test_ollama_missing_and_refusal_to_install(self):
        e, sortie = es(["1", "", "n"])  # level 1; download: yes (Enter); install Ollama: no
        with (
            mock.patch.object(ollama_client.Ollama, "is_active", return_value=False),
            mock.patch.object(ollama_client, "find_executable", return_value=""),
        ):
            self.lancer(e, roles=["polyvalent"])
        self.assertEqual(PULLS, [])
        self.assertIn("ollama.com/download", "\n".join(map(str, sortie)))


class FauxClient:
    def __init__(self, evenements):
        self.evenements, self.envoyes, self.recus = evenements, [], []

    def stream(self, path, body):
        self.recus.append((path, body))
        for e in self.evenements:
            if e == "INTERRUPTION":
                raise KeyboardInterrupt
            yield e

    def send(self, path, body, methode="POST"):
        self.envoyes.append((path, body))
        return {"id": "c9"} if path == "/conversations" else {}

    def get(self, path):
        return {"conversations": [{"id": "c1", "title": "Un"}, {"id": "c2", "title": "Deux"}], "model": "m"}


def terminal(evenements, saisies=()):
    sortie = []
    file = list(saisies)
    t = terminal_chat.Terminal(
        FauxClient(evenements), entree=lambda q: file.pop(0), sortie=sortie.append, erreur=sortie.append
    )
    return t, sortie


class ChatTerminal(unittest.TestCase):
    def test_tool_answer_and_end(self):
        t, sortie = terminal(
            [
                {"type": "start", "conversation_id": "c9"},
                {"type": "text", "text": "Bon"},
                {"type": "text", "text": "jour"},
                {"type": "tool_call", "name": "lire", "arguments": {"chemin": "a"}},
                {"type": "tool_result", "text": "ligne 1\nligne 2"},
                {"type": "end", "conversation": {"id": "c9", "title": "T"}},
            ]
        )
        t.repondre("salut")
        texte = "".join(sortie)
        self.assertIn("Bonjour", texte)
        self.assertIn("⚙ lire", texte)
        self.assertIn("ligne 1 ligne 2", texte)
        self.assertEqual(t.conversation, "c9")
        self.assertIn(("/conversations", {}), t.client.envoyes, "a new conversation is created first")
        self.assertIn(
            ("/conversations/c9/options", {"mode": "general"}),
            t.client.envoyes,
            "the mode goes to the options of the conversation",
        )
        t.repondre("suite")
        self.assertEqual(
            t.client.recus[-1],
            ("/conversations/c9/turns", {"message": "suite", "thinking": False}),
            "la conversation continue",
        )
        self.assertEqual(
            [c for c, _ in t.client.envoyes].count("/conversations"), 1, "one conversation for both messages"
        )

    def test_agreement_accepted_and_refused(self):
        evt = [{"type": "approval_request", "id": "a1", "title": "Écrire x", "detail": "d", "diff": "+x"}]
        t, _sortie = terminal(evt, ["o"])
        t.repondre("fais")
        self.assertIn(("/approvals/a1", {"approved": True}), t.client.envoyes)
        t, _sortie = terminal(evt, [""])
        t.repondre("fais")
        self.assertIn(("/approvals/a1", {"approved": False}), t.client.envoyes, "par défaut : refusé")

    def test_ctrl_c_stops_the_answer(self):
        t, sortie = terminal([{"type": "start", "conversation_id": "c9"}, "INTERRUPTION"])
        t.repondre("long")
        self.assertIn(("/conversations/c9/stop", {}), t.client.envoyes)
        self.assertIn("arrêté", "".join(sortie))

    def test_server_error_shown_without_crashing(self):
        class Casse(FauxClient):
            def stream(self, path, body):
                raise client.ClientError("Lutin ne répond pas")
                yield

        sortie = []
        t = terminal_chat.Terminal(Casse([]), entree=lambda q: "", sortie=sortie.append, erreur=sortie.append)
        t.repondre("a")
        self.assertIn("ne répond pas", "".join(sortie))

    def test_commands(self):
        t, sortie = terminal(
            [], ["/liste", "/reprendre 2", "/mode ecriture", "/reflexion", "/nouvelle", "/inconnue", "/quitter"]
        )
        self.assertEqual(t.boucle(), 0)
        self.assertEqual(t.options, {"mode": "scenario", "reflexion": True})
        texte = "".join(sortie)
        self.assertIn("1. Un", texte)
        self.assertIn("Conversation reprise : Deux", texte)
        self.assertIn("Commande inconnue", texte)
        self.assertEqual(t.conversation, "", "/nouvelle remet à zéro")

    def test_ctrl_d_quits(self):
        sortie = []
        t = terminal_chat.Terminal(FauxClient([]), entree=mock.Mock(side_effect=EOFError), sortie=sortie.append)
        self.assertEqual(t.boucle(), 0)


class Cli(unittest.TestCase):
    def setUp(self):
        PULLS.clear()
        INSTALLES.clear()
        self.t = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"LUTIN_HOME": self.t.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.t.cleanup()

    def lancer(self, *argv):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(sortie):
            code = cli.main(list(argv))
        return code, sortie.getvalue()

    def test_help_and_version(self):
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stdout(io.StringIO()):
            cli.parser().parse_args(["--version"])
        self.assertEqual(e.exception.code, 0)
        p = cli.parser().parse_args(
            [
                "setup",
                "--oui",
                "--niveau",
                "proxy",
                "--proxy-ip",
                "1.2.3.4",
                "--proxy-ip",
                "5.6.7.8",
                "--roles",
                "code,rapide",
            ]
        )
        self.assertEqual((p.niveau, p.proxy_ips, p.roles), ("proxy", ["1.2.3.4", "5.6.7.8"], "code,rapide"))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.parser().parse_args(["setup", "--niveau", "ouvert"])

    def test_automatic_setup_end_to_end(self):
        with (
            mock.patch.object(hardware, "detect", return_value=GROS),
            mock.patch.object(setup_wizard, "set_variables_user"),
            mock.patch.object(setup_wizard.shutil, "disk_usage", return_value=DISQUE_LARGE),
        ):
            code, sortie = self.lancer("setup", "--oui", "--travail", str(Path(self.t.name) / "w"))
        self.assertEqual(code, 0, sortie)
        d = config.folders()
        self.assertTrue(config.load(d)["installe"])
        self.assertEqual(len(PULLS), 1)

    def test_invalid_setup_proxy_refused_cleanly(self):
        with mock.patch.object(hardware, "detect", return_value=GROS):
            code, sortie = self.lancer(
                "setup",
                "--oui",
                "--niveau",
                "proxy",
                "--sans-modeles",
                "--sans-ollama",
                "--travail",
                str(Path(self.t.name) / "w"),
            )
        self.assertEqual(code, 2)
        self.assertIn("adresse publique", sortie)
        self.assertFalse(config.load(config.folders())["installe"], "rien n'est enregistré")

    def test_security_shows_the_level(self):
        code, sortie = self.lancer("securite")
        self.assertEqual(code, 0)
        self.assertIn("cette machine seulement", sortie)

    def test_models_recommend_and_list(self):
        with mock.patch.object(hardware, "detect", return_value=GROS):
            code, sortie = self.lancer("modeles")
            self.assertEqual(code, 0)
            self.assertIn("Polyvalent", sortie)
            INSTALLES["qwen3:8b"] = "d"
            code, sortie = self.lancer("modeles", "lister")
        self.assertIn("installé", sortie)
        self.assertIn("qwen3:8b", sortie)

    def test_models_install_and_delete_ask_for_a_name(self):
        self.assertEqual(self.lancer("modeles", "installer")[0], 2)
        code, _sortie = self.lancer("modeles", "installer", "qwen3:4b")
        self.assertEqual((code, PULLS), (0, ["qwen3:4b"]))

    def test_advanced_model_shows_its_warning(self):
        _code, sortie = self.lancer("modeles", "installer", "huihui_ai/Qwen3.8-abliterated:27b")
        self.assertIn("⚠", sortie)

    def test_chat_without_server_explains_what_to_do(self):
        code, sortie = self.lancer("chat", "bonjour")
        self.assertEqual(code, 1)
        self.assertIn("lutin serve", sortie)

    def test_diagnostic(self):
        cfg = config.load(config.folders())
        lines = cli.diagnostic(cfg, {}, GROS, ollama_client.Ollama())
        textes = " | ".join(t for _, t in lines)
        self.assertIn("Ollama 0.12.0 répond", textes)
        self.assertIn("Installation guidée : à faire", textes)
        hors = cli.diagnostic(cfg, {}, GROS, ollama_client.Ollama("http://127.0.0.1:9"))
        self.assertIn("erreur", [n for n, _ in hors])
        self.assertNotIn("conversation", textes.lower().replace("installation guidée", ""), "aucun contenu personnel")


class Console(unittest.TestCase):
    def test_console_file_missing_or_damaged(self):
        with tempfile.TemporaryDirectory() as t:
            c = client.LocalClient(t)
            self.assertFalse(c.is_available())
            (Path(t) / "console.json").write_text("{pas du json", encoding="utf-8")
            self.assertFalse(c.is_available())
            with self.assertRaises(client.ClientError):
                c.get("/status")


class DejaInstalle(unittest.TestCase):
    """Lutin already installed: nothing is changed. Only an explicit request reconfigures, and what is already downloaded is never downloaded again."""

    def setUp(self):
        PULLS.clear()
        INSTALLES.clear()
        self.t = tempfile.TemporaryDirectory()
        self.d = config.folders({"LUTIN_HOME": self.t.name})
        self.cfg = config.load(self.d)
        self.cfg.update(installe=True)
        self.cfg["modeles"]["choisis"] = {"polyvalent": "qwen3:8b"}
        self.cfg["emplacements"]["travail"] = str(Path(self.t.name) / "w")
        config.save(self.d, self.cfg)
        self.garde = mock.patch.object(
            setup_wizard, "_launch", side_effect=AssertionError("commande système interdite en test")
        )
        self.garde.start()

    def tearDown(self):
        self.garde.stop()
        self.t.cleanup()

    def lancer(self, e, **options):
        with (
            mock.patch.object(setup_wizard, "set_variables_user"),
            mock.patch.object(setup_wizard.shutil, "disk_usage", return_value=DISQUE_LARGE),
        ):
            return setup_wizard.run(config.load(self.d), self.d, e, options, profil=GROS)

    def test_changes_nothing(self):
        INSTALLES["qwen3:8b"] = "d"
        avant = (self.d["config"] / "config.json").read_bytes()
        e, sortie = es(oui=True)
        self.lancer(e)
        texte = "\n".join(map(str, sortie))
        self.assertIn("déjà installé : rien à faire", texte)
        self.assertEqual(PULLS, [])
        self.assertEqual(
            (self.d["config"] / "config.json").read_bytes(), avant, "le fichier de configuration n'est même pas réécrit"
        )
        self.assertNotIn("Ta machine", texte, "aucun parcours guidé")

    def test_missing_model_reported_and_downloaded_only_on_request(self):
        e, sortie = es(oui=True)  # automatic mode: does not download again without being asked
        self.lancer(e)
        self.assertEqual(PULLS, [])
        self.assertIn("n'est plus installé", "\n".join(map(str, sortie)))
        e, _ = es(["o"])
        self.lancer(e)
        self.assertEqual(PULLS, ["qwen3:8b"])

    def test_stopped_ollama_breaks_nothing(self):
        e, sortie = es(oui=True)
        with mock.patch.object(ollama_client.Ollama, "installed", side_effect=ollama_client.OllamaError("arrêté")):
            self.lancer(e)
        self.assertIn("rien à faire", "\n".join(map(str, sortie)))

    def test_one_change_option_reconfigures(self):
        INSTALLES["qwen3:8b"] = "d"
        e, _sortie = es(oui=True)
        cfg = self.lancer(
            e, niveau="reseau", sans_modeles=True, sans_ollama=True, travail=str(Path(self.t.name) / "autre")
        )
        self.assertEqual(cfg["securite"]["niveau"], "reseau")
        self.assertEqual(config.load(self.d)["securite"]["niveau"], "reseau")

    def test_reconfigure_does_not_redownload_what_is_already_there(self):
        profil = GROS
        from lutin import model_selection

        choix = model_selection.choose(profil, model_catalog.load())
        INSTALLES[choix["polyvalent"].id] = "d"
        e, _sortie = es(oui=True)
        cfg = self.lancer(e, reconfigurer=True, travail=str(Path(self.t.name) / "w"))
        self.assertEqual(PULLS, [], "le modèle conseillé est déjà installé")
        self.assertEqual(cfg["modeles"]["choisis"]["polyvalent"], choix["polyvalent"].id)


class Superviseur(unittest.TestCase):
    def lancer(self, codes, maximum=5):
        journal, horloge = [], [0.0]
        suite = iter(codes)

        def lancer(first):
            journal.append(first)
            horloge[0] += 10
            return next(suite)

        sortie = []
        code = cli.supervise(
            lancer, attendre=lambda s: None, clock=lambda: horloge[0], maximum=maximum, writer=sortie.append
        )
        return code, journal, sortie

    def test_voluntary_stop_no_restart(self):
        for voulu in (0, 130, 3221225786):
            code, journal, _ = self.lancer([voulu])
            self.assertEqual((code, journal), (0, [True]), voulu)

    def test_failure_then_clean_stop(self):
        code, journal, sortie = self.lancer([1, 1, 0])
        self.assertEqual(code, 0)
        self.assertEqual(journal, [True, False, False], "le navigateur ne s'ouvre qu'au premier démarrage")
        self.assertTrue(any("Relance" in s for s in sortie))

    def test_failure_loop_is_stopped(self):
        code, journal, sortie = self.lancer([1] * 20, maximum=3)
        self.assertEqual(code, 1)
        self.assertEqual(len(journal), 4)
        self.assertIn("je n'insiste pas", sortie[-1])

    def test_spaced_failures_do_not_count_together(self):
        journal, horloge, suite = [], [0.0], iter([1, 1, 1, 1, 0])

        def lancer(first):
            journal.append(1)
            horloge[0] += 700  # more than 10 minutes between two failures
            return next(suite)

        self.assertEqual(
            cli.supervise(
                lancer,
                attendre=lambda s: None,
                clock=lambda: horloge[0],
                maximum=1,
                fenetre=600,
                writer=lambda s: None,
            ),
            0,
        )
        self.assertEqual(len(journal), 5)


class Update(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"LUTIN_HOME": self.t.name}, clear=False)
        self.env.start()
        os.environ.pop("LUTIN_SOURCE", None)

    def tearDown(self):
        self.env.stop()
        self.t.cleanup()

    def lancer(self, *argv):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(sortie):
            code = cli.main(list(argv))
        return code, sortie.getvalue()

    def test_without_known_source_explains_what_to_do_changing_nothing(self):
        faux = mock.MagicMock()  # the « subprocess » module seen by cli is replaced: the real one (shared with the other threads) is never touched
        faux.run.side_effect = AssertionError("pas de pip sans source")
        with (
            mock.patch.object(config, "read_source", return_value=""),
            mock.patch.object(cli.update, "subprocess", faux),
        ):
            code, sortie = self.lancer("update", "--app")
        self.assertEqual(code, 0)
        self.assertIn("ne sait pas d'où", sortie)

    def test_already_up_to_date(self):
        faux = mock.MagicMock()
        faux.run.return_value = mock.Mock(returncode=0, stdout="Lutin " + cli.__version__ + "\n")
        with (
            mock.patch.object(config, "read_source", return_value="git+https://exemple/lutin"),
            mock.patch.object(cli.update, "subprocess", faux),
        ):
            code, sortie = self.lancer("update", "--app")
        self.assertEqual(code, 0)
        self.assertIn("déjà à jour", sortie)
        self.assertEqual(faux.run.call_args_list[0].args[0][-1], "git+https://exemple/lutin")

    def test_update_and_pip_failure(self):
        faux = mock.MagicMock()
        faux.run.return_value = mock.Mock(returncode=0, stdout="Lutin 9.9.9\n")
        with (
            mock.patch.object(config, "read_source", return_value="x"),
            mock.patch.object(cli.update, "subprocess", faux),
        ):
            self.assertIn("→ 9.9.9", self.lancer("update", "--app")[1])
        faux.run.return_value = mock.Mock(returncode=1, stdout="")
        with (
            mock.patch.object(config, "read_source", return_value="x"),
            mock.patch.object(cli.update, "subprocess", faux),
        ):
            code, sortie = self.lancer("update", "--app")
        self.assertEqual(code, 1)
        self.assertIn("a échoué", sortie)

    def test_github_source_updates_only_if_newer_version_exists(self):
        faux = mock.MagicMock()
        faux.run.return_value = mock.Mock(returncode=0, stdout="Lutin 9.9.9\n")
        with (
            mock.patch.object(config, "read_source", return_value="github:Slater-proj/lutin"),
            mock.patch.object(cli.update, "subprocess", faux),
            mock.patch.object(
                updates,
                "latest_release",
                return_value=(
                    "9.9.9",
                    "https://github.com/Slater-proj/lutin/releases/download/v9.9.9/lutin-9.9.9-py3-none-any.whl",
                ),
            ),
            mock.patch.object(
                updates,
                "download_verified_wheel",
                lambda url, dossier, **k: (Path(dossier) / url.rsplit("/", 1)[-1], True),
            ),
        ):  # never a real download in a test
            code, sortie = self.lancer("update", "--app")
        self.assertEqual(code, 0, sortie)
        self.assertIn("→ 9.9.9", sortie)
        self.assertIn("SHA-256", sortie)
        received = faux.run.call_args_list[0].args[0][-1]
        self.assertEqual(
            Path(received).name, "lutin-9.9.9-py3-none-any.whl", "pip reçoit la roue de la dernière publication"
        )
        self.assertFalse(received.startswith("https://"), "pip installe le fichier vérifié, pas l'adresse")

    def test_github_source_up_to_date_or_unpublished(self):
        faux = mock.MagicMock()
        faux.run.side_effect = AssertionError("pas de pip")
        with (
            mock.patch.object(config, "read_source", return_value="github:Slater-proj/lutin"),
            mock.patch.object(cli.update, "subprocess", faux),
        ):
            with mock.patch.object(updates, "latest_release", return_value=("0.0.0", "https://x/y.whl")):
                code, sortie = self.lancer("update", "--app")
                self.assertEqual(code, 0)
                self.assertIn("déjà à jour", sortie)
            with mock.patch.object(updates, "latest_release", return_value=(None, None)):
                code, sortie = self.lancer("update", "--app")
                self.assertEqual(code, 1)
                self.assertIn("Impossible de lire", sortie)

    def test_source_read_from_environment_or_file(self):
        self.assertEqual(config.read_source({"LUTIN_SOURCE": " abc "}), "abc")
        with tempfile.TemporaryDirectory() as t:
            venv = Path(t) / "venv"
            venv.mkdir()
            (Path(t) / "source.txt").write_text("depuis-fichier\n", encoding="utf-8")
            with mock.patch.object(config.sys, "prefix", str(venv)):
                self.assertEqual(config.read_source({}), "depuis-fichier")
            (Path(t) / "source.txt").unlink()
            with mock.patch.object(config.sys, "prefix", str(venv)):
                self.assertEqual(config.read_source({}), "", "pas de fichier : source inconnue, sans erreur")


class CommandesDuQuotidien(unittest.TestCase):
    """workspaces, log, backup, restore, bench, offline, forced listen: the everyday commands."""

    def setUp(self):
        PULLS.clear()
        INSTALLES.clear()
        self.t = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"LUTIN_HOME": self.t.name})
        self.env.start()
        os.environ.pop("LUTIN_HORS_LIGNE", None)
        self.d = config.folders()
        config.prepare(self.d)

    def tearDown(self):
        from lutin import store

        store.close()  # a backup reads the conversations of this folder: the database is open
        self.env.stop()
        self.t.cleanup()

    def lancer(self, *argv, entree=None):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(sortie):
            if entree is not None:
                with mock.patch("builtins.input", return_value=entree):
                    code = cli.main(list(argv))
            else:
                code = cli.main(list(argv))
        return code, sortie.getvalue()

    def dossier(self, nom):
        p = Path(self.t.name) / nom
        p.mkdir(exist_ok=True)
        return str(p)

    def test_workspaces_add_choose_remove(self):
        code, sortie = self.lancer("travaux")
        self.assertIn("Aucun dossier de travail", sortie)
        code, sortie = self.lancer("travaux", "ajouter", self.dossier("projet-a"), "--nom", "Projet A")
        self.assertEqual(code, 0, sortie)
        self.assertIn("projet-a", sortie)
        self.lancer("travaux", "ajouter", self.dossier("projet-b"))
        self.assertEqual([t["id"] for t in travaux_liste()], ["projet-a", "projet-b"])
        code, sortie = self.lancer("travaux", "actif", "projet-b")
        self.assertIn("→ projet-b", sortie)
        self.assertEqual(config.load(self.d)["emplacements"]["travail_actif"], "projet-b")
        code, sortie = self.lancer("travaux", "retirer", "projet-a")
        self.assertEqual(code, 0)
        self.assertEqual([t["id"] for t in travaux_liste()], ["projet-b"])
        self.assertTrue(Path(self.t.name, "projet-a").is_dir(), "les fichiers ne sont pas touchés")

    def test_workspaces_refusals(self):
        for argv in (
            ("ajouter", str(Path(self.t.name) / "absent")),
            ("ajouter", str(self.d["donnees"])),
            ("ajouter", str(self.d["config"])),
            ("retirer", "inconnu"),
            ("actif", "inconnu"),
            ("ajouter", Path(self.t.name).anchor),
        ):
            code, sortie = self.lancer("travaux", *argv)
            self.assertEqual(code, 1, argv)
            self.assertIn("✘", sortie)

    def test_reconfigure_keeps_other_workspaces(self):
        self.lancer("travaux", "ajouter", self.dossier("deux"))
        with (
            mock.patch.object(hardware, "detect", return_value=GROS),
            mock.patch.object(setup_wizard, "set_variables_user"),
            mock.patch.object(setup_wizard.shutil, "disk_usage", return_value=DISQUE_LARGE),
        ):
            code, sortie = self.lancer(
                "setup", "--oui", "--sans-modeles", "--sans-ollama", "--travail", self.dossier("principal-neuf")
            )
        self.assertEqual(code, 0, sortie)
        cfg = config.load(self.d)
        self.assertEqual([t["id"] for t in travaux_liste()], ["principal", "deux"])
        self.assertTrue(cfg["installe"])

    def test_log(self):
        code, sortie = self.lancer("journal")
        self.assertIn("Aucune action", sortie)
        (self.d["donnees"] / "journal-actions.jsonl").write_text(
            '{"ts": "2026-10-25T10:00:00", "outil": "ecrire", "cible": "a.txt", "issue": "ok", "accord": "manuel", "qui": "local"}\n{pas du json\n'
            '{"ts": "2026-10-25T10:01:00", "outil": "executer", "cible": "pytest", "issue": "refusé", "accord": "manuel", "qui": "console"}\n',
            encoding="utf-8",
        )
        code, sortie = self.lancer("journal", "-n", "10")
        self.assertEqual(code, 0)
        self.assertIn("ecrire", sortie)
        self.assertIn("refusé", sortie)
        self.assertEqual(
            len([ligne for ligne in sortie.splitlines() if ligne.strip()]), 2, "la ligne abîmée est ignorée"
        )

    def test_backup_and_restore(self):
        config.save(self.d, config.load(self.d))
        (self.d["memoire"] / "MEMOIRE.md").write_text("version sauvegardée", encoding="utf-8")
        archive = str(Path(self.t.name) / "s.zip")
        code, sortie = self.lancer("sauvegarde", archive)
        self.assertEqual(code, 0, sortie)
        self.assertTrue(Path(archive).is_file())
        (self.d["memoire"] / "MEMOIRE.md").write_text("version modifiée après", encoding="utf-8")
        code, sortie = self.lancer("restaurer", archive, entree="n")
        self.assertIn("Rien n'a été changé", sortie)
        self.assertIn("modifiée après", (self.d["memoire"] / "MEMOIRE.md").read_text(encoding="utf-8"))
        code, sortie = self.lancer("restaurer", archive, "--oui")
        self.assertEqual(code, 0, sortie)
        self.assertEqual((self.d["memoire"] / "MEMOIRE.md").read_text(encoding="utf-8"), "version sauvegardée")
        self.assertTrue(list(self.d["cache"].glob("avant-restauration-*.zip")))
        self.assertNotIn("niveau d'accès", sortie)
        cfg = config.load(self.d)
        cfg["admin_a_distance"] = not cfg["admin_a_distance"]
        config.save(self.d, cfg)
        code, sortie = self.lancer("restaurer", archive, "--oui")
        self.assertIn("niveau d'accès", sortie, "the backup had another one: said, and left out")
        self.assertEqual(config.load(self.d)["admin_a_distance"], cfg["admin_a_distance"])

    def test_backup_holds_the_conversations_of_the_folder_asked_for(self):
        """The commands and the core look at the same folder: with LUTIN_HOME the core kept the default one, and the backup had no conversation."""
        script = (
            "import sys; from lutin import cli, store\n"
            "store.write({'id': 'abcdef01', 'titre': 'Kept', 'messages': [{'role': 'user', 'content': 'hello'}]})\n"
            "sys.exit(cli.main(['backup', sys.argv[1]]))"
        )
        with tempfile.TemporaryDirectory() as home:
            archive = Path(home) / "s.zip"
            env = {k: v for k, v in os.environ.items() if not k.startswith("LUTIN_")}
            env.update(LUTIN_HOME=home, PYTHONPATH=str(Path(cli.__file__).parents[2]))
            done = subprocess.run(
                [sys.executable, "-c", script, str(archive)], env=env, capture_output=True, timeout=120
            )
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
            with zipfile.ZipFile(archive) as saved:
                self.assertIn("donnees/conversations/abcdef01.json", saved.namelist())

    def test_restore_a_file_that_is_not_a_backup(self):
        faux = Path(self.t.name) / "faux.zip"
        faux.write_text("rien", encoding="utf-8")
        code, sortie = self.lancer("restaurer", str(faux), "--oui")
        self.assertEqual(code, 1)
        self.assertIn("✘", sortie)

    def test_bench_model_missing_or_ollama_stopped(self):
        code, sortie = self.lancer("bench", "inconnu:1b")
        self.assertEqual(code, 1)
        self.assertIn("n'est pas installé", sortie)
        with mock.patch.object(ollama_client.Ollama, "installed", side_effect=ollama_client.OllamaError("arrêté")):
            self.assertEqual(self.lancer("bench")[0], 1)

    def test_bench_saved_and_exported(self):
        INSTALLES["qwen3:8b"] = "d"
        faux = {
            "message": {"role": "assistant", "content": "x"},
            "eval_count": 100,
            "eval_duration": 2_000_000_000,
            "load_duration": 1_000_000_000,
        }

        def reply(path, body=None, timeout=5, methode=None):
            return {"models": [{"name": "qwen3:8b", "digest": "d"}]} if path == "/api/tags" else faux

        with (
            mock.patch.object(ollama_client.Ollama, "json", side_effect=reply),
            mock.patch.object(hardware, "detect", return_value=GROS),
        ):
            code, sortie = self.lancer("bench", "qwen3:8b", "--rapide", "--exporter")
        self.assertEqual(code, 0, sortie)
        self.assertIn("50 jetons/s", sortie)
        self.assertIn('"modele": "qwen3:8b"', sortie)
        from lutin import bench as _bench

        self.assertIn("qwen3:8b", _bench.read(self.d["cache"] / "bench.json"))

    def test_offline_by_command(self):
        self.lancer("setup", "--oui", "--sans-modeles", "--sans-ollama", "--travail", self.dossier("w"))
        self.assertIn("coupé", self.lancer("hors-ligne")[1])
        self.assertIn("ACTIF", self.lancer("hors-ligne", "oui")[1])
        self.assertTrue(config.load(self.d)["hors_ligne"])
        code, sortie = self.lancer("modeles", "installer", "qwen3:4b")
        self.assertEqual(code, 1)
        self.assertIn("hors ligne", sortie)
        self.assertEqual(PULLS, [])
        code, sortie = self.lancer("update", "--app")
        self.assertIn("hors ligne", sortie)
        self.assertIn("coupé", self.lancer("hors-ligne", "non")[1])

    def test_listen_forced_only_outside_local_level(self):
        with (
            mock.patch.object(hardware, "detect", return_value=GROS),
            mock.patch.object(setup_wizard, "set_variables_user"),
        ):
            code, sortie = self.lancer(
                "setup",
                "--oui",
                "--sans-modeles",
                "--sans-ollama",
                "--travail",
                self.dossier("w"),
                "--ecoute",
                "0.0.0.0",
            )
            self.assertEqual(code, 2, "au niveau local, on n'impose pas l'adresse d'écoute")
            self.assertIn("écoute", sortie)
            code, sortie = self.lancer(
                "setup",
                "--oui",
                "--sans-modeles",
                "--sans-ollama",
                "--travail",
                self.dossier("w"),
                "--niveau",
                "reseau",
                "--ecoute",
                "0.0.0.0",
            )
        self.assertEqual(code, 0, sortie)
        self.assertEqual(config.load(self.d)["securite"]["ecoute"], "0.0.0.0")


class ScriptsDInstallation(unittest.TestCase):
    def test_powershell_scripts_run_via_irm_iex_and_in_ascii(self):
        """`irm … | iex` passes the text through a string: a BOM at the start (or a badly decoded accent) breaks the param() block. The PowerShell scripts therefore stay in pure ASCII, without BOM."""
        dossier = Path(__file__).resolve().parent.parent / "installateur"
        scripts = sorted(dossier.rglob("*.ps1"))
        self.assertGreaterEqual(len(scripts), 3)
        for script in scripts:
            brut = script.read_bytes()
            self.assertFalse(brut.startswith(bytes([0xEF, 0xBB, 0xBF])), "BOM au début de " + script.name)
            self.assertEqual([b for b in brut if b > 127], [], "caractère non ASCII dans " + script.name)
        self.assertIn(b"param(", (dossier / "install.ps1").read_bytes())

    def test_the_windows_script_makes_the_environment_of_an_old_python_again(self):
        script = (Path(__file__).resolve().parent.parent / "installateur" / "install.ps1").read_text(encoding="ascii")
        self.assertIn("if (-not (Convient-Venv)) {", script)
        checked = script[script.index("function Convient-Venv") : script.index("function Remettre-Ancien")]
        self.assertIn("sys.version_info >= (3, 12)", checked)
        self.assertLess(
            script.index("Trouver-Python)"), script.index("Move-Item $venv $ancien"), "a Python is found before"
        )
        self.assertLess(
            script.index("$apres = Version-Installee"), script.rindex("Remove-Item -Recurse -Force $ancien")
        )
        self.assertIn("Remettre-Ancien }", script[script.index("function Echec") :].splitlines()[0])

    def test_installer_script_is_complete(self):
        iss = (Path(__file__).resolve().parent.parent / "installateur" / "windows" / "lutin.iss").read_text(
            encoding="utf-8-sig"
        )
        for attendu in (
            "PrivilegesRequired=lowest",
            'Name: "fr"',
            'Name: "en"',
            "UseEmbedded",
            "ModifierPath",
            "{param:EMBEDDED|0}",
            "{param:EMBARQUE|0}",
            "UninstallDelete",
        ):
            self.assertIn(attendu, iss)


# A stand-in for Python: the file `python-version` beside it says which one it is. `-m venv` makes a folder with itself,
# `-m pip` installs nothing and fails when the source is named « broken ».
FAKE_PYTHON = """#!/bin/sh
here="$(dirname "$0")"
minor="$(cat "$here/python-version")"
case "$1 $2" in
  "-c "*) [ "$minor" -ge 12 ] ;;
  "--version "*) echo "Python 3.$minor" ;;
  "-m venv") mkdir -p "$3/bin" && cp "$0" "$3/bin/python" && cp "$0" "$3/bin/lutin" && cp "$here/python-version" "$3/bin/" ;;
  "-m lutin") echo "Lutin 3.$minor" ;;
  "-m pip") case "$*" in *broken*) exit 1 ;; *" wheel "*) : > "$7/lutin.whl" ;; esac ;;
esac
"""


@unittest.skipIf(os.name == "nt", "install.sh is for Linux and macOS")
class InstallShInAFolder(unittest.TestCase):
    """install.sh run for real, in a temporary folder, with stand-ins for Python and `uname`: nothing is downloaded."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        (self.data / "conversations").mkdir(parents=True)
        (self.data / "conversations" / "one.json").write_text("{}", encoding="utf-8")

    def python(self, place, minor):
        place.mkdir(parents=True, exist_ok=True)
        (place / "python-version").write_text(str(minor), encoding="ascii")
        for name in ("python3", "python", "lutin"):
            (place / name).write_text(FAKE_PYTHON, encoding="ascii", newline="\n")
            (place / name).chmod(0o755)

    def install(self, source="lutin.whl"):
        script = Path(__file__).resolve().parent.parent / "installateur" / "install.sh"
        env = {**os.environ, "LUTIN_DOSSIER": self.data.as_posix(), "LUTIN_BIN": (self.root / "bin").as_posix()}
        env |= {"LUTIN_LANGUE": "en", "LUTIN_SOURCE": source, "PATH": f"{self.root / 'path'}:{env['PATH']}"}
        return subprocess.run(
            ["bash", script.as_posix(), "--sans-setup", "--sans-path"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )

    def environment(self):
        return (self.data / "venv" / "bin" / "python-version").read_text(encoding="ascii")

    def test_the_environment_of_an_old_python_is_made_again_and_the_data_stays(self):
        self.python(self.data / "venv" / "bin", 10)
        (self.data / "venv" / "of-the-old-one").write_text("", encoding="ascii")
        self.python(self.root / "path", 13)
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.environment(), "13")
        self.assertFalse((self.data / "venv" / "of-the-old-one").exists())
        self.assertFalse((self.data / "venv.ancien").exists())
        self.assertTrue((self.data / "conversations" / "one.json").is_file())

    def test_a_failed_installation_puts_the_old_environment_back(self):
        self.python(self.data / "venv" / "bin", 10)
        self.python(self.root / "path", 13)
        self.assertNotEqual(self.install("broken.whl").returncode, 0)
        self.assertEqual(self.environment(), "10")

    def test_an_environment_that_is_recent_enough_is_kept(self):
        self.python(self.data / "venv" / "bin", 12)
        self.python(self.root / "path", 13)
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.environment(), "12")

    def test_a_mac_with_an_intel_processor_is_told_why_before_anything(self):
        self.python(self.root / "path", 13)
        uname = self.root / "path" / "uname"
        uname.write_text('#!/bin/sh\n[ "$1" = -s ] && echo Darwin || echo x86_64\n', encoding="ascii", newline="\n")
        uname.chmod(0o755)
        sysctl = self.root / "path" / "sysctl"
        sysctl.write_text("#!/bin/sh\nexit 1\n", encoding="ascii", newline="\n")
        sysctl.chmod(0o755)
        done = self.install("")
        self.assertEqual(done.returncode, 1)
        self.assertIn("Mac with an Intel processor", done.stderr)
        self.assertFalse((self.data / "venv").exists())


def travaux_liste():
    from lutin import workspaces as _travaux

    return _travaux.entries(config.load(config.folders()))


class ImagesDeLInstallateur(unittest.TestCase):
    """Lutin's logo is on the installer: icon of lutin-setup-*.exe, shortcuts, uninstall, assistant images."""

    def test_images_exist_and_are_cited(self):
        dossier = Path(__file__).resolve().parent.parent / "installateur" / "windows"
        iss = (dossier / "lutin.iss").read_text(encoding="utf-8-sig")
        for nom in ("lutin.ico", "assistant-grand.bmp", "assistant-petit.bmp"):
            self.assertTrue((dossier / nom).is_file(), nom)
            self.assertIn(nom, iss)
        self.assertIn("SetupIconFile=lutin.ico", iss)
        self.assertIn(r"UninstallDisplayIcon={app}\lutin.ico", iss)
        self.assertEqual(iss.count(r'IconFilename: "{app}\lutin.ico"'), 3, "les trois raccourcis ont le logo")
        self.assertEqual(
            iss.count('Source: "lutin.ico"'), 1, "le logo est copié dans le dossier de Lutin (désinstallation)"
        )


class ScriptDeLInstallateur(unittest.TestCase):
    """What the Windows installer promises, read from lutin.iss (CI installs it for real with verifier.ps1)."""

    @classmethod
    def setUpClass(cls):
        cls.iss = (Path(__file__).resolve().parent.parent / "installateur" / "windows" / "lutin.iss").read_text(
            encoding="utf-8-sig"
        )

    def test_shortcut_and_final_box_run_lutin_without_console(self):
        for chemin in ("{app}@@python@@pythonw.exe", "{app}@@venv@@Scripts@@pythonw.exe"):
            chemin = chemin.replace("@@", chr(92))
            self.assertEqual(
                self.iss.count(f'Filename: "{chemin}"; Parameters: "-m lutin zone"'),
                2,
                "le raccourci du menu Démarrer et la case « Lancer Lutin maintenant » : " + chemin,
            )
        self.assertIn("Check: UseEmbedded", self.iss)
        self.assertIn("Check: not UseEmbedded", self.iss)
        self.assertIn("{cm:RunLutin}", self.iss)
        self.assertNotIn(
            "RunSetup",
            self.iss,
            "l'ancienne case « Configurer maintenant » (lutin.cmd setup) ne fait rien de visible sur une machine déjà configurée",
        )

    def test_terminal_shortcut_stays(self):
        self.assertIn('Parameters: "chat"', self.iss)

    def test_an_update_purges_old_version_metadata(self):
        base = 'Name: "{app}@@python@@Lib@@site-packages@@'.replace("@@", chr(92))
        self.assertIn(base + 'lutin-*"', self.iss)
        self.assertIn(base + 'lutin"', self.iss)

    def test_the_private_environment_is_never_kept_from_an_older_python(self):
        """`python -m venv` over the folder of an older Python keeps its libraries: the folder goes first, always."""
        lines = [line for line in self.iss.splitlines() if 'Name: "{app}\\venv"' in line]
        self.assertEqual(lines, ['Type: filesandordirs; Name: "{app}\\venv"'])

    def test_verification_script_covers_update_over_install(self):
        verifier = (Path(__file__).resolve().parent.parent / "installateur" / "windows" / "verifier.ps1").read_text(
            encoding="ascii"
        )
        self.assertIn("lutin-9.9.9.dist-info", verifier)
        self.assertIn("lutin.ico", verifier)


@unittest.skipIf(os.name == "nt", "Windows has no such signal: what Lutin started ends with it through a job object")
class Stopped(unittest.TestCase):
    """`kill`, systemd and `docker stop` send SIGTERM: Lutin ends as with Ctrl+C, so that what it does at its end is done."""

    def test_it_ends_by_itself_and_its_server_with_it(self):
        for alone in (["--no-supervisor"], []):
            with self.subTest(alone), tempfile.TemporaryDirectory() as folder:
                home = Path(folder)
                with socket.socket() as probe:
                    probe.bind(("127.0.0.1", 0))
                    port = probe.getsockname()[1]
                (home / "config").mkdir()
                (home / "config" / "config.json").write_text(
                    json.dumps(
                        {
                            "schema": 1,
                            "installe": True,
                            "verifier_maj": False,
                            "securite": {"niveau": "local", "port": port},
                            "emplacements": {"travail": str(home)},
                        }
                    ),
                    encoding="utf-8",
                )
                source = str(Path(__file__).resolve().parent.parent / "src")
                env = dict(os.environ, LUTIN_HOME=str(home), PYTHONPATH=source, OLLAMA_URL="http://127.0.0.1:9")
                for name in ("LUTIN_DONNEES", "LUTIN_MEMOIRE", "LUTIN_CONFIG"):
                    env.pop(name, None)
                lutin = subprocess.Popen(
                    [sys.executable, "-B", "-m", "lutin", "serve", "--no-browser", *alone],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.addCleanup(lambda one=lutin: one.poll() is None and one.kill())
                self.wait(lambda port=port: self.answers(port), "it answers")
                time.sleep(0.5)
                lutin.send_signal(signal.SIGTERM)
                self.assertIn(lutin.wait(30), (0, 130), "not -15: Python did not end at once")
                self.wait(lambda port=port: not self.answers(port), "the server ended too")

    @staticmethod
    def answers(port):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
        except OSError:
            return False
        return True

    def wait(self, done, what):
        end = time.monotonic() + 60
        while time.monotonic() < end:
            if done():
                return
            time.sleep(0.1)
        self.fail("never: " + what)


if __name__ == "__main__":
    unittest.main()
