"""The icons the server hands out: the SVG logo and square PNG icons, drawn by hand when the file is missing.

Re-exported by `core` under the same names.
"""

import struct
import zlib
from pathlib import Path

_WEB = Path(__file__).resolve().parent / "web"

try:
    ICONE_SVG = (_WEB / "logo.svg").read_text(encoding="utf-8")
except OSError:
    ICONE_SVG = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#0b0f14"/>'
        '<circle cx="50" cy="50" r="38" fill="#5aa9ff" opacity=".18"/><circle cx="50" cy="50" r="27" fill="#5aa9ff"/></svg>'
    )
ICONS = {}


def icon_png(n):
    """Icône carrée n x n : le logo de Lutin (web/icones/icone-n.png). Sans ce fichier : un point lumineux dessiné à la main (PNG fabriqué avec zlib). Gardée en mémoire."""
    if n in ICONS:
        return ICONS[n]
    try:
        ICONS[n] = (_WEB / "icones" / f"icone-{n}.png").read_bytes()
        return ICONS[n]
    except OSError:
        pass
    centre, rayon, halo = n / 2, n * 0.27, n * 0.38
    fond, bleu = (11, 15, 20), (90, 169, 255)
    lignes = bytearray()
    for y in range(n):
        lignes.append(0)  # filtre « aucun » de la ligne
        dy = y + 0.5 - centre
        for x in range(n):
            d = ((x + 0.5 - centre) ** 2 + dy * dy) ** 0.5
            if d >= halo:
                lignes += bytes(fond)
                continue
            if d <= rayon - 0.7:
                t = 1.0
            elif d <= rayon + 0.7:
                t = (rayon + 0.7 - d) / 1.4
            else:
                t = 0.35 * ((halo - d) / (halo - rayon)) ** 2
            lignes += bytes(int(fond[i] + (bleu[i] - fond[i]) * t) for i in range(3))

    def bloc(genre, donnees):
        return (
            struct.pack(">I", len(donnees))
            + genre
            + donnees
            + struct.pack(">I", zlib.crc32(genre + donnees) & 0xFFFFFFFF)
        )

    ICONS[n] = (
        b"\x89PNG\r\n\x1a\n"
        + bloc(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
        + bloc(b"IDAT", zlib.compress(bytes(lignes), 9))
        + bloc(b"IEND", b"")
    )
    return ICONS[n]
