"""Partage entre machines : conversations (en jaune dans la liste), skills et mémoire importés à la demande, avec l'accord du propriétaire de la machine prêtée ; et le bug Docker des modèles téléchargés pour llama.cpp."""

import http.client
import json
import os
import tempfile
import threading
import unittest
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-partage-m-"))
for cle, valeur in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(cle, valeur)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402
from lutin import machines, engines  # noqa: E402
from lutin import llamacpp_engine as ml  # noqa: E402
import quiet_node  # noqa: E402  (what a node reads of this computer, replaced)


def faux_blob(dossier, modele_nom="qwen3", tag="8b"):
    """Un modèle rangé comme Ollama le fait (manifeste + morceau), que Lutin lit pour llama.cpp."""
    (dossier / "blobs").mkdir(parents=True, exist_ok=True)
    return dossier


class ModelesTelechargesSousDocker(unittest.TestCase):
    """Le bug : sous Docker, `partages()` rendait toujours {} : un modèle téléchargé pour llama.cpp n'apparaissait jamais."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-docker-mod-"))
        self.avant = dict(engines.CONTEXT)
        engines.CONTEXT.update(
            donnees=lambda: self.tmp,
            en_docker=lambda: True,
            hors_ligne=lambda: False,
            dossier_ollama=lambda: self.tmp / "ollama-autre",
        )
        self.addCleanup(lambda: (engines.CONTEXT.clear(), engines.CONTEXT.update(self.avant)))
        ml.SHARED_CACHE.clear()
        self.mo = ml.LlamaCppEngine()
        self.lib = self.tmp / "bibliotheque"

    def test_les_modeles_de_lutin_sont_listes_sous_docker_pas_ceux_d_ollama(self):
        lus = []

        def lire(dossier):
            lus.append(Path(dossier) if dossier else None)
            return {"qwen3:8b": {"fichier": Path(dossier) / "blob", "taille": 5_000_000_000, "projecteur": None}}

        with (
            mock.patch.object(self.mo, "bibliotheque", lambda: self.lib),
            mock.patch("lutin.ollama_shared_models.read_shared", lire),
        ):
            communs = self.mo.partages()
        self.assertEqual(list(communs), ["qwen3:8b"])
        self.assertEqual(communs["qwen3:8b"]["origine"], "lutin")
        self.assertEqual(
            lus,
            [self.lib],
            "sous Docker, le dossier d'Ollama (un autre conteneur) n'est pas lu ; la bibliothèque de Lutin, si",
        )

    def test_le_modele_telecharge_apparait_dans_la_liste_des_modeles_installes(self):
        with (
            mock.patch.object(self.mo, "bibliotheque", lambda: self.lib),
            mock.patch(
                "lutin.ollama_shared_models.read_shared",
                lambda d: {"granite4:3b": {"fichier": Path(d) / "b", "taille": 2_000_000_000, "projecteur": None}},
            ),
        ):
            m = self.mo.modeles()
        self.assertIn("granite4:3b", m["installes"])
        self.assertEqual(m["tailles"]["granite4:3b"], 2_000_000_000)

    def test_hors_docker_rien_ne_change_et_un_serveur_externe_n_a_pas_de_modele_local(self):
        engines.CONTEXT["en_docker"] = lambda: False
        lus = []
        with (
            mock.patch.object(self.mo, "bibliotheque", lambda: self.lib),
            mock.patch("lutin.ollama_shared_models.read_shared", lambda d: lus.append(d) or {}),
        ):
            ml.SHARED_CACHE.clear()
            self.mo.partages()
        self.assertEqual(len(lus), 2, "hors Docker : le dossier d'Ollama ET la bibliothèque")
        with mock.patch.object(self.mo, "externe", lambda: True):
            self.assertEqual(self.mo.partages(), {})


class Base(unittest.TestCase):
    def setUp(self):
        quiet_node.quiet(self)
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-partage-t-"))
        machines.state.FOLDER = self.tmp
        for c in (machines.REGISTRY, machines.CONVERSATIONS, machines.REMOTES):
            c.update(t=0.0)
        machines.PROBES.clear()
        self.addCleanup(setattr, machines, "DOSSIER", None)
        self.m = {
            "id": "c" * 32,
            "nom": "Gaming PC",
            "adresse": "http://192.168.1.20:8777",
            "jeton": "t",
            "mac": "",
            "ajoutee": "x",
        }
        machines._write_registry([self.m])


class DroitsDuNoeud(Base):
    def test_rien_n_est_partage_par_defaut_et_chaque_droit_se_donne_et_se_retire(self):
        self.assertEqual(machines.node_rights(), {"skills": False, "memoire": False})
        machines.node_right("skills", True)
        self.assertEqual(machines.node_rights()["skills"], True)
        self.assertTrue(machines.node_view()["droits"]["skills"])
        machines.node_right("skills", False)
        self.assertFalse(machines.node_rights()["skills"])
        with self.assertRaises(ValueError):
            machines.node_right("tout", True)

    def test_sans_droit_le_noeud_refuse(self):
        for genre in ("conversations", "skills", "skill", "memoire"):
            with self.assertRaises(PermissionError, msg=genre):
                machines.node_share(genre, {"id": "0" * 8, "nom": "x.md"})
        with self.assertRaises(ValueError):
            machines.node_share("autre-chose", {})

    def test_le_droit_ouvre_seulement_ce_qui_est_coche(self):
        machines.node_right("memoire", True)
        with mock.patch.object(A, "read_memory", lambda nom: "texte " + nom):
            r = machines.node_share("memoire", {})
        self.assertEqual(r["memoire"]["MEMOIRE.md"], "texte MEMOIRE.md")
        with self.assertRaises(PermissionError):
            machines.node_share("skills", {})


class ImporterSkillsEtMemoire(Base):
    def faux_partage(self, reponses):
        def demander(m, genre, **corps):
            r = reponses[genre]
            return r(corps) if callable(r) else r

        return mock.patch.object(machines.sharing, "request_share", demander)

    def test_la_liste_distante_ne_montre_que_les_machines_qui_se_laissent_piloter(self):
        machines.LAST_STATE[self.m["id"]] = "operationnel"  # la machine répond : ses listes sont proposées
        machines.PROBES[self.m["id"]] = (machines.time.monotonic(), {}, "")  # ... et vient de répondre
        reponses = {"conversations": {"conversations": [{"id": "e" * 8, "titre": "T", "maj": "m", "messages": 3}]}}
        with (
            self.faux_partage(reponses),
            mock.patch.object(
                machines.probing,
                "probe",
                lambda m, modele="", *a, **kw: {
                    "etat": "operationnel",
                    "detail": "",
                    "modeles": [],
                    "agir": {"piloter": True},
                },
            ),
        ):
            conversations = machines.remote_conversations(attente=True)
        self.assertEqual([(c["id"], c["machine_nom"]) for c in conversations], [("e" * 8, "Gaming PC")])
        machines.CONVERSATIONS.update(t=0.0, v=[])
        with (
            self.faux_partage(reponses),
            mock.patch.object(
                machines.probing,
                "probe",
                lambda m, modele="", *a, **kw: {
                    "etat": "operationnel",
                    "detail": "",
                    "modeles": [],
                    "agir": {"piloter": False},
                },
            ),
        ):
            self.assertEqual(machines.remote_conversations(attente=True), [])

    def test_importer_les_skills_les_deux_jeux_se_cumulent_sans_rien_ecraser(self):
        ecrits = {}
        locaux = {"local.md": "à moi", "commun.md": "version d'ici"}

        def lire(nom):
            if nom not in locaux:
                raise FileNotFoundError(nom)
            return locaux[nom]

        def ecrire(nom, texte):
            locaux[nom] = texte
            ecrits[nom] = texte

        reponses = {
            "skills": {"skills": [{"nom": "distant.md", "titre": "D"}, {"nom": "commun.md", "titre": "C"}]},
            "skill": lambda c: {"nom": c["nom"], "texte": "version de là-bas " + c["nom"]},
        }
        with (
            self.faux_partage(reponses),
            mock.patch.object(A, "read_skill", lire),
            mock.patch.object(A, "write_skill", ecrire),
        ):
            r = machines.import_skills(self.m["id"])
        self.assertEqual(r, {"ajoutes": 1, "mis_a_jour": 0, "deja_la": 1})
        self.assertEqual(ecrits, {"distant.md": "version de là-bas distant.md"})
        self.assertEqual(locaux["commun.md"], "version d'ici", "un skill qui existe ici n'est jamais écrasé")
        # l'original a changé et la copie n'a pas bougé : mise à jour
        reponses["skill"] = lambda c: {"nom": c["nom"], "texte": "nouvelle version " + c["nom"]}
        with (
            self.faux_partage(reponses),
            mock.patch.object(A, "read_skill", lire),
            mock.patch.object(A, "write_skill", ecrire),
        ):
            r = machines.import_skills(self.m["id"])
        self.assertEqual((r["ajoutes"], r["mis_a_jour"], locaux["distant.md"]), (0, 1, "nouvelle version distant.md"))
        # la copie a été retouchée ici : plus de mise à jour
        locaux["distant.md"] = "retouché ici"
        reponses["skill"] = lambda c: {"nom": c["nom"], "texte": "encore une version " + c["nom"]}
        with (
            self.faux_partage(reponses),
            mock.patch.object(A, "read_skill", lire),
            mock.patch.object(A, "write_skill", ecrire),
        ):
            machines.import_skills(self.m["id"])
        self.assertEqual(locaux["distant.md"], "retouché ici")

    def test_importer_la_memoire_ajoute_les_notes_manquantes_sous_un_titre(self):
        stock = {"MEMOIRE.md": "- J'aime le café\n- Projet Lutin", "CONTEXTE.md": ""}
        reponses = {
            "memoire": {
                "memoire": {
                    "MEMOIRE.md": "# Titre\n- J'aime le café\n- Je travaille sur Lutin\n- Mini PC sous Debian",
                    "CONTEXTE.md": "Profil de là-bas",
                }
            }
        }
        ecrits = {}
        with (
            self.faux_partage(reponses),
            mock.patch.object(A, "read_memory", lambda n: stock[n]),
            mock.patch.object(A, "write_memory", lambda n, t: ecrits.update({n: t})),
        ):
            r = machines.import_memory(self.m["id"])
        self.assertEqual((r["notes_ajoutees"], r["profil_copie"]), (2, True))
        self.assertIn("Depuis Gaming PC", ecrits["MEMOIRE.md"])
        self.assertIn("Mini PC sous Debian", ecrits["MEMOIRE.md"])
        self.assertEqual(ecrits["MEMOIRE.md"].count("café"), 1, "une note déjà là n'est pas dupliquée")
        self.assertEqual(ecrits["CONTEXTE.md"], "Profil de là-bas")

    def test_une_memoire_pleine_n_est_pas_rognee_et_ce_qui_est_ignore_est_dit(self):
        """Avant : (local + notes)[-59000:] jetait le DÉBUT du fichier local (ses décisions) en silence. Maintenant : on n'ajoute que ce qui tient, le local reste intact, et on dit combien de notes sont ignorées."""
        local = "# Décisions\n- DECISION-FIXE\n" + "".join(
            "- ancienne note %04d %s\n" % (i, "x" * 50) for i in range(700)
        )
        distantes = "\n".join("- note venue de là-bas numéro %04d %s" % (i, "y" * 60) for i in range(300))
        stock, ecrits = {"MEMOIRE.md": local, "CONTEXTE.md": ""}, {}
        with (
            self.faux_partage({"memoire": {"memoire": {"MEMOIRE.md": distantes, "CONTEXTE.md": "c" * 70000}}}),
            mock.patch.object(A, "read_memory", lambda n: stock[n]),
            mock.patch.object(A, "write_memory", lambda n, t: ecrits.update({n: t})),
        ):
            r = machines.import_memory(self.m["id"])
        self.assertLessEqual(len(ecrits["MEMOIRE.md"]), machines.MEMORY_LIMIT)
        self.assertTrue(
            ecrits["MEMOIRE.md"].startswith("# Décisions\n- DECISION-FIXE"), "le début du fichier local est intact"
        )
        self.assertGreater(r["notes_ignorees"], 0)
        self.assertEqual(r["notes_ajoutees"] + r["notes_ignorees"], 300)
        self.assertTrue(r["profil_coupe"])
        self.assertEqual(len(ecrits["CONTEXTE.md"]), machines.MEMORY_LIMIT)

    def test_le_profil_existant_n_est_pas_ecrase(self):
        stock = {"MEMOIRE.md": "", "CONTEXTE.md": "Mon profil"}
        ecrits = {}
        with (
            self.faux_partage({"memoire": {"memoire": {"MEMOIRE.md": "", "CONTEXTE.md": "Autre profil"}}}),
            mock.patch.object(A, "read_memory", lambda n: stock[n]),
            mock.patch.object(A, "write_memory", lambda n, t: ecrits.update({n: t})),
        ):
            r = machines.import_memory(self.m["id"])
        self.assertEqual((r["notes_ajoutees"], r["profil_copie"], ecrits), (0, False, {}))

    def test_refus_du_noeud_message_clair(self):
        erreur = urllib.error.HTTPError("http://x", 403, "interdit", {}, None)
        with mock.patch.object(machines.client, "_json", side_effect=erreur), self.assertRaises(ValueError) as e:
            machines.request_share(self.m, "skills")
        self.assertIn("ne partage pas cela", str(e.exception))
        with (
            mock.patch.object(machines.client, "_json", side_effect=urllib.error.URLError("hors réseau")),
            self.assertRaises(ValueError) as e,
        ):
            machines.request_share(self.m, "skills")
        self.assertIn("Impossible de joindre", str(e.exception))


class Api(Base):
    @classmethod
    def setUpClass(cls):
        from lutin import security as S

        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.port = cls.serveur.server_address[1]
        cls.avant = A.SECURITY
        A.SECURITY = S.Security(niveau=S.LOCAL)

    @classmethod
    def tearDownClass(cls):
        A.SECURITY = cls.avant
        cls.serveur.shutdown()

    def appel(self, methode, chemin, corps=None, en_tetes=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = dict({"Host": "127.0.0.1:%d" % self.port, "X-Token": A.TOKEN}, **(en_tetes or {}))
        donnees = json.dumps(corps).encode() if corps is not None else None
        if donnees:
            h["Content-Type"] = "application/json"
        c.request(methode, chemin, body=donnees, headers=h)
        r = c.getresponse()
        texte = r.read().decode("utf-8")
        c.close()
        return r.status, json.loads(texte) if texte else {}

    def test_le_noeud_ne_partage_qu_avec_un_jeton_valide_et_un_droit_coche(self):
        machines.node_enable(True)
        code = machines.node_new_code()
        # un jeton de nœud réel, obtenu par l'échange du code
        jeton = machines.node_exchange(code["code"], "Mini PC")["jeton"]
        entetes = {"X-Noeud": jeton}
        self.assertEqual(
            self.appel("POST", "/api/noeud/partage", {"genre": "skills"}, {"X-Token": "faux", "X-Noeud": "faux"})[0],
            401,
        )
        self.assertEqual(
            self.appel("POST", "/api/noeud/partage", {"genre": "skills"}, entetes)[0], 403, "pas coché : refusé"
        )
        machines.node_right("skills", True)
        with mock.patch.object(A, "list_skills", lambda: [("a.md", "Titre A")]):
            statut, r = self.appel("POST", "/api/noeud/partage", {"genre": "skills"}, entetes)
        self.assertEqual((statut, r["skills"]), (200, [{"nom": "a.md", "titre": "Titre A"}]))
        self.assertEqual(
            self.appel("POST", "/api/noeud/partage", {"genre": "conversations"}, entetes)[0],
            403,
            "seul ce qui est coché est ouvert (piloter n'est pas coché)",
        )
        self.assertEqual(self.appel("POST", "/api/noeud/partage", {"genre": "inconnu"}, entetes)[0], 400)

    def test_le_droit_ne_se_donne_que_depuis_cette_machine(self):
        statut, _r = self.appel("PATCH", "/api/v1/node/permissions", {"shares": {"memory": True}})
        self.assertEqual(statut, 200)
        self.assertTrue(machines.node_rights()["memoire"])
        self.assertEqual(self.appel("PATCH", "/api/v1/node/permissions", {"shares": {"nimporte": True}})[0], 400)
        self.assertTrue(self.appel("GET", "/api/v1/node")[1]["shares"]["memory"])


if __name__ == "__main__":
    unittest.main()
