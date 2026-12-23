"""Listening: uvicorn behind the same few methods as the server of 2.x (`socketserver`), which `lutin.serving` uses.

What uvicorn is told, and why: no trust in `X-Forwarded-For` (it would make any caller of this machine another machine, or
the reverse: `lutin.security` alone decides which proxy is believed), no signal handler (Ctrl+C and the stop of Lutin stay
Lutin's), no WebSocket, no access log, one process.
"""

import asyncio
import contextlib
import json
import logging
import socket
import threading

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from .. import api_v1 as _api_v1
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from ..serving import Listening
from .app import application

HEAD_MAX = 65536  # bytes of a request line and its headers
HEAD_TIMEOUT = 60  # seconds a connection may take to send them, the first time and between two requests
STOP_TIMEOUT = 1  # seconds left to the answers in progress when the server stops


class Protocol(H11Protocol):
    """uvicorn's HTTP/1.1, plus two things the server of 2.x did.

    A connection that sends nothing, or a header byte by byte, is closed after `HEAD_TIMEOUT` (uvicorn waits for ever). A
    request that is not HTTP gets a refusal in Lutin's shape; a length that is not a number is « too large », as always.
    """

    _deadline = None

    def connection_made(self, transport):
        super().connection_made(transport)
        self._head = b""
        self._expect_a_request()

    def connection_lost(self, exc):
        self._stop_waiting()
        super().connection_lost(exc)

    def _expect_a_request(self):
        if self._deadline is None:
            self._deadline = self.loop.call_later(HEAD_TIMEOUT, self.transport.abort)

    def _stop_waiting(self):
        if self._deadline is not None:
            self._deadline.cancel()
            self._deadline = None

    def _between_requests(self):
        return self.cycle is None or self.cycle.response_complete

    def data_received(self, data):
        if self._between_requests():
            self._head = (self._head + data)[:HEAD_MAX]
        super().data_received(data)
        if self._between_requests():
            self._expect_a_request()
        else:
            self._head = b""
            self._stop_waiting()

    def send_400_response(self, msg):
        if self.cycle is not None and not self.cycle.response_complete:
            self.transport.abort()  # an answer is on its way: nothing else can be said on this connection
            return
        code, status, message = "invalid_request", 400, _t("Requête HTTP invalide.")
        for line in self._head.split(b"\r\n\r\n")[0].split(b"\r\n")[1:]:
            name, _, value = line.partition(b":")
            if name.strip().lower() == b"content-length" and not value.strip().isdigit():
                code, status, message = "too_large", 413, _t("Requête trop volumineuse.")
        versioned = self._head.split(b" ")[1:2] and self._head.split(b" ")[1].startswith(b"/api/v1/")
        body = json.dumps(_api_v1.error(code, message) if versioned else {"erreur": message}, ensure_ascii=False)
        payload = body.encode("utf-8")
        reason = "Request Entity Too Large" if status == 413 else "Bad Request"
        self.transport.write(
            (
                f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json; charset=utf-8\r\n"
                f"Content-Length: {len(payload)}\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n"
                "Connection: close\r\n\r\n"
            ).encode("latin-1")
            + payload
        )
        self.transport.close()


class _Uvicorn(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):
        yield


class _ToTheLog(logging.Handler):
    """The errors of uvicorn go to Lutin's log, without its warnings on requests that are not HTTP."""

    def emit(self, record):
        _m.log_event("Serveur : " + self.format(record)[-2000:])


def _quiet_logs():
    logger = logging.getLogger("uvicorn.error")
    logger.setLevel(logging.ERROR)
    logger.propagate = False
    if not any(isinstance(handler, _ToTheLog) for handler in logger.handlers):
        logger.addHandler(_ToTheLog())


class AsgiServer(Listening):
    """`AsgiServer((host, port), Handler)`: the port is taken here, `serve_forever` answers, `shutdown` ends it."""

    def __init__(self, server_address, handler_class):
        self.socket = self._listen(server_address)
        self.RequestHandlerClass = handler_class
        self.server_address = self.socket.getsockname()
        self._ended = threading.Event()
        self._ended.set()
        _quiet_logs()
        self._server = _Uvicorn(
            uvicorn.Config(
                application(handler_class),
                http=Protocol,
                ws="none",
                lifespan="off",
                log_config=None,
                access_log=False,
                proxy_headers=False,
                server_header=False,
                date_header=False,
                backlog=self.request_queue_size,
                timeout_keep_alive=HEAD_TIMEOUT,
                timeout_graceful_shutdown=STOP_TIMEOUT,
                h11_max_incomplete_event_size=HEAD_MAX,
            )
        )

    def _listen(self, address):
        listener = socket.socket(socket.AF_INET6 if ":" in address[0] else socket.AF_INET)
        try:
            if self.allow_reuse_address:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(address)
            listener.listen(self.request_queue_size)
        except BaseException:
            listener.close()
            raise
        return listener

    def serve_forever(self, poll_interval=0.5):
        self._ended.clear()
        try:
            if not self._server.should_exit:
                with asyncio.Runner() as runner:
                    runner.get_loop().set_exception_handler(self._loop_failure)
                    runner.run(self._server.serve(sockets=[self.socket]))
        finally:
            self._ended.set()

    def shutdown(self):
        """Stop answering; returns once it is done."""
        self._server.should_exit = True
        self._ended.wait()

    def server_close(self):
        self.socket.close()

    def _loop_failure(self, loop, context):
        """What the event loop could not give to anyone."""
        failure = context.get("exception")
        if context.get("message") == "Accept failed on a socket" and not self._server.should_exit:
            # Windows, before Python 3.14: a caller that hangs up before it is accepted makes asyncio close the port.
            _m.log_event(f"Le port {self.server_address[1]} s'est fermé ({failure!r}) : il est rouvert.")
            loop.call_soon(lambda: setattr(self, "_reopening", loop.create_task(self._listen_again())))
        elif not isinstance(failure, ConnectionError):
            _m.log_event("Serveur : {} {!r}".format(context.get("message"), failure))

    async def _listen_again(self):
        self.socket.close()
        while not self._server.should_exit:
            try:
                self.socket = self._listen(self.server_address[:2])
                break
            except OSError as taken:
                _m.log_event(f"Le port {self.server_address[1]} n'a pas pu être rouvert ({taken!r}) : nouvel essai.")
                await asyncio.sleep(1)
        else:
            return
        config, state = self._server.config, self._server.server_state

        def protocol():
            return config.http_protocol_class(config=config, server_state=state, app_state={})

        self._server.servers.append(
            await asyncio.get_running_loop().create_server(protocol, sock=self.socket, backlog=self.request_queue_size)
        )
