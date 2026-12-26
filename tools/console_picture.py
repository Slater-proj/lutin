"""The picture of the console for the README: `python tools/console_picture.py` writes assets/capture-console.png and .fr.png.

The real console (`lutin.console`) plays an invented conversation on the terminal of its tests, and what this terminal shows is
photographed in the browser of tools/captures.py. No server, no model, no real data."""

import base64
import html
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE / "src"), str(HERE / "tests"), str(HERE / "tools")]

import captures  # noqa: E402
import cdp  # noqa: E402
from fake_terminal import Keys, Terminal  # noqa: E402

from lutin.console import app, screen  # noqa: E402

SIZE = (800, 850)
SCENES = {
    "en": {
        "ask": "Make a page for my gardening club",
        "file": "notes.txt",
        "read": "Opening hours\nMonday 6 pm\nSaturday 10 am",
        "write": "Write index.html",
        "old": "<h1>Title</h1>",
        "new": ["<h1>Friends of the Garden</h1>", "<p>Welcome</p>"],
        "home": "/home/lea/garden",
        "text": "Your page is ready, with the **hours** from your notes.\n\n| Day | Hour |\n|---|---|\n| Monday | 6 pm |\n"
        "| Saturday | 10 am |\n\n- open `index.html` to see it\n- tell me what to change, *in your own words*\n",
    },
    "fr": {
        "ask": "Fais une page pour mon association de jardinage",
        "file": "notes.txt",
        "read": "Horaires\nlundi 18 h\nsamedi 10 h",
        "write": "Écrire index.html",
        "old": "<h1>Titre</h1>",
        "new": ["<h1>Les Amis du Jardin</h1>", "<p>Bienvenue</p>"],
        "home": "/home/lea/jardin",
        "text": "Ta page est prête, avec les **horaires** de tes notes.\n\n| Jour | Heure |\n|---|---|\n| Lundi | 18 h |\n"
        "| Samedi | 10 h |\n\n- ouvre `index.html` pour la voir\n- dis-moi ce qu'il faut changer, *avec tes mots*\n",
    },
}


class Client:
    """What the server would answer."""

    address = "http://127.0.0.1:8765"

    def __init__(self, scene):
        self.scene = scene

    def is_available(self):
        return True

    def get(self, path):
        return {
            "/status": {
                "version": "3.0.0",
                "model": "granite4:tiny-h",
                "installed_models": ["granite4:tiny-h"],
                "engine": {"id": "ollama", "name": "Ollama", "running": True},
                "workspace": {"path": self.scene["home"]},
            },
            "/activity": {"items": []},
        }.get(path, {})

    def send(self, _path, _body, _method="POST"):
        return {"id": "c1"}

    def stream(self, _path, _body):
        scene = self.scene
        yield {"type": "tool_call", "name": "lire", "arguments": {"chemin": scene["file"]}}
        yield {"type": "tool_result", "name": "lire", "text": scene["read"]}
        diff = "\n".join([" <body>", "-" + scene["old"], *("+" + line for line in scene["new"])])
        yield {"type": "approval_request", "id": "a", "title": scene["write"], "diff": diff}
        yield {"type": "text", "text": scene["text"]}
        yield {"type": "speed", "write_tokens_per_s": 42}
        yield {"type": "tokens", "used": 2100, "total": 16000}


def as_page(terminal):
    """What the terminal shows, as a web page."""
    rows = []
    for row in terminal.rows:
        line = ""
        for char, codes in row:
            css, left = "", codes.split(";") if codes else []
            while left:
                code = left.pop(0)
                css += {"1": "font-weight:700;", "2": "opacity:.6;", "3": "font-style:italic;"}.get(code, "")
                if code in ("38", "48"):
                    red, green, blue = left[1:4]
                    left = left[4:]
                    css += f"{'color' if code == '38' else 'background'}:rgb({red},{green},{blue});"
            line += f'<span style="{css}">{html.escape(char)}</span>' if css else html.escape(char)
        rows.append(line or " ")
    style = (
        "body{margin:0;background:#0f1513;color:#e6e8e6}"
        "pre{margin:0;padding:14px 22px;font:15px/1.2 'Cascadia Mono',Consolas,'DejaVu Sans Mono',monospace}"
    )
    return f"<!doctype html><meta charset=utf-8><style>{style}</style><pre>" + "\n".join(rows).strip("\n") + "</pre>"


def picture(language):
    os.environ["LUTIN_LANGUE"] = language
    scene, terminal, pages = SCENES[language], Terminal(84, 60), []
    typed = Keys(scene["ask"], "<enter>", "<enter>", lambda: pages.append(as_page(terminal)), "<ctrl_c><ctrl_c>")
    app.Console(Client(scene), typed, screen.Screen(terminal.write, terminal.size(), 24)).run()
    return pages[0]


def main():
    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder,
        cdp.Page(captures.navigateur(), folder, size="{},{}".format(*SIZE)) as browser,
    ):
        browser.commande(
            "Emulation.setDeviceMetricsOverride", width=SIZE[0], height=SIZE[1], deviceScaleFactor=2, mobile=False
        )
        for language, name in (("en", "capture-console.png"), ("fr", "capture-console.fr.png")):
            shown = Path(folder) / f"{language}.html"
            shown.write_text(picture(language), encoding="utf-8")
            browser.aller(shown.as_uri())
            height = browser.evaluer("Math.ceil(document.querySelector('pre').getBoundingClientRect().height)")
            clip = {"x": 0, "y": 0, "width": SIZE[0], "height": height, "scale": 1}
            shot = browser.commande("Page.captureScreenshot", format="png", clip=clip, captureBeyondViewport=True)
            (HERE / "assets" / name).write_bytes(base64.b64decode(shot["data"]))
            print("assets/" + name)


if __name__ == "__main__":
    main()
