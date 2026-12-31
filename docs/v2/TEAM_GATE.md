# The gate of team mode

Status: **not run**. The harness and the eight tasks of ADR 0028 §8 exist since 2026-12-24; no real model has gone through
them yet, so nothing here says that a team does better than one agent, or worse.

## How to run it

It needs an Ollama server with the model of the target already downloaded. A run is made in temporary folders; the
conversations and the settings of Lutin are not read or written.

```
set LUTIN_EVAL_REAL=1
set LUTIN_EVAL_ENGINE_URL=http://127.0.0.1:11434
set LUTIN_EVAL_MODEL=qwen3:8b
python -B tests/eval/team_gate.py run --target H1 --arm single
python -B tests/eval/team_gate.py run --target H1
python -B tests/eval/team_gate.py report team-gate-H1.jsonl team-gate-H2.jsonl
```

The first command measures one agent alone, which the ADR asks for first: a task it always or never passes leaves no room
to compare and is left out. Each run is written as soon as it ends; stop it and start it again as you like, what is done is
not made again. A run may last an hour at most: count a night for a target.

| Target | Machine | Model | Window |
|---|---|---|---|
| H1 | one card of 8 GB | 7 to 8 B at 4 bits | 8,192 |
| H2 | one card of 24 GB | about 30 B at 4 bits | 32,768 |
| H3 | two machines of class H1, paired | as H1 | 8,192 |

The harness does not pair machines: H3 has to be set up by hand, and waits for the parallel workers of ADR 0051.

## Results

| Target | Arm | Runs | Success | Median time | Median tokens |
|---|---|---|---|---|---|
| H1 | single | not run | | | |
| H1 | team | not run | | | |
| H2 | single | not run | | | |
| H2 | team | not run | | | |
| H3 | single | not run | | | |
| H3 | team | not run | | | |
