"""Cut the calls a thread makes to an engine, from another thread, whatever they are doing.

`engines.abandon` cuts an answer that is being read. A caller of the OpenAI endpoint, or a paired machine, may also leave
while the model loads or while a whole answer is awaited: no answer object exists yet, only a connection. A `Calls` block
notes every HTTP connection its thread opens through `urllib`; `cut()` shuts them down, and the engine, which sees the
connection close, stops generating. Outside a block nothing changes.
"""

import contextlib
import http.client
import socket
import threading
import urllib.request

_THREAD = threading.local()  # .calls: the block this thread is in
_INSTALLED = threading.Lock()
_installed = False


class Cut(BaseException):
    """The caller has left: the call is given up.

    Not an `Exception`: nothing between the connection and whoever opened the block may take it for a failure of the
    engine, mark a machine as lost, or ask another engine for the same answer.
    """


class Calls:
    """`with calls:` around the work of a thread; `calls.cut()` from any other."""

    def __init__(self):
        self._lock, self._sockets, self.over = threading.Lock(), [], False

    def __enter__(self):
        _install()
        self._previous = getattr(_THREAD, "calls", None)
        _THREAD.calls = self
        return self

    def __exit__(self, *_):
        _THREAD.calls = self._previous
        with self._lock:
            self._sockets.clear()
        return False

    def note(self, connected):
        with self._lock:
            if not self.over:
                self._sockets.append(connected)
                return
        _shut(connected)
        raise Cut

    def cut(self):
        """Shut every connection down; the ones asked for later are refused."""
        with self._lock:
            self.over = True
            connections = list(self._sockets)
        for connected in connections:
            _shut(connected)


def _shut(connected):
    with contextlib.suppress(OSError, ValueError):
        connected.shutdown(socket.SHUT_RDWR)


class _Noted:
    """An HTTP connection that belongs to the block of the thread that opens it."""

    def connect(self):
        self._calls = getattr(_THREAD, "calls", None)
        if self._calls is not None and self._calls.over:
            raise Cut
        super().connect()
        if self._calls is not None:
            self._calls.note(self.sock)

    def getresponse(self):
        try:
            return super().getresponse()
        except (OSError, http.client.HTTPException):
            if self._calls is not None and self._calls.over:
                raise Cut from None
            raise


class _HTTP(_Noted, http.client.HTTPConnection):
    pass


class _HTTPS(_Noted, http.client.HTTPSConnection):
    pass


class HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTP, req)


class HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPS, req, context=self._context)


HANDLERS = (HTTPHandler, HTTPSHandler)  # for a caller that builds its own opener


def _install():
    """Make `urllib.request.urlopen`, which the engines use, open connections that can be noted. The opener is the one
    urllib builds for itself, with these two handlers in the place of its own."""
    global _installed
    with _INSTALLED:
        if not _installed:
            urllib.request.install_opener(urllib.request.build_opener(*HANDLERS))
            _installed = True
