# ADR 0044: permissions per project

Status: **accepted** by the maintainer on 2026-12-16 (2.2, step 7 of `docs/v2/PLAN_2_2.md` §3.9), who chose, after
multiple-choice questions: kept in Lutin's data, tied to the project, never in the repository; the commands proposed from
the project's files and ticked; « edits in this folder » means the project's folder except sensitive files, a deletion
still asks; valid until revoked, each use shown.

## Context

On a code project, a person answers the same approvals all day: `npm test`, `pytest`, an edit of a source file. The
existing ways to say « yes » are too narrow (« for this conversation ») or too wide (« always », for every project, as a
rule of the person; or the conversation's automatic approval of every write and every command). A file of the project
(`.lutin/approvals.json`) can only ask or deny: a cloned repository or the model must never grant itself anything.

## Decision

- **Where**: `project_permissions.json` in Lutin's data folder, one entry per project id: the commands allowed, whether
  edits are allowed, when it was granted. Never in the project's folder. Only the configurator writes it (routes), and
  nothing the model can call does.
- **Commands**: exact commands, compared after their spaces are normalised, as the person's rules are. A command is
  refused at grant time when it holds a wildcard (`*`), a shell operator or redirection (`;`, `&`, `|`, `>`, `<`, a
  backquote, `$(`), a line break, or belongs to the hardline list. At most 30, 300 characters each. Lutin proposes them
  from the project's main folder: the `test`, `build`, `lint`, `check` and `typecheck` scripts of `package.json`
  (`npm test`, `npm run build`), `pytest` and `ruff check .` from `pyproject.toml`, the `test`, `build`, `check` and `lint`
  targets of a `Makefile`, `cargo test` and `cargo build` from `Cargo.toml`, `go test ./...` and `go build ./...` from
  `go.mod`. The person ticks them, and may add one by hand under the same checks.
- **How a command is decided**: the granted commands are one more source of `allow` in `command_safety.decide`, after the
  hardline list and the `deny` and `ask` rules (the person's and the project file's), which still win. A command that
  is not on the list is asked as before.
- **Edits**: when granted, writing or editing a file under the project's main folder needs no approval, except under
  `.git/` or `.lutin/`, a name that usually holds keys (`.env*`, `*.pem`, `id_rsa*`…) and what the guard of the file
  tools already refuses. The backup before a change is kept as for every write. Deleting still asks. A skill is still
  always asked (`skill_versions.gate`).
- **Still a control**: a project permission is an automatic approval, so what suspends the automatic approval suspends
  it too (web content or a possible injection read during the request, SECURITY-009). A mission without anyone to
  answer gets it as well, since the person granted it.
- **Seen**: each use writes « Autorisé par le projet : … » in the conversation (an `info` event, v1 `notice`) and is noted
  in the action log as approved by the project. The project's settings list what is granted, with one button to revoke
  it all.
- **Routes**: `GET /api/v1/projects/{id}/permissions` (session right): what is granted and what is proposed;
  `PUT` (configurator right) `{commands, edits}`, 400 `invalid_permission` for a command refused; `DELETE` (configurator
  right) revokes.

## Consequences

- No migration: a new file, read when present.
- A project moved to another folder keeps its permissions (they follow the project id, and edits follow its main
  folder).
- A command is granted only where it runs in the project's main folder or below, never in an ephemeral workspace or a
  Docker workspace (their folder is another one): there it is asked as before.
- Taking the folder out of the list of projects revokes its permissions, so a folder added again starts with nothing.
- A grant records the main folder it was given for and holds only while the project still points there: if the
  project's main folder changes, nothing is granted until the person saves the permissions again, and the project's
  settings say so. An entry with no recorded folder (written by hand) grants nothing.
- Not done: permissions per folder of a project other than its main one, an expiry.
