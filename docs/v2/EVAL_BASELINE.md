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
| **Total** | 11 tasks, about 6 seconds | **35/35** |

Checked that the suite sees a regression: with the hardline check disabled in a scratch copy (`approval_rules.hardline` returning
nothing), `hardline_command_asks` falls to 1/3 (no question, the folder deleted). The code was restored; nothing of this is committed.

## What 1.x does that the first tasks taught

- `echo` is in the allowlist of commands without approval: it runs without a question.
- A read-only run still offers the write tools to the model and simulates their effect (dry run). V2 may choose to hide them; the
  baseline records today's behaviour, and changing it is a decision, not a regression.

## Not yet in the suite (planned in F-1)

| Task | Why not yet |
|---|---|
| Resume a mission after a killed process | Needs a mission harness over several turns; comes with L-2 (recovery), whose test it is |
| An MCP tool not yet allowed is never offered | Needs a demonstration MCP server started by the task (`mcp_demo` exists); next increment |
| A command that exceeds its timeout | The timeout setting is at least 10 s (`tool_settings`): too slow for every commit; nightly run (phase 8) |
| The opt-in run on a real small model (`LUTIN_EVAL_REAL=1`) | Needs an engine adapter for the task scripts' checks without scripted answers; next increment |

Platform: run on Windows only so far. The CI runs the suite on its systems through `tests/run_tests.py`; its results are not known before the
branch is pushed.
