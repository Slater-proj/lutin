"""Play a page the assistant wrote, as a person would: open it, start it, press its keys, and say what was seen.

Reading a page again finds a missing file; it does not find a game that dies when it starts, a ball that never moves or a
screen that stays black. On two hundred browser games, a model that only read its own code again passed far fewer
requirements than the same model told what happened when the game was played (Play2Code, arXiv 2605.28258).

The browser is the one already installed, without a window, with a profile thrown away afterwards. The page runs in its
sandbox and reaches no address, except the public libraries a page usually loads (`LIBRARIES`): what a model wrote never
sends anything out while Lutin looks at it.

`play(address)` returns facts only (`Seen`); `problems` says to the model what does not work, `facts` what was seen."""

import base64
import collections
import json
import os
import re
import socket
import struct
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from . import offline
from .i18n import t as _t

# Where pages load their libraries and their fonts from.
LIBRARIES = (
    "cdn.jsdelivr.net",
    "unpkg.com",
    "cdnjs.cloudflare.com",
    "ajax.googleapis.com",
    "code.jquery.com",
    "esm.sh",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
)
SIZE = (1200, 800)
LONGEST = 45.0  # seconds for the whole look
ALIVE = 8.0  # seconds a page is given to answer « 1 » once an order got no answer: past them, it is stuck
SMALL = 0.25  # the pictures that are only compared are taken small: they are read here, byte by byte
STARTING = 20.0  # for the browser to be ready
SHOWN = 6  # errors kept
# The buttons that begin something, in the languages of the pages people ask for.
BEGIN = (
    r"^\W*(start|play|new game|begin|launch|jouer|commencer|démarrer|demarrer|lancer|nouvelle partie|c'est parti|go)\b"
)
# What a page listens to when nothing is read in its code.
USUAL_KEYS = ("Space", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Enter")
KEY_CODES = {
    "Space": (" ", 32),
    "Enter": ("Enter", 13),
    "ArrowLeft": ("ArrowLeft", 37),
    "ArrowUp": ("ArrowUp", 38),
    "ArrowRight": ("ArrowRight", 39),
    "ArrowDown": ("ArrowDown", 40),
    "ShiftLeft": ("Shift", 16),
    "ShiftRight": ("Shift", 16),
}
RE_KEYS = re.compile(r"""["'](Key[A-Z]|Digit\d|Arrow(?:Left|Right|Up|Down)|Space|Enter|Shift(?:Left|Right))["']""")
RE_LETTER = re.compile(r"""\bkey(?:\.toLowerCase\(\))?\s*={2,3}\s*["'](\w| )["']""")
SAME = 0.9995  # share of one colour above which a picture shows nothing: a ball and two bats are less than 1 %
MOVED = 0.0004  # share of the pixels that changed above which something moved


class PlayerError(Exception):
    """The page could not be looked at (no browser, a browser that does not start): says nothing of the page."""


@dataclass
class Seen:
    errors: list = field(default_factory=list)  # at loading
    errors_playing: list = field(default_factory=list)  # once started or touched
    missing: list = field(default_factory=list)  # addresses that could not be loaded
    canvas: bool = False
    empty: bool = False  # the drawing (or the page) is one colour at the end
    moves: bool = False  # something moves by itself
    answers: bool = False  # something changes when a key or the mouse is used
    started_with: str = ""  # the button that was pressed
    keys: tuple = ()
    idle_keys: tuple = ()  # those of its movements, when none of them changed anything but what moved already
    text: str = ""
    shot: bytes = b""  # the last picture, PNG


def problems(seen, game=False):
    """What does not work, one sentence each, for the model that wrote the page; [] when nothing was seen."""
    found = [_t("à l'ouverture, le navigateur dit : {}").format(error) for error in seen.errors]
    found += [_t("une fois la page lancée, le navigateur dit : {}").format(error) for error in seen.errors_playing]
    if seen.missing:
        found.append(_t("ces fichiers demandés par la page n'arrivent pas : {}").format(", ".join(seen.missing)))
    if seen.empty:
        found.append(
            _t("la zone de dessin est restée vide, d'une seule couleur : la personne ne verrait rien.")
            if seen.canvas
            else _t("la page est restée vide, d'une seule couleur : la personne ne verrait rien.")
        )
    elif game and seen.canvas and not seen.moves and not seen.answers:
        found.append(
            _t(
                "le jeu a été lancé et ces touches essayées ({}) : l'image n'a jamais changé. Rien ne bouge et rien ne répond."
            ).format(", ".join(seen.keys))
        )
    return found


def facts(seen):
    """What a person who opened the page would tell, in one line."""
    told = [_t("bouton « {} » pressé").format(seen.started_with)] if seen.started_with else []
    if seen.keys:
        told.append(_t("touches essayées : {}").format(", ".join(seen.keys)))
    told.append(_t("l'image bouge toute seule") if seen.moves else _t("rien ne bouge tout seul"))
    if seen.idle_keys:
        told.append(
            _t(
                "en tenant {} enfoncée, l'une après l'autre, rien n'a changé à part ce qui bougeait déjà : vérifie dans le code que ces touches agissent vraiment"
            ).format(", ".join(seen.idle_keys))
        )
    else:
        told.append(
            _t("les touches changent l'image") if seen.answers else _t("aucune touche ne change nettement l'image")
        )
    if seen.text:
        told.append(_t("texte affiché : {}").format(seen.text[:400]))
    return " ; ".join(told)


class _Socket:
    """The client side of a WebSocket (RFC 6455), what the browser's own protocol needs of it."""

    def __init__(self, port, path):
        self.link = socket.create_connection(("127.0.0.1", port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        self.link.sendall(
            f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        self.kept = b""
        while b"\r\n\r\n" not in self.kept:
            self._more()
        head, self.kept = self.kept.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise PlayerError("no handshake")

    def _more(self):
        piece = self.link.recv(65536)
        if not piece:
            raise PlayerError("closed")
        self.kept += piece

    def _read(self, count):
        while len(self.kept) < count:
            self._more()
        out, self.kept = self.kept[:count], self.kept[count:]
        return out

    def send(self, text):
        data = text.encode("utf-8")
        size = len(data)
        head = bytes([0x81, 0x80 | size]) if size < 126 else b""
        if not head:
            head = b"\x81\xfe" + struct.pack(">H", size) if size < 65536 else b"\x81\xff" + struct.pack(">Q", size)
        mask = os.urandom(4)
        self.link.sendall(head + mask + bytes(byte ^ mask[i % 4] for i, byte in enumerate(data)))

    def receive(self, patience):
        """The next message, or None when nothing came for `patience` seconds."""
        text = b""
        while True:
            self.link.settimeout(max(0.01, patience))
            try:
                while len(self.kept) < 2:
                    self._more()
            except TimeoutError:
                return None
            self.link.settimeout(10)
            first, second = self._read(2)
            size = second & 0x7F
            if size == 126:
                size = struct.unpack(">H", self._read(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._read(8))[0]
            data = self._read(size)
            if first & 0x0F == 0x8:
                raise PlayerError("closed")
            if first & 0x0F in (0x0, 0x1):
                text += data
                if first & 0x80:
                    return json.loads(text.decode("utf-8", "replace"))

    def close(self):
        try:
            self.link.close()
        except OSError:
            pass


class _Tab:
    """One page of the browser: orders sent, what the page says kept."""

    def __init__(self, port, path, end, reachable, stop=None):
        self.stop = stop
        self.socket, self.number, self.end = _Socket(port, path), 0, end
        self.reachable = (*reachable, "127.0.0.1", "localhost")
        self.errors, self.missing, self.asked = [], [], {}

    def _hear(self, message):
        method, told = message.get("method"), message.get("params") or {}
        if method == "Runtime.exceptionThrown":
            details = told.get("exceptionDetails") or {}
            said = (details.get("exception") or {}).get("description") or details.get("text") or "?"
            where = os.path.basename((details.get("url") or "").split("?")[0])
            line = f" ({where}:{details.get('lineNumber', 0) + 1})" if where else ""
            self._note(said.split("\n")[0][:300] + line)
        elif method == "Runtime.consoleAPICalled" and told.get("type") in ("error", "assert"):
            words = [str(one.get("value", one.get("description", ""))) for one in told.get("args") or []]
            self._note(" ".join(words).split("\n")[0][:300])
        elif method == "Network.requestWillBeSent":
            self.asked[told.get("requestId")] = (told.get("request") or {}).get("url", "")
        elif method == "Network.loadingFailed" and not told.get("canceled"):
            self._lost(self.asked.get(told.get("requestId"), ""))
        elif method == "Network.responseReceived" and (told.get("response") or {}).get("status", 0) >= 400:
            self._lost(told["response"].get("url", ""))
        elif method == "Page.javascriptDialogOpening":  # an alert would keep the page from going on
            self._send("Page.handleJavaScriptDialog", accept=True)

    def _note(self, text):
        if text and text not in self.errors and len(self.errors) < SHOWN:
            self.errors.append(text)

    def _lost(self, address):
        """A file the page did not get. One of another site is not counted: Lutin itself keeps the page from it."""
        host = urllib.parse.urlsplit(address).hostname if address.startswith(("http:", "https:")) else ""
        if not address or address.startswith("data:") or "favicon" in address or (host and host not in self.reachable):
            return
        name = address if host else os.path.basename(urllib.parse.unquote(address.split("?")[0]))
        if name not in self.missing:
            self.missing.append(name)

    def _send(self, method, **told):
        self.number += 1
        self.socket.send(json.dumps({"id": self.number, "method": method, "params": told}))
        return self.number

    def _next(self, end):
        """The next message before this moment, or None; the person's stop is heard meanwhile."""
        while (left := end - time.monotonic()) > 0:
            if self.stop is not None and self.stop.is_set():
                raise PlayerError("stopped")
            message = self.socket.receive(min(left, 0.5))
            if message is not None:
                return message
        return None

    def stuck(self):
        """True when the page does not even answer « 1 »: one of its loops never ends. A slow one answers."""
        self.end = time.monotonic() + ALIVE
        try:
            self.order("Runtime.evaluate", expression="1")
        except TimeoutError:
            return True
        return False

    def order(self, method, **told):
        """Send one order and return its answer; what the page says meanwhile is kept."""
        mine = self._send(method, **told)
        while True:
            message = self._next(self.end)
            if message is None:
                raise TimeoutError
            if message.get("id") == mine:
                return message.get("result") or {}
            self._hear(message)

    def wait(self, seconds):
        until = min(self.end, time.monotonic() + seconds)
        while (message := self._next(until)) is not None:
            self._hear(message)

    def value(self, expression):
        answer = self.order("Runtime.evaluate", expression=expression, returnByValue=True)
        return (answer.get("result") or {}).get("value")

    def key(self, kind, code):
        """`kind`: "keyDown" or "keyUp"."""
        key, number = KEY_CODES.get(code) or (code[-1].lower(), ord(code[-1]))
        same = {"key": key, "code": code, "windowsVirtualKeyCode": number}
        written = {"text": key} if len(key) == 1 and kind == "keyDown" else {}
        self.order("Input.dispatchKeyEvent", type=kind, **same, **written)

    def press(self, code):
        self.key("keyDown", code)
        self.wait(0.12)
        self.key("keyUp", code)

    def click(self, x, y):
        for kind in ("mousePressed", "mouseReleased"):
            self.order("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

    def picture(self, box=None):
        """A small picture of a part of the page, to compare; the whole page as it is without a box."""
        clip = {"clip": dict(box, scale=SMALL)} if box else {}
        return base64.b64decode(self.order("Page.captureScreenshot", format="png", **clip).get("data") or "")


def pixels(png):
    """A PNG of a browser (8 bits, RGB or RGBA, not interlaced) as an array of its lines; None for anything else."""
    import numpy

    if png[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    at, body, width, height, kind = 8, b"", 0, 0, 0
    while at + 8 <= len(png):
        size, name = struct.unpack(">I", png[at : at + 4])[0], png[at + 4 : at + 8]
        data = png[at + 8 : at + 8 + size]
        if name == b"IHDR":
            width, height, depth, kind, _, _, laced = struct.unpack(">IIBBBBB", data)
            if depth != 8 or kind not in (2, 6) or laced:
                return None
        elif name == b"IDAT":
            body += data
        at += size + 12
    step = 3 if kind == 2 else 4
    raw = numpy.frombuffer(zlib.decompress(body), dtype=numpy.uint8).reshape(height, width * step + 1)
    lines = numpy.zeros((height, width * step), dtype=numpy.uint8)
    above = numpy.zeros(width * step, dtype=numpy.uint8)
    for row in range(height):
        how, line = raw[row, 0], raw[row, 1:]
        if how == 1:  # each byte was written as its difference with the pixel on its left
            line = numpy.add.accumulate(line.reshape(width, step), axis=0, dtype=numpy.uint8).reshape(-1)
        elif how == 2:
            line = line + above
        elif how in (3, 4):
            line = _from_neighbours(line, above, step, how)
        lines[row] = above = line
    return lines.reshape(height, width, step)[:, :, :3]


def _from_neighbours(line, above, step, how):
    out, up = bytearray(line.tobytes()), above.tobytes()
    for i in range(len(out)):
        left = out[i - step] if i >= step else 0
        if how == 3:
            guess = (left + up[i]) >> 1
        else:
            corner = up[i - step] if i >= step else 0
            near = left + up[i] - corner
            far = (abs(near - left), abs(near - up[i]), abs(near - corner))
            guess = left if far[0] <= far[1] and far[0] <= far[2] else up[i] if far[1] <= far[2] else corner
        out[i] = (out[i] + guess) & 255
    import numpy

    return numpy.frombuffer(bytes(out), dtype=numpy.uint8)


def one_colour(picture):
    """The share of the most common colour of a picture (0 to 1)."""
    import numpy

    flat = picture.reshape(-1, 3).astype(numpy.uint32)
    _colours, counts = numpy.unique((flat[:, 0] << 16) | (flat[:, 1] << 8) | flat[:, 2], return_counts=True)
    return float(counts.max() / counts.sum())


def changed(before, after):
    """The share of the pixels that are clearly different between two pictures."""
    import numpy

    if before is None or after is None or before.shape != after.shape:
        return 1.0
    return float((numpy.abs(before.astype(numpy.int16) - after.astype(numpy.int16)).max(axis=2) > 24).mean())


def keys_of(code):
    """The keys a page listens to, read in its code; the usual ones when none is named."""
    named = RE_KEYS.findall(code)
    for one in RE_LETTER.findall(code):
        if one.isascii():
            named.append("Space" if one == " " else ("Digit" if one.isdigit() else "Key") + one.upper())
    counted = collections.Counter(named)
    return tuple(one for one, _times in counted.most_common(8)) or USUAL_KEYS


def elsewhere(natural, after):
    """True when `after` = (before, now) changed away from what changed by itself in `natural` = (before, now); None when it
    cannot be said: too much moves by itself, or the pictures cannot be compared."""
    import numpy

    masks = []
    for one, two in (natural, after):
        if one is None or two is None or one.shape != two.shape:
            return None
        masks.append(numpy.abs(one.astype(numpy.int16) - two.astype(numpy.int16)).max(axis=2) > 24)
    around, new = masks
    for axis in (0, 1):  # what moves is somewhere near, one moment later
        summed = numpy.cumsum(numpy.pad(around, [(NEAR + 1, NEAR) if a == axis else (0, 0) for a in (0, 1)]), axis=axis)
        ahead, behind = [slice(None)] * 2, [slice(None)] * 2
        ahead[axis], behind[axis] = slice(2 * NEAR + 1, None), slice(None, -2 * NEAR - 1)
        around = summed[tuple(ahead)] - summed[tuple(behind)] > 0
    if around.mean() > 0.5:
        return None
    return bool((new & ~around).sum() > 3)


# The time of a drawing can be held between two pictures: they take longer than what a key changes. The clock the page reads
# is held with it, so that nothing jumps afterwards.
HOLD = """(() => { const raf = requestAnimationFrame.bind(window), now = performance.now.bind(performance); let since = 0, lost = 0, line = [];
  performance.now = () => (since || now()) - lost;
  window.requestAnimationFrame = (f) => since ? (line.push(f), 0) : raf(() => f(performance.now()));
  Object.defineProperty(window, "__lutinHold", { value: (held) => { if (held && !since) since = now(); else if (!held && since) { lost += now() - since; since = 0; const all = line; line = []; all.forEach((f) => requestAnimationFrame(f)); } } }); })()"""
NEAR = 20  # points of the small pictures: how far something that moves goes in one moment
MOMENT = 0.06  # seconds
TRIES = 3
MOVEMENTS = ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "KeyA", "KeyD", "KeyQ", "KeyW", "KeyS", "KeyZ")


def _idle(tab, box, keys, again):
    """The keys of the movements, when holding them changed nothing but what moved already; () when one does something, or
    when it cannot be said. Each is held `TRIES` times: a ball that comes back or a score that changes at that very moment
    looks like an answer once, not every time."""
    keys = [key for key in keys if key in MOVEMENTS or key.startswith("Shift")][:4]

    def moment():
        tab.value("__lutinHold(false)")
        tab.wait(MOMENT)
        tab.value("__lutinHold(true)")
        return pixels(tab.picture(box))

    done, nothing = dict.fromkeys(keys, 0), dict.fromkeys(keys, 0)
    for _turn in range(TRIES):
        again()
        tab.wait(0.3)
        for key in keys:
            tab.value("__lutinHold(true)")
            one = pixels(tab.picture(box))
            two = moment()
            tab.key("keyDown", key)
            three = moment()
            tab.key("keyUp", key)
            tab.value("__lutinHold(false)")
            told = elsewhere((one, two), (two, three))
            done[key] += told is True
            nothing[key] += told is False
            if done[key] > 1:
                return ()
    return tuple(keys) if keys and min(nothing.values()) > 1 else ()


FACTS = """(() => {
  const shown = (e) => { const b = e.getBoundingClientRect(); return b.width > 4 && b.height > 4 && getComputedStyle(e).visibility !== "hidden"; };
  const middle = (e) => { const b = e.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; };
  const canvas = [...document.querySelectorAll("canvas")].filter(shown).sort((a, b) => b.width * b.height - a.width * a.height)[0];
  const box = canvas?.getBoundingClientRect();
  const start = [...document.querySelectorAll("button, a, [role=button], input[type=button]")].filter(shown).find((e) => new RegExp(BEGIN, "i").test((e.innerText || e.value || "").trim()));
  const inside = box && { x: Math.max(0, box.x), y: Math.max(0, box.y), width: Math.min(innerWidth, box.right) - Math.max(0, box.x), height: Math.min(innerHeight, box.bottom) - Math.max(0, box.y) };
  return { box: inside && inside.width > 20 && inside.height > 20 ? inside : null, start: start ? [...middle(start), (start.innerText || start.value).trim().slice(0, 40)] : null,
    text: document.body ? document.body.innerText.replace(/\\s+/g, " ").trim().slice(0, 1500) : "", code: [...document.scripts].map((s) => s.text).join("\\n").slice(0, 400000) };
})()"""


def _look(tab, address, more_code, seen):
    for name in ("Runtime", "Page", "Network"):
        tab.order(name + ".enable")
    tab.order("Page.addScriptToEvaluateOnNewDocument", source=HOLD)
    tab.order("Page.navigate", url=address)
    tab.wait(2.5)
    facts = tab.value(FACTS.replace("BEGIN", json.dumps(BEGIN))) or {}
    seen.errors, tab.errors = tab.errors, []
    seen.text, seen.canvas = facts.get("text", ""), bool(facts.get("box"))
    seen.keys = keys_of((facts.get("code") or "") + more_code)
    box = facts.get("box")
    if facts.get("start"):
        x, y, seen.started_with = facts["start"]
        tab.click(x, y)
    elif box:
        tab.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    def begin():
        for code in ("Enter", "Space"):
            if code in seen.keys and not seen.started_with:
                tab.press(code)

    begin()
    tab.wait(1.0)
    # The page may have shown its drawing only once started.
    box = (tab.value(FACTS.replace("BEGIN", json.dumps(BEGIN))) or {}).get("box") or box
    drawing, box = box, box or {"x": 0, "y": 0, "width": SIZE[0], "height": SIZE[1]}
    first = pixels(tab.picture(box))
    tab.wait(0.8)
    second = pixels(tab.picture(box))
    alone = changed(first, second)
    seen.moves = alone > MOVED
    most = 0.0
    for code in seen.keys:
        before = pixels(tab.picture(box))
        tab.press(code)
        most = max(most, changed(before, pixels(tab.picture(box))))
    # Something that moves by itself changes anyway: a key answers when it changes clearly more than that.
    seen.answers = most > max(MOVED, alone * 1.5)
    if seen.moves and drawing:
        seen.idle_keys = _idle(tab, box, seen.keys, begin)
    tab.wait(1.0)
    last = tab.picture(box)
    drawn = pixels(last)
    still = not seen.moves and not seen.answers
    # Words beside an empty drawing are the frame of a game that does not draw; on a page without drawing they are the page.
    seen.empty = drawn is not None and still and one_colour(drawn) > SAME and bool(drawing or not seen.text)
    seen.shot = tab.picture()
    seen.errors_playing = [one for one in tab.errors if one not in seen.errors]
    seen.missing = tab.missing[:SHOWN]


def _port(profile, process):
    file, end = profile / "DevToolsActivePort", time.monotonic() + STARTING
    while time.monotonic() < end and process.poll() is None:
        try:
            return int(file.read_text(encoding="ascii").split()[0])
        except (OSError, ValueError, IndexError):
            time.sleep(0.1)
    raise PlayerError(_t("Le navigateur ne s'est pas ouvert."))


def _tab(port, end, reachable, stop=None):
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5) as answer:  # noqa: S310 — this machine
                for one in json.loads(answer.read()):
                    if one.get("type") == "page":
                        return _Tab(port, one["webSocketDebuggerUrl"].split(str(port), 1)[1], end, reachable, stop)
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    raise PlayerError(_t("Le navigateur ne s'est pas ouvert."))


def sandboxed():
    """True when the browser keeps its own sandbox: not for the system's administrator (a container), who must turn it off."""
    return not (hasattr(os, "geteuid") and os.geteuid() == 0)


def only(hosts):
    """The option of the browser that makes every other host unknown to it. The browser is another program: the guard of the
    strict offline mode does not hear it."""
    return "--host-resolver-rules=MAP * ~NOTFOUND" + "".join(f" , EXCLUDE {host}" for host in hosts)


def _on_this_machine(host):
    return host == "localhost" or host.startswith("127.") or host == "::1"


def network(hosts):
    """The options that hold the browser to these hosts, with or without a proxy: one that is named in the settings of the
    system would reach every address in its place. It is asked for the public libraries only; one that runs on this machine
    is not used, since the browser would then reach this machine too."""
    found = urllib.request.getproxies()
    proxy = "" if offline.is_active() else found.get("https") or found.get("http") or ""
    place = urllib.parse.urlsplit(proxy if "//" in proxy else "//" + proxy)
    away = [host for host in hosts if host in LIBRARIES]
    if not away or not place.hostname or _on_this_machine(place.hostname):
        return [only(hosts), "--no-proxy-server"]
    way = f"PROXY {place.hostname}:{place.port or 80}"
    script = (
        f"function FindProxyForURL(u, h) {{ if ({json.dumps(away)}.indexOf(h) >= 0) return {json.dumps(way)};"
        f" return h == {json.dumps(place.hostname)} ? 'PROXY 127.0.0.1:9' : 'DIRECT'; }}"
    )
    return [
        only((*hosts, place.hostname)),
        "--proxy-pac-url=data:application/x-ns-proxy-autoconfig;base64," + base64.b64encode(script.encode()).decode(),
    ]


def play(address, code="", browser=None, reachable=LIBRARIES, stop=None):
    """Open the page at this address, start it, press its keys. `code`: the text of its own scripts, to know its keys.
    `reachable`: the hosts it may load from, none in strict offline mode. PlayerError when it could not be looked at,
    or when `stop` was set meanwhile."""
    from . import page_preview

    reachable = () if offline.is_active() else reachable

    if os.environ.get("LUTIN_TESTS") and not os.environ.get("LUTIN_TESTS_BROWSER"):
        raise PlayerError("a test that writes a page opens no browser")
    program = browser or page_preview.browser()
    if not program:
        raise PlayerError(_t("Aucun navigateur n'est installé."))
    folder = Path(tempfile.mkdtemp(prefix="lutin-player-"))
    command = [
        *program,
        "--headless=new",
        "--disable-gpu",
        "--enable-unsafe-swiftshader",  # drawings in 3D without a graphics card: without it they all fail
        "--no-first-run",
        "--disable-extensions",
        "--disable-background-networking",
        "--mute-audio",
        "--hide-scrollbars",
        "--remote-debugging-port=0",
        *network(reachable),
        "--user-data-dir=" + str(folder / "profile"),
        "--window-size=%d,%d" % SIZE,
        *([] if sandboxed() else ["--no-sandbox"]),
        "about:blank",
    ]
    seen, process, tab = Seen(), None, None
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        tab = _tab(_port(folder / "profile", process), time.monotonic() + LONGEST, reachable, stop)
        try:
            _look(tab, address, code, seen)
        except TimeoutError:
            if not tab.stuck():
                raise PlayerError("too slow here to say anything") from None
            seen.errors_playing.append(_t("la page ne répond plus : une boucle ne finit jamais"))
        return seen
    except (OSError, ValueError, KeyError, zlib.error, subprocess.SubprocessError) as error:
        raise PlayerError(_t("Le navigateur ne s'est pas ouvert.")) from error
    finally:
        if tab:
            tab.socket.close()
        if process:
            process.kill()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                pass
        page_preview._clean(folder)
