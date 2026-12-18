# ADR 0023 — Durable memory lives in the SQLite store, with a version for every change

Status: **accepted** by the maintainer on 2026-12-18, with point 7 aligned on the import that was built (point 12). He chose option A on
2026-11-19 (`docs/v2/CONFLICTS_AND_DECISIONS.md`, C-01), after a comparison with « Markdown files in Git » and « both kept in sync ».
Requirements: MEMORY-001 to MEMORY-005, MEMORY-017, MEMORY-018, SECURITY-008.

## Context

- **1.0, according to ADR 0017 and the module headers at `3a0e6b9`** (not re-audited):
  - conversations, messages and options are in `donnees/lutin.db`;
  - titles and messages have a full-text index (FTS5);
  - the schema is versioned (`PRAGMA user_version` and a `migrations` table), with a backup first.
- **Elsewhere in 1.0:**
  - the progress sheet of a conversation (ADR 0019);
  - two notes files;
  - recall by words over documents and old conversations;
  - optional embeddings through Ollama.
- **What is missing:**
  - durable facts with a history;
  - scopes (user, project, agent);
  - provenance;
  - restoring a previous value.
- **The Letta source (S4) builds memory on MemFS:** Markdown files with a front matter, one Git repository per scope, a commit per change, and
  worktrees for concurrent writers. What it is valued for:
  - inspection;
  - history and diffs;
  - the author and reason of each change;
  - concurrent writers that lose nothing;
  - portability.
- **Constraints:**
  - no runtime dependency (ADR 0005), and Git is not always installed;
  - one persistence (M §6);
  - no YAML parser in the standard library;
  - SQLite on a local disk only;
  - a secret deleted from a Git repository stays in its history.

## Decision

1. **Durable memory is a set of tables in the store of ADR 0017**, added by the next versioned migration.
   - `memories` holds the current value: id, scope (user, project, agent, shared), kind (fact, preference, decision, lesson, procedure, reference), text, status, confidence, importance, validity, last use, owner.
   - `memory_versions` holds every change: memory id, version number, before, after, author (user, model, agent), source (conversation, mission, import, proposal id), reason, time.
2. **Every write goes through one module**, which writes the version row and the new value in one transaction and emits an event. There is no other way to write memory, and a static test checks it.
3. **FTS5 indexes the text.** The index can be rebuilt from the tables and is never the only copy. Embeddings, when switched on, are a second index, rebuildable and optional.
4. **Restore** writes a new version that equals an old one. History is never rewritten, except to delete for real (point 6).
5. **Concurrent writers** (agents, reflection jobs) write *drafts*. A draft is merged by code in a transaction; a contradiction with the current value is raised as a proposal (ADR 0024), never merged silently.
6. **Deleting for real** (a secret written by mistake, a request of the user) removes the rows and their versions, then runs `VACUUM`. The memory centre says that this cannot be undone.
7. **Export:** one Markdown file per scope, each entry with a simple front matter (`key: value`, no YAML features). The user may commit it to Git; Lutin never needs Git. Import is a separate step: a sealed bundle, read as a dry run first, then brought in at once, where a memory that differs from one here is a conflict reported and never overwritten (point 12). The maintainer chose this over « each entry as a proposal » on 2026-12-18: a large import stays one decision, and nothing here is lost.
8. **Secrets** are refused at write time by the same detector as the traces. A memory may refer to a secret id, never contain a secret.
9. **Metadata is validated at the write path** (`memory_metadata`, MEMORY-005). The schema checks scope, kind, status, project, confidence (0 to 1), importance (whole number, 0 to 10), validity and last use (ISO dates or empty) and owner agent. The provenance of a memory (its author and its source) is the first row of `memory_versions`: a new memory without a known author and a source is refused with a clear error, before the duplicate check. Memories written before the rule with an empty source are reported (`without_provenance`), never rewritten. What a model or an agent says about its own memory is never taken as exact: its confidence is capped at 0.8 (0.8 when it gives none) and its importance is not kept, so a generated note never outranks the person's decisions in the core. A person's values are kept as given. No migration: every column already exists.
10. **Duplicates and contradictions are found by rules and never merged** (`memory_hygiene`, MEMORY-006). A finding is a proposal the person reads (a duplicate names the note to keep, a contradiction names none); what follows is an ordinary versioned change. The proposals of ADR 0024 create memories, so they are not used for this; the limits (two languages, one sentence per note, listed verbs) are in the module header.
11. **The memory doctor diagnoses without a model and reorganises only on request** (`memory_doctor`, `/api/v1/memory-doctor`, MEMORY-016). The diagnosis (size, duplicates, contradictions, broken references, notes never recalled, validity ended, always-loaded tokens) is read with the session. Running its plan (forget the copies of a duplicate, a note whose validity ended, never an important note) is for the configurator, takes a backup of every memory and version first (`sauvegardes/memoire-*.json`, with a hash), supports a dry run with a diff, and is undone by a rollback that adds versions (no history is rewritten, a memory written later is not touched). The last use of a note is recorded when the model recalls it (`last_used`, no version): age alone never makes a note unused or stale for an important one.
12. **Portability: one JSON bundle per scope and project** (`memory_portability`, `/api/v1/memory-export` and `/memory-import`, MEMORY-018). The export holds the memories of one project (or the person's own), the forgotten ones too, each with its whole history, and a SHA-256 hash. A text, or any version of it, that holds a secret is left out and counted; the bundle holds no folder, instruction or setting of the project. The hash does not depend on how a number is written (a file saved through JavaScript turns `1.0` into `1`): integral floats are hashed as integers, and a bundle sealed before that is still accepted. A bundle made by this version that holds an integral float does not verify in an earlier Lutin, which hashes the number as written. The import is a dry run until the request says otherwise, checks the hash, then each memory (columns, metadata, no secret, a provenance, a complete history); a memory here that is identical is left, one that differs is a conflict reported with who is newer and never overwritten, the rest comes in with its versions as written (one transaction, `memory_store.import_records`). The same text under another id is flagged, not merged. Nothing is synchronised: the bundle is a file the person carries. This is the « export first » of the markdown export of point 7; the Markdown notes file (`MEMOIRE.md`) stays the export of the user scope for 1.x. Not done: a conflict resolved from the page, a synchronisation, an import as proposals.

## Not chosen

- **Markdown files in Git as the source of truth.** It needs Git, adds a second persistence beside ADR 0017, needs an index anyway for search, merges text and not facts, and keeps deleted secrets in history.
- **Both kept in sync.** Two sources of truth that can disagree, and the heaviest maintenance.
- **A vector database.** It would be a dependency, and a vector index is never the only copy of knowledge (S4 §18.2).

## Consequences

- The memory centre (UI-002) reads these tables: history, diff, restore, provenance.
- Reflection and learning (ADR 0024) only produce proposals that this module applies once they are validated.
- Data must stay on a local disk, as for conversations. The network-share warning of 1.0 applies.

## Tests

- A write creates one version, a restore creates another, and the history is complete.
- Dropping the FTS index and rebuilding it gives the same results.
- Two concurrent writers lose nothing, and a contradiction becomes a proposal.
- A text that contains a key is refused.
- A real deletion leaves no trace after `VACUUM`.
- Export then import round trip.
- Strict offline mode: no call when embeddings are off; a local embedding model only when on.
- The migration on data written by 1.0, then a restore of the backup under 1.0.

## Way back

The tables are new and nothing in 1.0 reads them. Leaving the feature off keeps the 1.0 behaviour, and the migration's backup restores the 1.0 database.
