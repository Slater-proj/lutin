"""A visual tour of the interface: every screen, wide and narrow, light and dark, saved as PNG files for a person to look at
(QA pass of 2.2, item V13). Not a test (its name does not start with test_, the runner leaves it out): run it by hand.

    cd tests && python visual_tour.py OUT_FOLDER [light|dark ...]

The harness of the browser tests (tests/test_web_app_chat.py): a real Chrome against a real server, the fake engine of
tests/test_engine.py, a fictive machine and throwaway data, never the person's. Next to the pictures it writes tour.txt:
for each shot, the width of the page beyond the screen (a narrow screen must not scroll sideways) and the messages of
error the screen shows, so that what needs a look is found without opening every picture.
"""

import base64
import sys
import time
import unittest
from pathlib import Path

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

T = W.T

SETTINGS = [
    "general",
    "knowledge",
    "tools",
    "safety",
    "devices",
    "machine",
    "health",
    "data",
    "api",
    "diagnostics",
    "advanced",
]
AGENTS = ["overview", "goals", "missions", "team", "jobs"]
AUTOMATIONS = ["automation", "tasks"]
EXTENSIONS = ["store", "addons", "connectors"]
MODELS = ["installed", "recommended", "search", "measures", "engines"]
SCREENS = (
    [
        ("chat", "#/chat"),
        ("projects", "#/projects"),
        ("map", "#/map"),
        ("memory", "#/memory"),
        ("machines", "#/machines"),
    ]
    + [("agents-" + name, "#/agents/" + name) for name in AGENTS]
    + [("automations-" + name, "#/automations/" + name) for name in AUTOMATIONS]
    + [("extensions-" + name, "#/extensions/" + name) for name in EXTENSIONS]
    + [("models-" + name, "#/models/" + name) for name in MODELS]
    + [("settings-" + name, "#/settings/" + name) for name in SETTINGS]
)
SIZES = {"wide": (1280, 900), "narrow": (390, 844)}
OUT = Path(".")
THEMES = ["light", "dark"]


class Tour(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)

    def shoot(self, name, address, size, theme):
        p = self.page
        width, height = SIZES[size]
        p.commande(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=size == "narrow",
        )
        p.evaluer("localStorage.setItem('lutin.theme', %s)" % W.js(theme))
        p.aller(T.BASE + "/app/" + address)
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && (!!document.querySelector('main'))", 15)
        # the screen reads its data and settles (no animation is waited for: the shot shows what a person sees)
        time.sleep(1.2)
        found = p.evaluer(
            "JSON.stringify({over: document.documentElement.scrollWidth - innerWidth,"
            " problems: [...document.querySelectorAll('[role=alert]')].map((e) => e.innerText.trim()).filter(Boolean)})"
        )
        data = p.commande("Page.captureScreenshot", format="png", captureBeyondViewport=False)["data"]
        (OUT / f"{name}-{size}-{theme}.png").write_bytes(base64.b64decode(data))
        return found

    def test_tour(self):
        OUT.mkdir(parents=True, exist_ok=True)
        lines = []
        for theme in THEMES:
            for size in SIZES:
                for name, address in SCREENS:
                    found = self.shoot(name, address, size, theme)
                    lines.append(f"{name}\t{size}\t{theme}\t{found}")
        self.page.commande("Emulation.clearDeviceMetricsOverride")
        (OUT / "tour.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{len(lines)} pictures in {OUT}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    OUT = Path(sys.argv[1]).resolve()
    THEMES = [theme for theme in sys.argv[2:] if theme in ("light", "dark")] or THEMES
    unittest.main(argv=[sys.argv[0], "Tour"], verbosity=1)
