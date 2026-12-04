"""The Access page: security level (who may change it, what is refused), PIN and QR code, restart, restoring a backup, working folders. Server side and in a real browser."""

import http.client
import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-acces-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(key, value)
os.environ["LUTIN_CONFIG"] = str(_TEMP / "config" / "config.json")
for d in ("projet", "donnees", "memoire", "config"):
    (_TEMP / d).mkdir(exist_ok=True)
CONFIG = _TEMP / "config" / "config.json"
CONFIG.write_text(
    json.dumps(
        {
            "schema": 1,
            "installe": True,
            "securite": {"niveau": "local", "port": 8777},
            "emplacements": {"travail": str(_TEMP / "projet"), "travaux": [], "travail_actif": ""},
        }
    ),
    encoding="utf-8",
)

from lutin import access, backup  # noqa: E402
from lutin import core as A  # noqa: E402
from lutin import security as S  # noqa: E402

SERVER = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
PORT = SERVER.server_address[1]
TESTS_ROOT = Path(__file__).resolve().parent.parent


def request(methode, path, headers=None, body=None, raw=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    h = {"Host": "127.0.0.1:%d" % PORT, "X-Token": A.TOKEN}
    h.update(headers or {})
    data = raw
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    c.request(methode, path, body=data, headers=h)
    r = c.getresponse()
    text = r.read().decode("utf-8", "replace")
    c.close()
    try:
        return r.status, json.loads(text)
    except ValueError:
        return r.status, text


class Base(unittest.TestCase):
    def setUp(self):
        self.before = (A.SECURITY, A.DEVICES)
        A.SECURITY = S.Security(niveau=S.LOCAL, port=8777)
        A.DEVICES = S.Devices()
        CONFIG.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "installe": True,
                    "securite": {"niveau": "local", "port": 8777},
                    "emplacements": {"travail": str(_TEMP / "projet"), "travaux": [], "travail_actif": ""},
                }
            ),
            encoding="utf-8",
        )
        os.environ.pop("LUTIN_DOCKER", None)
        os.environ.pop("LUTIN_SUPERVISE", None)

    def tearDown(self):
        A.SECURITY, A.DEVICES = self.before

    def session(self):
        pin = A.DEVICES.nouveau_pin()
        token = A.DEVICES.appairer(pin, "Téléphone")
        return {"Cookie": f"{S.NAME_COOKIE}={token}"}


class AccessLevel(Base):
    def test_state(self):
        status, e = request("GET", "/api/v1/access")
        self.assertEqual(status, 200)
        self.assertEqual((e["level"], e["can_change"], e["docker"], e["restart_needed"]), ("local", True, False, False))
        self.assertEqual(sorted(x["id"] for x in e["levels"]), ["local", "network", "proxy"])
        self.assertIn("PIN", e["warnings"]["network"])
        self.assertTrue(e["address"].startswith("http://") and e["address"].endswith(":8777/"))

    def test_changing_level_saves_and_asks_restart(self):
        status, r = request("PATCH", "/api/v1/access", body={"level": "network"})
        message = r.get("error", {}).get("message", "")
        self.assertEqual(
            (status, "comprends" in message or "compris" in message), (400, True), "ouvrir l'accès demande de confirmer"
        )
        status, r = request("PATCH", "/api/v1/access", body={"level": "network", "understood": True})
        self.assertEqual((status, r["restart_needed"], r["saved"]["level"]), (200, True, "network"))
        self.assertEqual(json.loads(CONFIG.read_text(encoding="utf-8"))["securite"]["niveau"], "reseau")
        self.assertEqual(A.SECURITY.niveau, "local", "rien ne change avant le redémarrage")
        self.assertTrue(request("GET", "/api/v1/access")[1]["restart_needed"])
        self.assertTrue(request("GET", "/api/v1/status")[1]["restart"]["needed"])
        status, r = request("PATCH", "/api/v1/access", body={"level": "local"})
        self.assertEqual((status, r["restart_needed"]), (200, False), "revenir au niveau actuel annule l'attente")
        self.assertFalse(request("GET", "/api/v1/status")[1]["restart"]["needed"])

    def test_proxy_level_asks_address_and_proxy(self):
        status, r = request("PATCH", "/api/v1/access", body={"level": "proxy", "understood": True})
        self.assertEqual(status, 400)
        self.assertIn("Sécurité", r["error"]["message"])
        status, r = request(
            "PATCH",
            "/api/v1/access",
            body={
                "level": "proxy",
                "understood": True,
                "public_url": "https://lutin.exemple.fr",
                "proxy_ips": ["127.0.0.1"],
            },
        )
        self.assertEqual(status, 200)
        saved = json.loads(CONFIG.read_text(encoding="utf-8"))["securite"]
        self.assertEqual((saved["url_publique"], saved["proxy_ips"]), ("https://lutin.exemple.fr", ["127.0.0.1"]))
        self.assertEqual(request("PATCH", "/api/v1/access", body={"level": "klingon"})[0], 400)

    def test_in_docker_level_comes_from_variable(self):
        with mock.patch.dict(os.environ, {"LUTIN_DOCKER": "1"}):
            e = request("GET", "/api/v1/access")[1]
            self.assertEqual((e["docker"], e["can_change"]), (True, False))
            status, r = request("PATCH", "/api/v1/access", body={"level": "network", "understood": True})
            self.assertEqual(status, 409)
            self.assertIn("LUTIN_NIVEAU", r["error"]["message"])

    def test_who_can_change_level(self):
        A.SECURITY = S.Security(niveau=S.RESEAU, port=8777)
        on_this_machine = dict(self.session())
        self.assertTrue(
            request("GET", "/api/v1/access", on_this_machine)[1]["can_change"],
            "le navigateur de cette machine, au niveau réseau",
        )
        for intruder in (
            {"X-Forwarded-For": "192.168.1.50"},
            {"Forwarded": "for=192.168.1.50"},
            {"Via": "1.1 proxy"},
            {"Host": "lutin.maison:8777"},
            {"X-Real-IP": "10.0.0.2"},
        ):
            status, e = request("GET", "/api/v1/access", dict(on_this_machine, **intruder))
            if status == 200:
                self.assertFalse(e["can_change"], intruder)
                self.assertEqual(
                    request("PATCH", "/api/v1/access", dict(on_this_machine, **intruder), {"level": "local"})[0],
                    403,
                    intruder,
                )
        A.SECURITY = S.Security(
            niveau=S.PROXY, port=8777, url_publique="https://lutin.exemple.fr", proxy_ips=["127.0.0.1"]
        )
        status, e = request("GET", "/api/v1/access", {"Remote-User": "moi", "Host": "lutin.exemple.fr"})
        if status == 200:
            self.assertFalse(
                e["can_change"], "derrière un proxy installé sur la machine : jamais, le proxy ne prouve rien"
            )


class PairingAndDevices(Base):
    def test_pin_and_devices(self):
        A.SECURITY = S.Security(niveau=S.RESEAU, port=8777)
        session = self.session()
        status, r = request("POST", "/api/v1/devices/pairing-code", session, {})
        self.assertEqual((status, len(r["code"]), r["valid_seconds"]), (201, 6, 600))
        e = request("GET", "/api/v1/devices", session)[1]
        self.assertEqual([a["name"] for a in e["devices"]], ["Téléphone"])
        device_id = e["devices"][0]["id"]
        self.assertEqual(request("DELETE", "/api/v1/devices/" + device_id, session)[1]["devices"], [])
        self.assertEqual(request("GET", "/api/v1/skills", session)[0], 401, "l'appareil déconnecté ne passe plus")

    def test_qr(self):
        A.SECURITY = S.Security(niveau=S.RESEAU, port=8777)
        status, r = request(
            "POST", "/api/v1/devices/pairing-code", {"X-Token": A.CONSOLE_TOKEN}, {}
        )  # at the level « network » even this browser pairs: the console asks
        qr = r["qr"]
        self.assertEqual((status, len(qr["rows"])), (201, qr["size"]))
        self.assertTrue(
            all(set(line) <= {"0", "1"} and len(line) == qr["size"] for line in qr["rows"]),
            "the address another device opens, drawn as a QR code",
        )

    def test_login_page_reads_pin_from_qr_code(self):
        A.SECURITY = S.Security(niveau=S.RESEAU, port=8777)
        status, page = request("GET", "/", {"X-Token": ""})
        self.assertEqual(status, 200)
        self.assertIn("pin=([0-9]{6})", page)
        self.assertIn("history.replaceState", page, "le code ne reste pas dans l'adresse affichée")


class ProjectCommands(Base):
    def test_claude_commands_route(self):
        c = A.ROOT / ".claude" / "commands"
        c.mkdir(parents=True, exist_ok=True)
        (c / "bonjour.md").write_text("---\ndescription: Salue\n---\nDis bonjour à $ARGUMENTS", encoding="utf-8")
        try:
            status, r = request("GET", "/api/v1/project-commands/bonjour?args=le+monde")
            self.assertEqual((status, r), (200, {"text": "Dis bonjour à le monde"}))
            self.assertEqual(request("GET", "/api/v1/project-commands/absente")[0], 404)
            self.assertEqual(request("GET", "/api/v1/project-commands/..%2F..%2Fx")[0], 404)
            self.assertEqual(
                [x["name"] for x in request("GET", "/api/v1/project-commands")[1]["commands"]], ["bonjour"]
            )
        finally:
            (c / "bonjour.md").unlink()


class Documents(Base):
    def test_search_pdf_and_word_then_read_with_citation(self):
        from test_extraction import ecrire_zip, pdf_simple

        docs = A.ROOT / "docs"
        docs.mkdir(parents=True, exist_ok=True)
        (docs / "panne.pdf").write_bytes(pdf_simple(True))
        ecrire_zip(
            docs / "guide.docx",
            {
                "word/document.xml": "<w:document><w:p><w:r><w:t>La sauvegarde du NAS se lance chaque nuit à trois heures.</w:t></w:r></w:p></w:document>"
            },
        )
        (docs / "casse.docx").write_bytes(b"pas un zip")
        try:
            state = request("GET", "/api/v1/documents")[1]
            self.assertEqual(
                sorted(f["name"] for f in state["files"]), ["docs/casse.docx", "docs/guide.docx", "docs/panne.pdf"]
            )
            self.assertEqual(
                [e["nom"] for e in state["errors"]],
                ["docs/casse.docx"],
                "un document illisible est signalé, il ne casse rien",
            )
            status, r = request("GET", "/api/v1/documents/search?q=" + "sauvegarde+nuit")
            self.assertEqual(status, 200)
            self.assertEqual(r["passages"][0]["source"], "docs/guide.docx")
            status, r = request("GET", "/api/v1/documents/search?q=" + "proc%C3%A9dure+d%C3%A9ploiement")
            self.assertEqual(
                (r["passages"][0]["source"], r["passages"][0]["title"]),
                ("docs/panne.pdf", "Page 1"),
                "la citation donne la page",
            )
            self.assertEqual(request("GET", "/api/v1/documents/search?q=")[0], 400)
            self.assertEqual(request("GET", "/api/v1/documents/search?q=le+la")[0], 400)
            read_back = A.read_tool("docs/panne.pdf")
            self.assertIn("Deuxième ligne : procédure", read_back)
            self.assertIn("## Page 1", read_back)
            self.assertIn("Page 1", A.recall_tool("déploiement"))
            with self.assertRaisesRegex(A.ToolError, "illisible"):
                A.read_tool("docs/casse.docx")
            self.assertTrue(
                list((A.DATA / "cache-documents").glob("*.json")),
                "le texte extrait est gardé : pas de nouvelle lecture au prochain démarrage",
            )
        finally:
            for n in ("panne.pdf", "guide.docx", "casse.docx"):
                (docs / n).unlink(missing_ok=True)


class CheckLutin(Base):
    """The « Vérifier les mises à jour » button: one request straight away, then the banner; offline, a clear message."""

    def setUp(self):
        super().setUp()
        self.cache = Path(tempfile.mkdtemp(prefix="lutin-version-")) / "lutin-version.json"
        self.env = os.environ.get("LUTIN_VERSION_CACHE")
        os.environ["LUTIN_VERSION_CACHE"] = str(self.cache)

    def tearDown(self):
        if self.env is None:
            os.environ.pop("LUTIN_VERSION_CACHE", None)
        else:
            os.environ["LUTIN_VERSION_CACHE"] = self.env
        super().tearDown()

    def test_newer_version_announced(self):
        from lutin import updates

        with mock.patch.object(
            updates, "latest_release_detail", return_value=("99.0.0", "https://example/roue.whl", "")
        ):
            status, r = request("POST", "/api/v1/lutin/check", body={})
        self.assertEqual(status, 200)
        self.assertEqual(r["latest"], "99.0.0")
        self.assertEqual(r["new_version"]["version"], "99.0.0")

    def test_offline_says_so(self):
        from lutin import updates

        with mock.patch.object(
            updates,
            "latest_release_detail",
            return_value=(None, None, "api.github.com : timed out ; github.com : timed out"),
        ):
            status, r = request("POST", "/api/v1/lutin/check", body={})
        self.assertEqual(status, 503)
        self.assertIn("GitHub", r["error"]["message"])
        self.assertIn("timed out", r["error"]["message"], "la vraie cause est montrée, pas un message vague")


class Scheduling(Base):
    def setUp(self):
        super().setUp()
        from lutin import scheduled_tasks

        self.p = scheduled_tasks
        # Through the module: after the data update M-3 the task table holds them, the file is its copy (ADR 0025).
        scheduled_tasks._write([])

    def tearDown(self):
        self.p._write([])
        super().tearDown()

    def test_add_validation_and_deletion(self):
        for body in (
            {"name": "", "request": "x", "time": "08:00", "days": [0]},
            {"name": "a", "request": "x", "time": "8h", "days": [0]},
            {"name": "a", "request": "x", "time": "08:00", "days": []},
            {"name": "a", "request": "x", "time": "08:00", "days": [9]},
        ):
            self.assertEqual(request("POST", "/api/v1/scheduled-tasks", body=body)[0], 400, body)
        status, t = request(
            "POST",
            "/api/v1/scheduled-tasks",
            body={"name": "Matin", "request": "résume le dépôt", "time": "08:30", "days": [0, 1, 2]},
        )
        self.assertEqual(status, 201)
        state = request("GET", "/api/v1/scheduled-tasks")[1]["tasks"]
        self.assertEqual([x["name"] for x in state], ["Matin"])
        self.assertTrue(state[0]["next_run"])
        self.assertFalse(request("PATCH", "/api/v1/scheduled-tasks/" + t["id"], body={"active": False})[1]["active"])
        self.assertEqual(
            request("GET", "/api/v1/scheduled-tasks")[1]["tasks"][0]["next_run"],
            "",
            "en pause : pas de prochaine exécution",
        )
        self.assertEqual(request("DELETE", "/api/v1/scheduled-tasks/" + t["id"])[0], 200)
        self.assertEqual(request("DELETE", "/api/v1/scheduled-tasks/" + t["id"])[0], 404)

    def test_notification_channels_by_api_never_return_a_secret(self):
        from lutin import notifications

        notifications.path_of().unlink(missing_ok=True)
        status, _r = request(
            "POST",
            "/api/v1/notification-channels",
            body={"name": "Tel", "type": "gotify", "params": {"url": "http://h:8080", "jeton": "SECRET1"}},
        )
        self.assertEqual(status, 201)
        listing = request("GET", "/api/v1/notification-channels")[1]
        self.assertNotIn("SECRET1", json.dumps(listing))
        self.assertEqual([c["name"] for c in listing["channels"]], ["Tel"])
        self.assertEqual(
            request("POST", "/api/v1/notification-channels", body={"name": "x", "type": "inconnu", "params": {}})[0],
            400,
        )
        t = self.p.add("Matin", "x", "08:00", [0], notifier=listing["channels"][0]["id"])
        self.assertEqual(request("PATCH", "/api/v1/scheduled-tasks/" + t["id"], body={"notify": ""})[1]["notify"], "")
        self.assertEqual(request("PATCH", "/api/v1/scheduled-tasks/" + t["id"], body={"notify": "zzzz"})[0], 400)
        self.assertEqual(request("DELETE", "/api/v1/notification-channels/" + listing["channels"][0]["id"])[0], 200)

    def test_notifications_are_set_from_this_machine_only(self):
        A.SECURITY = S.Security(niveau=S.RESEAU, port=8777)
        status, _ = request(
            "POST",
            "/api/v1/notification-channels",
            headers=dict(self.session(), **{"X-Forwarded-For": "192.168.1.20"}),
            body={"name": "a", "type": "ntfy", "params": {"sujet": "x"}},
        )
        self.assertEqual(status, 403)

    def test_management_reserved_to_this_machine(self):
        A.SECURITY = S.Security(niveau=S.RESEAU, port=8777)
        status, _r = request(
            "POST",
            "/api/v1/scheduled-tasks",
            headers=dict(self.session(), **{"X-Forwarded-For": "192.168.1.20"}),
            body={"name": "a", "request": "x", "time": "08:00", "days": [0]},
        )
        self.assertEqual(status, 403, "un appareil appairé, ou un relais, ne planifie pas")
        self.assertEqual(self.p.read(), [])

    def test_due(self):
        from datetime import datetime

        t = {
            "actif": True,
            "heure": "08:30",
            "jours": [0, 1, 2, 3, 4],
            "cree": "2026-10-20T07:00:00",
            "derniere_exec": "",
        }
        monday = lambda h, m: datetime(2026, 10, 26, h, m)  # noqa: E731
        self.assertIsNone(self.p.due(t, monday(8, 29)), "pas avant l'heure")
        self.assertIsNotNone(self.p.due(t, monday(8, 31)))
        self.assertIsNotNone(self.p.due(t, monday(23, 0)), "PC allumé en retard : rattrapé le jour même")
        self.assertIsNone(
            self.p.due(dict(t, derniere_exec="2026-10-26T08:31:00"), monday(9, 0)), "déjà faite aujourd'hui"
        )
        self.assertIsNone(
            self.p.due(dict(t, cree="2026-10-26T09:00:00"), monday(9, 30)), "créée après l'heure : attend demain"
        )
        self.assertIsNone(self.p.due(t, datetime(2026, 10, 31, 9, 0)), "samedi : pas un jour choisi")
        self.assertIsNone(self.p.due(dict(t, actif=False), monday(9, 0)))

    @staticmethod
    def fake_turn(reply="voici", calls=None, events=()):
        """A turn that does what the real one does: adds the request, the reply (or nothing), and writes the conversation."""

        def turn(conv, text, emit, r, stop, depuis, identity="", read_only=False):
            if calls is not None:
                calls.append((conv["titre"], text, read_only, A.ACTIVE_TURNS.get(conv["id"]) is stop))
            conv["messages"].append({"role": "user", "content": text})
            if reply:
                conv["messages"].append({"role": "assistant", "content": reply})
            A.conv_write(conv)
            for e in events:
                emit(e)

        return turn

    def test_read_only_run_in_scheduled_conversation(self):
        t = self.p.add("Matin", "résume le dépôt", "08:30", [0, 1, 2, 3, 4, 5, 6])
        calls = []
        with mock.patch.object(A, "turn", side_effect=self.fake_turn(calls=calls)):
            run_id = self.p.execute(t["id"])
        self.assertEqual([(a[0], a[2], a[3]) for a in calls], [("⏰ Matin", True, True)])
        self.assertTrue(
            calls[0][1].startswith("(Tâche planifiée « Matin » lancée le "),
            "la demande est datée : le modèle sait quel jour et quelle heure il est",
        )
        self.assertTrue(calls[0][1].endswith("résume le dépôt"))
        self.assertEqual(A.ACTIVE_TURNS, {}, "la machine est libérée après la tâche")
        done = self.p.read()[0]
        self.assertEqual((done["derniere_conv"], done["derniere_etat"]), (run_id, "ok"))

    def test_task_keeps_one_conversation(self):
        t = self.p.add("Heure", "donne-moi l'heure", "19:00", [0, 1, 2, 3, 4, 5, 6])
        before = len(A.conv_list())
        with mock.patch.object(A, "turn", side_effect=self.fake_turn("il est 19 h")):
            first = self.p.execute(t["id"])
            second = self.p.execute(t["id"])
        self.assertEqual(first, second, "chaque exécution continue la même conversation")
        self.assertEqual(len(A.conv_list()), before + 1)
        messages = A.conv_read(first)["messages"]
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user", "assistant"])

    def test_deleted_conversation_is_recreated(self):
        t = self.p.add("Heure", "x", "19:00", [0, 1, 2, 3, 4, 5, 6])
        with mock.patch.object(A, "turn", side_effect=self.fake_turn()):
            first = self.p.execute(t["id"])
            A.conv_delete(first)
            second = self.p.execute(t["id"])
        self.assertNotEqual(first, second)
        self.assertEqual(A.conv_read(second)["titre"], "⏰ Heure")

    def test_silent_engine_is_never_a_silent_nothing_done(self):
        t = self.p.add("Heure", "x", "19:00", [0, 1, 2, 3, 4, 5, 6])
        with mock.patch.object(A, "turn", side_effect=self.fake_turn(reply="")):
            run_id = self.p.execute(t["id"])
        self.assertEqual(self.p.read()[0]["derniere_etat"], "erreur")
        last = A.conv_read(run_id)["messages"][-1]
        self.assertEqual(last["role"], "assistant")
        self.assertTrue(last["content"].startswith("⚠"), "le problème est écrit dans la conversation")

    def test_turn_error_is_written_to_conversation(self):
        t = self.p.add("Heure", "x", "19:00", [0, 1, 2, 3, 4, 5, 6])
        with mock.patch.object(
            A,
            "turn",
            side_effect=self.fake_turn(reply="", events=[{"type": "erreur", "texte": "Ollama ne répond pas"}]),
        ):
            run_id = self.p.execute(t["id"])
        self.assertEqual(self.p.read()[0]["derniere_etat"], "erreur")
        self.assertIn("Ollama ne répond pas", A.conv_read(run_id)["messages"][-1]["content"])

    def test_result_goes_to_the_linked_channel(self):
        from lutin import notifications

        sent = []
        with (
            mock.patch.object(notifications, "find", lambda i: {"id": i, "nom": "Tel"}),
            mock.patch.object(
                notifications, "send", lambda channel, titre, msg, opener=None: sent.append((channel, titre, msg))
            ),
        ):
            t = self.p.add("Heure", "x", "19:00", [0, 1, 2, 3, 4, 5, 6], notifier="abcd1234")
            with mock.patch.object(A, "turn", side_effect=self.fake_turn("il est 19 h")):
                self.p.execute(t["id"])
        self.assertEqual(sent, [("abcd1234", "⏰ Heure", "il est 19 h")])
        self.assertEqual(self.p.read()[0]["derniere_notif"], "ok")

    def test_failed_notification_is_reported_not_breaking_task(self):
        from lutin import notifications

        def broken(channel, titre, msg, opener=None):
            raise ValueError("« Tel » n'a pas répondu")

        with (
            mock.patch.object(notifications, "find", lambda i: {"id": i}),
            mock.patch.object(notifications, "send", broken),
        ):
            t = self.p.add("Heure", "x", "19:00", [0, 1, 2, 3, 4, 5, 6], notifier="abcd1234")
            with mock.patch.object(A, "turn", side_effect=self.fake_turn("ok")):
                self.p.execute(t["id"])
        done = self.p.read()[0]
        self.assertEqual(done["derniere_etat"], "ok")
        self.assertIn("n'a pas répondu", done["derniere_notif"])

    def test_unknown_channel_is_refused(self):
        with self.assertRaises(ValueError):
            self.p.add("a", "x", "08:00", [0], notifier="zzzz")

    def test_error_is_recorded_without_breaking_loop(self):
        t = self.p.add("Matin", "x", "08:30", [0, 1, 2, 3, 4, 5, 6])
        with mock.patch.object(A, "turn", side_effect=RuntimeError("boum")):
            self.p.execute(t["id"])
        self.assertEqual(self.p.read()[0]["derniere_etat"], "erreur")

    def test_no_start_while_a_reply_is_running(self):
        from datetime import datetime, timedelta

        t = self.p.add("Matin", "x", "00:00", [0, 1, 2, 3, 4, 5, 6])
        self.p.modify(t["id"], cree=(datetime.now() - timedelta(days=2)).isoformat(timespec="seconds"))
        A.ACTIVE_TURNS["abcdef12"] = threading.Event()
        try:
            with mock.patch.object(self.p, "execute") as ex:
                self.assertIsNone(self.p.run_first_due())
                ex.assert_not_called()
        finally:
            A.ACTIVE_TURNS.pop("abcdef12", None)
        with mock.patch.object(self.p, "execute") as ex:
            self.assertEqual(self.p.run_first_due(), t["id"])
            ex.assert_called_once_with(t["id"])


class Restart(Base):
    def test_refused_without_supervisor_or_container(self):
        status, r = request("POST", "/api/v1/lutin/restart", body={})
        self.assertEqual(status, 409)
        self.assertIn("lutin", r["error"]["message"])

    def test_with_supervisor(self):
        os.environ["LUTIN_SUPERVISE"] = "1"
        with mock.patch.object(access.threading, "Timer") as timer:
            self.assertEqual(request("POST", "/api/v1/lutin/restart", body={}), (200, {"restarting": True}))
            args = timer.call_args[0]
            self.assertEqual((args[0] > 0, args[1], args[2]), (True, os._exit, [access.RESTART_CODE]))
            timer.return_value.start.assert_called_once()
            A.ACTIVE_TURNS["abcd1234"] = object()
            try:
                status, r = request("POST", "/api/v1/lutin/restart", body={})
                self.assertEqual(status, 409)
                self.assertIn("réponse est en cours", r["error"]["message"])
            finally:
                A.ACTIVE_TURNS.pop("abcd1234", None)

    def test_supervisor_restarts_without_counting_a_failure(self):
        from lutin import cli

        codes = iter([access.RESTART_CODE] * 8 + [0])
        launches, messages = [], []
        r = cli.supervise(
            lambda first: (launches.append(first), next(codes))[1],
            attendre=lambda s: None,
            maximum=2,
            writer=messages.append,
        )
        self.assertEqual(
            (r, len(launches), launches[0], any(launches[1:])),
            (0, 9, True, False),
            "huit redémarrages d'affilée ne sont pas des pannes : le navigateur ne se rouvre pas",
        )
        self.assertTrue(all("Redémarrage demandé" in m for m in messages))


class Restore(Base):
    def archive(self):
        output = io.BytesIO()
        backup.export({"config": CONFIG.parent, "donnees": A.DATA, "memoire": A.MEMORY}, output)
        return output.getvalue()

    def test_restore_from_page(self):
        (A.MEMORY / "NOTE.md").write_text("avant", encoding="utf-8")
        raw = self.archive()
        (A.MEMORY / "NOTE.md").write_text("après", encoding="utf-8")
        status, r = request("POST", "/api/v1/backup/restore", {"Content-Type": "application/zip"}, raw=raw)
        self.assertEqual(status, 200, r)
        self.assertTrue(r["restart_needed"])
        self.assertEqual((A.MEMORY / "NOTE.md").read_text(encoding="utf-8"), "avant")
        self.assertTrue(Path(r["kept_before"]).is_file(), "l'état d'avant est gardé")
        (A.MEMORY / "NOTE.md").unlink()

    def test_archives_refused(self):
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("manifeste.json", "{}")
            z.writestr("../evil.txt", "x")
        status, _r = request("POST", "/api/v1/backup/restore", {"Content-Type": "application/zip"}, raw=bad.getvalue())
        self.assertEqual(status, 400)
        self.assertEqual(
            request("POST", "/api/v1/backup/restore", {"Content-Type": "application/zip"}, raw=b"pas un zip")[0], 400
        )
        self.assertEqual(
            request("POST", "/api/v1/backup/restore", {"Content-Type": "application/zip"}, raw=b"")[0], 400
        )
        self.assertFalse((A.MEMORY.parent / "evil.txt").exists())

    def test_refused_big_body_still_gets_its_answer(self):
        """A refusal answered without reading the body reset the caller's connection (it lost the answer): the server reads what remains after answering."""
        for _ in range(15):
            self.assertEqual(request("POST", "/api/v1/backup/restore", {"X-Token": "faux"}, raw=b"x" * 300_000)[0], 403)

    def test_restore_reserved_to_this_machine_and_authenticated(self):
        self.assertEqual(request("POST", "/api/v1/backup/restore", {"X-Token": "faux"}, raw=b"x")[0], 403)
        A.SECURITY = S.Security(niveau=S.RESEAU, port=8777)
        self.assertEqual(
            request("POST", "/api/v1/backup/restore", {"X-Token": A.TOKEN}, raw=b"x")[0], 401, "pas de session"
        )
        session = self.session()
        status, _r = request(
            "POST", "/api/v1/backup/restore", dict(session, **{"X-Forwarded-For": "192.168.1.50"}), raw=self.archive()
        )
        self.assertEqual(status, 403, "un appareil appairé ne restaure pas")


if __name__ == "__main__":
    unittest.main()
