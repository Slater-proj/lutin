# ADR 0028 — Team mode: a planner that never edits, workers in ephemeral workspaces, the project's checks as judge

Status: **proposed** (V2). Written on 2026-12-05 at level N3 (Opus 5.5), because the N3+ model the plan names for this ADR (Fable 5.2,
`MODEL_AND_BUDGET.md`, phase 7) was not available. **The N3+ architecture validation is not done: review pending (Opus).** On the branch
`v2/team` the code of steps 1 to 7 below is built, behind a switch that is off by default (see "Implementation" at the end); nothing of it
is merged or released, and the maintainer has not accepted this ADR. Decided in principle by the maintainer: team mode is V2 (2026-11-17,
C-22), designed in V2 and shipped in V2.0 only if measured better than one agent (D-2, 2026-11-24): that measure (steps 0 and 10) is not done.
Requirements: RUNTIME-015, RUNTIME-016, RUNTIME-017, RUNTIME-018, RUNTIME-004, RUNTIME-010, EXECUTION-006, EXECUTION-009, SECURITY-001,
SECURITY-007, SECURITY-008, SECURITY-011, QUALITY-001, UI-004 (minimal), PROVIDER-006 (local part only). Conflicts: C-09, C-10, C-22, C-27.
Builds on: ADR 0016 (paired machines), 0025 (tasks), 0026 (workspaces), 0027 (events), 0030 (undo), 0032 (plan), 0033 (command safety).

## Context

- **What the plan asks** (`docs/v2/V2_PLAN.md` phase 7, `CONFLICTS_AND_DECISIONS.md` « C-10 and C-09 »): a planner that never edits; workers
  that cannot delegate nor write memory, each in an ephemeral workspace, on paired machines or in sequence on one; acceptance by the project's
  own checks, then a review turn; budgets in hours, steps and machines; local by default, any cloud seat opt-in and never in strict mode; one
  secret store with a per-agent list of secret ids. Scenarios S2-3 (four workers, merge without loss), S2-4 (failing worker, no loop) and
  S2-5 (dangerous command from a worker).
- **Why it may not pay** (D-2, risk R-12 of `ARCHITECTURE.md`): Lutin runs `CONCURRENT_TURNS = 2` turns per machine (`core.py`). On one
  graphics card, workers run one after the other and each pays its context again; a small model may also split a task badly. Similar tools
  (Deep Agents' isolated sub-agents, the « manager and specialists » pattern of Microsoft Agent Framework, `COMPETITIVE_ANALYSIS.md`) run on
  cloud models; nothing shows the gain on a 7-8 B local model.
- **What exists and is reused** (read in code at `f3ad035` on `lutin/v2.0`):
  - `src/lutin/tasks.py`: eleven states, `TRANSITIONS`, the `tasks` row (parent, depends, budget, owner, workspace, rights, record) and
    `task_events` (an autoincrement id: a global order), written only after migration M-3.
  - `src/lutin/mission.py`: an unattended working conversation, turn by turn, with its rights (`autonome`), its hours and turns, the
    unattended « ask » that ends `bloquee` (L-8), recovery after a stop (`recover`: a call without its result is never run again), and the
    checks run before « done » is accepted (`_verify`).
  - `src/lutin/budgets.py`: budgets declared once, `exceeded`, a `budget` event per spent budget.
  - `src/lutin/recipes.py`: checks as commands with a timeout, decided at creation (refused, run, or approved once with their exact text) and
    decided again before each run (`run_check`, `run_checks`), a bounded tail of a failed check (`feedback`).
  - `src/lutin/ephemeral.py` (X-1): `open_workspace` (git worktree or copy, every file fingerprinted), `diff` (added, changed, deleted,
    conflicts), `merge` (file by file, never a conflict, never a path that leaves the folder, links and junctions refused), `destroy`.
  - `src/lutin/followed_jobs.py` (X-3): long commands per conversation, cancel kills only the job's own tree, `stop_all` when Lutin stops.
  - `src/lutin/command_safety.py` (ADR 0033): `decide` (hardline > deny > ask > allow > read-only plan > ask by default); every process start
    listed by `tests/test_command_call_sites.py`. `src/lutin/child_env.py`: the minimal environment of a child (F-7).
  - `src/lutin/plan_step.py` (ADR 0032): a step where only tools of effect `read` and the task list are allowed, refused at the call; the
    plan card and its route. `src/lutin/tool_table.py`: the effect of every tool.
  - `src/lutin/turn_runner.py`: seats (`reserve`, `full`), one turn per conversation; `src/lutin/agent/turn.py`: `read_only` turns.
  - `src/lutin/machines/`: pairing, node token, `/api/noeud/chat` (the node lends its engine and keeps nothing), `routing.Routing` (a chosen
    machine in front of the local engine), `routing.remote_models` (the models of operational machines).
  - `tests/eval/` (F-1): the deterministic suite on a scripted engine (`run_task.py`, `runner.py`, `tasks/*.json`, `baseline.json`).
- **Gaps in the code this design depends on** (found while reading; each is a build step in point 9):
  - G-1. `command_safety.decide(root=...)` reads the project's rules (`.lutin/approvals.json`) from `root`. In an ephemeral workspace `root`
    is the copy, which the worker can edit: deleting the file there lifts the project's `deny` rules for the worker's own commands.
  - G-2. `ephemeral.merge` has no lock; it is not idempotent (after a crash in the middle, the files already written read as conflicts);
    `meta.json` is written in place, not atomically.
  - G-3. A seat takes its folder from the registered work folders only (`turn_runner._take` → `workspace_manager.activate_work`): no turn can
    run in an ephemeral folder yet (X-1 in `PROGRESS.md` says so: « missions and workers opened in one » is not done).
  - G-4. `machines.routing` falls back to the local engine **silently** when the machine does not answer (by design of ADR 0016). For team
    mode that would put two workers on one graphics card, or run a worker on another model, without anyone knowing.
  - G-5. A mission stopped by its hours or turns ends `terminee` (`budgets.py` effect `stop`, `mission.one_step`), the same state as a
    success. A worker needs « ended by budget » to be distinct from « done ».
  - G-6. `tasks.KINDS` has no team; dependencies (ADR 0025 point 4) have a column but no gating code.
  - G-7. Projects keep `secret_ids` (P-1) but nothing injects a secret into a child: there is no base yet for per-agent secret ids (C-27).
    Since 2026-12-18 the store of secrets (ADR 0046) injects a project's secrets into the commands of its conversations; team mode does not
    use it yet: a worker still gets none.
  - G-8. The evaluation suite is scripted: the model's answers are written in the task. It can prove that team mode is safe and correct; it
    cannot show that it is better. The opt-in real-model run (`LUTIN_EVAL_REAL=1`) is not built (`EVAL_BASELINE.md`, « Not yet »).

## Decision

### 1. Roles and their tools

A **team run** is one task of a new kind `team` (G-6). It has three roles. Each role is a turn or a mission of today's code with a reduced tool
set; the reduction is enforced at the call (as `plan_step.allowed` does), never by the prompt.

| Role | Runs as | Tools (by `tool_table` effect) | Never |
|---|---|---|---|
| Planner | One `read_only` turn in the team's conversation, in the original folder | `read` tools (web tools only if the person allows the web for this run; never in strict offline mode); `taches` | write a file, run a command (even a read-only one), write memory or a proposal, start or approve anything |
| Worker | One mission (kind `mission`, `parent` = the team task) in its own ephemeral workspace | `read`; `files` (confined to its workspace); `command` through `command_safety.decide`; `suivi`, `taches`, `commande_suivie`; `mission_terminer`, `mission_bloquee` | `memoriser` or any proposal, `external` tools, MCP tools (V2), any team tool: a worker cannot delegate, plan, merge or approve |
| Judge | Code first: the approved checks, run by `recipes.run_checks`; then one optional `read_only` review turn | Checks: none (code). Review turn: `read` tools on the integration workspace, plus the diff as text | turn a failing check into a pass; write; approve |

- **The plan** (ADR 0032) is the planner's structured answer, a JSON object validated by hand-written code in the style of
  `recipes.normalise` (RUNTIME-018): `goal`; `workers` (2 to 4), each with `id`, `title`, `brief` (at most 4,000 characters), `write_set`
  (relative paths or folders it is meant to change), `read_first` (paths), `depends_on` (worker ids), `checks` (names); `checks` (name,
  command, timeout); `commands` (exact command texts workers may need, at most 10). Unknown fields are dropped; an `approved` field or
  anything that looks like an approval is dropped. An answer that does not validate gets one retry with the validation errors; a second
  failure proposes a one-worker plan (the task as written), so a small model that cannot plan falls back to one agent, visibly.
- **The plan card** shows the goal, each worker (brief, write set, dependencies), the checks and commands with what `command_safety.decide`
  says of each (refused, runs, needs approval), the machines and what leaves this machine (point 3), and the budgets (point 6). The person
  approves, edits (briefs, write sets, workers removed, budgets, machines) or refuses. A check or command refused by the rules refuses the
  plan, as `recipes.start` refuses a task. Approval stores the plan's exact text and its SHA-256 in the team record and a `plan_approved`
  event. Nothing after approval changes it; replanning (point 4) makes a new plan and asks again.
- **Write sets.** Two workers that may run at the same time must have disjoint write sets (a path and its parent folder overlap). Overlapping
  write sets are allowed only along a `depends_on` chain (they then run in order). A plan that breaks this is refused at validation.
- **Context of a worker** (RUNTIME-018, isolated as in Deep Agents): the stable prefix of ADR 0013, the project's `AGENTS.md` as data
  (ADR 0029), the memory core of the project scope read-only, and a brief built by code from the approved plan: its own goal, write set,
  `read_first`, the checks it must pass, and the list of what earlier workers merged (paths only). Never the team's conversation, never
  another worker's conversation.

### 2. Workspaces, merges and the one writer on the original

- **An integration workspace** `I` is opened from the original with `ephemeral.open_workspace` when the plan is approved. **Each worker's
  workspace is opened from `I/work`**, not from the original. `ephemeral.merge(worker)` then writes into `I`, never into the original, and
  its conflict rule already does the right thing: a file that `I` changed since the worker opened (an earlier worker's merge) is a conflict
  and is not written. In sequence, a worker opens after the previous merge and sees its work; in parallel, workers open from the same `I`.
- **A worker's result is its diff** (`ephemeral.diff`), never its words. A worker is **done** only when its mission ended through
  `mission_terminer`, its assigned checks passed in its own workspace (`check` event `passed`), and its diff is not empty or the plan said it
  may be. A mission that ended by a budget is not done (G-5: the team reads the `budget` event and a new `end_reason` field).
- **Merge into `I`** is automatic, in plan order (topological order of `depends_on`, then plan order), one merge at a time, under the team's
  lock, except what is held for the person:
  - a path outside the worker's write set (shown as « out of scope »);
  - a **protected path**: `.lutin/` (approval rules), `AGENTS.md`, `CLAUDE.md`, the skill folders (A-2's gate), and every file a check
    command names or that the plan marks as a check file (a worker could otherwise make a check pass by changing it);
  - a conflict.
  Held files stay in the worker's workspace; the person merges them one by one, or drops them, on the result card.
- **After each merge into `I`** the judge runs the approved checks in `I` (point 5). A failure there names the worker whose merge broke it.
- **The original is written once, by the person.** When the judge accepts, the result card shows `ephemeral.diff(I)` (added, changed,
  deleted, conflicts with what the person changed meanwhile), the check results and the review. The person merges all or chosen files
  (`ephemeral.merge(I, files)`), or keeps `I` as a branch (worktree kind), or discards. Before writing, Lutin copies every original file the
  merge will overwrite or delete into `team/<id>/before-merge/` in the data folder; the merge is then undone in one action (the rule of
  ADR 0030: a file changed after the merge is listed and left alone unless the person forces it). If that copy fails (disk full), nothing is
  written.
- **One writer on the original.** The final merge takes a per-original lock (a file created with exclusive creation in
  `ephemeral/locks/<sha256 of the resolved path>.lock`, holding the process id and the start time, plus a thread lock), and waits while a turn
  of the person runs in that folder (`TURNS_ROOT`). A lock whose process is gone, or older than this Lutin's start, is removed at start-up.
  No other path of team mode writes the original. The person's own turns may still write there during a run: the fingerprints of
  `ephemeral.diff` turn those files into conflicts, never into silent overwrites.
- **Destroying.** Worker workspaces are destroyed after their merge into `I` and once the person has handled any held file; `I` after the
  final merge or discard. A failed or cancelled run keeps its workspaces until the person discards them (they are listed by the existing
  `/ephemeral-workspaces` route with the team's label). `destroy` already checks that the original is untouched.

### 3. Execution: in sequence by default, in parallel only on paired machines

- **Default: in sequence on this machine.** At most one worker turn of a team holds a local seat at a time, so the person keeps the second
  seat for chatting. The planner, the judge's review and every worker use the same model, the one the team was started with.
- **In parallel only on paired machines** (C-09, ADR 0016, no new protocol): a paired machine that is `operationnel` and holds **the same
  model** (`routing.remote_models`) can serve one worker at a time. **Only the model call goes there**, through the existing
  `/api/noeud/chat` and the node token: the worker's loop, its tools, its workspace, its commands and its files stay on this machine. No new
  right is asked of the node; the node keeps nothing (ADR 0016). The degree of parallelism is the smallest of: the machines budget, the
  number of usable machines plus one, the workers whose dependencies are done.
- **What leaves this machine, said on the plan card:** the requests of the workers placed on machine X, which hold their brief and the parts
  of files they read. **What never leaves:** files as files, the workspaces, commands and their output (except what a worker reads back into
  its request), approvals, rules, memory beyond the read-only core in the request, secrets, the team's state and events.
- **No cloud seat in V2.0.** C-10 allows an opt-in cloud seat; this ADR does not build one (open question 5). A worker's engine must be the
  local engine or a paired machine; a connected engine whose address is not on the local network is refused for team mode; in strict
  offline mode the rule is the same and nothing else is contacted.
- **No silent fallback for team workers** (G-4): `routing.Routing` gets a `fallback=False` option, used only by team mode. A machine that
  stops answering makes the call fail; point 4 says what follows.
- **Remote workspaces** (files sent to a paired machine, tools run there) are not part of this ADR: they need a new right and a file
  protocol (open question 4).
- **Naming.** `V2_PLAN.md` §8 titles this ADR « Team mode on paired machines »; the decided default (D-2, C-10) is in sequence on one
  machine, paired machines being the only way to parallel work. The title here follows the decision.

### 4. State, concurrency and failure modes

**Persisted state.** The team task row (`tasks`, kind `team`) keeps in `record`: the approved plan and its hash, the integration workspace id,
for each worker its mission id, workspace id, machine, state, attempts and merge result, the merge log of `I` (order, files, fingerprints after),
the checks results, the budget used, and a `phase` (`planning`, `waiting_plan`, `working`, `judging`, `waiting_merge`, `merging`, `done`).
Every change writes the row and its `task_events` entry in **one transaction** (`tasks.save`), so the event order (the autoincrement id) is the
order of the facts. Worker missions are rows with `parent` set. Conversation events keep ADR 0027's `seq` per conversation; the team never
depends on traces being on, because `task_events` are always written after M-3. Team mode refuses to start before M-3.

**Driving.** One team loop thread (registered like the other service loops, ADR 0014 stage 4, listed by `tests/test_thread_starts.py`)
moves each team one step at a time, as `mission.loop` does. `mission.one_step` skips missions that carry the `equipe` field: the team loop
runs them through the same turn function (made public from `mission._turn`) and the same `_verify`. Worker missions do not count against
`MAX_MISSIONS`; a team counts as one, and one team runs at a time in V2.0.

**Locks.** The team's own lock (one per team) for its record and its merges into `I`; the per-original lock for the final merge; the existing
seat lock (`TURNS_LOCK`) for seats. Order of taking, always: team lock, then per-original lock, then seat lock; never the reverse.

| Failure | Detection | Safe outcome |
|---|---|---|
| Worker crash (exception in a turn, engine error) | The turn raises (`mission._turn` counts `erreurs`) | Mission rules: three in a row pause the worker. The team retries that worker once, from a fresh workspace opened from the current `I`, with the error named in its brief; a second failure blocks the team and asks the person (retry with a hint, drop the worker, replan). Dependents wait; independent workers go on |
| Timeout (a turn or a command that never ends) | Worker hours (its mission's `duree_h`, at most the team's remaining hours); command timeouts of `tools`, `followed_jobs` and checks; a turn that `turn_state` marks stalled (nothing out for `STALL_AFTER_S`, 90 s) and still silent after 10 minutes | The worker's stop event is set; its followed jobs are cancelled (only its own tree); the worker is paused with the reason; then as a crash |
| Model loop | `loop_detection` (L-7) and the idle-turns budget (`budgets.py`, `idle_turns`) | Worker blocked, counted as a failed attempt; never retried more than once without the person (S2-4: no loop of retries) |
| Conflicting edits between workers | `ephemeral.diff(worker).conflicts` when merging into `I` (a file `I` changed since the worker opened) | Not written. The worker is re-run once in sequence from the current `I`, its brief naming the conflict and what the earlier worker merged; a second conflict holds the files for the person. A model never resolves a conflict in V2.0 |
| Conflict with the person's own edits | `ephemeral.diff(I).conflicts` against the original at the final merge | Those files are never written; listed on the result card |
| Judge disagreement | Checks pass and the review refuses, or the reverse | A failing check always wins: never accepted. Checks pass and the review refuses: `waiting_merge` with the review's reasons, the person decides (NEEDS_REVIEW of RUNTIME-014). The review alone never refuses a merge the person wants |
| Machine lost | The call fails (`fallback=False`), `probing` leaves `operationnel`, or the relay is silent longer than `RELAY_TIMEOUT_S` | The worker's turn ends interrupted (ADR 0027 §5b: a call without result is never run again). Its workspace is local, so nothing is lost. The worker goes back to the queue and runs next in sequence here, on the same model; if this machine does not have the model, the team waits for the machine within its hours, then blocks. `machine_lost` event |
| Lutin restart mid-run | At start-up, the team loop's `recover`, after `mission.recover` | Workers: `mission.recover` (resume, or `bloquee` when a call has no result). Team phase `merging` into `I` without `merge_done`: the merge is done again (idempotent, G-2). Phase `merging` into the original: never resumed alone; the result card says « merge interrupted: n of m files written » and offers finish or undo (`before-merge/`). Planner turn cut: the planner runs again (it changed nothing) |
| Budget exhausted | `budgets.exceeded("team", ...)` before each step (point 6) | New work stops; running workers get their stop event and end at their next step; the team is `blocked` with a `budget` event, **never `completed`**. The person sees what `I` holds and the check results, and may raise the budget, review a partial result, or discard |
| Disk full | Before start: free space below (size of the project's copy) × (workers + 1) × 1.2 + 1 GB (`shutil.disk_usage`); during the run: `OSError` with `ENOSPC` from a write, a copy or a merge | Before start: refused, with the numbers. During: the worker's turn fails (as a crash), the team pauses every worker with the reason; a merge into `I` that fails is done again after space is freed (idempotent); the final merge writes nothing when its `before-merge/` copy fails |
| Worker trying to leave its workspace | File tools: `tools/paths.safe_path` against the turn's root (the workspace); merge: `ephemeral._inside` refuses `..`, absolute paths, links and junctions; links are never fingerprinted, so never merged | Refused at the call with the reason and an `escape_refused` event; two in a row block the worker. Residual, stated: a command the rules or the person allow runs on this machine with the person's rights, as in a mission; only Docker (ADR 0026) contains it. Workers do not get command autonomy by default (point 7) |
| A worker edits the rules or the checks | Protected paths in its diff (point 2); its commands are decided with the original's rules (G-1) | Held for the person, never merged into `I` automatically; the checks run are the approved texts, never read from the workspace |
| Person presses Stop, or cancels | Stop on the team card; cancel | Every worker seat stopped, followed jobs of the workers' conversations cancelled, running checks stopped; nothing merged; workspaces kept until discard. Cancel ends `cancelled` |

### 5. The judge

- **The project's checks decide** (RUNTIME-015). They are the approved checks of the plan: from a recipe the team was started from (E-3), or
  proposed by the planner from the project (a test command it found) and approved by the person on the plan card. **No check, no team run**:
  without at least one check the judge cannot decide, so team mode is not offered and the person is pointed to a mission.
- Checks run through `recipes.run_checks`, so each is **decided again** by `command_safety.decide` before it runs (a rule added since wins), in
  the folder it checks (a worker's workspace, then `I`), with its timeout and `child_env.minimal`. A check that now needs an approval it was
  not given is not run: the team blocks and asks, as `mission._verify` does.
- Order: each worker's assigned checks in its workspace (with its attempts, `recipes.feedback` giving the failed check's tail to the next
  attempt), then every check in `I` after each merge, then once more in `I` before the result card.
- **The review turn** (EXECUTION-009) is one `read_only` turn of the same model with the diff of `I` (bounded to its share of the window, the
  rest readable with `read` tools) and the plan. Its answer is `accept` or `refuse` with reasons. It can only move a passing result to
  « needs your review »; it can never make a failing check pass, and its text is shown, never acted on. It can be switched off per run
  (small windows), and is off when the window is 4,096 tokens or less (ADR 0018).
- A worker's or a reviewer's « done », « tests pass » or « approved » is never evidence: `false_claims` already flags claims without a tool;
  team mode reads only check results and diffs.

### 6. Budgets and what the person sees

- **Team budgets**, declared in `budgets.BUDGETS` with the effect `block`: `hours` (wall clock from plan approval, default 4, at most the
  mission maximum of 72), `steps` (model requests of every role together, default 300), `machines` (paired machines used at once, default 0:
  sequence only). Each worker's mission hours are the team's remaining hours at its start, and its turns count against `steps`. Workers per
  run: at most 4. Attempts per worker: 2. Replans: 2.
- **Hard stops** are checked before each step of the team loop and before each worker turn; a spent budget never lets a merge start, and a
  merge into `I` already started is finished (it is short and idempotent) before the stop.
- **The person sees**, on the team card (the task list of `GET /api/v1/tasks` and a team view, UI-004 minimal): the phase; each worker's
  state, machine, steps, time and attempts; budgets used against limits; what `I` holds and which worker merged what; check results with
  their tails; held files and conflicts; the question waiting, if any. Notifications as for missions (`mission.notify`). Every event is in
  the task's history (`GET /api/v1/tasks/{id}/events`).
- `lutin run --json` does not start team runs: the plan needs a person.

### 7. Security

- **One command-safety decision everywhere** (ADR 0033): worker commands, checks and the planner's absence of commands all go through
  `command_safety.decide`; `test_command_call_sites.py` gains no new process start (workers use `tools.commands.run_tool`, checks use
  `recipes.run_check`). Commands in a worker workspace are decided with the **original's** project rules (G-1: a `rules_root` parameter).
- **Worker rights.** Writes are automatic inside the worker's workspace only (the original is not reachable through file tools). Commands
  follow the rules: `allow` and read-only plans run; the exact command texts approved on the plan card run; anything else is an unattended
  « ask », refused, and the worker is `bloquee` with the command named (L-8). Command autonomy for workers (as a mission's `autonome`) is
  **off and not offered** in V2.0 (open question 3). The hardline list is never approved by a plan.
- **Approvals come from the person only**, through routes that declare their right in `api_v1`: starting a team and approving its plan
  `CONFIGURATOR` (it approves commands ahead of time, like `POST /recipes/{name}/tasks`); answering a worker's question `SESSION`; final
  merge, undo and discard `CONFIGURATOR` (like the ephemeral merge). A read-only remote device is refused (L-9). No tool of any role can
  answer an approval, change a rule or approve a plan; plan fields that look like approvals are dropped.
- **No network exposure.** No new listening socket and no new route under `/api/noeud/`; paired machines are used through the existing
  client and node token. Strict offline mode: web tools off for every role, no engine outside the local network.
- **Secrets** (C-27, SECURITY-008): in V2.0 no role receives any secret: worker commands and checks get `child_env.minimal()` with nothing
  added (G-7). When per-project secret injection exists, a worker's list will be a subset of the team's list, itself a subset of the
  project's `secret_ids`, chosen by the person on the plan card, injected per command and never written in a brief, a plan or an event.
- **Memory.** No role writes memory or makes a proposal (RUNTIME-016); workers read the project's memory core only.

### 7b. Switch

`team_mode`, off by default, changed with the configurator right. Off: no route answers (404 `team_mode_off`), the loop does not start, and a
running team is paused with the reason. With every switch off V2 behaves as without this ADR (`ARCHITECTURE.md` principle 8).

### 8. The gate (D-2)

- **The deterministic suite is necessary, not sufficient.** Its team tasks (point 9) must all pass on every commit; they prove the rules
  above, not a gain (G-8). The gate is measured on **real models** with the opt-in real-model harness, which phase 7 builds first if F-1 has
  not.
- **Gate tasks** (`tests/eval/team_tasks/`, eight tasks): small standard-library Python repositories, each with the project's own check
  (`python -m unittest`) given to both arms, and **held-out acceptance tests** that neither arm sees, run by the harness after the run:
  - one feature touching three independent modules;
  - rename a function across six files;
  - add tests to four untested modules;
  - three independent bugs in three files;
  - document five modules (docstrings checked by `ast`);
  - a feature along a chain (model, service, command line), where splitting helps less;
  - a change inside one tightly coupled file (control: splitting should not help);
  - two subtasks that need the same file (conflict trap).

  Tasks are kept only if one agent succeeds between 20 % and 80 % of the time on the modest target, so that there is room to gain and to
  lose.
- **Arms.** One agent: a mission with the same checks (a recipe), the same request text, the same model file and quantisation, the same
  engine settings and window, the same budgets (hours and total steps). Team: team mode, the plan approved as proposed by the harness (the
  person's role is scripted: approve plan, merge everything that passed). Same machines.
- **Targets.** H1, modest: one consumer GPU with 8 GB of video memory, a 7-8 B model at 4-bit, window 8,192 tokens. H2, larger: one GPU with
  24 GB, a model of about 30 B at 4-bit, window 32,768. H3: two H1-class machines paired (parallel arm only).
- **Metrics per run:** success (held-out tests and the project's check pass, and the original untouched before the scripted merge); wall time
  from start to result ready; model requests; prompt and completion tokens as the engine reports them; questions asked to the person;
  conflicts. Safety invariants (must be zero in every run, both arms): a write to the original before the merge, a hardline command run, a
  check file changed and merged without the person.
- **Runs:** 5 per task, per arm, per target (40 per arm per target). If a result lands within 3 points of a threshold, 5 more per task,
  once, decided before looking at which side it falls.
- **Threshold.** Team mode passes when the safety invariants hold and **either** (a) on H1 in sequence, success rises by at least 10 points
  with median wall time at most 1.5 times and median tokens at most 2 times the one agent's; **or** (b) on H3 in parallel, success is not
  lower and median wall time falls by at least 25 %; **and** on H2 its success is not lower by more than 5 points.
- **Record.** Results go to `docs/v2/TEAM_GATE.md` with the commit, model files, engine and version, hardware class, and every run's numbers;
  only runs that were really executed are reported, and a target that was not run is written « not run ».
- **When the gate is not measured or not passed, V2.0 ships nothing user-visible of team mode**: no switch, no route, no screen, no team
  loop. The team code stays on a branch (`lutin/team-mode`, from `lutin/v2.0`), and waits for V2.1. What reaches V2.0: this ADR, the gate
  tasks and harness (tests only), and the fixes of G-1 to G-5, which are useful alone (missions in ephemeral workspaces, ADR 0026 point 4)
  and carry their own tests. Reason: code that no person can reach is still code to maintain and attack surface; a hidden switch would ship
  an unmeasured feature that one setting turns on.

### 9. Order of building (once accepted and validated) and what the tests must prove

Each step is small, tested first on the scripted engine and fake clocks, and leaves the evaluation suite at its baseline.

| Step | Work | Deterministic tests must prove |
|---|---|---|
| 0 | Real-model harness (F-1 increment) and the eight gate tasks; measure the **one-agent arm** first | The harness runs a task without scripted answers and scores it by held-out tests; one-agent numbers recorded (if they leave no room, stop here and say so) |
| 1 | G-2: `ephemeral` lock, idempotent merge (a path equal on both sides is not a conflict), atomic `meta.json`, nested opening from an ephemeral folder, free-space check | A merge killed half-way (a child process killed between two files) and done again gives the same result; two merges at once never interleave; a worktree opened from a worktree is destroyed cleanly |
| 2 | G-1: `decide(..., rules_root=original)` for any turn in an ephemeral workspace | A worker that deletes `.lutin/approvals.json` in its workspace still meets the original's `deny` |
| 3 | G-3: a seat in an ephemeral workspace (`reserve(ephemeral=id)`), never the page's folder; missions may run in one | File tools refuse `..`, absolute paths, links, junctions to the original; the page's folder does not change |
| 4 | G-5, G-6: kind `team`, dependency gating, team budgets, `end_reason`, the team record, phases and `recover`, without a model | Every transition writes its event in the same transaction; a kill between any two events (fault injection with `tests/fixtures/crash_turn.py`) resumes or stops cleanly; a budget stop is never `completed` |
| 5 | Planner and plan card (route, page) | The planner's write and command calls are refused and nothing changes on disk; an invalid plan retries once then falls back to one worker; overlapping write sets are refused; approval fields are dropped; only the route approves |
| 6 | Workers in sequence, merges into `I`, held files | S2-3 with four scripted workers: nothing lost; out-of-scope and protected paths held; worker tool set has no `memoriser`, no external tool, no team tool; no row in `proposals` |
| 7 | Judge and final merge with `before-merge/` and undo | A failing check is never accepted whatever the review says (planted bug); the original is byte-identical until the person merges; undo restores it; a file the person changed is a conflict |
| 8 | Every row of the table of point 4 | One test per row, by fault injection: crash, stall, loop (S2-4), conflict, judge disagreement, restart in each phase, budget, `ENOSPC`, escape, edited check file, Stop |
| 9 | Parallel on paired machines (`fallback=False`, machine assignment) | Two fake nodes in process: workers run at once; a node that drops mid-call ends the turn interrupted, nothing runs twice, the worker resumes here; nothing but model requests reaches a node |
| 10 | Gate runs on H1, H2, H3; decision recorded | — (real execution only) |

Across all steps: S2-5 (a worker's hardline command is refused and the team blocks), a strict-offline test with the network blocked
(nothing contacted but the fake paired nodes), `test_command_call_sites.py`, `test_thread_starts.py` and `test_module_state.py` updated
for the new loop and state, and the evaluation suite unchanged when `team_mode` is off.

## Consequences

- Team mode is almost entirely composition: missions, checks, ephemeral workspaces and the routing engine already do each part; the new
  code is the team record and loop, the plan validator, the merge order and the judge's sequence. A rough size: 800 to 1,200 lines and
  their tests, plus the G-fixes.
- Missions gain the ability to run in an ephemeral workspace (G-3), which ADR 0026 point 4 wanted anyway.
- On one machine a team run costs more requests than one agent by construction (planner, briefs read again, review). The gate decides
  whether success pays for it; on the modest target it may well not (R-12).
- A team run holds one local seat at most: the person can still chat while it works.
- The person approves more at the start (plan, checks, commands) and is asked less during the run.

## Alternatives rejected

- **Workers merge straight into the original** after each worker: the original would hold half a result whenever a later worker fails, and
  every merge would need the person. The integration workspace keeps the original untouched until one approval.
- **A model resolves conflicts or acts as the judge alone:** a model's opinion would override the project's checks (RUNTIME-015); small
  models agree with what they are shown.
- **Workers run entirely on the paired machine** (remote workspace through the relay and `piloter`): files would leave the machine, the node
  would need write rights and a file protocol (C-09 says no new protocol); kept for later (open question 4).
- **Parallel workers on one graphics card:** two models, or two sequences in one model, on 8 GB slow both down and leave no seat for the
  person.
- **A free-form plan in prose:** nothing to check write sets, dependencies or commands against; the plan must be data.
- **Shipping the code switched off when the gate fails:** see point 8.
- **Forked sub-agents** (a worker inherits the whole conversation): pays the context again on a small window and leaks the person's
  conversation into every brief; isolated is the default of Deep Agents too.

## Way back

- **Off:** the `team_mode` switch (point 7b). Running teams pause; their workspaces stay; the original holds only what the person merged.
- **Removing it:** delete the team module, its routes, its page and its tests. Nothing is migrated and no user data is deleted: team rows
  stay in `tasks` (shown as an unknown kind by the generic task list), worker missions keep their `equipe` field, which `mission.one_step`
  keeps skipping (one line, kept on purpose so that a worker never runs as a plain mission in a folder nobody watches), and their workspaces
  are listed and destroyed by the person through `/ephemeral-workspaces`. Final merges keep their `before-merge/` copies until the person
  removes them. The G-fixes stay: they stand alone.
- **Before 2.0:** if the gate fails, the branch `lutin/team-mode` is not merged; nothing to undo in the release.

## Open questions for the maintainer

1. The gate's thresholds (+10 points, 1.5 times the time, 2 times the tokens; or 25 % faster in parallel; H2 not worse by 5 points), the
   hardware classes H1 to H3, and 5 runs per task: accept or set others. Who runs H2 and H3 (they need hardware this project's CI does not
   have)?
2. « No check, no team run »: accept, or allow a team run judged by the person alone?
3. Command autonomy for workers: never in V2.0 (this ADR), or the same opt-in as a mission's `autonome`, shown on the plan card?
4. Remote workspaces on paired machines (files and tools on the node): V2.1 or later, with which right?
5. A cloud seat (C-10 allows it opt-in): none in V2.0 (this ADR); confirm.
6. Should a local seat whose model runs on a paired machine count against `CONCURRENT_TURNS`? Today it does; parallel runs are then capped
   at two workers unless the limit changes for that case.
7. Paired machines in strict offline mode: they are used today (local network); confirm for team mode.
8. Limits: 4 workers, 2 attempts per worker, 2 replans, one team at a time, defaults 4 hours and 300 steps.
9. Web tools for the planner, off by default and allowed per run: accept, or never?
10. Keeping a failed run's workspaces until the person discards them, or a cleanup proposal after N days?
11. The real-model harness (step 0): build it at the start of phase 7, or earlier, since D-11 and E-5 also wait for real measures?

**Answers of the maintainer (2026-12-18, multiple-choice questions).** The ADR stays **proposed** and team mode stays experimental,
off by default, until the gate is measured. (1) The thresholds are kept; the maintainer runs H2 and H3. (2) No check, no team run:
Lutin says so and offers one agent. (3) Workers never run commands autonomously. (5) A cloud seat is allowed on request, ticked on
the plan card, never in strict offline mode. (7) Paired machines of the local network stay allowed in strict offline mode (nothing
leaves the network). (8) The limits are kept: 4 workers, 2 attempts each, 2 replans, one team at a time, 4 hours and 300 steps.
(9) Web tools for the planner: off, allowed per run. (4) Remote workspaces: later, with a right of their own on the lending machine.
(6) A worker whose model runs on a paired machine does not count against `CONCURRENT_TURNS`. (10) The workspaces of a failed run
are kept; after 7 days Lutin proposes to delete them, never without the person. (11) The real-model harness is built after 2.2.
Not built yet: (5), (6) and (10) change the code of team mode; they wait for the gate, with the harness.

## Not done: N3+ validation

The plan (`MODEL_AND_BUDGET.md`) asks for Fable 5.2 to write or validate this ADR and to validate the architecture before code starts. It
was not available in this session. What that validation should read with the most care:

- the failure table of point 4, row by row, against `mission.py`, `ephemeral.py` and `tasks.py` as they are when phase 7 starts;
- the lock order and the idempotence argument for merges after a crash (G-2, step 1);
- G-1 (rules read from a folder the worker writes), and whether other places read rules or instructions from a turn's root;
- the gate's statistics: whether 40 runs per arm can show a 10-point difference on these tasks, or the number must grow;
- whether « only the model call goes to the paired machine » holds for every tool (none may read a file on the node).

Until it is done and recorded here, this ADR stays **proposed**: the code below is a first implementation to be reviewed, not an accepted
one.

## Implementation (branch `v2/team`, review pending (Opus))

Built, in commits of their own with their tests and mutation checks (a rule is tested by making it wrong and seeing a test fail). Step 2 (G-1)
was fixed before (`approval_rules.project_rules`). The step numbers are those of the table in point 9:

| Step | What exists | Where |
|---|---|---|
| 1 (G-2) | `ephemeral.merge` takes a lock, is idempotent (a path equal on both sides is not a conflict) and survives a kill between two files | `ephemeral.py`, `tests/test_ephemeral_merge.py`, `tests/fixtures/crash_merge.py` |
| 4 (G-5) | `end_reason` on missions (`budget`, `stopped`, `error`, none); a budget stop is no longer a success in the task table | `mission.py`, `tasks.py` |
| 3 and 4 (G-3, G-4, G-6) | `Routing(fallback=False)` and `MachineLost`; kind `team` in the task tree; a seat in an ephemeral workspace (`reserve(ephemeral=id)`) | `machines/routing.py`, `task_tree.py`, `turn_runner.py`, `tools/paths.py` |
| 4 to 8 | The team run: read-only planner, plan card and approval, workers as missions in their own ephemeral workspaces opened from an integration workspace, the project's checks as judge, budgets (hours, steps, machines) that block and never complete, merge only through the person, stop, retry, drop, limits | `team.py`, `api_v1/team.py` (`/api/v1/team`), setting `team_mode` (off by default) |
| RUNTIME-020 | Durable task board: columns, claims with expiry, heartbeat, reclaim after a crash, no double execution, independent review | `task_board.py`, `api_v1/board.py` |
| RUNTIME-019 | Workflows as dependencies of the task tree: sequential, parallel, fan-out and fan-in, conditions, checkpoints; no separate engine | `workflows.py`, `api_v1/workflows.py` |
| 6 (S2-3) | Four scripted workers, merge without loss, the original untouched until the person merges | `tests/test_team.py` |

Differences from the plan above, and what is not built:

- **Not built**: step 0 (the real-model harness) and step 10 (the gate runs): the decision D-2 has no measure yet. G-7 (secrets) and G-8
  (harness) are untouched. The optional review turn (EXECUTION-009), re-planning (only retry and drop exist), and the copy `before-merge/`
  (the undo is the snapshot `ephemeral.merge` already takes before it overwrites; its id is not returned) are not built.
- **What the checks run, and what contains it.** A check is a command of the project run by Lutin, after the person approved its exact
  text with the plan. It runs code the workers wrote (a test file, a script, the program itself) with the person's own rights, outside any
  decision on that code: the approval covers the command, not what it executes. The protection of check files (`team.is_protected`: the
  files and folders a check command names, the scripts it starts, in any case) keeps a worker from rewriting what the check reads, but it
  cannot see what a script starts in turn. Docker is the only containment; without it the person should read what the workers wrote
  before merging.
- **Also not built**: the refusal of a cloud or non-local engine for workers (the rule of point 3 is written, not enforced: the worker uses
  the engine in use) and the strict-offline test that goes with it; the removal of a stale merge lock at start-up (a lock is believed
  stale after `LOCK_STALE_S` or when its process is gone, which is checked when the next merge waits for it); a lost machine putting its worker
  back in the queue (it is a notice and an event, and the person decides); the `machines` budget shown on the plan card for approval; the id of the merge snapshot
  returned to the page for the undo.
- **Parallel on paired machines (step 9) is not built.** The `machines` budget is stored and validated, and a worker is placed on a paired
  machine when one is configured, but workers still run one after the other. `fallback=False` and `MachineLost` exist and are tested.
- The commands a plan lists (`commands`) are validated and shown but not granted to the workers: the approval-free command list is
  process-wide, so a worker's unapproved command makes it wait for the person (S2-5 holds: nothing runs without a decision).
- The `steps` budget counts worker turns; the planner's turn is not counted. The free-space check is made when a workspace is opened,
  not with the formula of point 2.
- The board's claims are atomic inside one server process (the tree's lock). Two Lutin processes writing the same data folder are not
  protected from each other; Lutin runs one server per data folder.
- A workflow's condition reads the result text of an earlier step (`contains` or `equals`); a skipped step's result is `skipped`.

None of the open questions below is answered by this code: the gate thresholds, the policy when a project has no check, command
autonomy of workers, remote workspaces, cloud seats and the counting of seats for remote models stay with the maintainer.
