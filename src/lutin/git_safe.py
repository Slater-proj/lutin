"""git run for Lutin on a repository it did not write (review of 2.0, ADR 0026).

A repository brings its own `.git/config` and `.gitattributes`, and git runs programs they name. Every git call of Lutin
(the ephemeral workspaces, the change review) goes through `run`, which:

- keeps git's own check of who owns the repository (no `safe.directory=*`): a folder git refuses (`dubious ownership`,
  often a folder of a NAS) is reported with `refused_for_ownership`, and the person decides to trust it, in their own git
  configuration;
- passes a minimal environment (`child_env.minimal`, plus `GIT_TERMINAL_PROMPT=0` and `LC_ALL=C` so that git's refusals
  are in words the callers recognise), never Lutin's whole environment;
- turns off, for the call only, the hooks (`core.hooksPath` points to an empty folder), the fsmonitor program and every
  filter driver git knows (`filter.<name>.clean|smudge|process`, `required` false).

What is NOT neutralised: the other programs a configuration can name (`core.sshCommand`, `credential.helper`,
`core.pager`, `gpg.program` when `commit.gpgsign` is on, `diff.external` and `diff.<name>.textconv`) and what an
`include.path` adds. A caller that runs `diff` passes `--no-ext-diff --no-textconv`; a caller that signs commits runs the
signing program the configuration names. A new git command must be checked against that list first.
"""

import shutil
import subprocess
from pathlib import Path

from . import child_env

TIMEOUT = 120


def environment():
    return child_env.minimal({"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})


def refused_for_ownership(text):
    """True when git's answer says it refused the folder because another user owns it."""
    return "dubious ownership" in text


def filter_drivers(exe, cwd, env):
    """The names of the filter drivers git knows here (repository, user and system configuration): a driver is a command
    that git runs when it writes or compares a file the `.gitattributes` of the repository names. None when a name cannot
    be turned off safely (it would not survive a `-c name=value` argument)."""
    run = subprocess.run(
        [exe, "config", "--name-only", "--get-regexp", "^filter" + chr(92) + "."],
        cwd=str(cwd),
        capture_output=True,
        timeout=TIMEOUT,
        stdin=subprocess.DEVNULL,
        env=env,
    )
    names = set()
    for line in run.stdout.decode("utf-8", "replace").splitlines():
        prefix = line.strip().rsplit(".", 1)[0]
        if not prefix.startswith("filter."):
            continue
        if any(c in prefix for c in "= " + chr(9)):
            return None
        names.add(prefix)
    return sorted(names)


def run(args, cwd, no_hooks, timeout=TIMEOUT, options=()):
    """git with `args` in `cwd`: a CompletedProcess (bytes). `no_hooks` is a folder Lutin owns, kept empty, used as the hooks
    folder; `options` are more `-c name=value` settings. 127 when git is not installed, 126 when a filter driver of the
    configuration has a name that cannot be turned off. `args` are fixed arguments: no shell, no user text as option."""
    exe = shutil.which("git")
    if not exe:
        return subprocess.CompletedProcess(["git", *args], 127, b"", b"git is not installed")
    Path(no_hooks).mkdir(parents=True, exist_ok=True)
    env = environment()
    drivers = filter_drivers(exe, cwd, env)
    if drivers is None:
        return subprocess.CompletedProcess(
            ["git", *args], 126, b"", b"unsafe filter driver name in the git configuration"
        )
    off = []
    for driver in drivers:
        for setting in ("clean", "smudge", "process"):
            off += ["-c", f"{driver}.{setting}="]
        off += ["-c", f"{driver}.required=false"]
    settings = ["core.fsmonitor=false", f"core.hooksPath={no_hooks}", *options]
    command = [exe]
    for setting in settings:
        command += ["-c", setting]
    return subprocess.run(
        [*command, *off, *args],
        cwd=str(cwd),
        capture_output=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        env=env,
    )
