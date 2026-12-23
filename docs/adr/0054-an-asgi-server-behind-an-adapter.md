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

## Consequences

- Two packages in the core (and their own small dependency tree: `anyio`, `h11`, `click` for uvicorn).
- Synchronous handlers run in a thread pool at first; the long-running ones (generation, downloads, agents) become
  asynchronous where it pays.
- WebSocket becomes available without another server decision, but is not used unless a feature needs it.

## Alternatives rejected

- **Keep `http.server`** with hand-made SSE: the cancellation and backpressure problems remain.
- **FastAPI**: adds pydantic in the core for validation Lutin already does.
- **Litestar, granian**: smaller teams; granian is mostly one maintainer.

## Way back

While routes move by group, the old server remains; after the move, the adapter keeps handlers framework-agnostic, so
another ASGI server (Hypercorn) can replace uvicorn without touching them.
