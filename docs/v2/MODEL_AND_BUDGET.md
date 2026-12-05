# Lutin V2 — which Claude model for which work

Written on 2026-11-24. Prices are Anthropic's list prices per million tokens on that date (input / output); Claude Code on a subscription spends
quota in proportion. No cost per task is estimated before the first phase is measured (C-20): this page gives a **policy**, then phase 1 measures it.

## The four levels

| Level | Model | Price (in / out) | For | Effort |
|---|---|---|---|---|
| N0 | no model: scripts | — | Inventories, counts, link checks, ruff, tests, svelte-check, the suite | — |
| N1 | **Claude Haiku 5.5** (`claude-haiku-5-5`) | $0.10 / $0.50 | Docs sync EN/FR, PROGRESS updates, commit messages, triage of test output, extraction from long files | low–medium |
| N2 | **Claude Sonnet 5.5** (`claude-sonnet-5-5`) | $2 / $10 | Day-to-day development with tests first, interface work, ordinary studies, small fixes after the maintainer's trials | medium (agentic coding), high for tricky tests |
| N3 | **Claude Opus 5.5** (`claude-opus-5-5`) | $4 / $20 | Design of a phase, ADRs, concurrency, migrations, security-sensitive code, debugging after two failed N2 attempts | high |
| N3+ | **Claude Fable 5.2** (`claude-fable-5-2`) | $8 / $40 | **Only** the few reviews where a miss is expensive: the final diff of a migration, of the command-safety module, of the learning gate, of team mode; the architecture validation before code starts | high (xhigh only where measured useful) |

Rules (from the master prompt, kept): escalate one level only after two failed attempts, with the errors, files and tests; come back down as soon
as the difficulty is solved; sub-agents only for large independent reads, read-only, three at most; review a sensitive diff once, on the final
diff, not at every commit.

## Per phase (`V2_PLAN.md` §6)

| Phase | Default | Escalate to | N3+ review |
|---|---|---|---|
| 0 — 1.0 release, V2 branch, docs move | N1 (docs), N0 | — | — |
| 1 — Foundations | N3 to design F-1, F-3, F-4, F-6; N2 to build F-2, F-5 | N3 | Fable 5.2: command-safety module (F-4) final diff; `ARCHITECTURE.md` before phase 2 |
| 2 — Long work | N3 for the task model and recovery (L-1, L-2); N2 for L-3..L-7 | N3 | Fable 5.2: the task migration (L-1) final diff |
| 3 — Projects, memory | N3 for P-1, P-2 design; N2 for P-3..P-5 | N3 | — (Opus 5.5 review of the memory migration) |
| 4 — Learning | N3 for A-1, A-2; N2 for A-3, A-4 | N3 | Fable 5.2: the gate where skill files are written (A-2) |
| 5 — Ecosystem | N2; N3 for E-2 (one engine contract, D-3) | N3 | — |
| 6 — Isolation | N3 for X-1; N2 for X-2, X-3 | N3 | — |
| 7 — Team mode | N3+ for ADR 0028 (concurrency, failure modes), N3 to build | — | Fable 5.2: final diff |
| 8 — Release | N2; N1 for docs | — | Fable 5.2: one review of the release diff (security, migration) |

## Why this split

- **Sonnet 5.5 as the default builder**: half the price of Opus 5.5, strong at agentic coding with tests; most V2 tasks are well specified by
  their ADR and requirement.
- **Opus 5.5 for design and the hard parts**: it is the default high-capability model; concurrency, migrations and security are where a mistake
  costs a release.
- **Fable 5.2 rarely**: twice the price of Opus 5.5; its value is the long, careful read of a final diff. About five reviews in all of V2.0.
- **Haiku 5.5 for the bulk text work**: one twentieth of Sonnet's price; EN/FR docs sync and progress notes do not need more.

## How to choose it in Claude Code

`/model` switches the model of a session (`sonnet`, `opus`, `haiku`, or the full id); start each session with the level of the phase, and say in
`PROGRESS.md` which model did what, so phase 1 gives real figures to refine this table.
