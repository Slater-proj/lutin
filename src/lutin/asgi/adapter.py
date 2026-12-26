"""One ASGI request, seen by the handlers of `lutin.server` as the connection they expect.

The handlers are synchronous: each request runs in a thread of its own, as under the server of 2.x, and never holds the
event loop. What the loop gains is what that server could not do: it knows at once that a caller left, it waits for a slow
reader without a thread of its own, and an open connection that asks nothing costs nothing.

- The body is read before the handler runs, up to what its address takes; what is over that, or belongs to a refusal, is
  read and thrown away before the answer, within `api_v1.DISCARD_MAX`. Beyond, the connection is closed after the answer.
- An answer with a `Content-Length` is sent in one piece once the handler has returned. Any other is a stream: each write
  leaves at once, and waits when the caller reads slowly, for as long as `connection.settimeout` allows.
"""

import asyncio
import concurrent.futures
import contextlib
import functools
import io
import threading
import traceback
from http.client import HTTPMessage

from .. import api_v1 as _api_v1
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import cut_calls


class _Connection:
    """What a handler asks of its socket: its own address, and how long a read or a write may wait."""

    def __init__(self, address, timeout):
        self._address, self.timeout = address, timeout

    def getsockname(self):
        return self._address

    def settimeout(self, seconds):
        self.timeout = seconds


class _Output:
    """What a handler writes its answer to."""

    def __init__(self, exchange):
        self._exchange = exchange

    def write(self, data):
        self._exchange._write(bytes(data))
        return len(data)

    def flush(self):
        pass


class Exchange:
    """Put in front of the handler class (`adapted`): the same methods, on an ASGI request instead of a socket.

    Everything named `async` runs in the event loop, everything else in the thread of the request.
    """

    protocol_version = "HTTP/1.1"
    close_connection = False

    def __init__(self, scope, receive, send):
        # `BaseRequestHandler.__init__` is not called: it would read a socket and answer on the spot.
        self._receive, self._send_message = receive, send
        self._loop = asyncio.get_running_loop()
        self.command = scope["method"]
        self.path = scope["raw_path"].decode("latin-1") + (
            "?" + scope["query_string"].decode("latin-1") if scope["query_string"] else ""
        )
        if self.path.startswith("//"):  # as http.server: never read as another site's address
            self.path = "/" + self.path.lstrip("/")
        self.request_version = "HTTP/" + scope["http_version"]
        self.requestline = f"{self.command} {self.path} {self.request_version}"
        self.headers = HTTPMessage()
        for name, value in scope["headers"]:
            self.headers[name.decode("latin-1")] = value.decode("latin-1")
        self.client_address = tuple(scope["client"] or ("", 0))
        self.connection = self.request = _Connection(tuple(scope["server"] or ("", 0)), self.timeout)
        self.server = None
        self.rfile, self.wfile = io.BytesIO(), _Output(self)
        # ---- the body: `_unread` is what is left of it, unknown (None) when it comes in chunks without a length
        self._chunked = "chunked" in (self.headers.get("Transfer-Encoding") or "").lower()
        self._length = 0 if self._chunked else super()._body_size()
        self._over = not self._chunked and self._length == 0
        self._taken = 0
        # ---- the answer
        self._status, self._fields, self._pieces = None, [], []
        self._whole = self._started = self._finished = False
        self._left = threading.Event()
        self._calls = []

    # ------------------------------------------------------------------------------------------------ what a handler calls
    def _body_size(self):
        return self._length

    def send_response_only(self, code, message=None):
        self._status, self._fields, self._pieces, self._whole = int(code), [], [], False

    def send_header(self, keyword, value):
        name = keyword.lower()
        if name == "content-length":
            self._whole = True
        elif name == "connection":
            self.close_connection = str(value).lower() == "close"
        self._fields.append((keyword.encode("latin-1"), str(value).encode("latin-1")))

    def end_headers(self):
        if not self._whole:
            self._in_loop(self._begin())

    def _write(self, data):
        if self._whole:
            self._pieces.append(data)
        elif data:
            self._in_loop(self._push(data))

    def _caller_left(self):
        return self._left.is_set()

    @contextlib.contextmanager
    def _while_the_caller_waits(self):
        calls = cut_calls.Calls()
        self._calls.append(calls)
        if self._left.is_set():
            calls.cut()
        with calls:
            yield

    def _in_loop(self, coroutine):
        """Run `coroutine` in the event loop and wait for it, as a write waits for a socket."""
        if self._left.is_set():
            coroutine.close()
            raise BrokenPipeError("the caller has left")
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        except RuntimeError as stopped:  # the server has stopped
            coroutine.close()
            raise ConnectionAbortedError(str(stopped)) from None
        try:
            return future.result(self.connection.timeout)
        except TimeoutError:
            # A page that no longer reads: nothing more is written, as after a failed write on a socket.
            future.cancel()
            self._leave()
            raise
        except concurrent.futures.CancelledError:
            raise ConnectionAbortedError("the server is stopping") from None

    # ------------------------------------------------------------------------------------------------------- the event loop
    def _leave(self):
        """The caller has left, or no longer reads: writes fail from now on and the calls to the engines are cut."""
        self._left.set()
        for calls in list(self._calls):
            calls.cut()

    async def _next(self):
        """The next piece of the body; `ConnectionResetError` when the caller left before its end."""
        message = await asyncio.wait_for(self._receive(), self.connection.timeout)
        if message["type"] != "http.request":
            self._leave()
            raise ConnectionResetError("the caller left before the end of its request")
        self._over = not message.get("more_body", False)
        piece = message.get("body", b"")
        self._taken += len(piece)
        return piece

    async def read_ahead(self, limit):
        """Read the whole body before the handler runs, when it is within `limit`.

        One that comes in chunks says nothing of its size: past `limit` it is « too big » like a length over it."""
        if self._over or (not self._chunked and self._length > limit):
            return
        pieces = []
        while not self._over and self._taken <= limit:
            pieces.append(await self._next())
        if self._chunked:
            self._length = self._taken
            if self._taken > limit:
                self._length = max(self._taken, limit + 1)
                return
        self.rfile = io.BytesIO(b"".join(pieces))

    async def _drain(self):
        """Throw away what was not read, bounded, before the answer: a caller whose body is unread loses the answer."""
        if self._over:
            return
        if not self._chunked and self._length > _api_v1.DISCARD_MAX:
            self.close_connection = True
            return
        while not self._over:
            if self._taken > _api_v1.DISCARD_MAX:
                self.close_connection = True
                return
            await self._next()

    async def _begin(self):
        """Send the status and the headers, once the body has been read."""
        await self._drain()
        if self.close_connection and not any(name.lower() == b"connection" for name, _ in self._fields):
            self._fields.append((b"Connection", b"close"))
        self._started = True
        await self._send_message({"type": "http.response.start", "status": self._status, "headers": self._fields})

    async def _push(self, data):
        if self._finished:  # the heartbeat of a stream that has just ended
            raise BrokenPipeError("the answer has ended")
        await self._send_message({"type": "http.response.body", "body": data, "more_body": True})

    async def finish(self):
        """The end of the answer: all of it when it was kept whole, the last mark of a stream otherwise."""
        if self._left.is_set() or self._status is None:
            return
        if not self._started:
            await self._begin()
        self._finished = True
        await self._send_message({"type": "http.response.body", "body": b"".join(self._pieces), "more_body": False})

    async def _watch(self):
        """Wait for the caller to leave. The body has been read: only that can still come."""
        while True:
            message = await self._receive()
            if message["type"] == "http.disconnect":
                if not self._finished:
                    self._leave()
                return

    async def run(self, work):
        """Run `work` (the handler) in its thread, watch the caller meanwhile, and end the answer."""
        watcher = asyncio.create_task(self._watch()) if self._over else None
        try:
            failure = await self._in_thread(work)
            if failure is not None:
                self._report(failure)
                if self._started:
                    return  # an answer cut short: the connection is closed on it, never ended as if it were whole
                self._send(500, {"erreur": f"{type(failure).__name__}: {str(failure)[:200]}"})
            await self.finish()
        except (ConnectionError, TimeoutError):
            pass  # the caller left before the end of its request, or stopped sending it
        except asyncio.CancelledError:
            self._leave()  # the server stops: the thread ends at its next write
            raise
        finally:
            self._finished = True
            if watcher is not None:
                watcher.cancel()

    async def _in_thread(self, work):
        """Run `work` in a thread; what it raised, or None. A daemon: a turn in progress never keeps Lutin from stopping."""
        done = self._loop.create_future()

        def settle(failure):
            if not done.done():
                done.set_result(failure)

        def target():
            failure = None
            try:
                work()
            except (ConnectionError, TimeoutError, cut_calls.Cut):
                pass  # the page was closed or reloaded during the response: unimportant
            except BaseException as error:  # noqa: BLE001  (told to the caller and the log, never lost with the thread)
                failure = error
            with contextlib.suppress(RuntimeError):  # the server has stopped: no one waits
                self._loop.call_soon_threadsafe(settle, failure)

        threading.Thread(target=target, daemon=True, name="requete").start()
        return await done

    def _report(self, failure):
        details = "".join(traceback.format_exception(failure))[-2000:]
        _m.log_event(f"{self.command} {self.path.split('?')[0]} : erreur interne : {details}")


@functools.cache
def adapted(handler_class):
    """`handler_class` on an ASGI request: its own methods, `Exchange` for everything that touched the socket."""
    return type("Asgi" + handler_class.__name__, (Exchange, handler_class), {})
