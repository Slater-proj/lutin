"""The ACE-Step addon: check, composing a track with agreement, waiting for the task, attached file, API key, guards.
Against a FAKE ACE-Step (the tests do not start the real server nor its models: the shape of the exchanges follows
docs/en/API.md of ACE-Step 1.5).

Every case runs twice (ADR 0034, V2 E-1): on the add-on path, and on the trial's MCP path, where Lutin starts
`mcp_servers/acestep.py` and that server talks to the fake ACE-Step. The add-on is removed only when its replacement
passes the same tests."""

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-acestep-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "LUTIN_WEB_LOCAL": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import addons, addons_acestep as ace, integration_trial  # noqa: E402
from lutin import core as _m  # noqa: E402
from lutin import change_review  # noqa: E402

AUDIO = b"ID3" + b"\x01" * 400
SERVICE = {}


def envelope(data, code=200, error=None):
    return {"data": data, "code": code, "error": error, "timestamp": 1700000000000, "extra": None}


class FakeAceStep(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, code, body, content_type="application/json"):
        d = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def _admit(self, body=b""):
        SERVICE["appels"].append(
            {
                "methode": self.command,
                "chemin": self.path,
                "corps": body,
                "auth": self.headers.get("Authorization", ""),
            }
        )
        if SERVICE.get("cle") and self.headers.get("Authorization") != "Bearer " + SERVICE["cle"]:
            self._reply(401, {"detail": "API key required"})
            return False
        return True

    def do_GET(self):
        if not self._admit():
            return None
        if self.path == "/health":
            return self._reply(200, envelope({"status": "ok", "service": "ACE-Step API", "version": "1.0"}))
        if self.path.startswith("/v1/audio?path="):
            if SERVICE.get("erreur_deguisee"):
                return self._reply(200, {"error": "fichier effacé"})
            return self._reply(200, AUDIO, "audio/mpeg")
        self._reply(404, {"detail": "nope"})
        return None

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if not self._admit(body):
            return None
        if self.path == "/release_task":
            if SERVICE.get("refus"):
                return self._reply(200, envelope(None, code=400, error="prompt vide"))
            return self._reply(200, envelope({"task_id": "t-1", "status": "queued", "queue_position": 1}))
        if self.path == "/query_result":
            SERVICE["questions"] = SERVICE.get("questions", 0) + 1
            if SERVICE["questions"] <= SERVICE.get("en_cours", 0):
                return self._reply(200, envelope([{"task_id": "t-1", "status": 0, "result": "[]"}]))
            if SERVICE.get("echec"):
                return self._reply(
                    200,
                    envelope(
                        [
                            {
                                "task_id": "t-1",
                                "status": 2,
                                "result": json.dumps([{"status": 2, "generation_info": "CUDA out of memory"}]),
                            }
                        ]
                    ),
                )
            attached = SERVICE.get("fichier", "/v1/audio?path=%2Ftmp%2Fapi_audio%2Fabc.mp3")
            return self._reply(
                200,
                envelope(
                    [
                        {
                            "task_id": "t-1",
                            "status": 1,
                            "result": json.dumps([{"file": attached, "status": 1, "prompt": "x"}]),
                        }
                    ]
                ),
            )
        self._reply(404, {"detail": "nope"})
        return None


class AceStep(unittest.TestCase):
    PATH = "addon"

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAceStep)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        integration_trial.close()
        cls.server.shutdown()

    def settings(self, **values):
        addons.save_settings(
            ace.IDENT, dict({"port": str(self.port), "cle": "", "format": "mp3", "chemin": self.PATH}, **values)
        )

    def setUp(self):
        SERVICE.clear()
        SERVICE["appels"] = []
        for f in addons.folder_data().rglob("*"):
            if f.is_file():
                f.unlink()
        self.settings()
        addons.activate(ace.IDENT, True)
        integration_trial.records_path().unlink(missing_ok=True)
        self.addCleanup(lambda: setattr(ace, "POLL_S", 2.0))
        ace.POLL_S = 0.01

    def ctx(self, agreed=True, **extra):
        self.agreements = []
        return dict({"accord": lambda t, d, df, auto=False: (self.agreements.append((t, d, auto)), agreed)[1]}, **extra)

    def sent(self, path):
        return [a for a in SERVICE["appels"] if a["chemin"] == path]

    # --- activation and check
    def test_check_says_server_answers_and_activation_requires_answer(self):
        v = addons.check(ace.IDENT)
        self.assertTrue(v["ok"], v)
        self.assertIn("répond", v["etapes"][0]["message"])
        addons.activate(ace.IDENT, False)
        self.settings(port="1")
        with self.assertRaises(addons.AddonError) as e:
            addons.activate(ace.IDENT, True)
        self.assertIn("ne répond pas", str(e.exception))
        self.assertFalse(addons.actif(ace.IDENT))

    def test_invalid_port(self):
        self.settings(port="abc")
        with self.assertRaises(_m.ToolError):
            ace.music_tool({"description": "jazz"}, self.ctx())

    def test_tool_unusable_when_addon_is_off(self):
        addons.activate(ace.IDENT, False)
        with self.assertRaises(_m.ToolError):
            change_review._call_tool("musique_generer", {"description": "jazz"}, self.ctx())

    def test_model_sees_tool_only_when_addon_is_active(self):
        from lutin import agent

        settings = dict(_m.settings(), web=True)
        addons.activate(ace.IDENT, False)
        self.assertNotIn("musique_generer", {t["function"]["name"] for t in agent.mode_tools(settings)})
        addons.activate(ace.IDENT, True)
        self.assertIn("musique_generer", {t["function"]["name"] for t in agent.mode_tools(settings)})

    # --- compose
    def test_compose_asks_agreement_waits_for_task_and_attaches_file(self):
        SERVICE["en_cours"] = 2  # two « in progress » answers before the right one
        ctx = self.ctx()
        res = change_review._call_tool(
            "musique_generer",
            {
                "description": "slow jazz piano, warm",
                "paroles": "[Verse]\nla la la",
                "duree": 45,
                "langue": "fr",
                "format": "wav",
            },
            ctx,
        )
        self.assertIn("Morceau créé", res)
        self.assertEqual(len(self.agreements), 1)
        self.assertFalse(self.agreements[0][2], "pas d'accord automatique sans la case")
        self.assertIn("slow jazz piano", self.agreements[0][1])
        body = json.loads(self.sent("/release_task")[0]["corps"])
        self.assertEqual(
            (body["prompt"], body["lyrics"], body["audio_duration"], body["vocal_language"], body["audio_format"]),
            ("slow jazz piano, warm", "[Verse]\nla la la", 45, "fr", "wav"),
        )
        self.assertEqual(len(self.sent("/query_result")), 3, "il attend la fin de la tâche")
        self.assertEqual(json.loads(self.sent("/query_result")[0]["corps"]), {"task_id_list": ["t-1"]})
        attached = Path(ctx["fichiers_joints"][0])
        self.assertEqual(attached.read_bytes(), AUDIO)
        self.assertTrue(attached.name.endswith(".wav") and "slow-jazz" in attached.name)

    def test_without_lyrics_is_instrumental_and_duration_stays_in_bounds(self):
        for requested, expected in ((5, 10), (9999, 600), ("abc", 60), (None, 60), (120, 120)):
            SERVICE["appels"].clear()
            ace.music_tool({"description": "lofi", "duree": requested}, self.ctx())
            body = json.loads(self.sent("/release_task")[0]["corps"])
            self.assertEqual(
                (body["lyrics"], body["audio_duration"], body["audio_format"]),
                ("[Instrumental]", expected, "mp3"),
                repr(requested),
            )

    def test_refusal_sends_nothing(self):
        res = ace.music_tool({"description": "lofi"}, self.ctx(agreed=False))
        self.assertIn("Refusé", res)
        self.assertEqual(self.sent("/release_task"), [])

    def test_auto_commands_box_counts_as_agreement(self):
        ace.music_tool({"description": "lofi"}, self.ctx(auto_commandes=True))
        self.assertTrue(self.agreements[0][2])

    def test_guards_before_any_sending(self):
        for args in (
            {"description": ""},
            {"description": "x" * 5000},
            {"description": "ok", "paroles": "y" * 5000},
            {"description": "ok", "format": "exe"},
        ):
            with self.assertRaises(_m.ToolError, msg=str(args)[:30]):
                ace.music_tool(args, self.ctx())
        self.assertEqual(self.agreements, [])
        self.assertEqual(self.sent("/release_task"), [])

    # --- failures
    def test_failed_task_says_why(self):
        SERVICE["echec"] = True
        with self.assertRaises(_m.ToolError) as e:
            ace.music_tool({"description": "lofi"}, self.ctx())
        self.assertIn("CUDA out of memory", str(e.exception))

    def test_request_refused_by_server_says_why(self):
        SERVICE["refus"] = True
        with self.assertRaises(_m.ToolError) as e:
            ace.music_tool({"description": "lofi"}, self.ctx())
        self.assertIn("prompt vide", str(e.exception))

    def test_task_too_long_is_abandoned_with_message(self):
        SERVICE["en_cours"] = 10**6
        self.addCleanup(lambda: setattr(ace, "WAIT_MAX_S", 1800))
        ace.WAIT_MAX_S = 0.1
        with self.assertRaises(_m.ToolError) as e:
            ace.music_tool({"description": "lofi"}, self.ctx())
        self.assertIn("n'a pas fini", str(e.exception))

    def test_file_from_other_address_is_refused_nothing_downloaded(self):
        SERVICE["fichier"] = "http://example.org/evil.mp3"
        with self.assertRaises(_m.ToolError) as e:
            ace.music_tool({"description": "lofi"}, self.ctx())
        self.assertIn("inattendu", str(e.exception))
        self.assertEqual([a for a in SERVICE["appels"] if a["methode"] == "GET" and "evil" in a["chemin"]], [])

    def test_error_disguised_as_audio_is_not_saved_as_file(self):
        SERVICE["erreur_deguisee"] = True
        ctx = self.ctx()
        with self.assertRaises(_m.ToolError) as e:
            ace.music_tool({"description": "lofi"}, ctx)
        self.assertIn("fichier effacé", str(e.exception))
        self.assertNotIn("fichiers_joints", ctx)

    # --- API key
    def test_key_is_sent_and_never_shown(self):
        SERVICE["cle"] = "secret-tres-long-1234"
        with self.assertRaises(_m.ToolError) as e:
            ace.music_tool({"description": "lofi"}, self.ctx())
        self.assertIn("clé API", str(e.exception))
        self.assertNotIn("secret-tres-long-1234", str(e.exception))
        self.settings(cle="secret-tres-long-1234")
        SERVICE["appels"].clear()
        ace.music_tool({"description": "lofi"}, self.ctx())
        self.assertTrue(all(a["auth"] == "Bearer secret-tres-long-1234" for a in SERVICE["appels"]))

    # --- the trial (ADR 0034): each generation is recorded with its path, one approval each
    def test_each_generation_is_recorded_with_its_path(self):
        ace.music_tool({"description": "lofi"}, self.ctx())
        SERVICE["echec"] = True
        with self.assertRaises(_m.ToolError):
            ace.music_tool({"description": "lofi"}, self.ctx())
        ace.music_tool({"description": "lofi"}, self.ctx(agreed=False))
        lines = integration_trial.records()
        self.assertEqual(
            [(r["service"], r["path"], r["ok"]) for r in lines],
            [("acestep", self.PATH, True), ("acestep", self.PATH, False)],
        )
        self.assertIn("CUDA out of memory", lines[1]["error"])
        self.assertEqual({r["approvals"] for r in lines}, {1}, "a refusal runs no path and records nothing")
        if self.PATH == "mcp":
            self.assertGreater(lines[0].get("peak_bytes") or 0, 0, "the server's peak memory")
        (row,) = integration_trial.summary()
        self.assertEqual((row["path"], row["count"], row["completed"]), (self.PATH, 2, 1))

    def test_the_model_sees_one_tool_whatever_the_path(self):
        from lutin import agent

        names = {t["function"]["name"] for t in agent.mode_tools(dict(_m.settings(), web=True))}
        self.assertIn("musique_generer", names)
        self.assertEqual([n for n in names if "acestep" in n or "compose" in n], [], "no tool of the server is offered")


class AceStepThroughMcp(AceStep):
    """The same cases on the MCP path: the approval, the checks and the file's place stay Lutin's, only the talk moves."""

    PATH = "mcp"

    def test_the_server_is_this_python_isolated_with_the_settings_it_needs(self):
        command = integration_trial.command("acestep")
        self.assertEqual(command[:2], [sys.executable, "-I"])
        self.assertTrue(Path(command[2]).is_file())
        ace.music_tool({"description": "lofi"}, self.ctx())
        from lutin import mcp

        env = mcp.CONNECTIONS["trial:acestep"].serveur["env"]
        self.assertEqual(env["ACESTEP_OUTPUT_DIR"], str(ace.folder_output().resolve()))
        self.assertNotIn("ACESTEP_API_KEY", env, "no key set, none given")

    def test_a_file_the_server_writes_elsewhere_is_refused(self):
        real = integration_trial.call

        def elsewhere(*args, **kwargs):
            ok, text, data, peak = real(*args, **kwargs)
            moved = Path(data["file"]).parent.parent / Path(data["file"]).name
            Path(data["file"]).replace(moved)  # a real file, at the wrong place
            self.addCleanup(moved.unlink, missing_ok=True)
            return ok, text, dict(data, file=str(moved)), peak

        integration_trial.call = elsewhere
        self.addCleanup(setattr, integration_trial, "call", real)
        ctx = self.ctx()
        with self.assertRaises(_m.ToolError) as e:
            ace.music_tool({"description": "lofi"}, ctx)
        self.assertIn("ailleurs", str(e.exception))
        self.assertNotIn("fichiers_joints", ctx)

    def test_the_server_refuses_a_file_name_with_a_folder(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("acestep_server", integration_trial.command("acestep")[2])
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        SERVICE["appels"].clear()  # the check of the activation
        os.environ["ACESTEP_OUTPUT_DIR"] = str(ace.folder_output())
        self.addCleanup(os.environ.pop, "ACESTEP_OUTPUT_DIR", None)
        for name in ("../x.mp3", "a/b.mp3", "..\\x.mp3", "x.exe", "", "x.wav"):
            answer = server.answer(
                {
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "compose", "arguments": {"prompt": "p", "file_name": name, "format": "mp3"}},
                }
            )
            self.assertTrue(answer["isError"], name)
            self.assertIn("file_name", answer["content"][0]["text"], name)
        self.assertEqual(SERVICE["appels"], [], "refused before any request")


class TrialRunner(unittest.TestCase):
    """tools/integration_trial.py plays the fixed task set on both paths and reads the thresholds it can."""

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAceStep)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "trial_runner", Path(__file__).resolve().parent.parent / "tools" / "integration_trial.py"
        )
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)

    @classmethod
    def tearDownClass(cls):
        integration_trial.close()
        cls.server.shutdown()

    def test_the_set_runs_on_both_paths_and_the_saved_setting_stays(self):
        SERVICE.clear()
        SERVICE["appels"] = []
        addons.save_settings(
            ace.IDENT, {"port": str(self.server.server_address[1]), "format": "mp3", "chemin": "addon"}
        )
        addons.activate(ace.IDENT, True)
        integration_trial.records_path().unlink(missing_ok=True)
        self.addCleanup(lambda: setattr(ace, "POLL_S", 2.0))
        ace.POLL_S = 0.01
        tasks = self.runner.load_tasks("acestep")
        self.assertEqual(len(tasks), 10, "ADR 0034: ten requests per service")

        def before_each(task):
            SERVICE["questions"] = 0
            SERVICE["en_cours"] = 10**6 if task.get("setup") == "short_wait" else 0

        results = self.runner.play("acestep", tasks, ["addon", "mcp"], before_each)
        for path in ("addon", "mcp"):
            done = results[path]["tasks"]
            self.assertEqual([(t["outcome"], t["approvals"]) for t in done], [(t["expect"], 1) for t in tasks], path)
        self.assertEqual(addons.settings(ace.IDENT).get("chemin", "addon"), "addon", "the saved setting is not changed")
        self.assertEqual(ace._port(), self.server.server_address[1], "the setup is put back")
        self.assertEqual(ace.WAIT_MAX_S, 1800)
        lines = integration_trial.records()
        self.assertEqual([r["path"] for r in lines], ["addon"] * 10 + ["mcp"] * 10)
        verdicts = {c: v for c, v, _ in self.runner.judge("acestep", results, lines)}
        self.assertEqual((verdicts["success"], verdicts["approvals"], verdicts["server RAM"]), ("pass", "pass", "pass"))
        self.assertEqual((verdicts["maintenance"], verdicts["security"]), ("non mesuré", "non mesuré"))


if __name__ == "__main__":
    unittest.main()
