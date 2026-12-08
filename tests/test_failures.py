"""The failure taxonomy (V2 RUNTIME-011): every error path maps to one category, and each category has a strategy.

The table tests read the code: every exception class Lutin defines, every error code its answers carry and every error
event it emits must have a category; then the errors of Python and of the standard library that Lutin's paths meet
(timeouts, refused connections, HTTP statuses, disk and JSON errors...) are checked one by one. The last classes check
that the category reaches the event envelope and the traces (ADR 0027), without changing what the person or the model
reads.
"""

import ast
import asyncio
import concurrent.futures
import errno
import importlib
import json
import socket
import sqlite3
import ssl
import subprocess
import threading
import unittest
import urllib.error
from io import BytesIO
from pathlib import Path
from unittest import mock

import test_agent_model_call as MC  # the scripted engine and its temporary folders (its tests do not run here)

import lutin  # noqa: E402
from lutin import events, failures, offline  # noqa: E402
from lutin.agent import tool_calls  # noqa: E402
from lutin import core as _m  # noqa: E402
from lutin import loop_detection, tools  # noqa: E402
from lutin import turn_runner  # noqa: E402
from lutin.api_v1 import remote  # noqa: E402
from lutin.api_v1.routing import ApiError  # noqa: E402

SRC = Path(lutin.__file__).resolve().parent
SKIPPED_MODULES = frozenset({"lutin.__main__", "lutin.cli.__main__"})  # they run Lutin when imported


def _module_name(path):
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def defined_exceptions():
    """Every exception class defined at the top of a module of src/lutin (read from the code, then imported)."""
    found = []
    for path in sorted(SRC.rglob("*.py")):
        name = _module_name(path)
        if name in SKIPPED_MODULES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        classes = [node.name for node in tree.body if isinstance(node, ast.ClassDef) and node.bases]
        if not classes:
            continue
        module = importlib.import_module(name)
        for class_name in classes:
            cls = getattr(module, class_name, None)
            if isinstance(cls, type) and issubclass(cls, BaseException):
                found.append(cls)
    return found


def written_codes():
    """The error codes Lutin's answers carry: the first string of `ApiError(...)`, `error(...)` and `TurnRefused(...)`
    calls, the relay's table and the seat codes."""
    codes = set()
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if called not in ("ApiError", "error", "_error", "TurnRefused"):
                continue
            for argument in node.args[:2]:
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    value = argument.value
                    if value and value.replace("_", "").isalpha() and value.islower():
                        codes.add(value)
    codes.update(remote.RELAY_ERRORS.values())
    codes.update(
        (
            turn_runner.TURN_RUNNING,
            turn_runner.TOO_MANY_TURNS,
            turn_runner.WORKSPACE_CONFLICT,
            turn_runner.QUEUE_FULL,
            turn_runner.CANCELLED,
        )
    )
    return codes


def http_error(code, headers=None):
    return urllib.error.HTTPError("http://x", code, "err", headers or {}, BytesIO(b""))


def bare(cls):
    """An instance without calling its constructor (some take a state or a code): the class decides."""
    return cls.__new__(cls)


# The error paths of Lutin, one per line: (what is raised or returned, its category).
TABLE = [
    # Lutin's own
    (_m.ToolError("Fichier introuvable."), failures.TOOL),
    (_m.ToolError("Chemin refusé.", category=failures.SECURITY), failures.SECURITY),
    (_m.TurnStopped(), failures.CANCEL),
    (offline.OfflineError("mode hors ligne"), failures.SECURITY),
    (turn_runner.TurnRefused(turn_runner.TOO_MANY_TURNS), failures.RATE_LIMIT),
    (turn_runner.TurnRefused(turn_runner.QUEUE_FULL), failures.RATE_LIMIT),
    (turn_runner.TurnRefused(turn_runner.TURN_RUNNING), failures.RATE_LIMIT),
    (turn_runner.TurnRefused(turn_runner.WORKSPACE_CONFLICT), failures.VALIDATION),
    (turn_runner.TurnRefused(turn_runner.CANCELLED), failures.CANCEL),
    (ApiError(400, "invalid_request", "x"), failures.VALIDATION),
    (ApiError(403, "local_only", "x"), failures.SECURITY),
    (ApiError(403, "configurator", "x"), failures.PERMISSION),
    (ApiError(503, "engine_unreachable", "x"), failures.TRANSPORT),
    (ApiError(400, "a_code_nobody_knows", "x"), failures.VALIDATION),
    # the network and the engines
    (TimeoutError("timed out"), failures.TIMEOUT),
    (ConnectionRefusedError(10061, "refused"), failures.TRANSPORT),
    (ConnectionResetError(), failures.TRANSPORT),
    (ConnectionAbortedError(), failures.TRANSPORT),
    (BrokenPipeError(), failures.TRANSPORT),
    (socket.gaierror(11001, "getaddrinfo failed"), failures.TRANSPORT),
    (ssl.SSLError(1, "bad handshake"), failures.TRANSPORT),
    (urllib.error.URLError(ConnectionRefusedError(10061, "refused")), failures.TRANSPORT),
    (urllib.error.URLError(TimeoutError("timed out")), failures.TIMEOUT),
    (urllib.error.URLError("refused"), failures.TRANSPORT),
    (urllib.error.URLError(offline.OfflineError("mode hors ligne")), failures.SECURITY),
    (http_error(400), failures.PROVIDER),
    (http_error(401), failures.PERMISSION),
    (http_error(403), failures.PERMISSION),
    (http_error(404), failures.DEPENDENCY),
    (http_error(408), failures.TIMEOUT),
    (http_error(413), failures.CONTEXT_OVERFLOW),
    (http_error(429), failures.RATE_LIMIT),
    (http_error(500), failures.PROVIDER),
    (http_error(502), failures.PROVIDER),
    (http_error(503), failures.PROVIDER),
    (http_error(504), failures.TIMEOUT),
    # processes
    (subprocess.TimeoutExpired("cmd", 1), failures.TIMEOUT),
    (subprocess.CalledProcessError(1, "cmd"), failures.TOOL),
    (ChildProcessError(), failures.TOOL),
    (ProcessLookupError(), failures.TOOL),
    # files and the store
    (FileNotFoundError(2, "No such file"), failures.DEPENDENCY),
    (PermissionError(13, "Access denied"), failures.PERMISSION),
    (IsADirectoryError(), failures.VALIDATION),
    (NotADirectoryError(), failures.VALIDATION),
    (FileExistsError(), failures.VALIDATION),
    (OSError(errno.ENOSPC, "No space left on device"), failures.PERSISTENCE),
    (OSError(errno.EIO, "I/O error"), failures.PERSISTENCE),
    (BlockingIOError(), failures.PERSISTENCE),
    (sqlite3.OperationalError("database is locked"), failures.PERSISTENCE),
    (sqlite3.IntegrityError("UNIQUE constraint failed"), failures.PERSISTENCE),
    (sqlite3.DatabaseError("file is not a database"), failures.PERSISTENCE),
    # data
    (json.JSONDecodeError("Expecting value", "", 0), failures.VALIDATION),
    (ValueError("bad"), failures.VALIDATION),
    (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"), failures.VALIDATION),
    # missing pieces
    (ImportError("no module"), failures.DEPENDENCY),
    (ModuleNotFoundError("no module"), failures.DEPENDENCY),
    (MemoryError(), failures.DEPENDENCY),
    # stops
    (KeyboardInterrupt(), failures.CANCEL),
    (InterruptedError(), failures.CANCEL),
    (concurrent.futures.CancelledError(), failures.CANCEL),
    (asyncio.CancelledError(), failures.CANCEL),
    # faults of Lutin itself
    (KeyError("x"), failures.INTERNAL),
    (TypeError("x"), failures.INTERNAL),
    (AttributeError("x"), failures.INTERNAL),
    (IndexError("x"), failures.INTERNAL),
    (ZeroDivisionError(), failures.INTERNAL),
    (AssertionError(), failures.INTERNAL),
    (RecursionError(), failures.INTERNAL),
    (NotImplementedError(), failures.INTERNAL),
    (RuntimeError("x"), failures.INTERNAL),
    (Exception("x"), failures.INTERNAL),
    (SystemExit(1), failures.INTERNAL),
    # statuses and codes given as such
    (429, failures.RATE_LIMIT),
    (503, failures.PROVIDER),
    (200, failures.INTERNAL),
    (True, failures.INTERNAL),
    ("invalid_request", failures.VALIDATION),
    ("too_many_turns", failures.RATE_LIMIT),
    ("timeout", failures.TIMEOUT),
    ("a_code_nobody_knows", failures.INTERNAL),
    (None, failures.INTERNAL),
]


class TheCategories(unittest.TestCase):
    def test_the_fourteen_categories_of_the_requirement(self):
        self.assertEqual(
            failures.CATEGORIES,
            (
                "transport",
                "provider",
                "model",
                "tool",
                "validation",
                "permission",
                "security",
                "timeout",
                "cancel",
                "persistence",
                "context_overflow",
                "rate_limit",
                "dependency",
                "internal",
            ),
        )

    def test_every_category_has_one_strategy(self):
        self.assertEqual(set(failures.STRATEGIES), set(failures.CATEGORIES))
        for category, strategy in failures.STRATEGIES.items():
            with self.subTest(category=category):
                self.assertIn(strategy.retry, (failures.NEVER, failures.BACKOFF, failures.CHANGED))
                self.assertTrue(strategy.person.strip())
                self.assertTrue(strategy.model.strip())
        self.assertIs(failures.strategy("unknown"), failures.STRATEGIES[failures.INTERNAL])

    def test_only_what_cannot_have_acted_is_retried_as_it_is(self):
        """The same request again is only for a call that did not reach anyone (RUNTIME-012): never for a tool, a
        refusal or a timeout (a command that ran out of time may have acted)."""
        same = {c for c, s in failures.STRATEGIES.items() if s.retry == failures.BACKOFF}
        self.assertEqual(same, {failures.TRANSPORT, failures.RATE_LIMIT})
        for category in (failures.TOOL, failures.PERMISSION, failures.SECURITY, failures.TIMEOUT, failures.CANCEL):
            self.assertEqual(failures.strategy(category).retry, failures.NEVER, category)

    def test_every_table_value_is_a_category(self):
        for table in (failures.BY_CLASS, failures.BUILTIN, failures.HTTP, failures.ERROR_CODES, failures.ENGINE_KINDS):
            for key, category in table.items():
                self.assertIn(category, failures.CATEGORIES, key)


class EveryErrorPath(unittest.TestCase):
    def test_every_exception_class_of_lutin_has_its_category(self):
        classes = defined_exceptions()
        self.assertGreater(len(classes), 30, "the reading of the code found the classes")
        names = set()
        for cls in classes:
            name = f"{cls.__module__}.{cls.__qualname__}"
            names.add(name)
            with self.subTest(exception=name):
                self.assertIn(name, failures.BY_CLASS, "a new exception class needs its category in failures.BY_CLASS")
                self.assertEqual(failures.classify(bare(cls)), failures.BY_CLASS[name])
        self.assertEqual(sorted(set(failures.BY_CLASS) - names), [], "no category for a class that is gone")

    def test_every_error_code_lutin_answers_has_its_category(self):
        codes = written_codes()
        self.assertGreater(len(codes), 40, "the reading of the code found the codes")
        for code in sorted(codes):
            with self.subTest(code=code):
                self.assertIn(code, failures.ERROR_CODES)
                self.assertIn(failures.classify(code), failures.CATEGORIES)

    def test_the_table_of_error_paths(self):
        for error, expected in TABLE:
            with self.subTest(error=repr(error)):
                self.assertEqual(failures.classify(error), expected)

    def test_each_path_has_exactly_one_category(self):
        for error, _expected in TABLE:
            self.assertEqual(sum(failures.classify(error) == c for c in failures.CATEGORIES), 1, repr(error))

    def test_the_engine_kinds_of_the_model_call(self):
        self.assertEqual(
            failures.ENGINE_KINDS,
            {
                "gabarit": failures.MODEL,
                "repetition": failures.MODEL,
                "outil": failures.MODEL,
                "contexte": failures.CONTEXT_OVERFLOW,
                "plantage": failures.PROVIDER,
            },
        )

    def test_every_error_event_in_the_code_gives_its_category(self):
        """An `{"type": "erreur", ...}` written in the code names its category (the envelope's default, `internal`,
        is for an error event nobody classified)."""
        missing, seen = [], 0
        for path in SRC.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Dict):
                    continue
                keys = {k.value: v for k, v in zip(node.keys, node.values, strict=True) if isinstance(k, ast.Constant)}
                kind = keys.get("type")
                if isinstance(kind, ast.Constant) and kind.value == "erreur":
                    seen += 1
                    if "category" not in keys:
                        missing.append(f"{path.relative_to(SRC)}:{node.lineno}")
        self.assertGreater(seen, 5)
        self.assertEqual(missing, [])


class InTheEvents(unittest.TestCase):
    def test_the_category_goes_to_the_envelope_and_the_stream_is_unchanged(self):
        log = events.Log()
        e = log.append("c1", {"type": "erreur", "texte": "Ollama ne répond pas", "category": failures.TRANSPORT})
        self.assertEqual(e.category, failures.TRANSPORT)
        self.assertEqual(e.payload, {"texte": "Ollama ne répond pas"})
        self.assertEqual(e.event(), {"type": "erreur", "texte": "Ollama ne répond pas", "seq": 1})

    def test_an_error_event_without_a_category_is_internal(self):
        log = events.Log()
        self.assertEqual(log.append("c1", {"type": "erreur", "texte": "?"}).category, failures.INTERNAL)
        self.assertEqual(log.append("c1", {"type": "erreur", "category": "no such"}).category, failures.INTERNAL)
        self.assertEqual(log.append("c1", {"type": "texte", "texte": "Hello"}).category, "")
        self.assertEqual(log.append("c1", {"type": "info", "category": failures.CANCEL}).category, failures.CANCEL)

    def test_a_category_given_by_the_envelope_wins(self):
        log = events.Log()
        e = log.append("c1", {"type": "erreur", "category": failures.TOOL}, category=failures.TIMEOUT)
        self.assertEqual(e.category, failures.TIMEOUT)

    def test_the_wrapped_emit_sends_no_category_to_the_page(self):
        sent = []
        log = events.Log()
        emit = log.wrap("c1", sent.append)
        emit({"type": "resultat", "nom": "lire", "texte": "Erreur : x", "category": failures.TOOL})
        self.assertEqual(sent, [{"type": "resultat", "nom": "lire", "texte": "Erreur : x", "seq": 1}])
        self.assertEqual(log.since("c1", 0)[0].category, failures.TOOL)


def run_calls(raise_or_return, name="lire_fichier"):
    """One tool call through `tool_calls._run_calls` whose tool does `raise_or_return(ctx)`; the events and the
    conversation."""
    sent, conv = [], {"id": "c-failures", "messages": []}
    ctx = {"outils_autorises": {name}}
    calls = [{"function": {"name": name, "arguments": {}}}]
    with (
        mock.patch.object(_m, "call_tool", lambda _name, _args, ctx: raise_or_return(ctx)),
        mock.patch.object(_m, "refresh_approvals", lambda ctx: None),
        mock.patch.object(_m, "conv_write", lambda conv: None),
    ):
        tool_calls._run_calls(
            conv, {"modele": "small"}, sent.append, ctx, threading.Event(), calls, [], loop_detection.Guard()
        )
    return [e for e in sent if e.get("type") == "resultat"], conv, ctx


def raising(error):
    def tool(_ctx):
        raise error

    return tool


class InTheToolResults(unittest.TestCase):
    def test_a_tool_error_is_a_tool_failure_and_the_model_reads_the_same(self):
        results, conv, _ctx = run_calls(raising(_m.ToolError("Fichier introuvable : a.txt")))
        self.assertEqual(results[0]["category"], failures.TOOL)
        self.assertEqual(results[0]["texte"], "Erreur : Fichier introuvable : a.txt")
        self.assertEqual(conv["messages"][-1]["content"], "Erreur : Fichier introuvable : a.txt")

    def test_a_path_outside_the_project_is_a_security_refusal(self):
        results, *_ = run_calls(lambda ctx: tools.safe_path("../secret.txt"))
        self.assertEqual(results[0]["category"], failures.SECURITY)
        self.assertTrue(results[0]["texte"].startswith("Erreur : Chemin refusé"), results[0]["texte"])

    def test_a_badly_formed_call_is_a_validation_failure(self):
        sent, conv = [], {"id": "c-failures", "messages": []}
        schema = [
            {
                "type": "function",
                "function": {
                    "name": "lire_fichier",
                    "parameters": {
                        "type": "object",
                        "properties": {"chemin": {"type": "string"}},
                        "required": ["chemin"],
                    },
                },
            }
        ]
        with (
            mock.patch.object(_m, "call_tool", lambda *_: "never"),
            mock.patch.object(_m, "refresh_approvals", lambda ctx: None),
            mock.patch.object(_m, "conv_write", lambda conv: None),
        ):
            tool_calls._run_calls(
                conv,
                {"modele": "small"},
                sent.append,
                {"outils_autorises": {"lire_fichier"}},
                threading.Event(),
                [{"function": {"name": "lire_fichier", "arguments": {}}}],
                schema,
                loop_detection.Guard(),
            )
        result = next(e for e in sent if e.get("type") == "resultat")
        self.assertEqual(result["category"], failures.VALIDATION)

    def test_a_tool_the_mode_does_not_allow_is_a_permission_refusal(self):
        sent, conv = [], {"id": "c-failures", "messages": []}
        with (
            mock.patch.object(_m, "refresh_approvals", lambda ctx: None),
            mock.patch.object(_m, "conv_write", lambda conv: None),
        ):
            tool_calls._run_calls(
                conv,
                {"modele": "small"},
                sent.append,
                {"outils_autorises": {"lire_fichier"}},
                threading.Event(),
                [{"function": {"name": "executer", "arguments": {}}}],
                [],
                loop_detection.Guard(),
            )
        result = next(e for e in sent if e.get("type") == "resultat")
        self.assertEqual(result["category"], failures.PERMISSION)

    def test_a_refusal_by_the_person_is_a_permission_refusal_with_the_same_words(self):
        text = "Refusé par l'utilisateur : rien n'a été écrit."
        results, conv, ctx = run_calls(lambda ctx: tools.refusal(ctx, text))
        self.assertEqual(results[0]["category"], failures.PERMISSION)
        self.assertEqual(conv["messages"][-1]["content"], text)
        self.assertNotIn("failure_category", ctx, "the mark does not stay for the next call")

    def test_a_dry_run_is_not_a_failure(self):
        def dry(ctx):
            ctx["essai"] = True
            return tools.refusal(ctx, "Refusé par l'utilisateur.")

        results, *_ = run_calls(dry)
        self.assertNotIn("category", results[0])

    def test_a_command_refused_by_a_rule_is_a_security_refusal(self):
        def denied(ctx):
            return tools.refusal(ctx, "Refusé par une règle d'accord.", category=failures.SECURITY)

        results, *_ = run_calls(denied)
        self.assertEqual(results[0]["category"], failures.SECURITY)

    def test_an_unexpected_error_keeps_its_class_category(self):
        for error, expected in (
            (KeyError("x"), failures.INTERNAL),
            (TimeoutError("slow"), failures.TIMEOUT),
            (PermissionError(13, "denied"), failures.PERMISSION),
        ):
            with self.subTest(error=repr(error)):
                results, *_ = run_calls(raising(error))
                self.assertEqual(results[0]["category"], expected)
                self.assertTrue(results[0]["texte"].startswith("Erreur inattendue : "))

    def test_a_result_that_is_not_a_failure_has_no_category(self):
        results, *_ = run_calls(lambda ctx: "contenu du fichier")
        self.assertNotIn("category", results[0])


class InTheToolsThemselves(unittest.TestCase):
    def test_a_command_past_its_time_limit_is_a_timeout_result(self):
        from lutin import change_review
        from lutin.tools import process

        ctx = {"accord": lambda *a, **k: True, "conv": {"id": "c-failures", "messages": []}, "stop": threading.Event()}
        with mock.patch.object(process, "start_process", lambda *a, **k: (None, b"", "delai")):
            result = change_review._call_tool("executer", {"commande": "programme --long"}, ctx)
        self.assertIn("a été arrêtée", result)
        self.assertEqual(ctx["failure_category"], failures.TIMEOUT)

    def test_a_command_a_rule_denies_is_a_security_refusal(self):
        from types import SimpleNamespace

        from lutin import change_review, command_safety

        ctx = {"accord": lambda *a, **k: True, "conv": {"id": "c-failures", "messages": []}, "stop": threading.Event()}
        denied = SimpleNamespace(effect=command_safety.DENY, reason="yours", plan=None)
        with mock.patch.object(command_safety, "decide", lambda *a, **k: denied):
            result = change_review._call_tool("executer", {"commande": "programme --efface"}, ctx)
        self.assertTrue(result.startswith("Refusé par une règle d'accord"), result)
        self.assertEqual(ctx["failure_category"], failures.SECURITY)

    def test_a_connector_error_keeps_its_category_in_the_tool_error(self):
        from lutin import mcp

        class Hung:
            def requete(self, *args):
                raise mcp.McpError("Le connecteur n'a pas répondu en 1 s.", category=failures.TIMEOUT)

        config = {"serveurs": {"s1": {"nom": "S", "actif": True, "outils": {"t": {"autorise": True, "lecture": True}}}}}
        with (
            mock.patch.object(mcp, "read", lambda: config),
            mock.patch.object(mcp, "connection", lambda ident: Hung()),
            self.assertRaises(_m.ToolError) as raised,
        ):
            mcp.call(mcp.name_tool("s1", "t"), {}, {"stop": None})
        self.assertEqual(failures.classify(raised.exception), failures.TIMEOUT)
        self.assertEqual(str(raised.exception), "Le connecteur n'a pas répondu en 1 s.")


class InTheModelCall(MC.Base):
    def categories(self, events_):
        return [e.get("category") for e in events_ if e.get("type") == "erreur"]

    def test_an_engine_that_does_not_answer_is_transport(self):
        _result, events_, *_ = self.call(MC.Scripted([urllib.error.URLError("refused")]))
        self.assertEqual(self.categories(events_), [failures.TRANSPORT])

    def test_a_missing_model_is_a_dependency(self):
        _result, events_, *_ = self.call(MC.Scripted([MC.http_error(404, "model not found")]))
        self.assertEqual(self.categories(events_), [failures.DEPENDENCY])

    def test_an_engine_error_is_the_provider(self):
        _result, events_, *_ = self.call(MC.Scripted([MC.http_error(503, "overloaded")]))
        self.assertEqual(self.categories(events_), [failures.PROVIDER])

    def test_a_context_error_that_stays_is_a_context_overflow(self):
        error = MC.http_error(500, "context length exceeded")
        _result, events_, *_ = self.call(
            MC.Scripted(
                [error, MC.http_error(500, "context length exceeded"), MC.http_error(500, "context length exceeded")]
            )
        )
        self.assertEqual(self.categories(events_), [failures.CONTEXT_OVERFLOW])

    def test_a_malformed_call_every_time_is_the_model(self):
        bad = "error parsing tool call: unexpected end"
        _result, events_, *_ = self.call(MC.Scripted([RuntimeError(bad), RuntimeError(bad), RuntimeError(bad)]))
        self.assertEqual(self.categories(events_), [failures.MODEL])

    def test_an_unknown_error_inside_the_stream_is_the_provider(self):
        _result, events_, *_ = self.call(MC.Scripted([[MC.chunk("Hel"), {"error": "something odd happened"}]]))
        self.assertEqual(self.categories(events_), [failures.PROVIDER])

    def test_an_answer_still_empty_is_the_model_or_the_window(self):
        empty = [MC.done()]
        _result, events_, *_ = self.call(MC.Scripted([empty, empty, empty]))
        self.assertEqual(self.categories(events_), [failures.MODEL])
        conv = {"id": "c-full", "messages": [], "jetons": {"utilise": 4000}}
        _result, events_, *_ = self.call(MC.Scripted([empty, empty, empty]), conv=conv)
        self.assertEqual(self.categories(events_), [failures.CONTEXT_OVERFLOW])


class InTheTraces(unittest.TestCase):
    def test_the_stored_event_keeps_its_category(self):
        from lutin import traces

        log = events.Log()
        envelope = log.append("c-trace", {"type": "erreur", "texte": "x", "category": failures.TIMEOUT})
        traces.record(envelope, {"traces": "metadonnees"})
        traces.flush()
        stored = [e for e in traces.read("c-trace") if e["seq"] == envelope.seq]
        self.assertEqual([e["category"] for e in stored], [failures.TIMEOUT])


if __name__ == "__main__":
    unittest.main()
