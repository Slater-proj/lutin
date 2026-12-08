"""A fake `docker` for the tests of the Docker workspace (V2 X-2): no daemon, no container, nothing leaves the machine.

Started as `python fake_docker.py <state folder> <the docker arguments>` (the test writes a small wrapper that holds the
first two). It keeps its world in `<state folder>/world.json` and records every call (arguments, names of the environment
variables it received) in `<state folder>/calls.jsonl`. `<state folder>/behavior.json` says how it answers:

- `info`: "ok" (default), "daemon_down", "denied" or "hang";
- `images`: the images `image inspect` knows (default `["workspace-test:1"]`);
- `run`: "ok" (default) or "fail";
- `containers`: containers that exist before the test starts, `{id: {"name": ..., "labels": {...}}}` (and, for the
  diagnostics' report, `state` and `size`).

Commands: `info`, `image inspect IMAGE`, `run -d ...` (prints the container id), `container inspect --format F ID`,
`ps -a [--filter label=K[=V]]... -q`, `rm -f ID...`, `exec ... ID command...`. An exec prints `ran: <command>`, exits 7
when the command holds FAKE_FAIL7, and hangs when it holds FAKE_HANG (it writes `exec.beat` every fifth of a second, so
a test sees when it stops: it was killed). The kill script Lutin sends (it reads /proc) is only recorded.
"""

import json
import os
import sys
import time
from pathlib import Path

state = Path(sys.argv[1])
args = sys.argv[2:]
behavior = {}
if (state / "behavior.json").is_file():
    behavior = json.loads((state / "behavior.json").read_text(encoding="utf-8"))
world_path = state / "world.json"
world = json.loads(world_path.read_text(encoding="utf-8")) if world_path.is_file() else None
if world is None:
    world = {"containers": behavior.get("containers", {}), "counter": 0}


def save():
    world_path.write_text(json.dumps(world), encoding="utf-8")


with open(state / "calls.jsonl", "a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": args, "env": sorted(os.environ)}) + "\n")


def labels_filter(arguments):
    """The `--filter label=...` values of a command."""
    return [
        arguments[i + 1][len("label=") :]
        for i, a in enumerate(arguments[:-1])
        if a == "--filter" and arguments[i + 1].startswith("label=")
    ]


def matches(container, wanted):
    for item in wanted:
        key, _, value = item.partition("=")
        if key not in container["labels"] or (value and container["labels"][key] != value):
            return False
    return True


command = args[0] if args else ""
if command == "info":
    mode = behavior.get("info", "ok")
    if mode == "daemon_down":
        print(
            "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?",
            file=sys.stderr,
        )
        sys.exit(1)
    if mode == "denied":
        print("permission denied while trying to connect to the Docker daemon socket", file=sys.stderr)
        sys.exit(1)
    if mode == "hang":
        time.sleep(60)
    print("27.0.0")
elif args[:2] == ["image", "inspect"]:
    if args[-1] not in behavior.get("images", ["workspace-test:1"]):
        print("Error: No such image: " + args[-1], file=sys.stderr)
        sys.exit(1)
    print("sha256:abc")
elif command == "run":
    if behavior.get("run", "ok") == "fail":
        print("docker: Error response from daemon: cannot start", file=sys.stderr)
        sys.exit(125)
    labels = {}
    for i, a in enumerate(args[:-1]):
        if a == "--label":
            key, _, value = args[i + 1].partition("=")
            labels[key] = value
    world["counter"] += 1
    ident = "%012x" % (0xABC000000000 + world["counter"])
    name = args[args.index("--name") + 1] if "--name" in args else ident
    if any(c["name"] == name for c in world["containers"].values()):
        print("docker: Error response from daemon: Conflict. The container name is already in use.", file=sys.stderr)
        sys.exit(125)
    world["containers"][ident] = {"name": name, "labels": labels, "args": args}
    save()
    print(ident)
elif args[:2] == ["container", "inspect"]:
    print("true" if args[-1] in world["containers"] else "")
    sys.exit(0 if args[-1] in world["containers"] else 1)
elif command == "ps":
    wanted = labels_filter(args)
    for ident, container in world["containers"].items():
        if matches(container, wanted):
            if "--format" in args:  # the report of the diagnostics: id|workspace label|state|size
                print(
                    "|".join(
                        [
                            ident,
                            container["labels"].get("lutin.workspace", ""),
                            container.get("state", "running"),
                            container.get("size", "0B (virtual 100MB)"),
                        ]
                    )
                )
            else:
                print(ident)
elif command == "rm":
    for ident in args[2:]:
        world["containers"].pop(ident, None)
    save()
elif command == "exec":
    rest = args[1:]
    i = 0
    while rest[i].startswith("-"):
        i += 2 if rest[i] in ("--workdir", "--env", "--user", "-w", "-e", "-u") else 1
    ident, text = rest[i], " ".join(rest[i + 1 :])
    if ident not in world["containers"]:
        print("Error response from daemon: No such container: " + ident, file=sys.stderr)
        sys.exit(1)
    if "/proc/" in text and "DW_EXEC_TOKEN" in text:
        sys.exit(0)  # the kill script: only recorded
    if "FAKE_HANG" in text:
        while True:
            # written aside then moved in one step: a test reading it never sees an emptied file (it failed under load)
            aside = state / "exec.beat.tmp"
            aside.write_bytes(str(time.time()).encode("utf-8"))
            try:
                os.replace(aside, state / "exec.beat")
            except PermissionError:
                pass  # Windows: the test is reading it at this instant; the next beat comes in a fifth of a second
            time.sleep(0.2)
    print("ran: " + text)
    sys.exit(7 if "FAKE_FAIL7" in text else 0)
else:
    print("fake docker: unknown command " + command, file=sys.stderr)
    sys.exit(2)
