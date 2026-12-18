# ADR 0029 — Projects are the unit of work

Status: **accepted** by the maintainer on 2026-12-18, with the export of a project built in 2.2 and a store of secrets
(ADR 0046) to give the secret names a meaning. Decided on 2026-11-24 (V2 plan, D-5 and D-8).

## Context

1.0 has workspace folders, a Projects screen (take-over of another assistant, Claude project import), per-conversation options, memory notes and
documents, each stored and chosen on its own. The study asks for memory scopes (MEMORY-004), per-project secrets and model presets (EXECUTION-003,
C-27). ChatGPT and Claude Projects, Open WebUI knowledge, AnythingLLM workspaces and Agent Zero projects converge on one idea: the project is what a
person works on, and everything else hangs from it. Agents in repositories increasingly read `AGENTS.md` (Codex, Cursor, Gemini, Goose) or
`CLAUDE.md` (Claude Code) for project instructions.

## Decision

1. A **project** is a row of the SQLite store (ADR 0017): a name, one main folder (a workspace folder of 1.0) and optional extra folders,
   instructions, a memory scope, documents, a model preset (engine, model, mode, window), a list of secret ids it may use, and its conversations and
   tasks.
2. Instructions come from the project's settings **and** from `AGENTS.md` at the root of its folder, then `CLAUDE.md` if there is no `AGENTS.md`.
   They are read as **data in the stable prefix** (ADR 0013), never as a change of rules: they cannot grant a tool, a right or an approval.
3. Every 1.0 workspace folder becomes a project at the migration, with its conversations; « no project » stays possible (a quick chat).
4. Memory written in a project belongs to its scope unless the user moves it to the global scope (ADR 0023).
5. A project exports to one folder (instructions, memory in Markdown, documents list, preset) and imports back after a review.

## Consequences

- One concept replaces four choices; scopes, presets and secret lists fall out of it.
- The migration touches conversations (a project id): it is part of the next schema migration, with its backup (MIGRATION-001).
- `AGENTS.md` written by a stranger is untrusted text: same rule as retrieved memory (SECURITY-009).

## Implementation of point 5 (2.2, decided by the maintainer on 2026-12-18)

The maintainer chose one .zip over a folder on the disk (a folder can only be written on this machine, a .zip comes from
any device that may configure). `project_transfer.py`, `GET /api/v1/projects/{id}/export` and
`POST /api/v1/projects/{id}/import` (both `configurator`), « Exporter ou importer » on each project:

- The file holds `lutin-project.json` (name, instructions, preset, secret names, permissions; sealed with a SHA-256),
  `memory.json` (the memory of the project scope with its history, its decisions among it, as `memory_portability`
  exports it) and `INSTRUCTIONS.md`. Never a file of the folder, a conversation or a secret value. The « documents list »
  of point 5 does not exist: a project has no list of documents of its own, its files are in its folder.
- An import goes into a project that exists here, a dry run first. The instructions and the preset are taken only
  when the project has none; the secret names are added; a memory that differs is a conflict, never overwritten; the
  memory of another machine comes into this project's id with its whole history (`memory_portability._moved`, after
  the seal was checked). The permissions are a grant: only with `?permissions=1`, unticked on the page, each command
  checked again. A file altered, a command refused, a file too big or that inflates too much is refused before
  anything is written.
- Tests: `test_project_transfer` (5; 3 mutations caught), `test_api_v1_project_transfer` (2), browser test 5u3.

## Way back

The project id is a new column; dropping projects leaves conversations and folders as in 1.0. The migration's backup restores 1.0 data.

## Alternatives

- Keep folders and options separate (1.0): every new scoped feature would add a fifth choice.
- Make the folder the project (no row): a project without a folder (research, writing) would be impossible.
