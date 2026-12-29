"""Separate the reflection of a model from its answer.

A "thinking" model writes its reflection before its answer. Ollama and some servers return it apart (`thinking`
field); others (llama.cpp without the setting, LM Studio, ExLlamaV3, a model whose template is not recognised...)
leave it IN the text, between `<think>` and `</think>` (Mistral: `[THINK]` and `[/THINK]`). Without processing, the page showed one huge message that
starts with the tag. This module reads the stream as it comes (a tag cut between two chunks is recognised) and returns
the reflection apart: the page shows it, as for the others, in a collapsible block above the answer.

A model may think several times in a row, and a server separates the first time only (llama.cpp with Mistral): every
block that comes before the first word of the answer is a reflection. After that word, a model that writes "<think>" in
the middle of a text (an article on the subject, code) is left alone; only Mistral's own mark, in capitals and outside
of a piece of code, still opens a reflection: nobody writes it by chance."""

TAGS = (
    ("<think>", "</think>"),
    ("<thinking>", "</thinking>"),
    ("<reasoning>", "</reasoning>"),
    ("[think]", "[/think]"),
)
# Mistral's marks are single tokens of its vocabulary: always written so.
LATE_OPEN, LATE_CLOSE = "[THINK]", "[/THINK]"


def split(text):
    """(reflection, answer) of a whole text ('' and the text as it is when there is no reflection). Used for the
    conversations already stored."""
    splitter = Splitter()
    pieces = [*splitter.alimenter(str(text or "")), *splitter.fin()]
    thoughts = [piece.strip() for kind, piece in pieces if kind == "pensee" and piece.strip()]
    return "\n\n".join(dict.fromkeys(thoughts)), "".join(piece for kind, piece in pieces if kind == "texte")


def cleaned(message):
    """A stored answer without the reflection an earlier version left in its text: moved to `reflexion`. The same message
    when there is none."""
    content = message.get("content")
    if message.get("role") != "assistant" or not isinstance(content, str) or "think" not in content.lower():
        return message
    thought, answer = split(content)
    if not thought:
        return message
    earlier = str(message.get("reflexion") or "")
    return dict(message, content=answer, reflexion=(earlier + "\n\n" + thought).strip())


class Splitter:
    """Feed it the chunks of the text of an answer, in order; each time it returns a list of (kind, text) where kind
    is "pensee" (reflection) or "texte" (answer). `fin()` flushes what was held back."""

    def __init__(self):
        self.tampon = ""
        # The closing tag expected while inside the reflection.
        self.ferme = None
        # Nothing visible has been written yet: an opening tag is possible.
        self.debut = True
        # The reflection has just ended: the line breaks that separate the answer are removed.
        self.apres = False
        # What was written of the answer, to know whether a late mark is inside a piece of code.
        self.ecrit = ""

    def alimenter(self, morceau):
        """Add a chunk and return the (kind, text) pieces that can be released now."""
        self.tampon += str(morceau or "")
        output = []
        while self.tampon:
            step = self._reflection if self.ferme else self._start if self.debut else self._answer
            if not step(output):
                break
        return output

    def _reflection(self, output):
        """Inside a reflection. False: wait for the next chunk."""
        lowered = self.tampon.lower()
        opening = next(one for one, closing in TAGS if closing == self.ferme)
        # Opened again without having been closed: one more reflection, the mark is not part of it.
        found = [(lowered.find(tag), tag) for tag in (self.ferme, opening) if tag in lowered]
        if found:
            index, tag = min(found)
            if index:
                output.append(("pensee", self.tampon[:index]))
            self.tampon = self.tampon[index + len(tag) :]
            if tag == self.ferme:
                self.ferme, self.debut, self.apres = None, not self.ecrit, True
            else:
                output.append(("pensee", "\n\n"))
            return True
        keep = max(_start_of(lowered, self.ferme), _start_of(lowered, opening))
        if len(self.tampon) > keep:
            output.append(("pensee", self.tampon[: len(self.tampon) - keep]))
        self.tampon = self.tampon[len(self.tampon) - keep :]
        return False

    def _start(self, output):
        """Before the first word of the answer."""
        stripped = self.tampon.lstrip()
        if not stripped:
            # Only spaces so far: wait to know.
            return False
        lowered = stripped.lower()
        for opening, closing in TAGS:
            if lowered.startswith(opening):
                self.tampon, self.ferme = stripped[len(opening) :], closing
                if self.apres:
                    output.append(("pensee", "\n\n"))
                return True
            if lowered.startswith(closing) and (self.apres or opening == "[think]"):
                self.tampon = stripped[len(closing) :]  # closes what the server had already set apart
                return True
        if any(tag.startswith(lowered) for pair in TAGS for tag in pair):
            # "<thi": maybe the start of a tag, wait for the rest.
            return False
        self.debut = False
        return True

    def _answer(self, output):
        """In the answer: only Mistral's own marks are looked for."""
        marks = [(self.tampon.find(mark), mark) for mark in (LATE_OPEN, LATE_CLOSE) if mark in self.tampon]
        index, mark = min(marks, default=(-1, ""))
        if index < 0:
            keep = max(_start_of(self.tampon, LATE_OPEN), _start_of(self.tampon, LATE_CLOSE))
            self._write(output, self.tampon[: len(self.tampon) - keep])
            self.tampon = self.tampon[len(self.tampon) - keep :]
            return False
        self._write(output, self.tampon[:index])
        self.tampon = self.tampon[index + len(mark) :]
        if self._in_code():
            self._write(output, mark)
        elif mark == LATE_OPEN:
            self.ferme = "[/think]"
        return True

    def _in_code(self):
        line = self.ecrit[self.ecrit.rfind("\n") + 1 :]
        return self.ecrit.count("```") % 2 == 1 or line.count("`") % 2 == 1

    def _write(self, output, text):
        if self.apres:
            text = text.lstrip("\r\n")
        if text:
            self.apres = False
            self.ecrit += text
            output.append(("texte", text))

    def fin(self):
        """Flush what was held back, as a reflection if the tag was never closed."""
        rest, self.tampon = self.tampon, ""
        if not rest:
            return []
        return [("pensee" if self.ferme else "texte", rest)]


def _start_of(text, tag):
    """How many characters at the end of `text` could be the start of this tag (to keep for the next chunk)."""
    for size in range(min(len(tag) - 1, len(text)), 0, -1):
        if tag.startswith(text[-size:]):
            return size
    return 0
