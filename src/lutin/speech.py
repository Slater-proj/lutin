"""Speech written down on this machine: a dictation, a recording attached to a message.

Who can hear, tried in this order: the model that answers the conversation, the VoiceStudio add-on when it is set up and
running, then any other installed model that hears. A recording is a voice: it is never sent to another machine nor to the
Internet, whatever a project allows (`gate.transcribe` refuses, and so does the gate for a chat that carries one), it is not
written on the disk by this module, and nothing of it goes in a log.

A model « hears » when its engine says so (`engines.Engine.hears`): never guessed from its name.
"""

import re
import urllib.error
from dataclasses import dataclass

from . import engines, gate, locality
from . import addons_voicestudio as voicestudio
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

KINDS = ("wav", "mp3", "flac")
DICTATION_MAX = 12 * 1024 * 1024  # six minutes of the 16 kHz mono WAV the page sends; it stops recording after five
TIMEOUT = 600
ATTEMPTS = 3  # ways tried for one recording
ASKED = 40  # installed models asked whether they hear
VOICESTUDIO = "VoiceStudio"
# What a speech model writes around the words: Qwen3-ASR names the language first.
RE_WRAPPED = re.compile(r"^\s*language\s+[^<\n]{0,40}<asr_text>|</?asr_text>|<\|[a-z_0-9]{1,30}\|>", re.I)
RE_THINKING = re.compile(r"<think>.*?</think>", re.S)


class NothingHears(ValueError):
    """No engine of this machine can write down a recording."""


class NeedsWav(ValueError):
    """What hears here reads WAV only: the page converts the recording and sends it again."""


@dataclass(frozen=True)
class Way:
    """What can write down a recording: `engine` and `model`, or VoiceStudio (no engine)."""

    model: str
    engine: object = None
    main: bool = False  # the model that answers the conversation

    @property
    def name(self):
        return self.model if self.engine is not None else VOICESTUDIO


def kind_of(data):
    """ "wav", "mp3" or "flac" from the first bytes, or None: never from the name of the file."""
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"fLaC":
        return "flac"
    if data[:3] == b"ID3" and len(data) > 10 and data[3] in (2, 3, 4):
        return "mp3"
    if len(data) > 4 and data[0] == 0xFF and data[1] & 0xE6 == 0xE2 and data[1] & 0x18 != 0x08:
        # a frame of layer III: a known version, a bit rate and a sample rate that exist
        return "mp3" if data[2] >> 4 not in (0, 15) and data[2] & 0x0C != 0x0C else None
    return None


def _engine_of(settings):
    from . import agent  # imports `attachments`, which imports this module

    return agent.current_engine(settings)


def not_a_recording():
    return ValueError(_t("Ce n'est pas un enregistrement lisible : WAV, MP3 ou FLAC."))


def here(engine):
    """Is this engine on this machine, with nothing in front of it that could take the request elsewhere?"""
    if getattr(type(engine), "routes", False) is True or getattr(engine, "online", False) is True:
        return False
    return gate.place_of(engine) == locality.THIS_MACHINE


def _hears(engine, model):
    try:
        return bool(model) and engine.hears(model) is True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def heard_by(settings):
    """May a recording go as it is to the model that answers with these settings? Only on this machine, for a model that
    hears, on an engine that takes sound in a conversation."""
    engine = _engine_of(settings)
    return here(engine) and getattr(engine, "audio_in_chat", False) is True and _hears(engine, settings.get("modele"))


def ways(settings):
    """The `Way`s of this machine, the best first; each one is looked for only when the one before did not do."""
    main = _engine_of(settings)
    main = main.local if getattr(type(main), "routes", False) is True else main
    model = str(settings.get("modele") or "")
    if here(main) and _hears(main, model):
        yield Way(model, main, True)
    if voicestudio.ready():
        yield Way("")
    for engine in [main, *(entry for entry in engines.entries() if entry is not main)]:
        if not here(engine):
            continue
        try:
            state = engine.models()
        except (urllib.error.URLError, OSError, ValueError):
            continue
        if not state.get("actif"):
            continue
        sizes = state.get("tailles") or {}
        # the smallest first: it is loaded the fastest
        names = sorted(state.get("installes") or [], key=lambda name: (not sizes.get(name), sizes.get(name) or 0))
        for name in names[:ASKED]:
            if (engine is not main or name != model) and _hears(engine, name):
                yield Way(name, engine)


def way(settings):
    """The first `Way`, or None."""
    return next(ways(settings), None)


def cleaned(text):
    """The words alone, without the marks some models put around them."""
    return RE_WRAPPED.sub("", RE_THINKING.sub("", str(text or ""))).strip()


def _said(error):
    """Why an engine refused, in its own words, on one line."""
    if isinstance(error, urllib.error.HTTPError):
        try:
            text = voicestudio._summary_error(error.read(3000).decode("utf-8", "replace"))
        except OSError:
            text = ""
        finally:
            error.close()
        return " ".join(text.split())[:300] or f"HTTP {error.code}"
    return " ".join(str(getattr(error, "reason", None) or error).split())[:300]


def write_down(data, settings):
    """(the words said in this recording, "" when none was heard; the name of what heard them).

    Raises `NothingHears`, `NeedsWav`, or ValueError with what went wrong."""
    kind = kind_of(data)
    if kind is None:
        raise not_a_recording()
    failures, wav_only, tried = [], False, 0
    for one in ways(settings):
        if one.engine is not None and kind not in one.engine.audio_kinds:
            wav_only = True
            continue
        tried += 1
        try:
            if one.engine is None:
                text = voicestudio.words_of("recording." + kind, data)
            else:
                context = int(settings.get("num_ctx") or 0)
                text = gate.transcribe(one.engine, data, kind, one.model, context, TIMEOUT)
            return cleaned(text), one.name
        except (urllib.error.URLError, OSError, ValueError, _m.ToolError) as error:
            failures.append(_t("« {} » n'a pas pu transcrire : {}").format(one.name, _said(error)))
        if tried >= ATTEMPTS:
            break
    if wav_only:
        raise NeedsWav(_t("Ce qui transcrit ici ne lit que le WAV : convertis l'enregistrement en WAV."))
    if failures:
        raise ValueError(failures[0])
    raise NothingHears(
        _t(
            "Rien sur cette machine ne sait encore écouter. Installe un modèle qui entend (Modèles), ou l'extension VoiceStudio."
        )
    )
