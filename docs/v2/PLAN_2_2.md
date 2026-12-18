# Lutin 2.2 plan: a project map, then code and media tools

Status: written on 2026-12-10 as a proposal after desk research. The project map (section 3) is **built on `lutin/v2.2`**, steps 1
to 8 (§3.6); only the default of step 5 waits for the maintainer's measuring run on a real model. The code tools (section 4) and the
media tools (section 5) remain proposals for the versions after 2.2. The maintainer chose the project map as the first piece of work
after 2.1.0.

The aim: a local model should not need the person to repeat context, nor read a whole project again, to know what was said,
decided and written. It should *consult* a map of the project and search it as often as it needs, so that a 7B–30B model
with an 8k–32k window behaves as if it had a much larger context. The same idea, applied to code and to media, is to give
the model small task-level tools and let specialised programs do the heavy work.

The rules of the project still hold: no runtime dependency (`dependencies = []`), hermetic tests, every route declared in
the api_v1 table, the interface on localhost only, user data never changed, and an option is kept only when measured
(the E-5 rule of `PROGRESS.md`).

## 1. What Lutin already has

Lutin is further along than most of the tools surveyed. Planning must start from what exists:

- **Memory in SQLite:**
  - `memory_store.py` holds memories with a scope (user, project, agent, shared), a kind (fact, preference, decision,
    lesson, procedure, reference), versions, `valid_until` and an FTS5 index.
  - `memory_core.py` injects a bounded core into every request and fuses word and meaning search by reciprocal rank.
  - Notes written by the model become proposals (ADR 0024, `proposals.py`).
- **Recall** (`recall.py`, tool `rappeler`): BM25-like passages from `docs/`, `skills/`, notes, old conversations and
  archives, plus an automatic « RAPPELS » block.
  - `session_search.py` searches original past messages.
  - `embeddings.py` + `vector_store.py` add optional meaning search (brute-force cosine in Python), with vectors from any
    engine.
- **Context:**
  - `agent/context.py` fits the window.
  - `progress_sheet.py` + `agent/scribe.py` keep a bounded progress sheet per conversation.
  - `agent/summaries.py` prunes and archives the start of long conversations, and runs `/compact`.
  - `prompt_layout.py` keeps a stable prefix for the prompt cache.
  - llama.cpp keeps a conversation's cache on disk (2.1).
- **Projects:** `projects.py` gives a project its folders, instructions and memory scope, and `claude_project.py` reads
  CLAUDE.md and AGENTS.md.
- **Code:**
  - `project_map.py` + `code_map.py`: an Aider-style ranked map, with Python `ast`, optional tree-sitter, regex otherwise.
  - Tools `symboles`, `chercher`, `lire`, `modifier` (approval, backup, syntax check).
  - Git helpers and Docker workspaces.
- **Media:** ComfyUI (images, video, sound), VoiceStudio (transcription, speech, voice cloning) and ACE-Step (music), all
  as add-ons; text extraction from office documents, but no OCR.
- **Connectors:** an MCP client (`mcp.py`, read-only by default) with a one-click catalogue
  (`data/mcp_catalogue.json`), and a skills search (SKILL.md).

What is missing for the goal:

- no summary of a project as a whole, nor of each conversation, apart from the progress sheet;
- recall returns flat passages, and does not cover the files of a project's folders;
- no log of decisions that says which one replaced which;
- no tool to open a source at a given place and ask a side model a question about it.

Past decisions to respect:

- `docs/modernization/ATOMIC_AGENT.md` rejects automatic « reflection » that writes memory, and link graphs: a small
  model writes wrong memories that are then read as truth.
- `TECH_WATCH.md` keeps LightRAG as « copy the method, later, an optional background job ».

## 2. Survey: memory and knowledge maps

Desk research, December 2026. The scores are mostly vendors' own; the independent ones are said.

| System | Principle | Indexing cost on a small model | Evidence | Deps, licence | For Lutin |
|---|---|---|---|---|---|
| Microsoft GraphRAG | Entities and relations, communities, community summaries | Very high (extraction per chunk + a summary per community); fails below about 7B (malformed JSON) | Llama-3.1-8B: global search worse than plain RAG on detail questions (HotpotQA F1 45 vs 60) [2] | Heavy Python stack, MIT, maintenance mode | Leave |
| LazyGraphRAG | Graph from plain NLP, model work at query time | None | Microsoft claims only | Not open source | Leave |
| LightRAG | Graph + vectors, two-level retrieval | High; its README sets Qwen3-30B-A3B as the reasonable minimum for local use | Self-reported | Many deps, MIT; server binds 0.0.0.0 without auth by default | Optional add-on for big models only |
| HippoRAG 2 | OpenIE triples + Personalized PageRank | 2 calls per passage | Recall gains measured with a 70B model; an 8B extractor « dropped substantially » (v1) [3] | PyTorch, MIT | Leave |
| RAPTOR | Tree of recursive summaries, retrieval at any level | One prose summary per cluster: cheap, and prose is what small models write well | Paper (large models) | MIT, research code | **Copy the method** |
| ReadAgent | Pages + one gist per page, pages reopened on demand | One call per page | 3.5–20x effective context [4] | Paper | **Copy the method** |
| Mem0 (open source) | Facts drawn from each exchange | One call per add | Vendor 92.5 LoCoMo; independent 64.1 [5] | Vector store, Apache-2.0 | Leave (method already in TECH_WATCH) |
| Letta | Memory blocks in context + archival search | The agent edits its memory | **A plain file agent (grep + search + open) reached 74.0% on LoCoMo, above Mem0's 68.5%** [6] | Full server, Apache-2.0 | Copy the lesson |
| Zep / Graphiti | Temporal graph: facts valid from … until … | Several structured calls per episode; README warns small models give wrong schemas | Disputed (vendor 94.7, others 38–85) | Neo4j or FalkorDB, Apache-2.0 | Copy the idea (two columns) |
| Cognee | Graph + vectors from documents | Model, or a keyless GLiNER extractor | Self-reported | Many deps, Apache-2.0, MCP | Leave |
| Basic Memory | Markdown notes as the truth + SQLite index (FTS + local embeddings) | None | — | AGPL-3.0, MCP | Optional connector |
| MCP reference memory server | Entities, relations, observations in one JSONL file | None (the client writes it) | — | Node, MIT | Leave |
| RLM (Recursive Language Models) | The context lives outside the prompt; the model peeks, greps, reads ranges and calls itself on parts | None at indexing, all at query time | CodeQA: GPT-5 alone 24%, with RLM 62%; a fine-tuned 8B gains 28% [7] | Needs a code sandbox, MIT | **Copy the tool pattern, without code execution** |
| Observational memory (Mastra, 2026) | An observer keeps a dated log of observations, a reflector condenses it | Periodic background calls | Self-reported LongMemEval 84–95 | TypeScript | Copy the idea (decision log) |
| Native hybrid search | FTS5 BM25 + small embeddings + reciprocal rank fusion | Embeddings only | Plain RAG is strongest on single-hop and detail questions [2] | stdlib + SQLite | **Already in Lutin: extend** |

Three conclusions:

1. **Graphs built by a small model are the wrong tool here.** Their extraction is costly, fragile below 30B and loses
   answers when coverage is incomplete. The best independent result is a model that searches and opens files in a loop
   (Letta) [6]. This agrees with the earlier rejection in ATOMIC_AGENT.
2. **Summaries in prose, kept as a tree, give the « map »** for overview questions that word search misses (RAPTOR,
   ReadAgent). Every summary must point to its sources, so the model can check the verbatim text.
3. **The effect of a huge context comes from tools, not from the window** (RLM): search, open a range, ask a side model
   about one part, and repeat.

## 3. The project map (first piece of work)

### 3.1 What the person sees

- A **Map** tab in a project: the tree of the project (topics, then conversations, then their parts). Each node shows its
  summary, its sources, a « regenerate » button and whether it is up to date.
- A **Decisions** list: what was decided, when, in which conversation, and which later decision replaced it. A decision
  enters the list only once the person accepts it (proposals, ADR 0024). Nothing is written to memory behind their back.
- In the chat, the model answers « we decided X on the 3rd (conversation Y) » with a link, instead of asking again.

### 3.2 Data (new tables, one versioned migration, with a backup)

All of it is **derived data**: it can be deleted and rebuilt from the conversations and files, which are never changed.

- `map_nodes`: id, project, level (part, conversation, topic, project), parent, title, summary, `source_ids` (message
  ranges or file ranges), source hash, model, prompt version, updated.
- `map_sources`: the files of the project's folders that are indexed (path, size, mtime, hash), with an ignore list
  (`.git`, `node_modules`, binaries, files over 1 MB) and the same folder guard as the file tools.
- Decisions:
  - reuse `memories` with kind `decision` and its `valid_until`;
  - add `superseded_by` and `source` (conversation and message), the Graphiti idea in two columns.
- Search:
  - extend the existing FTS5 recall to `map_nodes` and to the chunks of `map_sources`, with a trigram table for
    identifiers;
  - vectors stay optional (`recherche_sens`), keyed by embedding model.

### 3.3 Indexing in the background

- A resumable job queue in SQLite.
- It runs **only while no answer is running** (the GPU lock that already serialises turns), one job at a time, with the
  model of `auxiliary_models.py` (or the chat model).
- It is incremental by hash: a changed conversation only refreshes its branch of the tree.
- Per part: a gist of 2–4 sentences and keywords (plain prose, no JSON).
- Per conversation, then per topic, then for the project: a summary of the summaries below.
- Topics are found by grouping conversations on shared keywords, with vectors when they are on; no model call is needed
  to group.
- Candidate decisions are drawn only with a JSON schema at temperature 0, checked, with one retry. A failure keeps the
  summary and skips the decision. Each candidate goes to proposals, never straight to memory.
- On llama.cpp, a job that reads a whole conversation benefits from the 2.1 slot cache. The job must not unload the chat
  model (`keep_alive`, one model at a time).
- The person can pause, run now, or turn the map off per project.

### 3.4 Tools for the model

Few tools, short outputs, stable ids, a token budget per call. They are names in the same style as the existing tools:

| Tool | Does | Returns |
|---|---|---|
| `carte(noeud?)` | Open the map: the root, or the children of a node | Titles, summaries (2–4 lines), ids, dates |
| `rappeler` (existing) | Hybrid search, extended to map nodes and project files | Ranked snippets with ids |
| `lire_source(id, debut?, fin?)` | Reopen the verbatim text of a source (message range or file range) | Text with line numbers |
| `decisions(sujet?)` | Current decisions of the project; replaced ones on request | Decision, date, source, what replaced it |
| `sous_question(ids, question)` | Ask the side model one question about a few sources (the RLM sub-call, without running code) | A short answer with the ids it used |

The system prompt gets only one line: the project has a map, with its root titles (the « index line » that
`memory_core` already writes for `rappeler`). A window of 4,096 tokens keeps `carte` and `lire_source` only
(`tool_table.py`).

### 3.5 Measuring before turning it on by default

- A hermetic set of questions over fixture projects (conversations and files written for the test), answered against a
  fake engine:
  - « what did we decide about X »;
  - « where is Y defined »;
  - « what changed after Z »;
  - an overview question.
- It measures with and without the map:
  - whether the right source is found;
  - how many tool calls it takes;
  - how many tokens are read.
- A run on a real local model (the maintainer's machine, as for E-5) decides the default. The map stays opt-in until
  that run says « keep ».

Decided by the maintainer on 2026-12-16 (multiple-choice questions):

- **Two fixture projects**, a small code repository with its conversations and a project of documents, with questions
  in French and in English of the four kinds above.
- **« Keep » means better and not dearer**: the right source is found more often with the map, and the tokens read on
  average grow by at most 20 %.
- **The real run is a script**, `tools/map_measure.py --model <name>`, that plays the set on the maintainer's engine
  (Ollama or llama.cpp) with and without the map and writes a Markdown and a JSON report. Nothing in the interface.

### 3.6 Steps

1. Migration and tables; indexing of project files into recall. This is useful alone: questions about the project's own
   files. **Done 2026-12-10** (ADR 0036, accepted).
1b. Secrets read by a tool (§3.7), asked by the maintainer when accepting ADR 0036. **Done 2026-12-10** (ADR 0037,
    accepted).
2. Tree of summaries (job queue, idle-only, incremental), tool `carte`, the Map tab. **Done 2026-12-10** (ADR 0038,
   accepted 2026-12-11): the queue is the difference between the nodes and the conversations, not a table.
3. `lire_source`, `sous_question`, the index line in the prompt (ADR 0039, accepted 2026-12-11). **Done** (CHANGELOG 2.2.0).
4. Decisions: `superseded_by`, candidates through proposals, tool `decisions`, the Decisions list. **Done** (ADR 0040,
   accepted).
5. The question set and the measuring run; the default decided. **Bench done 2026-12-16** (ADR 0041); the default waits
   for the maintainer's run of `tools/map_measure.py` on a real model.
6. The interface: the living map, sources that open in the answer, the activity strip, the command palette, the
   animation setting (§3.8). **Done** (CHANGELOG 2.2.0: the constellation, the sources, the activity bar, Ctrl+K,
   Settings › General › Display).
7. Less strict where it is safe (§3.9): images in the `/v1` endpoint, a batch mode for scripts, permissions per project.
   Images **done 2026-12-16** (ADR 0042); batch mode **done 2026-12-16** (ADR 0043); permissions per project **done 2026-12-16** (ADR 0044). A Blender add-on, asked by the maintainer during 2.2, is written with ADR 0045, **accepted 2026-12-18** (§5, « 3D and games »: the headless runner with confirmation).
8. README and a page « using Lutin from a script » brought up to date with what the code already does. Decided by the
   maintainer on 2026-12-16: the page covers everything a script can use (the OpenAI endpoint `/v1` with text and
   images, `/api/v1` with a token, the command line, the batch mode), every example in `curl` and in Python without a
   dependency is run by a test, the page is in English and French, and the README sums it up and links to it.
   **Done 2026-12-16** (`docs/SCRIPTING.md`, `tests/test_scripting_page.py`).

Decided by the maintainer on 2026-12-10: one step per session, each ending on a green CI; the summaries of step 2 are
written by the auxiliary model when one is set (`auxiliary_models.py`), otherwise by the chat model already loaded,
never by unloading it.

Risks:

- Summaries can be wrong. Every summary shows its sources, the model is told to check with `lire_source` before it states
  a fact, and the person can regenerate a node.
- Text from files or the web can carry instructions. Indexed text is data, shown as quoted sources, never as
  instructions.
- Disk and time on a slow machine: the work is idle-only, has a size cap per project, and can be turned off.

### 3.7 Secrets read by a tool (step 1b)

Today the memory, notes, skills, proposals, project instructions, logs, traces and outbound queries refuse or mask a
secret (`secret_detector`). A secret that a tool reads (`lire` on a `.env`, a command that prints a key) is neither
reported nor kept out of the saved conversation. Decided by the maintainer on 2026-12-10:

- **Used, never stored.** The model sees the real value during the turn in which it reads it, so it can use it when
  the person asks (« use the key in `.secret` to connect »). The saved conversation (database, backups, archives of
  summarised starts) keeps `[clé masquée : <kind>]` instead; the next turn reads the file again if it needs it.
- **Reported in the conversation.** A line under the tool's result says which source holds what looks like which kind
  of secret, used for this turn and not saved; the model is told not to copy it into its answer.
- To write before coding: an ADR (where the masking happens: the store's write of tool results and of the model's own
  messages, the archive, the recall index of conversations), and tests that a secret read in a turn reaches no file of
  the data folder.

### 3.8 The interface: refined and alive, beautiful at rest, fluid everywhere (step 6)

Decided by the maintainer on 2026-12-11 (multiple-choice questions), to be built right after step 3, before steps 4
and 5:

- **Style: refined and alive.** Sober and precise, as the best tools for developers are, with Lutin's face reacting to
  what it does. One accent colour, soft depth, short springy motion. One theme, kept everywhere: every colour, radius,
  shadow, duration and curve comes from `styles/tokens.css`; a screen that uses a raw value is a bug.
- **Beauty mostly at rest, few animations.** The maintainer's words: « not animations everywhere, a few, and above all
  beautiful visuals ». What pleases is first the drawing: type scale and spacing, contrast, depth, illustrations, empty
  states, charts. Motion is kept for the moments that tell something (a message arrives, a tool finishes, a node of the
  map is written, a choice is confirmed).
- **Fluid on a small PC and through remote control.** Over a remote desktop every animated frame crosses the network,
  so:
  - only `transform` and `opacity` move, for at most 320 ms; nothing loops while Lutin waits for the person (a browser
    test counts the running animations of an idle page: zero; the face moves only while Lutin works);
  - no blur behind large areas (only a dialog that opens), no animated background, no shadow that moves;
  - long conversations draw only what is visible (`content-visibility`);
  - « Animations » in the display settings: full, reduced, none, « reduced » by default when the system asks for less
    motion (Windows turns its animations off in a remote session, and the browser reports it). Kept in the browser like
    the theme, not on the server (so no v1 name): the same Lutin opened on its own screen and through a remote desktop
    keeps one choice in each place (decided while building the foundation, 2026-12-11).

The pieces, in the order they are built, all four places the maintainer chose:

1. **The foundation.** Tokens for motion (three durations, a spring curve written with CSS `linear()`, a standard
   curve), for depth (three levels) and for type; the « Animations » setting; the idle test; a review of every screen
   against the tokens.
2. **The chat.** A message enters with a short rise; streamed text fades in by chunk, never letter by letter; a tool
   card turns from « running » to « done » with a drawn check; the thinking block unfolds smoothly; the approval card
   rises from the composer and is answered with the keyboard (Y / N); the source chips of step 3 open the exact passage
   in a side panel. Decided by the maintainer while building it (2026-12-11, multiple-choice questions): the panel reads
   the passage through a new route, `GET /api/v1/sources` (session right, the path of `lire_source`: the guard of the file
   tools, masked, a file as it is now with its warning); Y or O approves once and N refuses only while the focus is in
   the card, which takes the focus when it appears unless the field holds a message, and ignores the keyboard for its
   first 400 ms; « for this conversation » and « always » stay buttons.
3. **The project map.** A constellation in SVG: the project at the centre, topics around, conversations at the edge;
   a node blooms once when its summary is written; zoom and pan with a short inertia; hovering lights the path to the
   root; a node opens into its sources. Static and calm when nothing is being written.
4. **Settings and options.** Choices as cards with a small picture and a live preview of what changes; springy
   switches; the theme changes in a circle from the click (view transitions, a plain fade elsewhere); a command
   palette (Ctrl+K) for screens, conversations, projects, models and actions.
5. **Models and first launch.** A three-screen welcome; a smooth download ring; a memory gauge that fills as a model
   loads; one small celebration of the first answer, once.

Each piece is tested in the browser (what is shown, keyboard use, reduced motion, the idle count) and has its text in
French and English.

### 3.9 Less strict where it is safe (step 7)

The aim stated on 2026-12-11: Lutin is a powerful and versatile tool, like Claude Code but local, not an assistant that
refuses. The approvals stay the default and stay a security control, so the philosophy changes by giving the person ways
to say « yes » once, in a place and for a time they choose, not by removing the question. Each piece below needs its own
ADR and questions to the maintainer before it is coded:

- **Images in the `/v1` endpoint.** A request with `image_url` is passed to a model that sees images, and refused with a
  clear message for one that does not. Off by default (the endpoint is already off by default), with no access to files,
  tools or memory (what makes the endpoint safe stays). It answers the first reason a project gave for not choosing Lutin
  (a classification of photos through a vision model).
- **A batch mode for scripts.** Today the batch applies one instruction to every document of a folder, read-only, with a
  resume. A script mode adds: a list of files from any folder the person allowed, images included, a result written
  to an output folder the person names (never over the inputs), the number of calls at the same time, and a rate limit
  for the engine, with no approval per file because the person approved the whole run when launching it.
- **Permissions per project.** For a code project, one decision « allow the test and build commands, and the edits in
  this folder » kept with the project (listed in its settings, revocable in one click, shown in the conversation when
  used) in place of an approval per action. The list of commands is explicit (names and arguments), never a wildcard
  that would let a command write anywhere.

Decided by the maintainer on 2026-12-16 (multiple-choice questions), to be written in each piece's ADR:

- **Images in `/v1`**: only `data:` URLs (base64) are read; an `http(s)` URL is refused with a clear message, so the
  endpoint still reaches no network and no file. A model that does not see images is refused (400, OpenAI shape) with
  the installed models that do; the model called is always the one asked for. At most 8 images and 20 MB per request,
  PNG, JPEG, WebP and GIF recognised by their header, not their name.
- **Batch mode**: inputs from the folders already allowed (working folders and folders allowed to the file tools, under
  the same guard), a list of files or a folder with a pattern; in the output folder, one file per input
  (`photo1.jpg.txt`, or `.json` when JSON is asked for) and a `results.jsonl` (file, status, answer, duration); launched
  by `POST /api/v1/batches` (configurator right or token), by `lutin lot …`, and followed, paused, resumed and stopped
  in the existing background-work screen; one call at a time by default (up to 4), no rate limit by default (calls per
  minute when set), and it gives way to a conversation as the background work does today.
- **Permissions per project**: kept in Lutin's data folder, tied to the project, never in the repository; the commands
  are proposed from the project's files (`package.json` scripts, `pyproject.toml`, `Makefile`, `Cargo.toml`, `go.mod`)
  as exact commands the person ticks, and one can be added by hand, never with a wildcard; « edits in this folder »
  means writing and creating under the project's folder without an approval, except `.git/`, `.env*`, keys, `.lutin/`
  and what the file guard already protects, with the usual backup, and a deletion still asks; valid until revoked,
  each use shown in the conversation (« allowed by the project ») and in the action log.

## 4. Code tools (after the map)

Lutin already has the ranked repository map. The survey [8] says the strongest results come from agentic search (grep,
read, edit) plus a compact map, rather than from embeddings: Claude Code dropped its vector index, and Continue deprecated
`@Codebase`. For 7B–30B models, the weak point is editing, not finding.

What to add:

- **Expose the map as a tool:** `carte_code(focus?, budget?)`, focused on the names in the request; today the map is only
  in the prompt.
- **Read by symbol:** `lire_symbole(chemin, nom)`, the body from `ast` line ranges, or from indent and brace matching for
  other languages.
- **Callers and imports:** `appelants(nom)`, from the references the map already counts.
- **Tolerant edits:** `modifier` tries these matches in order, and refuses ambiguous ones:
  1. the exact text;
  2. the text with blanks normalised;
  3. a close match (difflib ratio ≥ 0.9), which asks for confirmation.

  Below about 14B, offer whole-file writes for small files (Aider's default for unknown models).
- **A test and lint loop:**
  - a syntax check after each edit (exists);
  - an optional lint command;
  - the project's test command, its output cut to the failures;
  - at most 3 automatic fix rounds, then stop and report.
- **Profiles by model size:** map budget 1k tokens and 5 tools below 14B; 2–4k and the full set from about 24B.
- **Library documentation offline:** an FTS5 index of downloaded DevDocs or Zeal docsets, tool `doc_lib(lib, question)`.
  A hosted service such as Context7 only as an explicit opt-in, since queries leave the machine.

Optional connectors, through the MCP catalogue (separate processes, so their licences stay out of Lutin):

- **Serena** for language-server precision (rename, references, diagnostics). GPL-3.0 per its README; expose about 6 of
  its tools.
- **CodeGraphContext** (MIT) for call graphs.
- Avoid GitNexus by default: a non-commercial licence is reported.

Local models seen in the survey (vendor scaffolds, not comparable across vendors):

- Qwen3.6-27B: 77.2 SWE-bench Verified (model card);
- Qwen3.6-35B-A3B: 73.4;
- Devstral Small 2 (24B): 68.0.

Lutin should warn when an engine's context is under 16k for coding (Ollama's small default truncates silently).

## 5. Media and creative tools (after the code tools)

The model plans and calls **task-level tools**, never raw command lines; specialised programs do the work. Principles:

- About 15–25 tools in all, each with 2–4 typed parameters, **loaded by domain**: the audio set for an audio task, and so
  on. Small models degrade with many tools.
- Every heavy tool is a background job with progress and cancel (`commande_suivie` exists).
- Outputs go into the project or conversation folder, with a sidecar JSON (parameters, model, licence); an input is
  never overwritten.
- Free the graphics card before a heavy job (unload the chat model), one heavy job at a time.
- **Give the model eyes:** after an edit, return a thumbnail or a contact sheet that a vision model can check.
- Track licences per model: flag non-commercial weights and licences that exclude the EU (Tencent's Hunyuan3D 2.1 excludes
  the EU, the United Kingdom and South Korea, outputs included).

Gaps and picks for a consumer PC (8–24 GB of VRAM, or CPU):

| Domain | Gap in Lutin | Pick | Tools to expose |
|---|---|---|---|
| Video editing | None today | ffmpeg (external program, detected like llama-server), auto-editor, PySceneDetect | `couper_video(fichier, segments)`, `retirer_silences`, `detecter_scenes`, `sous_titrer` (transcribe + .srt + optional translation), `incruster_sous_titres`, `assembler(timeline)` |
| Video understanding | None | Frames sampled by ffmpeg + Qwen3-VL 8B through the engine | `decrire_video(fichier, pas)` returns a timeline |
| Audio | Stems, denoising, loudness | audio-separator (RoFormer, Demucs; MIT), DeepFilterNet, ffmpeg `loudnorm` | `separer_pistes`, `debruiter`, `normaliser`, `couper_audio`, `concatener` |
| Speech | Transcription is planned as a managed server | whisper.cpp (`whisper-server`, managed like an engine); Qwen3-TTS (Apache-2.0, French, cloning) and Kokoro in VoiceStudio | existing `voix_*` tools |
| Music | ACE-Step exists | ACE-Step 1.5 (MIT, from 4 GB, native in ComfyUI); music21 + MuseScore CLI for scores | `musique_generer` (exists), `partition(description)`, `rendre_partition` |
| Images | Editing beyond filling a workflow | Qwen-Image-Edit-2511 or FLUX.2 klein 4B, BiRefNet/rembg, Real-ESRGAN, SeedVR2, SAM 3.1, all through ComfyUI | `editer_image`, `detourer`, `agrandir`, `segmenter` |
| Video generation | Single calls | Wan 2.2 5B (Apache-2.0, 8 GB with offloading) through ComfyUI | `generer_clip` |
| 3D and games | None | TRELLIS.2 (MIT) through ComfyUI; Blender headless (`blender -b -P`, with confirmation); Godot AI (MIT, MCP) | `image_vers_3d`, `blender_script`, Godot through the catalogue |
| Documents | No OCR | PaddleOCR-VL (0.9B, Apache-2.0) or Docling | `ocr(fichier)` |

**The biggest multiplier is « a workflow is a tool ».**

- A `workflows/` folder holds ComfyUI workflows exported in API format, each with a small manifest: name, description,
  typed parameters, outputs.
- Lutin registers each workflow as a tool for the model.
- Most picks above (Wan, Qwen-Image-Edit, SeedVR2, SAM, TRELLIS, ACE-Step, the TTS node suite, SpriteKiln for sprites)
  are already ComfyUI nodes. They then need a workflow file, not new code.
- Multi-step work (a script, then shots, then images, then clips, then a voice-over, then the mix) becomes a recipe
  (`recipes.py`) that chains these tools, with a checkpoint between steps.

Caution:

- `blender-mcp` runs arbitrary Python with no authentication and sends usage data by default. A headless script runner
  with confirmation is safer.
- DAW connectors (REAPER, Ableton) and the DaVinci Resolve server depend on paid programs: catalogue entries at most.

## 6. Order and what remains to check

1. **2.2: the project map** (section 3), measured before it is on by default.
2. Code tools (section 4).
3. Media tools: ffmpeg verbs and `decrire_video` first, then workflows as tools, then the other domains.
4. Catalogue entries for the optional connectors (Basic Memory, Serena, CodeGraphContext, Godot AI), each forced to
   localhost and read-only by default.
5. Experiments, kept only if measured: embeddings for code; LightRAG for machines that run a model of about 30B or more.

Not verified during the research:

- most release dates;
- the current licence files of Serena and GitNexus;
- whether Mem0's open-source version supports Ollama;
- the RAPTOR paper figures;
- the VRAM figures of several 2026 models (YuE2, HeartMuLa, LTX-2.5);
- whether FTS5 is present in every Linux distribution's Python (it is on the Windows build used here).

These are to be checked before each piece is built.

## Sources

1. Anthropic, *Effective context engineering for AI agents*: https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
2. Han et al. 2025, RAG versus GraphRAG with small models (as cited in the survey): https://arxiv.org/pdf/2605.20815
3. HippoRAG 2: https://arxiv.org/abs/2502.14802
4. ReadAgent: https://arxiv.org/abs/2402.09727
5. Independent memory benchmark (Leto): https://arxiv.org/pdf/2611.33005
6. Letta, benchmarking agent memory (summary): https://github.com/lhl/agentic-memory/blob/main/benchmarks/sources/letta-blog-benchmarking.md
7. Recursive Language Models: https://github.com/alexzhang13/rlm
8. Aider repository map: https://aider.chat/docs/repomap.html; Cursor semantic search: https://cursor.com/blog/semsearch; Continue codebase awareness: https://docs.continue.dev/guides/codebase-documentation-awareness; Codebase-Memory: https://arxiv.org/abs/2603.27277
9. Aider edit formats: https://aider.chat/docs/leaderboards/edit.html; Diff-XYZ: https://arxiv.org/html/2510.12487v2
10. LightRAG: https://github.com/HKUDS/LightRAG; Graphiti: https://github.com/getzep/graphiti; Basic Memory: https://github.com/basicmachines-co/basic-memory
11. Qwen3.6-27B model card: https://huggingface.co/Qwen/Qwen3.6-27B; Devstral 2: https://mistral.ai/news/devstral-2-vibe-cli/
12. ComfyUI Wan 2.2: https://docs.comfy.org/tutorials/video/wan/wan2_2; ACE-Step 1.5: https://github.com/ace-step/ACE-Step-1.5; SeedVR2: https://docs.comfy.org/tutorials/utility/seedvr2; TRELLIS.2: https://github.com/microsoft/TRELLIS.2
13. audio-separator: https://github.com/nomadkaraoke/python-audio-separator; Qwen3-TTS: https://github.com/QwenLM/Qwen3-TTS; Qwen3-ASR: https://github.com/QwenLM/Qwen3-ASR
14. Hunyuan3D 2.1 licence: https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1/blob/main/LICENSE; blender-mcp: https://github.com/ahujasid/blender-mcp; Godot AI: https://github.com/hi-godot/godot-ai
15. ComfyUI workflow-as-tool servers (comparison): https://www.wireflow.ai/blog/best-comfyui-mcp-tools-in-2026
