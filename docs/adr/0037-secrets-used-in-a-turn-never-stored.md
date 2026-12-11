# ADR 0037 — A secret seen in a turn is used, never stored, and reported

Status: **accepted** by the maintainer on 2026-12-10 (2.2, step 1b of `docs/v2/PLAN_2_2.md` §3.7). The behaviour was
chosen by the maintainer on 2026-12-10 (multiple-choice questions): the model sees the real value during the turn, the
saved conversation keeps a mark instead, a line in the conversation tells the person, the model is told not to copy the
secret; a secret the person types is masked too; llama.cpp does not keep its cache on disk after a secret. On accepting,
the maintainer added the files attached to a request (decision 3) and kept the other limits as written: older
conversations are masked when next written, never in bulk; the backups of a changed file stay as they are.

## Context

The memory, the notes, the skills, the proposals, the project instructions, the logs, the traces and the outbound
queries already refuse or mask a secret, all through one detector (`secret_detector`, ADR 0023, ADR 0027). A secret read
by a tool was not: `lire` on a `.env`, or a command that prints a key, put the key in the tool's result, and that result
was saved as it was in the conversation (`lutin.db`, its full-text index, the backups made of it, the export), in the
Markdown copy of the work folder (`conversations-lutin/`), and, once the start of a long conversation is summarised, in
its archive (`donnees/archives/<id>.jsonl`). The person was not told.

Where the text of a conversation is written (searched on 2026-12-10, branch `lutin/v2.2`):

| Writer | File | Text it writes |
| --- | --- | --- |
| `store.write` (through `storage.conv_write` and `conv_write_as_is`, and the import) | `donnees/lutin.db` | every message (person, model, tool calls, tool results, thinking), the title, the summary `resume`; the FTS index `search` is built from the same messages |
| `storage.copy_to_work_folder` | `<work folder>/conversations-lutin/*.md` | the conversation as Markdown, when the setting is on |
| `archive.add` (summary of a long start) and `archive.add_result` (a result cut to fit the window) | `donnees/archives/<id>.jsonl` | the removed messages, the whole result |
| `progress_sheet.write` (the `suivi` tool and the automatic lines: latest requests, files touched) | `donnees/suivis/<id>.md` | lines the model or the person's requests give |
| llama.cpp `save_slot` | `<engine folder>/slots/lutin-*.bin` | the engine's cache of the last prompt, tokens included |
| traces, action log, event log sink, observatory, trajectory, `log_event` | `lutin.db`, `donnees/*.log` | already redacted by `secret_detector.redact` |

What reads it back, and so needs no change of its own: the recall of a conversation (`recall.thread_chunks`,
`result_chunks`) and the message search (`session_search`) read the store and the archive; the embeddings keep vectors
keyed by a hash of those passages; the backups and the export copy `lutin.db`.

The turn does not read the store again between two calls of the model: it works on the conversation it holds in memory
(`agent/turn.py`, `agent/loop.py`, `agent/tool_calls.py`), and saves it after each step.

The detector finds a secret by its shape (`sk-…`, `API_KEY=…`, a PEM block). A model that copies the bare value
(« the key is Zq8v… ») into its answer or into a command escapes it: the shape is gone.

## Decision

1. **Values held for the turn.** When a tool's result, or the person's message, holds a secret, its values (six
   characters or more) are held in memory under the conversation (`secret_detector.hold`), and released when the turn
   ends (`agent/turn.turn`, `finally`). While they are held, `secret_detector.find` also finds every bare occurrence of
   them, with the kind first found. Every writer that already redacts through the detector (traces, action log,
   observatory, `log_event`, trajectory, outbound queries) and every writer that refuses a secret (memory, notes, skills,
   proposals) therefore also catches the bare value the model copies during the turn. Nothing of it is written to disk.

2. **Masked when written** (`turn_secrets.mask`). A whole object (a conversation, a list of messages, a text) is
   masked in two passes: the values found anywhere in it (its own secrets with their shape, plus the held values) are
   gathered, then every string is redacted, shapes and bare copies alike, into `[clé masquée : <kind>]` (English:
   `[masked key: <kind>]`). Gathering from the whole object catches a bare copy even after the turn has released its
   values (a write after the turn, a summary made later). The mask is applied:
   - in `store.write`, on a copy: the conversation in memory keeps the real value, so the model still sees it at the
     next step of the same turn; the store, its index, its backups and its export never see it;
   - in `storage.copy_to_work_folder`;
   - in `archive.add` (on the batch of removed messages, so a bare copy in a removed answer goes with the result it
     came from) and in `archive.add_result`;
   - in `progress_sheet.write`.
   Every message is masked, the person's included (maintainer, 2026-12-10): a key typed in a message works for the turn
   and is gone from the saved conversation, as a key read by a tool. The next turn reads the file again, or the person
   gives the key again.

3. **Reported in the conversation.** When a tool's result, the person's message or a file attached to it holds a
   secret, the turn sends a
   notice (`info`, v1 `notice`) right after the result (or before the answer), and keeps the same line on the stored
   message (`alerte_secret`), so the page shows it again when the conversation is reopened, outside the folded result:
   « 🔑 `source` contient ce qui ressemble à : `types`. Utilisé pour ce tour seulement, jamais enregistré (la
   conversation garde « [clé masquée] »). » The source is the tool and its target (`lire · .env`, `executer · …`, the
   target redacted too), « ton message » or « pièce jointe · <name> ». The text of an attached file is read at the
   start of the turn for that: its values are held like the others, so a bare copy the model writes is masked when
   saved; the attached file itself, the person's own, stays as it was (`donnees/pieces/`). One line per source; the
   stored field holds them one per line.

4. **The model is told not to copy it.** In the request only (never in the saved text), the last message of the person
   and each tool result of the current request that carries `alerte_secret` end with an instruction: the value is for
   this turn's action only; never write it in an answer, a note, a file name or a summary; name it by its kind. This is
   the place of the execution directive already (`_step_messages`): what precedes the last question does not move, the
   engine's cache holds.

5. **No engine cache on disk after a secret.** llama.cpp keeps its cache of the last prompt in a file when its server
   stops (`save_slot`). The count of values ever held (`secret_detector.held_total`) is noted when the server starts; if
   it changed, `save_slot` writes nothing and the journal says why (maintainer, 2026-12-10). The cost is the faster
   restart of that long conversation, once.

6. **Labels.** Each kind the detector knows has a French label (« clé OpenAI », « jeton GitHub », « mot de passe »,
   « valeur secrète »…), translated by `i18n`; a test checks that every kind has one.

## What this does not cover

- A file the person asks Lutin to write with the key in it (`ecrire` of a `.env`) is written: that is the request. The
  backup of the earlier version of a file Lutin changes (`donnees/sauvegardes/<turn>/`, undo, ADR 0030) keeps that
  file's content as it was, secrets included: it is a copy of the person's own file, made to give it back, and it is
  purged after 60 days.
- Engines Lutin does not start (Ollama, LM Studio, a remote endpoint) keep their caches as they choose; Ollama keeps
  none on disk.
- The detector finds shapes; a secret without a recognisable shape (a bare password in a file with no name before it)
  is neither found nor masked. That limit is the detector's (ADR 0023).
- The legacy 1.x page (`web/index.html`) shows the live notice but not the stored `alerte_secret`.

## Consequences

- A request such as « use the key in `.secret` to connect » works in its turn: the model reads the file, sees the key,
  passes it to the command it runs.
- The next turn sees `[clé masquée : …]` where the key was, in its own conversation and in the recall. To use the key
  again, it reads the file again. A model that tries to use the mark as a key fails visibly, and the notice explains why.
- Older conversations saved with a secret lose it the next time they are written (the mask applies to the whole
  conversation); until then the export of a trajectory still takes them out, as before. Nothing is rewritten in
  bulk: no data update (the saved format is unchanged; `alerte_secret` is one more
  optional field of a message).
- The detector is no longer without state: it holds the values of the turns in progress. They live in memory only, and
  a turn that ends releases them; values never leave the process.
- Masking runs at every save of a turn (one per step). Measured on 2026-12-10 (work PC, Python 3.14) on ordinary
  text: 229 ms for 195,000 characters with the detector as it was, 25 patterns over the whole text. Each shape now
  names a literal its matches hold (`sk-`, `ghp_`, `eyJ`, `password`…) and runs only on a text that holds one: 23 ms
  for 195,000 characters, 70 ms for 778,000. Tests of the detector feed every shape, including two added for the
  markers (`Bearer` without `Authorization`, `Pwd=`).

## Way back

Remove the calls to `turn_secrets.mask` in `store.write`, `copy_to_work_folder`, `archive.add`, `archive.add_result`
and `progress_sheet.write`, the two calls to `turn_secrets.note` (tool result, person's message), the release at the end
of the turn, the instruction in `_step_messages` and the check in `save_slot`. Conversations saved in between keep their
marks: the values were never stored, so nothing can bring them back.

## Implementation (2.2 step 1b)

- `src/lutin/secret_detector.py`: `hold`, `release`, `held`, `held_total`; `find` also finds held values; the literal
  markers of each shape.
- `src/lutin/turn_secrets.py`: `mask`, `note` (holds the values and returns the notice), `label`, the instruction.
- `src/lutin/store.py`, `storage.py`, `archive.py`, `progress_sheet.py`: the mask at write time.
- `src/lutin/agent/tool_calls.py`, `agent/turn.py` (the person's message and its attached files), `agent/loop.py`, `agent/context.py`: the notice, the release, the
  instruction, the notice's field kept out of the request.
- `src/lutin/llamacpp_engine/llamacpp.py`: no slot saved after a secret.
- `frontend/src/lib/turn.ts`, `types.ts`: the stored notice shown again.
- Tests: `tests/test_turn_secrets.py`.
