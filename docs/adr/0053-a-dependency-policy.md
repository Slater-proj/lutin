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

## Update of 2026-12-23: the policy as a program (workstream B.2)

`tools/dependency_policy.py` checks the rules a program can check; the CI job « dépendances » runs it on every push.

| Rule | How it is checked |
|---|---|
| 1, 2, 8 | `requirements/policy.json` holds one entry per direct dependency (need, backing, licence, ADR, date); a dependency without an entry, or an entry without a dependency, stops the CI |
| 4 | the licence of every npm package (lock file) and of every wheel (its METADATA), transitive ones included. `0BSD`, `CC0-1.0`, `BlueOak-1.0.0` and `Python-2.0` join the list for parts bundled inside admitted packages: they ask for no more than MIT |
| 5, 6 | `src/lutin/data/requirements.txt` pins every Python package with its SHA-256 hashes, for every system and Python at once; only wheels are accepted; a wheel that brings a `.pth` or a `sitecustomize` is refused |
| 6 (cooldown) | the publication date of every locked version is read from PyPI and npm; a withdrawn version is refused; a security fix younger than 14 days is admitted by name in `cooldown_exceptions` |
| 6 (audit, SBOM) | `pip-audit` and `npm audit`; the CycloneDX list is an artifact of each run and a file of each release |

- **The lock travels inside the wheel.** `install.sh`, `install.ps1`, the Docker image and `lutin update` read it from the
  new wheel and install it with `--require-hashes` before replacing Lutin; a dependency that is missing or altered
  leaves the installed version untouched. The Windows installer carries the wheels for Python 3.12 to 3.14 and installs
  them without the network.
- **`uv` writes the locks** (`python tools/dependency_policy.py lock`): it is the only tool that resolves for every system
  at once and honours a date limit. It is a development tool, pinned like the others in `requirements/dev.txt`, and the
  files it writes are plain pip locks: another tool can replace it.
- **Not checked by a program**: rules 2 and 3 (how alive a project is), read by hand at admission and once a year.
