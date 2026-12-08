# ADR 0025 — One task model for missions, goals, scheduled runs, cards and background jobs

Status: **accepted** on 2026-12-04, under the maintainer's go-ahead to build every phase of the V2 plan (L-1); decided by the
maintainer on 2026-11-19 (C-12, with C-24).
Requirements: RUNTIME-007, RUNTIME-010, RUNTIME-014, RUNTIME-019, RUNTIME-020, RUNTIME-021, LEARNING-010, LEARNING-011, UI-001, UI-007.

## Context

- **1.0 has three kinds of long work**, each with its own storage and its own states, according to the module headers at `3a0e6b9` (not re-audited):
  - missions (`mission.py`): hours of work, with a forced progress sheet;
  - scheduled tasks (`scheduled_tasks.py`): weekly or once, read-only, the ten last runs kept;
  - background jobs (`background_jobs.py`): one instruction applied to every document of a folder.
- **The sources add:**
  - a task tree (S2 §5.2);
  - persistent goals with a judge (S3 §11, S6 §14A);
  - a kanban with worker claims (S3 §14);
  - workflows (S6 §13A);
  - recipes (S6 §8C);
  - cron jobs (S3 §13);
  - heartbeats (S3 §12);
  - a mission centre (S6 §18).
- **Two constraints pull in opposite directions:**
  - M §6 asks for one runtime and one persistence;
  - S3 §12 asks not to confuse heartbeat, cron, goal and mission, which differ in behaviour.

## Decision

1. **One `tasks` table in the store of ADR 0017.** Fields:
   - id, kind, title, goal, acceptance criteria;
   - parent and dependencies;
   - budget (hours, steps, tokens, money, machines) and attempts;
   - state, owner (person or agent), workspace (ADR 0026), conversation;
   - result and history (one row per transition, in `task_events`).
2. **One set of states, shared with the turn states of ADR 0012:** pending, planning, running, waiting_approval, waiting_dependency, paused,
   retrying, completed, failed, blocked, cancelled. A transition is a function that checks it is allowed and writes the event. No task stays
   running after a crash: at start-up a running task without a live owner goes to *paused* with the reason « Lutin stopped » (RUNTIME-009).
3. **The kinds keep their behaviour:**
   - **mission**: autonomous or dry run, forced progress sheet;
   - **scheduled run**: read-only, a fresh conversation unless the task says otherwise, triggers of PLAN step 6.4;
   - **background job**: a folder walk;
   - **goal**: cycles judged DONE, CONTINUE, BLOCKED, WAIT or NEEDS_REVIEW, and the user's message comes first;
   - **card**: claims with an expiry;
   - **heartbeat**: later, only when the session is idle.
4. **A workflow is tasks with dependencies.** A task becomes runnable when its dependencies are completed. There is no second engine.
5. **A recipe is a saved template in JSON** (the standard library has no YAML parser). It holds a goal, instructions, tools, skills,
   parameters and criteria, and creating a task from it fills the parameters.
5b. **Acceptance checks** (the « retry with checks » of Goose recipes, read in code: `docs/v2/COMPETITIVE_ANALYSIS.md`, level 2, §3) are commands like
   any other.
   - They go through the approval rules: those that need no approval (ADR 0006) run without asking; any other is approved once, when the task or the recipe is created, and is shown there.
   - Each check has a timeout.
   - A failed attempt gives the next one **the name and a bounded tail of the output of the failed check**. Goose resets to the first message, so its next attempt is blind.
   - Attempts and their results go in `task_events`.
6. **Budgets are checked in one place**, which stops new work, ends cleanly, keeps the state and writes a report (RUNTIME-010).
7. **The existing missions, scheduled tasks and background jobs migrate** into the table with the next versioned migration. Their screens stay and read the table.

## Implementation (V2 L-1, 2026-12-04)

- `src/lutin/tasks.py` holds the eleven states, the transition table (`TRANSITIONS`, `allowed`), the map from the states of 1.x
  (`state_of`), and the storage: `tasks` and `task_events`, created by migration M-3 (`schema_migrations`, `user_version` 3). The
  `checkpoints` table first planned here was dropped by L-3 before any release: ADR 0030 keeps the file backups as checkpoints.
- A row keeps the module's own record whole (`record`) and the shared fields read from it at each write: title, goal, state, reason,
  workspace, conversation, result, budget (the mission's hours) and rights (the mission's `autonome`, `auto_ecriture`, `auto_commandes`;
  `read_only` for a scheduled task, SECURITY-014: the right is visible on the task). The id is `<kind>-<id of 1.x>`, so that two kinds
  never meet; `ref` is the id the routes of the kind use.
- The three modules keep their behaviour and their single read and write points. Once M-3 is done, `read` returns the table's records
  (`tasks.records`) and `_write` writes the table first (`tasks.save`, one transaction), then the JSON file as in 1.x: the dual write of
  `MIGRATION_AND_ROLLBACK.md` §3, so that going back to 1.x shows the same missions, tasks and jobs. Before M-3 nothing changes. A
  background job's progress stays in `fond/<id>/etat.json`; `write_state` moves the task's state with `tasks.set_state`.
- Each change of state is a `state` event. A change the table does not allow is still applied and recorded as `state_unexpected`: the
  person's work is never refused because of the model, and a test runs the flows of the three modules and finds none.
- M-3 saves `missions.json`, `planifie.json`, `fond/travaux.json` and every `fond/<id>/etat.json` in the migration's zip with the
  database, imports them, and turns a running mission or a waiting or running job into a paused one, with the reason « resume it to
  continue » (never resumed alone). The files are rewritten after the commit, so that an interrupted migration leaves them untouched.
  A scheduled task's `historique` becomes `run` events.
- `GET /api/v1/tasks` and `GET /api/v1/tasks/{id}/events` (session right): the three kinds in one list with the shared states, and a
  task's history. Empty, with a notice, before M-3.
- L-2 (2026-12-04), budgets in one place (point 6): `src/lutin/budgets.py` declares each budget once (name, kind, effect:
  `stop`, `pause` or `block`) and decides with `exceeded`; the modules give the limits (the mission's hours set by the person, the
  module constants for turns, errors in a row and idle turns, the job's errors in a row) and keep their words for the person. Each
  spent budget writes a `budget` event (used, limit, effect) in the task's history: the report RUNTIME-010 asks for. Not task
  budgets, on purpose: money (local models), tokens, CPU and memory (`check_before_request` makes a task wait before each request).
- L-2, recovery after a hard stop (point 2, refined by RUNTIME-009): a mission that was running is not paused wholesale. When its
  last turn left a tool call without its result (`storage.unanswered_calls`), nobody knows whether the action happened: the
  mission asks (`bloquee`, the action named, a notification), and the call is never run again (its next turn reads it as
  interrupted). Otherwise it resumes from where it is: what it did is in its conversation and progress sheet. A scheduled run cut
  by the stop stays « interrupted » (read-only, the next run comes at its time); a job does again the document it was on (a result
  is written only once complete). Each is a `recovered` event. The rule « paused at start-up » of point 2 was written before
  F-6a made an interrupted call detectable; asking only when the outside state is uncertain is what RUNTIME-009 requires.
- E-3 (2026-12-05), recipes (points 5 and 5b): `src/lutin/recipes.py`. A recipe is a JSON file of the data folder
  (`recipes/<name>.json`, `format` 1): goal, instructions, criteria, skills (named in the brief), tools (the others are
  switched off for the mission's turns; its own tools always stay), typed parameters (`string`, `integer`, `number`,
  `boolean`, `choice`; `{{name}}` in the texts and the checks), checks (`name`, `command`, `timeout`), attempts and hours.
  Each save raises `version` and keeps the replaced text in `recipes/history/`. Creating a task from a recipe starts a
  **mission** (the kind that already works alone with a sheet and budgets), which keeps the recipe's name, version, checks
  and attempts in its record; the task row gets `criteria` and `attempts`.
  - Approval: the decision is taken on the filled command, so it is taken when the task is created, not when the recipe is
    saved (a parameter can change the command). A check refused by the rules (hardline, deny) refuses the task; one the
    rules let run (allow, safe read) runs without asking; any other is shown and approved once (`approve_checks`), and the
    mission keeps `approved` with that exact text. A value placed in a check has no space and no shell character. A
    hardline check is refused when the recipe is saved already. The recipe file never holds an approval, so a recipe shared
    with another installation is approved again there. Hidden characters (E-4) refuse a recipe.
  - Running: `mission_terminer` on a mission with checks keeps the report and sets `verifier`; before any other turn the
    loop runs the checks (`recipes.run_checks`, after a restart too), in order, each decided again by `command_safety` (a
    rule added since wins; an unapproved check that a rule no longer allows is not run), with its timeout, through
    `tools.process.start_process` (the second caller, listed by `tests/test_command_call_sites.py` with the decision
    before the start). All pass: done, the report says which. One fails: the next turn's request carries its name, how it
    ended and the end of its output (40 lines, 2,000 characters at most); after the last attempt the mission is blocked
    with the same and the owner is told; the owner's answer gives the attempts again. A refused check blocks at once (the
    model cannot change a rule). Each attempt is a `check` event (attempt, of, passed, each check's exit, time and reason,
    the failed check's name and tail); the creation is a `recipe` event (values, checks, approved).
  - Sub-recipes and recipes for scheduled tasks (LEARNING-011): `steps` names recipes to run inside one, with the values of
    their parameters (a whole `{{placeholder}}` keeps its type). The task stays ONE mission: each sub-recipe's goal,
    instructions and criteria become a numbered step of the brief, its skills join the list and its checks come first, so
    every check is decided and approved at the creation like any other. The outer recipe's `tools` govern, a sub-recipe
    never widens them. A recipe cannot name itself nor close a loop (refused at save through the recipes saved so far,
    and again when a task is created, for files edited by hand); nesting is at most 3 levels, an expansion at most 20
    sub-recipes and 10 checks. A scheduled task names a recipe and its values; the checks are decided when the task is
    created (`recipes.prepare`), the commands that needed an approval are approved there and kept IN THE TASK, never in
    the recipe, and each run starts the recipe's mission with only those exact commands approved: a recipe or a rule
    changed since stops the run with the command shown. The mission is a dry run unless the person asked for an autonomous
    one at creation, so the rule that a scheduled run is read-only holds by default; a run does not start while the mission
    of the run before is unfinished.
  - Not done: retries reset to the first message, as Goose does (the next attempt keeps the mission's conversation and
    reads what failed, which is the point of 5b); a form for recipe tasks in the interface (the API creates them).
  - Scheduler triggers (LEARNING-010): a scheduled task has a trigger, `semaine` (weekly or once on a date), `cron`
    (`cron.py`: five fields, ranges, steps, lists, names; never more often than every five minutes) or `intervalle`
    (5 to 44640 minutes from the last start). What happens to the runs that fell while Lutin was off is a policy of
    each task, checked once at start-up (`reconcile_missed`): `ignorer`, the default of a new task, reports ONE
    `missed` entry (history, event, log, channel) and does not run; `une_fois` runs once and says how many it stands
    for; a task stored before the policy keeps its old catch-up. A task that waits for a free machine is late, not
    missed. Retries (`essais_max`, 0 to 5) wait 60 s doubled up to 1,800 s, the shared state is `retrying` between
    attempts, the notification comes with the last one; a task that cannot start or was stopped is not retried.
    End states are `ok`, `erreur`, `arretee`, `manquee`, `interrompue`; `en_cours` and `nouvel_essai` are open.
    Webhooks are not built: they open an inbound surface (API-005 asks for a study of it first).
- The task tree (RUNTIME-007, 2026-12-06): `src/lutin/task_tree.py` and `/api/v1/task-tree`. A node is a row of kind `task` in the table
  (or `goal`, RUNTIME-014) with its parent and dependencies as ROW ids (`task-1a2b3c4d`; a dependency may also name a `mission-...`,
  `scheduled-...` or `job-...` row: a task can wait for a mission to be completed), a budget (`attempts` 1 to 10, `hours` up to 72),
  attempts, a result and a history. No column was added: the table already had `parent`, `depends`, `criteria`, `budget`, `attempts`,
  `result` and `reason`; the writer now fills `parent`, `depends`, `owner` and `reason` for the kinds that have them and
  `listing` shows `parent`, `depends` and `criteria`. So there is no schema change and no migration step: the rows exist after M-3, and
  before it every change refuses (`tasks_not_migrated`) and writes nothing.
  - Gating: a node with dependencies not completed is `waiting_dependency` and cannot start (`dependency_not_met`); it becomes `pending`
    when they are completed (the table is read again at each change and by `refresh`, so a mission that ended frees a task); a dependency
    that failed, was cancelled or has gone makes it `blocked` with the reason naming it. A task cannot wait for itself, for a loop, for its
    parent or for what it contains. Nothing below a paused, blocked, failed or cancelled node can start.
  - A parent is completed only when its children are completed or cancelled (`children_unfinished`); cancelling a node cancels what is
    left below it. Depth 6, 50 children, 500 nodes at most.
  - Attempts and budget: `start` counts an attempt and moves the node to `running`; a budget already spent (attempts made, hours since the
    first start) fails the node and writes a `budget` event with the effect `fail`: a spent budget never completes a task. A failed attempt
    leaves the node `retrying` while attempts remain, `failed` after the last; each attempt (with its error), edit, budget and recovery
    is a task event.
  - Restart: the tree is in the table. At start-up (`serving`) a node that was running is paused with the reason and a `recovered` event
    (nothing runs again by itself); its attempts are kept. The runners (a person, a goal, a mission) take `runnable()`.
  - The routes: `GET /task-tree` (session), `GET /task-tree/{id}` (session, with the history), and `POST /task-tree`, `PATCH`,
    `POST .../state`, `POST .../fail`, `DELETE` (configurator).
- Persistent goals (RUNTIME-014, 2026-12-06): `src/lutin/goals.py` and `/api/v1/goals`. A goal is a node of the tree of kind `goal`
  (it can have sub-goals and dependencies) with 1 to 10 success criteria (required: without them nothing could prove it done), a budget
  (hours worked 1 to 72, cycles 1 to 200) and a conversation of its own; its turns are read-only unless the person made it autonomous, as
  for a mission (SECURITY-014: `goals.py` is in the guard list of `test_policy_and_unattended`). Everything it needs to go on is in the
  table (criteria, evidence, cycles, hint, journal), not in the conversation: a restart, a deleted conversation (the next cycle makes one
  and seeds its progress sheet from the goal) or a cut of the context loses nothing, and every cycle states the goal and the criteria
  again.
  - A cycle is one working turn, then one judgment. The verdict moves the goal through the transition table: `DONE` completes it,
    `CONTINUE` goes back to `pending` with what is missing (given to the next cycle), `BLOCKED` blocks it with a question, `WAIT` sleeps it
    (`waiting_dependency`, a bounded 1 to 120 minutes, then it wakes), `NEEDS_REVIEW` puts it in `waiting_approval` for the person. Each is
    a `verdict` event; the last twenty are in the goal.
  - The judge is held to rules in code, not in its prompt. Evidence is what Lutin saw: the tool results of the goal's cycles (30 kept,
    600 characters each, ids E1, E2... that never repeat). What the working model says is shown to the judge apart, labelled as not
    evidence. `DONE` is accepted only when EVERY criterion has a `met` entry citing evidence ids that exist; otherwise the goal
    continues, told which criteria lack proof, and the history says it claimed done (`claimed`). A judge that fails (engine down, timeout,
    bad JSON, an unknown verdict, no criteria) gives `NEEDS_REVIEW`, never success. The call goes through the model of the small tasks
    (the scribe's), with the engine's schema when it has one.
  - A spent budget blocks the goal and asks (effect `block`, a `budget` event); it is never `completed`, and the judge is not asked to say
    yes at the limit. The person extends it (`continue` with `add_hours` or `add_cycles`), accepts the goal themselves (`accept`, the
    way out of a review or a budget: `ACCEPTED`, an `accepted` event) or cancels. Errors in a row pause it.
  - The person comes first: a cycle starts only when its conversation has no turn running and no message waiting; a message that
    arrives during a cycle stops it, and that cycle is not counted nor judged. A message written to the goal (`message`, or the note of
    `continue`) is read by the next cycle before anything else, once. An action nobody could approve blocks the goal with the action named.
  - At start-up (`goals.start`): a goal that was running goes back to `pending` and cycles again, unless its last turn left a tool
    call without its result: then it asks (the call is never run again), as a mission does.
  - Checks (RUNTIME-015, decided by the maintainer: a goal may carry them): `checks` ([{name, command, timeout}], 5 at most, given
    when the goal is created) are decided then by the rules of a recipe's checks (`recipes.decide_checks`: a hardline or denied one
    refuses the goal, `check_refused`; one that needs an approval needs the person's, `checks_need_approval` until
    `approve_checks` is true) and stored with `approved`; a model never approves one, and they cannot be edited afterwards (create
    the goal again). When the judge says `DONE`, Lutin runs every check itself in the goal's folder (`recipes.run_checks`: a
    timeout each, the output kept to its end, through `tools/process.py`), after deciding each again. All pass: the goal is done
    (the reason names them). One fails or times out: the verdict becomes `CONTINUE` (the history says it claimed `DONE`) and the next
    cycle is given the check's name, how it ended and the end of its output; every run is a `check` event. A check refused when it
    runs (a rule added since) blocks the goal and asks. Pausing or cancelling stops the running check and nothing is decided. A goal
    without checks is judged on its evidence alone, as before.
  - Not done here: an interface page, goals started from a conversation's message, checks that read a diff.
- Heartbeats (RUNTIME-021, 2026-12-06): `src/lutin/heartbeats.py` and `/api/v1/heartbeats`. A heartbeat is a periodic check INSIDE one
  existing conversation (rows of kind `heartbeat`, state `paused` while disabled, `pending`, `running`); it is neither a scheduled task
  (a fresh run at a time), a goal (a result to reach) nor a mission (a job to finish). One per conversation, at most 10.
  - OFF by default: created disabled, nothing runs for it. Enabling (or changing the period) arms the first tick one period away
    (5 to 1440 minutes, 30 by default), so a heartbeat never runs the moment it is enabled.
  - Only when the session is idle: no turn running in the conversation, no message waiting for it, and nothing written for `idle_minutes`
    (1 to 1440, 10 by default). Otherwise it stays due and runs once, when the session is free; it never queues ahead of a message.
  - Missed ticks coalesce: Lutin off for ten periods, or a session busy for an hour, make ONE heartbeat. Its history entry says how many
    ticks it stands for (`missed`), and the next one is a full period after it, never a catch-up run.
  - The person comes first: a message that arrives during the turn stops it and the exchange is taken out of the conversation again
    (`yielded`); so is a turn longer than two minutes (`timeout`) or an engine error (`error`).
  - The answer `HEARTBEAT_OK` (the token with a few words at most) means nothing needs attention: the exchange is taken out again and
    leaves no trace but the history. Anything else stays in the conversation, is kept in the history (200 characters) and is sent to the
    owners through Telegram when that add-on is on (`attention`).
  - Unattended, so read-only whatever the conversation allows: `identity="heartbeat"`, `read_only=True` and no automatic writing or
    commands (SECURITY-014: `heartbeats.py` is in the guard list of `test_policy_and_unattended`, and its thread in `test_thread_starts`).
  - Survives a restart: the table holds everything. A tick cut by a stop goes back to `pending`, armed a full period away: being off
    never makes a heartbeat run at once nor once per missed period. A deleted conversation switches its heartbeat off.
  - Not done here: an interface page, a heartbeat that is created from a conversation's message, a checklist per tool.
- Left to the next tasks: the plan
  (L-4), the unattended « ask » that ends as `blocked` (L-8); goals, cards, dependencies and recipes come with the phases that use them
  (point 3 to 5). The dual write stops, and the files are renamed `.v1`, in the release after the one that carries M-3.

## Not chosen

- **Keeping the three systems and adding goals and a kanban beside them:** five storages, five sets of states and five recovery paths.
- **New kinds now, migration of the old ones after V2:** two systems for as long as the migration waits.

## Consequences

- Recovery, budgets, the mission centre and team mode (ADR 0028) are written once.
- The migration touches data that 1.0 users have (missions, tasks). It needs its backup and a test on a real 1.0 installation.

## Tests

- The transition table: each allowed transition passes and each other one is refused.
- A kill during a running task: it is paused at start-up, and the steps already done are not redone.
- Dependency gating, and every budget kind stops cleanly.
- A goal whose judge fails ends in NEEDS_REVIEW, never in completed.
- A claim expires and is taken again, with no double run.
- A scheduled run stays read-only.
- The migration of the missions, tasks and jobs written by 1.0, then a restore of the backup.

## Way back

The migration's backup restores the 1.0 files. One V2 release can read both the old files and the table, if the maintainer wants a softer transition.
