# ADR 0057: cloud sends proposed, briefed, pseudonymised and logged

Status: **accepted** on 2026-12-22: the maintainer chose the scope of "always allow", pseudonymisation, a brief written
by the local model and a log of what leaves ([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.2 #13–#16). It completes ADRs 0048
(gate) and 0049 (router).

## Context

The maintainer wants heavy work (architecture, large code, long reasoning) to go to a strong cloud model and small
requests to stay on the machine, according to the local model's measured score; a fluid proposal before any send; a
checkbox to always allow a chosen cloud; an exact record of what was sent; no private data without consent; and a
precise prompt so the cloud model does not lose the topic.

## Decision

- **Proposal, never silent**: when the router (ADR 0049) judges the local model below the class threshold, an inline
  card under the prompt says why (class, local score on this machine), which provider and model, the estimated tokens
  and cost: **Send / See exactly what will be sent / Keep local**.
- **"Always allow <provider> for this project"**: a grant stored per project and provider, shown as a badge, revocable
  in one click. Attached files and any detected secret **always ask again**.
- **Privacy filter before the gate**: secrets are blocked (gitleaks rules ported to Python); personal data (e-mails,
  phone numbers, IBAN, user-name paths, names) is replaced by placeholders (`[PERSON_1]`, `[EMAIL_1]`) and restored
  locally in the answer; each replacement is visible and can be undone in the preview. The placeholder map lives in
  memory only.
- **Brief**: the local model writes Goal / Context / Constraints / Expected output / "you have no other context", from
  the conversation, memory and the relevant extracts; the person can edit it in the preview; a fixed template is used
  when no local model runs. A stable prefix comes first so the provider's prompt cache works. The answer is merged back
  into the conversation by the local model.
- **Outbound log**: one append-only JSONL line per send (time, project, provider and model, reason, consent kind,
  SHA-256 of the exact payload, redaction counts, tokens, cost, duration, status); the exact redacted payload kept in a
  local file the person can purge; an **Outbound** screen to filter, read, export and purge.
- **Budgets** (ADR 0050): no send without a month budget.

## Consequences

- Every cloud answer carries a "Cloud · <provider> <model>" stamp linked to its log line.
- The privacy filter is code, tested on a frozen corpus; a model never decides alone what is private.
- Presidio and GLiNER are optional modules (`[pii]`) for better name detection.

## Alternatives rejected

- **A global "always allow"**: the maintainer chose per project.
- **Sending the whole conversation**: more data out, higher cost, and the topic gets lost in long histories.

## Way back

The card and the filter sit in front of the gate; turning hybrid mode off returns to explicit cloud use per message.

## What was built (2026-12-23, roadmap D.3 and D.4)

- **The card** comes when a request to an online model is refused by the policy of its project: what it may cost at most, its
  size, what was replaced, then « Send it this time », « Always for this project », « Answer on this machine » and « Read
  what would leave ». The text shown is the request itself, kept in memory by the gate (`outbound_preview`), not a
  description made for the card.
- « This time » holds for the next turn of that conversation, within ten minutes, and is used up by it.
- **« Always » opens the Internet for the project**, whichever the provider: it is the switch of the Log's permissions (ADR
  0048), not a grant per provider. Attached files do not ask again once it is on.
- **Personal data** (`privacy_filter`): e-mails, phone numbers, IBAN, cards and account names in paths get a stand-in,
  put back in the answer, the reflection and the arguments of the tools. **Names of people are not recognised**: the
  drawer says so. The replacements are listed in the drawer; undoing one alone is not built (a project may turn the filter
  off).
- The proposal by the router is a line under the answer of this machine (D.2, `online_advice`).
- **The brief** (D.5, `agent/brief.py`): « Prepare the request », from that line or from « Redo online », has a model of this
  machine write Goal / Context / Constraints / Expected result from the conversation and its files. The person edits it and
  picks the model. **That text leaves alone**: no history, memory, file nor tool, behind a system message that is the same
  every time. The filter, the card and the budget still apply. When no local model answers, a template holds what was said.
  The answer is kept in the conversation as it came, where the local model reads it; it is not rewritten.
- **When one side fails** (D.7), the page offers the other: a model of this machine after a provider's error, an online one
  after an error here. Nothing is sent without a click; only the fallback chain the person wrote acts by itself, and never
  farther than the engine that was chosen. A request to a provider is not sent again after an error, since it may be billed.
