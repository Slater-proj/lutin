# ADR 0036 — A project map of derived tables, indexed in the background

Status: **accepted** by the maintainer on 2026-12-10 (2.2, step 1 of `docs/v2/PLAN_2_2.md` §3.6), with the limits,
the trigger and the handling of secrets below as they are.

## Context

A local model with a window of 8k to 32k tokens cannot read a whole project again at each question. The 2.2 plan gives
it a map to consult: a tree of summaries with their sources, a log of decisions, and a recall that also covers the files
of the project's folder. The recall (`recall.py`, tool `rappeler`) is a word index (BM25) kept in memory and rebuilt by
walking `docs/`, `skills/`, the notes and the conversations at each call. That works for documents. It does not scale to
every text file of a code project, and it has no line numbers to send the model back to a precise place.

Past decisions still hold: no memory written behind the person's back by a small model, no extracted link graph
(`docs/modernization/ATOMIC_AGENT.md`, point 5); user data never changed; a schema change goes through a versioned
migration with a backup (`docs/v2/MIGRATION_AND_ROLLBACK.md`); an option is on by default only once it is measured.

## Decision

1. **Derived tables only, in one data update (M-7).** M-7 adds `map_nodes` (the tree of summaries, empty until step
   2), `map_sources` (one row per file the indexer looked at: path, size, mtime, SHA-256, status, chunk count) and
   `map_chunks` (the passages, with their first and last line). Everything is computed from the conversations and the
   files, which are only read. It can be deleted and computed again; nothing in it is the only copy of anything. M-7
   follows the rules of the other migrations: a backup first, one transaction, and the person's agreement on an
   existing database. A new database gets it at once.
2. **Two FTS5 indexes, and a fallback for each.** `map_chunks_words` (`unicode61`, accents ignored) finds words;
   `map_chunks_trigram` (SQLite 3.34 or later) finds part of an identifier (`read_conf` in `read_config_file`). Both
   use external content and are written by hand, never by triggers: a Python without FTS5 must still be able to write
   the chunks. Without trigrams, the word index answers alone (a quoted prefix still finds `read_conf`). Without FTS5,
   a `LIKE` scan of `map_chunks` answers.
3. **The guard of the file tools, not a copy of it.** The indexer runs `tools.search.walk_files` and
   `tools.paths.safe_path` with the project's folder as the root of its thread (`app_context.turn_root`). The ignored
   folders (Lutin's and those of Settings › Tools), links and junctions that lead out, special files, `.git`, Lutin's
   data folder and Windows device names are left out exactly as `lire` leaves them out. Only the project's main folder
   is indexed: the file tools read nothing else.
4. **What is left out besides.** Names that usually hold keys (`.env`, `*.pem`, `id_rsa`...), binary types, a file over
   1 MB (listed, never opened), a file with a NUL byte, and a file in which `secret_detector` finds a secret (listed,
   none of its text stored). The files the recall already reads itself (`CLAUDE.md`, `docs/`, `documents/`, `skills/`,
   `.claude/`) are left to it, so that a passage does not come back twice. At most 5,000 files and 64 MB of text per
   project.
5. **Incremental by fingerprint.** A file whose size and mtime did not change is not opened. One that changed is read
   and hashed; it is cut again only when its hash changed. A file that left the folder leaves the index once a walk
   reached the end, never after a run that stopped.
6. **In the background, resumable, without the model.** `rappeler` starts one run per project in a thread and waits
   for it two seconds at most, then searches what is stored and says that the rest is coming. A run lasts five minutes
   at most. Each file is written in its own transaction, so a run that stops loses nothing and the next one goes on.
   No model is called: the indexing reads files and does not take the GPU lock. The job queue that summaries need
   (idle-only, one job at a time) comes with step 2.
7. **Off by default.** The setting `index_fichiers_projet` (v1 `project_file_index`, Settings › Memory) is off until the
   measure of the map (plan §3.5) says « keep ». When it is off, `rappeler` reads no project file and starts no run.
8. **Data, not instructions.** `rappeler` takes the passages of the project's files and its own passages in turn (equal
   reciprocal ranks), each with its path and lines, so the model can open the file with `lire`. They go through the
   same injection check as the rest of the recall (`prompt_injection`, source « memory »). `rappeler` with `ici=true`
   (this conversation only) never adds them.

## Secrets beyond the index (maintainer, 2026-12-10)

Accepting point 4, the maintainer asked for more than the index: when the person tells the model to use a secret (« use
the key in `.secret` to connect »), the model uses it, but it is never stored; and when Lutin sees a secret, it tells
the person. Today the memory, notes, skills, proposals, project instructions, logs, traces and outbound queries already
refuse or mask a secret, but a secret read by a tool (`lire`, a command's output) is neither reported nor kept out of the
saved conversation. That work is outside the map: it is added to the 2.2 plan as its own step, with its own ADR.

## Consequences

- A question about the project's own files (« where is the pump set up ») finds the passage and its lines without the
  model listing and reading the folder first.
- The database grows with the project's text (64 MB at most per project). That text also enters the backups of the
  data folder, as conversations already do; secrets and key files are not indexed.
- Every 2.1 database must be migrated once more (M-7) for the map to work. Until then nothing changes, and the page
  says that a data update waits, as for M-2 to M-6.
- A 2.1 build that opens a migrated database ignores the new tables (its `user_version` check returns early), as with
  the earlier migrations.

## Way back

Turn the setting off: the index is no longer read nor updated. The tables can be emptied (`project_index.clear`) or
dropped by hand without loss; the files are untouched. Removing the feature means removing `project_index.py`, the two
calls in `recall.recall_tool` and the setting; M-7 stays recorded (its tables are harmless when unused).

## Implementation (2.2 step 1, 2026-12-10)

- `src/lutin/map_store.py`: the tables, the indexes and their fallbacks, `ready()` (M-7 done).
- `src/lutin/schema_migrations.py`: M-7, which reports the indexes made (`map_indexes`).
- `src/lutin/project_index.py`: the walk under the file tools' guard, the cutting into chunks with line numbers, the
  incremental refresh, the background run (`ensure_fresh`, stopped by `app_context.close_parts`), the search (words and
  trigrams merged by reciprocal ranks, the `LIKE` fallback), and what `rappeler` adds.
- `src/lutin/recall.py`: `indexed_by_recall` (what the recall reads itself) and the merge in `recall_tool`.
- Setting: `core.DEFAULT_SETTINGS["index_fichiers_projet"]`, v1 `project_file_index`, a box in Settings › Memory.
- Tests: `tests/test_project_index.py` (M-7, derived data, incremental, guard, exclusions, resumption, caps, fallbacks,
  `rappeler`); each guard checked by a mutation (21 mutations, all caught).
- Not done (later steps): the tree of summaries and its job queue, the tools `carte`, `lire_source`, `decisions`,
  `sous_question`, the Map tab, the measure. The description of `rappeler` is unchanged until then.
