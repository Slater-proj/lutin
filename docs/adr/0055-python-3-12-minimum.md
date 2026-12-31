# ADR 0055: Python 3.12 minimum, two versions tested

Status: **accepted** on 2026-12-22: the maintainer chose to keep only two Python versions, 3.12 minimum and the latest
([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.2 #5).

## Context

2.2 declares `requires-python = ">=3.10"` and tests 3.10 on Linux in CI. Python 3.10 ends its life in October 2026;
onnxruntime and other candidates of ADR 0053 dropped it; the Windows installer already embeds Python 3.12.

## Decision

- `requires-python = ">=3.12"`, ruff `target-version = "py312"`; classifiers 3.12, 3.13, 3.14.
- The CI tests **3.12 and 3.14** on Linux, and 3.12 on Windows, the version the installer embeds. The top of the matrix
  is the newest version **for which every dependency, optional modules included, publishes wheels** (ADR 0053 rule 5):
  3.15 (October 2026) is too young for that today. The Docker image uses the same top version. The minimum moves up
  only when it leaves security support.
- The Windows installer keeps embedding 3.12 until a newer embeddable package is proven by the CI.
- Code may use 3.12 features (`type` statements, PEP 701 f-strings, `itertools.batched`).

## Consequences

- People on 3.10 or 3.11 must install a newer Python or use the Windows installer or Docker image.
- 3.13 is not tested by the CI; it is expected to work between the two tested ends and is said so in the docs.

## Way back

Lowering the minimum again only needs the CI matrix and the metadata, as long as no 3.12-only syntax was added.
