# ADR 0038 — A tree of summaries of a project, written while Lutin rests

Status: **accepted** by the maintainer on 2026-12-11, with the rule that a remote engine never gets a job in the
background, only « run now » (decision 4). (2.2, step 2 of `docs/v2/PLAN_2_2.md` §3.6). Chosen by the maintainer on
2026-12-10 (multiple-choice questions): the summaries are written by the auxiliary model when one is set, otherwise by the chat
model, never by unloading a model; the map is turned on per project, in its Map tab, off by default; the work starts
after two minutes without an answer; a model that is not in memory is loaded only when no other model is; the Map tab
has the whole tree, its sources, its state, « regenerate » per node, and pause, run now and off for the project.

## Context

Step 1 (ADR 0036) indexed the files of a project for the recall and created `map_nodes` empty. A local model with a
window of 8k to 32k tokens still cannot read the conversations of a project again to answer « what did we do about X »:
it needs a tree it can open level by level (plan §3.1 to §3.4).

What exists and is reused:

- the conversations of a project (`conversations.project`, ADR 0029), read through `store`;
- `agent.engine.side_chat`, which asks the auxiliary model of a function and falls back to the main model;
- `turn_state`, which knows the turns in progress, and `agent.scribe.SCRIBE_LOCK`, held while the sheet is written;
- `loaded_resources`, which lists the models Ollama and Lutin's llama.cpp hold in memory;
- `turn_secrets.mask` (ADR 0037) and `prompt_injection.guard` (the check of `rappeler`'s result).

There is no lock that serialises every model call: « idle » has to be defined.

## Decision

1. **Four levels, cut without a model.** A conversation is cut into **parts** of about 6,000 characters, at message
   boundaries, from its start: a message added at the end changes only the last part. Each part keeps the range of its
   messages. The text of a part is the person's and Lutin's messages and a short line per tool result (name and 300
   characters), masked by `turn_secrets.mask` first: a conversation saved before 2.2 may still hold a secret.
   - A **part** gets a gist (2 to 4 sentences) and keywords, from one call.
   - A **conversation** gets a summary of its parts' gists, from one call; a conversation of one part takes the gist
     of that part, with no call.
   - **Topics** group the conversations by shared keywords, without a model. The keywords of a conversation are those
     of its parts, the most frequent first. Repeatedly, the keyword shared by the most conversations not yet placed
     (two at least; ties: alphabetical order) becomes a topic with them; the conversations left go to « Autres ». A
     part that is to be written again keeps its keywords until it is: the topics do not move meanwhile. A topic gets
     a summary of its conversations' summaries, from one call (none for a single conversation).
   - The **project** gets a summary of its topics, from one call.
   Node ids are stable: `part:<conversation>:<n>`, `conv:<conversation>`, `topic:<project>:<keyword>`,
   `project:<project>`.

2. **The queue is the difference, not a table.** Each node keeps the hash of what it was written from (`source_hash`:
   the text of a part, or the hashes of the nodes below it) and the prompt version. The work left is the list of nodes
   whose hash or prompt version differs from what the conversations give now, in order: parts of the most recently
   changed conversations first, then conversations whose parts are all done, then topics, then the project. Nothing
   is stored besides the nodes, so a stopped run resumes where it was, and no data update is needed (`map_nodes` came
   with M-7). A node whose conversation left the project, or was deleted, is removed. At most the 200 most recent
   conversations of a project are mapped.

3. **One job at a time, only at rest.** One thread for the whole of Lutin looks every 10 seconds. It takes a job only
   when the map of a project is on, no turn has run for two minutes (`turn_state`), and the scribe is not writing. One
   job is one model call, at temperature 0.2, with a cap of 400 tokens, timed out after 300 seconds. When a turn starts,
   no new job is taken; the one running ends. « Run now » skips the two minutes, never a turn in progress.

4. **The model: the person's, never unloading one.** The model is the auxiliary model of the summaries
   (`auxiliary_models.SUMMARIES`), otherwise the chat model of the project (its preset applied). A job runs when that
   model is in memory, or when the engine holds no model at all. When another model is in memory, the job waits. A
   remote engine never gets a job in the background (the conversations would leave the machine without a request of
   the person); « run now » and « regenerate » do send it, as the person asked.

5. **Per project, off by default.** The state of a project's map is `off` (the default), `paused` or `on`, in the
   setting `carte_projets` ({project: state}, `off` being the absence of the project; v1 `project_maps`). The Map tab
   changes it through the map's route. Turning a map off keeps its nodes; `paused` keeps
   them and stops the work. The measure of step 5 decides the default.

6. **What the model reads is data.** The text sent to summarise is fenced and the model is told it is data to
   summarise, never an order; it has no tool. A summary in which `secret_detector` finds a secret is redacted before it
   is written. The tool `carte(noeud?)` gives the root (the project and its topics) or the children of a node: titles,
   summaries cut to four lines, ids, dates, at most 2,000 characters; its result goes through `prompt_injection.guard` as
   `rappeler`'s does, source « memory » (the person is told, the automatic approval is suspended). It is read-only and offered only when the conversation's project has a map
   that is on and holds at least one node.

7. **The Map tab.** In a project: the tree (project, topics, conversations, parts) with each node's summary, its
   sources (a link to the conversation, the range of messages), whether it is up to date, and « regenerate » (the node
   is written again first, then what is above it). For the project: the state (off, paused, on), « run now », and how
   many jobs are left. The routes: `GET /api/v1/projects/{id}/map`, `PUT /api/v1/projects/{id}/map/state`,
   `POST /api/v1/projects/{id}/map/run`, `POST /api/v1/projects/{id}/map/nodes/{node}/regenerate`.

## What this does not cover (later steps)

- `lire_source`, `sous_question` and the index line in the system prompt (step 3); the model opens a conversation's
  range through the Map tab's link, or with the existing tools.
- Decisions (step 4): no decision is drawn from the summaries yet.
- Vectors for grouping topics: keywords only.
- The files of the project's folder: they are in the recall (step 1), not in the tree.

## Consequences

- A project with its map on asks the model about one call per 6,000 characters of conversation, once, then one per
  part that changes. On a slow machine this takes hours for a large project; it only runs at rest and can be paused.
- A summary can be wrong. Each node shows its sources; the person can regenerate it.
- The setting adds one key; the nodes are derived data, deleted with the project or by turning the map off and
  emptying it (`map_tree.clear`).

## Way back

Leave every map `off`: nothing runs and `carte` is not offered. Removing the feature means removing `map_tree.py`,
`map_jobs.py`, the routes, the tool and the tab; `map_nodes` stays (it is harmless when empty).

## Implementation (2.2 step 2, 2026-12-10)

- `src/lutin/map_tree.py`: the parts, the prompt and its fence, the reading of the reply, the keywords of a
  conversation, the topics.
- `src/lutin/map_jobs.py`: the state of a project's map (`carte_projets`), the nodes, the work left (`pending`), one
  job (`run_one`), `regenerate`, `clear`, `tree`, the tool's text and when it is offered, the runner (`Runner`, its
  thread started by `startup.start_server`, stopped by `app_context.close_parts`).
- `src/lutin/core.py`: the setting and its cleaning. `src/lutin/tools/definitions.py`, `tool_table.py`,
  `change_review.py`, `agent/tool_calls.py`, `prompt_injection.py`: the tool `carte`, read-only, offered only when the
  map is not off and holds a node, its result checked as `rappeler`'s.
- `src/lutin/api_v1/project_maps.py`: the four routes (rights: reading, running and regenerating for a session;
  the state for the configurator).
- `frontend/src/components/ProjectMap.svelte`, `frontend/src/lib/project_map.ts`: the Map block of a project.
- Tests: `tests/test_map_tree.py` (parts, topics, the work left, its order and increments, secrets, rest, model
  loading, remote engine, the tool's text), `tests/test_map_tool.py` (the tool in a real turn, when it is offered, the
  routes), `frontend/src/lib/project_map.test.ts`. Each guard checked by a mutation.
