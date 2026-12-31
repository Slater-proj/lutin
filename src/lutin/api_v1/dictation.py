"""Speech written down on this machine: what can hear, and the words of a dictation (`lutin.speech`)."""

from __future__ import annotations

from contextlib import contextmanager

from .. import engines, speech
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .chat import _read
from .routing import ApiError, SESSION, route


def answering_settings(request):
    """The settings of the model that will answer: those of `?conversation=` when there is one, then `?engine=` and
    `?model=`, the choice made for this message alone."""
    query, settings = request.query, _m.settings()
    if query.get("conversation"):
        _read(query["conversation"])
        settings = _m.apply_options(settings, query["conversation"])
    if query.get("engine"):
        if not engines.valid(query["engine"]):
            raise ApiError(400, "invalid_request", _t("Moteur inconnu."))
        settings.update(moteur=query["engine"], machine="")
    if query.get("model"):
        settings["modele"] = query["model"]
    return settings


@contextmanager
def hearing_errors():
    """The two refusals a page acts on: what to install, and a recording to convert first."""
    try:
        yield
    except speech.NothingHears as error:
        raise ApiError(409, "nothing_hears", str(error)) from None
    except speech.NeedsWav as error:
        raise ApiError(409, "needs_wav", str(error)) from None


@route("GET", "/speech", SESSION)
def hearing(request):
    """What writes a dictation down here: `{available, by, main}`. `by`: the name of the model, or VoiceStudio; `main`: it
    is the model that answers the conversation, so nothing else has to be loaded. No model is loaded to answer. The query is
    the one of POST /speech/transcriptions."""
    found = speech.way(answering_settings(request))
    return {"available": found is not None, "by": found.name if found else "", "main": bool(found and found.main)}


@route("POST", "/speech/transcriptions", SESSION, raw=True, limit=speech.DICTATION_MAX)
def write_down(request):
    """The words of a dictation: the bytes of the recording as the body (WAV, MP3 or FLAC, recognised from the first bytes; the
    page sends a 16 kHz mono WAV). Answers `{text, by}`; `text` is empty when nothing was heard. The recording stays in
    memory, on this machine, and is forgotten with the answer. 409 `nothing_hears`: no model here hears; 409 `needs_wav`."""
    with hearing_errors():
        text, by = speech.write_down(request.raw, answering_settings(request))
    return {"text": text, "by": by}
