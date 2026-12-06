# ADR 0027 — Events and traces: one local format, a sequence to catch up, nothing recorded by default

Status: **accepted** by the maintainer on 2026-12-04, as written, before V2 task F-6 (decided on 2026-11-19: C-03 and C-05).
Requirements: RUNTIME-005, RUNTIME-011, OBS-001 to OBS-003, OBS-006, API-002, API-004, EXECUTION-002, SECURITY-008.

## Context

- **1.0:**
  - an NDJSON stream with English event names (`docs/modernization/API_V1.md`);
  - a reply in progress can be resumed after a reload, but the live writing is not rejoined;
  - the observatory records per turn the model, the machine, the tokens, the speed and the tool calls.
- **The sources ask for:**
  - FastAPI, Pydantic, WebSocket and an OpenAPI document (S5);
  - typed events, persisted and correlated, with replay of missed events (S5 §12);
  - append-only traces of everything, prompts included (S2 §9.1);
  - OpenTelemetry (S6 §13C).
- **Constraints:**
  - no runtime dependency (ADR 0005);
  - no telemetry;
  - no plaintext traces by default (`ATOMIC_AGENT.md` §2 and §10);
  - strict offline mode.

## Decision

1. **One event envelope**, a standard-library dataclass:
   - `id`, `type`, `version`, `time`;
   - `conversation`, `seq` (an increasing number per conversation), `task`, `workspace`;
   - `correlation` (the turn or the task that caused it), `category` (the failure taxonomy of RUNTIME-011 for errors), `duration`;
   - `payload`.
   Clients ignore a type they do not know (forward compatibility).
   The taxonomy is `src/lutin/failures.py`: fourteen categories, each with its strategy (retry, what the person sees,
   what the model sees). An event gives its category as a `category` field that the log moves to the envelope, so the
   stream the page reads does not change; an error event that gives none is `internal` (RUNTIME-011).
1b. **The stages of a turn are fixed** (OBS-005, decision C-07: stages of the runtime, not pluggable hooks). Each event type
   belongs to one named stage (`accept`, `prepare`, `model`, `security`, `tool`, `plan`, `notice`, `failure`, `close`,
   `src/lutin/stages.py`), carried by the envelope as `stage`. It follows from the type, so it is not stored and the stream the
   page reads does not carry it; the replay and the metrics show it, and two traces compare by their stage paths.
2. **The stream stays NDJSON over `http.server`.** `GET …/events?since=<seq>` replays what a client missed, then follows live. The events are
   kept in the store (ADR 0017), bounded per conversation. Sending a message is acknowledged with its `seq`, so that a client can tell « received » from « done ».
3. **There is no WebSocket and no second server.** The runtime of ADR 0015 is the agent server.
4. **Contracts are checked by tests, not by a library.** There is a contract test per route and per event type against the real server (PLAN step 2). The API document is written from the route table and from the event dataclasses.
5. **Traces are events plus content, under three levels:**
   - **metadata**, the default: types, times, durations, counts, statuses, never the text;
   - **content**, on by the user's choice and per conversation: prompts and tool results, with secrets redacted by the shared detector, kept next to the conversation, with a retention limit;
   - **off**.
5b. **After a crash** (the rules of the OpenHands event log, read in code: `docs/v2/COMPETITIVE_ANALYSIS.md`, level 2, §4):
   - a tool call recorded without its result gets a synthetic result, « interrupted before completion », and is **never run again**;
   - a damaged event becomes a visible stand-in that keeps its place, and the rest of the conversation stays readable;
   - a `seq` is never reused, and a duplicate id is refused.
6. **Replay** reads the recorded events of a turn and runs it on the fake engine (QUALITY-002). It never re-runs a command, a write or a network call.
7. **An export in the OpenTelemetry format (OTLP)** is optional, off by default, sent only to an address the user typed, and refused in strict offline mode.
   As built (OBS-006, `src/lutin/otlp_export.py`): OTLP/HTTP in JSON with the standard library; the settings are those of whoever can configure Lutin;
   the address must be this machine unless a remote one is allowed by a setting of its own; the text of the messages is a third setting, and
   only what the trace level kept is ever sent; redirections are not followed and no proxy is used; the turn that ended is sent in the background,
   one export at a time, and a failure never reaches the turn.

## Implementation notes

- **Trajectory export** (LEARNING-015, `trajectory.py`): a conversation of this machine can be exported, on an explicit confirmation, as a local file in the shape of a recording of the evaluation suite (`tests/eval/recorder.py`: `format`, `task`, `requests`, `tools`, `approvals`, `events`, `saved`; the recorder is a test tool and is not imported) built from the saved messages and from the events of the store. Secrets go through the shared detector, then paths, user and machine names, e-mail addresses, IP addresses and long numbers or tokens are replaced, and a last pass refuses the export when anything of the machine's identity or a secret is left. The file is never sent (the module imports nothing that reaches a network), is listed, and is deleted by the person; it is not part of the OTLP export of item 7.

## Not chosen

- **FastAPI, Pydantic, WebSocket and an OpenTelemetry SDK:** runtime dependencies (ADR 0005).
- **A hand-written WebSocket server:** more code to maintain, for a gain that « since » already gives on a local connection.
- **Full traces by default:** prompts hold the user's files and words, and their value for diagnosis does not justify storing them without a choice.

## Consequences

- The interface rejoins a reply in progress, live writing included, after a reload.
- The observatory and the diagnostics view (UI-006) read the same events.
- The evaluation suite and the replayer rest on the recorded events.

## Tests

- The envelope contract for every type, and an old client facing a new type.
- `since` after a lost connection: no event is missing and none is doubled.
- At the default level no message text is stored.
- At the content level a key is redacted.
- Replay calls no tool that acts.
- The OTLP export is refused in strict mode and sends nothing when off.

## Way back

The envelope adds fields to the events of 1.0 without removing any. The trace levels are a setting; « off » is always possible.
