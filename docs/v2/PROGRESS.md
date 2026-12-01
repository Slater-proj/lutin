# Lutin V2 study — progress

Real state only. Nothing below claims a feature or a test that was not run. Untracked folder, on `modernization`; nothing here is committed.

**State on 2026-11-24.** 1.0 is finished on the code side and reviewed (`AUDIT_1_0.md`), not yet released. The maintainer asked for the full V2 plan
now; it is written as a proposal (`V2_PLAN.md`) and waits for his decisions. No V2 code exists.

| Step | Work | State | Output |
|---|---|---|---|
| Study 1 | Environment, sources read in full | Done 2026-11-19 | — |
| Study 2 | Inventory of 1.0 and its review | **Done 2026-11-24** at `1f0aa53` (script inventory, three reviews, 15 defects fixed with tests) | `AUDIT_1_0.md` |
| Study 3 | Profiles of the nine projects | Done 2026-11-19 | `COMPETITIVE_ANALYSIS.md` |
| Study 3b | Similar applications beyond the nine (documented, not run) | **Done 2026-11-24** | `V2_PLAN.md` §4 |
| Study 4 | Code read of four innovations | Done 2026-11-19 | `COMPETITIVE_ANALYSIS.md` |
| Study 5 | Requirements and traceability | Draft done 2026-11-19; « Base in 1.0 » column **not yet rechecked** against the code | `MASTER_REQUIREMENTS.md` |
| Study 6 | Conflicts, decisions, ADR drafts | Done 2026-11-19; drafts **renumbered 0023-0027** on 2026-11-24 (1.0 took 0020-0022); six new proposals 0029-0034 | `CONFLICTS_AND_DECISIONS.md`, `adr/` |
| Study 7 | Architecture, migration, rollback | Summary in `V2_PLAN.md` §5; full documents written in phase 1 | — |
| Study 8 | Test and security plan | Exit criteria per phase in `V2_PLAN.md` §6; full document in phase 1 | — |
| Study 9 | Implementation plan, model policy | **Proposal done 2026-11-24** | `V2_PLAN.md`, `MODEL_AND_BUDGET.md` |

## Decided by the maintainer on 2026-11-24

D-1 to D-12 answered (`V2_PLAN.md` §0): **all 134 requirements in V2.0**; team mode gated by a measure; **the five engines stay managed** (ADR 0031
withdrawn); add-ons to MCP servers, projects, undo a turn, visible plan, `AGENTS.md`, `lutin run`, one command-safety module, offloading if
measured, Lutin as MCP server in V2.x. ADRs 0029, 0030, 0032, 0033, 0034 are drafts decided.

## Next

1. 1.0: push, check `release.yml` on a test branch, screen trials, the merge to `main` (the maintainer).
2. V2 starts on a branch from the 1.0 tag (prompt v3, case B): move `docs-v2/` to `docs/v2/`, renumber the ADRs after the last real one,
   recheck the « Base in 1.0 » column by script, then phase 1.

## Known limits

- Section 4 of the plan (similar applications) is documented knowledge, not verified in code or by running them.
- The « Base in 1.0 » column of `MASTER_REQUIREMENTS.md` still comes from ADRs and module headers; recheck it by script at V2 start.
- ADR numbers stay provisional until V2 starts.
