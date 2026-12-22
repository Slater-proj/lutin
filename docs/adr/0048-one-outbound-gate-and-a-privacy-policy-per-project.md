# ADR 0048: one outbound gate and a privacy policy per project

Status: **proposed** (3.0, phase 0, 2026-12-19). Nothing is built. Settles nothing until the maintainer accepts it.

## Context

The maintainer decided (D-3) that Lutin is local only by default, that the cloud is enabled per project, that in a
hybrid project everything is sensitive unless the person declares otherwise, and that every send is visible; and
(D-15) that no cloud call happens without a budget. Scenario 9 of the 3.0 asks a proof that nothing leaves in strict
local mode.

The audit (`docs/v3/AUDIT_V2.md` §E4, §E14) found that in 2.2 about twenty call sites send model text to an engine
(turns, summaries, titles, tree of summaries, source reading, background jobs, batches, goals, change review,
auto-reply, add-ons, health trial, benches, embeddings, Lutin as a server, paired machines), half of them around
`side_chat`; that four functions define "local" differently; that strict offline mode guards remote engines in four
separate places; and that outside strict mode nothing says text left. Commands already have the proof 3.0 needs: one
decision (ADR 0033) and an AST test that fails when a new place starts a process (`tests/test_command_call_sites.py`).

## Decision

- **One module, `gate`, is the only caller** of a provider's `chat`, `chat_stream` and `embeddings`. Every path of the
  audit's list is moved behind it.
- **One locality function** says where a destination is (`this_machine`, `local_network`, `paired_machine`, `internet`),
  from the provider's declaration (ADR 0047) and the resolved address; the four functions of 2.2 call it.
- **Before a call** the gate applies, in order: strict offline mode (only `this_machine`, and what the person allowed as
  local, may answer); the project's **policy** (mode `local_only` by default, `hybrid` or `cloud`; in `hybrid`, text is
  sensitive unless it comes only from what the person declared non-sensitive: folders, document types, the conversation
  itself); the **budget** (ADR 0050); then it calls. A refusal says which rule refused and what the person can change.
- **After a call** it stamps the answer (provider, model, place), writes an `outbound` event (destination, size, tokens,
  cost, project, agent; never the text), and records the cost.
- **Visible**: an answer produced off this machine shows where it was produced; the conversation shows each send.
- **The proof**: a test in the manner of `test_command_call_sites.py` parses `src/lutin/` and lists every reference to
  a network opener (`urllib.request.urlopen`, `http.client.HTTP(S)Connection`, `socket.create_connection`,
  `socket.socket.connect`) with a reason per place; the only places that may carry model text are the gate's providers.
  Other network uses (web search, MCP over HTTP, notifications, updates, OTLP, the engine catalogue, paired-machine
  control) are listed with their own reason. Scenario 9 is a test that runs each path with the gate in `local_only` and
  a fake cloud server that fails the test if it receives a byte.

## Consequences

- `side_chat` becomes a client of the gate like the others; the fallback chain of `provider_retry` is checked step by
  step, and a fallback that would change the destination class is proposed, never taken.
- Strict offline keeps its audit hook as a second net, not as the rule.
- Each new path that sends text must go through the gate or the test fails: the same discipline as commands.

## Alternatives rejected

- **A check at each call site**: what 2.2 does; one path forgotten breaks scenario 9.
- **A local HTTP proxy for all outbound traffic**: a second process, and it sees bytes, not projects or data classes.
- **Automatic classification of sensitive text**: a classifier is wrong sometimes (the earlier review's point 7); D-3
  chose a prudent default instead.

## Way back

The gate wraps the existing calls; removing it means calling the providers directly again. The policy table is additive
(M-8); with every project in `local_only`, 3.0 behaves like 2.2 with strict local engines.

## Answered questions

Maintainer, 2026-12-19 (`docs/v3/ROADMAP_V3.md` §5):

- A **paired machine** counts as local; **any other address of the local network** is a destination the project must
  allow, like the cloud (answer 3).
- In strict mode, the command decision (ADR 0033) **refuses known network programs** run on the host and asks for an
  unknown program; no firewall; the screen says it is not watertight (answer 4).

## Update of 2026-12-22

The maintainer's answers of 2026-12-22 complete this ADR through [ADR 0057](0057-cloud-sends-proposed-briefed-and-logged.md):
the consent grant is per project and provider, attached files and secrets always ask again, personal data is
pseudonymised and restored locally, and every send is written to the outbound log.
