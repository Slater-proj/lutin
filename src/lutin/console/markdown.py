"""The answers of a model, laid out in a terminal while they are written: titles, lists, quotations, code, tables, bold.

`Answer.feed` takes the text as it comes and gives the lines that are finished; `Answer.live` is the end that still changes.
What a model writes is only ever shown: its control characters are taken out (`screen.clean`), so it cannot move the cursor,
change the title of the window nor write a link that says one thing and opens another.
"""

import re

from .screen import clean, cut_spans, spans_width, width_of, wrap

_INLINE = re.compile(
    r"(?P<code>`+)(?P<in>.+?)(?:(?P=code)|$)"
    r"|(?P<link>\[(?P<label>[^\]\n]+)\]\((?P<to>[^)\s]+)\))"
    r"|(?P<strong>\*\*|(?<!\w)__|__(?!\w))|(?P<em>(?<!\w)[*](?=\S)|(?<=\S)[*](?!\w))"
)
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w+#.-]*)")
_LIST = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$")
_TITLE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_TABLE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_RULE = re.compile(r"^[\s|:-]+$")
KEPT_LIVE = 3  # the last rows of a paragraph can still change (a bold that opens): they stay in the zone redrawn


def inline(text, base=""):
    """The spans of a line: bold, code between back quotes, « label (address) » for a link. A mark not closed yet holds to the end."""
    spans, at, strong, italic = [], 0, False, False

    def add(piece, style=None):
        if piece:
            spans.append((piece, style or ("strong" if strong else "italic" if italic else base)))

    for found in _INLINE.finditer(text):
        add(text[at : found.start()])
        at = found.end()
        if found["code"]:
            add(found["in"], "code")
        elif found["link"]:
            add(found["label"])
            if found["to"] != found["label"]:
                add(f" ({found['to']})", "dim")
        elif found["strong"]:
            if strong or text[at : at + 1].strip():
                strong = not strong
            else:
                add(found["strong"])  # « 2 ** 3 »: not a mark
        else:
            italic = not italic
    add(text[at:])
    return spans


def line_rows(line, columns):
    """The rows of one line of Markdown outside a block of code."""
    title = _TITLE.match(line)
    if title:
        return wrap(inline(title[2], "title"), columns)
    if _RULE.match(line):
        return [[("─" * min(columns, 40), "dim")]]
    item = _LIST.match(line)
    if item:
        indent = " " * min(8, len(item[1]))
        mark = "•" if item[2] in "-*+" else item[2]
        text, box = item[3], re.match(r"\[([ xX])\]\s+", item[3])
        if box:
            mark, text = ("☐" if box[1] == " " else "☑"), text[box.end() :]
        first = [(f"{indent}{mark} ", "accent")]
        return wrap(inline(text), columns, first, [(" " * spans_width(first), "")])
    if line.lstrip().startswith(">"):
        bar = [("▎ ", "deep")]
        return wrap(inline(line.lstrip()[1:].strip(), "italic"), columns, bar, bar)
    return wrap(inline(line.strip()), columns)


def table_rows(lines, columns):
    """A table with its columns aligned; one too wide is cut on the right of its cells rather than broken."""
    cells = [
        [cell.strip().replace("**", "").replace("`", "") for cell in line.strip().strip("|").split("|")]
        for line in lines
        if not _TABLE_RULE.match(line)
    ]
    count = max(len(row) for row in cells)
    cells = [row + [""] * (count - len(row)) for row in cells]
    widths = [max(1, *(width_of(row[index]) for row in cells)) for index in range(count)]
    room = columns - 3 * (count - 1)
    while sum(widths) > room and max(widths) > 4:
        widths[widths.index(max(widths))] -= 1
    rows = []
    for number, row in enumerate(cells):
        line = []
        for index, text in enumerate(row):
            shown = cut_spans([(text, "strong" if number == 0 else "")], widths[index])
            line += [*shown, (" " * (widths[index] - spans_width(shown)), "")]
            if index < count - 1:
                line.append((" │ ", "dim"))
        rows.append(line)
        if number == 0:
            rows.append([("─┼─".join("─" * width for width in widths), "dim")])
    return rows


class Answer:
    """A text that arrives in pieces, given back as rows ready to print."""

    def __init__(self, columns):
        self.columns = columns
        self.rest = ""  # the line being written
        self.given = 0  # its rows already printed
        self.fence = ""  # inside a block of code: the mark that ends it
        self.table = []
        self.blank = True  # the last row was empty: two in a row are one

    def feed(self, text):
        """The rows finished by this piece of text."""
        rows = []
        self.rest += clean(text)
        while "\n" in self.rest:
            line, self.rest = self.rest.split("\n", 1)
            rows += self._line(line)
        if self.rest and not self.fence and not self.table and not _TABLE.match(self.rest + "|"):
            drawn = line_rows(self.rest, self.columns)
            sure = drawn[self.given : max(self.given, len(drawn) - KEPT_LIVE)]
            self.given += len(sure)
            rows += sure
            self.blank = self.blank and not sure
        return rows

    def live(self):
        """The rows that may still change."""
        if self.table:
            return table_rows([*self.table, self.rest] if self.rest.strip() else self.table, self.columns)
        if not self.rest:
            return []
        if self.fence:
            return self._code(self.rest)
        return line_rows(self.rest, self.columns)[self.given :]

    def end(self):
        """What is left when the answer is over."""
        rows = self._line(self.rest) if self.rest else []
        self.rest = ""
        rows += self._close_table()
        if self.fence:
            self.fence = ""
            rows.append([("╰─", "dim")])
        return rows

    def _code(self, line):
        size = self.columns - 2
        pieces = [line[at : at + size] for at in range(0, len(line), size)] or [""]
        return [[("│ ", "dim"), (piece, "code")] for piece in pieces]

    def _close_table(self):
        rows = table_rows(self.table, self.columns) if self.table else []
        self.table = []
        return rows

    def _line(self, line):
        given, self.given = self.given, 0
        fence = _FENCE.match(line)
        if self.fence:
            if fence and fence[1].startswith(self.fence) and not fence[2]:
                self.fence = ""
                return [[("╰─", "dim")]]
            return self._code(line)
        if fence:
            self.fence, self.blank = fence[1], False
            return [*self._close_table(), [("╭─ " + fence[2], "dim")]]
        if _TABLE.match(line) and (self.table or not given):
            self.table.append(line)
            self.blank = False
            return []
        rows = self._close_table()
        if not line.strip():
            if self.blank and not rows:
                return []
            self.blank = True
            return [*rows, []]
        self.blank = False
        return [*rows, *line_rows(line, self.columns)[given:]]
