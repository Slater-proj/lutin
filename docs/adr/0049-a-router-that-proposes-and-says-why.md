# ADR 0049: a router that chooses among allowed models and says why

Status: **accepted** on 2026-12-25 (proposed on 2026-12-19). The maintainer kept the principle, chose « balanced », the
self-check off by default and the local routing offered at first launch, and asked for the four places of the last section.

## Context

D-16: the router chooses alone among local models; it uses the cloud only in a project where it is allowed and for text
that is not sensitive (D-3); every answer shows the model and the provider; the person can always force a model.

2.2 has `model_router.py`: off by default (setting `routage`), local only, it classifies a request by regular
expressions (images, code, reasoning, fast), picks among installed or paired-machine models by size, catalogue role and
abilities, never above 95 % of VRAM, switches only for a clear gain, steps up once after an empty or looping answer, and
says what it took and why (`tests/test_router_observatory.py`). It does not weigh privacy, cost, measured latency or
context size (`docs/v3/AUDIT_V2.md` §E4). `auxiliary_models.py` already gives a model per side function (titles,
summaries…).

## Decision

- **Extend `model_router`, do not replace it.** Candidates come from the provider registry (ADR 0047); the router never
  sees a model the project's policy forbids, because it asks the gate (ADR 0048) which destinations are allowed for this
  text before ranking.
- **Rules first, in a fixed order**: required capabilities (images, tools, context needed by the conversation) →
  fit on this machine (VRAM, the "one big model at a time" rule) → the class of the request (the 2.2 classes) →
  measured speed and quality on this machine (benches already stored) → price, for cloud candidates only. A learned
  preference comes later and only as a tie-breaker, from what the person forced before.
- **Always shown**: the choice and its reason are stamped on the answer; the person can force a model for the message,
  the conversation or the project; a forced model is never overridden.
- **Off by default as in 2.2**; the first-launch guide offers to turn it on when more than one model fits.
- **Measured**: a frozen set of requests with the expected class and capabilities; the router's precision on it is a
  phase 2 exit number, run with a small local model.

## Consequences

- The router stays a pure function of declarations and measures, testable without an engine.
- Cloud candidates appear only in projects that allow them; a machine without a local model gets cloud candidates only
  after the person's explicit choice (D-20).

## Alternatives rejected

- **A model as router** (an LLM that picks the model): a call before every call, slower on small machines, and its
  choice cannot be explained by a rule.
- **A cost-first router**: D-3 and D-16 put privacy and the local machine first.

## Way back

The router is off by default; turned off, the configured model answers as in 2.2.

## Update of 2026-12-22

The maintainer asked (2026-12-22) that heavy work be **proposed** to a strong cloud model and small requests stay local,
according to the local model's **measured score on this machine**. The router therefore adds, after the hard rules, a
local classification of the request and a comparison with the per-machine score of workstream E.5; it proposes through
the consent card of [ADR 0057](0057-cloud-sends-proposed-briefed-and-logged.md), with presets Economy / Balanced /
Quality, and offers "Redo in the cloud" after a weak local answer.

## What was built (2026-12-23, first part of roadmap D.2)

- **The local model answers first, always.** The proposal comes under its answer (`online_advice`), so nobody waits for a
  card before reading something. Taking it asks the same request again; the policy, the card and the budget come after.
- **Presets**: economy offers only after an empty answer or one asked for again; balanced also for code and reasoning when
  the local model takes less than 9 GB; quality up to 40 GB, with the dearest of the chosen models. Off is one click away.
- **The size of the local model stands in for its quality**: no score per machine exists yet (E.5). The page says it is a rule
  of thumb.
- The filing of requests (`model_router.classify`, unchanged) was measured on 48 frozen requests written for this:
  precision 0.94, recall 0.77. It misses requests to design something that use none of its words.
- Local routing stays off by default, as in 2.2.

## The measured score (2026-12-24, roadmap D.2)

- **A measure made here comes before the size.** For code and planning, the share of right answers the local model got in
  the capability bench, else in the quick bench for code, decides: balanced offers under 60 %, quality under 90 %. The line
  gives the score. A model never measured is still judged by its size, and the page says so.
- The 60 % and 90 % are a choice, not a measure: nobody has yet compared them with answers judged by a person.

## The self-check and the long documents (2026-12-24, roadmap D.2)

- **The self-check** (`agent/self_check.py`, setting `self_check`, off by default). After code or reasoning, when nothing would
  have been offered, the local model is asked two or three times, in one word, whether its answer is right. Under 60 % of
  « yes », the line offers an online model and says why. It is a weak sign: a small model often believes itself. No real model
  has been measured yet; `tools/measure_self_check.py` gives the share of wrong answers it doubts and the share of its doubts
  that are right, on 24 answers written for this.
- **Long documents** (`agent/long_reading.py`, after Minions). When the files of the request are longer than what the brief
  reads at once, « Prepare the request » has the local model read them whole, part after part, and copy the passages that
  help. A passage is kept only when it stands in the file as written; the rest is thrown away. The brief carries them with
  their file and line. The document never leaves, and the person reads what does. Over 80 parts (about 700,000 characters),
  only the parts closest to the request by their words are read, and the card says so.

## Where answers come from (2026-12-25)

The maintainer's words: the person stays the master of it, chooses, and Lutin helps from there. `answer_place.py` holds one
choice for every conversation, and the page lets a single message or a single answer go the other way.

- **Four places**: `local_only`, `prefer_local` (the default), `prefer_online`, `online_only`.
- **`local_only` is a rule of the gate**, looked at before the project's: tasks, agents and the programs of an agent obey it.
  A person who chose it does not have to go through their projects one by one.
- **The other three open nothing.** A project that keeps everything here still does: with `prefer_online` the local model
  answers and one line says why and where to change it; with `online_only` the card of ADR 0057 asks.
- **`online_only` is held by the server too**: a turn that names no online engine is refused (409 `online_only`) rather than
  answered by a model loaded here.
- **One message, one answer**: a switch by the field for the next message, « Redo online » under every answer. An earlier
  answer is asked again in a branch, because asking it in place would cut what was said since.
- A weak answer is never told by the model's own word: an empty answer, one asked again, the share of right answers in the
  benches of this machine, then the size. The self-check stays an option, off.
