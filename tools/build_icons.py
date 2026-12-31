"""Build the images of the Lutin logo, at the size where it is seen.

The character has a transparent background wherever a background would show:
- src/lutin/web/logo.svg: browser tab and page logo (hand-made source, nothing to generate);
- src/lutin/web/lutin.ico: notification-area icon (Lutin zone);
- installateur/windows/lutin.ico: icon of lutin-setup-<version>.exe, of the shortcuts and of the uninstaller
  (16, 32, 48, 256 px);
- installateur/windows/assistant-grand.bmp (164 × 314) and assistant-petit.bmp (55 × 58): images of the setup
  wizard (the character on the page background);
- src/lutin/web/icones/icone-180.png, icone-192.png, icone-512.png: application icons (phone home screen), drawn from
  assets/logo-plein.svg. They keep their dark tile, which fills the square: iOS fills transparency with black and rounds
  the corners itself;
- assets/logo-512.png: the same tile, for the pages that need an image.

The transparency comes from Chrome, already installed: the SVG is rendered on a black background, then on a white
one; the difference gives the transparency.

Usage (after a change of the logo; the generated files are committed):
    pip install pillow
    python tools/build_icons.py

Pillow is needed only for this tool, not for Lutin itself. Chrome is looked up at its usual location, or in the
LUTIN_CHROME variable.
"""

import os
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageChops

RACINE = Path(__file__).resolve().parent.parent
WEB = RACINE / "src" / "lutin" / "web"
SVG = WEB / "logo.svg"
TUILE = RACINE / "assets" / "logo-plein.svg"  # the logo with its dark tile (application icons only)
WINDOWS = RACINE / "installateur" / "windows"
FOND = (11, 15, 20)  # #0b0f14, the page background
TAILLES_ICO = [(16, 16), (32, 32), (48, 48), (256, 256)]
CHROME = os.environ.get("LUTIN_CHROME") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
TAILLE_RENDU = 1024


def chrome_rend(couleur_fond, svg=SVG):
    """The SVG shown on a plain background, as a square image of TAILLE_RENDU px."""
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(
            f'<html><body style="margin:0;background:#{couleur_fond}"><img src="{svg.resolve().as_uri()}" style="width:{TAILLE_RENDU}px;height:{TAILLE_RENDU}px;display:block"></body></html>',
            encoding="utf-8",
        )
        capture = Path(tmp) / "capture.png"
        subprocess.run(
            [
                CHROME,
                "--headless",
                "--disable-gpu",
                "--allow-file-access-from-files",
                f"--window-size={TAILLE_RENDU},{TAILLE_RENDU}",
                "--screenshot=" + str(capture),
                page.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
        return Image.open(capture).convert("RGB").crop((0, 0, TAILLE_RENDU, TAILLE_RENDU))


def logo_transparent():
    """The character as RGBA, cropped to itself and square.

    On black, a colour is worth c·a: that colour is kept (the edges are a little dark).
    """
    black, white = chrome_rend("000000"), chrome_rend("ffffff")
    alpha = ImageChops.subtract(white, black).convert("L").point(lambda v: 255 - v)
    rgba = Image.merge("RGBA", (*black.split(), alpha))  # edges slightly darkened: negligible at these sizes
    box = alpha.point(lambda v: 255 if v > 8 else 0).getbbox()
    side = max(box[2] - box[0], box[3] - box[1]) + 8
    cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    return rgba.crop((cx - side // 2, cy - side // 2, cx + side // 2, cy + side // 2))


def sur_fond(personnage, size, marge):
    """Full-size image on the page background, the character centred (margin in px on each edge)."""
    side = min(size) - 2 * marge
    image = Image.new("RGB", size, FOND)
    image.paste(
        personnage.resize((side, side), Image.LANCZOS),
        ((size[0] - side) // 2, (size[1] - side) // 2),
        personnage.resize((side, side), Image.LANCZOS),
    )
    return image


def main():
    """Build every image of the logo: the icons, the setup wizard bitmaps and the application icons."""
    character = logo_transparent()
    character.save(WEB / "lutin.ico", sizes=TAILLES_ICO)
    character.save(WINDOWS / "lutin.ico", sizes=TAILLES_ICO)
    sur_fond(character, (164, 314), 12).save(WINDOWS / "assistant-grand.bmp")
    sur_fond(character, (55, 58), 1).save(WINDOWS / "assistant-petit.bmp")
    tile = chrome_rend("0b0f14", TUILE)
    tile.resize((512, 512), Image.LANCZOS).save(RACINE / "assets" / "logo-512.png", optimize=True)
    for n in (180, 192, 512):
        tile.resize((n, n), Image.LANCZOS).save(WEB / "icones" / f"icone-{n}.png", optimize=True)
    print("Images écrites dans", WEB, "et", WINDOWS)


if __name__ == "__main__":
    main()
