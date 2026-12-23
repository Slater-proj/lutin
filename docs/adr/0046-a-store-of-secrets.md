# ADR 0046: a store of secrets

> **How a value is kept is replaced by [ADR 0061](0061-one-encrypted-store-of-secrets.md) (3.0): one encrypted store for every
> secret of Lutin. The names, the rights, the use and the masking below stand.**

Status: **accepted** by the maintainer on 2026-12-18 (2.2), who chose, after multiple-choice questions: build the store
now rather than keep the project's secret names unused; the value reaches a command as an environment variable; only the
configurator adds, replaces or deletes a secret, and a value is never shown again; a backup or a project export never
carries a value, only the names. On how it is kept, the maintainer asked for a Python dependency only if one does it
well, else the recommended way, else a file in clear, « the most reliable and clean ». `CLAUDE.md` forbids runtime
dependencies (`dependencies = []`), so the store uses what the system gives (below); lifting that rule is the
maintainer's call.

## Context

A project lists the names of the secrets it may use (`secret_ids`, ADR 0029), and the screen used to say the names were
kept for team mode (ADR 0028 G-7) but that nothing used them. A real project needs a token now and then: `GITHUB_TOKEN`
to open a pull request, a deploy key, a registry token. Writing it in the instructions is refused (the secret detector
blocks it, ADR 0029), and writing it in the chat puts it in the conversation, the archive and the model's window. The
add-ons keep their own secrets in clear in `secrets.json` (0600) in the data folder; they are not concerned here.

## Decision

- **Where**: `secret_vault.json` in Lutin's data folder (`lutin.secret_vault`), never in a project's folder. On Windows
  each value is sealed with DPAPI for the current Windows account (`CryptProtectData` with an entropy of Lutin's, through
  `ctypes`: no dependency): the file is useless on another account or another machine. Elsewhere the value is written as
  is, in a file created readable by its owner only (0600) before a byte is written, and the screen says « not
  encrypted ». The macOS Keychain and the Secret Service of Linux were not taken: they need a dependency or a program
  that is not always there, and they cannot be tested on the CI runners.
- **Names**: an environment variable, `^[A-Za-z_][A-Za-z0-9_]{0,59}$`, that neither the system nor Lutin reads: `PATH`,
  `PATHEXT`, `HOME`, `USERPROFILE`, `SYSTEMROOT`, `SYSTEMDRIVE`, `WINDIR`, `COMSPEC`, `TEMP`, `TMP`, `TMPDIR`, `SHELL`,
  `IFS`, `BASH_ENV`, `ENV`, `PROMPT_COMMAND`, `PS1`, `PS4`, `APPDATA`, `LOCALAPPDATA`, `NODE_OPTIONS`, and the prefixes
  `LUTIN_`, `LD_`, `DYLD_`, `PYTHON` and `GIT_` are refused (case ignored). Values: 4 to 8000 characters on one line, the
  spaces around removed. At most 100 secrets.
- **Rights**: `GET /api/v1/secrets` (session) gives the names, the date, the protection and whether the value can be
  read here. `GET /api/v1/secrets/ends` (configurator) gives the last four characters of each value, to tell two keys
  apart: a route of its own, so no handler asks the right itself (the rights are declared in the route table).
  `PUT /api/v1/secrets/{name}` `{"value"}` and `DELETE /api/v1/secrets/{name}` need the configurator. No route, tool or
  screen gives a value back.
- **Use**: a command the model runs in a conversation of a project gets, as environment variables, the secrets the
  project lists that the store holds (the child's minimal environment of `child_env`, plus these): a command waited for,
  a followed job, and a command of a Docker workspace, where `docker exec` gets `--env NAME` without the value and reads
  it from its own environment, so no value is on a command line. A conversation outside a project gets none.
- **What the model reads**: the names only, in the project's block of the prompt (« Secrets your commands can use, as
  environment variables: … »). In what a command writes, each value is replaced by `[secret: NAME]` before the model
  reads it (the longest value first); the end of a followed job's output is masked the same way when it is read. A
  project chooses its secrets by ticking them in its settings (Projects); the screen sends the list only when a box was
  changed, so saving the instructions never undoes a change made elsewhere.
- **Backup and export**: the backup is an allow-list of files (`backup.py`) and the store is not among them; the
  project export (ADR 0029 point 5) carries the names, never a value. Settings › Security lists the names a project uses
  that the store lacks, with the projects that use them, to be typed again.

## What it does not protect against

- A command can still send a value elsewhere (`curl` to an address, an encoding the mask does not know, the value
  written to a file and read back with the `lire` tool, which is not masked). The mask keeps a value out of the model's
  window by accident; it does not stop a command written to leak it. The screen says so and asks to keep the approval
  of commands on for a project that has secrets; the approval rules, the hardline list and the offline mode still apply.
- The log of a followed job on disk (`followed_jobs/<id>.log`) holds what the command wrote, values included: only the
  end read through Lutin is masked. It is in the data folder, with the conversations.
- Outside Windows the file is in clear for anyone who reads the account's files (a backup of the home folder, an
  administrator).

## Consequences

- `secret_ids` of a project are no longer only kept for team mode: they are the secrets its commands get. Team mode
  (ADR 0028 G-7), still experimental, will read the same store when it is built.
- A value sealed with DPAPI cannot be read after the Windows account changes: the screen shows it as unreadable, to be
  typed again.
- Tested by `tests/test_secret_vault.py` (DPAPI round trip on Windows, 0600 elsewhere, names refused, the mask, a
  command waited for, a followed job, a Docker workspace, the prompt, the backup and the export),
  `tests/test_api_v1_secret_vault.py` (the routes and their rights) and the browser test
  `test_5u2a_a_secret_is_typed_once_then_given_to_a_project_and_never_shown_again`.
