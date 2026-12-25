"""MCP client: a demonstration server started locally appears, is authorised tool by tool, and a refusal is respected."""

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import context  # noqa: F401
from redirecting_servers import redirecting

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-mcp-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import mcp, modes, change_review  # noqa: E402
from lutin import core as _m  # noqa: E402

SRC = str(Path(__file__).resolve().parent.parent / "src")
NOTES = _TEMP / "notes.txt"


def make_context(granted=True):
    requests = []

    def agree(titre, detail, diff, auto=False):
        requests.append((titre, detail, auto))
        return granted

    return {"accord": agree, "demandes": requests, "stop": threading.Event(), "identite": "test"}


class Mcp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        mcp.write({"serveurs": {}})
        cls.ident = mcp.add(
            "Démonstration",
            [sys.executable, "-m", "lutin.mcp_demo"],
            env={"PYTHONPATH": SRC, "LUTIN_DEMO_FICHIER": str(NOTES)},
        )
        cls.count = mcp.refresh(cls.ident)

    @classmethod
    def tearDownClass(cls):
        mcp.close()

    def setUp(self):
        mcp.set_value(self.ident, lecture_seule=True)
        for tool in ("heure", "additionner", "noter"):
            mcp.set_value(self.ident, outil=tool, autorise=False)
        NOTES.unlink(missing_ok=True)

    def test_the_server_appears_with_its_tools_but_none_is_given_to_the_model(self):
        self.assertEqual(self.ident, "demonstration")
        self.assertEqual(self.count, 3)
        v = mcp.view()[0]
        self.assertEqual(
            {o["nom"]: o["lecture"] for o in v["outils"]}, {"heure": True, "additionner": True, "noter": False}
        )
        self.assertEqual(mcp.exposed_tools(), [], "rien n'est autorisé : rien n'est proposé")
        self.assertNotIn(
            SRC.replace(chr(92), chr(92) * 2),
            json.dumps(v),
            "les valeurs d'environnement (secrets) ne sortent pas, seulement leurs noms",
        )
        self.assertEqual(v["cles_env"], ["LUTIN_DEMO_FICHIER", "PYTHONPATH"])

    def test_authorisation_tool_by_tool_and_read_only(self):
        mcp.set_value(self.ident, outil="heure", autorise=True)
        mcp.set_value(self.ident, outil="noter", autorise=True)
        names = [t["function"]["name"] for t in mcp.exposed_tools()]
        self.assertEqual(
            names,
            ["mcp__demonstration__heure"],
            "lecture seule par défaut : « noter » modifie quelque chose, il n'est pas proposé",
        )
        mcp.set_value(self.ident, lecture_seule=False)
        self.assertEqual(
            {t["function"]["name"] for t in mcp.exposed_tools()},
            {"mcp__demonstration__heure", "mcp__demonstration__noter"},
        )
        self.assertEqual(
            [t["function"]["name"] for t in mcp.exposed_tools(mode_lecture_seulement=True)],
            ["mcp__demonstration__heure"],
            "le mode « recherche » ne garde que la lecture",
        )

    def test_read_call_untrusted_result_and_automatic_agreement_suspended(self):
        mcp.set_value(self.ident, outil="additionner", autorise=True)
        ctx = make_context()
        r = change_review.call_tool("mcp__demonstration__additionner", {"a": 2, "b": 3}, ctx)
        self.assertIn(mcp.MARKER, r[:80])
        self.assertIn("5.0", r)
        self.assertTrue(ctx["web_lu"], "après un appel externe, l'accord automatique est suspendu")
        self.assertEqual(ctx["demandes"], [], "une lecture ne demande pas d'accord")

    def test_a_model_that_is_not_trusted_asks_to_read_too(self):
        mcp.set_value(self.ident, outil="additionner", autorise=True)
        ctx = {**make_context(granted=False), "model_trusted": lambda: False}
        r = change_review.call_tool("mcp__demonstration__additionner", {"a": 2, "b": 3}, ctx)
        self.assertIn("Refusé", r)
        self.assertEqual(len(ctx["demandes"]), 1)

    def test_an_unauthorised_tool_cannot_be_called(self):
        with self.assertRaises(_m.ToolError):
            change_review.call_tool("mcp__demonstration__heure", {}, make_context())

    def test_refusal_is_respected(self):
        mcp.set_value(self.ident, lecture_seule=False)
        mcp.set_value(self.ident, outil="noter", autorise=True)
        ctx = make_context(granted=False)
        r = change_review.call_tool("mcp__demonstration__noter", {"texte": "ne doit pas exister"}, ctx)
        self.assertIn("Refusé", r)
        self.assertFalse(NOTES.exists(), "refusé : rien n'a été écrit par le connecteur")
        self.assertEqual(len(ctx["demandes"]), 1)
        self.assertFalse(ctx["demandes"][0][2], "jamais d'accord automatique pour un connecteur")

    def test_agreement_given_action_done_and_logged(self):
        mcp.set_value(self.ident, lecture_seule=False)
        mcp.set_value(self.ident, outil="noter", autorise=True)
        r = change_review.call_tool("mcp__demonstration__noter", {"texte": "bonjour"}, make_context(granted=True))
        self.assertIn(mcp.MARKER, r[:80])
        self.assertEqual(NOTES.read_text(encoding="utf-8"), "bonjour\n")
        journal = _m.read_log(20)
        self.assertIn("mcp__demonstration__noter", json.dumps(journal, ensure_ascii=False))

    def test_read_only_refuses_even_a_forced_call(self):
        mcp.set_value(self.ident, outil="noter", autorise=True)
        with self.assertRaises(_m.ToolError):
            change_review.call_tool("mcp__demonstration__noter", {"texte": "x"}, make_context())
        self.assertFalse(NOTES.exists())

    def test_a_key_in_the_command_or_the_address_is_refused_with_the_place_to_put_it(self):
        # the shapes are put together here, so that no key is written in the file
        key = "ghp_" + "a1B2" * 9
        for command, url in (
            ("npx -y server --api-key Zq8vR2mK7p", ""),
            ("npx -y server --api-key=Zq8vR2mK7p", ""),
            (["npx", "server", "--token", key], ""),
            (["npx", "server", key], ""),
            ("npx mcp-remote https://mcp.example/sse?api_key=Zq8vR2mK7p", ""),
            ("npx mcp-remote https://mcp.example/sse --header Authorization: Bearer Zq8vR2mK7pXw", ""),
            (["npx", "mcp-remote", "https://mcp.example/sse", "--header", "Authorization: Bearer Zq8vR2mK7pXw"], ""),
            (None, "https://mcp.example/mcp?token=Zq8vR2mK7p"),
            (None, "https://mcp.example/" + key),
            (None, "https://someone:Zq8vR2mK7p@mcp.example/mcp"),
        ):
            with self.subTest(command=command, url=url):
                with self.assertRaises(ValueError) as refused:
                    mcp.add("Clef", command, url)
                self.assertIn("en-têtes", str(refused.exception))
                self.assertNotIn("Zq8v", str(refused.exception))
        self.assertNotIn("clef", mcp.read()["serveurs"])

    def test_an_ordinary_command_or_address_is_not_taken_for_one_with_a_key(self):
        for command, url in (
            ("npx -y @modelcontextprotocol/server-filesystem C:/Users/me/token-lab", ""),
            ("uv tool run server --token-file /run/secrets/token1", ""),
            ("node server.js --credentials=./google-credentials.json", ""),
            # already cut: on Linux a line of text loses these « \\ », which escape there
            (["node", "server.js", "--credentials", "C:\\keys\\google.json"], ""),
            ("npx server --max-tokens 200000 --api-version 2026-10-01", ""),
            ("npx server --api-key ${API_KEY}", ""),
            ("npx server --access-mode=restricted --secret-scan", ""),
            (None, "https://mcp.example/mcp?profile=documentation"),
            (None, "http://127.0.0.1:5678/mcp/0f8fad5b-d9cb-469f-a165-70867728950e"),
        ):
            with self.subTest(command=command, url=url):
                mcp.remove(mcp.add("Sans clef", command, url))

    def test_a_connector_kept_with_a_key_in_its_command_still_works(self):
        ident = mcp.add("Ancien", ["programme-xyz", "arg"])
        cfg = mcp.read()
        cfg["serveurs"][ident]["commande"] = ["programme-xyz", "--api-key", "Zq8vR2mK7p"]
        mcp.write(cfg)
        self.addCleanup(mcp.remove, ident)
        mcp.set_value(ident, actif=False)
        self.assertEqual(mcp.read()["serveurs"][ident]["commande"][-1], "Zq8vR2mK7p", "kept as it was")

    def test_a_redirect_does_not_carry_the_keys_of_a_connector_away(self):
        with redirecting() as (address, first, second):
            server = {"type": "http", "url": address + "/mcp", "entetes": {"Authorization": "Bearer abc", "X-Key": "k"}}
            open_one = mcp.Connection("moved", server)
            open_one.session_http = "session-1"
            open_one._poster({"jsonrpc": "2.0", "method": "notifications/initialized"})
        names = ("authorization", "x-key", "mcp-session-id")
        self.assertEqual([first[0].get(name) for name in names], ["Bearer abc", "k", "session-1"])
        self.assertEqual([second[0].get(name) for name in names], [None, None, None])
        self.assertIn("text/event-stream", second[0]["accept"], "what is not a key goes with the request")

    def test_program_not_found_and_bad_input(self):
        ident = mcp.add("Fantôme", ["programme-qui-n-existe-pas-xyz"])
        with self.assertRaises(ValueError) as e:
            mcp.refresh(ident)
        self.assertIn("introuvable", str(e.exception))
        mcp.remove(ident)
        # ADR 0033: the start command goes through command_safety.configured; the hardline list stops a shell that
        # would run a destructive command (checked before the program is looked for: nothing starts).
        ident = mcp.add("Dangereux", ["sh", "-c", "rm -rf build"])
        with self.assertRaises(ValueError) as e:
            mcp.refresh(ident)
        self.assertIn("demande toujours ton accord", str(e.exception))
        mcp.remove(ident)
        with self.assertRaises(ValueError):
            mcp.add("Deux", ["a"], url="http://x")
        with self.assertRaises(ValueError):
            mcp.add("Sans", None)
        with self.assertRaises(ValueError):
            mcp.add("Web", url="ftp://x")
        with self.assertRaises(ValueError):
            mcp.add("Démonstration", ["a"])

    def test_the_command_line_adds_refreshes_authorises_and_removes(self):
        """In Docker the page cannot change the connectors: `lutin mcp …` does it."""
        import contextlib
        import io
        from lutin import cli

        previous = mcp.read()
        self.addCleanup(lambda: mcp.write(previous))

        def run(action, nom=None, cible=None, env=(), header=()):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                given = {"action": action, "nom": nom, "cible": cible, "env": list(env), "header": list(header)}
                code = cli.command_mcp(type("A", (), given)())
            return code, output.getvalue()

        code, text = run("lister")
        self.assertEqual(code, 0)
        self.assertIn("demonstration", text)
        code, text = run("ajouter", "Autre", "https://exemple.org/mcp")
        self.assertEqual(code, 0)
        self.assertIn("autre", text)
        self.assertEqual(mcp.read()["serveurs"]["autre"]["type"], "http")
        code, text = run("ajouter", "Autre", "https://exemple.org/mcp")
        self.assertEqual(code, 1, "un nom déjà pris est refusé")
        code, text = run("ajouter", "Avec clé", "https://exemple.org/mcp", header=["Authorization=Bearer a=b"])
        self.assertEqual(code, 0)
        self.assertEqual(mcp.read()["serveurs"]["avec_cle"]["entetes"], {"Authorization": "Bearer a=b"})
        run("retirer", "Avec clé")
        code, text = run("ajouter", "Sans nom", "https://exemple.org/mcp", header=["valeur-secrete"])
        self.assertEqual(code, 1, "an option without its name is refused, not left out")
        self.assertNotIn("valeur-secrete", text)
        self.assertNotIn("sans_nom", mcp.read()["serveurs"])
        code, text = run("retirer", "Autre")
        self.assertEqual(code, 0)
        self.assertNotIn("autre", mcp.read()["serveurs"])
        code, text = run("autoriser", "Démonstration", "heure")
        self.assertEqual(code, 0)
        self.assertTrue(mcp.read()["serveurs"]["demonstration"]["outils"]["heure"]["autorise"])
        run("interdire", "Démonstration", "heure")

    def test_access_keys_are_validated_replaced_and_never_leave(self):
        ident = mcp.add("Distant", url="http://127.0.0.1:9/mcp", env={}, headers={"Authorization": "Bearer secret-123"})
        try:
            v = next(x for x in mcp.view() if x["id"] == ident)
            self.assertEqual(v["cles_entetes"], ["Authorization"])
            self.assertNotIn("secret-123", json.dumps(mcp.view()), "la valeur d'un en-tête ne sort jamais")
            mcp.set_value(ident, env={"TOKEN": "abc"})  # replaces the variables, the headers stay
            v = next(x for x in mcp.view() if x["id"] == ident)
            self.assertEqual((v["cles_env"], v["cles_entetes"]), (["TOKEN"], ["Authorization"]))
            mcp.set_value(ident, env={}, headers={})
            v = next(x for x in mcp.view() if x["id"] == ident)
            self.assertEqual((v["cles_env"], v["cles_entetes"]), ([], []))
            for bad in (
                {"env": {"a b": "x"}},
                {"env": {"A": "ligne1\nligne2"}},
                {"headers": {"X Y": "1"}},
                {"headers": {"Authorization": "a\r\nb: c"}},
                {"env": {str(i): "x" for i in range(31)}},
            ):
                with self.assertRaises(ValueError, msg=str(bad)[:40]):
                    mcp.set_value(ident, **bad)
            with self.assertRaises(ValueError):
                mcp.add("Mauvais", url="http://127.0.0.1:9/mcp", headers={"X\nY": "1"})
        finally:
            mcp.remove(ident)

    def test_modes(self):
        self.assertTrue(modes.without_tools("discussion"))
        self.assertTrue(modes.read_only("recherche"))
        self.assertFalse(modes.read_only("technique"))

    def test_names(self):
        self.assertEqual(mcp.parse_name("mcp__home_assistant__turn_on-light"), ("home_assistant", "turn_on-light"))
        self.assertEqual(mcp.parse_name("lire"), (None, None))


class Limit(unittest.TestCase):
    def test_tools_beyond_the_limit_are_counted_not_silently_dropped(self):
        """Beyond MAX_TOOLS authorised tools, the model receives only the first ones: the page says how many are dropped."""
        before = mcp.read()
        tools = {
            "outil%02d" % i: {"description": "x", "schema": {}, "lecture": True, "autorise": True}
            for i in range(mcp.MAX_TOOLS + 7)
        }
        try:
            mcp.write(
                {
                    "serveurs": {
                        "gros": {
                            "nom": "Gros",
                            "type": "stdio",
                            "commande": ["x"],
                            "actif": True,
                            "lecture_seule": True,
                            "outils": tools,
                        }
                    }
                }
            )
            self.assertEqual(len(mcp.exposed_tools()), mcp.MAX_TOOLS)
            self.assertEqual(mcp.limit_tools(), {"max": mcp.MAX_TOOLS, "exposables": mcp.MAX_TOOLS + 7, "ecartes": 7})
        finally:
            mcp.write(before)
        self.assertEqual(mcp.limit_tools()["ecartes"], 0)


if __name__ == "__main__":
    unittest.main()
