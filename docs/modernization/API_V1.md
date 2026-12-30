# `/api/v1`: design

The contract the new interface will be built on ([ADR 0001](../adr/0001-english-and-clean-break-at-1.0.md), [ADR 0002](../adr/0002-frontend-svelte-typescript-vite.md)).
This page fixes the rules. Implemented so far (`src/lutin/api_v1.py`, contract in `tests/test_api_v1.py` and `tests/fixtures/api_v1_routes.json`): the dispatcher with declared rights and coded errors, `GET /status`, the settings (read, change), the conversations (list, create, read, rename/pin, delete, stop), the turn stream and the answer to an approval, the options of a conversation, the models (list, install, delete). Since 1.0 every screen of the interface uses it (243 routes in the fixture). The present contract — the exact routes, the prefixes, the stream events, the right each route asks —
is inventoried in `tests/fixtures/api_contract.json` and enforced by `tests/test_api_contract.py` and `tests/test_api_access.py`.

## Why not rename the present routes in place

The present page (4 500 lines of JavaScript) reads the French fields everywhere. Renaming in place means changing server and page together, in one step,
with nothing to compare against. A second, versioned API lets the new interface be built screen by screen while the old page keeps working, and the old
routes disappear with the old page, in one deletion.

## Rules

1. **Names.** English, from the [glossary](GLOSSARY.md). Paths in `kebab-case`, JSON fields in `snake_case`.
2. **Resources, not actions.** `GET /api/v1/conversations`, `POST /api/v1/conversations`, `DELETE /api/v1/conversations/{id}`,
   `POST /api/v1/conversations/{id}/turns` — instead of `/api/nouvelle`, `/api/supprimer`, `/api/chat`. The server only knows `GET` and `POST` today;
   `PUT`, `PATCH` and `DELETE` are added with the route table (plan step 5 brings the table, v1 is its first user).
   An action that is not a resource stays a verb under its resource: `POST /api/v1/engines/{id}/start`.
3. **Errors carry a code.** `{"error": {"code": "local_only", "message": "…"}}`. The message is for the user, in the user's language; the code is for the program.
   No behaviour ever depends on the wording again: today the server appends a hint when a refusal contains the French words « cette machine ». That cannot
   work once the caller has already translated the message, and it misses two refusals worded « depuis la machine de Lutin ».
4. **Status codes mean one thing each.** `400` invalid request, `401` no session, `403` session without the right (code says which: `page_token`, `configurator`,
   `local_only`, `node_right`), `404` unknown, `409` conflict with the present state (`turn_running`, `workspace_conflict`, `offline`), `413` too large, `429` too many attempts, `503` engine unavailable.
5. **Rights are declared, not scattered.** Each route of the table states one of: `public`, `session`, `read`, `configurator`, `local`, `node`. The check is done once,
   by the dispatcher, before the handler runs. The access test then reads the table instead of the source.
   **Contract test on every route** (API-004, `tests/test_api_v1_contract.py`): the test reads the table, so a route added to it is checked without a new test. For each route it proves that the right is declared and known, that no earlier route of the same method hides it, that without a session the answer is `401 no_session`, without the page token `403 page_token` (except `read`), from a read-only device `403 read_only_device` for any write, without the right to configure `403` on `configurator` and `local` routes, and that a refused request never reaches the handler. It also proves that the body is read before any answer, refused or not (drained to its end), that a body that is not a JSON object is `400 invalid_json`, one that is too large `413 too_large`, that an upload reaches its handler as bytes, and that a method the path does not declare is `405 method_not_allowed` and an unknown path `404 not_found`, every error having exactly the shape `{"error": {"code", "message"}}`. `PUT` and `OPTIONS` exist for no route; the server answers them in that shape too (401 or 405) rather than with the HTML page of the Python library. The fields each route answers stay checked in the file of its area (`tests/test_api_v1_*.py`): a table cannot know them.
6. **The stream keeps its format** (`application/x-ndjson`, one JSON object per line, a heartbeat line to stay open behind a proxy) with English event names:

   | Today | v1 | Carries |
   |---|---|---|
   | `debut` | `start` | the turn begins |
   | `en_file` | `queued` | the message waits for the answer in progress (V2 F-9), with its `position` |
   | `texte` | `text` | a piece of the answer |
   | `pensee` | `thinking` | a piece of the model's reasoning |
   | `outil` | `tool_call` | the model calls a tool |
   | `resultat` | `tool_result` | what the tool answered |
   | `approbation` | `approval_request` | an action waits for the user |
   | `accord_suspendu` / `accord_retabli` | `auto_approval_suspended` / `auto_approval_restored` | web content was read during this request |
   | `choix_memoire` | `memory_choice` | no longer emitted since ADR 0019 (kept for a paired machine running an older Lutin) |
   | `taches` | `tasks` | the task list changed |
   | `etat` | `status` | what the agent is doing |
   | `info` | `notice` | a message for the user, not part of the answer |
   | `essai` | `dry_run` | what would have been done |
   | `erreur` | `error` | same shape as rule 3 |
   | `fournisseur` | `provider` | another engine of the fallback chain answers this request (V2 RUNTIME-012) |
   | `fin` | `end` | the turn is over, with its figures |

   Implemented by `POST /api/v1/conversations/{id}/turns` (`api_v1.EVENTS`, contract in `tests/test_api_v1_turns.py`). Fields of each event, besides `type`:

   | v1 event | Fields |
   |---|---|
   | `start` | `conversation_id` |
   | `queued` | `position` (1: the next to run) |
   | `text`, `thinking`, `status`, `notice` | `text` |
   | `tool_call` | `name`, `arguments` — what the model wrote, not translated ([ADR 0007](../adr/0007-model-facing-language.md)); `action_id` when the tool changes files or the world (V2 EXECUTION-002) |
   | `tool_result` | `name`, `text`; when the tool produced files: `media`, `media_files`, `attached_files`; `action_id`, the same as its call's; `repeat_of`, the action id of the same write already done in this turn (it was not done again) |
   | `approval_request` | `id` (answered with `POST /api/v1/approvals/{id}`), `title`, `detail`, `diff`, `reason`, `auto_approval_suspended` |
   | `auto_approval_suspended` | `reason` |
   | `auto_approval_restored` | — |
   | `memory_choice` | `conversation_id` |
   | `tasks` | `tasks`: `[{"text", "state"}]`, state `todo`, `in_progress` or `done` |
   | `dry_run` | `title`, `detail`, `diff` |
   | `error` | `error`: `{"code": "turn_failed", "message"}` |
   | `tokens` | `used`, `total`, `measured` |
   | `speed` | `write_tokens_per_s`, `read_tokens_per_s` (may be null), `load_s`, `total_s`, `tokens`, and `cached_tokens` when the engine says how many tokens of the request it took from its cache (llama.cpp `cache_n`, OpenAI `cached_tokens`; 2.1) |
   | `context` | `id`, `model`, `window`: the context the turn compiled once (V2 P-6, MEMORY-011): system message, model, window, tools. The same `id` means the same start of request; a note or an instruction written during the turn applies from the next turn |
   | `plan_proposal` | `steps`: the plan a plan step proposes (ADR 0032) |
   | `form_request` | `id`, `title`, `questions` (how many): the model put a form to the person; the turn ends there (2.1) |
   | `approval_unavailable` | `title`, `detail`: an action needed an approval nobody can give (an unattended mission, V2 L-8) |
   | `provider` | `engine`, `model`, `name`: the engine of the person's `fallback_chain` that answers from here, after a `notice` that says why |
   | `end` | `conversation`: `{"id", "title"}` |

   `tokens` and `speed` are the two events the first inventory missed (their fields come from a variable). The request body: `message` and, optionally,
   `continue` (`true` without a message: the last answer goes on from its last word; `unfinished` on a message says that it has no end: `stopped`, `cut` or `length`), `model`, `thinking`, `replace_from`, `images`, `attachments`, `workspace`, `machine` (a paired machine that answers this turn; an unknown one falls back to this machine), `queue` (V2 F-9: `true` makes a
   conversation that is answering keep the message in its queue, in order, up to four, instead of refusing it; the stream starts with `start` and
   `queued`, and « Stop » empties the queue with a `notice` then `end`). A refusal comes before the stream as an ordinary error: `400 invalid_request`,
   `409 turn_running` (without `queue`, or with a full queue) or `workspace_conflict` (the conversation's folder can no longer be used: a turn in another folder does not wait), `429 too_many_turns`. `memory_choice` was answered with `POST /api/v1/conversations/{id}/memory-choice` (now always `409 no_pending_choice`: no question is asked)
   (`{"choice": "summary" | "file", "remember": false}`; `409 no_pending_choice` when nothing waits). Not in v1 yet: the download of an attached document.
   Every event of the stream carries `seq` (V2 F-6, ADR 0027): increasing per conversation, never twice, whoever launched the turn (the page, an
   automatic reply, a scheduled task). A client that lost its stream asks `GET /api/v1/conversations/{id}/events?since=<seq>` (`since=0`: all that
   Lutin still holds, the last 20,000 events per conversation, in memory while it runs) and gets exactly what it missed, under the same names, then the
   events of the turn in progress as they come, until its `end`; NDJSON with an empty line as a heartbeat. `since=turn` starts at the first event of
   the turn in progress (or of the last one): a page reloaded during an answer rejoins it, and each entry of `GET /status` `turns` gives
   `messages_from`, where that turn's messages begin among the stored ones, and `holder` (`conversation`, `task` for a scheduled task at work, `mission`) with its `name` (the title of the conversation, the name of the task or of the mission): what a page that waits for the engine tells the person it waits for. `400 invalid_request` for another `since` that is not a whole number,
   `404` for an unknown conversation. The page takes a cut stream up from its last `seq`, and follows live an answer it did not start.
7. **Versioning.** `/api/v1` only ever gains optional fields and new routes. A change that breaks a client is `/api/v2`. The page and the server ship together,
   so the page never talks to a server of another version; the rule protects scripts and paired machines.
8. **Machine-to-machine protocol** (`/api/noeud/*` today): versioned separately (`/node/v1`), because two machines may run different versions of Lutin.
   A node states its protocol version in its status; an older or newer peer gets a clear refusal, not a malformed exchange.
9. **No route does two things depending on a missing field.** Thirteen routes today check the configurator right only for some inputs; in v1 each becomes
   two routes or one route with one rule.

## Settings

`GET /api/v1/settings` gives every setting; `PATCH /api/v1/settings` changes the ones it names and answers with all of them as they now stand
(`api_v1.SETTINGS`, contract in `tests/test_api_v1_settings.py`). Both ask for a session, as the French route does: a paired device may change them.

- One English name and one kind per stored setting (75 today). Engine parameters keep the engines' own names (`num_ctx`, `num_predict`, `temperature`,
  `top_p`, `top_k`, `min_p`, `repeat_penalty`, `num_thread`). A kind is `boolean`, `integer`, `number`, `string`, `strings` (a list) or `object`;
  seven settings also accept `null`, which means « automatic ».
- Five settings are a word, translated in both directions: `mode` (`general`, `technical`, `scenario`, `research`, `chat`), `thinking_steps`
  (`always`, `first`), `long_memory` (`summary`, `file`, `ask`: all accepted, all mean the progress sheet since ADR 0019, read back as `file`), `auto_recall` (`scenario`, `always`, `never`), `traces` (`metadata`, `content`, `off`: ADR 0027 item 5, see below). The mission mode is not a setting:
  it is chosen conversation by conversation. Tool names (`disabled_tools`) are what the models see and are not translated (ADR 0007).
- `learning_auto` (`strings`, V2 A-1): the kinds of learning written without a validation, among `fact`, `preference`, `decision`, `lesson`;
  empty by default, anything else dropped. A skill is never one of them.
- `project_file_index` (`boolean`, off by default, 2.2, ADR 0036): `rappeler` also searches the text files of the main folder of
  the conversation's project, indexed in the background after the data update M-7.
- `curator` (`boolean`, off by default) and `curator_days` (`integer`, 90; at least 7), V2 A-3: once a day, from the scheduler's loop and never
  during a turn, the curator proposes to archive the skills neither read by the model nor changed for that many days.
- `fallback_chain` (`strings`, V2 RUNTIME-012): « engine:model » entries in order, at most eight, empty by default. When the engine stays out of
  reach after its retries (refused, busy, too slow, failed by itself; never a refusal of the request), the next entry that is configured and allowed
  answers the request, with a `notice` and a `provider` event; an entry skipped (not configured, a remote engine in offline mode) is told. Each entry
  is tried once per turn.
- `auxiliary_models` (`object`, V2 PROVIDER-003): a model per small function, `{function: model}` or `{function: "engine:model"}`, among
  `compression` (the progress sheet), `summaries` (titles and summaries), `search` (the web query), `vision`, `memory`, `curation`, `judge`, `ranking`
  and `extraction`; empty by default, other keys and invalid names dropped. A function without an entry uses `auxiliary_model`, then the model in use.
  The model in use answers too when the auxiliary one is not installed, its engine is not configured, it is a remote engine in strict offline mode
  (no auxiliary call leaves the machine) or it fails. Changing engine drops the entries that do not name an engine.
- `tool_grammar` (`boolean`, off by default, experimental, V2 PROVIDER-007): with the local llama.cpp, a request that offers tools describes them in the
  instruction (as for a model without announced tools) and carries a GBNF grammar built from the tools of that very request: the model can only
  write `<tool_call>{"name": ..., "arguments": {...}}</tool_call>` for one of them, with the keys and types of its schema, or a text answer that
  does not hold that tag. Other engines and lent machines are not concerned. A server that refuses the grammar is told and the answer goes on without it.
- `locked_skills` (`strings`, V2 A-2): the skills the model's tools refuse (`skills/name.md`, `.claude/skills/…`), set by `POST /skills/{name}/lock`.
- A write is all or nothing: an unknown name or a value of the wrong kind answers `400 invalid_request` and nothing is stored. Values are then checked
  and bounded by the function the French route calls (a dangerous command in `commands_without_approval` is refused, `max_steps` is kept within 4-40…).
- `commands_without_approval`, `disabled_tools`, `tool_command_timeout_s` and `auto_migrate` are read with the others but written only with
  `PATCH /settings/tool-safety` (right `configurator`, like approval rules): what runs without an approval is a stronger « allow ». `PATCH /settings`
  refuses them with `400 invalid_request`.
  The review of 2.0 added what widens power or destroys data when changed: `auto_approve_writes`, `auto_approve_commands`, `docker_network`,
  `docker_image`, `traces`, `trace_retention_days`, `trash_max_gb`, `trash_max_days`, `snapshot_max_gb`, `snapshots_per_folder`, `snapshots_total_gb`,
  `undo_turns`, `undo_file_max_mb`, `learning_auto`, `curator`, `curator_days`, `locked_skills`, `cluster`, `fallback_chain`, `command_ram_limit_gb`
  and `command_process_limit`, then, before 2.0.0rc1, the three safeguards whose turning off needs the same right: `resource_guard`, `loop_guard` and
  `conversation_backup`, and in 2.2 the guard's thresholds and the data cap (`ram_threshold_gb`, `disk_threshold_gb`, `data_cap_gb`: a low
  threshold empties the guard, a low cap purges the file backups), and in 3.0 `answer_place`, where the answers come from: « only this machine » is lifted for everybody by
  whoever may configure Lutin only (`TOOL_SAFETY` in `api_v1/configuration.py` is the list). The chat settings (`model`, `engine`, `machine`, `mode`, `web`,
  `thinking`...) stay with the session.

## Options of a conversation

`GET /api/v1/conversations/{id}/options` gives the options that apply to one conversation; `PATCH` changes the ones it names and answers with all of them
(`api_v1.OPTIONS`, contract in `tests/test_api_v1_settings.py`). They override the settings of the machine for that conversation, **except the two automatic approvals**
(`auto_approve_writes`, `auto_approve_commands`), which never come from the settings: they are false until the user ticks them for this conversation.
Options: `mode` (`general`, `technical`, `scenario`, `research`, `chat`, and `mission`, which is chosen conversation by conversation and makes the next message the brief of a long task),
`thinking`, `web`, `dry_run`, `plan_first`, `num_predict` (0, 512, 1024 … 32768), `answer_place` ("" as everywhere, `local_only`, `prefer_local`,
`prefer_online`, `online_only`), `online_model` (`provider|model`, "" for Lutin's choice) and `mission_hours` (1, 2, 4, 8, 12, 24, 48, 72). A write is all or nothing. It is allowed while a turn runs: a box ticked during an answer counts from the next tool.
`style` (`{}` for none) is how this conversation answers: `{name?, instruction?, model?, effort?: low | medium | high, sampling?: {temperature, top_p, top_k, min_p, repeat_penalty,
presence_penalty, frequency_penalty, dry_multiplier, xtc_probability, seed, stop: [texts]}}`; a write replaces the whole style. Each engine receives only what it knows.
`GET /styles` (session) lists the styles kept under a name with the bounds of each number (`limits`); `PUT /styles/{name}` keeps or replaces one, `DELETE /styles/{name}` removes it (configurator).

The plan (ADR 0032). With `plan_first`, a request starts with a plan step: reads are allowed, anything else is refused at the call, and
the turn ends with `plan_proposal {steps}` when the model proposed steps. `GET /conversations/{id}/plan` gives `{proposal, approved}`;
`POST /conversations/{id}/plan` takes `{"decision": "approve", "steps"?: [1 to 12 texts]}` or `{"decision": "refuse"}` and answers the same view.
Approved steps become the task list and the plan of the progress sheet; the next turn carries them out. 409 `turn_running`, `no_plan`.

Forms (2.1, `src/lutin/forms.py`). When the model needs several answers it calls the tool `demander`: the turn ends with
`form_request {id, title, questions}` (the number of questions), and the form waits in the conversation. `GET /conversations/{id}/form` gives `{form}`
(null when none): `{id, titre, intro, questions}`, each question `{id, question, type, options?, defaut?, requis}`, type `choix`, `choix_multiple`,
`texte`, `texte_long` or `oui_non` (the model's names, not translated). `POST /conversations/{id}/form` takes `{"id", "answers": {question: answer}}`
(a text, a list of texts for `choix_multiple`, a boolean for `oui_non`; a choice may be an answer of the person's own) and answers `{form: null,
message}`, the text the page sends as the next message; or `{"id", "dismiss": true}`. A new turn drops a form left waiting. 400 `invalid_request`
(which question), 409 `turn_running`, `no_form`.

## Images and documents

`POST /api/v1/images` takes the **bytes of the image as the body** (not JSON; PNG, JPEG, GIF or WebP, recognised from the content, at most 8 MB) and answers `201 {"id", "url"}`.
`POST /api/v1/attachments` takes the bytes of a document (at most 20 MB), its name in the `X-Name` header (URL-encoded), and answers `201 {"id", "name", "characters"}`: the text is extracted at once and a file with none is refused (`400`).
A recording (WAV, MP3 or FLAC, recognised from its first bytes) is an attachment too: the answer adds `recording`, `heard` (the model that answers takes the sound itself) or `transcribed` (its words were written down, and that is what the model reads).
Who answers is told by `?conversation=`, `?engine=` and `?model=`. 409 `nothing_hears` (nothing on this machine hears: the message says what to install) and 409 `needs_wav` (what hears here only reads WAV: convert and send again). A recording meant for another machine is refused.
`GET /api/v1/attachments/{id}?name=` (right `read`, like the images) gives the document back as it was sent, always as a download (`Content-Disposition: attachment`, never displayed); `name` is the name it is saved under.
An upload over its limit is read, thrown away and answered `413 too_large`. The next message names them: `images: ["<id>"]`, `attachments: [{"id", "name"}]` (4 images and 5 documents at most).
`GET /api/v1/images/{id}` gives the image back. It is the one route with the right **`read`**: a session is enough and the page token is not asked, because a browser tag (`<img>`) sends the cookie and cannot send a header.
The right is for a `GET` only (declared in `route()`, tested), and a test lists the routes that have it. Stored messages keep the shape of the chat format: `images` is a list of identifiers and `pieces` a list of `{"id", "nom"}`.

## Speech

`src/lutin/speech.py`; contract in `tests/test_speech.py`. Both routes take the same query as a recording above, and need a session.

- `GET /api/v1/speech`: `{"available", "by", "main"}`: what would write a dictation down (`by`: the name of a model, or VoiceStudio; `main`: it is the model that answers). No model is loaded to answer.
- `POST /api/v1/speech/transcriptions` takes the bytes of the recording as the body (at most 12 MB; the page sends a 16 kHz mono WAV) and answers `{"text", "by"}`; `text` is empty when nothing was heard. The recording stays in memory and is not kept. 400 `invalid_request` (not a recording), 409 `nothing_hears`, `needs_wav`, 413 `too_large`. An engine outside this machine is never asked.

## Machine and guided choice

Three read-only routes, the first pieces of the guided choice of a model ([GUIDED_SETUP.md](GUIDED_SETUP.md)); contract in `tests/test_api_v1_guide.py`, on a fictive machine.

- `GET /api/v1/machine`: `{"detected": false}` while the detection runs (it starts programs, so it is never waited for: ask again in a second or two), else `cpu`, `cores`, `ram_gb`, `gpus`
  (`name`, `vendor`, `memory_gb`, `integrated`), `disks`, `budget_gb` (what a model may fill), `class` (`no_gpu`, `small`, `medium`, `large`, `very_large`) and a `summary` sentence.
- `GET /api/v1/models/catalog` (`?advanced=1` adds the advanced models): each model with its figures, `capabilities` (`tools`, `thinking`, `vision`), `roles` (editorial notes, 1 to 10),
  `fit` for **this machine** (`level`: `comfortable`, `good`, `tight` or `too_big`, with a `text`; null until the machine is detected), `compatibility` with the engine in use, and `installed`.
  The `disclaimer` of the catalogue says its notes are estimates, not measures: the page shows it.
- `GET /api/v1/models/recommendation?use=chat|code|documents|unsure`: the model that fits this machine and this engine best (`recommended`: the same entry as the catalogue, `context_tokens`, `memory_gb`,
  `runs_on`: `gpu`, `partial` or `cpu`), the other fitting choices (`alternatives`), and `download`: the models still to fetch, their size, the free space of the disk they go to and whether it fits
  (null when the disk cannot be reached). It also gives the engine state and whether strict offline mode is on. **It downloads nothing**: the page shows these figures, asks for a confirmation, then calls `POST /models`.

The verdicts are computed by the server (`model_fit`, `model_compat`) and never by the page. Not done yet: the manual correction of the machine, and the English text of the catalogue (summaries and families are French only).

## Engines

`GET /api/v1/engines` gives one card per program (ADR 0020: Ollama, llama.cpp, ExLlamaV3, LM Studio, Colibri, and another server compatible with OpenAI reached by its address): `id`, `name`, `kind`, `current`, `installed`, `running`, `version`, `models_count`, strengths and weaknesses,
`runs_here` (`possible`, and the `reason` when it cannot run on this machine: system, graphics card, Docker, Python),
the six `actions` (`install`, `uninstall`, `reinstall`, `start`, `stop`, `update`), each with `possible` and the `reason` (what it does, or why it cannot), and the `task` in progress
(`state`: `running`, `done` or `failed`; `text`, `done`, `total`, `error`). The engines are read at the same time and, for each, its three questions too: one that does not answer costs one wait of 2 s for the whole list, not three per engine.
`POST /api/v1/engines/{id}/actions/{action}` (right `configurator`) starts an action in the background and answers `202` with the task. **What changes the machine (install, uninstall, reinstall, update) needs
`{"confirm": true}`**: without it the answer is `400 confirmation_required` carrying what the action does, so that a client has to show it and have it accepted. What needs the network is refused in strict offline mode
(`409 offline`); an action the engine does not allow is `400 action_impossible` with its reason; a second task on the same engine is `409 task_running`.
`DELETE /api/v1/engines/{id}/task` asks the running task to stop (what was downloaded is kept). It is the machinery of the present page (`lutin.engines`), under English names.

`GET /api/v1/in-progress` (session; also `/activity`, its first name, which ad blockers cut in a page) answers `{"items": [{id, kind, name, action, state, text, done, total, finished_at}]}`: everything Lutin is downloading or installing, whoever started it (an engine task: install, update, start, download of a model by the engine in use; a download of Ollama; the model that searches by meaning), in one shape, for the bar at the top of every screen. `state` is `running`, `done` or `failed`; a success is kept 25 s and a failure 10 min after its end (`engines.END_RESULT_S`, `END_ERROR_S`), so that nothing disappears without saying how it ended. `done` and `total` are bytes for a download and steps for an installation: only their ratio is meaningful. Stopping a server is not listed.
Not in v1 yet: the settings of an engine (address, key, folders, variant) and the catalogue of external servers.

## Devices and pairing

`GET /api/v1/devices` answers `{"devices": [{id, name, paired_at, seen_at}], "level", "pairing_possible", "address"}`; `id` is ten characters of the digest of a session (a token is never stored nor shown). `POST /api/v1/devices/pairing-code` has the right `local`: the person in front of the machine only, never a paired device nor a remote administrator; it answers 201 `{code, valid_seconds, address, qr: {size, rows}}`, or `409 local_only` at the access level `local` (Lutin then listens on this machine only). `DELETE /api/v1/devices/{id}` and `DELETE /api/v1/devices` (right `configurator`) end sessions for real. The pairing itself (the code typed on the other device) is unchanged.

## Approval rules

`GET /api/v1/approval-rules` answers `{rules, project_rules, hardline}`; `POST` (`{"effect": "deny" | "ask" | "allow", "command"}`) and `DELETE /{id}` need the right `configurator`. See [ADR 0009](../adr/0009-approval-rules.md). The event `approval_request` carries `can_remember` for a command, and `POST /api/v1/approvals/{id}` takes `remember`: `once`, `chat` or `always` (`always` needs the right `configurator`).
A page opened again while a card waits (a reload, another device) reads the cards of the conversation with `GET /api/v1/conversations/{id}/approvals`: `{approvals: [...]}`, each the `approval_request` event the stream sent, and answers them the same way.

## Missions

`GET /api/v1/missions` answers `{"missions": [...]}`; the `state` of a mission is `running`, `paused`, `blocked` (it waits for the answer in `question`), `done`
(the model finished its work), `stopped` (the person stopped it) or `failed` (its budget or an error ended it before it finished); `end_reason` (`done`,
`budget`, `stopped`, `error`) says why an ended mission ended. **Contract change before 2.0.0rc1, decided by the maintainer:** a stopped mission used to read
`done`; it now reads `stopped`. The task table keeps its own words for the same mission (`cancelled` for a stopped one, `failed` for a budget or an error,
`completed` for a finished one). Since 2.2 a mission also has `snapshot` (the id of the snapshot of its folder taken
before its first turn, ADR 0026; `""` for a dry run, a team's worker or when none could be taken) and `snapshot_note`
(why there is none); `POST /snapshots/{id}/restore` puts the folder back.

## Projects

A project is a working folder. `GET /api/v1/projects` answers `{"projects": [{"id", "name", "path", "usable", "problem"}], "current"}` (`usable` is false, with the reason in `problem`, for a folder that cannot be used now). `POST /api/v1/projects/{id}/select` makes one the current folder (any session; an answer being written keeps its own folder). Adding (`POST /api/v1/projects` with `{"path", "name"}`) and removing (`DELETE /api/v1/projects/{id}`, nothing in the folder is deleted; `?clean=1` also removes the copies of conversations Lutin wrote there) need the right `configurator`: the machine itself. `GET /api/v1/projects/folders?path=` (`configurator`, it shows the disk) lists the sub-folders of a folder, never files: `{"path", "parent" (null at the starting points), "folders": [{"name", "path"}], "truncated"}`; without `path` it answers the starting points (home, documents, drives).

Export and import of a project (2.2, ADR 0029 point 5), both `configurator`: `GET /api/v1/projects/{id}/export` answers the .zip
(`lutin-project.json`, `memory.json`, `INSTRUCTIONS.md`; `404 not_found`); `POST /api/v1/projects/{id}/import` takes the bytes of such a
file as its body (20 MB at most) and answers `{dry_run, name, exported, instructions, preset, secret_names: {added}, permissions:
{commands, edits, applied}, memory}` where `instructions` and `preset` are `set`, `identical`, `kept` (the project's own, never
overwritten) or `none`, and `memory` is the report of `/memory-import`. A dry run unless `?dry_run=0`; the permissions only with
`?permissions=1`. A file altered, not one, or holding a command or a value this Lutin refuses: `400 invalid_request`, nothing written.

Store of secrets (2.2, ADR 0046): `GET /api/v1/secrets` (session) answers `{protection, secrets: [{name, updated, protection, readable}],
missing: [{name, projects}]}`: never a value; `GET /api/v1/secrets/ends` (configurator) answers `{ends: {name: last four characters}}`;
`protection` is `dpapi` (sealed for this Windows account) or `plain` (a file only its owner reads); `missing` lists the names projects use
that the store lacks. `PUT /api/v1/secrets/{name}` `{"value"}` saves or replaces a secret and `DELETE /api/v1/secrets/{name}` forgets it
(`404 not_found`), both `configurator`, both answering the listing. A name that is not an environment variable or is reserved, or a value
of fewer than 4 or more than 8000 characters or on more than one line: `400 invalid_secret`. A project chooses its secrets with
`PATCH /api/v1/projects/{id}` `{"secret_ids"}`; a command of its conversations gets them as environment variables.

## Scheduled tasks

A request Lutin carries out by itself. `GET /api/v1/scheduled-tasks` answers `{"tasks": [{id, name, request, time, days, date, project, notify, trigger, cron, interval_minutes, missed, retries, retry_at, active, next_run, running, last_run_at, last_state, last_error, conversation, history}]}`; `days` are numbers with Monday as 0; `last_state` is `never`, `running`, `ok`, `failed`, `stopped`, `interrupted` (a run cut by a stop of Lutin), `missed` (the runs that fell while Lutin was off were skipped and reported) or `retrying` (a failed run waits for `retry_at`); `history` keeps the ten last runs. Everything else needs the right `configurator`: `POST` (`name`, `request`, `time` as `HH:MM`, and `days` or a `date` for a single run; `project` and `notify` are optional; `trigger` is `weekly` (the default), `cron` with `cron` (five fields, never more often than every five minutes; no `time` or `days`) or `interval` with `interval_minutes` (5 to 44640); `missed` is `skip` (the default: the runs that fell while Lutin was off are reported, not run) or `once` (one run catches up); `retries` is 0 to 5; `recipe` is `{name, values, autonomous?, approve_checks?}` to start a recipe's mission at each moment: the checks are decided now, `409 checks_need_approval` lists the commands until `approve_checks` is true, `409 check_refused` for a refused one, the approved commands belong to the task, and the mission is a dry run unless `autonomous` is true; a task shows `recipe: {name, version, values, autonomous, checks}` and `mission` (the last one started), `PATCH` with `recipe: null` removes it) answers 201 with the task; `PATCH /{id}` takes any of those fields and `active` (false pauses it; changing the moment starts it again from now); `DELETE /{id}` (`?conversation=1` also deletes its conversation); `POST /{id}/run` (202, in the background; 409 `busy` while it works or two answers are already being written); `POST /{id}/stop` (refused with the reason when it is not at work).

## First launch

`GET /api/v1/setup` answers `{"done", "needed", "skipped"}`: `needed` says the guide of the first launch should be shown (the maintainer's rule: after the first installation on a new machine).
A machine counts as new only if **nothing** shows a past use: no flag of the guide, no conversation, no settings file, no installed model. The first two are cheap and decided before the engine is asked,
so an existing installation whose engine is only stopped for a moment never sees the guide. `POST /api/v1/setup/complete` (right `configurator`; `{"skipped": true}` when it was skipped) records that it is over.
The flag is the file `setup.json` of the data folder.

Three routes serve the end of the guide. `GET`/`PATCH /api/v1/language` (`{"language": "fr" | "en" | "auto"}`, answers `{language, choice}`; pages read the language when they load, so the caller loads the page again). `GET /api/v1/speed-test` and `POST /api/v1/speed-test` (202; refused with 409 `busy` during an answer, `model_missing`, `not_supported` for an engine other than Ollama): one short text written by the model; `state` `idle|running|done|failed`, then `tokens_per_second` and `level` (`slow|fair|comfortable|fast|very_fast`). The memory models may fill is the setting `memory_budget_gb` (0 = calculated from the machine), shown by `GET /machine` as `budget_gb` and `budget_set_gb`.

## Models

`GET /api/v1/models` gives what the model selector needs: `engine`, `running`, `current`, `models` (`[{"name", "size_bytes"}]`, the size may be null) and
`downloads` (`[{"name", "state", "done_bytes", "total_bytes", "text", "restart_engine_advised", "update_engine_advised"}]`, state `downloading`, `done`, `failed` or
`stopped`). `DELETE /api/v1/models/downloads/{name}` (configurator) asks a download running to stop (`202`; it lets go of the stream at its next
line and its state becomes `stopped`) and takes one that ended out of the list (`200`); both answer `{downloads}`, `404 not_found` without one.
`POST /api/v1/models` with `{"name"}` starts a download and answers `202` with its state; `DELETE /api/v1/models/{name}` deletes a model and says which
one is now `current`. A name that contains `/` is percent-encoded in the path. In strict offline mode a download is refused with `409 offline`.

## Paired machines

Other computers running Lutin whose engine this one may use ([ADR 0016](../adr/0016-paired-machines-in-v1-and-the-new-interface.md); contract in
`tests/test_api_v1_machines.py`). `GET /api/v1/machines` (right `session`) answers `{"enabled", "answering", "machines", "log"}`: `enabled` is the
multi-machine mode, `answering` the machine of the setting `machine` ("" for this one), and each machine `{id, name, address, mac, mac_auto, added,
warnings, state, detail, step, shutdown_in_s, wake_failed, models, load, version, update_available, allowed {lead, update, shutdown}, requested, shares
{skills, memory}}`. `state` is `unknown`, `unreachable`, `wake_sent`, `reachable` or `operational`; `shutdown_in_s` the seconds left before a shutdown (null unless `step` is `shutting_down`); `step` the wake or shutdown sequence (`off`,
`waking`, `powered_on`, `lutin_started`, `syncing`, `ready`, `shutting_down`, `updating`) or null. The list never waits for the network: each machine
comes with its last known state and a stale one is probed again in the background (`unknown` until a first answer). A token never leaves.
`GET /api/v1/models` gives `remote`: `[{machine, machine_name, state, models}]`, the machines that answered in the last 40 s (empty while the
multi-machine mode is off).

The actions on a paired machine (stage 2, contract in `tests/test_api_v1_machine_actions.py`) all need `configurator`, as on the old Machines tab:
`POST /machines` `{address, code, name?, mac?}` pairs with the one-time code the other machine shows (`201` and the machine); `PATCH /machines/{id}`
`{mac}`; `DELETE /machines/{id}` unpairs (this machine answers again if it was the one of the setting `machine`) and answers `GET /machines`;
`POST /machines/{id}/actions/{action}` with `wake` (`202 {mac, sent, interfaces, warnings}`), `shutdown` (`202 {shutdown_in_s}`), `cancel-shutdown`
(`200 {cancelled}`) or `update` (`202 {}`); `POST /machines/{id}/rights-requests` `{right: lead | update | shutdown}` (`202 {right}`; the owner answers on
that machine); `POST /machines/{id}/imports/{skills | memory}` answers the counts (`{added, updated, already_there}`, or `{notes_added, notes_skipped,
profile_copied, profile_truncated}`). Who answers by default stays `PATCH /settings {machine}`. Refusals, each before any effect: `404 not_found`
(unknown machine), `400 invalid_request` (a value), `409 machine_refused` (the other machine said no: code refused, right not granted, nothing shared),
`503 machine_unreachable`, `502 machine_error` (it answered something unexpected).

This machine as a node, what it lends to the others (stage 3, contract in `tests/test_api_v1_node.py`). `GET /node` (`session`) answers `{lending, id,
shares {skills, memory}, allow {lead, update, shutdown}, pending_shutdown {in_s, by} | null, requests [{machine, right, date}], authorized [{name, date}],
startup {installed, possible, limits}}`. With the right `configurator`: `PATCH /node` `{lending}` (`409 local_only` to turn it on at the level « this
machine only »); `POST /node/pairing-code` (`201 {code, valid_seconds}`, the code another machine types in `POST /machines`; `409 not_lending` while
lending is off); `DELETE /node/authorized/{name}` (the machine's token stops working; `404` for an unknown name). With the right `local`, from this
machine only (a remote administrator is refused too): `PATCH /node/permissions` `{shares?, allow?, autostart?}` (everything is checked before anything
is written, autostart first since the system may refuse it); `POST /node/requests/{machine}/{right}` `{accept}` (accepting grants the right, refusing
forgets the request; `404` when it is no longer there); `POST /node/shutdown/cancel` (`{cancelled}`). These routes answer `GET /node`, except the code
and the cancel. The protocol between machines (`/api/noeud/*`) does not change.

Conversations led on another machine (stages 6 and 7, contract in `tests/test_api_v1_remote_conversations.py`), all `session` (the two
downloads `read`, like `GET /images/{id}`): this machine relays to the host's own legacy routes (`/api/noeud/relais/…`, only if the host grants
« lead ») and answers in the shapes of the local routes. `GET /machines/conversations` `{conversations: [{machine, machine_name, id, title,
updated_at, message_count}]}` (gathered in the background, none for a machine that stopped answering); `GET /machines/{id}/conversations/{c}`
(the shape of `GET /conversations/{id}`, plus `machine`); `POST …/turns` `{message, replace_from?, images?, attachments?}` (the host's stream,
each event translated; model, mode and approvals are the host's own); `POST …/stop`; `POST /machines/{id}/approvals/{approval}` `{approved,
restore_auto_approval?}` (`remember` only `once`: a lasting rule is the host's to set); `POST …/memory-choice`; `PATCH …` `{title?, pinned?}`;
`DELETE …`; `POST /machines/{id}/images` and `/attachments` (the host keeps the file) and `GET /machines/{id}/images/{image}`,
`/attachments/{attachment}?name=`. Refusals: `404 not_found` (machine or conversation), `403 machine_refused` (the host does not grant « lead »,
its sentence passed on), `409 conflict`, `503 machine_unreachable`, `502 machine_error`, `400 invalid_request` before anything reaches the host.

## Lutin's own version

`GET /status` carries `new_version` (`{version, page, command}` when the check made at launch, at most once a day, found a newer release that was
not ignored; null otherwise; read from the cache, never the network) and `restart` (`{needed, possible}`: `needed` when the access level saved
differs from the running one, a backup was put back, or an update was installed with nothing to restart Lutin; `possible` when a supervisor
starts it again). `POST /lutin/check` (session) asks GitHub now: `{current, latest, new_version}`, `503 unreachable`, `409 not_available` when
the launch keeps no version cache. `POST /lutin/ignored-version` `{version}` (session). `POST /lutin/update` (configurator) starts what
`lutin update --app` does, in the background; `GET /lutin/update` (session) follows it: `{state, lines, before, after, command, can_update,
can_check, can_restart}`, `state` one of `idle`, `running`, `failed`, `up_to_date`, `restarting`, `installed`. Refusals: `409 in_docker` (the
image is replaced instead), `offline`, `turn_running`, `update_running`. `POST /lutin/restart` (configurator): `{restarting: true}`, then Lutin
stops with the code its supervisor restarts; `409 cannot_restart`, `turn_running`.

## Strict offline mode

`GET /offline` (session): `{active, forced, can_turn_off, allowed_hosts, blocks}`; `GET /status` carries `offline` as before. `POST /offline`
(session) turns it on: it only takes something away. `DELETE /offline` (configurator) turns it off, from this machine only, as on the old page.
Refusals: `409 forced` (LUTIN_HORS_LIGNE=1 keeps it on for the launch), `409 not_available` (no configuration file to keep it in).

## What leaves this machine (ADR 0048)

`GET /outbound/policies` (session): `{policies: [{project, name, local_network, internet, changed}], engine: {name, place, host}}`, the project `-` for
what belongs to none. `PUT /outbound/policies/{project}` (configurator) `{local_network, internet, hide_personal?}`. `GET /outbound/log` (session, `?limit=`,
`?project=`, `?kind=`, `?place=`): `{entries, more}`, the latest first; `GET /outbound/log/{id}/text` (session): the exact text that left, `404` once
deleted. `DELETE /outbound/texts` and `DELETE /outbound/log` (configurator). `GET /status` carries `engine.place` (`this_machine`, `local_network`,
`internet`). In the stream of a turn, `sent` `{id, place, service, model, host}` says that the request leaves, and an `error` whose code is
`outbound_refused` carries `details` `{rule, place, host, project, preview}`, `rule` one of `offline`, `policy`, `log`, `price`, `budget`.
An `error` whose code is `engine_start_failed` says that the engine could not start the model; `details` is `{reason, actions}`: `reason` one of
`architecture`, `incomplete`, `unreadable`, `mismatch`, `memory`, `port`, `option`, `unknown`, `actions` among `update_engine`, `installed_models`,
`lighter_model`, `free_memory`, the most useful first.
A `notice` or an `error` may carry `advice`, the changes Lutin offers: `[{setting, value, before, scope, name, why, then}]`, `scope` `everywhere` (a
setting) or `conversation` (an option of it), `then` `continue`, `again` or "". Nothing changes until the caller writes it. What a turn said of a problem
stays on the last message of the conversation, in `said_by_lutin`: `[{kind: error | refusal | notice, text, advice?, engine?, refusal?}]`.

Outside `/api/v1`: `GET /open/{conversation}?path=` (or `?file=`, session) leads to `/shown/{key}/{name}`, the file in the browser. The key is that folder
for twelve hours; the page runs in a sandbox, without any session.

A request to a paid model that its project does not let leave is kept an hour in memory under `preview`. `GET /outbound/previews/{id}` (session):
`{id, conversation, service, host, model, text, bytes, masked, hidden, estimate}`; `POST /outbound/previews/{id}/allow` (configurator) lets the next turn
of that conversation leave, once, within ten minutes; with `{"for": "conversation"}`, all its next turns until Lutin stops: `{conversation}`; the caller then sends the message again.

## Online models (ADR 0047, ADR 0050)

`GET /online/providers` (session): `{providers: [{id, name, site, key_page, key, ready, detail, chosen, free_plan, free}], prices_date, budget}`; `key` says whether there is
one, never its value. `PUT` and `DELETE /online/providers/{id}/key` (configurator) `{key}`: kept once the provider has accepted it.
`GET /online/providers/{id}/models` (session): `{models: [{id, name, context, output, capabilities, price, chosen}], error}`, prices in dollars per million
tokens. `PUT /online/providers/{id}/models` (configurator) `{chosen}`. `PUT /online/prices` (configurator) `{engine, model, input, output}`, null for both to
go back to the listed price; `PUT /online/providers/{id}/plan` (configurator) `{free}`: the key is on the free plan of a provider that has one
(`free_plan`), so it costs 0 $ and needs no budget. `GET /online/place` (session, `?conversation=`, or `?place=&model=` for one that is not made yet):
`{mode, first, online, why, everywhere, own}`, who answers next; `POST /online/prices/refresh` (configurator). `GET /online/budget` (session): `{month, budget, proposed, provider_budgets,
spent, waiting, state, providers, projects, months}`, `state` one of `missing`, `ok`, `alert`, `reached`; `PUT /online/budget` (configurator)
`{month, providers?}`. A turn takes `engine` with `model`: that provider answers this message alone, the settings do not change.
`GET /conversations/{id}/online-advice` (session, `?again=1` when the answer was asked for again): `{advice}`, the online model to offer under the last answer
`{engine, name, model, kind, reason, cost}`, or null; the setting `online_advice` is `off`, `economy`, `balanced` or `quality`.
`POST /conversations/{id}/brief` (session): `{brief, model}`, the last request written again by a model of this machine so that it stands alone (`model` "": none
could, the parts hold what was said). A turn sends it with `brief` beside `engine` and `model`: that text leaves alone, without the conversation nor any tool.

## Web search

`GET /web-search` (session): `{searxng, keys: [{provider, kept, ends_with}], engines: [{id, configured, paused_s, at_home}], can_configure,
offline}`; a key is never sent back, only its last four characters. `engines` is the order in which they are tried (the ones set up first,
then DuckDuckGo and Bing). `PATCH /web-search` (configurator) `{searxng?, keys?: {brave?, tavily?, exa?, perplexity?}}` ("" removes);
`400 invalid_request` for an address or key that cannot be one. `POST /web-search/test` (session) asks each engine separately:
`{results: [{id, ok, count, ms, error, example}]}`; `409 offline`.

## Access

`GET /access` (session): `{level, port, public_url, proxy_ips, saved: {level, public_url, proxy_ips}, restart_needed, address, docker, can_change,
can_restart, remote_admin: {active, can_change}, levels: [{id, title, detail}], warnings: {network, proxy}}`. `PATCH /access` (local)
`{level, understood, public_url?, proxy_ips?}` saves the level for the next start (opening needs `understood: true`). `PATCH
/access/remote-admin` (local) `{active}`. Both are `local`, stricter than the old page's level route: they open the machine, so neither a paired
device nor the remote administration itself may change them. Refusals: `400 invalid_request`, `409 in_docker` (LUTIN_NIVEAU, LUTIN_ADMIN_TOUS).

## Model upkeep

`GET /models/proposals` (session, from the cache, never the network): `{proposals: [{key, kind: update | new | obsolete, model, role, replaces,
replaced_by, size_gb, summary, reason}], errors, checked_at, catalogue}`. `POST /models/check` `{scope: updates | new | all}` checks now (`409
not_available` without a checker). `POST /models/proposals/{key}/applied` (installed: for a role, the model becomes the one chosen) and `DELETE
/models/proposals/{key}` (not proposed again); `404 not_found`. Nothing is installed or deleted by these: the page calls `POST /models` or `DELETE
/models/{name}`. `GET /models/variants?model=` and `GET /models/library?q=&order=&page=&capability=&light=` read ollama.com and judge each size for
this machine (`fit`); `503 unreachable`, `409 offline`.

`GET /models/trust` (session): `{models: {name: trusted}}`, what the person chose; a model that is not listed is trusted unless its name says its refusals
were removed. `PUT /models/trust` (configurator) `{model, trusted}` answers the same. A model that is not trusted asks before each command, write and
connector call, whatever the automatic approvals and the rules say (ADR 0059).

## Measures and managed servers

`GET /bench` (session): `{running, step, queue, error, results: [{model, date, complete, machine, engine, error, speed: {tokens_per_s, load_s,
reading_tokens_per_s}, tests: {tools|code|french|instructions: {points, out_of, details: [{test, ok}]}}, grades}], regressions: [{model, kind,
before, after, engine_changed}], history}`. `POST /bench` (session) `{models: [1 to 8], quick}`: 202; `409 busy`. `GET /engines/comparison`
(session): `{model, outdated, comparable, availability, running, step, error, recommendation, result: {date, mode, engines: [{id, name, model,
ok, errors, load_s, first_token_s, tokens_per_s, reading_tokens_per_s, ram_bytes, vram_bytes}], skipped}}`; `POST /engines/comparison`
(configurator) `{mode: quick | deep}`: 202, `409 busy`.

**The models of any engine, in the same way** (ADR 0020, stage 2), with `{id}` any engine of `GET /engines`; `409 not_chosen` when it is not the engine in use:
`GET /engines/{id}/models` (installed), `…/models/recommended` (what this machine runs well, the largest first, at most five), `…/models/search?q=&page=` (the
catalogue of Lutin, then the library of the engine: ollama.com, Hugging Face, the catalogue of the server; `more` says whether another page follows),
`…/models/variants?ref=` (the precisions of one model: quantisations, files), `POST …/models/check {scope: updates | new}` (the newer versions of what ExLlamaV3
downloaded, or new models that fit this machine, for the servers Lutin manages: `{models, errors}`; `400 action_impossible` for Ollama and llama.cpp, which have the
proposals of `POST /models/check`) (session); `POST …/models/downloads {ref, revision?, confirm: true}` (202) and `DELETE …/models/{name}` (configurator). The search
also reads `order=recent|popular` and `community=1` (ExLlamaV3, LM Studio) and `capability=tools|vision|thinking` (Ollama). A list whose catalogue cannot be read
answers `502 unreachable`. Every model, whatever the engine and the list, is one entry: `{id, name, revision, size_gb, approximate, fit: {level, text}
| null, installed, in_use, summary, download: {possible, reason}, has_variants, incomplete, removable}`. `id` is the name to give to « download »; `revision` the precision to take with it;
`download.reason` says why a model cannot be downloaded (too big for this machine, offline, a format the engine cannot read, already here); `incomplete` is a
download that stopped halfway; `removable` is false for a model Lutin did not put there (`DELETE` answers `400`) and for the models of a server reached by its address. A server reached by its
address (`openai`) lists the models it serves and downloads nothing (`400 action_impossible`). In strict offline mode the search gives the catalogue of Lutin only
(nothing is asked of ollama.com or Hugging Face), and `variants` and `downloads` answer `409 offline`. The older families `/managed-servers/{id}/*` and
`/engines/{id}/library*` were removed at stage 4 (2026-11-22).

**Files of this machine, adapters and draft models** (3.0, llama.cpp managed by Lutin; `api_v1.model_files`). A path is a whole path of this machine: a
`.gguf` file, or a folder for `check`; a path or a link to another machine is refused before the disk is asked.
`POST /engines/llamacpp/files/check {path}` (configurator): `{folder, more, network, files: [{path, name, size_bytes, quantization, architecture, parts,
projector, fit, problem, listed_as}]}`; `problem` says why a file cannot be added, nothing is changed. `POST /engines/llamacpp/files {paths, copy?}`
(configurator): `{added, copying}`; used in place unless `copy` is true (202, then the action `copy_model` of `/activity`). `DELETE
/engines/llamacpp/models/{name}` takes such a model off the list and never deletes its file (action `forget` of `/activity`).
`GET /engines/llamacpp/adapters?model=` and `PUT` `{model, adapters: [{path, strength}]}` (configurator, strength 0.05 to 2): the LoRA adapters loaded with a
model. `GET /engines/llamacpp/drafts?model=` (session) and `PUT` `{model, draft, words?}` (configurator, `words` 1 to 16, an empty `draft` removes it):
`{model, draft, words, in_use, reason, possible: [{name, size_bytes}]}`. `POST /engines/llamacpp/sweep {model, draft, words?}` measures a draft model
with and without, and keeps it only when it is faster. `409` during an answer. Each entry of `GET /engines/llamacpp/models` also has `in_place`,
`missing`, `adapters: [{name, strength, missing}]` and `draft`, without any path.

## GitHub account

`GET /github` (session): `{github: {configured, source: environment | settings}, offline}`, never the token. `PATCH /github` `{token}` ("" removes
it) and `POST /github/test` (configurator). The account is Lutin's (engines' new versions, its own update, third-party skills), so these routes
left `/third-party-skills/github`.

## Engine settings, folders and tuning

`GET /engines/{id}/settings` (session): `{engine, address_changeable, url, key_set, variant, folder, server, advanced, managed_installed,
colibri?, lmstudio?, exllamav3?}`, never the key. `PATCH /engines/{id}/settings` (configurator) with any of `url, key, variant, router,
models_kept, cpu_moe_layers, pinned_version, install_folder, models_folder, server, colibri_model, colibri_port, lmstudio_port, exllamav3_port,
ngram_speculation`. 2.1: `advanced` also carries `ngram_speculation` (on by default) and `ngram_speculation_possible` (this llama-server
lists `--spec-type ngram-cache`).
3.0: `advanced` also carries `cache_type` (`auto | f16 | q8_0 | q4_0`) and `flash_attention` (`auto | on | off`), each with its `…_possible`, and
`cache_refused` (llama.cpp did not start with these choices and runs without them); `PATCH` takes both.
2.1: `GET /engines/llamacpp/tuning` (session) `{state, model, layers, current, trials: [{cpu_moe_layers, tokens_per_s, error}], best, advice}`; `POST /engines/llamacpp/tuning` (configurator) `{model}` starts the search for the best experts placement (202; 400 with the reason when it cannot run, 409 `busy`), `{stop: true}` stops it; nothing is applied (the page then sends `PATCH …/settings {cpu_moe_layers}`). `GET /engines/llamacpp/tuning/models` (session) `{models: [{name, experts}]}`: the installed models, `experts` true for the mixture-of-experts ones, the only ones the page offers (read in their headers, nothing starts; empty for an external server).
`GET`/`PATCH /engines/folder` `{path}`. `GET /engines/measures`, `POST /engines/{id}/measure {model, mode}` (configurator, 202, `409 busy`).
  A measure keeps the speed the planner had predicted, and corrects with it the predicted speeds of the other models of that engine. An
  installed model that was measured says so: `measured` (tokens per second) in the `placement` of its `fit`, `measured: {speed, first_token_s,
  when, reading}` in the `plan` of `GET /engines/{id}/models/plan` (null otherwise). `reading: {tokens, seconds}` (null when the engine does not say
  what it read): the time a text never read before took, up to about 3,000 tokens; each line of `ranking` has it too.
`GET /models/folder`, `POST /models/folder/analysis {path}`, `POST /models/folder/copy {path}` (202), `PATCH /models/folder {path}`, `POST
/models/folder/restart-ollama` (configurator but the first). `GET /calibration`, `POST` (202), `DELETE`, `POST /calibration/apply`. `GET
/machine/advice` `{advice: [{setting, current, advised, text}], dismissed}`, `POST /machine/advice/apply` and `/dismiss`.

## Conversation tools, Git and the actions log

`GET /conversations/{id}/memory` (session): `{mode, own_mode, general_mode, sections, text, measure, first_request}` (`mode` and `general_mode` always `sheet`, `own_mode` null since ADR 0019).
`PATCH …/memory` `{mode?: summary | sheet | null, sheet?: text}` (`mode` accepted and without effect since ADR 0019); `DELETE …/memory/sheet`; `409 turn_running`. `POST …/handover`: `{text,
model}`, `503 engine_unreachable`. `GET …/folders` and `POST …/folders/open {path}` (configurator, `409 cannot_open`). `GET /git` (session):
`{available, reason, setup, branch, files: [{path, state}], total}` (`setup`: git missing or a folder it does not follow, `{state, folder,
refusal, platform}` to offer `POST /health/git-init`, else null); `POST /git/message {files}` (session); `POST /git/commit {message, files}`
(configurator; never a push). `GET /actions-log?n=` (session): `{entries: [{at, conversation, folder, tool, target, outcome, approval, who}]}`.

## Background work

`GET /background-jobs` (session): `{jobs: [{id, name, folder, patterns, instruction, regular, interval_hours, paused, validated, state: waiting
| running | to_validate | done | failed | paused, total, done, failed, message, has_report}]}`. `POST /background-jobs` `{name, folder, patterns,
instruction, regular?, interval_hours?, trial?}` (configurator, 201), `POST /background-jobs/{id}/{pause | resume | restart | validate}` and
`DELETE /background-jobs/{id}` (configurator), `GET /background-jobs/{id}/report` (session): `{text}`.

Recipes (V2 E-3, ADR 0025 points 5 and 5b): `GET /recipes` (session) answers `{recipes: [{name, title, version, goal, parameters, checks,
skills, tools, attempts, hours, steps: [{recipe, values}]}]}` (a file that does not read: `{name, error}`); `GET /recipes/{name}` (session) the whole recipe as it is
shared (`format` 1, no approval in it). `POST /recipes` (configurator) saves one (`201` new, `200` replaced, the version follows the saved
one; `400 invalid_recipe | hidden_characters | invalid_value`, `409 check_refused` for a hardline check); `DELETE /recipes/{name}`
(configurator) answers the list. `POST /recipes/{name}/tasks {project, values?, hours?, autonomous?, approve_checks?}` (configurator, 201)
starts the recipe's mission; without `approve_checks`, a check that needs an approval answers `409 checks_need_approval` with
`error.checks: [{name, command, reason}]` and starts nothing; a check the rules refuse answers `409 check_refused`. A mission answers
`recipe: null | {name, version, checks: [{name, command}], attempts, max_attempts, checking}`.

Ephemeral workspaces (V2 X-1, ADR 0026): `GET /ephemeral-workspaces` lists them; `POST /ephemeral-workspaces` `{project, label?}` opens one from a project (201: `{id, kind, original, work, branch, label, opened}`, a `worktree` for a git repository, else a `copy`); `GET /ephemeral-workspaces/{id}/changes` gives `{added, changed, deleted, conflicts}`; `POST /ephemeral-workspaces/{id}/merge` `{files?}` writes them into the project and answers `{applied, conflicts, refused}`; `DELETE /ephemeral-workspaces/{id}` removes it. Reading is `session`, the rest `configurator`.

Trash (V2 SECURITY-004): the files Lutin's own tools deleted. `GET /trash` (session) answers `{items: [{id, path, root, relative, size, deleted, reason, conversation, occupied}], max_bytes, max_days}`, the most recent first (`reason` is `undo`, `merge` or `snapshot`; `occupied`: a file is at that path now); `POST /trash/{id}/restore` (configurator) puts the file back and answers the item (`404 not_found`, `409 exists` when a file is there: never overwritten, `400 path_refused` when the way leaves its folder or reaches Lutin's data); `DELETE /trash` (configurator) removes everything for good and answers `{removed}`. The bounds are settings: `trash_max_gb` (1 by default, 0.01 to 100) and `trash_max_days` (30, 1 to 3650).

Snapshots (V2 EXECUTION-007, ADR 0026 point 6): `GET /snapshots` (session) answers `{snapshots: [{id, folder, label, reason, taken, partial, files, bytes}], max_files, max_bytes, max_per_folder, max_total_bytes}`, the most recent first (`reason` is `manual`, `merge` (merging an ephemeral workspace takes a partial snapshot of the files it writes) or `mission` (taken before a mission's first turn)); `POST /snapshots` `{project}` or `{ephemeral}` and `label?` (configurator, 201) takes one (`400 bad_source | unknown_project | path_refused`, `404 not_found`, `413 too_large`); `GET /snapshots/{id}/changes` (session) gives `{id, added, changed, deleted}` since the snapshot; `POST /snapshots/{id}/restore` `{files?}` (configurator) puts the folder back, all or the chosen files, and answers `{id, restored, removed, refused}` (what it replaces or removes goes to the trash; `refused` lists the paths that left the folder or met a link). The bounds are settings: `snapshot_max_gb` (1 by default, 0.01 to 50), `snapshots_per_folder` (20, 1 to 200) and `snapshots_total_gb` (5, 0.05 to 500).

Docker workspaces (V2 X-2, ADR 0026), optional: `GET /docker-workspaces` (session) answers `{docker: {available, reason, message, version}, image, network, workspaces: [{id, folder, source, label, opened}], containers: [{id}]}` (`reason` is `no_cli`, `daemon_down`, `denied`, `timeout` or `error`; `containers` lists only the containers that carry Lutin's labels, and only when Docker answers); `POST /docker-workspaces` `{project}` or `{ephemeral}` and `label?` (configurator, 201) makes the folder of a project or of an ephemeral workspace a Docker workspace, so that its commands run in a hardened container (`503 unavailable` when Docker is not usable, `400 no_image` when the image is not on the machine: nothing is pulled, `400 bad_image | refused | bad_source | unknown_project`, `404 not_found`); `POST /docker-workspaces/cleanup` (configurator) removes the leftover containers of this installation's workspaces and answers `{removed}`; `DELETE /docker-workspaces/{id}` (configurator) removes the workspace and its container, never the folder. The settings `docker_image` (the image, `python:3.12-slim` by default) and `docker_network` (boolean, false: no network in the container; strict offline mode keeps it off) are read and written with the others.

Followed jobs (V2 X-3, ADR 0026; contract in `tests/test_api_v1_followed_jobs.py`): the long commands the model started with `suivre`. `GET /jobs` (`session`) answers `{jobs: [state]}`, a state being `{id, command, folder, conversation, pid, started, ended, exit, reason, timeout, running, seconds}` (`reason` is `cancelled`, `timeout`, `log_full`, `lutin_stopped` or `lost`, else null); `GET /jobs/{id}` (`session`) answers the same state plus `output`, the end of what the job printed; `POST /jobs/{id}/cancel` (`configurator`, a JSON object as body, `{}` is enough) stops the job and its sub-processes, nothing else, and answers its state (a job already over is answered as it is). An id that is unknown or not shaped like `j-` and hex digits is `404 job_not_found`.

Diagnostics of jobs and workspaces (OBS-004). `GET /diagnostics` (session) is read-only and answers `{jobs, ephemeral, docker, leftovers}`: for the followed jobs
`{count, running, finished, lost, log_bytes, items: [{id, state, seconds, exit, reason, log_bytes}], leftovers}`; for the ephemeral workspaces `{count, bytes,
items: [{id, kind, bytes, size_complete, age_days, original_present, work_present}], leftovers}`; for the Docker workspaces `{available, reason, count, items:
[{id, source, folder_present, containers}], containers: [{id, workspace, state, size}] or null, leftovers}` (`null` when Docker does not answer). A leftover is
`{kind, id}`: `lost` (Lutin stopped while the job ran), `log_without_state`, `unreadable_state` or `unreadable_record`, `original_gone`, `work_missing`,
`folder_without_record`, `folder_gone`, `container_without_record`; `leftovers` is the total. Nothing is stopped, removed or repaired (the cleanup and the
destruction stay their own routes), and no command, folder or label is reported. `lutin doctor` prints the same findings after the others.

## Documents, notes and the search by meaning

`GET /documents` (session): `{folders, formats, files: [{name, passages}], errors, max}`; `GET /documents/search?q=`: `{passages: [{source,
title, extract, conversation}]}`, `400` for vague words. `GET /notes`: `{notes: [{line, date, text}]}`; `POST /notes {text}` (201); `DELETE
/notes?line=` (`404 not_found`). `GET /search-by-meaning`: `{active, model, installed, installation: {state, done_bytes, total_bytes, error}}`;
`POST /search-by-meaning/install` (configurator, 202, `409 offline`).

After the data update M-4 the notes are the memory centre (V2 P-3, ADR 0023), all routes `session`, `409 memory_not_migrated` before it:
`GET /memories?scope=user|project|all&project=&status=active|deleted&q=` answers `{memories: [{id, scope, project, kind, text, status,
importance, created_at, updated_at, version}]}` (`q` searches by words, among the forgotten ones with `status=deleted`); `GET /memories/{id}` adds `history` (each version: `version`,
`author`, `source`, `reason`, `time`, `before`, `after`); `POST /memories {text, kind?, scope?, project?}` (201); `PATCH /memories/{id}
{text?, kind?}`; `DELETE /memories/{id}` forgets (a version, kept); `POST /memories/{id}/restore {version}`; `POST /memories/{id}/purge
{confirm: true}` deletes for real, history included (right `configurator`). A text holding a key is refused (`400`).

After the data update M-6 what Lutin learns is a proposal the person validates (V2 A-1, ADR 0024), all routes `session`, `409
proposals_not_migrated` before it: `GET /proposals?status=proposed|validated|refused|undone` answers `{proposals: [{id, kind, target, text,
evidence, origin, confidence, job, status, created_at, decided_at, decided_by, memory_id}], waiting, automatic}` (`waiting` counts the
proposed ones; `automatic` lists the kinds the setting `learning_auto` writes without asking, `decided_by` `auto` for them). `POST
/proposals/{id}/accept {text?}` writes the memory (changed first when `text` is given; a key in it is refused with `400` and decides nothing),
`POST /proposals/{id}/refuse` writes nothing, `POST /proposals/{id}/undo` forgets the memory of an accepted one. A proposal already decided
answers `409 conflict`. `?kind=` keeps some kinds (comma-separated; `400` for an unknown one): the memory centre asks for `fact,preference,
decision,lesson`, the skills block for `skill_archive`, the curator's (V2 A-3). Accepting an archive moves `skills/NAME.md` to
`skills/archive/` (out of the model's list; a locked skill `409`, an edited text `400`), undoing it moves it back. `POST /curator/run
{dry_run?}` (configurator) makes the curator look now: `{dry_run, found: [{skill, name, title, idle_days, last_used}], skipped: [{skill,
reason: locked | scheduled | waiting | recent | merging | unsafe | too_big}], proposals: [id], duplicates: [{keep, other, keep_name, other_name, keep_title, other_title, form: file | folder, reasons: [name | text], similarity, files}], refused: [{keep, other, reason: file_conflict | archive_exists | unsafe, files}]}`; a dry run proposes nothing.

Duplicate skills (V2 LEARNING-007, `skill_merge.py`): two sheets of `skills/`, or two folders of `.claude/skills/`, whose names are of one family (`deploy`, `deploy-v2`, `deploy copy`) or whose texts are near-identical (85 % of their word triples) get ONE `skill_merge` proposal (`target: {skill, other}`; `draft` is the merged text: the text of the skill kept, the one used or changed last, plus the blocks of the other it lacks, under one heading). A locked skill, a skill a task names, a skill with a proposal waiting and a skill already in a merge are left aside; a sheet and a folder are never paired. Accepting (`POST /proposals/{id}/accept {text?}`, the merged text may be edited first, `400` with a key or a hidden character in it) copies into the kept folder every script, template and reference of the other, writes the merged text as a version (author `user`) and archives the other whole (`skills/archive/`, `.claude/skills-archive/`); `409 conflict`, nothing done, when either skill or its files changed since the proposal, when a file of the same name differs in the two folders (such a pair is never proposed: `refused`, `file_conflict`), when a skill is locked or the archive name is taken. Undoing gives the kept skill its exact bytes back, removes the files it received and brings the other back (`409` while the kept skill or a received file changed since). Putting the archived skill back (`POST /skill-archive/{name}/restore`) undoes the merge. A merge is never automatic.

`POST /learn {path?, text?, name?}` (configurator; exactly one of `path`, a project file, and `text`, a pasted text; V2 LEARNING-004) asks the engine for a skill drafted from the document and answers the new `skill_new` proposal (`201`; `draft` is the text to read). The draft is checked first (seven sections in order, none empty, no key, no invisible character, every command named exists and is not always refused): `400` with the code `missing_commands` (`error.commands: [{command, reason}]`), `unsafe_command`, `invalid_draft`, `secret` or `hidden_characters`; `409 busy` while a reply is being written, `409 exists` when the skill exists; `502 no_answer` when the engine says nothing. Accepting a `skill_new` proposal (`POST /proposals/{id}/accept {text?}`) writes `skills/NAME.md` (`409` if it exists), undoing removes it unless it changed.

`GET /learning/timeline?limit=` (session, 1 to 500, 100 by default; V2 A-4) answers `{events}`, the newest first: each decided proposal
(`type` `proposal`: `id`, `kind`, `text`, `status`, `by`) and each skill version (`type` `skill_version`: `skill`, `version`, `by`, `source`,
`deleted`), all with `time`; `409 proposals_not_migrated` before M-6. `GET /skill-archive` (session): `{skills: [{name, title}]}`, the
skills in `skills/archive/`. `POST /skill-archive/{name}/restore` (configurator) puts one back (its archive proposal, if any, is undone;
`404` not archived, `409 conflict` a skill of that name is there) and answers the archive left.

`POST /learning/trajectories {conversation, consent}` (configurator, so this machine only; V2 LEARNING-015, `trajectory.py`) writes the trajectory of a conversation of this machine for evaluations: a local file `trajectories/trajectory-<digest>-<date>-<time>.json` of the data folder, never sent (no route sends or downloads it). Without `consent: true` (the literal `true`): `400 consent_required`, nothing done. The file has the shape of a recording of the evaluation suite (`format`, `task`, `requests`, `tools`, `approvals`, `events`, `saved`, here with `requests`, `tools` and `approvals` empty) plus `turns` (one line per request: `request`, `tools`, `answer`, `messages`); it holds the saved messages (role, text, tool calls, tool name, reasoning; pictures only counted) and the events the store kept, anonymised: secrets removed by the shared detector, then the work, data, home and temporary folders and any other path (`<WORKDIR>/src/a.py`, `<PATH>/name`), the names of the user and of the machines (this one and the paired ones) as words, e-mail addresses, IP addresses, numbers of nine digits or more, long mixed tokens. A last pass refuses the export when a leftover of this machine's identity or a secret is still in it: `409 leak` or `409 secret`, `409 too_big` over 20 MB, `404` for an unknown conversation, nothing written. Answers `201 {file, path, size, turns, messages, events, removed: {kind: count}}` (the counts, never what was found). `GET /learning/trajectories` (session) answers `{trajectories: [{name, size, created}], folder}`; `DELETE /learning/trajectories/{name}` (configurator) deletes one (`404` when it is not one of ours: nothing else in the folder is reachable) and `DELETE /learning/trajectories` deletes them all (`{deleted}`). `<digest>` is a one-way digest of the conversation identifier: deleting a conversation (`DELETE /conversations/{id}`, or any other way it goes) deletes the exports whose name carries its digest, and only those; the link needs no other record, so it survives a restart and covers the exports made before.

## Skills

A skill is a sheet of the work folder (`skills/NAME.md`): the model sees its title and its « À lire quand… » line, and opens it when it needs it.
`GET /skills` (session): `{skills: [{name, title, read_when, locked, hidden}]}` (`hidden`: the characters the model reads and the screen does not show, V2 E-4); `GET /skills/{name}`: `{name, text}`; `POST /skills {name, text}` (201,
`409 exists`), `PATCH /skills/{name} {text}`, `DELETE /skills/{name}`: configurator (the machine itself). After the data update M-6 every change
is a version (V2 A-2, ADR 0024): `GET /skills/{name}/versions` (session) answers `{name, versions: [{version, text, author, source, time}],
locked}`, the newest first (`author` `file` is the text before the first change followed, then `user` or `model`; `source` a conversation,
`page`, `undo` or `version N`; a deletion is a version with an empty text), `409 skill_versions_not_migrated` before M-6; `POST
/skills/{name}/restore {version}` (configurator) writes that version's text again as a new version (a deleted skill comes back; the deletion
itself `400`). `GET /deleted-skills` (session) lists the skills of `skills/` whose last version is their deletion: `{skills: [{name, deleted,
version}]}`, `version` being the last one with a text (empty before M-6). `POST /skills/{name}/lock {locked}` (configurator) answers `{name, locked}`: a locked skill is refused to the model's tools, even
with an approval; the page still changes it. Whatever the settings, the model's write and edit tools never write a skill (`skills/`,
`.claude/skills/`) without asking.

## Slash commands

`POST /conversations/{id}/compact` (session): `{before, after, sheet}`, `409 turn_running`. `GET /project-commands`: `{commands: [{name,
description}]}` (the `.claude/commands` of the work folder); `GET /project-commands/{name}?args=`: `{text}`, the message the command makes
(`404 not_found`). The other commands are carried out by the page with the routes it already has.

## Files of a project

`GET /conversations/{id}/place` (session): `{place: {project, path, exists}}`, the folder of a conversation in its project (`null` without a
project). `GET /projects/{id}/folder` (session), `?path=` a folder, `?q=` a search by name under it, or `?conversation=` what a conversation wrote:
`{path, full_path, folders: [{name, path}], files: [{path, name, size_bytes, date, text, keys}], truncated, can_open}`; `keys`: a file of keys, whose
content is never served. `GET …/folder/text?path=`: `{path, text, stamp}`; `PUT …/folder/text {path, text, stamp}`: `409 changed` when the file is no
longer the one that was read. `POST …/folder/rename {path, name}` (`409 exists`), `POST …/folder/delete {path}` (to the trash, answers its id) and
`POST …/folder/restore {id}` (session; only what was deleted from this project). `GET …/folder/download?path=` (reading). `POST …/folder/open {path,
reveal}` (configurator, on the screen of the machine). A path that leaves the folder, or a file of Lutin's rules, is `path_refused`.

## Created files and locations

`GET /created-files` (configurator), `?conversation=<id>` for the files of one conversation: `{files: [{id, kind, name, path, size_bytes, date, conversation, conversation_exists}], total_bytes}`;
`POST /created-files/delete {ids}`: `{deleted, freed_bytes, skipped}`; `POST /created-files/{id}/open-folder` (`409 cannot_open`). `GET
/locations` (configurator): `{locations: [{key, name, path, explanation, exists, size_bytes, disk: {free, total, root}}], data_detail}`.

## Last gaps

`POST /mcp-connectors/demo` (configurator, 201). `GET /helper-programs` (session): `{programs: [{name, label, help, installed, by_lutin,
version}]}`; `POST /helper-programs/{name}/install` (`409 offline`) and `DELETE /helper-programs/{name}` (configurator). `PATCH
/conversations/{id}/messages/{index}` `{pinned}`: `{pinned, count}`; with `{content}` instead, the text of an answer is replaced by the person's (marked
`edited`) and the conversation is returned. `PUT /conversations/{id}/messages/{index}/version` `{at}` puts another version of a request on screen, with what
followed it: the message holds `versions: {at, count}` (`at` from 0), and the conversation is returned; no file changes. Both answer `409 turn_running` during an answer. `POST /web-search/preview` `{q}` (session): `{query, removed, reasons,
results: [{title, url, extract, date, source, domain}]}`, never sent to the model; `409 offline`.

## Data migrations and traces (V2)

`GET /data-migrations` (session): `{version, latest, pending: [{name, version, adds, reads}], done: [{name, done_at, report}], network_share}`.
`POST /data-migrations` (configurator) is the person's agreement: a backup first (`sauvegardes/avant-v2-<names>-<date>.zip`, the database as it is
and its conversations as JSON files, read back before anything changes), then every migration that waits, each in one transaction with its
version: `{done, backup, version}`, `done` empty when nothing waited; `409 migration_refused` on a network share or when the backup cannot be
written, and nothing changed. A new database gets every migration at once; `lutin serve --migrate`, or the setting `auto_migrate`, agrees at start
(docs/v2/MIGRATION_AND_ROLLBACK.md).

After migration M-2 the events of the conversations are kept in the store under the setting `traces`: `metadata` (the default: types, times,
seq, numbers, tool names; every text becomes `{"chars": n}` and every list `{"items": n}`), `content` (the events as sent, secrets removed by the
shared detector, brought back to metadata after `trace_retention_days`, 30 by default) or `off`. The last 5,000 events of a conversation are kept;
deleting a conversation deletes them. `GET /conversations/{id}/trace` (session): `{level, stored, notice, events: [{id, type, seq, time, task,
workspace, correlation, category, duration, stage, level, payload}]}`, types under their v1 names; `stage` is the fixed stage of the runtime the event comes from (below); a row that no longer reads is `damaged` at its place.

OTLP export (OBS-006, ADR 0027 item 7), optional and off. The settings `otlp_export` (boolean), `otlp_endpoint` (`http(s)://host[:port]`, no credentials),
`otlp_allow_remote` and `otlp_content` (booleans) are read with the others and written by `PATCH /settings/tool-safety` (configurator): they decide what leaves
the machine. With the export on, the turn that just ended is sent in the background to `<endpoint>/v1/traces` as OTLP/HTTP JSON (a span per turn, per run of one
stage and per tool call; trace id made from the conversation and the turn's first `seq`, so a turn sent twice has the same ids). `POST
/conversations/{id}/otlp-export` (configurator) `{turn?}` sends the turns now and answers `{spans, requests, turns}`; 409 `otlp_off`, `otlp_offline` (strict
offline mode: never), `otlp_bad_endpoint`, `otlp_remote_not_allowed` (the address is not this machine and `otlp_allow_remote` is off); 502 `otlp_unreachable`.
Redirections are not followed, no proxy is used, no header is added (an address that asks for a key is not supported). The text of messages is never sent unless
`otlp_content` is on, and then only what the trace level kept.

Replay (OBS-002). `GET /conversations/{id}/replay` (session) rebuilds from those stored events what the person saw: `{conversation, level,
events, stored, notice, turns: [{turn, first_seq, last_seq, started, ended, duration, outcome, failure, never_completed, steps}]}`. A turn ends at
its `end` event; `outcome` is `completed`, `failed`, `stopped` or `unfinished` (Lutin stopped before the end). A step is `{seq, time, kind, category,
data, summary}` (`kind` under the v1 names; consecutive `text` pieces are one step with `chars` and `pieces`; a `tool_call` has `completed`, `result_seq` and
`duration`). A tool call without a stored result is `never_completed`, and is not run again. `failure` is `{seq, category, retry, person, model}`: the
category of the failure taxonomy and what its strategy says. `?turn=N` keeps one turn (404 past the last, 400 for a bad number). Read-only: nothing runs,
and at the metadata level the steps hold lengths and counts, never the text. The command `lutin replay <conversation> [--turn N] [--json]` reads the
database file read-only and gives the same. Each step has its `stage` and each turn its `stages`, the path it went through.

Stages (OBS-005). The runtime of a turn has fixed, named stages, not hooks: `accept` (`start`, `queued`), `prepare` (`context`, `status`), `model` (`text`,
`thinking`, `tokens`, `speed`, `provider`), `security` (`dry_run`, `approval_request`, `auto_approval_*`, `approval_unavailable`), `tool` (`tool_call`,
`tool_result`), `plan` (`tasks`, `plan_proposal`, `form_request`), `notice`, `failure` (`error`, with its `category`) and `close` (`end`). The stage is a property of the
event type (`src/lutin/stages.py`), so it is in the envelope and in the stored trace but not in the stream the page reads, and two traces compare stage by
stage. An event type this version does not know has an empty stage.

Metrics (OBS-003). `GET /local-figures` (session; also `/metrics`, its first name, which ad blockers cut in a page) computes counts and durations from the stored events, through the same turns as the replay; nothing else is
collected and nothing is sent: `{events, conversations, turns: {count, by_outcome, seconds}, tools: {name: {calls, completed, never_completed, failed,
seconds}}, models: {name: {turns, model_calls, generated_tokens, seconds}}, engines: {name: {turns, failed_turns, answers_after_fallback}}, failures:
{category: {count, by_event}}, stages: {stage: events}, tokens: {generated, context_peak, model_calls}, model_seconds, stored, notice}`. `seconds` is `{count, total, mean, max}`
over the durations that could be measured (no mean when none). Tokens are the engine's own figures (Ollama gives them; an engine that does not leaves them
empty). The engine of a turn is known only from `provider` events (the fallback chain); the other turns are under `default`. `conversation=` keeps one
conversation (404 when unknown), `since=` an ISO date or time (400 otherwise) keeps the turns that started at or after it. Cost, RAM, CPU, GPU, workers and
workspace times are not events yet. The command `lutin metrics [--conversation ID] [--since DATE] [--json]` reads the database file read-only.

The changes of a request (ADR 0030). `GET /conversations/{id}/changes` (session) shows the last undoable request, or the one `?turn=` names
(404 when it is not undoable any more): `{undoable, turn, commands, turns: [{id, at, files, commands}], files: [{path, state, binary, diff,
added, removed, changed_since, too_big}]}`, `turns` newest first (the last `undo_turns` requests that changed files). `POST
/conversations/{id}/changes/undo` with `{turn?, path?, force?}` puts the files back: a file changed since is skipped unless `path` names it
with `"force": true`; a file over `undo_file_max_mb` has no copy (`too_big`) and stays. The answer adds `restored`, `skipped` and
`not_undone` (the commands of that request: never undone) to the changes of the last request. 409 `turn_running`, `nothing_to_undo`.

Going back to before a request (roadmap F.4). `GET /conversations/{id}/rewind?index=n` (session) says what it would do and changes nothing:
`{messages, files: [{path, changed_since}], commands, lost}` (`index`: the place of one of the person's requests; `lost`: the requests too old
to put their files back). `POST /conversations/{id}/rewind` `{index, files?}` does it: the messages from that request on leave, their files are
put back unless `files` is false, and the conversation as it was is kept as a copy. Answer: `{copy, restored, skipped, not_undone}`; a file
changed since is in `skipped`. 409 `turn_running`.
Before M-2 it answers `stored: false` with a notice and no event.

The OpenAI-compatible endpoint (API-006, ADR 0035). Off by default, outside `/api/v1`: `POST /v1/chat/completions` and `GET /v1/models`, answered by
`lutin.server.openai_api`, in OpenAI's shapes (`{"error": {message, type, param, code}}`). While it is off every address under `/v1` answers 404. The
caller is a token made for it (`Authorization: Bearer lutin-...`, good for these two routes only) or an authenticated session with the page token (never a
device paired read-only); else 401 `no_session` or `invalid_api_key`, 429 after ten wrong tokens in a minute. It runs no tool and reads no file: a request
that offers tools or holds tool calls, an image or a role `tool` is 400 (`tools_not_supported`, `unsupported_content`, `unsupported_role`); a model that is not
installed is 404 `model_not_found`; at most two answers at once (429, `Retry-After`); a body over 2 MB is 413; every refusal reads the body first. `stream: true`
answers with server-sent events and `[DONE]`.

Its management, `/api/v1/openai-endpoint`: `GET` (session) `{enabled, base_url, routes, can_configure, limits}`; `PATCH` (configurator) `{enabled, understood}` (turning on
needs `"understood": true`, else 400 `confirmation_required`); `GET /openai-endpoint/tokens` (configurator) `{tokens: [{id, name, created, expires, last_used, expired}]}`;
`POST /openai-endpoint/tokens` `{name, days?}` (1 to 365, 30 by default) answers 201 with the token and its `secret`, shown this once (only a fingerprint is kept), 409
`conflict` at 20 tokens; `DELETE /openai-endpoint/tokens/{id}` revokes at once (404 `not_found`).

## The description for programs

`GET /api/v1/openapi` (session): every route in OpenAPI 3.1, made from the route table at each call: its right (`x-lutin-right`), its parameters, the size
of the body it takes (`x-lutin-max-bytes`) and the words of its handler. The fields of a body or an answer are in the words, not in a schema.

## What v1 keeps

- The security model, unchanged: Host and Origin checks, page token on every `/api/` request, session by PIN pairing, approvals.
- Stored data is not touched by v1: it is a second door to the same state. The storage migration is a separate piece of step 3.
- Files (`/image/`, `/piece/`, `/fichier/`, `/ouvrir/`) move under `/api/v1/files/…` with the same sandboxing headers.

## Order of work

1. Route table and dispatcher in the server (declared rights, error codes), serving the existing French routes first: no behaviour change, proven by the two contract tests.
2. `/api/v1` routes added to the table, one area at a time, each with contract tests on its fields (request, answer, errors).
   Order follows the screens of the new interface: status and settings, conversations and the stream, models and engines, then the rest.
3. The old routes are removed when the old page is: done at 1.0 (ADR 0022), but for the sign-in, the protocol between machines and the eleven
   routes of its relay, reached only through `/api/noeud/relais`.

## Open points

- Field-by-field description of the 184 routes: produced area by area in step 2 of the order above, not in advance.
- Whether paired machines keep a French-named protocol during a transition (they can only talk to the same version today): to decide when `/node/v1` is written.
