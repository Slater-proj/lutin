# Lutin 3.0 — migration from 2.2

> **Design page, phase 0**, written on 2026-12-19 and kept up to date. **State on 2026-12-24**: 3.0 adds no migration to the
> database (what M-8 to M-12 planned lives in files of its own, or needs none: M-10). The only change to the data of
> 2.2 is S-1, when the person asks. It follows the rules of the 2.x migrations (`docs/v2/MIGRATION_AND_ROLLBACK.md`, `src/lutin/schema_migrations.py`)
> and the mission's rule: versioned, reversible, with a backup, never an automatic deletion of data.

## 1. What 2.2 gives

- **One database**, `donnees/lutin.db`, migrated M-2 to M-7 by `schema_migrations.py`. Each migration is additive, raises
  `PRAGMA user_version` by one, writes its row in `migrations` in the same transaction, and runs only after a zip backup
  read back to check it (`sauvegardes/avant-v2-<names>-<date>.zip`) and with the person's agreement (page, `lutin serve
  --migrate`, or `migration_auto` for Docker). An older build opens a newer database and ignores what it does not know.
  A data folder on a network share is not migrated.
- **Settings and side files in JSON** in the data folder: `reglages.json` and the configuration, `moteurs.json` (engines,
  with the key of the generic `openai` engine in clear), `mcp.json`, `github.json`, `recherche.json`,
  `addons/secrets.json`, `secret_vault.json` (DPAPI on Windows, plain 0600 elsewhere), `noeud.json`, `prompts/`,
  `observatoire.jsonl`, `journal-actions.jsonl`, `sorties.jsonl` (audit E7, E14).

## 2. What 3.0 changes

| # | Change | Kind | Needs |
|---|---|---|---|
| M-8 | **Built without a migration**: the agent profiles are files, `agent_profiles.py`. New table `agent_profiles`, with an `owner` column (D-8). The budget and the spending were **built without a migration** (2026-12-23): `online_budget.json`, `online_spending.json` and `online_prices.json` | additive, in `lutin.db` | the usual backup; 2.2 ignores them |
| M-9 | **Built without a migration** (2026-12-23). Answer stamp: `sent_to` (the line of the log, provider, model, place, host), a field of the stored message, only on an answer that came from elsewhere | additive, in the JSON of the message | 2.2 ignores the field |
| M-10 | **Not needed** (roadmap C.3). The decisions and the changed files of the map are read from what is already kept (memories, undoable requests), and the drawing is fast enough without a stored layout: no table, nothing to move | none | none |
| M-11 | **Built without a migration** (2026-12-24), smaller than planned: `recall_cache.db`, a file of its own, keeps what the recall cut and counted of the documents and conversations, so that the first recall after a start does not read them all again (made-up data on the work machine: 300 conversations 1.2 s then 0.2 s, same index; on a busy machine, 2,000 conversations 19.5 s then 3.0 s). Derived data: not in the backups, deleted at any time, left by a deleted conversation at once. `map_chunks` and `vectors` stay as they are. Planned: One chunk table with words, trigrams and vectors for memory and project files (audit E7) | additive; old indexes kept until the new one is complete, then left unused (never dropped by a migration) | rebuilt in the background, the old path answering meanwhile |
| S-1 | **Secrets into one encrypted store** (D-6): the values of `secret_vault.json`, `addons/secrets.json`, `mcp.json` (environment values and headers), `github.json`, `recherche.json`, `moteurs.json` (its keys), `notifications.json` and `machines.json` (both missed by the audit) move into the new store; each file keeps the secret's **name** where the value was | **not additive**: it rewrites JSON files | its own backup and rollback, below |
| M-12 | **Built without a migration**: `outbound_policy.json`, `model_trust.json`, the measures and the limits of the models in files of their own. Hybrid and engine records (2026-12-22 answers): `consent_grants` (project, provider, granted at, revoked at), `machine_measures` (machine, model, quant, engine and version, pp / tg / TTFT cold and warm, cache hit rate, VRAM and RAM peaks), `model_settings` (trust per model, ADR 0059; saved context), each with `owner` | additive, in `lutin.db` | 2.2 ignores them |
| S-2 | Settings for providers, router, budgets, the default mode, **the memory reserve** chosen at first launch and the hybrid preset | additive keys in the settings JSON, with defaults equal to 2.2's behaviour (local only, router off, no hybrid proposal until a provider exists) | none |
| S-3 | **Outbound log**: an append-only JSONL file per month in the data folder, and the redacted payloads beside it, purgeable from the Log screen (ADR 0057). **Built** (2026-12-23): `outbound/<year>-<month>.jsonl`, `outbound/payloads/`; and `outbound_policy.json`, what each project lets leave, closed by default | new files | none; 2.2 ignores them |

Those of M-8 to M-11 that are still to build are database migrations of the existing kind, numbered after M-7, written in `schema_migrations.py` with
their tests on data written by 2.2.0 (the pattern of `tests/test_migration_m4.py` and `test_migration_m5.py`).

## 3. The store of secrets (S-1)

S-1 is the only step that is not additive, and the one where a mistake loses access to an account. It runs:

1. **Only with the person's agreement**, on the page (Settings › Security) or with `lutin secrets migrate`, never at
   start, even when `migration_auto` is set (ADR 0061).
2. **After a backup of the files it will touch**, in a zip of its own, encrypted with the new store's key (the backup
   must not become the new place where secrets sit in clear).
3. **Value by value, checked**: each value is written in the store, read back and compared before its file is changed;
   a file is changed only when all of its values are in the store; an interrupted run is resumed from the journal.
4. **With a report**: how many secrets moved, from which files, and what the person must do after a restore on another
   machine (the store's key is bound to this account and machine, ADR 0046's rule kept: a backup or an export never
   carries a value, only names).

**Rollback to 2.2**: 2.2 cannot read the encrypted store. The maintainer chose (2026-12-19,
[ROADMAP_V3.md](ROADMAP_V3.md) §5, answer 1) to **rewrite the files at once**: no secret stays in clear; a return to 2.2
asks the person to type the keys again, and the screen of S-1 says so before it runs. `lutin secrets
undo` was added in B.3: it writes the values back in the files as 2.2 kept them, so that the trial can be reversed; the
encrypted zip gives the files back as they were (`lutin secrets restore`).

## 4. Backup, rollback, diagnosis

- **Before any 3.0 migration**: the zip of `schema_migrations.backup` (database and conversations as JSON), named
  `avant-v3-<names>-<date>.zip`; for S-1 the encrypted zip above.
- **Rollback of the program**: 2.2 opens a database migrated by 3.0 (M-8 to M-11 are additive and `store._schema` returns
  when `user_version` is higher). What 3.0 added is ignored. What 2.2 writes meanwhile does not fill the 3.0 columns; on
  the return to 3.0, a check fills what it can (the answer stamp stays empty for those rows, and says "unknown").
- **Rollback of the data**: restore the `avant-v3` zip with the existing restore (`backup.py`: allow-list, a
  before-restore zip, full check of the archive first).
- **Diagnosis after migration** (`lutin doctor` checks the database, and since 2026-12-24 the store of secrets: how many read
  back, how many wait): planned as a 3.0 section with database integrity
  (`PRAGMA integrity_check`), counts of conversations, messages, memories and projects before and after, each secret
  name present in the store and readable, the chunk index complete or still building.

## 5. Proof before the migration step (roadmap G.1)

**`python tools/try_migration.py`** (2026-12-24) does the trial: Lutin closed, it copies the data into a temporary folder,
runs on the copy what waits and S-1, compares every row and every secret, goes back, compares again, says that the
original did not move and deletes the copy. It prints counts, never a text or a secret, and starts no server: a scheduled
task or an add-on would run for real. Tried on data written by the code of 2.2.0 (120 conversations, 30 memories, 3
secrets, made up): passed; and 2.2.0 then read the database 3.0 had written in, new conversation and new memory included.
**Left**: the same on a real copy, by the maintainer.

- A **real copy of 2.2 data** (conversations, memory, projects, settings, secrets) migrated, read back with no loss, and
  the rollback tried, by the maintainer on their machine; the result noted with the machine and the data size, never the
  data itself.
- Automatic tests on data written by 2.2.0 for each of M-8 to M-11 and S-1: interrupted migration leaves the data as
  before; a second run changes nothing; 2.2 opens the migrated database.
- No test, fixture or log carries a real key (D-21): the tests of S-1 use made-up values.
