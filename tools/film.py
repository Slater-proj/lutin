"""The moving picture at the top of the README: a request typed, the page Lutin makes of it, and this page used. `python tools/film.py` writes
assets/demo.png and assets/demo.fr.png, played on the demonstration server of tools/captures.py (invented content, no real data).

The format is an animated PNG, written here with the standard library: every browser plays it, GitHub shows it as it is, and nothing is installed."""

import base64
import json
import struct
import sys
import time
import zlib

import capture_scenes
import captures

SIZE = "1280,760"
PLAYS = 0  # over and over: a visitor scrolls to it at any time (README: a still picture for who asked for less motion)
SIGNATURE = b"\x89PNG\r\n\x1a\n"


def chunks(png):
    """The (kind, data) of each chunk of a PNG."""
    if png[:8] != SIGNATURE:
        raise ValueError("not a PNG")
    at = 8
    while at < len(png):
        size = struct.unpack(">I", png[at : at + 4])[0]
        yield png[at + 4 : at + 8], png[at + 8 : at + 8 + size]
        at += 12 + size


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def animated(frames, plays=PLAYS):
    """One animated PNG from `frames`, [(png, milliseconds)], all of one size and one colour type."""
    out, order, header = [], 0, None
    for index, (png, wait) in enumerate(frames):
        parts = list(chunks(png))
        shape = next(data for kind, data in parts if kind == b"IHDR")
        if header is None:
            header = shape
            out += [_chunk(b"IHDR", shape), _chunk(b"acTL", struct.pack(">II", len(frames), plays))]
        elif shape != header:
            raise ValueError("the frames do not have one shape")
        out.append(
            _chunk(b"fcTL", struct.pack(">I", order) + shape[:8] + struct.pack(">IIHHBB", 0, 0, wait, 1000, 0, 0))
        )
        order += 1
        pixels = zlib.compress(zlib.decompress(b"".join(data for kind, data in parts if kind == b"IDAT")), 9)
        if index == 0:
            out.append(_chunk(b"IDAT", pixels))
        else:
            out.append(_chunk(b"fdAT", struct.pack(">I", order) + pixels))
            order += 1
    return SIGNATURE + b"".join(out) + _chunk(b"IEND", b"")


class Film(captures.Studio):
    def __init__(self, *args):
        super().__init__(*args)
        self.frames = []

    def shoot(self, wait):
        data = self.page.commande("Page.captureScreenshot", format="png", optimizeForSpeed=False)["data"]
        self.frames.append((base64.b64decode(data), wait))

    def write(self, text):
        self.page.evaluer(
            "(() => { const box = document.querySelector('#message'); box.focus(); box.value = %s;"
            " box.dispatchEvent(new Event('input', {bubbles: true})); })()" % json.dumps(text)
        )
        time.sleep(0.15)

    def press_in_page(self, x, y):
        """A press inside the page Lutin made: its frame is closed to the script of the interface."""
        x0, y0 = self.page.evaluer(
            "(r => [r.x, r.y])(document.querySelector('.creation-panel iframe').getBoundingClientRect())"
        )
        for kind in ("mousePressed", "mouseReleased"):
            self.page.commande("Input.dispatchMouseEvent", type=kind, x=x0 + x, y=y0 + y, button="left", clickCount=1)
        time.sleep(0.9)


def film(language, chrome):
    with captures.serveur_demo({"LUTIN_LANGUE": language}, projet=True) as (port, tmp):
        studio = Film(chrome, port, tmp, captures.ASSETS, SIZE)
        try:
            studio.open("chat")
            asked = capture_scenes.SCENES[language]["page"]["ask"]
            studio.shoot(900)
            for part in (0.15, 0.3, 0.45, 0.6, 0.75, 0.9, 1):
                studio.write(asked[: round(len(asked) * part)])
                studio.shoot(900 if part == 1 else 160)
            studio.write("")
            studio.open("chat/" + capture_scenes.PAGE_CONVERSATION)
            studio.shoot(1300)
            studio.beside("chat/" + capture_scenes.PAGE_CONVERSATION, "iframe")
            studio.shoot(1700)
            for x, wait in YEARS:
                studio.press_in_page(x, 140)
                studio.shoot(wait)
            return studio.frames
        finally:
            studio.page.fermer()


YEARS = ((68, 1300), (149, 1300), (229, 2600))  # where the three buttons of the page are, and how long each year stays

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for tongue, suffix in (("en", ""), ("fr", ".fr")):
        path = captures.ASSETS / ("demo%s.png" % suffix)
        path.write_bytes(animated(film(tongue, captures.navigateur())))
        print("✔ %s, %d kB" % (path.name, path.stat().st_size // 1000))
