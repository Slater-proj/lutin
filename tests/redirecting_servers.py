"""Two servers of this machine: the first answers every request with a redirect to the second, which keeps the headers it
receives. What a test finds in `received` is what a redirect made leave for another address."""

import contextlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@contextlib.contextmanager
def redirecting(body=b"{}"):
    """Yields (address of the first server, headers received by the first, headers received by the second)."""
    first, second = [], []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            names = {name.lower(): value for name, value in self.headers.items()}
            if self.server is ends:
                second.append(names)
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            first.append(names)
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:%d/elsewhere" % ends.server_address[1])
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_POST = do_GET

    starts, ends = (ThreadingHTTPServer(("127.0.0.1", 0), Handler) for _ in range(2))
    for server in (starts, ends):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield "http://127.0.0.1:%d" % starts.server_address[1], first, second
    finally:
        for server in (starts, ends):
            server.shutdown()
            server.server_close()
