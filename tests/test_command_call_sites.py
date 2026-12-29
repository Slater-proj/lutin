"""Every place that can start a process is known (ADR 0033, V2 F-4).

A command written by the model goes through `command_safety.decide` before `tools.process.start_process` runs it; a
program the person configured (an MCP server) goes through `command_safety.configured`. Every other process Lutin
starts is a fixed program it chose itself (an engine, a system tool, the browser, the tray), with arguments that do
not come from the model. This test reads the source (no import, no process started) and lists every reference to a
process-starting function, by file and function, with how many there are. A new reference, or one more in a listed
function, fails until it is listed here with the reason it does not need the decision, or goes through it."""

import ast
import unittest
from pathlib import Path

import context  # noqa: F401

SRC = Path(__file__).resolve().parent.parent / "src" / "lutin"

# Module attributes that start a process (or open a program: webbrowser calls os.startfile on Windows).
STARTERS = {
    "subprocess": {"Popen", "run", "call", "check_call", "check_output", "getoutput", "getstatusoutput"},
    "os": {
        "system", "popen", "startfile", "posix_spawn", "posix_spawnp",
        "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
        "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
    },
    "asyncio": {"create_subprocess_exec", "create_subprocess_shell"},
    "pty": {"spawn"},
    "webbrowser": {"open", "open_new", "open_new_tab"},
    "_winapi": {"CreateProcess"},
}  # fmt: skip
# Methods of an asyncio event loop, whatever the object is called.
LOOP_METHODS = {"subprocess_exec", "subprocess_shell"}

# (file, function) -> (references, reason). « decided »: the command went through command_safety first.
LISTED = {
    # The command tool: the only path from the model's text to a process.
    ("tools/process.py", "kill_tree"): (1, "taskkill on the pid of a process Lutin started"),
    ("tools/process.py", "start_process"): (
        1,
        "decided: called only by tools/commands.run_tool and recipes.run_check (a recipe's check), see below",
    ),
    ("followed_jobs.py", "start"): (
        1,
        "decided: called only by tools/commands.run_tool (its launch) once the command is decided and approved, see below",
    ),
    # Configured by the person.
    ("mcp.py", "Connection.ouvrir"): (1, "decided: command_safety.configured, see below"),
    # Fixed programs chosen by Lutin.
    ("addons_comfyui/folder.py", "_from_process"): (2, "PowerShell / ps to find a running ComfyUI"),
    ("addons_comfyui/process.py", "ensure_comfyui"): (1, "ComfyUI's own Python on its main.py"),
    ("console/app.py", "Console.__init__"): (1, "default argument: the browser, on the address of Lutin (/page)"),
    ("console/app.py", "start"): (1, "the same browser, given to the console when the machine has a screen"),
    ("console/host.py", "Host._run"): (1, "Lutin itself, behind its console"),
    ("cli/serve.py", "start_child"): (1, "Lutin itself, restarted by its supervisor"),
    ("cli/update.py", "detailed_update"): (
        3,
        "pip on the hashed list of Lutin's wheel, pip on Lutin's own package, then lutin --version",
    ),
    ("colibri.py", "start"): (1, "default argument: the engine's server program"),
    ("colibri.py", "catalogue"): (1, "default argument: the engine's list command"),
    ("colibri.py", "prepare"): (1, "default argument: the engine's install command"),
    ("colibri.py", "stop"): (1, "default argument: the engine's stop command"),
    ("git_safe.py", "filter_drivers"): (
        1,
        "git config --name-only --get-regexp with fixed arguments: reads the names of the filter drivers so that "
        "run can turn them off; runs nothing of the repository",
    ),
    ("git_safe.py", "run"): (
        1,
        "git with the fixed arguments of its callers (the ephemeral workspaces: worktree add/remove, branch -D of its own "
        "lutin/ephemeral-* branch, rev-parse; the change review: status, diff, add, commit of the files the person chose) "
        "on a project the person chose; ownership check kept, minimal environment, no hook, fsmonitor program or filter "
        "driver of the repository",
    ),
    ("optional_engines.py", "start"): (
        1,
        "`basalt serve` from the folder the person gave, with a settings file Lutin writes, through command_safety.configured",
    ),
    ("docker_doctor.py", "check_host"): (1, "default argument: docker info"),
    ("docker_workspace.py", "_docker"): (
        1,
        "the docker program with Lutin's fixed arguments (info, image inspect, run/ps/rm of its own labelled "
        "containers, the kill script of an exec); the person's commands reach it only as `docker exec` arguments "
        "built by exec_plan, started by tools/commands.run_tool.launch through start_process after the decision",
    ),
    ("docker_engines.py", "_Zstd.__init__"): (1, "zstd -dc on an image archive"),
    ("docker_engines.py", "start_ollama"): (1, "default argument: docker compose for Ollama"),
    ("engine_replace.py", "free_process"): (1, "PowerShell stopping the programs run from an engine folder"),
    ("engine_trial.py", "linux_diagnostic"): (1, "ldd on an engine binary"),
    ("exllamav3.py", "version_lib"): (1, "default argument: the engine's Python, version query"),
    ("exllamav3.py", "install"): (2, "default arguments: pip in the engine's venv"),
    ("exllamav3.py", "start"): (1, "default argument: the engine's server"),
    ("exllamav3.py", "download_model"): (1, "default argument: the engine's download helper"),
    ("external_programs.py", "version"): (1, "default argument: --version of a known program"),
    ("external_programs.py", "state"): (1, "default argument: --version of known programs"),
    ("external_programs.py", "create_venv"): (1, "default argument: python -m venv / uv"),
    ("hardware.py", "launch"): (1, "the hardware probes (PowerShell, nvidia-smi, setx), fixed by their callers"),
    ("health.py", "video_memory"): (1, "nvidia-smi"),
    ("llamacpp_engine/command_line.py", "server_help"): (1, "the engine binary with --help"),
    ("llamacpp_engine/llamacpp.py", "LlamaCppEngine._launch"): (1, "llama-server with options Lutin built"),
    ("lmstudio.py", "prepare_dependencies"): (1, "default argument: the LM Studio CLI"),
    ("lmstudio.py", "install"): (1, "default argument: the LM Studio installer"),
    ("lmstudio.py", "_lms"): (1, "default argument: the LM Studio CLI"),
    ("lmstudio.py", "start"): (1, "default argument: the LM Studio CLI"),
    ("lmstudio.py", "stop"): (1, "default argument: the LM Studio CLI"),
    ("lmstudio.py", "update"): (1, "default argument: the LM Studio CLI"),
    ("lmstudio.py", "download"): (1, "default argument: the LM Studio CLI"),
    ("lmstudio.py", "models"): (1, "default argument: the LM Studio CLI"),
    ("loaded_resources.py", "list_process"): (3, "tasklist / ps"),
    ("loaded_resources.py", "gpu_per_process"): (1, "default argument: nvidia-smi"),
    ("loaded_resources.py", "vram_windows_process"): (1, "default argument: typeperf"),
    ("loaded_resources.py", "_list_process"): (
        1,
        "asks whether the real runner is used; the launch is the one of list_process",
    ),
    ("loaded_resources.py", "snapshot_process"): (
        2,
        "default argument: PowerShell / ps, and whether it is the real runner",
    ),
    ("loaded_resources.py", "stop_process"): (1, "default argument: taskkill / kill on a listed pid"),
    ("no_console.py", "enable"): (2, "wraps Popen.__init__ once to hide console windows; starts nothing"),
    ("no_console.py", "start_trace"): (3, "test helper: records who starts a process; starts nothing"),
    ("no_console.py", "stop_trace"): (1, "test helper: puts Popen.__init__ back"),
    ("ollama_client.py", "start_server"): (1, "default argument: ollama serve"),
    ("ollama_client.py", "uninstall_windows"): (1, "default argument: Ollama's uninstaller"),
    ("ollama_client.py", "install_windows"): (2, "default argument and a guard: Ollama's signed installer"),
    ("ollama_process.py", "start_ollama"): (1, "ollama serve"),
    ("ollama_process.py", "stop_ollama"): (2, "taskkill / pkill on ollama"),
    ("page_player.py", "play"): (
        1,
        "the installed browser, headless, on a page of the project given as a file: URI once it runs; the model gives no "
        "option, and the page reaches nobody but the public libraries",
    ),
    ("page_preview.py", "_launch"): (
        1,
        "the installed browser, headless; the model picks the page, after approval, and address() makes it an "
        "http(s) or file: URI, so no browser option can be passed",
    ),
    ("sealed_store.py", "_ask"): (
        1,
        "default argument: the system's keyring programs (security on macOS, secret-tool on Linux) with fixed arguments",
    ),
    ("power.py", "_ping"): (1, "default argument: ping (Linux; Windows calls the IP Helper API)"),
    ("power.py", "neighbor"): (1, "default argument: ip neigh (Linux; Windows calls the IP Helper API)"),
    ("power.py", "network_adapters"): (1, "default argument: ip / getmac"),
    ("power.py", "linux_wake"): (1, "default argument: ethtool"),
    ("power.py", "schedule_shutdown"): (1, "default argument: shutdown, asked by a paired machine with its right"),
    ("power.py", "startup_state"): (1, "default argument: schtasks / systemctl"),
    ("power.py", "install_startup"): (1, "default argument: schtasks / systemctl"),
    ("power.py", "remove_startup"): (1, "default argument: schtasks / systemctl"),
    ("produced_files.py", "_launch"): (3, "the system's default application on a document or a medium"),
    ("serving.py", "main"): (1, "the browser on Lutin's own address"),
    ("setup_wizard.py", ""): (1, "subprocess.run kept as the launcher of the setup checks"),
    ("tools/syntax_check.py", "check_js"): (1, "node --check on a temporary file"),
    ("tray.py", "Server.lancer"): (1, "Lutin's server, started by the tray"),
    ("tray.py", "open_interface"): (1, "the browser on Lutin's own address"),
    ("tray.py", "command"): (1, "the browser on Lutin's own address"),
    ("tray.py", "pin_code"): (1, "lutin pin"),
    ("tray.py", "prepare"): (1, "lutin's first-run configuration"),
    ("tray.py", "relaunch_icon_after_quit"): (1, "a new tray icon after an update"),
}


def _qualname(stack):
    return ".".join(stack)


def found_in(source):
    """function -> number of references to a process-starting function in one module's source.

    Seen: `subprocess.run`, an alias (`import subprocess as sp`), a module reached through another (`_m.subprocess`),
    `__import__("subprocess").run`, `getattr(subprocess, name)` unless the name is a constant that starts nothing,
    `from subprocess import Popen` and `from subprocess import *`, an event loop's `subprocess_exec`."""
    tree = ast.parse(source)
    aliases = {
        alias.asname or alias.name: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name in STARTERS
    }
    found = {}

    def module_of(value):
        if isinstance(value, ast.Name):
            return aliases.get(value.id) or (value.id if value.id in STARTERS else None)
        if isinstance(value, ast.Attribute) and value.attr in STARTERS:
            return value.attr
        if (
            isinstance(value, ast.Call)
            and getattr(value.func, "id", getattr(value.func, "attr", "")) in ("__import__", "import_module")
            and value.args
            and isinstance(value.args[0], ast.Constant)
            and value.args[0].value in STARTERS
        ):
            return value.args[0].value
        return None

    def add(stack):
        key = _qualname(stack)
        found[key] = found.get(key, 0) + 1

    def visit(node, stack):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stack = [*stack, node.name]
        if isinstance(node, ast.ImportFrom) and node.module in STARTERS:
            for alias in node.names:
                if alias.name == "*" or alias.name in STARTERS[node.module]:
                    add([*stack, "import " + alias.name])
        elif isinstance(node, ast.Attribute):
            module = module_of(node.value)
            if (module and node.attr in STARTERS[module]) or node.attr in LOOP_METHODS:
                add(stack)
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr" and len(node.args) >= 2:
            module, name = module_of(node.args[0]), node.args[1]
            harmless = isinstance(name, ast.Constant) and name.value not in STARTERS.get(module, ())
            if module and not harmless:
                add(stack)
        for child in ast.iter_child_nodes(node):
            visit(child, stack)

    visit(tree, [])
    return found


def references():
    """(file, function) -> number of references to a process-starting function, for every module of the package."""
    found = {}
    for path in sorted(SRC.rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        for function, count in found_in(path.read_text(encoding="utf-8")).items():
            found[(relative, function)] = count
    return found


def _call_lines(path, name):
    """function (qualified name) -> the lines where it calls something named `name`, or names it (an alias)."""
    tree = ast.parse((SRC / path).read_text(encoding="utf-8"))
    lines = {}

    def visit(node, stack):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stack = [*stack, node.name]
        named = (isinstance(node, ast.Attribute) and node.attr == name) or (
            isinstance(node, ast.Name) and node.id == name
        )
        if named:
            lines.setdefault(_qualname(stack), []).append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, stack)

    visit(tree, [])
    return lines


def _calls(path, name):
    """The functions of `path` (qualified names) that use something named `name`."""
    return set(_call_lines(path, name))


class CallSites(unittest.TestCase):
    def test_every_process_start_is_listed(self):
        found = references()
        listed = {key: count for key, (count, _reason) in LISTED.items()}
        new = {key: count for key, count in found.items() if listed.get(key) != count}
        gone = {key: count for key, count in listed.items() if key not in found}
        self.assertEqual(
            new,
            {},
            "a process is started from a place this test does not know: send the command through "
            "command_safety, or list the place in LISTED with the reason it is a fixed program",
        )
        self.assertEqual(gone, {}, "a listed place no longer starts a process: remove it from LISTED")

    def test_the_command_tool_starts_a_process_only_after_the_decision(self):
        users = {
            (path.relative_to(SRC).as_posix(), user)
            for path in SRC.rglob("*.py")
            for user in _calls(path.relative_to(SRC).as_posix(), "start_process")
        }
        # the definition (tools/process.py, module level is its name) and the re-exports are not calls
        users -= {("tools/process.py", ""), ("tools/process.py", "start_process")}
        # run_tool starts through its own `launch` (a command it waits for, or a followed job, V2 X-3)
        # the Blender add-on starts the program the person configured, with arguments Lutin builds (ADR 0045): it goes
        # through `command_safety.configured`, the decision for such a program (as an MCP server's command)
        self.assertEqual(
            users,
            {
                ("tools/commands.py", "run_tool.launch"),
                ("recipes.py", "run_check"),
                ("addons_blender.py", "_run"),
                # the coding programs the person installed, with arguments Lutin builds (D-5), decided the same way
                ("external_agents.py", "run"),
                ("external_agents.py", "version"),
                # the converter of Basalt, from the folder the person gave, on a file they chose (E.7)
                ("optional_engines.py", "_convert"),
            },
        )
        for file, function in sorted(users):
            gate = (
                "configured" if file in ("addons_blender.py", "external_agents.py", "optional_engines.py") else "decide"
            )
            decided = _call_lines(file, gate)[function.split(".")[0]]
            started = _call_lines(file, "start_process")[function]
            self.assertLess(max(decided), min(started), f"{file}: the decision comes before any process starts")
        # a followed job is started from that same place only, after the same decision
        starters = {
            path.relative_to(SRC).as_posix()
            for path in SRC.rglob("*.py")
            if "followed_jobs.start(" in path.read_text(encoding="utf-8")
        }
        self.assertEqual(starters, {"tools/commands.py"})
        source = (SRC / "tools" / "commands.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("followed_jobs.start("), 1)
        decided = _call_lines("tools/commands.py", "decide")["run_tool"]
        self.assertLess(max(decided), min(_call_lines("tools/commands.py", "start")["run_tool.launch"]))
        # launch is used by run_tool and by _run_decided, which only run_tool calls
        self.assertEqual(set(_call_lines("tools/commands.py", "launch")), {"run_tool", "_run_decided"})
        self.assertEqual(set(_call_lines("tools/commands.py", "_run_decided")), {"run_tool"})

    def test_an_mcp_server_starts_only_after_the_check(self):
        checked = _call_lines("mcp.py", "configured")["Connection.ouvrir"]
        started = _call_lines("mcp.py", "Popen")["Connection.ouvrir"]
        self.assertLess(max(checked), min(started))


class Finder(unittest.TestCase):
    """The reader itself: the forms a new process start could take are all seen (found by the review of F-4)."""

    def test_every_form_is_seen(self):
        for source in (
            "import subprocess\nsubprocess.run(a)",
            "import subprocess as sp\nsp.Popen(a)",
            "from subprocess import Popen\nPopen(a)",
            "from subprocess import *\nPopen(a)",
            "from os import system",
            "_m.subprocess.run(a)",
            "x = __import__('subprocess').run",
            "getattr(__import__('subprocess'), 'run')(a)",
            "import os\ngetattr(os, name)(a)",
            "import os\nos.posix_spawn(a, b, c)",
            "import os\nos.spawnlp(0, a)",
            "import pty\npty.spawn(a)",
            "import webbrowser\nwebbrowser.open(u)",
            "loop.subprocess_exec(f, a)",
            "import asyncio\nasyncio.create_subprocess_shell(a)",
        ):
            self.assertTrue(found_in(source), source)

    def test_what_starts_nothing_is_not_counted(self):
        for source in (
            "import subprocess\nsubprocess.PIPE",
            "import os\nos.path.join(a)",
            "import os\ngetattr(os, 'sep')",
            "from subprocess import PIPE, DEVNULL",
        ):
            self.assertEqual(found_in(source), {}, source)


if __name__ == "__main__":
    unittest.main()
