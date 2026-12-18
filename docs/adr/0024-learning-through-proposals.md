# ADR 0024 — Lutin learns through proposals that the user validates

Status: **accepted** by the maintainer on 2026-12-18, as written. Decided on 2026-11-19 (C-02, with C-26).
Requirements: LEARNING-001 to LEARNING-007, LEARNING-016, MEMORY-006, MEMORY-007, MEMORY-015, MEMORY-016, SECURITY-010, SECURITY-013.

## Context

The sources ask for several things that write on their own:
- reflection after missions (S2 §6.4);
- a learning loop that records facts, procedures, corrections and preferences (S3 §4);
- skills created and improved by the agent (S3 §5.4-5.5);
- a curator that archives and consolidates (S3 §6);
- dreaming, which consolidates memory in the background (S4 §11, S6 §11C);
- memory written automatically for low-risk categories (S3 §7.7).

`docs/modernization/ATOMIC_AGENT.md` §2 did not retain automatic reflection that writes memory by itself: a small local model writes wrong
memories, and a wrong memory is read as truth for months. The sources themselves ask for validation in many places:
- S3 §4.4: never turn a hypothesis into a certainty;
- S3 §5.4: submit for validation;
- S4 §11.4: a second agent's review is not the user's approval.

## Decision

1. **One cycle for everything learned:** *proposed* → *validated* or *refused* → *undone* if needed. It covers facts, preferences, decisions,
   lessons, procedures, new skills, skill versions, curator actions (archive, consolidate) and memory reorganisations.
2. **A proposal is a row** in the store (ADR 0023). It holds:
   - its kind, its target (a new item, or an existing one with its version);
   - the change as a diff;
   - its evidence (the conversation, mission or test result it comes from, with links to the exact messages);
   - its origin (observed, inferred, from a user correction);
   - its confidence and the job that made it.
3. **Nothing reaches memory or the skills catalogue without a validation**, with one exception:
   - a category the user has switched to « automatic » in the settings;
   - each automatic write is still listed, shown in the memory centre with a badge, and undoable;
   - secrets, credentials and sensitive information are never in an automatic category;
   - skills are never automatic.
4. **Jobs that propose** (reflection after a mission, a correction, compression or idle time; the curator; the memory doctor):
   - they are background jobs, bounded in time, tokens and files;
   - they can be interrupted, they yield as soon as a turn starts, and they never take the graphics card from a user turn;
   - they are off by default;
   - in strict offline mode they run on a local model or not at all.
5. **A second-model review** may filter proposals before the user sees them (duplicates, contradictions, unsupported claims). It never validates.
6. **Deterministic first.** Duplicates, broken references, unused or stale skills and memories, and oversized entries are found by code. A model is used only to word a proposal.
7. **Skills.**
   - A new or changed skill is a draft until it is validated.
   - A previous version is always restorable.
   - A locked skill is read-only for the model and the curator.
   - A skill used by an active scheduled task is never archived.
   - A skill never changes approvals: its trust level only shortens the install review.
8. **Learning never changes the runtime, the approval rules or the protections** (SECURITY-013). No proposal may target the policy store, the settings of rights or `src/`.
9. **The gate sits where the data is written, not in one tool.**
   - Hermes puts its gate in its memory and skill tools, and its generic file tools bypass it, by its own account (`docs/v2/COMPETITIVE_ANALYSIS.md`, level 2, §2).
   - In Lutin, memory is written only by the module of ADR 0023.
   - The skill folders (`.claude/skills` in the working folder, and the global folder) are reachable by the ordinary write and edit tools. Through those tools, a write there becomes a proposal, or asks with the usual approval card. It is never a silent write.

## Implementation notes

- `/learn` (LEARNING-004, `skill_draft.py`): the engine drafts a skill from a project file or a pasted text, in a read-only discussion turn (no tool); the draft is a `skill_new` proposal and is never written directly. The deterministic checks: the seven sections in order, none empty, no key, no invisible character, and every command named in a fenced block must exist (`shutil.which` or a script of the project) and not be always refused by `command_safety`; otherwise the draft is refused and the missing commands are listed. Accepting writes `skills/NAME.md` through `storage.write_skill` (a skill that exists is never overwritten, the person's text can be edited first); undoing removes it only if it has not changed since.

- Consolidation of duplicate skills (LEARNING-007, `skill_merge.py`, run by the curator): deterministic, no model. Duplicates are two skills of the same form with names of one family or near-identical texts (Jaccard of word triples, 0.85). One `skill_merge` proposal per pair, a skill in one proposal at a time, never automatic. The kept skill (the one used or changed last) gets the blocks of the other that it lacks; a skill folder gets every file (scripts, templates, references) of the other, and a file of the same name with another content makes the pair impossible (`refused`, never merged by guess); the other skill is archived whole. Accepting checks that nothing changed since the proposal, rolls back when a step fails and records a version (author `user`: the person's validation is the A-2 gate); undoing gives back the exact bytes and the files, and is refused while the kept skill changed since.

## Not chosen

- **Automatic writes for low-risk categories by default** (Hermes): a small model's wrong memory is the risk this ADR exists to avoid. It stays possible, per category, by the user's choice.
- **Manual only, with no automatic category at all:** safe, but the user could not choose more convenience for harmless categories.

## Consequences

- The memory centre and the skills centre have a « proposals » list, with the diff, the evidence and three buttons: accept, refuse, edit then accept.
- The quality of learning is judged on the evaluation suite (QUALITY-001): proposals accepted against refused, and reuse in a later mission.

## Tests

- With the default settings, a mission produces proposals and no memory row.
- Accept, refuse and undo.
- An automatic category writes with a visible badge, and an undo restores the previous version.
- A secret never becomes a proposal.
- A locked skill refuses an edit from the model and from the curator.
- A curator dry run changes nothing.
- A job stops when a turn starts.
- A proposal that targets an approval rule is refused.
- The generic write tool writing into a skill folder produces a proposal, or asks; it never writes silently.
- Strict offline mode: no remote call.

## Way back

The features are off by default. Turning them off keeps everything validated so far. Each validated item has its previous version (ADR 0023).
