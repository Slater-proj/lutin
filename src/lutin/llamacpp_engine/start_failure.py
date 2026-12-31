"""Why llama-server stopped while it was loading a model, in plain words, and what the person can do about it.

The last lines of its log only say « failed to load model ». The cause is written before them, by the part that met it
(the reader of the file, the card, the memory): `read` looks for it in the whole log.
"""

import re
from dataclasses import dataclass

from .. import engines
from ..i18n import t as _t
from .common import EngineError, library_help

ARCHITECTURE = "architecture"
INCOMPLETE = "incomplete"
UNREADABLE = "unreadable"
MISMATCH = "mismatch"
MEMORY = "memory"
OPTION = "option"
PORT = "port"
UNKNOWN = "unknown"

# The first that matches names the cause: a file that is cut also makes the memory calls fail after it. The texts are the
# ones of llama.cpp (src/llama-model-loader.*, llama-mmap.cpp, llama-model.cpp, ggml*, common/arg.cpp), b1720 to b13714.
_CAUSES = (
    (ARCHITECTURE, r"(?:unknown|unsupported) model architecture: '(?P<what>[^']*)'"),
    (
        INCOMPLETE,
        r"not within the file bounds|unexpectedly reached end of file|failed to load GGUF split|incomplete model:"
        r"|corrupted model:|invalid split count|has invalid data",
    ),
    (UNREADABLE, r"failed to open [^\n]*\.gguf|invalid magic|\bread error:"),
    (
        MEMORY,
        r"unable to allocate \S+ buffer|failed to allocate (?:\S+ )?(?:compute )?(?:buffers?|graph)|insufficient memory"
        r"|out of memory|OutOfDeviceMemory|OutOfHostMemory|memory allocation of size|bad_alloc|bad allocation"
        r"|MapViewOfFile failed|CreateFileMapping\w* failed|mmap failed|failed to allocate a \d+-byte staging buffer",
    ),
    (OPTION, r"invalid argument:|unknown argument|error while handling argument|invalid value\b"),
    (PORT, r"couldn't bind|failed to bind|address already in use"),
    (
        MISMATCH,
        r"missing tensor|wrong number of tensors|has wrong shape|key not found in model|unknown pre-tokenizer"
        r"|unknown tokenizer",
    ),
)
_CAUSES = tuple((code, re.compile(pattern, re.IGNORECASE)) for code, pattern in _CAUSES)

# For the others: the line that says the most.
_SAID = re.compile(r"error loading model:[^\n]*|^[^\n]*(?:\bE |\berror\b)[^\n]*$", re.IGNORECASE | re.MULTILINE)

# Starting again in another way changes nothing to these.
FINAL = (ARCHITECTURE, INCOMPLETE, UNREADABLE, MISMATCH)

# What the page offers beside the message, the most useful first (`frontend/src/lib/engine_failure.ts`).
UPDATE, INSTALLED, LIGHTER, HEALTH = "update_engine", "installed_models", "lighter_model", "free_memory"


@dataclass(frozen=True)
class Failure:
    code: str
    line: str = ""  # the line of the log that says it
    what: str = ""  # the architecture this version does not know


class StartError(EngineError, engines.StartFailed):
    """The engine could not start this model. `reason`: one of the codes above; `actions`: what the page offers."""

    def __init__(self, message, reason=UNKNOWN, actions=()):
        super().__init__(message)
        self.reason, self.actions = reason, tuple(actions)


def read(log):
    """The `Failure` this log of llama-server tells."""
    log = str(log or "")
    for code, pattern in _CAUSES:
        found = pattern.search(log)
        if found:
            start = log.rfind("\n", 0, found.start()) + 1
            end = log.find("\n", found.end())
            line = log[start : end if end >= 0 else len(log)].strip()
            return Failure(code, line[:300], (found.groupdict().get("what") or "")[:60])
    said = _SAID.search(log)
    return Failure(UNKNOWN, said.group(0).strip()[:300] if said else "")


def error(failure, model, tail="", short_commit=False):
    """The `StartError` to raise for this failure. `tail`: the end of the log, shown when the cause is not known.
    `short_commit`: Windows can promise little more memory (its page file cannot grow)."""
    if failure.code == ARCHITECTURE:
        text = _t(
            "« {} » est trop récent pour la version de llama.cpp installée (elle ne connaît pas « {} »). Mets llama.cpp à jour, puis réessaie."
        ).format(model, failure.what or "?")
        return StartError(text, failure.code, (UPDATE,))
    if failure.code == INCOMPLETE:
        text = _t(
            "Le fichier de « {} » est incomplet ou abîmé : supprime ce modèle puis télécharge-le de nouveau."
        ).format(model)
        return StartError(text, failure.code, (INSTALLED,))
    if failure.code == UNREADABLE:
        text = _t(
            "Le fichier de « {} » ne peut pas être lu : vérifie que son disque est bien branché, puis réessaie."
        ).format(model)
        return StartError(text, failure.code, (INSTALLED,))
    if failure.code == MISMATCH:
        text = _t(
            "Cette version de llama.cpp ne sait pas lire le fichier de « {} ». Mets llama.cpp à jour ; si cela ne suffit pas, choisis une autre version de ce modèle."
        ).format(model)
        return StartError(text, failure.code, (UPDATE, INSTALLED))
    if failure.code == MEMORY:
        text = _t(
            "Il n'y a pas assez de mémoire libre pour démarrer « {} », même en laissant le plus possible sur le disque."
        )
        text = text.format(model) + " "
        if short_commit:
            text += _t(
                "Windows ne peut plus réserver de mémoire : son fichier d'échange ne peut pas grandir, souvent parce que le disque système est presque plein. Libère de la place sur ce disque, ou ferme des programmes."
            )
        else:
            text += _t("Ferme des programmes, ou choisis une version plus légère de ce modèle.")
        return StartError(text, failure.code, (HEALTH, LIGHTER))
    if failure.code == PORT:
        text = _t(
            "Un autre programme occupe déjà le port de llama.cpp : ferme-le, ou change le port dans Modèles › Moteurs."
        )
        return StartError(text, failure.code, (UPDATE,))
    text = _t("llama.cpp n'a pas réussi à démarrer « {} » : {}").format(model, failure.line or tail)
    return StartError(text + library_help(tail), failure.code, (UPDATE, INSTALLED))
