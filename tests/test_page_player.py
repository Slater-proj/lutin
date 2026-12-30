"""The player of pages: what it reads in the code, how it compares two pictures, how it says what it saw, and, where a
browser is installed, real small games it must judge right.

The real part never leaves the machine: the pages load nothing and the browser is told to reach nobody."""

import http.server
import os
import struct
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest import mock

import context  # noqa: F401
import numpy
from lutin import page_player, page_preview
from lutin.page_player import Seen


def png(rows, kind=2, how=0):
    """A PNG of these rows of bytes, each written with the filter `how`."""
    step, height, width = (3 if kind == 2 else 4), len(rows), len(rows[0]) // (3 if kind == 2 else 4)
    raw, above = b"", bytes(len(rows[0]))
    for row in rows:
        out = bytearray()
        for i, value in enumerate(row):
            left, up = (row[i - step] if i >= step else 0), above[i]
            corner = above[i - step] if i >= step else 0
            near = left + up - corner
            guess = min((left, up, corner), key=lambda one: abs(near - one))
            out.append((value - (0, left, up, (left + up) // 2, guess)[how]) & 255)
        raw, above = raw + bytes([how]) + bytes(out), row

    def part(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    head = struct.pack(">IIBBBBB", width, height, 8, kind, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", head) + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b"")


class Pictures(unittest.TestCase):
    ROWS = tuple(bytes((x * 7 + y * 31 + c * 50) % 256 for x in range(9) for c in range(3)) for y in range(6))

    def test_every_filter_of_a_png_gives_the_same_picture(self):
        for how in range(5):
            found = page_player.pixels(png(self.ROWS, how=how))
            self.assertEqual([bytes(row.reshape(-1)) for row in found], list(self.ROWS), how)
        self.assertIsNone(page_player.pixels(b"GIF89a"))

    def test_one_colour_and_what_changed(self):
        flat = numpy.zeros((10, 10, 3), dtype=numpy.uint8)
        half = flat.copy()
        half[:5] = 200
        self.assertEqual(page_player.one_colour(flat), 1.0)
        self.assertEqual(page_player.one_colour(half), 0.5)
        self.assertEqual(page_player.changed(flat, flat), 0.0)
        self.assertEqual(page_player.changed(flat, half), 0.5)
        self.assertEqual(page_player.changed(flat, flat + 10), 0.0, "a shade is not a movement")
        self.assertEqual(page_player.changed(flat, None), 1.0)


class Words(unittest.TestCase):
    def test_the_keys_are_read_in_the_code(self):
        self.assertEqual(
            page_player.keys_of("if (e.code === 'KeyA' || e.code === 'KeyA') f(); on('Space')"), ("KeyA", "Space")
        )
        self.assertEqual(page_player.keys_of("if (e.key === 'q') left(); if (e.key == ' ') go()"), ("KeyQ", "Space"))
        self.assertEqual(page_player.keys_of("nothing here"), page_player.USUAL_KEYS)

    def test_what_does_not_work_is_said_in_order(self):
        seen = Seen(errors=["a"], errors_playing=["b"], missing=["x.js"], canvas=True, empty=True)
        told = page_player.problems(seen)
        self.assertEqual(len(told), 4)
        self.assertIn("x.js", told[2])
        self.assertEqual(page_player.problems(Seen(canvas=True, moves=True)), [])

    def test_a_game_that_never_moves_is_one_and_a_page_is_not(self):
        still = Seen(canvas=True, keys=("Space",))
        self.assertIn("Space", page_player.problems(still, game=True)[0])
        self.assertEqual(page_player.problems(still), [])
        self.assertEqual(page_player.problems(Seen(canvas=True, answers=True), game=True), [])

    def test_the_facts_hold_the_button_and_the_keys(self):
        told = page_player.facts(Seen(started_with="Jouer", keys=("KeyA",), moves=True, text="Score 0"))
        for word in ("Jouer", "KeyA", "Score 0"):
            self.assertIn(word, told)


GAME = """<!doctype html><title>g</title><canvas id=c width=600 height=400></canvas><button id=b>Jouer</button><script>
const x = c.getContext("2d"); let on = false, left = 0, t = 0;
function frame() { x.fillStyle = "#124"; x.fillRect(0, 0, 600, 400); if (on) { t += 6; BODY }
  x.fillStyle = "#fc0"; x.fillRect(t % 560, 100, 40, 40); x.fillRect(left, 300, 80, 40); requestAnimationFrame(frame); }
b.onclick = () => { on = true; }; onkeydown = (e) => { if (e.code === "KeyM") left = 400; }; frame();
</script>"""


@unittest.skipUnless(page_preview.browser(), "no browser is installed here")
class TheWayOut(unittest.TestCase):
    def test_a_proxy_of_this_machine_or_strict_offline_mode_use_none(self):
        for proxy, strict in (("http://127.0.0.1:7890", False), ("http://proxy.example:3128", True), ("", False)):
            with (
                mock.patch.object(page_player.urllib.request, "getproxies", return_value={"https": proxy}),
                mock.patch.object(page_player.offline, "is_active", return_value=strict),
            ):
                self.assertIn("--no-proxy-server", page_player.network(page_player.LIBRARIES))


class RealPages(unittest.TestCase):
    def setUp(self):
        real = mock.patch.dict(os.environ, {"LUTIN_TESTS_BROWSER": "1"})  # anywhere else, a test opens no browser
        real.start()
        self.addCleanup(real.stop)

    def play(self, body, **more):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "index.html"
            page.write_text(body, encoding="utf-8")
            return page_player.play(page.as_uri(), **{"reachable": (), **more})

    def test_a_game_that_works(self):
        seen = self.play(GAME.replace("BODY", ""))
        self.assertEqual(page_player.problems(seen, game=True), [])
        self.assertTrue(seen.moves and seen.canvas)
        self.assertEqual((seen.started_with, seen.keys), ("Jouer", ("KeyM",)))
        self.assertTrue(seen.shot.startswith(b"\x89PNG"))

    def test_a_game_of_a_few_lines_and_a_page_of_words_are_not_empty(self):
        """A ball, two bats and black all around; a snake that waits for a key; a title on white: none of them is broken."""
        frame = "<body style='margin:0;background:#000'><canvas id=c width=1200 height=800></canvas><script>const x = c.getContext('2d');"
        pong = (
            frame
            + """let b = 20; setInterval(() => { b = (b + 9) % 1100; x.fillStyle = '#000'; x.fillRect(0, 0, 1200, 800);
          x.fillStyle = '#fff'; x.fillRect(b, 300, 14, 14); x.fillRect(10, 300, 10, 90); x.fillRect(1180, 300, 10, 90); }, 16);</script>"""
        )
        snake = (
            frame
            + """let p = 300; const d = () => { x.fillStyle = '#000'; x.fillRect(0, 0, 1200, 800);
          x.fillStyle = '#0f0'; x.fillRect(p, 300, 60, 20); }; onkeydown = (e) => { if (e.key === 'q') { p -= 20; d(); } }; d();</script>"""
        )
        for body, game in ((pong, True), (snake, True), ("<h1>Hello</h1><p>The menu of the day.</p>", False)):
            seen = self.play(body)
            self.assertEqual(page_player.problems(seen, game=game), [], body[-60:])

    def test_the_stop_of_the_person_is_heard(self):
        stop = threading.Event()
        threading.Timer(1.5, stop.set).start()
        with self.assertRaises(page_player.PlayerError):
            self.play(GAME.replace("BODY", ""), stop=stop)

    def test_nothing_is_loaded_in_strict_offline_mode(self):
        with mock.patch.object(page_player.offline, "is_active", return_value=True):
            seen = self.play(
                "<p>x</p><script src='https://cdn.jsdelivr.net/npm/none.js'></script>", reachable=page_player.LIBRARIES
            )
        self.assertEqual(seen.errors_playing, [])

    def test_keys_that_do_nothing_are_told_even_when_a_ball_moves(self):
        """Seen in a real trial: a pinball whose flippers never moved was said to answer, because its ball did."""
        body = """<canvas id=c width=1000 height=700></canvas><script>const x = c.getContext('2d'); let b = 0, up = 0;
          onkeydown = (e) => { if (e.code === 'ArrowLeft' || e.code === 'ArrowRight') up = WHAT; }; onkeyup = () => { up = 0; };
          (function f() { b = (b + 5) % 900; x.fillStyle = '#111'; x.fillRect(0, 0, 1000, 700); x.fillStyle = '#fff'; x.fillRect(b, 100, 20, 20);
          x.fillRect(400, 600 - up, 140, 16); requestAnimationFrame(f); })();</script>"""
        dead = self.play(body.replace("WHAT", "0"))
        self.assertEqual(dead.idle_keys, ("ArrowLeft", "ArrowRight"))
        self.assertIn("ArrowLeft", page_player.facts(dead))
        self.assertEqual(page_player.problems(dead, game=True), [], "said, not called broken: it may be seen wrong")
        self.assertEqual(self.play(body.replace("WHAT", "60")).idle_keys, ())

    def test_a_game_that_dies_once_started(self):
        seen = self.play(GAME.replace("BODY", "world.step();"))
        self.assertEqual(seen.errors, [], "nothing is wrong until it is started")
        self.assertIn("world is not defined", seen.errors_playing[0])

    def test_a_page_with_a_missing_script_and_nothing_drawn(self):
        seen = self.play('<canvas width=600 height=400></canvas><script src="gone.js"></script>')
        self.assertEqual(seen.missing, ["gone.js"])
        self.assertTrue(seen.empty)

    def test_the_page_reaches_nobody_not_even_this_machine(self):
        """Lutin's own server is one address away: what a model wrote must not talk to it while it is looked at."""
        asked = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "index.html"
            page.write_text(
                "<p>x</p><script>for (const h of ['127.0.0.1', 'localhost', '[::1]', '127.1'])"
                f" fetch(`http://${{h}}:{port}/${{h}}`, {{mode: 'no-cors'}}).catch(() => 0);</script>",
                encoding="utf-8",
            )
            page_player.play(page.as_uri())
        self.assertEqual(asked, [])

    def test_a_proxy_is_asked_for_the_libraries_only(self):
        asked = []

        class Proxy(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript")
                self.end_headers()
                self.wfile.write(b"document.body.append('loaded');")

            do_CONNECT = do_GET

            def log_message(self, *_args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        address = f"http://127.0.0.1:{server.server_address[1]}"
        body = "<body>x" + "".join(
            f"<script src='http://{host}/a.js'></script>" for host in ("cdn.jsdelivr.net", "example.com")
        )
        with (
            mock.patch.object(page_player.urllib.request, "getproxies", return_value={"http": address}),
            mock.patch.object(page_player, "_on_this_machine", return_value=False),
        ):
            self.play(body, reachable=page_player.LIBRARIES)
        self.assertEqual(asked, ["http://cdn.jsdelivr.net/a.js"])

    def test_a_loop_that_never_ends_is_said_and_stopped(self):
        before, page_player.LONGEST = page_player.LONGEST, 6.0
        self.addCleanup(setattr, page_player, "LONGEST", before)
        seen = self.play("<button onclick='for (;;) {}'>Start</button>")
        self.assertEqual(len(seen.errors_playing), 1)


if __name__ == "__main__":
    unittest.main()
