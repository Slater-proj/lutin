"""`/api/v1` (lutin.api_v1): the contract of the versioned English API, checked on a real server at the « network » level.

What is fixed here: the table of routes and the right each one declares (tests/fixtures/api_v1_routes.json), the shape of every answer field by field,
the shape of every error ({"error": {"code", "message"}}), and the refusals. A field renamed or a right loosened fails a test."""

import http.client
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-api-v1-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "project"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_CONFIG": str(_TEMP / "config.json"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
    "LUTIN_HORS_LIGNE": "1",
}.items():
    os.environ[key] = value
for folder in ("project", "donnees", "memoire"):
    (_TEMP / folder).mkdir(exist_ok=True)

from lutin import api_v1  # noqa: E402
from lutin import core as A  # noqa: E402
from lutin import security as S  # noqa: E402
from lutin.serving import LutinServer  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "api_v1_routes.json"
ELSEWHERE = {"X-Forwarded-For": "203.0.113.7"}  # relayed from another device: never « this machine's browser »


def call(method, path, headers=None, body=None, raw=None):
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
    sent = {"Host": "127.0.0.1:%d" % PORT}
    sent.update(headers or {})
    data = raw
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    if data is not None:
        sent["Content-Type"] = "application/json"
    connection.request(method, path, body=data, headers=sent)
    response = connection.getresponse()
    text = response.read().decode("utf-8", "replace")
    connection.close()
    try:
        return response.status, json.loads(text)
    except ValueError:
        return response.status, text


def setUpModule():
    global SERVER, PORT, OWNER, DEVICE
    for patch in (
        mock.patch.object(A, "SECURITY", S.Security(niveau=S.RESEAU)),
        mock.patch.object(A, "DEVICES", S.Devices()),
        mock.patch.object(A, "PIN_LIMITER", S.RateLimiter(10_000, 60)),
    ):
        patch.start()
        unittest.addModuleCleanup(patch.stop)
    SERVER = LutinServer(("127.0.0.1", 0), A.Handler)
    threading.Thread(target=SERVER.serve_forever, daemon=True).start()
    # the cleanups run last first: the server stops, then its socket closes
    unittest.addModuleCleanup(SERVER.server_close)
    unittest.addModuleCleanup(SERVER.shutdown)
    PORT = SERVER.server_address[1]
    session = {
        "Cookie": "{}={}".format(S.NAME_COOKIE, A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=True), "browser")),
        "X-Token": A.TOKEN,
    }
    OWNER = dict(session)  # the browser of this machine: may configure
    DEVICE = dict(session, **ELSEWHERE)  # a phone paired for writing: a session, no right to configure


def sample(template):
    return template.replace("{id}", "0123abcd")


class Table(unittest.TestCase):
    def test_the_route_table_is_the_recorded_contract(self):
        recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(
            api_v1.table(),
            recorded,
            "the v1 contract changed. Intended? Update tests/fixtures/api_v1_routes.json in the same commit.",
        )

    def test_every_route_declares_a_known_right_and_an_english_path(self):
        for entry in api_v1.table():
            self.assertIn(entry["right"], api_v1.RIGHTS)
            self.assertRegex(
                entry["path"], r"^/api/v1(/[a-z][a-z0-9-]*|/\{[a-z_]+\})+$", "kebab-case segments and {parameters}"
            )

    def test_no_route_is_declared_twice(self):
        keys = [(entry["method"], entry["path"]) for entry in api_v1.table()]
        self.assertEqual(len(keys), len(set(keys)))


class Rights(unittest.TestCase):
    """Checked by the dispatcher from the table, for every route, with empty requests: nothing is executed by a refused call."""

    def test_without_a_session_every_route_answers_401_with_a_code(self):
        for entry in api_v1.table():
            if entry["right"] == api_v1.PUBLIC:
                continue
            status, answer = call(
                entry["method"],
                sample(entry["path"]),
                ELSEWHERE,
                body={} if entry["method"] in api_v1.WITH_BODY else None,
            )
            self.assertEqual((status, answer["error"]["code"]), (401, "no_session"), entry)

    def test_a_session_without_the_page_token_answers_403(self):
        for entry in api_v1.table():
            if entry["right"] in (api_v1.PUBLIC, api_v1.READ):
                continue  # READ is the one right that asks no page token: tests/test_api_v1_files.py
            status, answer = call(
                entry["method"],
                sample(entry["path"]),
                {"Cookie": DEVICE["Cookie"]},
                body={} if entry["method"] in api_v1.WITH_BODY else None,
            )
            self.assertEqual((status, answer["error"]["code"]), (403, "page_token"), entry)

    def test_routes_reserved_to_the_configurator_refuse_a_paired_device(self):
        for entry in api_v1.table():
            if entry["right"] in (api_v1.CONFIGURATOR, api_v1.LOCAL):
                status, answer = call(
                    entry["method"],
                    sample(entry["path"]),
                    DEVICE,
                    body={} if entry["method"] in api_v1.WITH_BODY else None,
                )
                self.assertEqual(status, 403, entry)
                self.assertIn(answer["error"]["code"], ("configurator", "local_only"), entry)

    def test_an_unknown_address_tells_nothing_without_a_session(self):
        self.assertEqual(call("GET", "/api/v1/nothing-here", ELSEWHERE)[0], 401)
        self.assertEqual(
            call("GET", "/api/v1/nothing-here", DEVICE),
            (404, {"error": {"code": "not_found", "message": "Route inconnue."}}),
        )

    def test_a_write_from_another_site_is_refused_before_anything(self):
        refused = (403, {"error": {"code": "origin_not_allowed", "message": "origine non autorisée"}})
        self.assertEqual(
            call("POST", "/api/v1/conversations", dict(OWNER, Origin="https://evil.example"), body={}), refused
        )
        self.assertEqual(
            call("DELETE", "/api/v1/conversations/0123abcd", dict(OWNER, Origin="https://evil.example")), refused
        )
        self.assertEqual(
            call("POST", "/api/v1/conversations", dict(OWNER, Origin="https://evil.example"), raw=b"a" * 300_000),
            refused,
            "its body is read before the answer",
        )
        self.assertEqual(
            call("GET", "/api/v1/status", dict(OWNER, Host="evil.example")),
            (403, {"error": {"code": "host_not_allowed", "message": "nom d'hôte non autorisé"}}),
        )
        self.assertEqual(
            call("GET", "/api/etat", dict(OWNER, Host="evil.example")),
            (403, {"erreur": "nom d'hôte non autorisé"}),
            "the French routes keep their shape",
        )

    def test_patch_and_delete_exist_only_under_v1(self):
        self.assertEqual(call("DELETE", "/api/supprimer", OWNER)[0], 404)
        self.assertEqual(call("PATCH", "/api/reglages", OWNER, body={})[0], 404)


class Errors(unittest.TestCase):
    def test_wrong_method_unreadable_body_and_oversize(self):
        self.assertEqual(call("DELETE", "/api/v1/status", OWNER)[1]["error"]["code"], "method_not_allowed")
        self.assertEqual(call("DELETE", "/api/v1/status", OWNER)[0], 405)
        for raw in (b"{not json", b"[1, 2]", b'"text"'):
            self.assertEqual(
                call("POST", "/api/v1/conversations", OWNER, raw=raw),
                (
                    400,
                    {"error": {"code": "invalid_json", "message": "Le corps de la requête doit être un objet JSON."}},
                ),
                raw,
            )
        status, answer = call(
            "POST", "/api/v1/conversations", OWNER, raw=b'{"x": "' + b"a" * (api_v1.BODY_MAX + 10) + b'"}'
        )
        self.assertEqual((status, answer["error"]["code"]), (413, "too_large"))

    def test_a_body_that_is_not_used_is_read_before_the_answer(self):
        """An answer sent with the body unread resets the caller's connection and the answer is lost (WinError 10053 on Windows, most of the time)."""
        big = b"a" * (api_v1.BODY_MAX + 10)
        for attempt in range(3):
            status, answer = call("POST", "/api/v1/conversations", OWNER, raw=big)
            self.assertEqual((status, answer["error"]["code"]), (413, "too_large"), attempt)
            status, answer = call("DELETE", "/api/v1/status", OWNER, raw=big)
            self.assertEqual((status, answer["error"]["code"]), (405, "method_not_allowed"), attempt)

    def test_a_refused_body_has_been_read_to_its_end(self):
        """The same rule without a socket: the test above depends on timing (the reset does not happen every time), this one does not."""

        class Caller:
            close_connection = False

            def __init__(self, announced, sent):
                self.announced, self.rfile = announced, io.BytesIO(b"a" * sent)

            def _body_size(self):
                return self.announced

        caller = Caller(api_v1.BODY_MAX + 10, api_v1.BODY_MAX + 10)
        with self.assertRaises(api_v1.ApiError) as refused:
            api_v1._read_body(caller)
        self.assertEqual((refused.exception.status, caller.rfile.read(), caller.close_connection), (413, b"", False))
        caller = Caller(100, 100)
        api_v1.discard_body(caller)
        self.assertEqual(caller.rfile.read(), b"", "a body sent with a method that takes none")
        caller = Caller(api_v1.DISCARD_MAX + 1, 100)
        with self.assertRaises(api_v1.ApiError):
            api_v1._read_body(caller)
        self.assertEqual(
            (caller.rfile.tell(), caller.close_connection),
            (0, True),
            "beyond the bound nothing is read, and the connection is closed",
        )

    def test_a_connection_that_sends_nothing_does_not_hold_a_thread_forever(self):
        """Without a timeout, a client that opens connections and sends nothing (or trickles a body) holds one thread each, without end."""
        self.assertIsNotNone(A.Handler.timeout)
        self.assertLessEqual(A.Handler.timeout, 120)

    def test_an_upload_without_the_right_is_refused_before_its_body_is_kept(self):
        """An upload route accepts up to 1 GiB: read into memory before the right is checked, a few requests without a session would exhaust the memory."""

        class Caller:
            close_connection = False
            path = "/api/v1/backup/restore"

            def __init__(self, sent):
                self.rfile, self.sent, self.reads = io.BytesIO(b"a" * sent), sent, []
                read = self.rfile.read
                self.rfile.read = lambda n=-1: self.reads.append(n) or read(n)

            def _body_size(self):
                return self.sent

            def _is_authenticated(self):
                return False

            def _send(self, status, payload, *rest):
                self.answer = (status, payload["error"]["code"])

        caller = Caller(2 * 1024 * 1024)
        api_v1.dispatch(caller, "POST")
        self.assertEqual(caller.answer, (401, "no_session"))
        self.assertTrue(
            caller.reads and max(caller.reads) <= 65536,
            f"the refused body is drained in bounded chunks, never read in one piece: {caller.reads[:3]}",
        )
        self.assertEqual(caller.rfile.read(), b"", "and drained to its end, so the caller's connection is not reset")

    def test_a_length_that_is_not_a_number_is_refused_without_waiting_for_a_body(self):
        status, answer = call("POST", "/api/v1/conversations", dict(OWNER, **{"Content-Length": "abc"}))
        self.assertEqual((status, answer["error"]["code"]), (413, "too_large"))
        status, answer = call("POST", "/api/v1/conversations", dict(OWNER, **{"Content-Length": "-5"}))
        self.assertEqual((status, answer["error"]["code"]), (413, "too_large"))

    def test_messages_follow_the_language_and_codes_do_not(self):
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            self.assertEqual(
                call("GET", "/api/v1/status", ELSEWHERE),
                (401, {"error": {"code": "no_session", "message": "Sign-in required."}}),
            )
            self.assertEqual(
                call("GET", "/api/v1/conversations/ffffffff", OWNER),
                (404, {"error": {"code": "not_found", "message": "Unknown conversation."}}),
            )
        self.assertEqual(
            call("GET", "/api/v1/conversations/ffffffff", OWNER),
            (404, {"error": {"code": "not_found", "message": "Conversation inconnue."}}),
        )

    def test_an_identifier_cannot_leave_the_conversations_folder(self):
        for identifier in ("..%2F..%2Fconfig", "%2e%2e", "0123abcd.json", "A" * 8):
            status, answer = call("GET", "/api/v1/conversations/" + identifier, OWNER)
            self.assertEqual((status, answer["error"]["code"]), (404, "not_found"), identifier)


class Status(unittest.TestCase):
    def test_the_shape_of_the_status(self):
        status, answer = call("GET", "/api/v1/status", OWNER)
        self.assertEqual(status, 200)
        self.assertEqual(
            sorted(answer),
            [
                "access",
                "active_turns",
                "automatic",
                "can_open_files",
                "engine",
                "installed_models",
                "language",
                "model",
                "new_version",
                "offline",
                "pending_approvals",
                "restart",
                "turns",
                "version",
                "workspace",
            ],
        )
        self.assertEqual(answer["turns"], [], "no turn runs")
        self.assertEqual(
            answer["access"],
            {"level": "network", "can_configure": True, "read_only": False, "here": True, "docker": False},
        )
        self.assertEqual(sorted(answer["engine"]), ["id", "name", "place", "running"])
        self.assertEqual(
            (answer["engine"]["id"], answer["engine"]["running"]), ("ollama", False), "no engine answers in this test"
        )
        self.assertEqual((answer["language"], answer["offline"], answer["version"]), ("fr", True, A.VERSION))
        self.assertEqual(answer["workspace"], {"path": str(A.ROOT)})
        self.assertEqual(
            (answer["active_turns"], answer["pending_approvals"], answer["installed_models"]), ([], [], [])
        )
        self.assertIsInstance(answer["model"], str)

    def test_the_status_says_where_each_running_turn_is(self):
        from lutin import turn_state

        stop = threading.Event()
        turn = turn_state.begin("c-status", stop)
        self.addCleanup(turn_state.end, turn)
        turn_state.phase("c-status", turn_state.TOOL, "executer", step=2)
        shown = call("GET", "/api/v1/status", OWNER)[1]["turns"]
        self.assertEqual(
            [sorted(one) for one in shown],
            [
                [
                    "conversation",
                    "detail",
                    "elapsed_s",
                    "holder",
                    "idle_s",
                    "messages_from",
                    "name",
                    "phase",
                    "state",
                    "step",
                ]
            ],
        )
        self.assertEqual(
            [(one["conversation"], one["state"], one["phase"], one["step"], one["detail"]) for one in shown],
            [("c-status", "running", "tool", 2, "executer")],
        )
        with turn_state.waiting("c-status", "Write notes.txt"):
            waits = call("GET", "/api/v1/status", OWNER)[1]["turns"][0]
            self.assertEqual((waits["state"], waits["detail"]), ("waiting_approval", "Write notes.txt"))
        stop.set()
        self.assertEqual(call("GET", "/api/v1/status", OWNER)[1]["turns"][0]["state"], "cancelled")
        turn_state.end(turn)
        self.assertEqual(call("GET", "/api/v1/status", OWNER)[1]["turns"], [])

    def test_the_status_names_what_holds_each_running_turn(self):
        """Maintainer, 2.0.0rc1: a new conversation said « Lutin works... » while another answer, a task or a mission had the engine. Each running turn
        says what it is (`holder`: conversation, task or mission) and its name, so that the page can say it and link to it."""
        from lutin import mission, scheduled_tasks, turn_state

        chat = A.conv_new()
        A.conv_rename(chat["id"], "Question du matin")
        job = A.conv_new()
        project = A.conv_new()
        stops = {name: threading.Event() for name in ("chat", "job", "project", "gone")}
        ids = {"chat": chat["id"], "job": job["id"], "project": project["id"], "gone": "0123abcd"}
        for name, stop in stops.items():
            turn = turn_state.begin(ids[name], stop)
            self.addCleanup(turn_state.end, turn)
        task = {"id": "t1", "nom": "Revue du soir", "derniere_conv": job["id"]}
        recorded = {"id": "m1", "nom": "Ranger les notes", "lie": True, "conv": project["id"], "etat": "en_cours"}
        with (
            mock.patch.object(scheduled_tasks, "read", return_value=[task]),
            mock.patch.dict(scheduled_tasks.RUNNING, {"t1": threading.Event()}),
            mock.patch.object(mission, "read", return_value=[recorded]),
        ):
            shown = {
                one["conversation"]: (one["holder"], one["name"])
                for one in call("GET", "/api/v1/status", OWNER)[1]["turns"]
            }
        self.assertEqual(
            shown,
            {
                chat["id"]: ("conversation", "Question du matin"),
                job["id"]: ("task", "Revue du soir"),
                project["id"]: ("mission", "Ranger les notes"),
                "0123abcd": ("conversation", ""),
            },
        )
        # a task that does not work now does not hold anything: its conversation is an ordinary one
        with (
            mock.patch.object(scheduled_tasks, "read", return_value=[task]),
            mock.patch.object(mission, "read", return_value=[]),
        ):
            shown = {one["conversation"]: one["holder"] for one in call("GET", "/api/v1/status", OWNER)[1]["turns"]}
        self.assertEqual(shown[job["id"]], "conversation")

    def test_a_paired_device_reads_the_status_and_learns_it_cannot_configure(self):
        status, answer = call("GET", "/api/v1/status", DEVICE)
        self.assertEqual(
            (status, answer["access"]),
            (200, {"level": "network", "can_configure": False, "read_only": False, "here": False, "docker": False}),
        )


class Conversations(unittest.TestCase):
    def test_life_of_a_conversation(self):
        status, created = call("POST", "/api/v1/conversations", OWNER, body={})
        self.assertEqual(status, 201)
        self.assertEqual(
            sorted(created),
            [
                "context",
                "created_at",
                "id",
                "messages",
                "pinned",
                "speed",
                "summary",
                "temporary",
                "title",
                "updated_at",
            ],
        )
        self.assertEqual(
            (created["messages"], created["pinned"], created["summary"], created["context"], created["speed"]),
            ([], False, "", None, None),
        )
        identifier = created["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/conversations/" + identifier, OWNER))

        status, listed = call("GET", "/api/v1/conversations", OWNER)
        self.assertEqual(status, 200)
        entry = next(c for c in listed["conversations"] if c["id"] == identifier)
        self.assertEqual(
            sorted(entry), ["id", "message_count", "origin_machine", "pinned", "project", "title", "updated_at"]
        )
        self.assertEqual((entry["message_count"], entry["pinned"]), (0, False))

        status, updated = call(
            "PATCH", "/api/v1/conversations/" + identifier, OWNER, body={"title": "  Budget 2027  ", "pinned": True}
        )
        self.assertEqual((status, updated["title"], updated["pinned"]), (200, "Budget 2027", True))
        self.assertEqual(call("GET", "/api/v1/conversations/" + identifier, OWNER)[1]["title"], "Budget 2027")
        self.assertEqual(A.conv_read(identifier)["titre"], "Budget 2027", "the same state as the French routes")

        for wrong in ({}, {"title": ""}, {"title": 3}, {"pinned": "yes"}, {"titre": "x"}, {"title": "x", "other": 1}):
            status, answer = call("PATCH", "/api/v1/conversations/" + identifier, OWNER, body=wrong)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), wrong)

        self.assertEqual(
            call("POST", "/api/v1/conversations/" + identifier + "/stop", OWNER, body={}), (200, {"was_running": False})
        )
        self.assertEqual(call("DELETE", "/api/v1/conversations/" + identifier, OWNER), (200, {"deleted": True}))
        self.assertEqual(call("GET", "/api/v1/conversations/" + identifier, OWNER)[0], 404)
        self.assertEqual(call("DELETE", "/api/v1/conversations/" + identifier, OWNER)[0], 404)

    def test_the_figures_of_the_last_answer_come_with_the_conversation(self):
        """Maintainer, 2026-11-22, « indications à la LM Studio »: the room taken in the context and the speed stay under the field once the answer is written."""
        identifier = call("POST", "/api/v1/conversations", OWNER, body={})[1]["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/conversations/" + identifier, OWNER))
        stored = A.conv_read(identifier)
        stored.update(
            jetons={"utilise": 3200, "total": 8192},
            vitesse={"ecriture": 54.2, "lecture": 900, "chargement": 2.1, "total": 9.8, "jetons": 412},
        )
        A.conv_write(stored)
        answer = call("GET", "/api/v1/conversations/" + identifier, OWNER)[1]
        self.assertEqual(answer["context"], {"used": 3200, "total": 8192})
        self.assertEqual(
            answer["speed"],
            {"write_tokens_per_s": 54.2, "read_tokens_per_s": 900, "load_s": 2.1, "total_s": 9.8, "tokens": 412},
        )

    def test_a_new_conversation_is_named_by_the_model_through_the_engine_in_use(self):
        """Parity with the old page (its /api/titre-ia after the first answer), which only spoke to Ollama: the title now comes from the engine in use."""
        from lutin import agent

        identifier = call("POST", "/api/v1/conversations", OWNER, body={})[1]["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/conversations/" + identifier, OWNER))
        stored = A.conv_read(identifier)
        stored["messages"] = [
            {"role": "user", "content": "How much should we spend in 2027?"},
            {"role": "assistant", "content": "Here is a plan."},
        ]
        A.conv_write(stored)
        asked = []
        here = {"destination": lambda: "http://127.0.0.1:9"}  # the outbound gate asks every engine where it is
        engine = mock.Mock(
            **here,
            chat=lambda body, timeout: (
                asked.append(body) or {"message": {"content": "<think>hmm</think> « Budget   2027 » "}}
            ),
        )
        with mock.patch.object(agent, "current_engine", return_value=engine):
            status, answer = call("POST", "/api/v1/conversations/" + identifier + "/ai-title", OWNER, body={})
        self.assertEqual(
            (status, answer),
            (200, {"title": "Budget 2027", "applied": True}),
            "thinking aloud and quotes are taken out",
        )
        self.assertEqual(A.conv_read(identifier)["titre"], "Budget 2027")
        self.assertIn("[U] How much should we spend in 2027?", asked[0]["messages"][0]["content"])
        self.assertIs(asked[0]["think"], False)
        with mock.patch.object(
            agent,
            "current_engine",
            return_value=mock.Mock(**here, chat=lambda body, timeout: {"message": {"content": "  "}}),
        ):
            self.assertEqual(
                call("POST", "/api/v1/conversations/" + identifier + "/ai-title", OWNER, body={})[0],
                502,
                "a model that answers nothing",
            )
        stored = A.conv_read(identifier)
        stored["titre"] = "🎯 Mission: budget"
        A.conv_write(stored)
        self.assertEqual(
            call("POST", "/api/v1/conversations/" + identifier + "/ai-title", OWNER, body={})[1],
            {"title": "🎯 Mission: budget", "applied": False},
            "a mission keeps its name",
        )
        self.assertEqual(call("POST", "/api/v1/conversations/nope0000/ai-title", OWNER, body={})[0], 404)

    def test_the_map_of_the_project_is_rebuilt_on_demand(self):
        """« /plan » of the old page (parity): the rebuild starts in the background and the answer comes at once."""
        with mock.patch.object(api_v1._m, "refresh_plan") as refresh:
            self.assertEqual(call("POST", "/api/v1/projects/map/refresh", OWNER, body={}), (202, {"started": True}))
        refresh.assert_called_once_with(force=True)
        self.assertEqual(call("POST", "/api/v1/projects/map/refresh", {}, body={})[0], 401)

    def test_a_conversation_that_is_answering_cannot_be_renamed_or_deleted(self):
        identifier = call("POST", "/api/v1/conversations", OWNER, body={})[1]["id"]
        stop = threading.Event()
        A.ACTIVE_TURNS[identifier] = stop
        try:
            for method, body in (("PATCH", {"title": "x"}), ("DELETE", None)):
                status, answer = call(method, "/api/v1/conversations/" + identifier, OWNER, body=body)
                self.assertEqual((status, answer["error"]["code"]), (409, "turn_running"), method)
            self.assertIn(identifier, call("GET", "/api/v1/status", OWNER)[1]["active_turns"])
            self.assertEqual(
                call("POST", "/api/v1/conversations/" + identifier + "/stop", OWNER, body={}),
                (200, {"was_running": True}),
            )
            self.assertTrue(stop.is_set(), "the running turn was told to stop")
        finally:
            A.ACTIVE_TURNS.pop(identifier, None)
        self.assertEqual(call("DELETE", "/api/v1/conversations/" + identifier, OWNER)[0], 200)

    def test_a_paired_device_may_use_its_conversations(self):
        status, created = call("POST", "/api/v1/conversations", DEVICE, body={})
        self.assertEqual(status, 201)
        self.assertEqual(call("DELETE", "/api/v1/conversations/" + created["id"], DEVICE)[0], 200)


class Approvals(unittest.TestCase):
    def test_an_approval_is_answered_once(self):
        pending = A.PendingApproval("Run a command", "git push", conv="c0ffee00")
        self.addCleanup(lambda: A.PendingApproval.PENDING.pop(pending.id, None))
        self.assertIn("c0ffee00", call("GET", "/api/v1/status", OWNER)[1]["pending_approvals"])
        for wrong in ({}, {"approved": "yes"}, {"ok": True}):
            self.assertEqual(call("POST", "/api/v1/approvals/" + pending.id, OWNER, body=wrong)[0], 400, wrong)
        self.assertFalse(pending.event.is_set())
        self.assertEqual(
            call(
                "POST", "/api/v1/approvals/" + pending.id, OWNER, body={"approved": True, "restore_auto_approval": True}
            ),
            (200, {"approved": True}),
        )
        self.assertTrue(pending.event.is_set() and pending.ok and pending.reenable)
        status, answer = call("POST", "/api/v1/approvals/unknown", OWNER, body={"approved": False})
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"))


if __name__ == "__main__":
    unittest.main()
