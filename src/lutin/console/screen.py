"""Drawing in a terminal: styles, the width characters really take, boxes, and a zone at the bottom that is redrawn in place.

Everything is made of spans `(text, style)`: the text is cut to the width first and coloured last, so a colour never counts as
a character. What has been said for good is printed once and belongs to the terminal (it scrolls, it can be copied); only the
last lines are redrawn (`Live`).
"""

import os
import shutil
import sys
import unicodedata

# style: (24-bit colour, colour among 256, other attributes). Colours that read on a dark and on a light background.
STYLES = {
    "": (None, None, ""),
    "strong": (None, None, "1"),
    "dim": (None, None, "2"),
    "italic": (None, None, "3"),
    "title": ((46, 158, 107), 35, "1"),
    "accent": ((46, 158, 107), 35, ""),
    "deep": ((24, 104, 72), 23, ""),
    "gold": ((214, 158, 46), 178, ""),
    "code": ((74, 144, 196), 68, ""),
    "added": ((46, 158, 107), 35, ""),
    "removed": ((205, 92, 92), 167, ""),
    "bad": ((205, 92, 92), 167, "1"),
    "chosen": ((46, 158, 107), 35, "1"),
}
MAX_WIDTH = 100  # a longer line is hard to read
TABS = "    "


def colours(env=None, system=os.name):
    """How many colours this terminal draws: 0, 256 or 16 million (24)."""
    env = os.environ if env is None else env
    if env.get("NO_COLOR") or env.get("TERM") == "dumb":
        return 0
    if "truecolor" in env.get("COLORTERM", "") or "24bit" in env.get("COLORTERM", "") or system == "nt":
        return 24
    return 256


def understand_codes():
    """The classic window of Windows writes the codes of colour as letters until it is told to obey them."""
    if os.name != "nt":
        return
    import ctypes

    kernel, mode = ctypes.WinDLL("kernel32"), ctypes.c_uint32()
    kernel.GetStdHandle.restype = ctypes.c_void_p
    screen = ctypes.c_void_p(kernel.GetStdHandle(-11))
    if kernel.GetConsoleMode(screen, ctypes.byref(mode)):
        kernel.SetConsoleMode(screen, mode.value | 0x0004)


def clean(text):
    """The text without what would move the cursor or change the terminal: a model, a file or a web page writes only words."""
    text = str(text).replace("\t", TABS).replace("\r", "")
    return "".join(c for c in text if c == "\n" or (ord(c) >= 32 and not 0x7F <= ord(c) <= 0x9F))


def char_width(char):
    if unicodedata.combining(char) or unicodedata.category(char) in ("Cf", "Mn", "Me"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def width_of(text):
    """The columns a text takes."""
    return len(text) if text.isascii() else sum(char_width(char) for char in text)


def spans_width(spans):
    return sum(width_of(text) for text, _style in spans)


def cut(text, columns):
    """The text on one line of at most `columns`, with « … » when it does not fit."""
    text = " ".join(str(text).split())
    if width_of(text) <= columns:
        return text
    kept, used = "", 0
    for char in text:
        if used + char_width(char) > columns - 1:
            break
        kept, used = kept + char, used + char_width(char)
    return kept.rstrip() + "…"


def cut_spans(spans, columns):
    """The spans that fit on one line, the last one cut with « … »."""
    kept, left = [], columns
    for text, style in spans:
        if width_of(text) <= left:
            kept.append((text, style))
            left -= width_of(text)
            continue
        shorter = ""
        for char in text:
            if width_of(shorter) + char_width(char) > left - 1:
                break
            shorter += char
        return [*kept, (shorter + "…", style)] if left > 0 else kept
    return kept


def wrap(spans, columns, first=(), after=()):
    """The spans on lines of at most `columns`, cut between words. `first` begins the first line, `after` the others."""
    lines, line = [], list(first)
    used = start = spans_width(line)
    for text, style in spans:
        for piece in _pieces(text):
            size = width_of(piece)
            if used + size > columns and used > start:
                if piece == " ":
                    continue
                lines.append(line)
                line = list(after)
                used = start = spans_width(line)
            while size > columns - start and size > 1:  # a word longer than the line: an address, a path
                room, word = columns - used, ""
                for char in piece:
                    if width_of(word) + char_width(char) > room:
                        break
                    word += char
                if not word:
                    break
                line.append((word, style))
                lines.append(line)
                line = list(after)
                used = start = spans_width(line)
                piece = piece[len(word) :]
                size = width_of(piece)
            line.append((piece, style))
            used += size
    lines.append(line)
    return lines


def _pieces(text):
    word = ""
    for char in text:
        if char == " ":
            if word:
                yield word
            yield " "
            word = ""
        else:
            word += char
    if word:
        yield word


class Screen:
    """The terminal: its size, its colours, and the text sent to it."""

    def __init__(self, out=None, size=None, level=None):
        self.out = out or self._write
        if out is None:
            understand_codes()
        self._size = size
        self.level = colours() if level is None else level

    @staticmethod
    def _write(text):
        sys.stdout.write(text)
        sys.stdout.flush()

    def size(self):
        """(columns, lines), one column kept free: writing in the last one makes some terminals jump to the next line."""
        columns, lines = self._size or shutil.get_terminal_size((80, 24))
        return max(20, columns - 1), max(8, lines)

    def columns(self):
        return min(self.size()[0], MAX_WIDTH)

    def paint(self, spans):
        """The spans as the terminal reads them."""
        out = []
        for text, style in spans:
            if isinstance(style, tuple):  # a piece of the hat
                out.append(f"\x1b[{';'.join(_ink(style, self.level))}m{text}\x1b[0m")
                continue
            full, small, rest = STYLES[style]
            codes = [rest] if rest else []
            if full and self.level == 24:
                codes.append("38;2;{};{};{}".format(*full))
            elif full and self.level:
                codes.append(f"38;5;{small}")
            out.append(f"\x1b[{';'.join(codes)}m{text}\x1b[0m" if codes and self.level else text)
        return "".join(out)

    def say(self, *lines):
        """Prints lines for good. Each is a list of spans."""
        self.out("".join(self.paint(line) + "\n" for line in lines))

    def box(self, rows, style="deep", columns=None):
        """The rows in a rounded frame, as wide as `columns`."""
        inner = (columns or self.columns()) - 4
        lines = [[("╭" + "─" * (inner + 2) + "╮", style)]]
        for row in rows:
            row = cut_spans(row, inner)
            lines.append([("│ ", style), *row, (" " * (inner - spans_width(row)), ""), (" │", style)])
        return [*lines, [("╰" + "─" * (inner + 2) + "╯", style)]]


class Live:
    """The zone at the bottom of the screen that is redrawn: the end of an answer being written, the message box, a list."""

    def __init__(self, screen):
        self.screen, self.above, self.last = screen, 0, None  # above: the lines of the zone over the cursor

    def _erase(self):
        return "\r" + (f"\x1b[{self.above}A" if self.above else "") + "\x1b[J"

    def update(self, lines, cursor=None):
        """Draws these lines in the place of the former ones. `cursor`: (line, column) where the person types, hidden without."""
        most = self.screen.size()[1] - 1
        if len(lines) > most:  # never more than the window: what scrolled away could not be redrawn
            dropped = len(lines) - most
            lines, cursor = lines[dropped:], cursor and (max(0, cursor[0] - dropped), cursor[1])
        drawn = "\n".join(self.screen.paint(line) for line in lines)
        if (drawn, cursor) == self.last:
            return
        text = self._erase() + drawn
        self.above = max(0, len(lines) - 1)
        if cursor:
            up = len(lines) - 1 - cursor[0]
            text += (f"\x1b[{up}A" if up else "") + "\r" + (f"\x1b[{cursor[1]}C" if cursor[1] else "") + "\x1b[?25h"
            self.above = cursor[0]
        else:
            text += "\x1b[?25l"
        self.last = (drawn, cursor)
        self.screen.out("\x1b[?2026h" + text + "\x1b[?2026l")  # drawn in one go where the terminal knows how

    def commit(self, lines, then=None):
        """Prints lines for good above the zone, and draws the zone again (`then`), or leaves it empty."""
        self.screen.out(self._erase() + "".join(self.screen.paint(line) + "\n" for line in lines))
        self.above, self.last = 0, None
        if then is not None:
            self.update(then)

    def clear(self):
        """Takes the zone away and gives the cursor back."""
        self.screen.out(self._erase() + "\x1b[?25h")
        self.above, self.last = 0, None


# The hat of Lutin, drawn with half blocks: two points per character, one above the other.
_HAT = (
    ".............Y..",
    "..........GGYYY.",
    "........GGGG.Y..",
    ".......GGGGGG...",
    "......GGGGGGG...",
    ".....GGGGGGGG...",
    "....gGGGGGGGg...",
    "...ggGGGGGGggg..",
    ".gggggggggggggg.",
    "..DDDDDDDDDDDD..",
    "...DWWDDDWWD....",
    "...DWKDDDWKD....",
)
_INK = {
    "G": (46, 158, 107),
    "g": (24, 104, 72),
    "D": (22, 32, 30),
    "W": (244, 244, 240),
    "K": (0, 0, 0),
    "Y": (240, 178, 50),
}
_SMALL = {"G": 35, "g": 23, "D": 234, "W": 255, "K": 16, "Y": 214}


def hat(level):
    """The six lines of the hat, as spans, each 16 columns wide. Without colours: nothing, a shape of blocks says little."""
    if not level:
        return []
    lines = []
    for above, below in zip(_HAT[::2], _HAT[1::2], strict=False):
        line = []
        for top, bottom in zip(above, below, strict=False):
            if top == bottom == ".":
                line.append((" ", ""))
            elif bottom == ".":
                line.append(("▀", (top, "")))
            else:
                line.append(("▄" if top == "." else "▀", (bottom, "") if top == "." else (top, bottom)))
        lines.append(line)
    return lines


def _ink(style, level):
    """The codes of two points of the hat: the colour of the block, and the one under it."""
    codes = []
    for dot, kind in zip(style, (38, 48), strict=False):
        if dot and level == 24:
            codes.append("{};2;{};{};{}".format(kind, *_INK[dot]))
        elif dot:
            codes.append(f"{kind};5;{_SMALL[dot]}")
    return codes
