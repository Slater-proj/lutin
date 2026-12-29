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
class RealPages(unittest.TestCase):
    def setUp(self):
        real = mock.patch.dict(os.environ, {"LUTIN_TESTS_BROWSER": "1"})  # anywhere else, a test opens no browser
        real.start()
        self.addCleanup(real.stop)

    def play(self, body):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "index.html"
            page.write_text(body, encoding="utf-8")
            return page_player.play(page.as_uri(), reachable=())

    def test_a_game_that_works(self):
        seen = self.play(GAME.replace("BODY", ""))
        self.assertEqual(page_player.problems(seen, game=True), [])
        self.assertTrue(seen.moves and seen.canvas)
        self.assertEqual((seen.started_with, seen.keys), ("Jouer", ("KeyM",)))
        self.assertTrue(seen.shot.startswith(b"\x89PNG"))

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

    def test_a_loop_that_never_ends_is_said_and_stopped(self):
        before, page_player.LONGEST = page_player.LONGEST, 6.0
        self.addCleanup(setattr, page_player, "LONGEST", before)
        seen = self.play("<button onclick='for (;;) {}'>Start</button>")
        self.assertEqual(len(seen.errors_playing), 1)


if __name__ == "__main__":
    unittest.main()
