# ADR 0059: a trust setting per model

Status: **built** on 2026-12-23 (roadmap E.11), decided on 2026-12-22: the maintainer chose a per-model "trust / do not trust" choice, like command
permissions ([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.2 #11).

## Context

"Uncensored" models (abliterated, Heretic variants) are popular for local use, but they follow instructions hidden in
a page, an e-mail or a file (prompt injection) more readily; in the maintainer's example, a model judging commands
approved a force push and a disk-wide delete. Lutin's command decision is already code, never a model's judgement
(ADR 0033).

## Decision

- Each installed model has a **trust** setting: **trusted** (the usual rules of the project and the command decision) or
  **not trusted** (every tool call, command and file write asks the person, the deny list is on, and auto-approval rules
  do not apply).
- The catalogue marks uncensored models with a badge; their default is **not trusted**. Other models default to trusted.
- The setting is shown on the model's card and in the approval card ("this model is not trusted: confirm each action").
- Changing it is an explicit action recorded in the journal.

## Consequences

- Mission and supervisor runs with a non-trusted model pause at each action, which is slower by design.
- The setting lives with the model's local settings (M-8 settings), not in the catalogue.

## What was built (2026-12-23)

- `model_trust.py` keeps the person's choices in `model_trust.json`; without a choice, the model's **name** decides (abliterated,
  uncensored, heretic, dolphin...: the list the « uncensored » badge already used). A model renamed by its author is not recognised.
- The rule is read at the approval, for the model that answers at that moment (the vision or fallback model included). It
  covers commands (reading ones too), writes and connector calls (reading ones too). Lutin's own reading tools (files, web
  search) do not ask: they change nothing, and what they bring back can no longer act without the person.
- No "remember this answer" is offered on such a card. A mission has nobody to ask: the action is refused and the mission
  says which one waits.

## Way back

A model set to trusted behaves as in 2.2.
