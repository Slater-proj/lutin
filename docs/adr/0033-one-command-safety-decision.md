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

## Implementation (V2 F-4, 2026-12-04)

- `src/lutin/command_safety.py` owns the decision: `evaluate` (pure), `decide` (gathers the rules in force), `read_plan`, the hardline list,
  `segments`, `configured`. `approval_rules` keeps the storage of the rules (add, remove, remember, the answers per conversation) and its
  `decide` gives the rules' part of the same function; `safe_commands` keeps the validators of the read-only plans (ADR 0006) and the
  tokenizer (`split`); `core.build_read_commands` and `tools.build_outside_project` are re-exported from `command_safety`.
- The command tool (`tools/commands.run_tool`) asks `command_safety.decide` once and follows its effect; it is the only caller of
  `tools/process.start_process`, and the call comes after the decision. An MCP server's start command goes through `configured`: the
  person configured it and the model never writes it, so the program receives its arguments as data; the hardline list is read only when
  the program is a shell or one the list names (`sh -c "rm -rf /"`, `cmd /c rd /s`, `rm -rf /`), not for `docker run -e KEY=...` or a server
  whose name contains `shutdown`.
- Stricter than 1.x: a `deny` or `ask` rule is matched against every command a shell could run from the line: split at newlines, `&&`,
  `||`, `&`, `|`, `;`, parentheses, backticks and `$(`; each part also without its redirections (`>nul`, `2>&1`) and without what may stand
  before a command (`@`, `{`, `!`, `if ... then`, `do`, `call`, `start`, `env`, `nohup`, `time`, `exec`, `command`, `X=1`, cmd's
  `if exist x`, `cmd /c`, `sh -c`, `powershell -Command`); and the whole line again once its line continuations and escape characters are
  removed (cmd: `^`, quotes, PowerShell's backtick; sh: backslash, quotes). The hardline list reads the line as written and without those
  escapes. Quotes are not honoured when splitting, on purpose: the split only finds more refusals and questions, it never allows. A known
  consequence: `git commit -m "x; git push later"` with `deny git push *` is refused.
- Out of scope, stated so this ADR does not over-claim (found by the review of F-4): variable expansion (`git${IFS}push`, `%var%`),
  PowerShell aliases and abbreviated parameters (`ri x -r -fo`, `Remove-Item -Rec`, `-en`), cmdlets missing from the hardline list
  (`Format-Volume`, `Clear-Disk`, `Stop-Computer`, `iex (iwr ...)`), `rd/s` without a space, and a case-sensitive match of rules for `pwsh`
  on Linux. A command in one of these forms is not a read-only plan, so it is asked unless the conversation's automatic approval is on.
  Widening the hardline list for them is a later change with its own table rows.
- Point 3, the allowlist: the commands without approval were already changed only with the configurator right (`PATCH
  /settings/tool-safety`, decided for 1.0). They stay a list of declared commands (the exact command, or followed by simple arguments inside
  the workspace) rather than a list of programs: that is stricter than a program name and changes no stored setting.
- Point 2, the call sites: `tests/test_command_call_sites.py` reads the source and lists every reference to a process-starting function by
  file and function (68 functions, 80 references, `webbrowser` included); each is either decided or a fixed program chosen by Lutin, with
  its reason. A new one fails the test, including through an alias, `from subprocess import *`, a module reached through another,
  `__import__` or `getattr` (the reader is tested on those forms).
  Residual noted there: the change review's `core.git` runs `git status` and `git diff` without `core.fsmonitor=false` (the model cannot
  write `.git/`).
- Not covered yet, by design of the plan: tasks, recipe checks and workers do not exist; they will call `decide` when they are built
  (phases 2, 4, 5). F-7 gives children a minimal environment.
- F-7 (2026-12-04, SECURITY-006, SECURITY-011): `child_env.minimal` builds the environment of every start that runs what
  the model or a third party wrote: the command tool (`tools/process.start_process`, every shell), an MCP server
  (`mcp.Connection.ouvrir`) and the page check (`tools/syntax_check.check_js`). Kept: the search path, home and temporary
  folders, the Windows system folders and `PSModulePath`, language, time zone, terminal type, certificate bundles, the
  folders of tool chains (`JAVA_HOME`, `GOPATH`, `CARGO_HOME`...), the settings of uv, npm, pip, yarn and pnpm (a
  company mirror) unless their name says credential, and proxy addresses without credentials. Never kept: `LUTIN_*`, Lutin's `PYTHONPATH`, any token or key the person
  exported, the SSH agent socket. An MCP server also gets the values the person gave it, which win. Known consequence: a
  command that relied on an exported secret (`HF_TOKEN`, `GITHUB_TOKEN`) or on the SSH agent no longer finds it; secrets
  given per project come with P-1. The fixed programs Lutin chooses itself keep its environment (an engine needs its
  own variables). Tests: `tests/test_child_env.py` (children started for real list what they received; git, python and
  node give the same output with the minimal environment; a source check that the three starts pass `env=`); removing
  `env=` from `start_process` fails three of them.
- SECURITY-011 (2026-12-05): followed jobs (`followed_jobs.start`) are the fourth start with the minimal environment; a
  package-manager setting whose value has the shape of a key (`secret_detector`) is dropped too. Process ownership: a
  stop, a timeout or a cancel kills the tree the caller started and still holds; `tools.kill_tree` never targets Lutin
  itself or pid 0, and on POSIX signals a whole group only when the process leads a group that is not Lutin's own
  (otherwise the pid alone). Tests: `tests/test_process_ownership.py` (a command, a followed job: parent and child stop, a
  bystander keeps running; the group rule on a mocked `os`; a job and two MCP servers receive no planted secret and
  none of each other's variables; closing one server leaves the other running).
- `core.READ_COMMANDS` is gone: the decision builds the allow-list from the declared commands (`command_safety.read_plan`, cached).
- Tests: `tests/test_command_safety.py` (the table, in cmd and sh, with the bypass attempts), `test_command_call_sites.py`, one end-to-end
  case in `test_approval_rules.py` (red on the 1.x code), one in `test_mcp.py`. Four scratch mutations of the module (no split, no
  unescaping, an `allow` by beginning over a chained line, rules before the hardline list) are each caught by the table.
- Review: the plan asks for an N3+ review of the final diff; Fable 5.2 was not available to this account on 2026-12-04, so the review was
  N3 (Opus 5.5, independent of the author's reasoning). Its findings (a test that failed on POSIX, redirections, shell prefixes, line
  continuations, call-site forms, MCP false refusals) are fixed with tests, or listed as out of scope above.

## Alternatives

- Keep four layers and patch each gap: the audit shows the gaps come back.
- An operating-system sandbox: not available everywhere without dependencies; Lutin's position is protections in code (C-04).
