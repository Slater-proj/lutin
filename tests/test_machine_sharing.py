"""Sharing between machines: conversations (in yellow in the list), skills and memory imported on request, with the agreement
of the owner of the lent machine; and the Docker bug of the models downloaded for llama.cpp."""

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

from lutin import core as A  # noqa: E402
from lutin import machines, engines, memory_store, storage  # noqa: E402
from lutin import llamacpp_engine as llamacpp  # noqa: E402
import quiet_node  # noqa: E402  (what a node reads of this computer, replaced)


class DownloadedModelsUnderDocker(unittest.TestCase):
    """The bug: under Docker, `partages()` always returned {}: a model downloaded for llama.cpp never appeared."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-docker-mod-"))
        self.before = dict(engines.CONTEXT)
        engines.CONTEXT.update(
            donnees=lambda: self.tmp,
            en_docker=lambda: True,
            hors_ligne=lambda: False,
            dossier_ollama=lambda: self.tmp / "ollama-autre",
        )
        self.addCleanup(lambda: (engines.CONTEXT.clear(), engines.CONTEXT.update(self.before)))
        llamacpp.SHARED_CACHE.clear()
        self.engine = llamacpp.LlamaCppEngine()
        self.library = self.tmp / "bibliotheque"

    def test_lutin_models_are_listed_under_docker_not_ollama_ones(self):
        read_dirs = []

        def read(folder):
            read_dirs.append(Path(folder) if folder else None)
            return {"qwen3:8b": {"fichier": Path(folder) / "blob", "taille": 5_000_000_000, "projecteur": None}}

        with (
            mock.patch.object(self.engine, "library", lambda: self.library),
            mock.patch("lutin.ollama_shared_models.read_shared", read),
        ):
            shared = self.engine.shared()
        self.assertEqual(list(shared), ["qwen3:8b"])
        self.assertEqual(shared["qwen3:8b"]["origine"], "lutin")
        self.assertEqual(
            read_dirs,
            [self.library],
            "sous Docker, le dossier d'Ollama (un autre conteneur) n'est pas lu ; la bibliothèque de Lutin, si",
        )

    def test_downloaded_model_appears_in_the_installed_list(self):
        with (
            mock.patch.object(self.engine, "library", lambda: self.library),
            mock.patch(
                "lutin.ollama_shared_models.read_shared",
                lambda d: {"granite4:3b": {"fichier": Path(d) / "b", "taille": 2_000_000_000, "projecteur": None}},
            ),
        ):
            m = self.engine.models()
        self.assertIn("granite4:3b", m["installes"])
        self.assertEqual(m["tailles"]["granite4:3b"], 2_000_000_000)

    def test_outside_docker_nothing_changes_and_an_external_server_has_no_local_model(self):
        engines.CONTEXT["en_docker"] = lambda: False
        read_dirs = []
        with (
            mock.patch.object(self.engine, "library", lambda: self.library),
            mock.patch("lutin.ollama_shared_models.read_shared", lambda d: read_dirs.append(d) or {}),
        ):
            llamacpp.SHARED_CACHE.clear()
            self.engine.shared()
        self.assertEqual(len(read_dirs), 2, "hors Docker : le dossier d'Ollama ET la bibliothèque")
        with mock.patch.object(self.engine, "is_external", lambda: True):
            self.assertEqual(self.engine.shared(), {})


class Base(unittest.TestCase):
    def setUp(self):
        quiet_node.quiet(self)
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-partage-t-"))
        machines.state.FOLDER = self.tmp
        for store in (machines.REGISTRY, machines.CONVERSATIONS, machines.REMOTES):
            store.update(t=0.0)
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


class NodeRights(Base):
    def test_nothing_is_shared_by_default_and_each_right_is_given_and_withdrawn(self):
        self.assertEqual(machines.node_rights(), {"skills": False, "memoire": False})
        machines.node_right("skills", True)
        self.assertEqual(machines.node_rights()["skills"], True)
        self.assertTrue(machines.node_view()["droits"]["skills"])
        machines.node_right("skills", False)
        self.assertFalse(machines.node_rights()["skills"])
        with self.assertRaises(ValueError):
            machines.node_right("tout", True)

    def test_without_right_the_node_refuses(self):
        for kind in ("conversations", "skills", "skill", "memoire"):
            with self.assertRaises(PermissionError, msg=kind):
                machines.node_share(kind, {"id": "0" * 8, "nom": "x.md"})
        with self.assertRaises(ValueError):
            machines.node_share("autre-chose", {})

    def test_the_right_opens_only_what_is_ticked(self):
        machines.node_right("memoire", True)
        with mock.patch.object(A, "read_memory", lambda nom: "texte " + nom):
            r = machines.node_share("memoire", {})
        self.assertEqual(r["memoire"]["MEMOIRE.md"], "texte MEMOIRE.md")
        with self.assertRaises(PermissionError):
            machines.node_share("skills", {})


class ImportSkillsAndMemory(Base):
    def setUp(self):
        super().setUp()
        # these tests read and write MEMOIRE.md as 1.x does, before M-4; after it see the test of the store just below
        patch = mock.patch.object(storage, "_memory_in_store", lambda: False)
        patch.start()
        self.addCleanup(patch.stop)

    def test_after_m4_the_notes_of_another_machine_become_memories_with_their_origin(self):
        added = []

        def add(text, **how):
            if "jeton" in text:
                raise ValueError("a secret")
            added.append((text, how["author"], how["source"]))

        def no_file(name, text):
            raise AssertionError("after M-4 the notes go to the store, MEMOIRE.md is its export")

        stock = {"MEMOIRE.md": "## Notes de l'assistant\n- 2026-10-01 : J'aime le café", "CONTEXTE.md": "Mon profil"}
        remote = "- 2026-10-01 : J'aime le café\n- 2026-11-01 : Mini PC sous Debian\n- 2026-11-02 : le jeton est là"
        with (
            self.fake_share({"memoire": {"memoire": {"MEMOIRE.md": remote, "CONTEXTE.md": ""}}}),
            mock.patch.object(storage, "_memory_in_store", lambda: True),
            mock.patch.object(memory_store, "add", add),
            mock.patch.object(A, "read_memory", lambda n: stock[n]),
            mock.patch.object(A, "write_memory", no_file),
        ):
            r = machines.import_memory(self.m["id"])
        self.assertEqual(added, [("Mini PC sous Debian", "import", "machine:Gaming PC")])
        self.assertEqual(r["notes_ajoutees"], 1, "the refused note is not counted as added")

    def fake_share(self, replies):
        def ask(m, kind, **body):
            r = replies[kind]
            return r(body) if callable(r) else r

        return mock.patch.object(machines.sharing, "request_share", ask)

    def test_the_remote_list_shows_only_the_machines_that_can_be_driven(self):
        machines.LAST_STATE[self.m["id"]] = "operationnel"  # the machine answers: its lists are offered
        machines.PROBES[self.m["id"]] = (machines.time.monotonic(), {}, "")  # ... and has just answered
        replies = {"conversations": {"conversations": [{"id": "e" * 8, "titre": "T", "maj": "m", "messages": 3}]}}
        with (
            self.fake_share(replies),
            mock.patch.object(
                machines.probing,
                "probe",
                lambda m, model="", *a, **kw: {
                    "etat": "operationnel",
                    "detail": "",
                    "modeles": [],
                    "agir": {"piloter": True},
                },
            ),
        ):
            conversations = machines.remote_conversations(wait=True)
        self.assertEqual([(c["id"], c["machine_nom"]) for c in conversations], [("e" * 8, "Gaming PC")])
        machines.CONVERSATIONS.update(t=0.0, v=[])
        with (
            self.fake_share(replies),
            mock.patch.object(
                machines.probing,
                "probe",
                lambda m, model="", *a, **kw: {
                    "etat": "operationnel",
                    "detail": "",
                    "modeles": [],
                    "agir": {"piloter": False},
                },
            ),
        ):
            self.assertEqual(machines.remote_conversations(wait=True), [])

    def test_importing_skills_both_sets_add_up_without_overwriting_anything(self):
        written = {}
        local = {"local.md": "à moi", "commun.md": "version d'ici"}

        def read(name):
            if name not in local:
                raise FileNotFoundError(name)
            return local[name]

        def write(name, text):
            local[name] = text
            written[name] = text

        replies = {
            "skills": {"skills": [{"nom": "distant.md", "titre": "D"}, {"nom": "commun.md", "titre": "C"}]},
            "skill": lambda c: {"nom": c["nom"], "texte": "version de là-bas " + c["nom"]},
        }
        with (
            self.fake_share(replies),
            mock.patch.object(A, "read_skill", read),
            mock.patch.object(A, "write_skill", write),
        ):
            r = machines.import_skills(self.m["id"])
        self.assertEqual(r, {"ajoutes": 1, "mis_a_jour": 0, "deja_la": 1})
        self.assertEqual(written, {"distant.md": "version de là-bas distant.md"})
        self.assertEqual(local["commun.md"], "version d'ici", "un skill qui existe ici n'est jamais écrasé")
        # the original changed and the copy did not: update
        replies["skill"] = lambda c: {"nom": c["nom"], "texte": "nouvelle version " + c["nom"]}
        with (
            self.fake_share(replies),
            mock.patch.object(A, "read_skill", read),
            mock.patch.object(A, "write_skill", write),
        ):
            r = machines.import_skills(self.m["id"])
        self.assertEqual((r["ajoutes"], r["mis_a_jour"], local["distant.md"]), (0, 1, "nouvelle version distant.md"))
        # the copy was edited here: no more update
        local["distant.md"] = "retouché ici"
        replies["skill"] = lambda c: {"nom": c["nom"], "texte": "encore une version " + c["nom"]}
        with (
            self.fake_share(replies),
            mock.patch.object(A, "read_skill", read),
            mock.patch.object(A, "write_skill", write),
        ):
            machines.import_skills(self.m["id"])
        self.assertEqual(local["distant.md"], "retouché ici")

    def test_importing_memory_adds_the_missing_notes_under_a_heading(self):
        stock = {"MEMOIRE.md": "- J'aime le café\n- Projet Lutin", "CONTEXTE.md": ""}
        replies = {
            "memoire": {
                "memoire": {
                    "MEMOIRE.md": "# Titre\n- J'aime le café\n- Je travaille sur Lutin\n- Mini PC sous Debian",
                    "CONTEXTE.md": "Profil de là-bas",
                }
            }
        }
        written = {}
        with (
            self.fake_share(replies),
            mock.patch.object(A, "read_memory", lambda n: stock[n]),
            mock.patch.object(A, "write_memory", lambda n, t: written.update({n: t})),
        ):
            r = machines.import_memory(self.m["id"])
        self.assertEqual((r["notes_ajoutees"], r["profil_copie"]), (2, True))
        self.assertIn("Depuis Gaming PC", written["MEMOIRE.md"])
        self.assertIn("Mini PC sous Debian", written["MEMOIRE.md"])
        self.assertEqual(written["MEMOIRE.md"].count("café"), 1, "une note déjà là n'est pas dupliquée")
        self.assertEqual(written["CONTEXTE.md"], "Profil de là-bas")

    def test_a_full_memory_is_not_cut_and_what_is_ignored_is_said(self):
        """Before: (local + notes)[-59000:] silently dropped the START of the local file (its decisions). Now only what fits is
        added, the local file stays intact, and the number of ignored notes is reported."""
        local = "# Décisions\n- DECISION-FIXE\n" + "".join(
            "- ancienne note %04d %s\n" % (i, "x" * 50) for i in range(700)
        )
        remote = "\n".join("- note venue de là-bas numéro %04d %s" % (i, "y" * 60) for i in range(300))
        stock, written = {"MEMOIRE.md": local, "CONTEXTE.md": ""}, {}
        with (
            self.fake_share({"memoire": {"memoire": {"MEMOIRE.md": remote, "CONTEXTE.md": "c" * 70000}}}),
            mock.patch.object(A, "read_memory", lambda n: stock[n]),
            mock.patch.object(A, "write_memory", lambda n, t: written.update({n: t})),
        ):
            r = machines.import_memory(self.m["id"])
        self.assertLessEqual(len(written["MEMOIRE.md"]), machines.MEMORY_LIMIT)
        self.assertTrue(
            written["MEMOIRE.md"].startswith("# Décisions\n- DECISION-FIXE"), "le début du fichier local est intact"
        )
        self.assertGreater(r["notes_ignorees"], 0)
        self.assertEqual(r["notes_ajoutees"] + r["notes_ignorees"], 300)
        self.assertTrue(r["profil_coupe"])
        self.assertEqual(len(written["CONTEXTE.md"]), machines.MEMORY_LIMIT)

    def test_an_existing_profile_is_not_overwritten(self):
        stock = {"MEMOIRE.md": "", "CONTEXTE.md": "Mon profil"}
        written = {}
        with (
            self.fake_share({"memoire": {"memoire": {"MEMOIRE.md": "", "CONTEXTE.md": "Autre profil"}}}),
            mock.patch.object(A, "read_memory", lambda n: stock[n]),
            mock.patch.object(A, "write_memory", lambda n, t: written.update({n: t})),
        ):
            r = machines.import_memory(self.m["id"])
        self.assertEqual((r["notes_ajoutees"], r["profil_copie"], written), (0, False, {}))

    def test_node_refusal_gives_a_clear_message(self):
        error = urllib.error.HTTPError("http://x", 403, "interdit", {}, None)
        with mock.patch.object(machines.client, "_json", side_effect=error), self.assertRaises(ValueError) as e:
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
        from lutin import security

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]
        cls.before = A.SECURITY
        A.SECURITY = security.Security(niveau=security.LOCAL)

    @classmethod
    def tearDownClass(cls):
        A.SECURITY = cls.before
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = dict({"Host": "127.0.0.1:%d" % self.port, "X-Token": A.TOKEN}, **(headers or {}))
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        text = r.read().decode("utf-8")
        conn.close()
        return r.status, json.loads(text) if text else {}

    def test_the_node_shares_only_with_a_valid_token_and_a_ticked_right(self):
        machines.node_enable(True)
        code = machines.node_new_code()
        # a real node token, obtained by exchanging the code
        token = machines.node_exchange(code["code"], "Mini PC")["jeton"]
        headers = {"X-Noeud": token}
        self.assertEqual(
            self.call("POST", "/api/noeud/partage", {"genre": "skills"}, {"X-Token": "faux", "X-Noeud": "faux"})[0],
            401,
        )
        self.assertEqual(
            self.call("POST", "/api/noeud/partage", {"genre": "skills"}, headers)[0], 403, "pas coché : refusé"
        )
        machines.node_right("skills", True)
        with mock.patch.object(A, "list_skills", lambda: [("a.md", "Titre A")]):
            status, r = self.call("POST", "/api/noeud/partage", {"genre": "skills"}, headers)
        self.assertEqual((status, r["skills"]), (200, [{"nom": "a.md", "titre": "Titre A"}]))
        self.assertEqual(
            self.call("POST", "/api/noeud/partage", {"genre": "conversations"}, headers)[0],
            403,
            "seul ce qui est coché est ouvert (piloter n'est pas coché)",
        )
        self.assertEqual(self.call("POST", "/api/noeud/partage", {"genre": "inconnu"}, headers)[0], 400)

    def test_the_right_is_given_only_from_this_machine(self):
        status, _r = self.call("PATCH", "/api/v1/node/permissions", {"shares": {"memory": True}})
        self.assertEqual(status, 200)
        self.assertTrue(machines.node_rights()["memoire"])
        self.assertEqual(self.call("PATCH", "/api/v1/node/permissions", {"shares": {"nimporte": True}})[0], 400)
        self.assertTrue(self.call("GET", "/api/v1/node")[1]["shares"]["memory"])


if __name__ == "__main__":
    unittest.main()
