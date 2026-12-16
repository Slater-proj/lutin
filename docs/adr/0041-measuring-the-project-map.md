# ADR 0041: measuring the project map before it is on by default

Status: **accepted** by the maintainer on 2026-12-16 (2.2, step 5 of `docs/v2/PLAN_2_2.md` §3.5 and §3.6), who chose,
after multiple-choice questions: two fixture projects (code and documents) with questions in French and in English;
« keep » means the right source is found more often with the map and the tokens read grow by at most 20 %; the real run
is a script in `tools/`, nothing in the interface.

## Context

The map of a project (ADR 0038, 0039, 0040) is off by default, per project. The plan says it stays so until a run on a
real local model says « keep ». A real model cannot run in the tests or in the CI, so the work has two halves: a bench
that is the same everywhere, and a run of it on the maintainer's machine.

## Decision

`tools/map_measure.py` plays a set of questions twice over the same fixture projects, once with the map (its state `on`,
every node written) and once without (its state `off`: no `carte`, `lire_source` on the map's ids, `sous_question`,
`decisions`, nor the index line). Everything else is the same in both runs: the model, the window, the files of the
project in the recall (`index_fichiers_projet` on), the mode.

- **The set** (`tests/fixtures/map_measure.json`): two projects, a small code repository with six conversations and a
  project of documents with six conversations, both with their files. Sixteen questions, four kinds in French and in
  English: a decision, where something is defined, what changed after an event, an overview. Each question names its
  sources and one or more phrases of evidence written in them (« SHT31 », « 3,2 bars »); an overview needs three.
- **Found**: the evidence reached the model, in the text a tool returned during the turn, whatever the tool (`rappeler`,
  `carte`, `lire_source`, `lire`, `sous_question`). The same rule for both runs, so neither is favoured. Text is compared
  without case, accents or repeated spaces. **Answered**: the evidence is in the final answer (shown, not used for the
  verdict).
- **Cost**: the tool calls of the turn, and the tokens read, estimated from the characters of the tool results and of the
  map's index line (counted once per turn: it is stable, so the engine keeps it in its cache), at
  `prompt_layout.CHARS_PER_TOKEN`. An estimate is the same for every engine; what an engine reports is not.
- **Verdict**: « keep » when the rate found with the map is higher than without it and its mean of tokens read is at
  most 1.2 times the other. Otherwise « not yet ».
- **Hermetic**: the script runs Lutin in its own process on a new temporary folder (data, memory, configuration,
  projects), never the person's data: it sets `LUTIN_HOME`, `LUTIN_DONNEES`, `LUTIN_MEMOIRE` and `LUTIN_CONFIG` before
  Lutin is imported, and removes the folder at the end unless `--keep` is given. It reaches only the engine named
  (`--url`, Ollama by default, or an OpenAI-compatible server such as `llama-server` with `--engine openai`). Every
  approval is refused, so a model that tries to write or run a command does nothing. Each question has its own
  conversation, deleted after its turn, so an answer never becomes a source of the next question.
- **The report**: `map_measure.json` and `map_measure.md` in `--out`: per question and run, found, answered, tool calls,
  tools used, tokens, seconds; the rates and means; the verdict and why.
- **In the tests**, `tests/test_map_measure.py` plays the same bench on the fake engine with a naive player (with the
  map: `carte`, then the node whose words are closest to the question, then `lire_source`; without: `rappeler`). It
  proves the bench (the counts, the rule of found, the verdict, the report, the folder of the person untouched), not
  the map: the verdict that turns the map on is the one of a real model.

## Consequences

- The default does not change in this step. If the maintainer's run says « keep », a later change turns the map on for
  new projects (a setting, not a migration).
- A summary written by a small model may lose a value the question needs: it then counts as not found with the map,
  which is what the measure is for.
- Not measured: projects far larger than the fixtures. The fixtures are small enough to be written and read; the
  window of 4,096 tokens can be measured with `--window 4096`.
