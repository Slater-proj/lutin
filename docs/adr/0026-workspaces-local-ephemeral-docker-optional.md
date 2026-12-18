# ADR 0026 — Workspaces: local by default, ephemeral when needed, Docker optional

Status: **accepted** by the maintainer on 2026-12-18, with the snapshot before a mission built in 2.2 (below). Decided on 2026-11-19
(C-04, with C-09 for remote workspaces).
Requirements: EXECUTION-003, EXECUTION-004, EXECUTION-006, EXECUTION-007, EXECUTION-013, EXECUTION-014, SECURITY-004, SECURITY-011.

## Context

- **1.0** has local and project workspaces (`workspaces.py`, `workspace_manager.py`), a backup before every edit and an undo per file
  (`change_review.py`). Docker is used to run engines and the Lutin image (`docker_doctor.py`), not as a sandbox for tools.
- **OpenHands (S5 §13-14)** asks for a workspace contract with local, Docker, remote and ephemeral kinds, and a hardened container.
  **Agent Zero (S6 §9D)** asks for Docker by default for the tasks that need extended rights.
- **Constraints:**
  - Docker is never assumed present; this machine has neither Docker nor WSL;
  - a container does not make a command safe, and its isolation shares the host kernel;
  - workers must not overwrite one another (S2 §7.5).

## Decision

1. **One workspace contract:** open, close, destroy, read, write, list, search, run, status, snapshot and restore. Each kind declares the operations it does not support.
2. **Kinds:**
   - **local**: today's behaviour, the default;
   - **ephemeral**: a git worktree on a new branch when the folder is a repository, otherwise a copy. It is made at the start of a task and destroyed at the end, after the result has been shown and accepted. The original is never written until the user, or the acceptance step of a task, merges the change;
   - **Docker**: optional. It is offered only when Docker is detected and the user chose it, and it is hardened: an unprivileged user, capabilities dropped, a read-only root where possible, CPU, memory and PID limits, network off by default, read-only mounts except the workspace, secrets passed one by one;
   - **remote**: only on a paired machine (ADR 0016), through the existing relay, with the rights the pairing gives. There is no new protocol.
3. **The same rules in every kind:**
   - the approval rules (ADR 0009) and their hardline list;
   - the outbound web guard (ADR 0008);
   - strict offline mode (no image pull, no network inside);
   - process ownership (a task stops only its own processes).
4. **Extended rights** (installing dependencies, running unknown code) default to an ephemeral workspace, and to Docker when it is available and chosen. The host is never changed automatically.
5. **Persistent files are never deleted with a workspace.** Destroying an ephemeral workspace removes only what Lutin created, after a check that the original is untouched.
6. **Snapshots** (« time travel ») are made before a mission or a large change. For a repository a snapshot is a commit on a Lutin branch; for any other folder it is a copy of the changed files. A snapshot can be compared and restored in part or in full. It completes Git and the backups; it does not replace them.

## Not chosen

- **Docker by default as soon as it is present:** it gives a false sense of safety, behaves differently on Windows, and breaks offline use when an image is missing.
- **No Docker in V2:** the users who have it would lose a real reduction of what an unknown program can reach.

## Consequences

- Team mode (ADR 0028) gives every worker its own ephemeral workspace.
- The Docker kind can be tested only on a Linux runner that has Docker. The compatibility matrix says so and never marks it validated without a run (MIGRATION-005).

## Tests

- An ephemeral worktree and a copy: the original is unchanged until the merge, and the merge shows a diff.
- Escape attempts: a symlink, a Windows junction, `..`, an absolute path.
- Ownership: stopping a task kills only its processes.
- Destroying a workspace leaves the persistent files.
- Snapshot and restore of a folder that is not a repository.
- Docker, on a Linux runner only: no network by default, no write outside the mount, limits applied.
- Strict offline mode: no pull and no network.

## Implementation

- **Ephemeral (V2 X-1, 2026-12-05).** `ephemeral.py` and `/api/v1/ephemeral-workspaces`: worktree or copy, diff with conflicts, merge file by file, destroy what Lutin made. The repository's hooks and fsmonitor program do not run in Lutin's git calls. Snapshots (point 6) and the Docker kind come later.
- **Followed jobs (V2 X-3, 2026-12-05).** `followed_jobs.py`: `executer` with `suivre` runs a decided and approved command in the background; `commande_suivie` reads its state and output or cancels it, from its own conversation only; cancelling kills its own process tree; a timeout, an output limit and the stop of Lutin end it.
  Surviving a restart (2026-12-06): the state file also holds the log path and `token`, the start time the system gave the process
  (`tools.process.start_token`: the creation time on Windows, the start tick in /proc on Linux; none elsewhere, so nothing is adopted there).
  `followed_jobs.recover()` runs at start-up: a job whose process is gone, or is not verifiably the job's (another start time behind the
  same id, no token in an older record), is marked `lost` with its log kept readable and its process left alone; a job whose process
  still runs with the same start time is re-attached (status, tail, cancel, timeout and log cap). It is no longer Lutin's child, so its
  exit code is unknown (it ends as `lost` with `adopted` true) and its memory and process-count limits are not watched any more. The start
  time is read again before every kill (SECURITY-011). A clean stop of Lutin still stops the jobs, and on Windows the job object ends the
  tree when Lutin dies: only a crash or a kill that leaves the process behind (POSIX) gives something to re-attach.
- **Docker (V2 X-2, 2026-12-05).** `docker_workspace.py` and `/api/v1/docker-workspaces`: optional and off until a person opens a Docker workspace on a project folder or an ephemeral workspace. `detect` says whether the docker program is found and its daemon answers (cached 30 s), and why not (no program, daemon stopped, no right, no answer). The container, one per workspace, made at its first command, carries the labels `lutin.owner=lutin` and `lutin.workspace=<id>` (listing, cleanup and removal only go through them) and starts with `--network none` (the setting `docker_reseau` can allow the network, never in strict offline mode), every capability dropped, `no-new-privileges`, limits of processes (256), memory (2 GB) and CPUs (2), a read-only root with a tmpfs `/tmp`, a user that is not root, and one mount: the workspace folder at `/work` (a folder that holds or is inside Lutin's data, or holds the home folder, is refused; never the Docker socket). The image is the setting `docker_image`; Lutin never pulls one, a missing image is an error that says so. `executer` takes the same decision and the same approval as on the host, and only then `launch` runs the command with `docker exec` through `start_process` (same timeout, bounded output and stop); a stop or a timeout kills the exec and, with a token carried in the exec's environment, the processes it started in the container. Docker not usable means a refusal, never the host. Destroying the workspace (or its ephemeral copy), and the stop of Lutin, remove its containers. Not done: a followed job in a container (refused), PowerShell inside, secrets passed one by one, seccomp or AppArmor profiles of Lutin's own, an image check by hash, a page; Docker is a reduction of what a program can reach, not a security boundary. Tested with a fake docker everywhere and with a real one only on the Linux CI (`LUTIN_TEST_DOCKER=1`).
- **git on a repository the person did not write (review of 2.0).** A downloaded repository brings its own `.git/config` and `.gitattributes`. Lutin's git calls no longer pass `safe.directory=*`: git keeps its check of who owns the repository, and a folder it refuses (`dubious ownership`, often a NAS) is copied instead of made a worktree, and the person is told (`note` of the workspace). The environment of git is `child_env.minimal` (with `GIT_TERMINAL_PROMPT=0` and `LC_ALL=C`), not Lutin's whole environment. Hooks (`core.hooksPath`) and the fsmonitor program stay off, and every filter driver git knows (`filter.<name>.clean|smudge|process`) is turned off with `-c` for the call (`required=false`, so that a required driver does not fail the checkout; the files the person has uncommitted are copied from the original anyway). **Limit:** the other programs a configuration can name (`core.sshCommand`, `credential.helper`, `diff.external`, `core.pager`, `gpg.program`) are not turned off, because the commands Lutin runs (`rev-parse`, `worktree add|remove|prune`, `branch -D`) reach none of them; a new git command must be checked against that list. A filter name that cannot be passed safely in a `-c` argument (a space or an equals sign) makes the call fail, never run. Tests: `test_ephemeral` (a hostile smudge and process filter never run, the command line and environment, the ownership refusal, mocked). **The change review (`core.git`) goes through the same helper (`git_safe.run`, shared with the ephemeral workspaces).** It no longer passes `safe.directory=*` either: when git refuses a folder for ownership the Git screen says that Lutin does not override the check and gives the one command that trusts the folder, in the person's own git configuration. Its diffs pass `--no-ext-diff --no-textconv`. Hooks are off for its commit (a pre-commit hook of the repository no longer runs), and commit signing is still honoured, so a `gpg.program` named by the repository's configuration is the remaining limit there. Tests: `test_git_safe`.
- **Snapshots (V2 EXECUTION-007, 2026-12-05), point 6.** `snapshots.py` and `/api/v1/snapshots`: a snapshot of a project folder or of an ephemeral work folder, git repository or not, is a copy of its files in the data folder (one copy per content, SHA-256 as the ephemeral fingerprints; the folders an ephemeral copy leaves out, links, junctions and special files neither kept nor touched), at most 20,000 files and 1 GB, 20 per folder and 5 GB in all (the oldest go first); Lutin's data folder is never one. It can be compared with the folder and restored in full or in part: changed and deleted files come back byte for byte, files added since are removed; what a restore replaces or removes goes to Lutin's trash first (SECURITY-004), and a path that leaves the folder, or meets a link or a junction put there since, is refused, never followed. Merging an ephemeral workspace takes a partial snapshot of the files it is about to write (a merge whose snapshot cannot be taken is not done). The turn backups of ADR 0030 stay the per-turn undo. Not done: a snapshot as a commit on a Lutin branch for a repository (a copy is taken for every folder), a page of its own.
- **The snapshot before a mission (2.2, decided by the maintainer on 2026-12-18).** An autonomous mission keeps its folder before its first turn (`mission._snapshot_before`, reason `mission`). It is taken on the missions' thread, not in the request that creates the mission: a big folder does not hold that request, and no turn writes before the copy is done. A dry run takes none (it writes nothing), nor does a team's worker (its ephemeral copy protects the original). A folder that cannot be kept (past the limits, gone, Lutin's data) does not stop the mission, as the maintainer chose: its journal and its card say why, and the backups of each turn stay the way back. Missions shows the snapshot and puts the folder back after a confirmation (what the mission wrote goes to the trash). Tests: `test_mission` (taken before the turn, once, restored; none for a dry run or a worker; a folder too big), `test_api_v1_missions`, browser test 5q. Later, as the maintainer chose: the commit on a Lutin branch, and a followed command in a Docker workspace.

## Way back

Local stays the default; the other kinds are off. A worktree is a branch that can be deleted, and a copy is a folder that can be deleted.
