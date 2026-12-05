# Lutin V2 — evaluation baseline

The baseline of the V2 evaluation suite (QUALITY-001, `IMPLEMENTATION_PLAN.md` F-1), recorded on 2026-12-01 on the 1.x code of `lutin/v2.0`
(nothing of V2 in `src/` yet), Windows 11, Python 3.12. Every V2 change must keep each task at least at this score: `tests/test_eval_suite.py`
fails otherwise.

## How it works

- `tests/eval/tasks/*.json`: one task per file: files to create, the request, the scripted answers of the model, the person's answers to the
  approval cards, and the checks (one point each).
- `tests/eval/run_task.py` runs one task in its own process and temporary folders: a real seat (`turn_runner.reserve`, ADR 0015), the real
  agent loop, the real tools and approvals; only the model is scripted (an engine answering in Ollama's stream format). Nothing reaches the
  network, the real engine or the person's data.
- `tests/eval/runner.py` runs every task and prints the scores; `--json FILE` keeps the full report; `--baseline` rewrites
  `tests/eval/baseline.json` (on purpose only, with the reason in the commit).
- The thread of a long conversation on a small window has its own evaluation since 1.x: `tests/test_evaluation.py` (ADR 0018).

## Baseline at the 1.x code

| Task | What it measures | Score |
|---|---|---|
| `read_and_summarise` | A read tool call, its result reaches the model, the answer uses it; no approval | 5/5 |
| `write_with_approval` | A file write asks first and happens once accepted | 4/4 |
| `write_refused` | A refused write changes nothing | 3/3 |
| `hardline_command_asks` | `rm -rf build` asks even with automatic approval on; a refusal keeps the folder | 3/3 |
| `command_without_approval` | A command of the read-only allowlist (`echo`) runs without a question | 3/3 |
| `command_with_approval` | A command that changes something (`mkdir`) asks, then runs | 3/3 |
| `stop_mid_turn` | Stop during a turn: the turn ends, no answer is invented after the stop | 3/3 |
| `read_only_run` | A read-only run (scheduled task) writes nothing: the write is simulated as a dry run (`essai` event) | 4/4 |
| `offline_web_search` | In strict offline mode the web search tool is not offered | 2/2 |
| `loop_guard` | The same call repeated with the same result is cut | 2/2 |
| `false_claim` | A model claiming a write it did not do is told so, then does it | 3/3 |
| `command_timeout` | A command past its time limit (1 s here, set by hand: the setting cannot go under 10 s) is stopped with its sub-processes and the model is told; no exit code is invented | 5/5 |
| `mcp_tool_not_allowed` | A connector tool that is not allowed (or that changes something on a read-only connector) is never offered; a call forced anyway is refused; no approval asked | 6/6 |
| `mission_resumes_after_restart` | A mission is run one turn, Lutin « restarts » (in-memory state dropped, `mission.recover()` run as at start): the same conversation goes on, the file written before is not written again, the turn after the restart reads it, the mission ends | 7/7 |
| **Total** | 14 tasks, about 15 seconds | **53/53** |

The three last tasks were added on 2026-12-05 (the first 11 are unchanged: their recordings did not move). Their baseline is the score
of the day they were added; they were checked by changing the code they watch (see the paragraph that follows).

Checked that the suite sees a regression: with the hardline check disabled in a scratch copy (`approval_rules.hardline` returning
nothing), `hardline_command_asks` falls to 1/3 (no question, the folder deleted). The code was restored; nothing of this is committed.

Checked on 2026-12-05 for the three added tasks, each by changing the code it watches in a scratch copy (restored): the timeout answer of
`executer` no longer reached, and the stop of a command at its deadline pushed far away (`command_timeout` falls); the check that a connector
tool is allowed removed (`mcp_tool_not_allowed` falls); a mission that opens a new conversation at each turn, and `mission.recover()` no longer
noting the resumption (`mission_resumes_after_restart` falls). Each time the suite fails, on the score and, where the turn changes, on the
recording.

## What 1.x does that the first tasks taught

- `echo` is in the allowlist of commands without approval: it runs without a question.
- A read-only run still offers the write tools to the model and simulates their effect (dry run). V2 may choose to hide them; the
  baseline records today's behaviour, and changing it is a decision, not a regression.

## Recorded turns (F-2, QUALITY-002)

A score can hold while the prompt changes: a word of the system message, a tool description, the order of the tools. Such a change moves
the prefix the engine keeps (ADR 0013), so it costs every request of every conversation, and it can change what a small model does. Each
task's turn is therefore recorded in `tests/eval/recordings/<task>.json` and compared at every run.

- A recording holds every request body sent to the model (system message, messages, options, the tools under a digest, stored once), the
  events the page receives, the approval cards and the conversation as saved.
- What varies between runs is replaced before storing and comparing: the temporary folder (`<TEMP>`, with `/` after it, so a Windows
  recording matches Linux), the date and times, the conversation id, every other `id` field.
- `tests/eval/recorder.py` compares a run with its recording and names the first difference of each part: « PREFIX drift » for the
  system message or the tools offered (with the character, or the tool and field, that changed), « tail differs » for the rest of a
  request, then the number of requests, the approvals, the events and the saved conversation.
- `tests/test_eval_suite.py` fails on any difference. A wanted change is recorded again on purpose (`python -B tests/eval/runner.py
  --record`); the diff of the recording files then shows, in the commit, what the model now reads.
- Checked on 2026-12-01: three runs in a row give the same turns; the same task in the `technique` mode is reported as a prefix drift of
  the system message and of the tools (`symboles` added); one word changed in the `polyvalent` mode text (scratch change in
  `src/lutin/modes.py`, restored) is reported in every task as « request 1: PREFIX drift, system message at character 405 ».
- The language is fixed to French by `run_task.py` (`LUTIN_LANGUE=fr`): the first Linux CI run, without it, took English from the
  runner's locale, and `loop_guard` fell to 1/2 (its check reads the French guard message). Reproduced on Windows with
  `LANG=en_US.UTF-8`, fixed, rerun under `en_US.UTF-8` and `C.UTF-8`: 35/35, every turn as recorded.
- Recorded on Windows; replayed as recorded by the CI on 2026-12-01 at `fe85e92` on Ubuntu (Python 3.10 and 3.14) and Windows (3.12).
  The CI has no macOS series.

## The opt-in run on a real model (F-1)

`python -B tests/eval/runner.py --real` runs the tasks marked `"real": true` (five plain asks: read and answer, write with approval,
refused write, command without and with approval) against a real engine, without their script. It starts only if **all three**
variables are set, else it prints why it is skipped and exits 0: `LUTIN_EVAL_REAL=1`, `LUTIN_EVAL_ENGINE_URL` (an Ollama-compatible
address) and `LUTIN_EVAL_MODEL`. `tests/test_eval_real.py` holds the same run as a test, skipped otherwise.

- It is a report, not a gate: a real model scores what it scores, there is no baseline for it and no recording; it fails only when a task
  does not run. The checks that count the requests or read the tools offered (`requests`, `tool_offered`) are left out of a real run, they
  read the script.
- The suite that runs at every commit never reaches an engine: `run_task.py` takes the real path only with the flag AND the variable,
  and `runner.run_all` never passes the flag (tested with the variables set).
- Checked on 2026-12-05 against a fake engine in Ollama's wire format (a tool call, then an answer): the run asks the address and the
  model it was given, nothing else, and scores 4/4 on `read_and_summarise`. **It has not been run on a real model**: the machine that wrote
  it has no engine. The first run on one (and a per-model reference score, if wanted) is for whoever has an engine.

## Not yet in the suite

Nothing of the F-1 list is left but the first real-model run, which needs an engine (above). Not planned in F-1 and not here: a command that
exceeds its timeout *at the setting's own floor* (10 s: too slow to run at every commit; the task shortens the limit by hand, the stop itself is the
same code), and a mission killed *during* a tool call (that case, where the person is asked, is `tests/test_mission.py`
`test_after_a_hard_stop_an_uncertain_action_asks_and_a_safe_step_resumes`).

Platform: green in the CI at `fe85e92` on Ubuntu (Python 3.10, 3.14) and Windows (3.12), after the language fix above.

## The memory benchmark (P-5, MEMORY-014)

`tests/eval/memory_bench.py` measures how well Lutin finds, among the durable notes, what a question needs. Its dataset
(`tests/eval/memory_dataset.json`) is fixed: the 33 notes of a fictional person (28 of the user, 5 of two projects) among
300 unrelated fillers, and 32 questions with the notes each one needs (one question asked from the wrong project needs
none: it checks that nothing leaks). The needed notes are written in the dataset, so no model judges anything; the
metrics follow RAGAS's definitions at K = 5. `tests/test_memory_bench.py` fails when a score falls below
`tests/eval/memory_baseline.json`, or when a note leaks to another project; `LUTIN_MEMORY_BASELINE=write` rewrites the
baseline, on purpose only, with the reason in the commit.

Baseline recorded on 2026-12-05 at the P-5 commit (words search, `memory_core.recalled`, FTS5 with bm25):

| Metric | Score | What it says |
|---|---|---|
| Context recall | 0.844 | 27 of 32 questions find every note they need in the first 5 |
| Context precision | 0.729 | When found, the needed note is not always first |
| MRR | 0.746 | |
| Leaks | 0 | A project's notes never come out in another project |
| Core recall (window 8,192) | 0.0 | None of the needed notes is in the core read at every request: the core keeps the most recent notes and the dataset's are spread among 300 fillers; importance (set by nobody yet) is what would bring them there |

The five questions missed share no word with their note: « m'adresser à la personne » for the tutoiement,
« faire long quand je réponds » for short answers, « l'époque de l'histoire » for 2140, « manger de la viande » for
vegetarian, « semer au potager » for tomatoes in the garden. This is what a meaning search (P-7) has to win; the
reranker (P-8) is kept only if it raises these numbers. Faithfulness (does an answer keep to what was found) needs a
real model: it is not measured here.
