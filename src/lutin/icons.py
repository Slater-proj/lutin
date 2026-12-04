"""The icons the server hands out: the SVG logo and square PNG icons, drawn by hand when the file is missing.

Re-exported by `core` under the same names.
"""

import struct
import zlib
from pathlib import Path
from . import app_context as _context

_WEB = Path(__file__).resolve().parent / "web"

try:
    ICONE_SVG = (_WEB / "logo.svg").read_text(encoding="utf-8")
except OSError:
    ICONE_SVG = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#0b0f14"/>'
        '<circle cx="50" cy="50" r="38" fill="#5aa9ff" opacity=".18"/><circle cx="50" cy="50" r="27" fill="#5aa9ff"/></svg>'
    )
ICONS = {}  # PNG bytes by side length, kept in memory


def icon_png(n):
    """Square n x n icon: the Lutin logo (web/icones/icone-n.png).

    Without that file: a glowing dot drawn by hand (PNG built with zlib). Kept in memory.
    """
    if n in ICONS:
        return ICONS[n]
    try:
        ICONS[n] = (_WEB / "icones" / f"icone-{n}.png").read_bytes()
        return ICONS[n]
    except OSError:
        pass
    center, radius, halo = n / 2, n * 0.27, n * 0.38
    background, blue = (11, 15, 20), (90, 169, 255)
    rows = bytearray()
    for y in range(n):
        # PNG filter type 'none' for this row.
        rows.append(0)
        dy = y + 0.5 - center
        for x in range(n):
            d = ((x + 0.5 - center) ** 2 + dy * dy) ** 0.5
            if d >= halo:
                rows += bytes(background)
                continue
            if d <= radius - 0.7:
                t = 1.0
            elif d <= radius + 0.7:
                t = (radius + 0.7 - d) / 1.4
            else:
                t = 0.35 * ((halo - d) / (halo - radius)) ** 2
            rows += bytes(int(background[i] + (blue[i] - background[i]) * t) for i in range(3))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    ICONS[n] = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )
    return ICONS[n]


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, ICONS)
