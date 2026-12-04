# ADR 0033 — One command-safety decision for every path

Status: **accepted** by the maintainer on 2026-12-04 (step 9, before F-4); decided on 2026-11-24 (V2 plan, D-10, from the 1.0 audit, 2026-11-24).

## Context

A command reaches the shell after four layers that each parse it their own way: the `READ_COMMANDS` regex, `safe_commands` (read-only commands
run without a shell), `approval_rules` (deny > ask > allow, ADR 0009) and `tool_settings` (commands the person declared safe, a denylist of
programs). The final review of 1.0 found three defects in the gaps: a prefix `allow` covered what a shell chains after it; a git read applied the
repository's own programs; the commands without approval can be changed with a session right while approval rules need the configurator right.
V2 adds paths that run commands: tasks, recipe checks, workers, MCP servers.

## Decision

1. One module owns the decision: one tokenizer (cmd and POSIX), one function `decide(command, context) -> (effect, reason, plan)` with the order
   **hardline > deny > ask > allow > read-only plan > ask by default**.
2. Every path that can start a process calls it: the command tool, recipe and acceptance checks, scheduled runs (read-only), workers, MCP server
   start commands. A test lists the call sites and fails if a new one does not go through it.
3. A rule by beginning (`git *`) only covers a simple command: no chaining, redirection or substitution. The commands without approval become
   an **allowlist** of programs, changed only with the configurator right, like approval rules.
4. Read-only plans run without a shell and with the hardening of 1.0's final review (git without repository programs).
5. The decision is pure and tested by a table of commands (each with its expected effect), including bypass attempts in both shells.

## Consequences

- One place to read, test and review; a class of bug removed before V2 adds surfaces.
- Some commands allowed today by a broad prefix will ask; the change is listed in the release notes.

## Way back

The module is a refactor with the same answers for every command of the current tests, plus the stricter cases; the commit can be reverted.

## Alternatives

- Keep four layers and patch each gap: the audit shows the gaps come back.
- An operating-system sandbox: not available everywhere without dependencies; Lutin's position is protections in code (C-04).
