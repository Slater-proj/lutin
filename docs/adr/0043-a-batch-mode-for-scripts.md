# ADR 0043: a batch mode for scripts

Status: **accepted** by the maintainer on 2026-12-16 (2.2, step 7 of `docs/v2/PLAN_2_2.md` §3.9), who chose, after
multiple-choice questions: inputs from the folders already allowed; one file per input and a `results.jsonl` in an
output folder; launched through the API, the command line and followed in the existing screen; one call at a time by
default, no rate limit by default, and it gives way to a conversation.

## Context

The background work (`background_jobs.py`) applies one instruction to every document of a working folder, read-only,
with a resume, a report, a trial and a pause. A script needs more: a list of files, images, results it can read where it
wants them, several calls at once, a bound on the engine's load, and no question per file. It also called Ollama
directly, so a person on another engine could not use it.

## Decision

A batch is a background work of kind `lot`. It keeps everything the background work has (storage in the task table and
`fond/`, the state per document, resume after a stop, pause, resume, restart, delete, the report, giving way to a
conversation, the checks of memory and disk, the pause after errors in a row) and adds:

- **Inputs**: a list of files (`files`, 2,000 at most) or a folder with patterns. Each must be inside a working folder
  and pass the guard of the file tools (`tools.paths.safe_path` from that folder: no `.git`, no Lutin data or keys, no
  device or stream name, no link that leaves the folder), and a file whose name holds keys (`.env`, `*.pem`, `id_rsa`…)
  is refused. Images (PNG, JPEG, GIF, WebP, recognised by their bytes) go to the model as images; other documents as
  their text, as the background work reads them.
- **Output**: a folder the person names, inside a working folder, that holds no input and is not inside an input folder,
  so a result never lands on an input nor becomes one. For each input, `<path relative to its folder>.txt`, or `.json`
  when `format` is `json` (the engine is asked for JSON and the answer must parse, else the file is in error); and one
  line per input in `results.jsonl`: `file`, `status` (`ok` or `error`), `answer` or `error`, `seconds`. A result is
  written only inside the output folder (its path is checked after it is built).
- **Rhythm**: `parallel` calls at once, 1 by default, 4 at most (the engine may queue them); `per_minute` calls started
  per minute, 0 (none) by default, 600 at most. Like the background work, a batch gives way when a conversation starts:
  its calls are interrupted and done again.
- **No approval per file**: launching the batch is the approval. It is a write of the person's own making (the route
  needs the configurator right), and the model can neither run nor change anything: one call per input, no tools.
- **The engine**: the one of Lutin's settings, through its streamed chat (`chat_stream`), so a batch runs on llama.cpp
  or an OpenAI-compatible server as on Ollama. The model is the settings' model, or `model` when given.
- **Launching**: `POST /api/v1/batches` (configurator right), `lutin lot` on the command line (same checks; `--wait`
  follows it until it ends while Lutin runs). It appears in the list of background works with its kind, its output folder
  and its rhythm; pause, resume, restart and delete are the background work's own.

## Consequences

- The background work of kind « folder » still asks Ollama by its address: moving it to the engine of the settings is
  left to its own change (it is written down for the review of 2.2).
- A batch counts in the 10 background works at most.
- Not done: a batch over a folder outside the working folders (add it as a working folder first), audio, video, a batch
  with tools.
