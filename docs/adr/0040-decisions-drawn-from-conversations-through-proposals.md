# ADR 0040 — Decisions drawn from conversations, through proposals

Status: **accepted** by the maintainer on 2026-12-16 (2.2, step 4 of `docs/v2/PLAN_2_2.md` §3.2, §3.3, §3.4 and §3.6), who chose,
after multiple-choice questions: the link between a decision and the one it replaces is kept **without a migration**
(no new column); a decision replaces another **only when the person validates it**; candidates are drawn **in the
summary job**, not in a second pass; the list is a **tab of the project**, beside the map.

## Context

The map (ADR 0038) answers « what is in this project ». It does not say what was **decided**, nor that a decision was
replaced by a later one: the model asks again, or quotes a decision that no longer holds. What exists and is reused:
`memories` of kind `decision` (scope, project, text, history in `memory_versions`, `forget` and `restore`), the
proposals (ADR 0024: proposed, validated, refused, undone; a secret never becomes one), the summary job of the map
(`map_jobs.run_one`, one part of a conversation at a time, at rest, the model of the summaries), and the tool table.

`memory_store` has no `valid_until` or `superseded_by` write path: adding one means a column and a migration, which the
maintainer declined for this step.

## Decision

1. **A decision is a memory of kind `decision`** in the project's scope. Its provenance (`source`) is
   `proposal:<id>`; the proposal's `evidence` holds where it comes from: the conversation, the range of messages, the
   map node.
2. **Replacing is a validated proposal.** A candidate may carry `replaces`, the id of an **active decision of the same
   project**. Only when the person accepts the proposal: the new decision is written and the old one is forgotten
   (`memory_store.forget`, so it leaves the model's context and stays in its history). The proposal's `result` keeps
   `replaces` and the old text: **that row is the `superseded_by` link**, read by the list and the tool. Undoing the
   proposal forgets the new decision and **restores** the old one. A refused candidate changes nothing.
   A decision the person writes or edits by hand is never replaced without them.
3. **Drawing candidates, in the summary job.** After the summary of a **part** (not of the upper levels), the same job
   asks the same model one more question on the same text: the decisions taken in the extract, as JSON
   (`{"decisions": [{"text": …, "replaces": …}]}`), at temperature 0. The prompt lists the project's active decisions
   (id and text, at most 12) so that `replaces` can name one; the extract is fenced as data. The reply is **checked**:
   JSON object, at most 5 items, a text of 8 to 300 characters, `replaces` empty or one of the listed ids, no secret
   (`secret_detector`), no duplicate of an active decision or of a pending proposal. One retry on a reply that does not
   read. A failure **keeps the summary** and skips the decisions (logged, never raised). Each candidate goes through
   `proposals.propose` (kind `decision`, origin `inferred`, confidence 0.5, job = the node); the setting « automatic »
   for decisions is **not** honoured for a candidate that carries `replaces` (a replacement always waits for the person).
   Nothing is drawn while proposals are not migrated (`proposals.ready()`), when the map is off, or from a remote
   model without a request of the person (the runner's rule).
4. **Tool `decisions(sujet?)`**, read-only, offered when the map is (like `carte`): the project's current decisions with
   their date and source, filtered by words of `sujet`; `sujet` « remplacées » (or `remplacees=true`) lists the replaced ones
   with what replaced them. At most 2,000 characters. The text goes through the memory guard
   (`prompt_injection`) and `turn_secrets.mask`. A window of 4,096 tokens drops it (only `carte` and `lire_source` stay).
5. **Interface and API.** `GET /api/v1/projects/{id}/decisions?replaced=0|1` (session right, read) returns the
   decisions with `text`, `date`, `source` (conversation and messages, openable like the other sources), `replaces` /
   `replaced_by`. The project's screen gets a **« Décisions » tab** beside « Carte ». The candidates stay in the
   existing proposals screen.

## Consequences

- No migration, no new table or column; everything is derived from `memories` and `proposals`, so it can be rebuilt.
- A decision replaced behind the person's back is impossible: the worst a wrong model does is propose.
- A candidate is drawn once per change of a part (the part is hashed); a regenerated node draws again, and a candidate
  already pending or already a decision is not proposed twice.
- Cost: one more call per changed part, at rest only. A slow machine can turn the map off per project.

## Limits

- The model may miss a decision or invent one; each candidate shows its source and waits for the person.
- `replaces` is only offered among 12 decisions: a project with more asks the person to retire the old one by hand.
- A decision forgotten by hand is not listed as replaced (it was not replaced by a proposal).
