"""The contract of EVERY route of the `/api/v1` table (API-004), driven by the table itself: a route added tomorrow is
checked without anyone writing a test for it.

For each route of `api_v1.table()`:

- it declares a known right, and a handler registered under it; nothing is shadowed by an earlier route of the same
  method (an unreachable route is a bug nobody sees);
- the right is checked by the dispatcher before the handler runs: no session is 401, a session without the page token
  is 403 (unless the right is `read`), a read-only device cannot write, a session that cannot configure is refused
  `configurator` and `local` routes; a refusal never reaches the handler;
- the body is read before any answer, refused or not (an answer given over an unread body resets the caller's
  connection): the refused body is drained to its end, a body that is not a JSON object is a 400 `invalid_json`, a body
  that is too large a 413, an upload reaches its handler as raw bytes, a GET or a DELETE sent with a body is read too;
- a method the path does not declare is 405 `method_not_allowed` (401 without a session), an unknown path 404
  `not_found`, and every error has the one shape `{"error": {"code", "message"}}`.

The handlers are replaced by a recorder and the HTTP request by a stand-in, so that every route is exercised without a
socket and without running anything (the real server, the real checks and the real handlers are covered by the other
`test_api_v1_*.py` files, area by area, field by field). What each route answers field by field stays in the file of its
area: a table cannot know it.
"""

import dataclasses
import io
import re
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders and its server (imported as a module: its tests do not run here)

from lutin.api_v1 import routing

api_v1 = V.api_v1
REAL = list(routing.ROUTES)
SRC = Path(__file__).resolve().parent.parent / "src" / "lutin" / "api_v1"
CODE = re.compile(r"^[a-z][a-z0-9_]*$")
METHODS = ("GET", "POST", "PATCH", "PUT", "DELETE")
BIG = b'{"padding": "' + b"a" * 100_000 + b'"}'  # a JSON object that is long
REACHED = []


def recorder(request):
    REACHED.append(request)
    return {"reached": True}


def setUpModule():
    V.setUpModule()


def sample(template):
    return re.sub(r"\{\w+\}", "x", template)


class Caller:
    """The request handler of lutin.server, as far as the dispatcher asks it: who the caller is, and a body to read."""

    close_connection = False

    def __init__(self, method, path, body=b"", session=True, token=True, configurator=True, read_only=False):
        self.command, self.path = method, "/api/v1" + path
        self.rfile, self.size = io.BytesIO(body), len(body)
        self.session, self.token, self.configurator, self.read_only = session, token, configurator, read_only
        self.answer = None

    def _body_size(self):
        return self.size

    def _is_authenticated(self):
        return self.session

    def _token_is_valid(self):
        return self.token

    def _read_only_device(self):
        return self.read_only

    def _configurator(self):
        return self.configurator

    def _strict_configurator(self):
        return self.configurator

    def _send(self, status, payload, *rest):
        self.answer = (status, payload)


class Table(unittest.TestCase):
    """Every route of the table, with its handler replaced by a recorder (the real server and handlers are not used)."""

    def setUp(self):
        patch = mock.patch.object(routing, "ROUTES", [dataclasses.replace(r, handler=recorder) for r in REAL])
        patch.start()
        self.addCleanup(patch.stop)
        REACHED.clear()

    def ask(self, method, path, body=b"", **who):
        REACHED.clear()
        caller = Caller(method, path, body, **who)
        api_v1.dispatch(caller, method)
        return caller

    def assertError(self, caller, status, code, label):
        answered, payload = caller.answer
        self.assertEqual((answered, payload.get("error", {}).get("code")), (status, code), (label, payload))
        self.assertEqual(list(payload), ["error"], label)
        self.assertEqual(sorted(payload["error"]), ["code", "message"], label)
        self.assertRegex(payload["error"]["code"], CODE, label)
        self.assertTrue(isinstance(payload["error"]["message"], str) and payload["error"]["message"], label)
        self.assertEqual(REACHED, [], f"{label}: a refused request reached its handler")

    def assertDrained(self, caller, label):
        self.assertEqual(caller.rfile.read(), b"", f"{label}: the body was answered over without being read")


class Declared(Table):
    def test_every_route_declares_a_right_a_handler_and_none_is_shadowed(self):
        self.assertGreater(len(routing.ROUTES), 280, "the table the test reads is not the whole API")
        for route in routing.ROUTES:
            label = (route.method, route.template)
            self.assertIn(route.right, api_v1.RIGHTS, label)
            self.assertTrue(callable(route.handler), label)
            self.assertEqual(route.raw, route.limit > 0, label)
            path = sample(route.template)
            first = next(r for r in routing.ROUTES if r.method == route.method and r.pattern.match(path))
            self.assertIs(first, route, f"{label}: an earlier route answers the same address, this one is unreachable")

    def test_a_right_is_never_checked_inside_a_handler_instead_of_the_table(self):
        """CLAUDE.md: declare the right in the table. A handler that only DESCRIBES what the caller may do (a flag in an
        answer) asks the handler of the request, and each use is listed here with its reason; a new one fails."""
        allowed = {
            ("access_control.py", "_strict_configurator"): 1,  # `can_change` of the access screen
            ("configuration.py", "_configurator"): 3,  # `can_configure`, `can_turn_off`
            ("configuration.py", "_read_only_device"): 1,  # `read_only` of the session view
            (
                "configuration.py",
                "_strict_configurator",
            ): 2,  # `here` of the session view (what the `local` routes allow), and `in_front`: is « open » shown
            (
                "first_run.py",
                "_configurator",
            ): 1,  # /setup: the guide is `needed` only for a session that can go through it
            # the list of connectors, open to the session: who cannot configure reads no argument and no whole address
            ("extensions.py", "_configurator"): 1,
            ("openai_endpoint.py", "_configurator"): 1,  # `can_configure` of the OpenAI-compatible endpoint's state
            ("turns.py", "_configurator"): 1,  # "remember always": a stricter choice inside a route open to the session
        }
        found = {}
        for path in sorted(SRC.glob("*.py")):
            if path.name == "routing.py":
                continue
            text = path.read_bytes().decode("utf-8")
            for gate in (
                "_strict_configurator",
                "_configurator",
                "_read_only_device",
                "_is_authenticated",
                "_token_is_valid",
            ):
                count = len(re.findall(rf"(?<![A-Za-z0-9]){gate}\(", text))
                if count:
                    found[(path.name, gate)] = count
        self.assertEqual(found, allowed, "a handler checks a right itself: declare it in the route table instead")


class Refusals(Table):
    """No session, no page token, read-only device, no right to configure: each refused before the handler, with the body
    read to its end."""

    def test_no_session_is_401_and_never_reaches_the_handler(self):
        for route in routing.ROUTES:
            label = ("no session", route.method, route.template)
            body = BIG
            caller = self.ask(route.method, sample(route.template), body, session=False)
            self.assertError(caller, 401, "no_session", label)
            self.assertDrained(caller, label)

    def test_a_session_without_the_page_token_is_403_except_for_the_read_right(self):
        for route in routing.ROUTES:
            label = ("no token", route.method, route.template)
            body = BIG
            caller = self.ask(route.method, sample(route.template), body, token=False)
            if route.right == api_v1.READ:
                self.assertEqual(route.method, "GET", "READ is for reading only")
                self.assertEqual((caller.answer[0], len(REACHED)), (200, 1), label)
            else:
                self.assertError(caller, 403, "page_token", label)
                self.assertDrained(caller, label)

    def test_a_read_only_device_cannot_write_anywhere(self):
        for route in routing.ROUTES:
            if route.method == "GET":
                continue
            label = ("read-only", route.method, route.template)
            body = BIG
            caller = self.ask(route.method, sample(route.template), body, read_only=True)
            self.assertError(caller, 403, "read_only_device", label)
            self.assertDrained(caller, label)

    def test_a_session_that_cannot_configure_is_refused_where_the_table_says(self):
        refusals = 0
        for route in routing.ROUTES:
            label = ("not configurator", route.method, route.template)
            body = BIG
            caller = self.ask(route.method, sample(route.template), body, configurator=False)
            if route.right in (api_v1.CONFIGURATOR, api_v1.LOCAL):
                refusals += 1
                self.assertEqual(caller.answer[0], 403, label)
                self.assertIn(caller.answer[1]["error"]["code"], ("configurator", "local_only"), label)
                self.assertDrained(caller, label)
                self.assertEqual(REACHED, [], label)
            else:
                self.assertEqual((caller.answer[0], len(REACHED)), (200, 1), f"{label}: a session is enough here")
        self.assertGreater(refusals, 100)


class Bodies(Table):
    def test_a_permitted_call_reaches_its_handler_with_its_body_read(self):
        for route in routing.ROUTES:
            label = ("permitted", route.method, route.template)
            if route.raw:
                caller = self.ask(route.method, sample(route.template), b"some bytes")
                self.assertEqual(caller.answer, (200, {"reached": True}), label)
                self.assertEqual((REACHED[0].raw, REACHED[0].body), (b"some bytes", {}), label)
            elif route.method in api_v1.WITH_BODY:
                caller = self.ask(route.method, sample(route.template), b'{"a": 1}')
                self.assertEqual(caller.answer, (200, {"reached": True}), label)
                self.assertEqual(REACHED[0].body, {"a": 1}, label)
            else:
                caller = self.ask(route.method, sample(route.template), BIG)
                self.assertEqual(caller.answer, (200, {"reached": True}), label)
                self.assertEqual(REACHED[0].body, {}, f"{label}: a body is not used by a route that takes none")
            self.assertEqual(len(REACHED), 1, label)
            self.assertDrained(caller, label)
            self.assertEqual(REACHED[0].params, dict.fromkeys(re.findall(r"\{(\w+)\}", route.template), "x"), label)

    def test_a_body_that_is_not_a_json_object_is_a_400_before_the_handler(self):
        for route in routing.ROUTES:
            if route.raw or route.method not in api_v1.WITH_BODY:
                continue
            for body in (b"{not json", b"[1, 2]", b'"text"', b"42"):
                label = ("bad body", route.method, route.template, body)
                caller = self.ask(route.method, sample(route.template), body)
                self.assertError(caller, 400, "invalid_json", label)
                self.assertDrained(caller, label)

    def test_a_body_over_the_limit_is_a_413_read_to_its_end(self):
        for route in routing.ROUTES:
            if route.method not in api_v1.WITH_BODY:
                continue
            limit = min(route.limit, 100_000) if route.raw else api_v1.BODY_MAX  # an upload may weigh up to 1 GiB
            label = ("too large", route.method, route.template)
            if route.raw:
                self.assertGreater(route.limit, 0, label)
                routing.ROUTES[routing.ROUTES.index(route)] = dataclasses.replace(route, limit=limit)
            caller = self.ask(route.method, sample(route.template), b"a" * (limit + 1))
            self.assertError(caller, 413, "too_large", label)
            self.assertDrained(caller, label)

    def test_a_length_that_is_not_a_number_is_a_413_and_nothing_is_read(self):
        for route in routing.ROUTES:
            if route.method not in api_v1.WITH_BODY:
                continue
            label = ("length", route.method, route.template)
            caller = Caller(route.method, sample(route.template), b"abc")
            caller.size = 1 << 40
            REACHED.clear()
            api_v1.dispatch(caller, route.method)
            self.assertError(caller, 413, "too_large", label)
            self.assertTrue(caller.close_connection, f"{label}: the connection is closed after the answer")


class Unknown(Table):
    def test_a_method_the_path_does_not_declare_is_405_and_without_a_session_401(self):
        paths = sorted({sample(r.template) for r in routing.ROUTES})
        checked = 0
        for path in paths:
            declared = {r.method for r in routing.ROUTES if r.pattern.match(path)}
            for method in METHODS:
                if method in declared:
                    continue
                label = (method, path)
                body = BIG
                caller = self.ask(method, path, body)
                self.assertError(caller, 405, "method_not_allowed", label)
                self.assertDrained(caller, label)
                caller = self.ask(method, path, body, session=False)
                self.assertError(caller, 401, "no_session", ("tells nothing without a session", *label))
                self.assertDrained(caller, label)
                checked += 1
        self.assertGreater(checked, 500)

    def test_an_unknown_path_is_404_and_without_a_session_401(self):
        extra = [sample(r.template) + "/nothing-here" for r in routing.ROUTES[::10]]
        paths = ["/", "/nothing-here", "/status/x/y", "/..%2F..%2Fconfig", *extra]
        paths = [p for p in paths if not any(r.pattern.match(p) for r in routing.ROUTES)]  # a path no route matches
        self.assertGreater(len(paths), 20)
        for path in paths:
            for method in METHODS:
                label = (method, path)
                body = BIG
                caller = self.ask(method, path, body)
                self.assertError(caller, 404, "not_found", label)
                self.assertDrained(caller, label)
                caller = self.ask(method, path, body, session=False)
                self.assertError(caller, 401, "no_session", label)


class RealServer(unittest.TestCase):
    def test_a_method_no_route_uses_answers_in_the_shape_of_the_api(self):
        """PUT and OPTIONS exist for no route: a caller that tries them gets the documented error, not the HTML page of
        the Python library, and the body it sent is read first."""
        for method in ("PUT", "OPTIONS"):
            body = {"padding": "a" * 300_000} if method == "PUT" else None
            for who, status, code in ((V.OWNER, 405, "method_not_allowed"), (V.ELSEWHERE, 401, "no_session")):
                answered, answer = V.call(method, "/api/v1/status", who, body=body)
                self.assertEqual((answered, answer["error"]["code"]), (status, code), (method, who is V.OWNER))
                self.assertEqual(sorted(answer["error"]), ["code", "message"])
            answered, answer = V.call(method, "/api/v1/nothing-here", V.OWNER, body=body)
            self.assertEqual((answered, answer["error"]["code"]), (404, "not_found"), method)


if __name__ == "__main__":
    unittest.main()
