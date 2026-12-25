"""What the person does with the keyboard: the message box with its menu of commands, and the lists chosen with the arrows."""

from ..i18n import t
from .screen import char_width, clean, cut, cut_spans, spans_width, width_of

MENU = 7  # commands shown at once under the box
LIST = 10  # lines of a list shown at once


class Buffer:
    """The text being written and the place of the cursor. No drawing here."""

    def __init__(self, text=""):
        self.text, self.at = text, len(text)

    def insert(self, text):
        text = clean(text)
        self.text = self.text[: self.at] + text + self.text[self.at :]
        self.at += len(text)

    def _erase(self, start, end):
        self.text = self.text[:start] + self.text[end:]
        self.at = start

    def _line_start(self):
        return self.text.rfind("\n", 0, self.at) + 1

    def _line_end(self):
        end = self.text.find("\n", self.at)
        return len(self.text) if end < 0 else end

    def _word_start(self):
        at = self.at
        while at and self.text[at - 1].isspace():
            at -= 1
        while at and not self.text[at - 1].isspace():
            at -= 1
        return at

    def _word_end(self):
        at = self.at
        while at < len(self.text) and self.text[at].isspace():
            at += 1
        while at < len(self.text) and not self.text[at].isspace():
            at += 1
        return at

    def press(self, key):
        """Applies a key of edition. False when it is not one, or when it changes nothing (an arrow at the edge)."""
        before = (self.text, self.at)
        if key == "backspace":
            self._erase(max(0, self.at - 1), self.at)
        elif key == "delete":
            self._erase(self.at, min(len(self.text), self.at + 1))
        elif key == "erase_word":
            self._erase(self._word_start(), self.at)
        elif key == "erase_before":
            self._erase(self._line_start(), self.at)
        elif key == "erase_after":
            self._erase(self.at, self._line_end())
        elif key == "newline":
            self.insert("\n")
        elif key == "left":
            self.at = max(0, self.at - 1)
        elif key == "right":
            self.at = min(len(self.text), self.at + 1)
        elif key == "word_left":
            self.at = self._word_start()
        elif key == "word_right":
            self.at = self._word_end()
        elif key == "home":
            self.at = self._line_start()
        elif key == "end":
            self.at = self._line_end()
        elif key in ("up", "down"):
            self._to_line(key == "up")
        return (self.text, self.at) != before

    def _to_line(self, up):
        start, end = self._line_start(), self._line_end()
        column = self.at - start
        if up and start:
            other = self.text.rfind("\n", 0, start - 1) + 1
            self.at = min(other + column, start - 1)
        elif not up and end < len(self.text):
            after = self.text.find("\n", end + 1)
            self.at = min(end + 1 + column, len(self.text) if after < 0 else after)

    def rows(self, columns):
        """The text cut to the width, and the (line, column) of the cursor in it."""
        rows, row, used, cursor = [], "", 0, None
        for index, char in enumerate(self.text):
            if char != "\n" and used + char_width(char) > columns:
                rows.append(row)
                row, used = "", 0
            if index == self.at:
                cursor = (len(rows), used)
            if char == "\n":
                rows.append(row)
                row, used = "", 0
                continue
            row, used = row + char, used + char_width(char)
        if cursor is None:
            if used >= columns:
                rows.append(row)
                row, used = "", 0
            cursor = (len(rows), used)
        return [*rows, row], cursor


def matching(commands, text):
    """The commands a beginning of line means: the one that has this name, those that start with it, those whose help holds it."""
    if not text.startswith("/") or " " in text or "\n" in text:
        return []
    word = text[1:].casefold()
    first = [one for one in commands if any(name.startswith(word) for name in (one.name, *one.others))]
    first.sort(key=lambda one: word not in (one.name, *one.others))  # « /mode » is not « /modele »
    return first + [one for one in commands if one not in first and len(word) > 1 and word in one.help.casefold()]


class Editor:
    """The message box. `ask` gives the text sent, or None when the person leaves."""

    def __init__(self, screen, live, keys, commands=(), footer=list):
        self.screen, self.live, self.keys = screen, live, keys
        self.commands, self.footer = commands, footer
        self.history = []

    def ask(self, start="", placeholder=""):
        buffer, place, kept, chosen, leaving = Buffer(start), len(self.history), "", 0, False
        while True:
            menu = matching(self.commands, buffer.text)
            chosen = min(chosen, max(0, len(menu) - 1))
            self._draw(buffer, placeholder, menu, chosen, leaving)
            key = self.keys.read(0.5)  # half a second: the line under the box may have changed (a download)
            if key is None:
                continue
            kind, value = key
            if kind != "key":
                buffer.insert(value)
                chosen, leaving = 0, False
                continue
            if value == "ctrl_c":
                if buffer.text:
                    buffer, chosen = Buffer(), 0
                elif leaving:
                    return self._leave(None)
                else:
                    leaving = True
                continue
            leaving = False
            if value == "ctrl_d" and not buffer.text:
                return self._leave(None)
            if value == "enter":
                if menu and buffer.text[1:] not in (menu[chosen].name, *menu[chosen].others):
                    buffer = Buffer("/" + menu[chosen].name + (" " if menu[chosen].takes else ""))
                    if menu[chosen].takes:
                        continue
                if buffer.text.endswith("\\"):  # the way every terminal has to write on several lines
                    buffer.press("end")
                    buffer.press("backspace")
                    buffer.insert("\n")
                    continue
                if not buffer.text.strip():
                    continue
                text = buffer.text.strip()
                if not text.startswith("/") and self.history[-1:] != [
                    text
                ]:  # the arrows go back over what was said, not over the menu
                    self.history.append(text)
                return self._leave(text)
            if value == "tab" and menu:
                buffer = Buffer("/" + menu[chosen].name + (" " if menu[chosen].takes else ""))
            elif value == "escape":
                buffer = Buffer()
            elif menu and value in ("up", "down"):
                chosen = (chosen + (1 if value == "down" else -1)) % len(menu)
            elif value == "redraw":
                self.live.screen.out("\x1b[2J\x1b[H")
                self.live.above, self.live.last = 0, None
            elif not buffer.press(value) and value in ("up", "down"):
                if place == len(self.history):
                    kept = buffer.text
                place = min(len(self.history), max(0, place + (1 if value == "down" else -1)))
                buffer = Buffer(kept if place == len(self.history) else self.history[place])

    def _leave(self, text):
        """The box goes, what was sent stays written in the conversation."""
        self.live.clear()
        if text and not text.startswith("/"):
            columns = self.screen.columns() - 2
            rows = Buffer(text).rows(columns)[0]
            self.screen.say(
                *([(("› " if number == 0 else "  "), "title"), (row, "strong")] for number, row in enumerate(rows))
            )
        return text

    def _draw(self, buffer, placeholder, menu, chosen, leaving):
        columns = self.screen.columns()
        rows, (line, column) = buffer.rows(columns - 6)
        most = max(3, self.screen.size()[1] - MENU - 6)
        first = max(0, min(line - most + 1, len(rows) - most))
        rows, line = rows[first : first + most], line - first
        shown = [
            [("› " if number == 0 and not first else "  ", "accent"), (row, "")] for number, row in enumerate(rows)
        ]
        if not buffer.text and placeholder:
            shown = [[("› ", "accent"), (cut(placeholder, columns - 6), "dim")]]
        lines = self.screen.box(shown, "accent" if buffer.text else "deep", columns)
        if menu:
            top = max(0, min(chosen - MENU + 1, len(menu) - MENU))
            for number, command in enumerate(menu[top : top + MENU], top):
                name = "/" + command.name + (" " + command.takes if command.takes else "")
                here = number == chosen
                spans = [
                    ("  ❯ " if here else "    ", "chosen"),
                    (name.ljust(24), "chosen" if here else ""),
                    (command.help, "" if here else "dim"),
                ]
                lines.append(cut_spans(spans, columns))
        elif leaving:
            lines.append([("  " + t("Encore Ctrl+C pour sortir."), "dim")])
        else:
            lines.append(cut_spans([("  ", ""), *self.footer()], columns))
        self.live.update(lines, (line + 1, column + 4))


def choose(screen, live, keys, title, options, start=0, several=False, search=False, note=""):
    """A list chosen with the arrows. `options`: (label, hint). Gives the index, the indexes with `several`, None for Escape.

    A figure chooses at once in a short list; with `search`, what is typed keeps the lines that hold it."""
    at, ticked, words = start, set(), ""
    columns = screen.columns()
    while True:
        kept = [
            index
            for index, (label, hint) in enumerate(options)
            if all(word in (label + " " + hint).casefold() for word in words.casefold().split())
        ]
        at = min(at, max(0, len(kept) - 1))
        size = max(3, min(LIST, screen.size()[1] - 6))
        top = max(0, min(at - size + 1, len(kept) - size))
        lines = [cut_spans([(title, "strong"), *([("  " + words + "▏", "accent")] if words else [])], columns)]
        widest = max((width_of(options[index][0]) for index in kept), default=0)
        for number, index in enumerate(kept[top : top + size], top):
            label, hint = options[index]
            here = number == at
            mark = ("◉ " if index in ticked else "○ ") if several else ("" if search else f"{number + 1}. ")
            space = " " * (min(widest, columns // 2) - width_of(label) + 2)
            lines.append(
                cut_spans(
                    [
                        ("❯ " if here else "  ", "chosen"),
                        (mark + label, "chosen" if here else ""),
                        (space + hint, "dim"),
                    ],
                    columns,
                )
            )
        if not kept:
            lines.append([("  " + t("Rien ne correspond."), "dim")])
        help_line = note or (
            t("Espace coche, Entrée valide, Échap annule")
            if several
            else t("↑ ↓ choisir, écris pour chercher, Entrée valide, Échap annule")
            if search
            else t("↑ ↓ choisir, Entrée valide, Échap annule")
        )
        more = f" · {at + 1}/{len(kept)}" if len(kept) > size else ""
        lines.append(cut_spans([("  " + help_line + more, "dim")], columns))
        live.update(lines)
        key = keys.read(None)
        if key is None:
            continue
        kind, value = key
        if kind != "key":
            if several and value == " " and kept:
                ticked ^= {kept[at]}
            elif search:
                words, at = words + clean(value).replace("\n", " "), 0
            elif value.isdigit() and 0 < int(value) <= len(kept):
                at = int(value) - 1
                if several:
                    ticked ^= {kept[at]}
                else:
                    live.clear()
                    return kept[at]
        elif value in ("up", "back_tab"):
            at = (at - 1) % max(1, len(kept))
        elif value in ("down", "tab"):
            at = (at + 1) % max(1, len(kept))
        elif value in ("page_up", "home"):
            at = 0 if value == "home" else max(0, at - size)
        elif value in ("page_down", "end"):
            at = len(kept) - 1 if value == "end" else min(len(kept) - 1, at + size)
        elif value == "backspace":
            words = words[:-1]
        elif value == "enter" and (kept or several):
            live.clear()
            return sorted(ticked) if several else kept[at]
        elif value in ("escape", "ctrl_c", "ctrl_d"):
            live.clear()
            return None


__all__ = ["Buffer", "Editor", "choose", "matching", "spans_width"]
