"""The entries of the connector catalogue: each one is well formed and runs only the package it says it runs, a secret goes to the environment (never to the
command line), and an installed connector keeps what it needs. See test_mcp_catalogue.py for the install flow itself."""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-mcpent-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import mcp, mcp_catalog  # noqa: E402


def find_all(name):
    return "/usr/bin/" + name


def find_none(name):
    return None


# What each entry runs, checked by hand against the registries (npm, PyPI) and the vendors' pages on 2026-12-07: the package that a
# page names is the package published under that name. Adding or changing an entry means looking at its publication first, then
# writing it here: a catalogue that quietly ran another package would run somebody else's code on this machine.
PUBLISHED = {
    "fichiers": ("npx", "@modelcontextprotocol/server-filesystem"),
    "pages-web": ("uvx", "mcp-server-fetch"),
    "git": ("uvx", "mcp-server-git"),
    "heure": ("uvx", "mcp-server-time"),
    "memoire-graphe": ("npx", "@modelcontextprotocol/server-memory"),
    "raisonnement": ("npx", "@modelcontextprotocol/server-sequential-thinking"),
    "sqlite": ("uvx", "mcp-server-sqlite"),
    "home-assistant": ("http", ""),
    "n8n": ("http", ""),
    "github": ("http", ""),
    "playwright": ("npx", "@playwright/mcp"),
    "context7": ("npx", "@upstash/context7-mcp"),
    "chrome-devtools": ("npx", "chrome-devtools-mcp"),
    "brave-search": ("npx", "@brave/brave-search-mcp-server"),
    "notion": ("npx", "@notionhq/notion-mcp-server"),
    "figma": ("npx", "figma-developer-mcp"),
    "excel": ("uvx", "excel-mcp-server"),
    "duckdb": ("uvx", "mcp-server-duckdb"),
    "postgres": ("uvx", "postgres-mcp"),
    "wikipedia": ("uvx", "wikipedia-mcp"),
    "arxiv": ("uvx", "arxiv-mcp-server"),
    "obsidian": ("uvx", "mcp-obsidian"),
}
# The only fixed address an entry may call, with the service that publishes it.
PUBLISHED_ADDRESSES = {"github": "https://api.githubcopilot.com/mcp/readonly"}
CATEGORIES = {
    "fichiers",
    "documents",
    "code",
    "web",
    "recherche",
    "donnees",
    "notes",
    "design",
    "outils",
    "memoire",
    "maison",
    "automatisation",
}
PLACEHOLDER = re.compile(r"\{([a-z]+)\}")


class WellFormed(unittest.TestCase):
    """Every entry of the catalogue is well formed, and runs only what it says it runs."""

    def entries(self):
        return mcp_catalog.load()

    def test_every_entry_is_known_here_and_runs_the_package_it_names(self):
        ids = {e["id"] for e in self.entries()}
        self.assertEqual(
            ids, set(PUBLISHED), "an entry added or removed without being checked and written in PUBLISHED"
        )
        for e in self.entries():
            self.assertEqual((e["execution"], e.get("paquet", "")), PUBLISHED[e["id"]], e["id"])
            if e["id"] in PUBLISHED_ADDRESSES:
                self.assertEqual(e["url"], PUBLISHED_ADDRESSES[e["id"]], e["id"])

    def test_package_names_look_like_registry_names_and_versions_are_exact(self):
        npm = re.compile(r"^(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*$")
        pypi = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
        for e in self.entries():
            if e["execution"] == "http":
                self.assertNotIn("paquet", e, e["id"])
                continue
            self.assertRegex(e["paquet"], npm if e["execution"] == "npx" else pypi, e["id"])
            self.assertRegex(e["version"], r"^\d+(\.\d+)+$", e["id"])

    def test_arguments_are_fixed_words_or_the_values_of_declared_fields_that_are_not_secrets(self):
        for e in self.entries():
            fields = {c["cle"]: c for c in e.get("champs", [])}
            for argument in e.get("arguments", []):
                self.assertRegex(argument, r"^[A-Za-z0-9_./=:@{}-]+$", "no space, quote or shell sign: " + e["id"])
                m = re.fullmatch(PLACEHOLDER, argument)
                if m:
                    self.assertIn(m.group(1), fields, (e["id"], argument))
                    self.assertNotEqual(fields[m.group(1)]["type"], "secret", "a secret never goes on a command line")
                else:
                    self.assertNotIn("{", argument, (e["id"], argument))

    def test_the_environment_holds_fixed_values_or_declared_fields_under_a_valid_name(self):
        for e in self.entries():
            fields = {c["cle"] for c in e.get("champs", [])}
            for name, value in (e.get("env") or {}).items():
                self.assertRegex(name, r"^[A-Z][A-Z0-9_]*$", e["id"])
                m = re.fullmatch(PLACEHOLDER, value)
                if m:
                    self.assertIn(m.group(1), fields, (e["id"], name))
                else:
                    self.assertNotIn("{", value, (e["id"], name))
                    self.assertNotRegex(value, r"[\s\"'`$;|&<>]", "a fixed value is a plain word: " + e["id"])
            self.assertFalse(e["execution"] == "http" and e.get("env"), "a remote server has no environment")

    def test_a_remote_entry_sends_its_token_only_as_a_header_and_a_fixed_address_is_https(self):
        for e in self.entries():
            if e["execution"] != "http":
                self.assertFalse(e.get("entetes"), e["id"])
                continue
            fields = {c["cle"] for c in e["champs"]}
            for name, template in (e.get("entetes") or {}).items():
                self.assertRegex(name, r"^[A-Za-z0-9-]+$")
                self.assertTrue(set(PLACEHOLDER.findall(template)) <= fields, (e["id"], name))
            if not e["url"].startswith("{"):
                self.assertTrue(
                    e["url"].startswith("https://"), "a fixed address that carries a token is https: " + e["id"]
                )

    def test_every_field_is_used_somewhere(self):
        for e in self.entries():
            where = json.dumps([e.get("arguments", []), e.get("env", {}), e.get("entetes", {}), e.get("url", "")])
            used = set(PLACEHOLDER.findall(where))
            for c in e.get("champs", []):
                self.assertIn(c["cle"], used, "a field nobody uses is a question asked for nothing: " + e["id"])

    def test_the_text_of_each_entry_is_in_both_languages_and_its_category_and_link_are_known(self):
        for e in self.entries():
            self.assertIn(e["categorie"], CATEGORIES, e["id"])
            for text in (e["nom"], e["description"]):
                self.assertTrue(text["fr"].strip() and text["en"].strip(), e["id"])
            self.assertNotEqual(e["description"]["fr"], e["description"]["en"], e["id"])
            for c in e.get("champs", []):
                self.assertTrue(c["libelle"]["fr"].strip() and c["libelle"]["en"].strip(), (e["id"], c["cle"]))
            self.assertRegex(e["source"], r"^https://(github\.com|www\.home-assistant\.io|docs\.n8n\.io)/", e["id"])

    def test_the_popular_ones_are_a_few_not_the_whole_shelf(self):
        popular = [e["id"] for e in self.entries() if e["populaire"]]
        self.assertGreaterEqual(len(popular), 5)
        self.assertLessEqual(len(popular), len(PUBLISHED) // 2, "popular means picked: " + str(popular))


class Built(unittest.TestCase):
    def setUp(self):
        mcp.write({"serveurs": {}})

    def test_a_secret_goes_to_the_environment_never_to_the_command_line(self):
        brave = mcp_catalog.entry("brave-search")
        self.assertEqual(mcp_catalog.environment(brave, {"cle": " abc "}), {"BRAVE_API_KEY": "abc"})
        command, url, headers = mcp_catalog.build(brave, {"cle": "abc"}, find_all)
        self.assertEqual(command, ["/usr/bin/npx", "-y", "@brave/brave-search-mcp-server@2.2.0"])
        self.assertNotIn("abc", " ".join(command), "a process list shows the command line to everybody")
        self.assertEqual((url, headers), ("", {}))
        with self.assertRaises(ValueError):  # the key is required
            mcp_catalog.build(brave, {}, find_all)
        obsidian = mcp_catalog.entry("obsidian")
        self.assertEqual(
            mcp_catalog.environment(obsidian, {"cle": "k"}),
            {"OBSIDIAN_API_KEY": "k", "OBSIDIAN_HOST": "127.0.0.1", "OBSIDIAN_PORT": "27124"},
            "what the entry fixes and what the person gave",
        )
        self.assertEqual(mcp_catalog.environment(mcp_catalog.entry("pages-web"), {}), {})

    def test_the_entries_with_arguments_are_built_from_what_is_published(self):
        folder = str(_TEMP)
        command, _, _ = mcp_catalog.build(mcp_catalog.entry("excel"), {"dossier": folder}, find_all)
        self.assertEqual(
            command, ["/usr/bin/uv", "tool", "run", "excel-mcp-server@2.3.9", "stdio", "--allow-dir", folder]
        )
        database = _TEMP / "x.duckdb"
        database.write_bytes(b"")
        command, _, _ = mcp_catalog.build(mcp_catalog.entry("duckdb"), {"base": str(database)}, find_all)
        self.assertEqual(command[3:], ["mcp-server-duckdb@1.1.0", "--db-path", str(database), "--readonly"])
        command, _, _ = mcp_catalog.build(mcp_catalog.entry("postgres"), {"adresse": "postgresql://u:p@h/d"}, find_all)
        self.assertEqual(command[3:], ["postgres-mcp@0.3.0", "--access-mode=restricted"])
        self.assertNotIn("postgresql://", " ".join(command))
        command, _, _ = mcp_catalog.build(mcp_catalog.entry("chrome-devtools"), {}, find_all)
        self.assertIn("--no-usage-statistics", command, "no statistics sent to the publisher of the server")

    def test_the_github_connector_has_one_published_address_and_takes_the_token_as_a_header(self):
        entry = mcp_catalog.entry("github")
        _, url, headers = mcp_catalog.build(entry, {"jeton": "ghp_x"}, find_none)
        self.assertEqual(url, "https://api.githubcopilot.com/mcp/readonly", "the read-only address of the service")
        self.assertEqual(headers, {"Authorization": "Bearer ghp_x"})
        with self.assertRaises(ValueError):
            mcp_catalog.build(entry, {}, find_none)
        self.assertEqual(mcp_catalog.environment(entry, {"jeton": "ghp_x"}), {})

    def test_the_typed_address_of_a_remote_server_is_still_used(self):
        _, url, _ = mcp_catalog.build(
            mcp_catalog.entry("home-assistant"), {"adresse": "http://ha.local:8123/api/mcp", "jeton": "t"}, find_none
        )
        self.assertEqual(url, "http://ha.local:8123/api/mcp")

    def test_an_installed_connector_keeps_its_environment_and_the_page_never_gets_the_values(self):
        entry = dict(
            mcp_catalog.entry("brave-search"), execution="uvx", paquet="lutin.mcp_demo", version="1", arguments=[]
        )
        before = (mcp_catalog.load, mcp_catalog.program, mcp_catalog.build)
        mcp_catalog.load = lambda: [entry]
        mcp_catalog.program = lambda execution, chercher=None: sys.executable
        mcp_catalog.build = lambda e, saisie, chercher=None: (
            [sys.executable, str(Path(__file__).resolve().parent / "fixtures" / "mcp_demo_launcher.py")],
            "",
            {},
        )
        try:
            r = mcp_catalog.install("brave-search", {"cle": "secret-value"})
            server = mcp.read()["serveurs"][r["id"]]
            self.assertEqual(server["env"], {"BRAVE_API_KEY": "secret-value"})
            self.assertNotIn("secret-value", json.dumps(mcp.view()), "the values are typed once and never shown again")
            mcp.close()
        finally:
            mcp_catalog.load, mcp_catalog.program, mcp_catalog.build = before


if __name__ == "__main__":
    unittest.main()
