"""A terminal that only exists in memory, for the tests of the console: it obeys the few codes `lutin.console.screen` sends and keeps
what a person would see, with the scrolled lines. `Keys` plays the keyboard."""

import re

_CODE = re.compile(r"\x1b\[(\??)([\d;]*)([A-Za-z])")


class Terminal:
    def __init__(self, columns=100, lines=40):
        self.columns, self.lines = columns, lines
        self.rows, self.row, self.column, self.style, self.shown = [[]], 0, 0, "", True
        self.raw = []

    def size(self):
        return self.columns, self.lines

    def write(self, text):
        self.raw.append(text)
        at = 0
        while at < len(text):
            code = _CODE.match(text, at)
            if code:
                self._code(*code.groups())
                at = code.end()
                continue
            char, at = text[at], at + 1
            if char == "\r":
                self.column = 0
            elif char == "\n":
                self.row, self.column = self.row + 1, 0
                while len(self.rows) <= self.row:
                    self.rows.append([])
            elif char == "\x1b":
                raise AssertionError("an escape code that the console must not send: " + repr(text[at - 1 : at + 20]))
            else:
                self._put(char)

    def _put(self, char):
        from lutin.console.screen import char_width

        assert self.column + char_width(char) <= self.columns, "written past the edge: " + self.text(self.row)
        row = self.rows[self.row]
        while len(row) < self.column:
            row.append((" ", ""))
        cells = [(char, self.style)] + [("", self.style)] * (char_width(char) - 1)
        row[self.column : self.column + len(cells)] = cells
        self.column += len(cells)

    def _code(self, private, numbers, letter):
        count = int(numbers) if numbers.isdigit() else 1
        if letter == "m":
            self.style = "" if numbers in ("", "0") else numbers
        elif letter == "A":
            # what scrolled out of the window can no longer be reached: a console that tried would write over the past
            assert count <= min(self.row, self.lines - 1), "the cursor goes up beyond the window"
            self.row -= count
        elif letter == "C":
            self.column += count
        elif letter == "J" and numbers in ("", "0"):
            self.rows[self.row] = self.rows[self.row][: self.column]
            del self.rows[self.row + 1 :]
        elif private and letter in "hl" and numbers == "25":
            self.shown = letter == "h"
        elif not private and letter in "JH" and letter == "J":
            self.rows, self.row, self.column = [[]], 0, 0

    def text(self, row=None):
        """What is written: one row, or everything."""
        if row is not None:
            return "".join(char for char, _style in self.rows[row]).rstrip()
        return "\n".join(self.text(number) for number in range(len(self.rows)))


class Keys:
    """The keys given in advance. A function in the list is called when its turn comes (to look at the screen, to change the server)."""

    def __init__(self, *keys):
        self.keys = [
            key for one in keys for key in ([one] if callable(one) or isinstance(one, tuple) else self._typed(one))
        ]

    @staticmethod
    def _typed(text):
        """« hello<enter> »: the letters, then the named key."""
        return [
            ("key", part[1:-1]) if re.fullmatch(r"<\w+>", part) else ("text", part)
            for part in re.split(r"(<\w+>)", text)
            if part
        ]

    def read(self, timeout=None):
        if timeout == 0:
            return None  # an answer being written is not interrupted, unless a test says so
        while self.keys and callable(self.keys[0]):
            self.keys.pop(0)()
        if not self.keys:
            raise AssertionError("the console waits for a key that the test did not foresee")
        return self.keys.pop(0)
