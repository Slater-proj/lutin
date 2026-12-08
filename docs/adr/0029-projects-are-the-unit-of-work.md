# ADR 0029 — Projects are the unit of work

Status: **proposed**, decided by the maintainer on 2026-11-24 (V2 plan, D-5 and D-8, 2026-11-24).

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

## Way back

The project id is a new column; dropping projects leaves conversations and folders as in 1.0. The migration's backup restores 1.0 data.

## Alternatives

- Keep folders and options separate (1.0): every new scoped feature would add a fifth choice.
- Make the folder the project (no row): a project without a folder (research, writing) would be impossible.
