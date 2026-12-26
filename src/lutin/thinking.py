"""Separate the reflection of a model from its answer.

A "thinking" model writes its reflection before its answer. Ollama and some servers return it apart (`thinking`
field); others (llama.cpp without the setting, LM Studio, ExLlamaV3, a model whose template is not recognised...)
leave it IN the text, between `<think>` and `</think>` (Mistral: `[THINK]` and `[/THINK]`). Without processing, the page showed one huge message that
starts with the tag. This module reads the stream as it comes (a tag cut between two chunks is recognised) and returns
the reflection apart: the page shows it, as for the others, in a collapsible block above the answer.

Only a tag placed AT THE START of the answer opens a reflection: a model that writes "<think>" in the middle of a text
(an article on the subject, code) is left alone."""

import re

TAGS = (
    ("<think>", "</think>"),
    ("<thinking>", "</thinking>"),
    ("<reasoning>", "</reasoning>"),
    ("[think]", "[/think]"),
)
RE_BLOCK = re.compile(r"^\s*(?:<(think|thinking|reasoning)>(.*?)</\1>|\[think\](.*?)\[/think\])\s*", re.S | re.I)


def split(text):
    """(reflection, answer) of a whole text.

    The reflection is the tagged block at the start, if there is one (otherwise '' and the text as it is). Used for
    the conversations already stored."""
    match = RE_BLOCK.match(str(text or ""))
    if not match:
        return "", str(text or "")
    return (match.group(2) or match.group(3) or "").strip(), str(text)[match.end() :]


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

    def alimenter(self, morceau):
        """Add a chunk and return the (kind, text) pieces that can be released now."""
        self.tampon += str(morceau or "")
        output = []
        while self.tampon:
            if self.ferme:
                index = self.tampon.lower().find(self.ferme)
                if index >= 0:
                    if index:
                        output.append(("pensee", self.tampon[:index]))
                    self.tampon = self.tampon[index + len(self.ferme) :]
                    self.ferme, self.apres = None, True
                    continue
                keep = self._debut_de(self.ferme)
                to_send = self.tampon[: len(self.tampon) - keep]
                if to_send:
                    output.append(("pensee", to_send))
                self.tampon = self.tampon[len(self.tampon) - keep :]
                break
            if self.debut:
                stripped = self.tampon.lstrip()
                if not stripped:
                    # Only spaces so far: wait to know.
                    break
                lowered = stripped.lower()
                opened = next(((opening, closing) for opening, closing in TAGS if lowered.startswith(opening)), None)
                if opened:
                    self.tampon, self.ferme, self.debut = stripped[len(opened[0]) :], opened[1], False
                    continue
                if any(opening.startswith(lowered) for opening, _ in TAGS):
                    # "<thi": maybe the start of a tag, wait for the rest.
                    break
                self.debut = False
            text = self.tampon.lstrip("\r\n") if self.apres else self.tampon
            self.tampon = ""
            if text:
                self.apres = False
                output.append(("texte", text))
        return output

    def _debut_de(self, balise):
        """How many characters at the end of the buffer could be the start of this tag (to keep for the next chunk)."""
        lowered = self.tampon.lower()
        for size in range(min(len(balise) - 1, len(lowered)), 0, -1):
            if balise.startswith(lowered[-size:]):
                return size
        return 0

    def fin(self):
        """Flush what was held back, as a reflection if the tag was never closed."""
        rest, self.tampon = self.tampon, ""
        if not rest:
            return []
        return [("pensee" if self.ferme else "texte", rest)]
