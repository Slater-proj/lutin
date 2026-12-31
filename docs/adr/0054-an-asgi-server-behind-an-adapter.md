# ADR 0054: an ASGI server (Starlette and uvicorn) behind an adapter

Status: **accepted** on 2026-12-22: the maintainer chose to move to Starlette + uvicorn
([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.2 #2). The steps below are open to review.

## Context

The 2.2 server is the standard library's `ThreadingHTTPServer` with 397 routes in `api_v1`, each declaring its right in
one table (`tests/fixtures/api_v1_routes.json`). It is enough on loopback for one person, but a client that goes away is
detected late (a cancelled generation keeps running), there is no backpressure, streaming is hand-made, and the
documentation of `http.server` warns against production use. The 3.0 interface needs one live event stream (agents,
downloads, map, outbound sends) and reliable cancellation.

## Decision

- **Starlette** (routing, requests, responses, SSE, static files, middleware) and **uvicorn** (server, loopback by
  default, no worker processes) become core dependencies under ADR 0053.
- **An adapter first**: a thin layer turns an existing handler `(request) -> response` into a Starlette endpoint, so the
  handlers move **by groups** with the contract test unchanged; the old server stays usable until the last group moves,
  then is removed.
- **The rights table becomes a middleware**: every route is still declared with its right in one table; a route without
  a declared right is refused at start-up, and the existing contract test keeps proving it.
- **The body is always read** before an answer (lesson of 2.x), CSRF and origin checks keep their behaviour, the CSP
  stays `script-src 'self'`.
- **One event stream** (`/api/v1/events`, SSE) with typed events in the AG-UI vocabulary (run started / step / text
  delta / tool call / state delta / waiting for input / run finished), replacing the per-screen polling where it exists.
- **Cancellation**: a disconnect or an explicit cancel stops the model call within one second.
- **OpenAPI** is generated from the route table (answer 7 of 2026-12-19) and kept by a test.
- Exposure stays loopback by default; the network address is still an explicit, protected choice.

## The dependencies (2026-12-23)

Read on PyPI, GitHub and OSV on the day of admission; the locked versions are older than the 14-day cooldown.

| Package | Version | Licence | What it brings |
|---|---|---|---|
| `starlette` | 1.10.0 (2026-10-24) | BSD-3-Clause | `anyio` 4.16.0 (MIT), itself with `idna` 3.21 (BSD-3-Clause) and, before Python 3.15, `typing-extensions` 4.16.0 (PSF-2.0) |
| `uvicorn` | 0.56.0 (2026-12-07) | BSD-3-Clause | `h11` 0.16.0 (MIT) and `click` 8.5.1 (BSD-3-Clause, Pallets) |

Pure Python, one wheel for every system, no known vulnerability, no start-up hook. Starlette's extras (`jinja2`,
`python-multipart`, `httpx`…) and uvicorn's `[standard]` (`uvloop`, `httptools`, `websockets`…: compiled parts, for a load a
personal server never sees) are not installed. `h11` has had no release since April 2025, over the 12 months of rule 3: it
parses HTTP/1.1, which no longer changes, and that release was a security fix; it is kept under watch by `pip-audit`.

**Rule 2 of ADR 0053 is not met, and this is written here rather than hidden.** The research said « Encode »; the project
has since moved to the personal account of one maintainer, who is its only owner on PyPI and wrote 61 of the last 100
commits, the next person two; for `uvicorn`, 70 of the last 100, the next person one. Rule 2 admits such a project only
for something Lutin runs without. So Lutin does run without it: the server of 2.x stays in the code and is what starts
when a package is missing. Its removal (« Way back ») waits for the maintainer to judge this point again.

## As built (3.0, B.5)

- **One door.** `lutin.server.admission.decide` looks at the headers alone: host name, origin, then the right the address
  declares, in the table of `api_v1` or in `ADDRESSES` for the others. The ASGI application applies it as a middleware, the
  server of 2.x calls it first in every verb, and no handler checks an access again. An address that declares nothing
  never reaches a handler. This changes one answer: an unknown address asked with a body that is not JSON is a 404, no
  longer a 400.
- **The adapter** (`lutin.asgi.adapter`) gives a handler the connection it expects. Each request runs in its own daemon
  thread, as before, not in a pool: an answer may stream for hours, and a pool of forty threads would stop answering at
  the forty-first. An idle connection holds no thread any more.
- **The body** is read before the handler runs, up to what its address takes; anything else is thrown away before the
  answer, up to 64 MiB, beyond which the connection is closed after it. A body sent in chunks, ignored by 2.x, is read
  within the same limits.
- **A caller that leaves** the OpenAI-compatible endpoint, or a paired machine that hangs up, stops the engine at once,
  even while the model loads or a whole answer is awaited: the connection to the engine is shut down (`lutin.cut_calls`).
  **A page that leaves does not stop its conversation**: since 2.0 a reloaded page finds its answer again
  (`events?since=`), and « Stop » is what ends a turn. The decision above said « a disconnect » without this distinction;
  the prudent reading keeps what people rely on.
- **uvicorn** listens where Lutin listened, on this machine by default. It believes no `X-Forwarded-For`
  (`lutin.security` alone decides which proxy is believed), handles no signal, and has no WebSocket. Two lacks are filled
  in `lutin.asgi.server`: a connection that sends no request is closed after 60 seconds, and a listening port that asyncio
  closes on Windows before Python 3.14 is opened again.
- **The routes of `api_v1` are not rewritten as Starlette endpoints.** They already take a request and return data, and know
  neither the socket nor the framework; writing them against Starlette would tie them to the package this ADR wants to be
  able to replace.
- **OpenAPI**: `GET /api/v1/openapi`, made from the route table; `tests/test_openapi.py` fails if it misses a route or says
  another right. It describes addresses, rights and bodies; it does not invent schemas the table does not hold.
- **Not built**: the single event stream (`/api/v1/events`). A browser allows six connections to one address over HTTP/1.1,
  all its tabs together: a stream that stays open in each tab, beside the stream of a conversation, would leave none for
  the fourth tab. The readings it would replace cost a few milliseconds each and, since 2026-12-24, stop while a tab is
  hidden (`lib/seen_interval.ts`). Proposed: leave it out of 3.0.
- **Measured** on one Windows machine, old then new: a small request 1.6 then 3.1 ms on a new connection, 1.8 ms on one
  that is kept; twenty callers at once, 740 then 440 requests per second; a line of a stream 0.03 then 0.2 ms; an upload of
  100 MiB 0.1 then 0.26 s. Slower per call, far under what a person or a model notices.

## Consequences

- Two packages in the core (and their own small dependency tree: `anyio`, `h11`, `click` for uvicorn).
- Synchronous handlers run in a thread each at first; the long-running ones (generation, downloads, agents) become
  asynchronous where it pays.
- WebSocket becomes available without another server decision, but is not used unless a feature needs it.

## Alternatives rejected

- **Keep `http.server`** with hand-made SSE: the cancellation and backpressure problems remain.
- **FastAPI**: adds pydantic in the core for validation Lutin already does.
- **Litestar, granian**: smaller teams; granian is mostly one maintainer.

## Way back

`LUTIN_OLD_SERVER=1` starts the server of 2.x (`serving.OldServer`): same handlers, same door. It also starts by itself
when a package of the new one is missing. It is removed in the version after 3.0, once 3.0 has been published without a
defect that needed it, and once the maintainer has judged the point on rule 2 above; without that judgement it stays.

The handlers do not know Starlette: another ASGI server (Hypercorn) can replace uvicorn by rewriting `lutin.asgi.server`.
