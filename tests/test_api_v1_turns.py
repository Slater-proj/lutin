"""`POST /api/v1/conversations/{id}/turns`: the answer stream of the versioned API, on a real server with the fake engine of tests/test_engine.py.

What is fixed here: the English name of every event and of every field, the refusals that come before the stream, and the fact that nothing French
leaks: the source is read, and an event or a field the agent emits without an entry in `api_v1.EVENTS` fails a test."""

import ast
import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine, its temporary folders and a server at the « this machine » level (imported as a module: its tests do not run here)

from lutin import api_v1  # noqa: E402

A = T.A
SOURCE = Path(__file__).resolve().parent.parent / "src" / "lutin"


def api(method, path, body=None):
    request = urllib.request.Request(
        T.BASE + path,
        method=method,
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Token": A.TOKEN},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as refused:
        return refused.code, json.loads(refused.read().decode("utf-8"))


def turn(conversation, body, scenario=None, approve=None):
    """Sends a message and returns (status, events), or (status, error) when the turn is refused before the stream. `approve(event)` answers an approval request."""
    T.SCENARIO[:] = scenario or []
    request = urllib.request.Request(
        f"{T.BASE}/api/v1/conversations/{conversation}/turns",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Token": A.TOKEN},
    )
    events, seqs = [], []
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            content_type = response.headers.get("Content-Type")
            for raw in response:
                if not raw.strip():
                    continue  # the heartbeat of the stream
                events.append(T.drop_seq(json.loads(raw.decode("utf-8")), seqs))
                if events[-1]["type"] == "approval_request":
                    api(
                        "POST",
                        "/api/v1/approvals/" + events[-1]["id"],
                        {"approved": bool(approve and approve(events[-1]))},
                    )
            return response.status, content_type, events
    except urllib.error.HTTPError as refused:
        return refused.code, refused.headers.get("Content-Type"), json.loads(refused.read().decode("utf-8"))


def new_conversation():
    status, created = api("POST", "/api/v1/conversations", {})
    assert status == 201, (status, created)
    return created["id"]


def of_type(events, name):
    return [event for event in events if event["type"] == name]


class Stream(unittest.TestCase):
    def test_a_turn_streams_english_events_from_start_to_end(self):
        conversation = new_conversation()
        status, content_type, events = turn(
            conversation,
            {"message": "Hello", "thinking": True},
            [[{"thinking": "let me think"}, {"content": "Good "}, {"content": "morning"}]],
        )
        self.assertEqual((status, content_type), (200, "application/x-ndjson; charset=utf-8"))
        self.assertEqual(events[0], {"type": "start", "conversation_id": conversation})
        self.assertEqual("".join(event["text"] for event in of_type(events, "text")), "Good morning")
        self.assertEqual("".join(event["text"] for event in of_type(events, "thinking")), "let me think")
        self.assertEqual(sorted(events[-1]), ["conversation", "type"])
        self.assertEqual(
            (events[-1]["type"], sorted(events[-1]["conversation"]), events[-1]["conversation"]["id"]),
            ("end", ["id", "title"], conversation),
        )
        tokens, speed = of_type(events, "tokens"), of_type(events, "speed")
        self.assertEqual(sorted(tokens[-1]), ["measured", "total", "type", "used"])
        self.assertEqual(
            (tokens[-1]["used"], tokens[-1]["measured"]),
            (1300, True),
            "the figures of the fake engine: 1234 read + 66 written",
        )
        self.assertEqual(
            sorted(speed[-1]), ["load_s", "read_tokens_per_s", "tokens", "total_s", "type", "write_tokens_per_s"]
        )
        self.assertEqual(
            (speed[-1]["write_tokens_per_s"], speed[-1]["tokens"], speed[-1]["load_s"], speed[-1]["total_s"]),
            (33.0, 66, 1.5, 4.0),
        )
        english = {name for name, _ in api_v1.EVENTS.values()}
        self.assertEqual(sorted({event["type"] for event in events} - english), [], "no event keeps its French name")
        status, stored = api("GET", "/api/v1/conversations/" + conversation)
        self.assertEqual(
            [(m["role"], m["content"]) for m in stored["messages"] if m["role"] in ("user", "assistant")],
            [("user", "Hello"), ("assistant", "Good morning")],
        )

    def test_a_tool_call_waits_for_an_approval_answered_through_v1(self):
        conversation, asked = new_conversation(), []
        call = T.appel_outil("modifier", chemin="appli/moteur/code.py", ancien="return 1", nouveau="return 2")
        status, _, events = turn(
            conversation,
            {"message": "Change it"},
            [[call], [{"content": "Understood."}]],
            approve=lambda event: asked.append(event) or False,
        )
        self.assertEqual(status, 200)
        tool_call = of_type(events, "tool_call")[0]
        action = tool_call.pop("action_id")  # a call that changes something is an action (V2 EXECUTION-002)
        self.assertRegex(action, r"^a-[0-9a-f]{12}$")
        self.assertEqual(
            tool_call,
            {
                "type": "tool_call",
                "name": "modifier",
                "arguments": {"chemin": "appli/moteur/code.py", "ancien": "return 1", "nouveau": "return 2"},
            },
        )
        self.assertEqual(len(asked), 1)
        self.assertEqual(
            sorted(asked[0]),
            ["auto_approval_suspended", "can_remember", "detail", "diff", "id", "reason", "title", "type"],
        )
        self.assertIn("return 2", asked[0]["diff"])
        result = of_type(events, "tool_result")[0]
        self.assertEqual(result.pop("action_id"), action, "the observation carries the id of its action")
        self.assertEqual((sorted(result), result["name"]), (["name", "text", "type"], "modifier"))
        self.assertEqual(
            (T.PROJET / "appli" / "moteur" / "code.py").read_text(encoding="utf-8"),
            "def f():\n    return 1\n",
            "refused: the file is untouched",
        )
        self.assertEqual(events[-1]["type"], "end")

    def test_a_page_opened_again_reads_the_card_that_waits(self):
        """A page reloaded while a card waits did not receive it: it could only stop the answer (review of plan step 7). It reads it now, the same card as
        the stream's, and answers it; once answered, nothing waits."""
        conversation, seen = new_conversation(), []
        call = T.appel_outil("modifier", chemin="appli/moteur/code.py", ancien="return 1", nouveau="return 2")

        def read_again(event):
            seen.append(api("GET", "/api/v1/conversations/%s/approvals" % conversation))
            return False

        status, _, events = turn(
            conversation, {"message": "Change it"}, [[call], [{"content": "Understood."}]], approve=read_again
        )
        self.assertEqual(status, 200)
        streamed = of_type(events, "approval_request")[0]
        self.assertEqual(seen[0], (200, {"approvals": [streamed]}), "the card read again is the one the stream sent")
        self.assertEqual(
            api("GET", "/api/v1/conversations/%s/approvals" % conversation),
            (200, {"approvals": []}),
            "answered: nothing waits",
        )
        self.assertEqual(api("GET", "/api/v1/conversations/%s/approvals" % ("0" * 8))[0], 404)

    def test_a_failure_during_the_turn_is_an_error_event_with_a_code(self):
        status, _, events = turn(new_conversation(), {"message": "Hello"}, [[{"error": "model exploded"}]] * 6)
        self.assertEqual(status, 200)
        errors = of_type(events, "error")
        self.assertTrue(errors, [event["type"] for event in events])
        self.assertEqual(
            (sorted(errors[-1]), sorted(errors[-1]["error"]), errors[-1]["error"]["code"]),
            (["error", "type"], ["code", "message"], "turn_failed"),
        )
        self.assertEqual(events[-1]["type"], "end")


def upload(path, data, headers=None):
    request = urllib.request.Request(
        T.BASE + path, data=data, method="POST", headers=dict({"X-Token": A.TOKEN}, **(headers or {}))
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


class Uploads(unittest.TestCase):
    PNG = bytes([0x89]) + b"PNG" + bytes([0x0D, 0x0A, 0x1A, 0x0A]) + bytes(24)

    def test_what_was_uploaded_reaches_the_model_and_is_kept_with_the_message(self):
        image = upload("/api/v1/images", self.PNG)["id"]
        attachment = upload("/api/v1/attachments", b"The secret word is marmalade. " * 3, {"X-Name": "note.txt"})
        conversation = new_conversation()
        status, _, events = turn(
            conversation,
            {
                "message": "What does the note say?",
                "images": [image],
                "attachments": [{"id": attachment["id"], "name": attachment["name"]}],
            },
            [[{"content": "It says marmalade."}]],
        )
        self.assertEqual((status, events[-1]["type"]), (200, "end"))
        self.assertIn(
            "marmalade", json.dumps(T.RECUES[-1]["messages"]), "the text of the document was given to the model"
        )
        stored = api("GET", "/api/v1/conversations/" + conversation)[1]["messages"]
        user = next(m for m in stored if m["role"] == "user")
        self.assertEqual(user["images"], [image])
        self.assertEqual(
            user["pieces"],
            [{"id": attachment["id"], "nom": "note.txt"}],
            "stored messages keep the shape of the chat format",
        )

    def test_an_unknown_file_is_refused_before_the_stream(self):
        conversation = new_conversation()
        status, _, answer = turn(conversation, {"message": "Look", "images": ["ffffffffffffffffffff.png"]})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        status, _, answer = turn(
            conversation, {"message": "Look", "attachments": [{"id": "ffffffffffffffffffff.txt", "name": "x.txt"}]}
        )
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertEqual(api("GET", "/api/v1/conversations/" + conversation)[1]["messages"], [])


class Refusals(unittest.TestCase):
    """Before the stream: an ordinary v1 error, and nothing is created or left running."""

    def test_the_body_is_checked(self):
        conversation = new_conversation()
        fields = (
            "Champs acceptés : message, model, thinking, replace_from, images, attachments, workspace, machine, engine, queue."
        )
        for body in ({}, {"message": 3}, {"message": "Hello", "modele": "x"}, {"message": "Hello", "options": {}}):
            self.assertEqual(
                turn(conversation, body)[::2], (400, {"error": {"code": "invalid_request", "message": fields}}), body
            )
        self.assertEqual(
            turn(conversation, {"message": "  "})[::2],
            (
                400,
                {"error": {"code": "invalid_request", "message": "Écris un message (60 000 caractères au maximum)."}},
            ),
        )
        self.assertEqual(
            turn(conversation, {"message": "Hello", "replace_from": 7})[2]["error"]["code"], "invalid_request"
        )
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            self.assertEqual(
                turn(conversation, {"message": ""})[2],
                {"error": {"code": "invalid_request", "message": "Write a message (60,000 characters at most)."}},
            )
        self.assertEqual(api("GET", "/api/v1/conversations/" + conversation)[1]["messages"], [])

    def test_an_unknown_conversation_is_not_created(self):
        before = len(api("GET", "/api/v1/conversations")[1]["conversations"])
        self.assertEqual(
            turn("ffffffff", {"message": "Hello"})[::2],
            (404, {"error": {"code": "not_found", "message": "Conversation inconnue."}}),
        )
        self.assertEqual(len(api("GET", "/api/v1/conversations")[1]["conversations"]), before)

    def test_a_conversation_already_answering_and_too_many_turns(self):
        conversation = new_conversation()
        with mock.patch.dict(A.ACTIVE_TURNS, {conversation: threading.Event()}):
            status, _, answer = turn(conversation, {"message": "Hello"})
            self.assertEqual((status, answer["error"]["code"]), (409, "turn_running"))
        with mock.patch.object(A, "CONCURRENT_TURNS", 0):
            status, _, answer = turn(conversation, {"message": "Hello"})
            self.assertEqual(
                (status, sorted(answer["error"]), answer["error"]["code"]), (429, ["code", "message"], "too_many_turns")
            )
        self.assertNotIn(conversation, A.ACTIVE_TURNS)

    def test_the_memory_choice_route_stays_but_no_question_waits(self):
        """ADR 0019: the question « sheet or summary? » is no longer asked (the progress sheet for every conversation). The route stays for older
        clients: a valid answer gets 409, as an answer that came too late did; an invalid one is still refused."""
        conversation, path = new_conversation(), "/api/v1/conversations/{}/memory-choice"
        for choice in ("file", "summary"):
            self.assertEqual(
                api("POST", path.format(conversation), {"choice": choice, "remember": True}),
                (
                    409,
                    {
                        "error": {
                            "code": "no_pending_choice",
                            "message": "Plus de question en attente pour cette conversation.",
                        }
                    },
                ),
                choice,
            )
        for body in ({}, {"choice": "fichier"}, {"choice": "file", "remember": 1}, {"choice": "file", "garder": True}):
            status, answer = api("POST", path.format(conversation), body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)

    def test_the_french_route_keeps_its_names(self):
        events = T.chat("Bonjour", reponses=[[{"content": "Salut"}]])
        self.assertEqual((events[0]["type"], events[-1]["type"], T.texte_de(events)), ("debut", "fin", "Salut"))
        self.assertEqual(sorted(events[-1]["conversation"]), ["id", "titre"])


class Table(unittest.TestCase):
    """The stream is translated from a table: what the agent emits is read in the source, so that a new event or a new field cannot go out in French unnoticed."""

    @staticmethod
    def emitted():
        found = []
        for file in sorted(SOURCE.rglob("*.py")):  # packages too (agent is a package)
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Dict):
                    keys = [key.value if isinstance(key, ast.Constant) else None for key in node.keys]
                    kind = node.values[keys.index("type")] if "type" in keys else None
                    if isinstance(kind, ast.Constant):
                        found.append(
                            (file.name, node.lineno, kind.value, {key for key in keys if key and key != "type"}, False)
                        )
                elif isinstance(node, ast.Call) and node.args:
                    function = node.func
                    name = (
                        function.id
                        if isinstance(function, ast.Name)
                        else function.slice.value
                        if isinstance(function, ast.Subscript) and isinstance(function.slice, ast.Constant)
                        else ""
                    )
                    first = node.args[0]
                    if name != "emit":
                        continue
                    if isinstance(first, ast.Dict):
                        keys = [key.value if isinstance(key, ast.Constant) else None for key in first.keys]
                        kind = first.values[keys.index("type")] if "type" in keys else None
                        found.append(
                            (
                                file.name,
                                node.lineno,
                                kind.value if isinstance(kind, ast.Constant) else None,
                                set(),
                                True,
                            )
                        )
                    elif isinstance(first, ast.Call) and isinstance(first.func, ast.Name) and first.func.id == "dict":
                        kinds = [
                            keyword.value.value
                            for keyword in first.keywords
                            if keyword.arg == "type" and isinstance(keyword.value, ast.Constant)
                        ]
                        inner = [arg for arg in first.args if isinstance(arg, ast.Dict)]
                        if kinds:
                            found.append(
                                (
                                    file.name,
                                    node.lineno,
                                    kinds[0],
                                    {
                                        keyword.arg
                                        for keyword in first.keywords
                                        if keyword.arg and keyword.arg != "type"
                                    },
                                    True,
                                )
                            )
                        elif not inner:
                            found.append((file.name, node.lineno, None, set(), True))
                    else:
                        found.append((file.name, node.lineno, None, set(), True))
        return found

    def test_every_emitted_event_has_an_english_name(self):
        emitted = [entry for entry in self.emitted() if entry[4]]
        self.assertGreater(len(emitted), 30, "the reading of the source found the calls to emit")
        unknown = sorted((file, line, kind) for file, line, kind, _, _ in emitted if kind not in api_v1.EVENTS)
        self.assertEqual(unknown, [], "emitted without an entry in api_v1.EVENTS (file, line, type)")

    def test_every_field_of_an_event_has_an_english_name(self):
        unknown = sorted(
            (file, line, kind, sorted(fields - set(api_v1.EVENTS[kind][1])))
            for file, line, kind, fields, _ in self.emitted()
            if kind in api_v1.EVENTS and fields - set(api_v1.EVENTS[kind][1])
        )
        self.assertEqual(unknown, [], "fields without an English name in api_v1.EVENTS (file, line, type, fields)")

    def test_the_fields_given_through_a_variable(self):
        """Three events take their fields from a variable, which the reading of the source cannot see: they are checked on the functions that build them."""
        speed = A.compute_speed(
            {
                "eval_count": 66,
                "prompt_eval_count": 1234,
                "eval_duration": 2e9,
                "prompt_eval_duration": 5e8,
                "load_duration": 1.5e9,
                "total_duration": 4e9,
            }
        )
        self.assertEqual(sorted(set(speed) - set(api_v1.EVENTS["vitesse"][1])), [])
        self.assertEqual(sorted({"utilise", "total", "reel"} - set(api_v1.EVENTS["jetons"][1])), [])
        self.assertEqual(
            sorted({"medias", "medias_fichiers", "fichiers_joints"} - set(api_v1.EVENTS["resultat"][1])), []
        )

    def test_names_are_english_and_unique(self):
        names = [name for name, _ in api_v1.EVENTS.values()]
        self.assertEqual(len(names), len(set(names)))
        for name, fields in api_v1.EVENTS.values():
            for word in [name, *fields.values()]:
                self.assertRegex(word, r"^[a-z][a-z0-9_]*$")

    def test_translation_of_the_shapes_that_are_not_a_plain_renaming(self):
        self.assertEqual(
            api_v1.event(
                {
                    "type": "taches",
                    "liste": [
                        {"texte": "a", "etat": "fait"},
                        {"texte": "b", "etat": "en_cours"},
                        {"texte": "c", "etat": "a_faire"},
                    ],
                }
            ),
            {
                "type": "tasks",
                "tasks": [
                    {"text": "a", "state": "done"},
                    {"text": "b", "state": "in_progress"},
                    {"text": "c", "state": "todo"},
                ],
            },
        )
        self.assertEqual(
            api_v1.event({"type": "fin", "conversation": {"id": "0123abcd", "titre": "T"}}),
            {"type": "end", "conversation": {"id": "0123abcd", "title": "T"}},
        )
        self.assertEqual(
            api_v1.event({"type": "erreur", "texte": "boom"}),
            {"type": "error", "error": {"code": "turn_failed", "message": "boom"}},
        )
        self.assertEqual(api_v1.event({"type": "accord_retabli"}), {"type": "auto_approval_restored"})
        self.assertEqual(
            api_v1.event(
                {
                    "type": "approbation",
                    "id": "x",
                    "titre": "t",
                    "detail": "d",
                    "diff": "",
                    "raison": "r",
                    "suspendu": True,
                }
            ),
            {
                "type": "approval_request",
                "id": "x",
                "title": "t",
                "detail": "d",
                "diff": "",
                "reason": "r",
                "auto_approval_suspended": True,
            },
        )
        self.assertEqual(
            api_v1.event({"type": "something_new", "x": 1}),
            {"type": "something_new", "x": 1},
            "an unknown event goes through unchanged",
        )


if __name__ == "__main__":
    unittest.main()
