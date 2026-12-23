# ADR 0030 — A turn can be undone

Status: **accepted**, decided by the maintainer on 2026-11-24 (V2 plan, D-6, 2026-11-24); built by V2 task L-3 (2026-12-04).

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

## Implementation (V2 L-3, 2026-12-04)

- The checkpoint is the backup folder 1.x already wrote for its « undo the last request »: `sauvegardes/<turn>/` holds the « before » of
  each file and `_tour.json` its « after » (a SHA-1) — no table. The `checkpoints` table first planned in migration M-3 was dropped before
  any release (`ARCHITECTURE.md` §8, question 2: the file backups are the checkpoints).
- A conversation keeps its undoable turns in `annulables` (`{id, fichiers, commandes, date}`, oldest first), the last `annulation_tours`
  of them (setting `undo_turns`, 10 by default, 1 to 50); `annulable` stays as the last one, as 1.x reads it. `change_review.keep_turn`
  adds a turn at its end, `undo_turn(ident, only, turn, force)` undoes one; a turn leaves the list once nothing is left to put back.
- Every tool whose effect is « files » in `tool_table` has its undo test in `tests/test_undo_turn.py`; a structural test fails when a new
  one has none.
- A file changed since its turn is listed and left alone; the person can choose it (`path` with `force`, a second click in the page).
- The commands a turn ran after an approval are recorded (`commandes`) and named when it is undone (`not_undone`; the model is told too).
- Size: a file over `annulation_fichier_max_mo` (setting `undo_file_max_mb`, 50 MB by default) gets no copy; the approval says « this change
  cannot be undone » before the write. The data cap (`plafond_donnees_go`) is the size budget: the purge removes unprotected backups first,
  then the older undoable turns, oldest first; never the last undoable turn of a conversation nor the five most recent backups.
- API: `GET /conversations/{id}/changes[?turn=]` adds `turn`, `turns` (newest first: `id`, `at`, `files`, `commands`), `commands` and each
  file's `too_big`; `POST .../changes/undo` accepts `turn` and `force`, answers `not_undone`. The changes card of the Chat has a chooser
  when several turns are undoable.
- Item 5 (a task checkpoints each step): a mission step is a turn of its conversation, so each step is an undoable turn within the same
  limits. Rolling a failed step back automatically before a new attempt is not done: the person decides.
- Deleting a conversation and the files it created (maintainer's decision: « propose to delete the derived files too »): the checkpoints
  are also what says which files a conversation created. `derived_files.py` reads every `_tour.json` of the conversation (not only its
  undoable turns), oldest first; a file with `avant` false is a creation, its last `apres` is the SHA-1 the conversation left, and an
  entry marked `annule` counts for nothing. The manifest now also records `dossier`, the working folder of the turn, since the paths are
  relative to it (older manifests fall back to the process's folder, as the undo does). The action log is not used: it names a target
  but not whether it was created, and holds no hash. `GET /conversations/{id}/derived-files` (session) lists the files still there:
  `unchanged` (offered), `changed` or `outside` (listed, never offered). `POST /conversations/{id}/delete` (configurator) with
  `trash_files` sends the named ones to the trash (`trash.put`, restorable) after deciding each again, then deletes the conversation; a
  path that is not offered at that moment is skipped. `DELETE /conversations/{id}` stays as it was and never touches a file. The
  dialog of the Chat lists the files, none ticked, with a box only for the offered ones and only for a session that may configure.
  Limits: a conversation of another machine keeps the plain question; media of the ComfyUI folder and anything a command wrote are not
  known to the checkpoints.
- **Going back to before a request** (roadmap F.4, 2026-12-23, `rewind.py`). « Revenir ici » under a request undoes every turn from that request
  on, the newest first, with the rules above (a file changed since is left alone and named, a command is never undone), and takes the
  messages out of the conversation. The conversation as it was is kept as a copy first, so going back loses nothing. A request
  whose turn changed files carries the id of that turn (`tour`), which never reaches the model. Limit: only the last `undo_turns`
  requests can put their files back; the dialog says how many cannot.

## Alternatives

- Git commits per turn (Aider): needs a repository and Git, pollutes the person's history.
- Whole-folder snapshots per turn: too costly on large folders.
