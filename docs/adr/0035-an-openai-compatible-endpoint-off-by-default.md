# ADR 0035 — An OpenAI-compatible endpoint, off by default

Status: **accepted** by the maintainer on 2026-12-18, as written (proposed on 2026-12-06, V2, API-006). Images carried by
the request are accepted since ADR 0042 (2026-12-16).

## Context

Editors, scripts and notebooks speak one protocol to a language model: OpenAI's `POST /v1/chat/completions` and `GET /v1/models`. A person who
runs a model through Lutin cannot point those programs at it today. The requirement (API-006) was deferred in the V2 study because the door must
not become a way around what Lutin guards: the rights of the page, the approvals, the access level, the files and the memory of the person.

## Decision

1. **A plain door to the models, not the agent.** The endpoint sends the caller's messages to the engine Lutin runs and returns the model's text.
   It has no tools (a request that offers some, or whose messages hold tool calls, is refused with `tools_not_supported`, never ignored), no
   memory, no conversation, no file, no project, no command, no image. The answer never holds the model's thinking. Nothing the approvals protect is
   reachable, so there is nothing to approve: the question « may this command run » does not arise.
2. **Off by default.** Until a configurator turns it on (`PATCH /api/v1/openai-endpoint`, which asks to have understood that a program holding a
   token can use the models of the machine), every address under `/v1` answers 404 to everyone, so an unconfigured Lutin does not show that it has
   such a door. The switch is kept on disk and stays as it was left.
3. **The same binding.** It opens no port and no listener: it answers on the address, port and access level Lutin already has, after the same Host
   and Origin checks (a POST from another site is refused), at `/v1` because the programs that call it expect that address.
4. **Two kinds of caller, nothing else.** (a) A token made for it (`Authorization: Bearer lutin-...`), good for these two routes and nothing else:
   not for the rest of the API, not for writing. (b) An authenticated session of Lutin's own page, with the page token as for any write; a device
   paired read-only, and a machine that drives a conversation here, are refused. Anyone else gets 401 and learns nothing else.
5. **Tokens that can be taken back.** A token is made by the configurator, with a name and an expiry (1 to 365 days, 30 by default), shown once, kept
   only as a SHA-256 fingerprint (the file cannot be used to call), listed with its last use, revoked at once, at most 20 at a time. An expired token
   stays in the list for 30 days to be seen and revoked. Ten wrong tokens from one address in a minute make that address wait.
6. **Bounded.** At most two answers at once for all callers (429 beyond), a body of at most 2 MB, 200 messages, 400,000 characters, an answer of at
   most 32,768 tokens. Only the models the engine has installed are accepted: a model is never downloaded or started on a caller's word. The engine's
   window and sampling options are Lutin's own.
7. **The body is always read.** Every refusal, before or after the credentials, reads (bounded) the request body before answering, so the caller's
   connection is never reset on its answer. The errors have OpenAI's shape (`{"error": {message, type, param, code}}`), so client libraries
   show them.
8. **Streaming** is server-sent events (`data: {chunk}` then `data: [DONE]`), with the usage chunk when `stream_options.include_usage` asks. A failure
   after the first event is a last error event, then the end.

## Consequences

- A program on the machine, or on a device the person admitted, can use the local model without the page. It costs that machine's compute and
  holds no other right.
- A token is a bearer secret that gives the models of the machine until it expires or is revoked: the page says it and asks for confirmation.
- The endpoint is not a second agent: a client that expects tool calls from it gets a clear refusal and has to go through Lutin's own API.

## Way back

Turn the endpoint off (`PATCH {"enabled": false}`): every address answers 404 at once, the tokens stay but serve nothing. Removing the feature means
removing `openai_endpoint.py`, `api_v1/openai_endpoint.py`, `server/openai_api.py` and the two branches in `server/handler.py`; the file
`api_tokens.json` in the configuration folder can be deleted.

## Implementation (V2 API-006, 2026-12-06)

- `src/lutin/openai_endpoint.py`: the token store (`Tokens`), the reading of a request (`parse`) and the shapes of the answers. No connection here.
- `src/lutin/server/openai_api.py`: the connection (`OpenAIMixin`), in the order body, switch, credentials, request, answer; `server/handler.py`
  routes `/v1/` to it and `server/guards.py` refuses a Host or Origin in the same shape after reading the body.
- `src/lutin/api_v1/openai_endpoint.py`: `GET` and `PATCH /openai-endpoint`, and the tokens (`GET`, `POST`, `DELETE /openai-endpoint/tokens`), the
  configurator right declared in the table.
- Tests: `tests/test_openai_endpoint.py` (off by default, credentials, expiry and revocation, no tools, whole and streamed answers, the body read
  before every answer).
- Not done: embeddings, completions, `/v1/responses`, image or audio routes, per-token limits of use, the page's API centre (UI-008).
