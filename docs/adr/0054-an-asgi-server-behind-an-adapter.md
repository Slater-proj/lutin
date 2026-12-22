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
