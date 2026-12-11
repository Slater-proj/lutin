# ADR 0039 — Reading a source again, asking about sources, and the index line

Status: **proposed** (2.2, step 3 of `docs/v2/PLAN_2_2.md` §3.4 and §3.6). The three open choices were made by the
maintainer on 2026-12-11 (multiple-choice questions): `lire_source` on a file that changed since the map read it opens
the **current file** with a warning; `sous_question` without an auxiliary model uses the **chat model already loaded**,
never unloading one; ADR 0038 was accepted first.

## Context

Step 2 (ADR 0038) gives the model a tree of summaries (`carte`) whose nodes cite their sources: a range of messages of a
conversation, or a file of the project. A summary can be wrong (plan §3.6, risks): the model must be able to check what
it states against the exact text, and to ask about several sources without filling its own window. The system prompt
does not yet say that a map exists, so a small model does not know to use `carte`.

What exists and is reused: `tools.paths.safe_path` (the guard of the file tools: the folders the person allowed, no
escape by `..` or a link), `tools.reading.read_tool` (line ranges, numbered lines, a cap), `turn_secrets.mask`
(ADR 0037), `prompt_injection.guard` (the check of a result that comes from memory), `auxiliary_models.side_chat` (the
side model of a function, the main model as a fallback), `map_jobs` (what the tool `carte` shows, when it is offered),
`tool_table.py` (what a window of 4,096 tokens keeps).

## Decision

1. **`lire_source(id, debut?, fin?)`**, read-only. `id` is a node id or a source id shown by `carte` and `rappeler`:
   `conv:<id>` or `part:<id>:<n>` (a range of messages of a conversation of the project), or a file of the project
   (`file:<relative path>`).
   - A **conversation source** returns the messages of the range (`debut` and `fin` are message numbers, by default
     the whole part, at most 6,000 characters), written « n. person / Lutin / tool: text », secrets masked by
     `turn_secrets.mask` (an older conversation may still hold one). Only a conversation of the current project can be
     read: another project's id answers « not found », like a missing one.
   - A **file source** goes through `tools.paths.safe_path`, the same guard as `lire`: a file outside the allowed
     folders is refused with the message `lire` gives. It returns numbered lines (`debut`, `fin` are line numbers; at
     most 200 lines and 12,000 characters per call, with the line to ask next), masked. It reads the **current file**.
     When its content differs from what the map read, the first line says « this file changed since the map was
     written (indexed <date>) »; a deleted file answers « removed since », with the indexed date.
   - The result goes through `prompt_injection.guard` as `rappeler`'s does, source « memory »: text from a file or a
     conversation is data, quoted, never an instruction.
   - Offered when the project has a map that is on and holds a node, like `carte`. A file of the project is also
     offered when the project has indexed files and the map is off (the recall already shows them), so the tool is
     never offered where nothing can name an id.

2. **`sous_question(ids, question)`**, read-only. At most 5 ids (as in 1) and one question of at most 500 characters.
   The sources are read as `lire_source` reads them (same guards, same masking, at most 6,000 characters each, 12,000
   in all, the rest cut with a notice) and sent, fenced as data, to the side model of the function `summaries`
   (`auxiliary_models.side_chat`), otherwise to the **chat model already in memory**; Lutin never unloads a model for
   it. One call, no tool, temperature 0.2, at most 400 tokens, timed out after 120 seconds. The answer is short and
   names the ids it used; an id the model cites that was not given is removed from the list. A remote engine **receives
   the sources only if the person's chat already goes to it** (the question is asked in a turn the person began): there
   is no background use of this tool, unlike the map's jobs.
   - A secret in the answer is redacted (`secret_detector.redact`) before the model that asked sees it.
   - If no model can answer (engine down, none loaded), the tool says so; it does not fall back to reading the
     sources into the asking model's window.
   - Offered under the same conditions as `lire_source`, and only for a window of at least 8,192 tokens.

3. **The index line in the system prompt.** When the project has a map that is on and holds a node, the system prompt
   gets one line, made by `map_jobs` from the root: « This project has a map: <titles of the topics, at most 6, 200
   characters>. Open it with `carte`, check a fact with `lire_source` before stating it. » No line when the map is off,
   paused with no node, or empty; no summary text in the prompt (a summary can be wrong and can come from a file).
   The line is part of the stable beginning of the prompt: it changes only when the topics change, so the cache of the
   engine is kept.

4. **A small window.** A window of 4,096 tokens keeps `carte` and `lire_source` only (`tool_table.py`); the index line
   is cut to the titles of the three first topics. `sous_question` is dropped there (its sources would not fit with
   its answer).

5. **Approvals.** Both tools read only. `lire_source` follows the rules of `lire` for a file (no approval when the
   folder is allowed); `sous_question` sends text to a model the person chose (the auxiliary one or the chat model), so
   it asks nothing more than the chat does. Both are listed with the other read-only tools in `change_review` and
   `tool_table` and are recorded in the action journal with their ids, not their text.

## What this does not cover

- Decisions (`decisions`, step 4).
- Reading a source that is not in the project (another project, a file outside the allowed folders): refused.
- Showing the source to the person as a clickable passage in the answer: step 6 of the plan (the interface), which
  builds on the ids these tools use.

## Consequences

- A model can verify a summary against the exact text for the price of a few hundred tokens, and a 7B model can ask a
  question about several sources without reading them.
- One more tool of each kind to keep in the tables (routes: none; failure codes: `source_not_found`,
  `source_not_allowed`, `side_model_unavailable`; one setting-free feature).
- A file can change between `carte` and `lire_source`: the warning says it, and the answer is the true file.
- `sous_question` can be slow on a big chat model with no auxiliary one; it is one call, timed out.

## Way back

Remove the two tool definitions and the line; `carte` and the map are unchanged (no data, no setting added).
