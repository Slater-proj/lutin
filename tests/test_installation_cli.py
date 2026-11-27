import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import model_catalog, terminal_chat, cli, client, config, setup_wizard, hardware, updates, ollama_client
from lutin.hardware import Disk, Gpu, Profile

PULLS, INSTALLES = [], {}


class Faux(BaseHTTPRequestHandler):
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


SERVEUR = ThreadingHTTPServer(("127.0.0.1", 0), Faux)
threading.Thread(target=SERVEUR.serve_forever, daemon=True).start()
os.environ["OLLAMA_URL"] = "http://127.0.0.1:%d" % SERVEUR.server_address[1]

DISQUE_LARGE = mock.Mock(
    free=800 * 1024**3, total=1000 * 1024**3, used=200 * 1024**3
)  # les tests ne dépendent pas de la place libre du PC qui les lance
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
        # Filet de sécurité : aucun test ne doit jamais lancer un vrai script d'installation.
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

    def test_mode_automatique_installe_le_polyvalent_seulement(self):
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

    def test_roles_choisis_partagent_un_meme_modele_sans_doublon(self):
        e, _ = es(oui=True)
        cfg = self.lancer(e, roles=["polyvalent", "code"])
        self.assertEqual(len(PULLS), len(set(PULLS)))
        self.assertEqual(set(cfg["modeles"]["choisis"]), {"polyvalent", "code"})

    def test_sans_modeles_ne_telecharge_rien(self):
        e, _ = es(oui=True)
        cfg = self.lancer(e, sans_modeles=True, sans_ollama=True)
        self.assertEqual(PULLS, [])
        self.assertTrue(cfg["installe"])

    def test_parcours_interactif_niveau_reseau_avec_avertissement(self):
        e, sortie = es(
            ["2", "", "", ""]
        )  # niveau 2 ; modèles conseillés (Entrée) ; télécharger (Entrée = oui) ; test de vitesse (Entrée = non)
        cfg = self.lancer(e)
        self.assertEqual(cfg["securite"]["niveau"], "reseau")
        self.assertIn("code PIN", "\n".join(map(str, sortie)))
        self.assertEqual(len(PULLS), 1)

    def test_aucun_modele_si_0(self):
        e, _ = es(["1", "0"])
        self.lancer(e)
        self.assertEqual(PULLS, [])

    def test_proxy_exige_url_et_adresse_et_confirmation(self):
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

    def test_refuser_les_risques_ramene_au_niveau_local(self):
        e, sortie = es(["3", "https://lutin.exemple.fr", "192.168.1.10", "n", "0"])
        cfg = self.lancer(e)
        self.assertEqual(cfg["securite"]["niveau"], "local")
        self.assertIn("risqué", "\n".join(map(str, sortie)))

    def test_disque_trop_petit_ne_telecharge_rien(self):
        e, sortie = es(oui=True)
        self.lancer(e, disque=mock.Mock(free=1 * 1024**3, total=10 * 1024**3, used=0))
        self.assertEqual(PULLS, [])
        self.assertIn("Pas assez de place", "\n".join(map(str, sortie)))

    def test_ollama_absent_et_refus_d_installer(self):
        e, sortie = es(["1", "", "n"])  # niveau 1 ; télécharger : oui (Entrée) ; installer Ollama : non
        with (
            mock.patch.object(ollama_client.Ollama, "actif", return_value=False),
            mock.patch.object(ollama_client, "find_executable", return_value=""),
        ):
            self.lancer(e, roles=["polyvalent"])
        self.assertEqual(PULLS, [])
        self.assertIn("ollama.com/download", "\n".join(map(str, sortie)))


class FauxClient:
    def __init__(self, evenements):
        self.evenements, self.envoyes, self.recus = evenements, [], []

    def flux(self, chemin, corps):
        self.recus.append((chemin, corps))
        for e in self.evenements:
            if e == "INTERRUPTION":
                raise KeyboardInterrupt
            yield e

    def envoyer(self, chemin, corps, methode="POST"):
        self.envoyes.append((chemin, corps))
        return {"id": "c9"} if chemin == "/conversations" else {}

    def obtenir(self, chemin):
        return {"conversations": [{"id": "c1", "title": "Un"}, {"id": "c2", "title": "Deux"}], "model": "m"}


def terminal(evenements, saisies=()):
    sortie = []
    file = list(saisies)
    t = terminal_chat.Terminal(
        FauxClient(evenements), entree=lambda q: file.pop(0), sortie=sortie.append, erreur=sortie.append
    )
    return t, sortie


class ChatTerminal(unittest.TestCase):
    def test_reponse_outil_et_fin(self):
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

    def test_accord_accepte_et_refuse(self):
        evt = [{"type": "approval_request", "id": "a1", "title": "Écrire x", "detail": "d", "diff": "+x"}]
        t, _sortie = terminal(evt, ["o"])
        t.repondre("fais")
        self.assertIn(("/approvals/a1", {"approved": True}), t.client.envoyes)
        t, _sortie = terminal(evt, [""])
        t.repondre("fais")
        self.assertIn(("/approvals/a1", {"approved": False}), t.client.envoyes, "par défaut : refusé")

    def test_ctrl_c_arrete_la_reponse(self):
        t, sortie = terminal([{"type": "start", "conversation_id": "c9"}, "INTERRUPTION"])
        t.repondre("long")
        self.assertIn(("/conversations/c9/stop", {}), t.client.envoyes)
        self.assertIn("arrêté", "".join(sortie))

    def test_erreur_du_serveur_est_affichee_sans_planter(self):
        class Casse(FauxClient):
            def flux(self, chemin, corps):
                raise client.ClientError("Lutin ne répond pas")
                yield

        sortie = []
        t = terminal_chat.Terminal(Casse([]), entree=lambda q: "", sortie=sortie.append, erreur=sortie.append)
        t.repondre("a")
        self.assertIn("ne répond pas", "".join(sortie))

    def test_commandes(self):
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

    def test_ctrl_d_quitte(self):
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

    def test_aide_et_version(self):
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

    def test_setup_automatique_de_bout_en_bout(self):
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

    def test_setup_proxy_invalide_est_refuse_proprement(self):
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

    def test_securite_affiche_le_niveau(self):
        code, sortie = self.lancer("securite")
        self.assertEqual(code, 0)
        self.assertIn("cette machine seulement", sortie)

    def test_modeles_recommander_et_lister(self):
        with mock.patch.object(hardware, "detect", return_value=GROS):
            code, sortie = self.lancer("modeles")
            self.assertEqual(code, 0)
            self.assertIn("Polyvalent", sortie)
            INSTALLES["qwen3:8b"] = "d"
            code, sortie = self.lancer("modeles", "lister")
        self.assertIn("installé", sortie)
        self.assertIn("qwen3:8b", sortie)

    def test_modeles_installer_et_supprimer_demandent_un_nom(self):
        self.assertEqual(self.lancer("modeles", "installer")[0], 2)
        code, _sortie = self.lancer("modeles", "installer", "qwen3:4b")
        self.assertEqual((code, PULLS), (0, ["qwen3:4b"]))

    def test_modele_avance_affiche_son_avertissement(self):
        _code, sortie = self.lancer("modeles", "installer", "huihui_ai/Qwen3.8-abliterated:27b")
        self.assertIn("⚠", sortie)

    def test_chat_sans_serveur_explique_quoi_faire(self):
        code, sortie = self.lancer("chat", "bonjour")
        self.assertEqual(code, 1)
        self.assertIn("lutin serve", sortie)

    def test_diagnostic(self):
        cfg = config.load(config.folders())
        lignes = cli.diagnostic(cfg, {}, GROS, ollama_client.Ollama())
        textes = " | ".join(t for _, t in lignes)
        self.assertIn("Ollama 0.12.0 répond", textes)
        self.assertIn("Installation guidée : à faire", textes)
        hors = cli.diagnostic(cfg, {}, GROS, ollama_client.Ollama("http://127.0.0.1:9"))
        self.assertIn("erreur", [n for n, _ in hors])
        self.assertNotIn("conversation", textes.lower().replace("installation guidée", ""), "aucun contenu personnel")


class Console(unittest.TestCase):
    def test_fichier_console_absent_ou_abime(self):
        with tempfile.TemporaryDirectory() as t:
            c = client.LocalClient(t)
            self.assertFalse(c.disponible())
            (Path(t) / "console.json").write_text("{pas du json", encoding="utf-8")
            self.assertFalse(c.disponible())
            with self.assertRaises(client.ClientError):
                c.obtenir("/status")


class DejaInstalle(unittest.TestCase):
    """Lutin déjà installé : on ne change rien. Seule une demande explicite reconfigure, et ce qui est déjà téléchargé n'est jamais retéléchargé."""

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

    def test_ne_change_rien(self):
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

    def test_modele_disparu_signale_et_retelecharge_seulement_sur_demande(self):
        e, sortie = es(oui=True)  # mode automatique : ne retélécharge pas sans qu'on le demande
        self.lancer(e)
        self.assertEqual(PULLS, [])
        self.assertIn("n'est plus installé", "\n".join(map(str, sortie)))
        e, _ = es(["o"])
        self.lancer(e)
        self.assertEqual(PULLS, ["qwen3:8b"])

    def test_ollama_arrete_ne_casse_rien(self):
        e, sortie = es(oui=True)
        with mock.patch.object(ollama_client.Ollama, "installes", side_effect=ollama_client.OllamaError("arrêté")):
            self.lancer(e)
        self.assertIn("rien à faire", "\n".join(map(str, sortie)))

    def test_une_option_de_changement_reconfigure(self):
        INSTALLES["qwen3:8b"] = "d"
        e, _sortie = es(oui=True)
        cfg = self.lancer(
            e, niveau="reseau", sans_modeles=True, sans_ollama=True, travail=str(Path(self.t.name) / "autre")
        )
        self.assertEqual(cfg["securite"]["niveau"], "reseau")
        self.assertEqual(config.load(self.d)["securite"]["niveau"], "reseau")

    def test_reconfigurer_ne_retelecharge_pas_ce_qui_est_deja_la(self):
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

        def lancer(premiere):
            journal.append(premiere)
            horloge[0] += 10
            return next(suite)

        sortie = []
        code = cli.supervise(
            lancer, attendre=lambda s: None, horloge=lambda: horloge[0], maximum=maximum, ecrire=sortie.append
        )
        return code, journal, sortie

    def test_arret_volontaire_pas_de_relance(self):
        for voulu in (0, 130, 3221225786):
            code, journal, _ = self.lancer([voulu])
            self.assertEqual((code, journal), (0, [True]), voulu)

    def test_panne_puis_arret_propre(self):
        code, journal, sortie = self.lancer([1, 1, 0])
        self.assertEqual(code, 0)
        self.assertEqual(journal, [True, False, False], "le navigateur ne s'ouvre qu'au premier démarrage")
        self.assertTrue(any("Relance" in s for s in sortie))

    def test_boucle_de_pannes_est_stoppee(self):
        code, journal, sortie = self.lancer([1] * 20, maximum=3)
        self.assertEqual(code, 1)
        self.assertEqual(len(journal), 4)
        self.assertIn("je n'insiste pas", sortie[-1])

    def test_pannes_espacees_ne_comptent_pas_ensemble(self):
        journal, horloge, suite = [], [0.0], iter([1, 1, 1, 1, 0])

        def lancer(premiere):
            journal.append(1)
            horloge[0] += 700  # plus de 10 minutes entre deux pannes
            return next(suite)

        self.assertEqual(
            cli.supervise(
                lancer,
                attendre=lambda s: None,
                horloge=lambda: horloge[0],
                maximum=1,
                fenetre=600,
                ecrire=lambda s: None,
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

    def test_sans_source_connue_explique_quoi_faire_sans_rien_changer(self):
        faux = mock.MagicMock()  # le module « subprocess » vu par cli est remplacé : le vrai (partagé avec les autres threads) n'est jamais touché
        faux.run.side_effect = AssertionError("pas de pip sans source")
        with (
            mock.patch.object(config, "read_source", return_value=""),
            mock.patch.object(cli.update, "subprocess", faux),
        ):
            code, sortie = self.lancer("update", "--app")
        self.assertEqual(code, 0)
        self.assertIn("ne sait pas d'où", sortie)

    def test_deja_a_jour(self):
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

    def test_mise_a_jour_et_echec_de_pip(self):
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

    def test_source_github_met_a_jour_seulement_si_une_version_plus_recente_existe(self):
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
        ):  # jamais de vrai téléchargement dans un test
            code, sortie = self.lancer("update", "--app")
        self.assertEqual(code, 0, sortie)
        self.assertIn("→ 9.9.9", sortie)
        self.assertIn("SHA-256", sortie)
        recu = faux.run.call_args_list[0].args[0][-1]
        self.assertEqual(
            Path(recu).name, "lutin-9.9.9-py3-none-any.whl", "pip reçoit la roue de la dernière publication"
        )
        self.assertFalse(recu.startswith("https://"), "pip installe le fichier vérifié, pas l'adresse")

    def test_source_github_deja_a_jour_ou_sans_publication(self):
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

    def test_source_lue_dans_l_environnement_ou_le_fichier(self):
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
    """travaux, journal, sauvegarde, restaurer, bench, hors-ligne, écoute imposée : les commandes de tous les jours."""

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

    def test_travaux_ajouter_choisir_retirer(self):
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

    def test_travaux_refus(self):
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

    def test_reconfigurer_garde_les_autres_dossiers_de_travail(self):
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

    def test_journal(self):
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

    def test_sauvegarde_et_restauration(self):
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

    def test_restaurer_un_fichier_qui_n_est_pas_une_sauvegarde(self):
        faux = Path(self.t.name) / "faux.zip"
        faux.write_text("rien", encoding="utf-8")
        code, sortie = self.lancer("restaurer", str(faux), "--oui")
        self.assertEqual(code, 1)
        self.assertIn("✘", sortie)

    def test_bench_modele_absent_ou_ollama_arrete(self):
        code, sortie = self.lancer("bench", "inconnu:1b")
        self.assertEqual(code, 1)
        self.assertIn("n'est pas installé", sortie)
        with mock.patch.object(ollama_client.Ollama, "installes", side_effect=ollama_client.OllamaError("arrêté")):
            self.assertEqual(self.lancer("bench")[0], 1)

    def test_bench_enregistre_et_exporte(self):
        INSTALLES["qwen3:8b"] = "d"
        faux = {
            "message": {"role": "assistant", "content": "x"},
            "eval_count": 100,
            "eval_duration": 2_000_000_000,
            "load_duration": 1_000_000_000,
        }

        def reponse(chemin, corps=None, delai=5, methode=None):
            return {"models": [{"name": "qwen3:8b", "digest": "d"}]} if chemin == "/api/tags" else faux

        with (
            mock.patch.object(ollama_client.Ollama, "json", side_effect=reponse),
            mock.patch.object(hardware, "detect", return_value=GROS),
        ):
            code, sortie = self.lancer("bench", "qwen3:8b", "--rapide", "--exporter")
        self.assertEqual(code, 0, sortie)
        self.assertIn("50 jetons/s", sortie)
        self.assertIn('"modele": "qwen3:8b"', sortie)
        from lutin import bench as _bench

        self.assertIn("qwen3:8b", _bench.read(self.d["cache"] / "bench.json"))

    def test_hors_ligne_par_la_commande(self):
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

    def test_ecoute_imposee_seulement_hors_niveau_local(self):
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
    def test_les_scripts_powershell_se_lancent_par_irm_iex_et_en_ascii(self):
        """`irm … | iex` passe le texte par une chaîne : un BOM au début (ou un accent mal décodé) casse le bloc param(). Les scripts PowerShell restent donc en ASCII pur, sans BOM."""
        dossier = Path(__file__).resolve().parent.parent / "installateur"
        scripts = sorted(dossier.rglob("*.ps1"))
        self.assertGreaterEqual(len(scripts), 3)
        for script in scripts:
            brut = script.read_bytes()
            self.assertFalse(brut.startswith(bytes([0xEF, 0xBB, 0xBF])), "BOM au début de " + script.name)
            self.assertEqual([b for b in brut if b > 127], [], "caractère non ASCII dans " + script.name)
        self.assertIn(b"param(", (dossier / "install.ps1").read_bytes())

    def test_le_script_de_l_installateur_est_complet(self):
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


def travaux_liste():
    from lutin import workspaces as _travaux

    return _travaux.entries(config.load(config.folders()))


class ImagesDeLInstallateur(unittest.TestCase):
    """Le logo de Lutin est sur l'installateur : icône de lutin-setup-*.exe, raccourcis, désinstallation, images de l'assistant."""

    def test_les_images_existent_et_sont_citees(self):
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
    """Ce que l'installateur Windows promet, lu dans lutin.iss (la CI l'installe pour de vrai avec verifier.ps1)."""

    @classmethod
    def setUpClass(cls):
        cls.iss = (Path(__file__).resolve().parent.parent / "installateur" / "windows" / "lutin.iss").read_text(
            encoding="utf-8-sig"
        )

    def test_le_raccourci_et_la_case_finale_lancent_lutin_sans_console(self):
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

    def test_le_raccourci_terminal_reste(self):
        self.assertIn('Parameters: "chat"', self.iss)

    def test_une_mise_a_jour_purge_les_anciennes_metadonnees_de_version(self):
        base = 'Name: "{app}@@python@@Lib@@site-packages@@'.replace("@@", chr(92))
        self.assertIn(base + 'lutin-*"', self.iss)
        self.assertIn(base + 'lutin"', self.iss)

    def test_le_script_de_verification_couvre_la_mise_a_jour_par_dessus(self):
        verifier = (Path(__file__).resolve().parent.parent / "installateur" / "windows" / "verifier.ps1").read_text(
            encoding="ascii"
        )
        self.assertIn("lutin-9.9.9.dist-info", verifier)
        self.assertIn("lutin.ico", verifier)


if __name__ == "__main__":
    unittest.main()
