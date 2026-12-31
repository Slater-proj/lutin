"""Page preview: Lutin opens a page in a browser without a window (Chrome, Edge or Chromium, already installed),
takes a screenshot and reads what the page shows.

That is how the rendering of an HTML file or a script is checked before saying "it's fine": the screenshot is shown
to the user in the conversation, and the model receives the text really displayed, the errors of the JavaScript
console and the page title.

Guard rails: only a file of the working folder or an address of this machine (127.0.0.1, localhost) is opened; the
temporary profile is thrown away afterwards (no cookie, no session); the time is limited; the page runs in the
browser's sandbox.
"""

import html
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
from pathlib import Path

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import images, offline, page_player, tools
from .i18n import t

TIMEOUT = 40  # seconds at most per browser launch
WAIT_MS = 3000  # virtual time given to the page to load and animate
WIDTH = (320, 3000)
HEIGHT = (200, 4000)
MAX_TEXT = 1800
RE_CONSOLE = re.compile(r'CONSOLE[^\]]*\]\s*"(.*?)"(?:, source: (\S+) \((\d+)\))?\s*$')


def browser():
    """The command (a list) of an installed Chromium browser, or None. LUTIN_NAVIGATEUR forces a path."""
    forced = os.environ.get("LUTIN_NAVIGATEUR", "").strip()
    if forced and Path(forced).is_file():
        return [forced]
    candidates = []
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
        base = os.environ.get(var)
        if base:
            candidates += [
                Path(base) / "Google/Chrome/Application/chrome.exe",
                Path(base) / "Microsoft/Edge/Application/msedge.exe",
                Path(base) / "Chromium/Application/chrome.exe",
            ]
    candidates += [
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return [str(candidate)]
    for name in (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "chrome",
        "microsoft-edge",
        "msedge",
    ):
        found = shutil.which(name)
        if found:
            return [found]
    return None


HERE = ("127.0.0.1", "localhost", "[::1]")
UNREACHED = "ERR_NAME_NOT_RESOLVED"


def address(cible):
    """The address to open: a file of the working folder (relative path) or http://127.0.0.1|localhost[:port]/...

    Anything else raises ToolError.
    """
    cible = str(cible or "").strip()
    if re.match(r"^https?://", cible, re.I):
        host = urllib.parse.urlsplit(cible).hostname
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise _m.ToolError(
                t(
                    "Seules les pages de cette machine (127.0.0.1, localhost) ou un fichier du dossier de travail peuvent être ouverts."
                )
            )
        return cible
    path = tools.safe_path(cible)
    if not path.is_file():
        raise _m.ToolError(t("Fichier introuvable : {}").format(cible))
    return path.as_uri()


def _clean(folder):
    """Delete the temporary profile. On Windows the browser takes a moment to release its files, so retry."""
    for _ in range(8):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return
        time.sleep(0.5)


def _launch(command, delay):
    """Run the browser once, with no stdin, and keep its output."""
    return subprocess.run(command, capture_output=True, timeout=delay, stdin=subprocess.DEVNULL)


def screenshot(url, largeur=1200, hauteur=800, navigateur_=None):
    """Return (PNG bytes, displayed text, title, console messages).

    Raises ToolError when the browser is missing or produces no screenshot.
    """
    nav = navigateur_ or browser()
    if not nav:
        raise _m.ToolError(
            t("Aucun navigateur (Chrome, Edge ou Chromium) n'est installé sur cette machine : l'aperçu est impossible.")
        )
    largeur, hauteur = max(WIDTH[0], min(WIDTH[1], int(largeur))), max(HEIGHT[0], min(HEIGHT[1], int(hauteur)))
    tmp = tempfile.mkdtemp(prefix="lutin-apercu-")
    try:
        output_png = Path(tmp) / "capture.png"
        base = [
            *nav,
            "--headless=new",
            "--disable-gpu",
            "--enable-unsafe-swiftshader",  # drawings in 3D without a graphics card: without it they all fail
            "--no-first-run",
            "--disable-extensions",
            "--hide-scrollbars",
            "--mute-audio",
            "--disable-background-networking",
            *page_player.network(HERE if offline.is_active() else (*HERE, *page_player.LIBRARIES)),
            "--user-data-dir=" + str(Path(tmp) / "profil"),
            "--window-size=%d,%d" % (largeur, hauteur),
            "--virtual-time-budget=%d" % WAIT_MS,
        ]
        # in a container (root), Chrome otherwise refuses to start
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            base.append("--no-sandbox")
        try:
            shot = _launch([*base, "--enable-logging=stderr", "--v=0", "--screenshot=" + str(output_png), url], TIMEOUT)
            dom = _launch([*base, "--dump-dom", url], TIMEOUT)
        except subprocess.TimeoutExpired:
            raise _m.ToolError(t("La page n'a pas fini de se charger en {} secondes.").format(TIMEOUT)) from None
        except OSError as error:
            raise _m.ToolError(t("Le navigateur n'a pas pu démarrer : {}").format(error)) from error
        if not output_png.is_file() or output_png.stat().st_size < 100:
            raise _m.ToolError(
                t("Le navigateur n'a produit aucune capture : {}").format(
                    shot.stderr.decode("utf-8", "replace").strip()[-300:] or t("(aucun message)")
                )
            )
        png = output_png.read_bytes()
    finally:
        _clean(tmp)
    console = []
    for line in shot.stderr.decode("utf-8", "replace").splitlines():
        m = RE_CONSOLE.search(line)
        if m:
            source = f" ({os.path.basename(m.group(2))}:{m.group(3)})" if m.group(2) else ""
            console.append(m.group(1)[:300] + source)
    page_html = dom.stdout.decode("utf-8", "replace")
    title = re.search(r"<title[^>]*>(.*?)</title>", page_html, re.S | re.I)
    without_scripts = re.sub(r"<(head|script|style|noscript|template)\b.*?</\1>", " ", page_html, flags=re.S | re.I)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", without_scripts)).strip()

    return png, html.unescape(text), html.unescape(title.group(1).strip()) if title else "", console[:15]


def _is_error(line):
    return UNREACHED not in line and bool(
        re.search(r"Uncaught|Error|erreur|Failed|refused|blocked|404|not defined", line, re.I)
    )


def tool_preview(cible, largeur, hauteur, ctx, navigateur_=None):
    """The « apercu_page » tool.

    It asks for approval, takes the screenshot, shows it to the user and describes the page to the model.
    """
    url = address(cible)
    largeur, hauteur = largeur or 1200, hauteur or 800
    try:
        largeur, hauteur = int(largeur), int(hauteur)
    except (TypeError, ValueError):
        raise _m.ToolError(t("Largeur et hauteur : des nombres entiers de pixels.")) from None
    if not ctx["accord"](
        t("Aperçu de la page"),
        t("Ouvre {} dans un navigateur sans fenêtre (profil temporaire) et en prend une capture, {}×{}.").format(
            cible, largeur, hauteur
        ),
        "",
        auto=ctx["auto_commandes"],
    ):
        return tools.refusal(ctx, t("Refusé par l'utilisateur : rien n'a été ouvert."))
    png, text, title, console = screenshot(url, largeur, hauteur, navigateur_)
    ident = images.save(png)
    ctx.setdefault("medias", []).append(ident)
    errors = [c for c in console if _is_error(c)]
    lines = [
        t(
            "Capture faite ({}×{}) et montrée à l'utilisateur dans la conversation. Tu ne vois pas l'image : appuie-toi sur ce texte."
        ).format(largeur, hauteur),
        t("Titre de la page : {}").format(title or t("(aucun)")),
        t("Texte affiché ({} caractères) : {}").format(
            len(text), text[:MAX_TEXT] + (" …" if len(text) > MAX_TEXT else "") or t("(la page est vide)")
        ),
    ]
    if console:
        lines.append(t("Console du navigateur ({} message(s), dont {} erreur(s)) :").format(len(console), len(errors)))
        lines += ["- " + c for c in console]
    else:
        lines.append(t("Console du navigateur : aucun message."))
    if any(UNREACHED in c for c in console):
        lines.append(
            t(
                "« {} » : dans cet aperçu, la page n'atteint que cette machine et les bibliothèques publiques (seulement cette machine en mode hors ligne strict). Ce n'est pas forcément une erreur de la page."
            ).format(UNREACHED)
        )
    return "\n".join(lines)
