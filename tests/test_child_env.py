"""Children get a minimal environment (V2 F-7, SECURITY-006, SECURITY-011, ADR 0033).

A command the model runs, an MCP server the person configured and the syntax check of a page each start a program.
That program must not find Lutin's own variables (`LUTIN_*`), nor a token or key Lutin happens to hold in its
environment: only what a program needs to run (PATH, the home and temporary folders, the system folders on Windows,
the language) and, for an MCP server, the values the person gave it. The children are started for real: each one
writes the environment it received to a file the test reads.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-child-env-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "project"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_CONFIG": str(_TEMP / "config.json"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ[key] = value
for folder in ("project", "donnees", "memoire"):
    (_TEMP / folder).mkdir(exist_ok=True)

from lutin import child_env, mcp, tools  # noqa: E402
from lutin import core as A  # noqa: E402

SRC = Path(__file__).resolve().parent.parent / "src" / "lutin"

# What Lutin may hold in its own environment and must never hand to a child.
PLANTED = {
    "LUTIN_PLANTED_TOKEN": "lutin-session-token-value",
    "GITHUB_TOKEN": "ghp_planted0000000000000000000000000000",
    "OPENAI_API_KEY": "sk-planted",
    "HF_TOKEN": "hf_planted",
    "AWS_SECRET_ACCESS_KEY": "planted",
    "MY_SERVICE_PASSWORD": "planted",
    "PYTHONPATH": str(_TEMP / "lutin-own-python-path"),
}

DUMP_SCRIPT = textwrap.dedent(
    """
    import json, os, sys
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(dict(os.environ), f)
    """
)

# An MCP server on stdio that writes the environment it received, then answers the handshake and an empty tool list.
MCP_SCRIPT = textwrap.dedent(
    """
    import json, os, sys
    with open(os.environ["DUMP_TO"], "w", encoding="utf-8") as f:
        json.dump(dict(os.environ), f)
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        if message.get("method") == "initialize":
            result = {"protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "env-dump", "version": "1"}}
        elif message.get("method") == "tools/list":
            result = {"tools": []}
        else:
            result = {}
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}) + "\\n")
        sys.stdout.flush()
    """
)


def upper(env):
    return {k.upper(): v for k, v in env.items()} if os.name == "nt" else dict(env)


class Planted(unittest.TestCase):
    """Put the planted secrets in Lutin's environment for each test, and take them away after.

    A failure names the variable, never the environment: the real one can hold the machine's own tokens."""

    longMessage = False

    def setUp(self):
        patcher = mock.patch.dict(os.environ, PLANTED)
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_minimal(self, received, given=(), shell_adds_to_path=False):
        """`shell_adds_to_path`: PowerShell on Linux puts its own folder before the path it was given."""
        received = upper(received)
        for name in PLANTED:
            self.assertFalse(name in received, f"{name} reached the child")
        leaked = sorted(k for k in received if k.startswith("LUTIN_") and k not in given)
        self.assertEqual(leaked, [], "no Lutin variable reaches a child unless it was given")
        given_path = upper(os.environ)["PATH"]
        if shell_adds_to_path:
            self.assertTrue(
                str(received.get("PATH", "")).endswith(given_path), "the child finds the same programs, and the shell's"
            )
        else:
            self.assertTrue(received.get("PATH") == given_path, "the child finds the same programs")
        if os.name == "nt":
            for name in ("SYSTEMROOT", "USERPROFILE", "TEMP", "TMP", "COMSPEC"):
                if name in upper(os.environ):
                    self.assertTrue(received.get(name) == upper(os.environ)[name], name)
            # PowerShell adds its own extension (.CPL) to PATHEXT: present, not equal
            self.assertTrue("PATHEXT" in received, "PATHEXT")
        else:
            self.assertTrue(received.get("HOME") == os.environ.get("HOME"), "HOME")
            for name in ("LANG", "LC_ALL", "TMPDIR"):
                if name in os.environ:
                    self.assertTrue(received.get(name) == os.environ[name], name)


class Minimal(Planted):
    """The rule itself, on a made-up parent environment."""

    def test_only_what_a_program_needs_is_kept(self):
        parent = {
            "PATH": "/usr/bin",
            "HOME": "/home/person",
            "LANG": "fr_FR.UTF-8",
            "LC_CTYPE": "fr_FR.UTF-8",
            "TMPDIR": "/tmp/x",
            "LUTIN_DONNEES": "/data",
            "GITHUB_TOKEN": "ghp_x",
            "SOMETHING_ELSE": "x",
            "SSH_AUTH_SOCK": "/run/agent",
        }
        env = child_env.minimal(parent=parent, windows=False)
        self.assertEqual(
            sorted(env), ["HOME", "LANG", "LC_CTYPE", "PATH", "TMPDIR"], "an unknown variable is not passed"
        )

    def test_a_proxy_is_passed_without_its_credentials(self):
        parent = {
            "PATH": "/usr/bin",
            "HTTPS_PROXY": "http://proxy.local:3128",
            "http_proxy": "http://user:secret@proxy.local:3128",
            "NO_PROXY": "localhost,127.0.0.1",
        }
        env = child_env.minimal(parent=parent)
        self.assertEqual(env.get("HTTPS_PROXY"), "http://proxy.local:3128")
        self.assertEqual(env.get("NO_PROXY"), "localhost,127.0.0.1")
        self.assertNotIn("http_proxy", env, "a proxy address that carries a password is not passed")

    def test_tool_folders_and_package_manager_settings_without_credentials(self):
        parent = {
            "PATH": "/usr/bin",
            "JAVA_HOME": "/opt/java",
            "CARGO_HOME": "/home/p/.cargo",
            "UV_INDEX_URL": "https://mirror.local/simple",
            "PIP_INDEX_URL": "https://user:pw@mirror.local/simple",
            "NPM_CONFIG_REGISTRY": "https://registry.local/",
            "NPM_CONFIG__AUTH": "dXNlcjpwdw==",
            "NPM_CONFIG_//registry.local/:_authToken": "t",
            "UV_INDEX_PRIVATE_PASSWORD": "pw",
            "UV_PUBLISH_TOKEN": "t",
        }
        env = child_env.minimal(parent=parent, windows=False)
        self.assertEqual(sorted(env), ["CARGO_HOME", "JAVA_HOME", "NPM_CONFIG_REGISTRY", "PATH", "UV_INDEX_URL"])

    def test_given_values_are_added_and_win(self):
        parent = {"PATH": "/usr/bin", "LUTIN_DONNEES": "/data"}
        env = child_env.minimal(given={"API_KEY": "given", "LUTIN_DEMO_FICHIER": "/notes"}, parent=parent)
        self.assertEqual(env["API_KEY"], "given")
        self.assertEqual(env["LUTIN_DEMO_FICHIER"], "/notes")
        self.assertNotIn("LUTIN_DONNEES", env)
        env = child_env.minimal(given={"PATH": "D:\\tools"}, parent={"Path": "C:\\Windows"}, windows=True)
        self.assertEqual(env, {"PATH": "D:\\tools"}, "on Windows a given name replaces the same name in another case")

    def test_folders_put_first_on_the_path(self):
        env = child_env.minimal(path_first=["/opt/node"], parent={"PATH": "/usr/bin"})
        self.assertEqual(env["PATH"], os.pathsep.join(["/opt/node", "/usr/bin"]))

    def test_the_names_are_read_without_case_on_windows(self):
        env = child_env.minimal(parent={"Path": "C:\\Windows", "SystemRoot": "C:\\Windows"}, windows=True)
        self.assertEqual(sorted(env), ["Path", "SystemRoot"])
        env = child_env.minimal(parent={"Path": "/usr/bin"}, windows=False)
        self.assertEqual(env, {}, "POSIX names are case-sensitive")


class CommandTool(Planted):
    """The command the model runs, through the tool, approved, started for real."""

    def run_command(self, command, shell="cmd"):
        ctx = {
            "accord": lambda *a, **k: True,
            "auto_commandes": False,
            "conv": {"id": "conv-env", "messages": []},
            "stop": threading.Event(),
            "tour": {"id": "t", "conversation": "conv-env", "fichiers": {}},
        }
        return tools.run_tool(command, ctx, shell=shell)

    def dump_through(self, shell):
        root = Path(A.ROOT)
        (root / "dump_env.py").write_bytes(DUMP_SCRIPT.encode())
        out = root / f"env-{shell}.json"
        out.unlink(missing_ok=True)
        call = "& " if shell == "powershell" else ""
        result = self.run_command(f'{call}"{sys.executable}" dump_env.py {out.name}', shell=shell)
        self.assertTrue(out.is_file(), result[:300])
        return json.loads(out.read_text(encoding="utf-8"))

    def test_a_command_in_the_default_shell_gets_the_minimal_environment(self):
        self.assert_minimal(self.dump_through("cmd"))

    @unittest.skipUnless(os.name == "nt" or shutil.which("pwsh"), "PowerShell is not installed on this machine")
    def test_a_command_in_powershell_gets_the_minimal_environment(self):
        received = self.dump_through("powershell")
        self.assert_minimal(received, shell_adds_to_path=True)
        if os.name == "nt":
            self.assertTrue("PSMODULEPATH" in upper(received), "PowerShell finds its modules")


class Mcp(Planted):
    """An MCP server gets the minimal environment and the values the person gave it, nothing else."""

    def setUp(self):
        super().setUp()
        mcp.write({"serveurs": {}})
        self.addCleanup(mcp.close)

    def test_a_server_gets_only_what_it_was_given(self):
        script = _TEMP / "env_server.py"
        script.write_bytes(MCP_SCRIPT.encode())
        out = _TEMP / "env-mcp.json"
        out.unlink(missing_ok=True)
        ident = mcp.add(
            "Env dump",
            [sys.executable, str(script)],
            env={"DUMP_TO": str(out), "SERVICE_API_KEY": "given-key", "LUTIN_DEMO_FICHIER": "given-file"},
        )
        mcp.refresh(ident)
        received = upper(json.loads(out.read_text(encoding="utf-8")))
        self.assert_minimal(received, given={"LUTIN_DEMO_FICHIER"})
        self.assertEqual(received.get("SERVICE_API_KEY"), "given-key", "a secret the person gave is passed")
        self.assertEqual(received.get("LUTIN_DEMO_FICHIER"), "given-file")


class SyntaxCheck(Planted):
    def test_node_check_gets_the_minimal_environment(self):
        from lutin.tools import syntax_check

        seen = {}

        def fake_run(args, **kwargs):
            seen.update(kwargs)
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with (
            mock.patch.object(syntax_check.shutil, "which", return_value="node"),
            mock.patch.object(syntax_check.subprocess, "run", side_effect=fake_run),
        ):
            syntax_check.check_js(Path(A.ROOT) / "x.js", "let x = 1;", ".js")
        self.assertTrue("env" in seen, "node --check is started with an explicit environment")
        self.assert_minimal(seen["env"])


@unittest.skipUnless(shutil.which("git") or shutil.which("node") or sys.executable, "no program to try")
class AllowedPrograms(unittest.TestCase):
    """git, python and node behave the same with the minimal environment (the plan's acceptance)."""

    def same(self, args, cwd=None):
        full = subprocess.run(args, capture_output=True, cwd=cwd, timeout=60)
        small = subprocess.run(args, capture_output=True, cwd=cwd, timeout=60, env=child_env.minimal())
        self.assertEqual((small.returncode, small.stdout), (full.returncode, full.stdout), args)

    def test_python(self):
        self.same(
            [
                sys.executable,
                "-c",
                "import os, socket, ssl, tempfile, locale, random; random.seed(); "
                "print(os.path.expanduser('~'), tempfile.gettempdir(), locale.getpreferredencoding())",
            ]
        )

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_git(self):
        repo = _TEMP / "repo"
        repo.mkdir(exist_ok=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
        (repo / "a.txt").write_bytes(b"a\n")
        self.same(["git", "-c", "safe.directory=*", "status", "--porcelain"], cwd=repo)
        self.same(["git", "config", "--global", "--get", "user.name"], cwd=repo)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_node(self):
        self.same(["node", "-e", "const os = require('os'); console.log(os.homedir(), os.tmpdir())"])


class CallSites(unittest.TestCase):
    """The four starts that run something the model or a third party wrote pass an explicit environment."""

    SITES = (
        ("mcp.py", "Connection.ouvrir"),
        ("tools/process.py", "start_process"),
        ("tools/syntax_check.py", "check_js"),
        ("followed_jobs.py", "start"),
    )

    def test_each_start_passes_an_environment(self):
        for path, function in self.SITES:
            tree = ast.parse((SRC / path).read_text(encoding="utf-8"))
            node = tree
            for name in function.split("."):
                node = next(
                    n for n in ast.walk(node) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name
                )
            starts = [
                call
                for call in ast.walk(node)
                if isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr in {"Popen", "run"}
            ]
            self.assertTrue(starts, (path, function))
            for call in starts:
                self.assertIn("env", {kw.arg for kw in call.keywords}, f"{path} {function} passes no env=")


if __name__ == "__main__":
    unittest.main()
