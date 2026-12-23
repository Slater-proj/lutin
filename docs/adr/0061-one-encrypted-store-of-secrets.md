# ADR 0061: one encrypted store of secrets

Status: **accepted** on 2026-12-23 (3.0, B.3). The maintainer asked for one encrypted store (D-6), chose `cryptography`
([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.2 #3) and, for the migration, that no value stays in clear (§5, answer 1). The
choices below are this ADR's. It replaces how [ADR 0046](0046-a-store-of-secrets.md) keeps a value; its names, rights,
use and masking stand.

## Context

2.2 keeps secrets in eight files of the data folder, and only the first is sealed, on Windows alone. The audit
([AUDIT_V2.md](../v3/AUDIT_V2.md) §E14) had found six; `notifications.json` and `machines.json` were missed.

| File | What it holds |
|---|---|
| `secret_vault.json` | the secrets the projects use |
| `addons_data/secrets.json` | the tokens of the add-ons |
| `mcp.json` | the environment values and the headers of the connectors |
| `github.json` | the GitHub token |
| `recherche.json` | the keys of the search providers |
| `moteurs.json` | the key of an outside engine, and the one Lutin draws for its own server |
| `notifications.json` | the tokens and webhook addresses of the channels |
| `machines.json` | the tokens of the paired machines |

## Decision

- **One file**, `sealed_secrets.json`, written by `lutin.sealed_store`. A new file: 2.2 never opens it, so a return to 2.2
  cannot damage it. Each value is sealed with AES-256-GCM under a random nonce, and bound to the store and to its own
  name, so a box moved to another name does not open.
- **One key per store**, drawn at random, held by the first of these that applies:

  | Kind | When | What protects it |
  |---|---|---|
  | `password` | the person sets a password, or `LUTIN_SECRETS_PASSWORD` / `LUTIN_SECRETS_PASSWORD_FILE` is given at start (server, Docker secret) | scrypt (N = 2^17, r = 8, p = 1) |
  | `dpapi` | Windows | the Windows account |
  | `keychain` | macOS | the login keychain, through `/usr/bin/security` |
  | `secret_service` | a Linux desktop where `secret-tool` answers | the session keyring |
  | `file` | anywhere else | nothing but the rights of a file beside the store (0600): the screen says so and offers a password |

  The last row is no worse than 2.2, and says what it is. Refusing to keep a secret there would have broken every server.
- **The other files keep a mark** (`lutin-secret:<name>`) where the value was. A mark counts only at its own place: the
  name is computed from the place, never read from the mark, so a value typed as `lutin-secret:github/token` in a
  connector gives nothing.
- **When a value cannot be opened** (locked store, another account, another machine) it reads as absent, and saving the
  file for another reason keeps the mark. A new value is refused while the store is locked. A damaged store is never
  overwritten.
- **A new installation** uses the store from its first secret. **An installation that holds 2.2 secrets changes nothing**
  until the person runs the migration S-1: until then every file is read and written as 2.2 does.
- **S-1 is always asked for**, on the screen or with `lutin secrets migrate`, even with `migration_auto`: it is the one
  step that is not additive. It writes an encrypted zip of the files first, puts every value in the store and reads it
  back from the disk, and only then rewrites the files. Interrupted, it is run again and finishes.
- **`lutin secrets undo <zip>`** puts the 2.2 files back from that zip. The maintainer's answer was to type the keys again
  after a return to 2.2; the zip exists anyway, and this makes the trial of the migration reversible. It works only
  where the store opens.
- **`cryptography` sits behind `lutin.sealed_store`** alone (ADR 0053, rule 8). When it cannot be imported, Lutin starts
  and works as 2.2 did, and says it.

## The dependency

`cryptography` (PyCA; Apache-2.0 or BSD-3-Clause) with `cffi` (MIT-0) and `pycparser` (BSD-3-Clause). Alternatives: AES
written by hand, never; DPAPI for each value, Windows only; `keyring`, one more package for what two system programs do.
Wheels exist for Windows x64 and arm64, Linux glibc and musl, and macOS arm64. **There is none for Intel Macs** since
version 51: Lutin is not tried there, and installing it would need a compiler.

## What it does not protect against

What ADR 0046 says still holds: a command given a secret can leak it. Besides, a program running under the same account
can ask the system for the key as Lutin does; the password kind is the only one that resists it, while Lutin is stopped.
Copies of the 2.2 files made before the migration (a copy of the data folder, a system backup) still hold the values.

## Way back

`lutin secrets undo`, or type the keys again in 2.2. In the code, the eight files go through two functions
(`secret_files.opened`, `secret_files.sealed`): making them return what they are given is 2.2's behaviour.
