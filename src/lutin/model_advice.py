"""What the makers of a model advise for it: how it picks its words, whether it wants its earlier thoughts back.

A model answers well with the numbers it was tuned for, and they differ from one family to the next: Qwen 4 asks for a
temperature of 1 when it thinks and 20 candidates, Mistral Small 4 for 0.7, Devstral for 0.15. An engine's own defaults
(llama.cpp: 40 candidates, `min_p` 0.05) suit almost none of them.

The numbers come from the card of each model, read in December 2026; the ones between brackets in a note come from
Unsloth, when the card says nothing. Two things are left out on purpose: the `presence_penalty` of 1.5 Qwen asks for
without thinking (its card warns of languages that mix, and code repeats itself), and any number for a family whose maker
gives none (the engine then decides, as before).

The person's own numbers, and those of a style, always win (`settings_bounds.sampling_options`)."""

from __future__ import annotations

import re
from typing import NamedTuple

# The temperature of a family nobody advises about.
USUAL_TEMPERATURE = 0.6


class Advice(NamedTuple):
    thinking: dict  # temperature, top_p, top_k, min_p, repeat_penalty
    plain: dict  # the same, asked not to think
    keeps_thoughts: bool = False  # it answers better when it reads again what it thought at the earlier questions


def _same(keeps=False, **numbers):
    return Advice(numbers, numbers, keeps)


_QWEN_PLAIN = {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0}
_QWEN_NEW = Advice({"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0}, _QWEN_PLAIN, True)

# The first that matches wins: the exact families before the general ones.
FAMILIES = (
    (r"qwen-?4|qwen-?3-8", _QWEN_NEW),
    (r"qwen-?3-coder-next", _same(temperature=1.0, top_p=0.95, top_k=40, min_p=0.01)),
    (r"qwen-?3-coder", _same(temperature=0.7, top_p=0.8, top_k=20, repeat_penalty=1.05)),
    # Qwen 3.5 and 3.6: their numbers « for precise coding », which suit the tools too
    (r"qwen|qwq", Advice({"temperature": 0.6, "top_p": 0.95, "top_k": 20, "min_p": 0.0}, _QWEN_PLAIN)),
    (r"gemma", _same(temperature=1.0, top_p=0.95, top_k=64, min_p=0.0)),
    (r"gpt-oss", _same(temperature=1.0, top_p=1.0, top_k=0, min_p=0.0)),
    (r"nemochonk|mistral-5", _same(True, temperature=1.0, top_p=1.0, top_k=0, min_p=0.005)),
    (r"mistral-small-4|mistral-medium-3-5", Advice({"temperature": 0.7}, {"temperature": 0.2}, True)),
    (r"devstral", _same(temperature=0.15, min_p=0.01)),
    (r"magistral", _same(True, temperature=0.7, top_p=0.95)),
    (r"ministral.*reasoning", _same(True, temperature=1.0)),
    (r"ministral-?3", _same(temperature=0.1)),
    (r"mistral-small", _same(temperature=0.15)),
    (r"glm-4-\dv", _same(temperature=0.8, top_p=0.6, top_k=2, repeat_penalty=1.1)),
    (r"glm-4-[67]", _same(True, temperature=0.7, top_p=1.0)),
    (r"glm-5", _same(True, temperature=1.0, top_p=0.95)),
    (r"minimax-m", _same(True, temperature=1.0, top_p=0.95, top_k=40)),
    (r"nemotron|cascade-3|granite-4-2", _same(temperature=1.0, top_p=0.95)),
    (r"deepseek-v4", _same(temperature=1.0, top_p=1.0)),
    (r"deepseek-r1", _same(temperature=0.6, top_p=0.95)),
    (r"llama-?4", _same(temperature=0.6, top_p=0.9, min_p=0.01)),
)
_NONE = Advice({}, {})


def of(model) -> Advice:
    """The advice for this model, from its name (`qwen4:35b`, `unsloth/Qwen4-35B-A3B-GGUF`, `Qwen3.8-27B-Q4_K_M`)."""
    name = _plain(model)
    return next((advice for pattern, advice in FAMILIES if re.search(pattern, name)), _NONE)


# Large models that write code badly even whole: 0 % on Terminal-Bench 4.1 for Mistral Small 4 (119 billion), where Qwen 4
# (35 billion) has 21 %, both measured by Artificial Analysis (December 2026). Its size makes people expect the opposite.
WEAK_AT_CODE = re.compile(r"mistral-small-4")


def weak_at_code(model) -> bool:
    return bool(WEAK_AT_CODE.search(_plain(model)))


def _plain(model):
    return re.sub(r"[\s_.:/\\]+", "-", str(model or "").lower())


def numbers(model, thinks) -> dict:
    """How this model picks its words, for the engine: a new dictionary, without the temperature."""
    advice = of(model)
    return {
        name: value for name, value in (advice.thinking if thinks else advice.plain).items() if name != "temperature"
    }


def temperature(model, thinks) -> float:
    advice = of(model)
    return (advice.thinking if thinks else advice.plain).get("temperature", USUAL_TEMPERATURE)


# From the shortest reflection to the longest: the names the models give to it.
EFFORTS = ("none", "off", "minimal", "low", "medium", "high", "xhigh", "max")


def effort(wanted, accepted=(), refused=()) -> str:
    """The effort to ask for: `wanted`, or the nearest one this model takes, the longer first; "" when none is.

    A wrong name is an error of the template: « high » is refused by Qwen 3.8, « medium » by Qwen 4."""
    if not wanted or wanted not in EFFORTS:
        return ""
    known = [name for name in EFFORTS[2:] if name not in refused and (not accepted or name in accepted)]
    if wanted in known:
        return wanted
    if not accepted and wanted in refused:
        return ""  # what it takes instead is not known: better its own choice than an error
    at = EFFORTS.index(wanted)
    longer = [name for name in known if EFFORTS.index(name) > at]
    return longer[0] if longer else known[-1] if known else ""
