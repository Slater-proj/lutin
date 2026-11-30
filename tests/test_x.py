"""The X add-on: OAuth 1.0a signature checked, publication only on your click, mentions (backlog ignored, drafts, auto-replies only
capped), daily cap, secrets masked."""

import base64
import hashlib
import hmac
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-x-"))
for cle, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "LUTIN_WEB_LOCAL": "1",
}.items():
    os.environ.setdefault(cle, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import addons, auto_reply  # noqa: E402
from lutin import addons_x as x  # noqa: E402

CLES = {
    "cle_api": "ck-cle-api-xxxx",
    "secret_api": "cs-secret-api-xxxx",
    "jeton": "12345-token-xxxx",
    "secret_jeton": "ts-secret-jeton-xxxx",
}
SERVICE = {"mentions": [], "publies": [], "refus": False, "signatures_ok": [], "plan_gratuit": False}


class FakeX(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, code, body):
        d = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def _signature_valid(self, method):
        """The server recomputes the OAuth 1.0a signature as X would, with the secrets it knows."""
        header = self.headers.get("Authorization", "")
        fields = dict(p.strip().split("=", 1) for p in header[len("OAuth ") :].split(","))
        fields = {k: urllib.parse.unquote(v.strip('"')) for k, v in fields.items()}
        received = fields.pop("oauth_signature")
        p = urllib.parse.urlsplit(self.path)
        url = "http://127.0.0.1:%d%s" % (self.server.server_address[1], p.path)
        params = urllib.parse.parse_qsl(p.query, keep_blank_values=True) + list(fields.items())
        expected = x_signature(method, url, params, CLES["secret_api"], CLES["secret_jeton"])
        return (
            received == expected
            and fields.get("oauth_consumer_key") == CLES["cle_api"]
            and fields.get("oauth_token") == CLES["jeton"]
        )

    def do_GET(self):
        SERVICE["signatures_ok"].append(self._signature_valid("GET"))
        if SERVICE["refus"]:
            return self._reply(401, {"title": "Unauthorized", "detail": "Invalid token " + CLES["jeton"]})
        p = urllib.parse.urlsplit(self.path)
        if p.path == "/2/users/me":
            return self._reply(200, {"data": {"id": "1", "username": "lutin_compte", "name": "Lutin"}})
        if p.path == "/2/users/1/mentions":
            if SERVICE["plan_gratuit"]:
                return self._reply(403, {"title": "Client Forbidden", "detail": "Your plan does not allow reading"})
            q = dict(urllib.parse.parse_qsl(p.query))
            since = int(q.get("since_id", 0))
            visible = [m for m in SERVICE["mentions"] if int(m["id"]) > since]
            if "since_id" not in q:
                visible = SERVICE["mentions"][-int(q.get("max_results", 5)) :]
            users = [
                {"id": "7", "username": "alice", "name": "Alice"},
                {"id": "8", "username": "troll", "name": "Troll"},
                {"id": "1", "username": "lutin_compte", "name": "Lutin"},
            ]
            newest = max((int(m["id"]) for m in SERVICE["mentions"]), default=0)
            return self._reply(
                200,
                {
                    "data": visible,
                    "includes": {"users": users},
                    "meta": {"newest_id": str(newest), "result_count": len(visible)},
                },
            )
        return self._reply(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8") or "{}")
        SERVICE["signatures_ok"].append(self._signature_valid("POST"))
        if SERVICE["refus"]:
            return self._reply(401, {"title": "Unauthorized"})
        if self.path.startswith("/2/tweets"):
            SERVICE["publies"].append(body)
            return self._reply(201, {"data": {"id": str(1000 + len(SERVICE["publies"])), "text": body.get("text")}})
        return self._reply(404, {})


def x_signature(method, url, params, cs, ts):
    enc = lambda s: urllib.parse.quote(str(s), safe="~")  # noqa: E731
    pairs = sorted((enc(k), enc(v)) for k, v in params)
    base = "&".join([method.upper(), enc(url), enc("&".join("%s=%s" % p for p in pairs))])
    return base64.b64encode(hmac.new((enc(cs) + "&" + enc(ts)).encode(), base.encode(), hashlib.sha1).digest()).decode()


def mention(ident, author, text):
    return {"id": str(ident), "author_id": str(author), "text": text, "conversation_id": str(ident)}


class OAuthSignature(unittest.TestCase):
    def test_documentation_vector(self):
        """The example X publishes for "Creating a signature": the same signature, character for character."""
        # The values published in X's documentation (a public example, not credentials): cut in two so that secret scanning does not take them for real ones.
        client_key, nonce = "xvz1evFS4wEEPT" + "GEFPHBog", "kYjzVBB8Y0ZFabxSWbWovY3u" + "YSQ2pTgmZeNu2VS4cg"
        token = "370773112-GmHxMAgYyLbNEtIKZeRNFsMK" + "PR9EyMZeS9weJAEb"
        client_secret, token_secret = (
            "kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3Wp" + "wPAoE3Z7kBw",
            "LswwdoUaIvS8ltyTt5jkRh4J50vUPVVH" + "tR2YPi5kE",
        )
        params = [
            ("status", "Hello Ladies + Gentlemen, a signed OAuth request!"),
            ("include_entities", "true"),
            ("oauth_consumer_key", client_key),
            ("oauth_nonce", nonce),
            ("oauth_signature_method", "HMAC-SHA1"),
            ("oauth_timestamp", "1318622958"),
            ("oauth_token", token),
            ("oauth_version", "1.0"),
        ]
        self.assertEqual(
            addons.signature_oauth1(
                "POST", "https://api.twitter.com/1.1/statuses/update.json", params, client_secret, token_secret
            ),
            "hCtSmYh+iHYCEqBWrE7C7hYmtUk=",
        )

    def test_header(self):
        e = addons.oauth1_header(
            "GET",
            "https://api.x.com/2/users/1/mentions?since_id=5&max_results=20",
            {"consumer_key": "a", "consumer_secret": "b", "token": "c", "token_secret": "d"},
            nonce="n",
            horodatage=1,
        )
        self.assertTrue(e.startswith("OAuth "))
        self.assertIn('oauth_consumer_key="a"', e)
        self.assertIn('oauth_signature="', e)
        self.assertNotIn("since_id", e, "les paramètres de la requête signent, mais ne sont pas répétés dans l'en-tête")


class AddonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeX)
        port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        bundled = _TEMP / "livres" / "x"
        bundled.mkdir(parents=True)
        real = Path(addons.__file__).parent / "addons_livres" / "x"
        manifest = json.loads((real / "addon.json").read_text(encoding="utf-8"))
        manifest["hotes"] = ["127.0.0.1"]
        (bundled / "addon.json").write_text(json.dumps(manifest), encoding="utf-8")
        (bundled / "flux.json").write_text(
            (real / "flux.json").read_text(encoding="utf-8").replace("https://api.x.com", "http://127.0.0.1:%d" % port),
            encoding="utf-8",
        )
        addons.SHIPPED_FOLDER = _TEMP / "livres"
        cls.real_reply = staticmethod(auto_reply.reply)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        SERVICE.update(mentions=[], publies=[], refus=False, signatures_ok=[], plan_gratuit=False)
        x.ALIVE.update(erreur="", moi={})
        for f in addons.folder_data().rglob("*"):
            if f.is_file():
                f.unlink()
        addons.save_settings(
            "x",
            dict(
                CLES,
                mentions="oui",
                regles="ton:agressif -> ignorer\nde:@troll -> ignorer\ntexte:*prix* -> brouillon: Donne le lien des tarifs.\n* -> brouillon",
            ),
        )
        self.requests = []
        auto_reply.reply = self.fake_model
        self.real_tone = auto_reply.judge_tone
        auto_reply.judge_tone = lambda t: "agressif" if "nul" in t else "neutre"

    def tearDown(self):
        auto_reply.reply = self.real_reply
        auto_reply.judge_tone = self.real_tone

    def fake_model(self, ident, canal, cle, titre, message, consigne="", arret=None, pause=2):
        self.requests.append({"canal": canal, "titre": titre, "message": message, "consigne": consigne})
        return "Merci pour ton message ! " + "x" * 400

    def test_signature_check_accepted_by_the_service_and_secrets_masked(self):
        v = addons.check("x")
        self.assertTrue(v["ok"], v)
        self.assertIn("lutin_compte", v["etapes"][0]["message"])
        self.assertTrue(
            SERVICE["signatures_ok"] and all(SERVICE["signatures_ok"]), "le service a pu recalculer la signature"
        )
        for secret in CLES.values():
            self.assertNotIn(secret, json.dumps(addons.describe("x")), "la page ne voit jamais les clés")
        SERVICE["refus"] = True
        v = addons.check("x")
        self.assertFalse(v["ok"])
        self.assertNotIn(CLES["jeton"], json.dumps(v), "le service répète le jeton : il est masqué")
        with self.assertRaises(addons.AddonError):
            addons.save_settings("x", {"mentions": "peut-etre"})

    def test_nothing_is_published_without_a_click_then_publish_and_cap(self):
        self.assertEqual(x.read()["publications"], [])
        real = x.drafting
        x.drafting = lambda brief: "Un message à propos de : " + brief
        try:
            x.action("rediger", {"brief": "le lancement", "nombre": 2})
        finally:
            x.drafting = real
        p = x.state()["publications"]
        self.assertEqual((len(p), p[0]["etat"]), (2, "brouillon"))
        self.assertEqual(SERVICE["publies"], [], "rédigé n'est pas publié")
        x.action("modifier", {"publication": p[0]["id"], "texte": "Texte corrigé"})
        x.action("publier", {"publication": p[0]["id"]})
        self.assertEqual(SERVICE["publies"], [{"text": "Texte corrigé"}])
        self.assertTrue(all(SERVICE["signatures_ok"]))
        with self.assertRaises(addons.AddonError):
            x.action("publier", {"publication": p[0]["id"]})  # already published: never twice
        with self.assertRaises(addons.AddonError):
            x.action("publier", {"publication": "zzzz"})
        with self.assertRaises(addons.AddonError):
            x.action("rediger", {"brief": ""})
        x.action("supprimer", {"publication": p[1]["id"]})
        self.assertEqual(len(x.state()["publications"]), 1)
        e = x.read()
        e["jours"] = {"jour": time.strftime("%Y-%m-%d"), "publies": x.POSTS_PER_DAY}
        x.write(e)
        with self.assertRaises(addons.AddonError) as err:
            x.publish("encore un")
        self.assertIn("Plafond", str(err.exception))

    def test_schedule_publishes_at_the_time_and_only_once(self):
        e = x.read()
        e["publications"] = [
            {"id": "aaaa", "texte": "Pour plus tard", "etat": "brouillon"},
            {"id": "bbbb", "texte": "Brouillon jamais publié", "etat": "brouillon"},
        ]
        x.write(e)
        x.action("programmer", {"publication": "aaaa", "quand": time.time() + 3600})
        self.assertEqual(x.publish_due(), 0, "l'heure n'est pas venue")
        self.assertEqual(x.publish_due(time.time() + 7200), 1)
        self.assertEqual(x.publish_due(time.time() + 9000), 0, "déjà publiée")
        self.assertEqual(
            [p["text"] for p in SERVICE["publies"]],
            ["Pour plus tard"],
            "le brouillon non programmé n'est jamais publié",
        )
        with self.assertRaises(addons.AddonError):
            x.action("programmer", {"publication": "bbbb", "quand": "pas une date"})
        SERVICE["refus"] = True
        x.action("programmer", {"publication": "bbbb", "quand": time.time() - 5})
        SERVICE["publies"].clear()
        self.assertEqual(x.publish_due(), 0)
        self.assertEqual(
            next(p for p in x.read()["publications"] if p["id"] == "bbbb")["etat"],
            "erreur",
            "un échec est signalé, pas retenté en boucle",
        )

    def test_mentions_backlog_ignored_rules_drafts_and_alone_replies(self):
        SERVICE["mentions"] = [mention(10, 7, "ancienne mention")]
        self.assertEqual(x.read_mentions(), 0)
        self.assertEqual(self.requests, [], "l'arriéré est ignoré")
        SERVICE["mentions"] += [
            mention(11, 7, "Salut, tu fais quoi ?"),
            mention(12, 8, "Tu es nul"),
            mention(13, 7, "Quel est le prix ?"),
            mention(14, 1, "ma propre mention"),
        ]
        self.assertEqual(x.read_mentions(), 4)
        self.assertEqual(
            [d["message"] for d in self.requests],
            ["Message de @alice : Salut, tu fais quoi ?", "Message de @alice : Quel est le prix ?"],
            "le troll est ignoré, ma propre mention aussi",
        )
        self.assertIn("Donne le lien des tarifs.", self.requests[1]["consigne"])
        self.assertIn("280", self.requests[0]["consigne"])
        r = x.state()["reponses"]
        self.assertEqual((len(r), r[0]["de"], r[0]["a"]), (2, "@alice", "11"))
        self.assertLessEqual(len(r[0]["texte"]), 280, "coupé à 280 caractères")
        self.assertEqual(SERVICE["publies"], [], "brouillon : rien n'est publié sans toi")
        self.assertEqual(x.read_mentions(), 0, "rien de nouveau : rien n'est retraité")
        x.action("envoyer", {"brouillon": r[0]["id"], "texte": "Je regarde ça !"})
        self.assertEqual(SERVICE["publies"], [{"text": "Je regarde ça !", "reply": {"in_reply_to_tweet_id": "11"}}])
        x.action("rejeter", {"brouillon": r[1]["id"]})
        self.assertEqual(x.state()["reponses"], [])
        addons.save_settings("x", {"regles": "* -> auto: Sois bref."})
        SERVICE["mentions"] += [mention(20 + i, 7, "question %d" % i) for i in range(x.AUTO_PER_DAY + 2)]
        SERVICE["publies"].clear()
        x.read_mentions()
        self.assertEqual(len(SERVICE["publies"]), x.AUTO_PER_DAY, "au plus 10 réponses seules par jour")
        self.assertEqual(len(x.state()["reponses"]), 2, "le reste attend ta validation")

    def test_reading_disabled_or_refused_by_the_API_plan(self):
        addons.save_settings("x", {"mentions": "non"})
        SERVICE["mentions"] = [mention(1, 7, "x")]
        self.assertEqual(x.read_mentions(), 0)
        self.assertEqual(SERVICE["signatures_ok"], [], "lecture désactivée : X n'est même pas interrogé")
        addons.save_settings("x", {"mentions": "oui"})
        SERVICE["plan_gratuit"] = True
        x.read_mentions()
        self.assertEqual(x.read_mentions(), -1)
        self.assertIn(
            "403", x.state()["erreur"], "la formule gratuite ne lit pas les mentions : l'erreur de X est montrée"
        )

    def test_the_loop_publishes_what_is_scheduled_and_stops(self):
        import time

        addons.save_settings("x", {"mentions": "non"})
        e = x.read()
        e["publications"] = [
            {"id": "boucle01", "texte": "Programmé et dû", "etat": "programme", "quand": time.time() - 1}
        ]
        x.write(e)
        x.start()
        try:
            for _ in range(100):
                if SERVICE["publies"]:
                    break
                time.sleep(0.05)
            self.assertEqual([p["text"] for p in SERVICE["publies"]], ["Programmé et dû"])
            self.assertTrue(x.state()["ecoute"])
        finally:
            x.stop()
        x.ALIVE["fil"].join(5)
        self.assertFalse(x.ALIVE["fil"].is_alive())
        self.assertEqual(x.read()["publications"][0]["etat"], "publie")

    def test_truncate(self):
        self.assertEqual(x.truncate("court"), "court")
        long = ("Une phrase. " * 40).strip()
        t = x.truncate(long)
        self.assertTrue(len(t) <= 280 and t.endswith("."), "coupé à la fin d'une phrase")
        self.assertLessEqual(len(x.truncate("a" * 500)), 280)


if __name__ == "__main__":
    unittest.main()
