# Lutin V2 — migration and rollback

V2 study 7, first draft, written on 2026-12-01 on `lutin/v2.0` (base `21858d5`). It says how the data of a 1.x installation becomes V2 data,
how it is saved first, and how a person goes back to 1.x. Facts about 1.x name their file. Built so far: the framework (`schema_migrations`), M-2
(V2 F-6, 2026-12-04), M-3 (V2 L-1, 2026-12-04), M-4 (V2 phase 3, 2026-12-04), M-5 (V2 P-7, 2026-12-05), M-6 (V2 A-1, 2026-12-05) and M-7 (2.2, the project map, 2026-12-10).
M-5 was planned for the skills of phase 4; the vectors of P-7 took the number on 2026-12-05 (a migration already built is never changed
afterwards: a database at version 4 would never get a table added to M-4), and the skills migration became M-6.

## 1. Rules

1. **Never without a backup.** Each migration writes a backup of what it reads before it changes anything, in the data folder
   (`sauvegardes/`, as the 0.x import does: `avant-import-*.zip`), and refuses to start when the backup fails.
2. **Additive.** A migration adds tables and columns; it never drops or rewrites a 1.x table. Old JSON files are read, then left in place,
   renamed only with a `.v1` suffix after one release in which both are read.
3. **Versioned and recorded.** Each migration raises `PRAGMA user_version` by one and writes a row in the existing `migrations` table
   (`store`: name, done_at, report). It runs once, in one transaction per table, and can be re-run on an interrupted state.
4. **Explicit for the person.** The first start of a V2 build lists what will move and asks; a refusal keeps 1.x behaviour, with the V2 features
   that need the migration greyed out. A headless start (`lutin serve`, Docker) migrates only with `--migrate` or the setting.
5. **Local disk only.** A data folder on a network share (`store.on_network_share`) is not migrated: Lutin says why and how to move it.
6. **Tested on shapes, never on the user's data.** Tests build 1.x data with the 1.x code paths (fixtures), migrate a copy, compare.

## 2. What 1.x has (at `21858d5`)

| Data | Where | Owner module |
|---|---|---|
| Conversations, messages, options, search index | `donnees/lutin.db`, schema version 1, WAL | `store` |
| Missions | `donnees/missions.json`: id, nom, texte, etat (`en_cours`, `pause`, `bloquee`, `terminee`), autonome, auto_ecriture, auto_commandes, duree_h, tours, erreurs, conv, travail, journal, bilan, cahier | `mission` |
| Scheduled tasks | `donnees/planifie.json`: id, nom, prompt, heure, jours, actif, travail, notifier, derniere_exec, derniere_etat, derniere_conv, historique | `scheduled_tasks` |
| Background jobs | `donnees/fond/travaux.json` (results in `fond/<id>/`): id, nom, consigne, dossier, motifs, etat (`attente`, `en_cours`, `a_valider`, `termine`, `erreur`), total, done, debut, fin, regulier, intervalle_h, pause | `background_jobs` |
| Durable notes | `memoire/MEMOIRE.md` (notes section, last 40 lines) and `CONTEXTE.md` | `storage` |
| Skills | skills folder; `skills_origine.json` for skills shared by a paired machine | `storage`, `third_party_skills`, `machines/sharing` |
| Progress sheets | `donnees/suivis/<conversation>.md` | `progress_sheet` |
| Work folders | settings (`config.json`), one active at a time | `workspaces`, `workspace_manager` |
| Action log, observatory | `journal-actions.jsonl`, `observatoire.jsonl` | `action_log`, `observatory` |
| Settings, secrets, devices | JSON files (`reglages.json`, `secrets.json`, `machines.json`, ...) | various |

## 3. The next schema, migration by migration

One migration per phase, in the order of the phases, so that a release only carries what its features need.

| # | `user_version` | Phase | Adds | Reads from 1.x | ADR |
|---|---|---|---|---|---|
| M-2 | 2 | 1 | `events` (id, type, version, time, conversation, seq, task, workspace, correlation, category, duration, level, payload); unique (conversation, seq). **Built** | nothing (events start empty) | 0027 |
| M-3 | 3 | 2 | `tasks`, `task_events` (the checkpoints of ADR 0030 stay files: `sauvegardes/<turn>/`) | `missions.json`, `planifie.json`, `travaux.json` | 0025, 0030 |
| M-4 | 4 | 3 | `projects`, `project_folders`; `memories`, `memory_versions` and their FTS5 index; column `project` on `conversations` | work folders in `config.json`; notes of `MEMOIRE.md` (`CONTEXTE.md` stays the global instructions, read at run time). **Built** | 0023, 0029 |
| M-5 | 5 | 3 | `vectors` (source, key, model, vector): the meaning search's vectors, one index for the conversations and the notes. **Built** | `donnees/embeddings/*.json` (read, never written or removed; in the backup) | 0023 |
| M-6 | 6 | 4 | `proposals` (kind, target, change, evidence, origin, confidence, job, status, who decided, result), `skill_versions` (skill, version, text, author, source, time). **Built** | nothing: a skill's first version is recorded the first time it changes through the gate (A-2), so the skills folder is not read at migration time | 0024 |
| M-7 | 7 | 2.2 | `map_nodes` (the tree of summaries, empty until step 2), `map_sources` (the files of a project's folder: path, size, mtime, SHA-256, status), `map_chunks` (their passages with first and last line) and two FTS5 indexes (words; trigrams when SQLite is 3.34 or later). Derived data only. **Built** | nothing: the index is computed later from the files, which are only read | 0036 |

Not migrated: progress sheets (they stay files, ADR 0032 keeps them as the plan), settings and secrets (JSON, unchanged), the action log and
the observatory (their old files stay readable; new entries are events).

### M-3, the task migration (the sensitive one)

| 1.x | Becomes | Notes |
|---|---|---|
| mission `en_cours` | task kind `mission`, state `paused`, reason « migrated, resume to continue » | Never resumed automatically after a migration: the person resumes it |
| mission `pause` / `bloquee` / `terminee` | `paused` / `blocked` / `completed` | `journal` → `task_events`; `bilan` → result |
| mission `autonome`, `auto_ecriture`, `auto_commandes` | task fields, shown on the task | SECURITY-014: the right is visible and can be removed |
| scheduled task | task kind `scheduled`, its trigger (heure, jours), `historique` → `task_events` | Stays read-only (unchanged rule) |
| background job `attente` / `en_cours` | kind `job`, state `paused` | Same rule as missions: resumed by the person |
| background job `a_valider` / `termine` / `erreur` | `waiting_approval` / `completed` / `failed` | Results kept |
| `travail` (work folder) | the project made from that folder by M-4 | M-3 keeps the folder id; M-4 links it |

During the release that carries M-3, the screens read the table, and the three JSON files are still written **in parallel** (dual write) so that
going back to 1.x shows the same missions, tasks and jobs. The release after stops the dual write and renames the files `.v1`.

### M-4, memory and projects

- Each note line of `MEMOIRE.md` becomes a memory (scope user, kind fact, author « import », source « MEMOIRE.md ») with a first version and
  an entry in the FTS5 index `memories_fts`. A note that holds a secret (the detector of the traces) is not copied: it stays in the file and in
  the backup, and the report counts it (`secrets_skipped`). The file is not changed by the migration; from P-2 on it is **written as an
  export** of the user scope at each change, so 1.x still reads current notes. The first export rewrites the file from the store with only the 40 most recent notes: a 1.x note that holds a secret (not in the store) or lies beyond
  that cap leaves the file (the secret one stays only in the backup zip, the older one also in the store). A change of the file made outside Lutin, by 1.x started again for instance, is taken back as versions before
  the next write (`memory_store.absorb`). `CONTEXTE.md` is not copied: it stays the global
  instructions, read at run time like a project's `AGENTS.md`.
- The backup also holds `memoire/MEMOIRE.md`, `memoire/CONTEXTE.md` and `config.json`, which are outside the data folder.
- Each work folder of `config.json` becomes a project with the same id and its folder as the main one, with its conversations
  (`conversations.project`, from the `travail` each conversation kept); a conversation without a folder, or whose folder is gone, has no
  project. « No project » stays possible. 1.x writes conversations with an upsert that names its columns, so it keeps the link it does
  not know; a conversation 1.x creates has no project (`tests/test_migration_m4.py`).
- A project's `AGENTS.md` is read at run time, never copied into the database.

## 4. Backups

| When | What | Where |
|---|---|---|
| Before each migration | `lutin.db` (with `store.export_database`), the JSON files that migration reads, `MEMOIRE.md` | `sauvegardes/avant-v2-M<n>-<date>.zip` |
| On demand, as in 1.x | the `backup` archive (configuration, settings, conversations, action log, memory) | where the person chooses |
| V2 addition to the archive | the new tables are inside `lutin.db`, so the archive already holds them; the checkpoints are file backups of the data folder, not in the archive (as in 1.x) | same |

`backup.restore` keeps its rules (verify first, keep the previous state, never leave the folders). It learns one more: an archive from a
newer schema is refused by an older build with a clear message, instead of being half read.

## 5. Going back to 1.x

| After | Going back to 1.x | What the person sees |
|---|---|---|
| M-2 | Install 1.x again; nothing to do | 1.x opens the database: `store._schema` returns when `user_version` is higher, and ignores the new tables. Events are not shown; the events of a conversation 1.x deletes stay until V2 sweeps them (a day later). Tested with the store of the `v1.2.0` tag (`tests/fixtures/lutin_v1_2_0`, `tests/test_schema_migrations.py`) |
| M-3 (dual-write release) | Install 1.x again | Missions, scheduled tasks and jobs are those of the JSON files, kept up to date by the dual write |
| M-3 (later releases) | Restore `avant-v2-M3-*.zip`, or run a new `lutin migrate --export-v1` (to build: it writes the JSON files from the table) | Work done after the dual-write release appears only with the export |
| M-4 | Install 1.x again | Notes: `MEMOIRE.md` is the export, current. Work folders unchanged in `config.json`. Projects, versions and scopes are not shown |
| M-5 | Install 1.x again | The meaning search reads its JSON files again, as M-5 left them: vectors computed since are computed again (a vector is a cache, never the only copy of anything) |
| M-6 | Install 1.x again | Skills folder as last validated; proposals not shown |
| M-7 | Install 1.x or 2.1 again; nothing to do | The map tables are ignored; they hold derived data only and can be dropped |

A 1.x build that meets a database of a newer V2 version therefore keeps working on what it knows. This must be **tested**: a test opens a
migrated database with the 1.x code of the `v1.2.0` tag (checked out in a temporary folder) and reads conversations, missions and notes.

## 6. Compatibility matrix

Each cell says how it is checked: **executed** (a test runs it), **simulated** (fake engine or fixture), **not available** here.

| Case | Windows | Linux | Docker | Notes |
|---|---|---|---|---|
| Fresh install of V2 | executed (local) | executed (CI) | executed (CI only) | |
| 1.2.x → V2, migrations M-2 to M-6 | executed on fixtures | executed on fixtures (CI) | executed (CI only) | Real user data never used |
| V2 → 1.2.x after each migration | executed (test with the `v1.2.0` code) | executed (CI) | not available | |
| Interrupted migration, then restart | simulated (killed process in a test) | simulated | not available | |
| Data folder on a network share | executed (`on_network_share` tests) | executed | not available | Refused, never migrated |
| Archive from V2 restored by 1.x | executed | executed | not available | Refused with a message |
| Paired machines with mixed 1.x and V2 | simulated (two servers in a test) | simulated | not available | The machine protocol keeps its version field |

## 7. Decided questions

Both answered by the maintainer on 2026-12-01 as proposed below.

1. Dual write of the three JSON files for one release: worth its cost, or is « restore the backup » enough? Proposed: dual write, since a
   missed mission is the loss a person notices most.
2. Should a headless start migrate by default? Proposed: no, it needs `--migrate` or the setting, and the page says a migration is waiting.
