# ADR 0030 — A turn can be undone

Status: **proposed**, decided by the maintainer on 2026-11-24 (V2 plan, D-6, 2026-11-24).

## Context

1.0 shows a diff before an edit, keeps a backup of a file before it changes it, and has a change review. There is no single action that restores
what a turn did. Claude Code's rewind, Cline's and Cursor's checkpoints made « undo what the agent just did » the expected safety net. The study
asks for snapshots (EXECUTION-007, ADR 0026) in a heavier form: whole-workspace snapshots before a mission.

## Decision

1. Each turn keeps a **checkpoint**: for every file a write tool creates, changes, moves or deletes, the content before and after (or « absent »),
   stored in the data folder next to the conversation, never in the user's folder.
2. « Undo this turn » restores every file of the checkpoint to its « before », after checking that each still holds its « after »; a file changed
   since (by the person or another turn) is listed and left alone unless the person chooses it.
3. Commands are not undone: a turn that ran a command says so in the undo card (« files restored; the command `…` is not undone »).
4. Checkpoints are kept for the last N turns of a conversation and within a size budget, oldest first out; the limits are settings.
5. Tasks (ADR 0025) checkpoint per step, so a failed step can be rolled back before a new attempt.

## Consequences

- Cheap: only the files a turn touched, not the workspace.
- Disk use grows with large files: the budget and a size limit per file (beyond it, « not undoable » is shown before the write is approved).
- Whole-workspace snapshots (ADR 0026) stay for ephemeral workspaces and missions.

## Way back

Checkpoints are files in the data folder; switching the feature off stops writing them and removes the button.

## Alternatives

- Git commits per turn (Aider): needs a repository and Git, pollutes the person's history.
- Whole-folder snapshots per turn: too costly on large folders.
