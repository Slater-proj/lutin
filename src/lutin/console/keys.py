"""The keyboard, key by key: `("text", "é")`, `("key", "up")`, `("paste", "several\nlines")`.

On Linux and macOS the terminal sends bytes, with escape sequences for the arrows; on Windows the system gives the
keys one by one. Both end as the same names, and everything above knows only them. While it reads, the terminal shows nothing by
itself and Ctrl+C is a key like the others: it stops an answer, not Lutin.
"""

import os
import sys
import time

_SEQUENCES = {
    "[A": "up", "[B": "down", "[C": "right", "[D": "left", "OA": "up", "OB": "down", "OC": "right", "OD": "left",
    "[H": "home", "[F": "end", "OH": "home", "OF": "end", "[1~": "home", "[4~": "end", "[7~": "home", "[8~": "end",
    "[3~": "delete", "[5~": "page_up", "[6~": "page_down", "[Z": "back_tab",
    "[1;5C": "word_right", "[1;5D": "word_left", "[1;3C": "word_right", "[1;3D": "word_left", "f": "word_right", "b": "word_left",
    "\r": "newline", "\n": "newline", "[13;2u": "newline", "[27;2;13~": "newline", "\x7f": "erase_word",
}  # fmt: skip
_CONTROL = {
    "\r": "enter", "\n": "newline", "\t": "tab", "\x7f": "backspace", "\x08": "backspace", "\x01": "home", "\x05": "end",
    "\x03": "ctrl_c", "\x04": "ctrl_d", "\x15": "erase_before", "\x0b": "erase_after", "\x17": "erase_word", "\x0c": "redraw",
    "\x10": "up", "\x0e": "down", "\x02": "left", "\x06": "right",
}  # fmt: skip
_WINDOWS = {
    0x26: "up", 0x28: "down", 0x25: "left", 0x27: "right", 0x24: "home", 0x23: "end", 0x2E: "delete", 0x21: "page_up", 0x22: "page_down",
}  # fmt: skip
_PASTE, _PASTED = "[200~", "\x1b[201~"
ESCAPE_S = 0.05  # what follows an Escape that is not a sequence: nothing, within that time


def is_terminal():
    """Is there a person at a keyboard and a screen, on both sides?"""
    try:
        return bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())
    except (ValueError, OSError):
        return False


class _Reader:
    """What both systems share: a key put back, and the text typed quickly gathered."""

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_error):
        self.stop()

    def start(self):
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def read(self, timeout=None):
        """The next key, or None when none came within `timeout` seconds (None: waits)."""
        raise NotImplementedError


class PosixKeys(_Reader):
    def __init__(self, handle=None):
        self.handle = sys.stdin.fileno() if handle is None else handle
        self.waiting, self.before = "", None

    def start(self):
        import codecs
        import termios
        import tty

        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.before = termios.tcgetattr(self.handle)
        tty.setraw(self.handle, termios.TCSADRAIN)
        after = termios.tcgetattr(self.handle)
        after[1] = self.before[1]  # the output keeps turning « end of line » into « return, next line »
        termios.tcsetattr(self.handle, termios.TCSADRAIN, after)
        sys.stdout.write("\x1b[?2004h")  # a paste is announced: its lines are not so many messages
        sys.stdout.flush()

    def stop(self):
        import termios

        if self.before is not None:
            termios.tcsetattr(self.handle, termios.TCSADRAIN, self.before)
            self.before = None
            sys.stdout.write("\x1b[?2004l\x1b[?25h")
            sys.stdout.flush()

    def _more(self, timeout):
        import select

        if not select.select([self.handle], [], [], timeout)[0]:
            return False
        data = os.read(self.handle, 4096)
        if not data:
            raise EOFError
        self.waiting += self.decoder.decode(data)
        return True

    def read(self, timeout=None):
        if not self.waiting and not self._more(timeout):
            return None
        if not self.waiting:  # half a character came: the rest follows
            return None
        first = self.waiting[0]
        if first == "\x1b":
            return self._escape()
        if first in _CONTROL:
            self.waiting = self.waiting[1:]
            return ("key", _CONTROL[first])
        size = next((at for at, char in enumerate(self.waiting) if ord(char) < 32 or char == "\x7f"), len(self.waiting))
        text, self.waiting = self.waiting[: max(1, size)], self.waiting[max(1, size) :]
        return ("text", text) if ord(text[0]) >= 32 else ("key", "unknown")

    def _escape(self):
        while True:
            after = self.waiting[1:]
            if after.startswith(_PASTE):
                end = after.find(_PASTED)
                if end < 0:
                    self._more(1.0)
                    continue
                self.waiting = after[end + len(_PASTED) :]
                return ("paste", after[len(_PASTE) : end].replace("\r\n", "\n").replace("\r", "\n"))
            name = next((one for one in sorted(_SEQUENCES, key=len, reverse=True) if after.startswith(one)), None)
            if name:
                self.waiting = after[len(name) :]
                return ("key", _SEQUENCES[name])
            whole = (
                (len(after) > 1 and after[0] == "[" and after[-1].isalpha())
                or len(after) > 8
                or (after and after[0] not in "[O")
            )
            if whole or not self._more(ESCAPE_S):
                self.waiting = after if after and after[0] not in "[O" else ""
                return ("key", "escape" if not after or after[0] not in "[O" else "unknown")


class WindowsKeys(_Reader):
    """The events of the keyboard, read from the system: the C library gives « à » and the mark of an arrow as the same letter."""

    def __init__(self, source=None):
        self.source, self.before, self.next = source or _console_events, None, None

    def start(self):
        """Ctrl+C becomes a key like the others."""
        import ctypes

        kernel, handle = _kernel()
        mode = ctypes.c_uint32()
        if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            self.before = lambda: kernel.SetConsoleMode(handle, mode)
            kernel.SetConsoleMode(handle, mode.value & ~0x0001)

    def stop(self):
        if self.before:
            self.before()
            self.before = None

    def read(self, timeout=None):
        if self.next:
            key, self.next = self.next, None
            return key
        until = None if timeout is None else time.monotonic() + timeout
        while True:
            left = None if until is None else max(0, until - time.monotonic())
            event = self.source(left)
            if event is None:
                return None
            key = self._key(*event)
            if key is None:
                continue  # Shift or Ctrl alone
            return self._gathered(key[1]) if key[0] == "text" else key

    @staticmethod
    def _key(code, char, held):
        """One key pressed: its code, its character, and Alt, Ctrl or Shift held with it."""
        control, alt, shift = bool(held & 0x0C), bool(held & 0x03), bool(held & 0x10)
        if code in _WINDOWS and not char:
            return (
                "key",
                {"left": "word_left", "right": "word_right"}.get(_WINDOWS[code], "unknown")
                if control
                else _WINDOWS[code],
            )
        if code == 0x0D and (control or alt or shift):
            return ("key", "newline")
        if code == 0x09 and shift:
            return ("key", "back_tab")
        if char == "\x7f":  # Ctrl+Backspace here, Backspace alone on Linux
            return ("key", "erase_word")
        if char == "\x1b":
            return ("key", "escape")
        if char and ord(char) >= 32:
            return ("text", char)
        return ("key", _CONTROL.get(char, "unknown")) if char else None

    def _gathered(self, text):
        """Several characters at once are a paste (or were typed while the screen was busy): the ends of line inside it are text,
        they do not send the message; only one at the very end does."""
        while (event := self.source(0)) is not None:
            kind, value = self._key(*event) or ("", "")
            if kind == "text":
                text += value
            elif value in ("enter", "newline"):
                text += "\n"
            elif value == "tab":
                text += "\t"
            elif kind:
                self.next = (kind, value)
                break
        text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
        if len(text) == 1:
            return ("text", text)
        if self.next is None and text.find("\n") == len(text) - 1:
            self.next = ("key", "enter")
            text = text[:-1]
        return ("paste", text)


def _kernel():
    """The system's functions and the keyboard of this console."""
    import ctypes

    kernel = ctypes.WinDLL("kernel32")
    kernel.GetStdHandle.restype = ctypes.c_void_p
    return kernel, ctypes.c_void_p(kernel.GetStdHandle(-10))


def _console_events(timeout):
    """The next key pressed: (code, character, keys held), or None when none came within `timeout` seconds."""
    import ctypes

    class Event(ctypes.Structure):  # INPUT_RECORD, of which only the keyboard is read
        _fields_ = [
            ("kind", ctypes.c_ushort),
            ("down", ctypes.c_int),
            ("repeated", ctypes.c_ushort),
            ("code", ctypes.c_ushort),
            ("scan", ctypes.c_ushort),
            ("char", ctypes.c_wchar),
            ("held", ctypes.c_uint32),
        ]

    kernel, handle = _kernel()
    until = None if timeout is None else time.monotonic() + timeout
    while True:
        left = 1.0 if until is None else max(0.0, until - time.monotonic())
        if (
            kernel.WaitForSingleObject(handle, int(min(left, 1.0) * 1000)) != 0
        ):  # by steps: Python stays able to answer a signal
            if until is not None and time.monotonic() >= until:
                return None
            continue
        event, count = Event(), ctypes.c_uint32()
        if not kernel.ReadConsoleInputW(handle, ctypes.byref(event), 1, ctypes.byref(count)):
            raise EOFError
        char = "" if event.char == "\0" else event.char
        if event.kind == 1 and (
            event.down or (event.code == 0x12 and char)
        ):  # a letter made with Alt and figures comes at the end
            return event.code, char, event.held


def keyboard():
    return WindowsKeys() if os.name == "nt" else PosixKeys()
