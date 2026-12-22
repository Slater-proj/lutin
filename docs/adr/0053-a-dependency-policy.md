# ADR 0053: a dependency policy instead of no dependency

Status: **accepted** on 2026-12-22: the maintainer chose to allow dependencies that bring real value, with a minimal
Python core ([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.2 #3, #4). The thresholds below are open to review.

## Context

Lutin 1.x and 2.x shipped with `dependencies = []`: everything was written by hand on the standard library. It kept the
supply chain empty, but it also meant hand-made cryptography signatures, a hand-made Markdown renderer, a hand-made HTTP
server and a hand-made PDF reader, each a source of defects and work. The maintainer wants 3.0 to be "of its time" and
asked that every dependency be well maintained, not fragile (not a one-person project), and preferably backed by a
recognised organisation. The 2026 litellm compromises (live for 1–5 hours each) show what an unchecked update costs.

## Decision

A dependency is admitted when **all** of these hold, written in the ADR that introduces it:

1. **Need**: a concrete value (security, correctness, a format or protocol Lutin cannot maintain well) and the
   alternative considered; size and transitive dependencies listed.
2. **Governance**: a foundation (PSF / PyCA, Linux Foundation, OpenJS, NumFOCUS, Apache, Commons Conservancy…) or an
   organisation with **at least three active maintainers** (commits or merges in the last six months). A one-maintainer
   project is admitted only as an **optional module** that the app runs without (ADR 0060 for engines).
3. **Activity**: a release in the last 12 months; security fixes historically shipped in under 30 days.
4. **Licence**: MIT, BSD-2/3, Apache-2.0, ISC, PSF, MPL-2.0 (file level), Zlib, OFL for fonts. Never AGPL / GPL in
   shipped code, SSPL / BSL, or "no charge" proprietary licences. Model licences are shown, not filtered (§2.2 #12).
5. **Platforms**: Windows x64 wheels for every supported Python (ADR 0055); never a compiler at install.
6. **Supply chain**: versions locked with hashes (`--require-hashes`, `package-lock.json`); a **14-day cooldown** before a
   new version is admitted; a CI check that no wheel installs a `.pth` or `sitecustomize`; `pip-audit` and `npm audit` in
   CI; a CycloneDX SBOM attached to each release; updates through Dependabot and review.
7. **Isolation**: heavy or risky packages are extras (`lutin[ocr]`), imported lazily; heavy front-end libraries load
   through dynamic `import()`.
8. **Exit**: each dependency sits behind one internal module, so it can be replaced without touching domain code.
9. **Review**: once a year, rules 2–5 are checked again and unused packages removed.

**3.0 Python core**: `cryptography` (secrets store, signatures), `starlette` and `uvicorn` (ADR 0054), `numpy` (vector
search), `pypdf` (PDF reading). **Optional modules**: `[ocr]`, `[docs-pro]`, `[vector]`, `[pii]`, `[browser]`, `[mcp]`,
`[cloud-<provider>]`, `[sys]`, `[otel]`. **Avoided**: litellm, PyMuPDF, llama-cpp-python, Chroma, APScheduler 4, granian,
GSAP, Workbox, Electron, Monaco. Front end: ADR 0058.

## Consequences

- `CLAUDE.md` says `dependencies = []`: **the maintainer updates it** (the rule becomes "dependencies through ADR 0053").
- The Windows installer ships a hashed wheelhouse beside the embedded Python; offline installation keeps working.
- Each new package arrives in its own commit with its line in this ADR's table or its own ADR.

## Alternatives rejected

- **Keep `dependencies = []`**: the maintainer asked for a modern app; hand-made crypto and parsers are the larger risk.
- **Free choice**: the supply-chain incidents of 2026 make a written policy necessary.

## Way back

Each package sits behind an adapter; removing it means one module rewritten, and an extra can be dropped without
touching the core.
