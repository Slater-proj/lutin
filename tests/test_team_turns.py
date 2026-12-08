"""Team mode on real turns (ADR 0028): the planner's turn and a worker's turn run on a fake engine, with the real tools.

What is fixed here: the planner is offered the tools that read and nothing else, and a write it asks for anyway is refused at
the call (nothing changes on disk); the plan it answers is validated; a worker works in its own ephemeral workspace (its file
lands there, the project and the page's folder do not change), is offered neither memory, external, web nor connector tools,
and is not done until the project's check passed in its workspace; the original is written only by the person's merge."""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-team-turns-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import ephemeral, task_tree, tasks, team  # noqa: E402

REQUESTS = []  # (role, the tool names the model was offered)
PLAN = {
    "goal": "Two modules",
    "workers": [
        {
            "id": "a",
            "title": "Module A",
            "brief": "Write mod1/new.py.",
            "write_set": ["mod1"],
            "read_first": [],
            "depends_on": [],
            "checks": ["ok"],
        },
        {
            "id": "b",
            "title": "Module B",
            "brief": "Write mod2/new.py.",
            "write_set": ["mod2"],
            "read_first": [],
            "depends_on": [],
            "checks": ["ok"],
        },
    ],
    "checks": [{"name": "ok", "command": "python -B check_ok.py", "timeout": 60}],
    "commands": [],
}


def tool_call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


class FakeEngine(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send({"models": [{"name": "qwen3.8:27b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            self.send({"capabilities": ["completion", "tools"]})
            return
        messages = body.get("messages", [])
        last = messages[-1] if messages else {}
        first_user = next((x.get("content", "") for x in messages if x.get("role") == "user"), "")
        names = {t["function"]["name"] for t in body.get("tools", [])}
        reply = {"role": "assistant", "content": "Étape faite."}
        if first_user.startswith("# ÉQUIPE : PLAN"):
            REQUESTS.append(("planner", names))
            if last.get("role") == "user":
                # asks to write anyway: refused at the call, nothing is written
                reply = tool_call("ecrire", chemin="planner-wrote.txt", contenu="no")
            else:
                reply = {"role": "assistant", "content": "Voici le plan : " + json.dumps(PLAN)}
        elif last.get("role") == "user" and last.get("content", "").startswith("MISSION"):
            REQUESTS.append(("worker", names))
            wid = "mod1" if "Write mod1/new.py" in " ".join(str(x.get("content", "")) for x in messages) else "mod2"
            reply = tool_call("ecrire", chemin=f"{wid}/new.py", contenu="print('ok')\n")
        elif last.get("role") == "user" and last.get("content", "").startswith("Continue la mission"):
            REQUESTS.append(("worker", names))
            reply = tool_call("mission_terminer", bilan="Fait.")
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        if not body.get("stream", True):
            self.wfile.write(json.dumps({"message": reply, "done": True}).encode("utf-8"))
            return
        self.wfile.write((json.dumps({"message": reply, "done": True}) + "\n").encode("utf-8"))


class TeamTurns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeEngine)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.real_ollama, _m.OLLAMA = _m.OLLAMA, "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.folder = _TEMP / "travail"
        cls.folder.mkdir()
        cls.real_config = _m.read_config
        _m.read_config = lambda: {"emplacements": {"travail": str(cls.folder)}}

    @classmethod
    def tearDownClass(cls):
        _m.OLLAMA, _m.read_config = cls.real_ollama, cls.real_config
        cls.server.shutdown()

    def setUp(self):
        REQUESTS.clear()
        _m.ACTIVE_TURNS.clear()
        _m.TURNS_ROOT.clear()
        for kind in (*task_tree.NODE_KINDS, "mission"):
            tasks.save(kind, [])
        self.addCleanup(lambda: [tasks.save(kind, []) for kind in (*task_tree.NODE_KINDS, "mission")])
        (self.folder / "check_ok.py").write_bytes(b"import sys\nsys.exit(0)\n")
        for name in ("mod1", "mod2"):
            (self.folder / name).mkdir(exist_ok=True)
        for patch in (
            mock.patch.object(team, "enabled", lambda: True),
            mock.patch.object(team, "ensure_loop", lambda: None),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(
            lambda: [ephemeral.destroy(m["id"]) for m in ephemeral.listing() if Path(m["original"]).exists()]
        )

    def files(self):
        return sorted(p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*") if p.is_file())

    def test_the_planner_only_reads_and_the_workers_work_in_their_own_workspaces(self):
        before = self.files()
        view = team.start("principal", "Two modules", checks=PLAN["checks"])
        self.assertTrue(team.step(), "the planner's turn")
        view = team.view(view["id"])
        self.assertEqual((view["phase"], len(view["plan"]["workers"])), ("waiting_plan", 2))
        role, offered = REQUESTS[0]
        self.assertEqual(role, "planner")
        self.assertLessEqual(offered, team.PLANNER_TOOLS, "only tools that read (and the task list) are offered")
        for name in ("ecrire", "modifier", "executer", "memoriser", "mission_terminer", "installer_module"):
            self.assertNotIn(name, offered)
        self.assertEqual(self.files(), before, "the planner changed nothing, though it asked to write")
        self.assertFalse(list(Path(ephemeral.folder()).glob("**/planner-wrote.txt")))
        page_root = _m.ROOT  # the planner works in the project itself, as a mission does
        team.approve_plan(view["id"])
        for _ in range(40):
            if team._find(view["id"])["phase"] not in ("working", "judging"):
                break
            team.step()
        view = team.view(view["id"])
        self.assertEqual((view["phase"], view["state"]), ("waiting_merge", "waiting_approval"), view["reason"])
        workers = [offered for role, offered in REQUESTS if role == "worker"]
        self.assertTrue(workers)
        for offered in workers:
            self.assertLessEqual(offered, team.WORKER_TOOLS)
            for name in ("memoriser", "installer_module", "apercu_page", "web_chercher", "voix_parler"):
                self.assertNotIn(name, offered)
            self.assertTrue({"ecrire", "executer", "mission_terminer"} <= offered)
        self.assertEqual(self.files(), before, "the project waits for the person's merge")
        self.assertEqual(_m.ROOT, page_root, "the workers did not change the folder the page shows")
        self.assertEqual(sorted(view["result"]["diff"]["added"]), ["mod1/new.py", "mod2/new.py"])
        self.assertTrue(
            all(c["ok"] for c in view["checks"]), "the project's own check passed in the integration workspace"
        )
        team.merge(view["id"])
        self.assertEqual(sorted(set(self.files()) - set(before)), ["mod1/new.py", "mod2/new.py"])

    def test_a_worker_turn_writes_freely_in_its_workspace_but_never_gets_commands_web_or_connectors(self):
        seen = []

        def turn(conv, text, emit, settings=None, stop=None, replace_from=None, **options):
            seen.append((dict(settings or {}), options))

        view = team.start("principal", "Two modules", plan=PLAN, checks=PLAN["checks"])
        team.approve_plan(view["id"])
        team.step()  # the first worker's mission is created
        with mock.patch.object(_m, "turn", turn):
            team.step()  # its turn
        (settings, options), *_ = seen
        self.assertTrue(
            settings["auto_ecriture"], "its files are written without asking: they are in its own workspace"
        )
        self.assertFalse(settings["auto_commandes"], "its commands are never approved for it")
        self.assertFalse(options["read_only"])
        self.assertEqual((settings["web"], settings["_sans_mcp"], settings["_equipe"]), (False, True, True))
        self.assertEqual(settings["machine"], "", "this machine, in sequence")
        offered = set(team.WORKER_TOOLS)
        self.assertEqual(set(settings["outils_desactives"]) & offered, set(), "the tools of the role stay on")
        self.assertIn("memoriser", settings["outils_desactives"])


if __name__ == "__main__":
    unittest.main()
