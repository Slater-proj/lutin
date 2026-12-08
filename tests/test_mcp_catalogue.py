"""MCP catalogue: controlled values, exact version, missing program reported, broken connector removed, real end-to-end
connection (demonstration server), the whole catalogue consistent."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-mcpcat-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import mcp, mcp_catalog  # noqa: E402

SRC = str(Path(__file__).resolve().parent.parent / "src")


def find_all(name):
    return "/usr/bin/" + name


def find_none(name):
    return None


class Catalogue(unittest.TestCase):
    def setUp(self):
        mcp.write({"serveurs": {}})

    def test_every_entry_is_complete_and_pinned(self):
        entries = mcp_catalog.load()
        self.assertGreaterEqual(len(entries), 20)
        ids = [e["id"] for e in entries]
        self.assertEqual(len(ids), len(set(ids)), "pas de doublon")
        for e in entries:
            self.assertIn(e["execution"], ("npx", "uvx", "http"), e["id"])
            for text in ("nom", "description"):
                self.assertTrue(e[text].get("fr") and e[text].get("en"), (e["id"], text, "les deux langues"))
            self.assertRegex(
                e["source"], r"^https://[^\s\"'<>]+$", "the link of the card is https and nothing else: " + e["id"]
            )
            self.assertIsInstance(e["populaire"], bool)
            self.assertIsInstance(e["en_ligne"], bool)
            for c in e.get("champs", []):
                self.assertTrue(c["libelle"].get("fr") and c["libelle"].get("en"), (e["id"], c["cle"]))
                self.assertIn(c["type"], ("dossier", "fichier", "url", "secret"))
            if e["execution"] != "http":
                self.assertRegex(e["version"], r"^\d+(\.\d+)+$", "une version exacte, jamais « latest » : " + e["id"])
                self.assertTrue(e["paquet"])
            else:
                self.assertTrue(
                    e["url"].startswith("{") or e["url"].startswith("https://"),
                    "an address typed by the person, or one fixed by the entry and secured: " + e["id"],
                )

    def test_the_command_carries_the_exact_version_and_the_full_path(self):
        folder = str(_TEMP)
        command, url, headers = mcp_catalog.build(
            mcp_catalog.entry("fichiers"), {"dossiers": folder + "\n" + folder}, find_all
        )
        self.assertEqual(command[:3], ["/usr/bin/npx", "-y", "@modelcontextprotocol/server-filesystem@2.2.0"])
        self.assertEqual(command[3:], [folder, folder])
        self.assertEqual((url, headers), ("", {}))
        command, _, _ = mcp_catalog.build(mcp_catalog.entry("git"), {"depot": folder}, find_all)
        self.assertEqual(command[:4], ["/usr/bin/uv", "tool", "run", "mcp-server-git@2026.11.4"])
        self.assertEqual(command[4:], ["--repository", folder])

    def test_values_are_controlled(self):
        e = mcp_catalog.entry("git")
        for bad in ("", "/dossier/qui/n/existe/pas/xyz", "--config=evil"):
            with self.assertRaises(ValueError, msg=bad):
                mcp_catalog.build(e, {"depot": bad}, find_all)
        with self.assertRaises(ValueError):  # a file is not a folder
            mcp_catalog.build(e, {"depot": __file__}, find_all)
        with self.assertRaises(ValueError):  # one value only for a simple field
            mcp_catalog.build(e, {"depot": str(_TEMP) + "\n" + str(_TEMP)}, find_all)
        with self.assertRaises(ValueError):  # too many folders
            mcp_catalog.build(mcp_catalog.entry("fichiers"), {"dossiers": "\n".join([str(_TEMP)] * 11)}, find_all)
        with self.assertRaises(ValueError):
            mcp_catalog.build(mcp_catalog.entry("home-assistant"), {"adresse": "ftp://x", "jeton": "t"}, find_all)
        with self.assertRaises(ValueError):  # the token is required for Home Assistant
            mcp_catalog.build(
                mcp_catalog.entry("home-assistant"), {"adresse": "http://ha.local:8123/api/mcp"}, find_all
            )

    def test_a_remote_server_takes_the_address_and_the_token_as_a_header(self):
        _, url, headers = mcp_catalog.build(
            mcp_catalog.entry("home-assistant"),
            {"adresse": "http://ha.local:8123/api/mcp", "jeton": "abc"},
            find_none,
        )
        self.assertEqual((url, headers), ("http://ha.local:8123/api/mcp", {"Authorization": "Bearer abc"}))
        _, url, headers = mcp_catalog.build(
            mcp_catalog.entry("n8n"), {"adresse": "https://n8n.exemple.fr/mcp/x"}, find_none
        )
        self.assertEqual(headers, {}, "le jeton de n8n est facultatif : sans jeton, pas d'en-tête")

    def test_a_missing_program_is_reported_with_what_to_do(self):
        entries = {e["id"]: e for e in mcp_catalog.entries(find_none)}
        self.assertIn("Node.js", entries["fichiers"]["manque"])
        self.assertIn("uv", entries["pages-web"]["manque"])
        self.assertEqual(entries["home-assistant"]["manque"], "", "un serveur distant n'a besoin d'aucun programme")
        self.assertIn("Lutin installera", entries["pages-web"]["manque"])
        self.assertEqual(entries["pages-web"]["outil"], "uv")
        self.assertEqual(entries["fichiers"]["outil"], "node")

    def test_the_missing_program_is_installed_on_the_way_after_the_values_are_checked(self):
        installed = []

        def offline(name):
            installed.append(name)
            raise ValueError("Mode hors ligne")

        with self.assertRaises(ValueError) as e:
            mcp_catalog.install("pages-web", {}, find_none, offline)
        self.assertEqual(installed, ["uv"], "uv est installé par Lutin au passage")
        self.assertIn("hors ligne", str(e.exception))
        self.assertEqual(mcp.read()["serveurs"], {}, "rien n'est resté")
        installed.clear()
        with self.assertRaises(ValueError):  # a wrong input: nothing is downloaded
            mcp_catalog.install("git", {"depot": "/n/existe/pas"}, find_none, offline)
        self.assertEqual(installed, [])

    def test_a_connector_that_does_not_answer_is_removed(self):
        with self.assertRaises(ValueError) as e:
            mcp_catalog.install("pages-web", {}, lambda nom: sys.executable.replace("python", "programme-introuvable"))
        self.assertIn("pas été branché", str(e.exception))
        self.assertEqual(mcp.read()["serveurs"], {}, "un connecteur cassé ne reste pas dans la liste")

    def test_real_end_to_end_connection_with_the_demonstration_server(self):
        """A catalogue entry launched for real: Lutin's demonstration server plays the part of the npx/uvx server."""
        entry = {
            "id": "demo",
            "nom": {"fr": "Démo", "en": "Demo"},
            "execution": "uvx",
            "paquet": "lutin.mcp_demo",
            "version": "1",
            "champs": [],
            "arguments": [],
            "description": {"fr": "x", "en": "x"},
        }
        before = (mcp_catalog.load, mcp_catalog.program)
        mcp_catalog.load = lambda: [entry]
        mcp_catalog.program = lambda execution, chercher=None: sys.executable
        original = mcp_catalog.build

        def build_fake(e, saisie, chercher=None):
            _commande, url, headers = original(e, saisie, chercher)
            # the server gets the minimal environment (V2 F-7): a launcher finds the source tree
            return (
                [sys.executable, str(Path(__file__).resolve().parent / "fixtures" / "mcp_demo_launcher.py")],
                url,
                headers,
            )

        mcp_catalog.build = build_fake
        try:
            mcp.write({"serveurs": {}})
            r = mcp_catalog.install("demo", {})
            self.assertGreaterEqual(r["outils"], 1)
            server = mcp.read()["serveurs"][r["id"]]
            self.assertEqual(server["catalogue"], "demo")
            self.assertTrue(server["lecture_seule"], "reste en lecture seule")
            reading = [n for n, o in server["outils"].items() if o["lecture"]]
            self.assertEqual(r["autorises"], len(reading))
            self.assertTrue(
                all(server["outils"][n]["autorise"] == server["outils"][n]["lecture"] for n in server["outils"]),
                "seuls les outils en lecture sont autorisés d'emblée",
            )
            with self.assertRaises(ValueError) as e:
                mcp_catalog.install("demo", {})
            self.assertIn("déjà", str(e.exception))
            self.assertTrue(mcp_catalog.entries()[0]["installe"])
            mcp.close()
        finally:
            mcp_catalog.load, mcp_catalog.program = before
            mcp_catalog.build = original

    def test_the_catalogue_file_is_valid_json(self):
        self.assertEqual(json.loads(mcp_catalog.FILE.read_text(encoding="utf-8"))["version"], 1)


if __name__ == "__main__":
    unittest.main()
