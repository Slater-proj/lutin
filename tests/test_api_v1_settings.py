"""`GET` and `PATCH /api/v1/settings`: the settings under their v1 names, on the real server of tests/test_api_v1.py (« network » level).

What is fixed here: one English name and one kind for every stored setting (the table is compared with `lutin.core.REGLAGES_DEFAUT`, so a setting added
without a v1 name fails a test), the words translated in both directions, and a write that is all or nothing."""

import os
import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import api_v1  # noqa: E402
from lutin import modes  # noqa: E402
from lutin import loop_detection  # noqa: E402
from lutin import traces  # noqa: E402

A = V.A
KIND_OF = {bool: "boolean", int: "integer", float: "number", str: "string", list: "strings", dict: "object"}


def setUpModule():
    V.setUpModule()


def invalid(name, expected):
    return 400, {
        "error": {
            "code": "invalid_request",
            "message": f"Valeur invalide pour « {name} » (attendu : {expected}).",
        }
    }


class Table(unittest.TestCase):
    def test_every_stored_setting_has_one_v1_name(self):
        stored = [key for key, _ in api_v1.SETTINGS.values()]
        self.assertEqual(
            sorted(stored),
            sorted(A.DEFAULT_SETTINGS),
            "a setting without a v1 name, or a v1 name for a setting that no longer exists",
        )
        self.assertEqual(len(stored), len(set(stored)))
        for name in api_v1.SETTINGS:
            self.assertRegex(name, r"^[a-z][a-z0-9_]*$")

    def test_the_interface_saves_the_protected_settings_by_the_route_that_asks_the_right(self):
        """frontend/src/lib/settings.ts lists the settings it sends to /settings/tool-safety: the same list as the
        server's, or a control of the Settings screen would be refused (400) or would go through the wrong route."""
        import re
        from pathlib import Path

        source = (Path(__file__).resolve().parent.parent / "frontend" / "src" / "lib" / "settings.ts").read_text(
            encoding="utf-8"
        )
        block = re.search(r"TOOL_SAFETY: ReadonlySet<string> = new Set\(\[(.*?)\]\)", source, re.S)
        self.assertIsNotNone(block, "the list of protected settings is no longer where this test reads it")
        self.assertEqual(sorted(re.findall(r'"(\w+)"', block.group(1))), sorted(api_v1.TOOL_SAFETY))

    def test_the_declared_kind_is_the_kind_of_the_default_value(self):
        for name, (key, kind) in api_v1.SETTINGS.items():
            default = A.DEFAULT_SETTINGS[key]
            if default is None:
                self.assertTrue(kind.endswith("?"), f"{name}: null is its default, the kind must accept it")
            else:
                self.assertEqual(kind.rstrip("?"), KIND_OF[type(default)], name)
            self.assertIn(kind.rstrip("?"), api_v1.KINDS, name)

    def test_the_translated_words_cover_what_the_server_accepts(self):
        words = {name: sorted(table) for name, table in api_v1.SETTING_WORDS.items()}
        self.assertEqual(
            words,
            {
                "mode": sorted(set(modes.mode_ids()) - {"mission"}),
                "thinking_steps": ["premier", "toujours"],
                "long_memory": ["demander", "fichier", "resume"],
                "auto_recall": sorted(A.REMINDER_CHOICES),
                "traces": sorted(traces.LEVELS),
                "loop_guard": sorted(loop_detection.SENSITIVITY),
            },
            "« mission » is chosen conversation by conversation, never as a setting",
        )
        for name, table in api_v1.SETTING_WORDS.items():
            self.assertEqual(len(set(table.values())), len(table), name)
            self.assertEqual(api_v1.SETTINGS[name][1], "string", name)


class Settings(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: (A.DATA / "reglages.json").unlink(missing_ok=True))

    def test_reading_gives_every_setting_under_its_v1_name(self):
        status, answer = V.call("GET", "/api/v1/settings", V.OWNER)
        self.assertEqual((status, sorted(answer)), (200, sorted(api_v1.SETTINGS)))
        self.assertEqual(
            (answer["mode"], answer["long_memory"], answer["thinking_steps"], answer["auto_recall"]),
            ("general", "file", "always", "scenario"),
        )
        self.assertEqual(
            (
                answer["temperature"],
                answer["web"],
                answer["top_p"],
                answer["cluster"],
                answer["disabled_tools"],
                answer["models_by_engine"],
            ),
            (None, True, None, None, [], {}),
        )
        self.assertEqual((answer["engine"], answer["max_steps"], answer["tool_command_timeout_s"]), ("ollama", 14, 240))

    def test_a_change_is_stored_under_the_french_names_and_bounded_by_the_server(self):
        self.assertEqual(
            V.call("PATCH", "/api/v1/settings/tool-safety", V.OWNER, body={"disabled_tools": ["calculer"]})[0], 200
        )
        status, answer = V.call(
            "PATCH",
            "/api/v1/settings",
            V.OWNER,
            body={
                "temperature": 0.4,
                "web": False,
                "mode": "technical",
                "long_memory": "file",
                "top_p": 0.9,
                "max_steps": 99,
                "model": "qwen3:4b",
                "thinking_steps": "first",
            },
        )
        self.assertEqual((status, sorted(answer)), (200, sorted(api_v1.SETTINGS)))
        self.assertEqual(
            (
                answer["temperature"],
                answer["web"],
                answer["mode"],
                answer["long_memory"],
                answer["top_p"],
                answer["model"],
                answer["disabled_tools"],
                answer["thinking_steps"],
            ),
            (0.4, False, "technical", "file", 0.9, "qwen3:4b", ["calculer"], "first"),
        )
        self.assertEqual(answer["max_steps"], 40, "bounded by the server, as for the French route")
        stored = A.settings()
        self.assertEqual(
            (
                stored["temperature"],
                stored["web"],
                stored["mode"],
                stored["memoire_longue"],
                stored["tours_max"],
                stored["modele"],
                stored["reflexion_tours"],
            ),
            (0.4, False, "technique", "fichier", 40, "qwen3:4b", "premier"),
        )
        self.assertEqual(V.call("GET", "/api/v1/settings", V.OWNER)[1], answer)
        self.assertEqual(
            V.call("PATCH", "/api/v1/settings", V.OWNER, body={"top_p": None})[1]["top_p"],
            None,
            "null: back to automatic",
        )
        self.assertEqual(
            V.call("PATCH", "/api/v1/settings", V.OWNER, body={})[1]["temperature"],
            0.4,
            "nothing asked, nothing changed",
        )
        for old in (
            "summary",
            "ask",
        ):  # ADR 0019: the old words are accepted, and every conversation keeps its thread with the progress sheet
            self.assertEqual(
                V.call("PATCH", "/api/v1/settings", V.OWNER, body={"long_memory": old})[1]["long_memory"], "file", old
            )
            self.assertEqual(A.settings()["memoire_longue"], "fichier", old)

    def test_a_paired_device_reads_and_changes_them_as_with_the_french_route(self):
        self.assertEqual(V.call("PATCH", "/api/v1/settings", V.DEVICE, body={"web": False})[1]["web"], False)
        self.assertEqual(V.call("GET", "/api/v1/settings", V.DEVICE)[1]["web"], False)

    def test_what_runs_without_approval_is_changed_only_with_the_configurator_right(self):
        """The commands without approval are a stronger « allow »: like approval rules, they need the configurator right (decided 2026-11-24)."""
        before = V.call("GET", "/api/v1/settings", V.OWNER)[1]
        for body in (
            {"commands_without_approval": ["pytest -q"]},
            {"disabled_tools": []},
            {"tool_command_timeout_s": 60},
        ):
            status, answer = V.call("PATCH", "/api/v1/settings/tool-safety", V.DEVICE, body=body)
            self.assertEqual((status, answer["error"]["code"]), (403, "configurator"), body)
            for caller in (V.DEVICE, V.OWNER):
                status, answer = V.call("PATCH", "/api/v1/settings", caller, body=dict({"web": False}, **body))
                self.assertEqual(
                    (status, answer["error"]["code"]),
                    (400, "invalid_request"),
                    f"not through the session route: {body}",
                )
        self.assertEqual(V.call("GET", "/api/v1/settings", V.OWNER)[1], before, "nothing was written")
        status, answer = V.call(
            "PATCH",
            "/api/v1/settings/tool-safety",
            V.OWNER,
            body={"commands_without_approval": ["pytest -q"], "tool_command_timeout_s": 60},
        )
        self.assertEqual(
            (status, answer["commands_without_approval"], answer["tool_command_timeout_s"]), (200, ["pytest -q"], 60)
        )
        self.assertEqual(
            V.call("PATCH", "/api/v1/settings/tool-safety", V.OWNER, body={"web": False})[0],
            400,
            "only the three settings it names",
        )
        self.assertEqual(V.call("PATCH", "/api/v1/settings/tool-safety", V.OWNER, body={"disabled_tools": [1]})[0], 400)
        V.call(
            "PATCH",
            "/api/v1/settings/tool-safety",
            V.OWNER,
            body={"commands_without_approval": [], "tool_command_timeout_s": 240},
        )

    def test_the_settings_that_widen_power_or_destroy_data_need_the_configurator_right(self):
        """Review of 2.0: a paired device (session, no configurator right) turned on autonomy, the network of the Docker
        workspace, traces with content or a purge by lowering a bound. Turning off a safeguard (the resource guard, the
        loop guard, the backup of the conversations) is the same kind of change (decided by the maintainer before 2.0.0rc1).
        Each of these keys goes through the route that
        needs the right, and the session route refuses it whoever calls."""
        keys = (
            "auto_approve_writes",
            "auto_approve_commands",
            "docker_network",
            "docker_image",
            "traces",
            "trace_retention_days",
            "trash_max_gb",
            "trash_max_days",
            "snapshot_max_gb",
            "snapshots_per_folder",
            "snapshots_total_gb",
            "undo_turns",
            "undo_file_max_mb",
            "learning_auto",
            "curator",
            "curator_days",
            "locked_skills",
            "cluster",
            "fallback_chain",
            "command_ram_limit_gb",
            "command_process_limit",
            "resource_guard",
            "loop_guard",
            "conversation_backup",
            "ram_threshold_gb",
            "disk_threshold_gb",
            "data_cap_gb",
            "answer_place",
        )
        self.assertEqual(set(keys) - set(api_v1.TOOL_SAFETY), set(), "a key of this list is not protected")
        for name in keys:
            with self.subTest(name):
                current = V.call("GET", "/api/v1/settings", V.OWNER)[1][name]
                body = {name: current}
                status, answer = V.call("PATCH", "/api/v1/settings/tool-safety", V.DEVICE, body=body)
                self.assertEqual((status, answer["error"]["code"]), (403, "configurator"))
                for caller in (V.DEVICE, V.OWNER):
                    status, answer = V.call("PATCH", "/api/v1/settings", caller, body=body)
                    self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
                status, answer = V.call("PATCH", "/api/v1/settings/tool-safety", V.OWNER, body=body)
                self.assertEqual((status, answer[name]), (200, current), "the person at the machine changes it")

    def test_a_paired_device_does_not_lift_only_this_machine(self):
        """« Only this machine » keeps every answer here (ADR 0049): a paired device reads it and cannot change it."""
        path = "/api/v1/settings/tool-safety"
        before = V.call("GET", "/api/v1/settings", V.OWNER)[1]["answer_place"]
        self.addCleanup(V.call, "PATCH", path, V.OWNER, {"answer_place": before})
        self.assertEqual(V.call("PATCH", path, V.OWNER, body={"answer_place": "local_only"})[0], 200)
        self.assertEqual(V.call("PATCH", path, V.DEVICE, body={"answer_place": "prefer_online"})[0], 403)
        self.assertEqual(V.call("PATCH", "/api/v1/settings", V.DEVICE, body={"answer_place": "prefer_online"})[0], 400)
        self.assertEqual(V.call("GET", "/api/v1/settings", V.DEVICE)[1]["answer_place"], "local_only")

    def test_a_write_is_all_or_nothing(self):
        before = V.call("GET", "/api/v1/settings", V.OWNER)[1]
        self.assertEqual(
            V.call("PATCH", "/api/v1/settings", V.OWNER, body={"web": False, "modele": "x", "auto": 1}),
            (400, {"error": {"code": "invalid_request", "message": "Réglage inconnu : auto, modele."}}),
        )
        refused = (
            ({"web": "yes"}, "web", "boolean"),
            ({"temperature": True}, "temperature", "number or null"),
            ({"max_steps": 1.5}, "max_steps", "integer"),
            ({"top_p": "x"}, "top_p", "number or null"),
            ({"cluster": 1}, "cluster", "boolean or null"),
            ({"model": None}, "model", "string"),
            ({"models_by_engine": {"ollama": 3}}, "models_by_engine", "object"),
            ({"mode": "polyvalent"}, "mode", "general, technical, scenario, research, chat"),
            ({"mode": "mission"}, "mode", "general, technical, scenario, research, chat"),
            ({"long_memory": "resume"}, "long_memory", "summary, file, ask"),
            ({"auto_recall": 3}, "auto_recall", "scenario, always, never"),
        )
        for body, name, expected in refused:
            path = "/api/v1/settings/tool-safety" if name in api_v1.TOOL_SAFETY else "/api/v1/settings"
            self.assertEqual(
                V.call("PATCH", path, V.OWNER, body=dict({} if name in api_v1.TOOL_SAFETY else {"web": False}, **body)),
                invalid(name, expected),
                body,
            )
        self.assertEqual(
            V.call("GET", "/api/v1/settings", V.OWNER)[1], before, "nothing was written by a refused request"
        )

    def test_what_the_server_refuses_underneath_is_an_error_with_a_code(self):
        before = V.call("GET", "/api/v1/settings", V.OWNER)[1]
        self.assertEqual(
            V.call("PATCH", "/api/v1/settings", V.OWNER, body={"model": "not a name!"}),
            (400, {"error": {"code": "invalid_request", "message": "Nom de modèle invalide."}}),
        )
        self.assertEqual(
            V.call("PATCH", "/api/v1/settings", V.OWNER, body={"engine": "nope"}),
            (400, {"error": {"code": "invalid_request", "message": "Moteur inconnu."}}),
        )
        status, answer = V.call(
            "PATCH", "/api/v1/settings/tool-safety", V.OWNER, body={"commands_without_approval": ["rm -rf build"]}
        )
        self.assertEqual(
            (status, answer["error"]["code"]),
            (400, "invalid_request"),
            "a dangerous command is refused, not silently dropped",
        )
        status, answer = V.call(
            "PATCH", "/api/v1/settings/tool-safety", V.OWNER, body={"disabled_tools": ["no_such_tool"]}
        )
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertEqual(V.call("GET", "/api/v1/settings", V.OWNER)[1], before)

    def test_messages_follow_the_language(self):
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            self.assertEqual(
                V.call("PATCH", "/api/v1/settings", V.OWNER, body={"modele": "x"})[1]["error"]["message"],
                "Unknown setting: modele.",
            )
            self.assertEqual(
                V.call("PATCH", "/api/v1/settings", V.OWNER, body={"web": 1})[1]["error"]["message"],
                "Invalid value for « web » (expected: boolean).",
            )


class Options(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: (A.DATA / "reglages.json").unlink(missing_ok=True))
        status, created = V.call("POST", "/api/v1/conversations", V.OWNER, body={})
        self.assertEqual(status, 201)
        self.path = "/api/v1/conversations/{}/options".format(created["id"])
        self.identifier = created["id"]

    def test_reading_gives_the_effective_options_and_the_two_approvals_start_false(self):
        status, answer = V.call("GET", self.path, V.OWNER)
        self.assertEqual((status, sorted(answer)), (200, sorted(api_v1.OPTIONS)))
        self.assertEqual(
            (
                answer["mode"],
                answer["auto_approve_writes"],
                answer["auto_approve_commands"],
                answer["dry_run"],
                answer["web"],
                answer["mission_hours"],
            ),
            ("general", False, False, False, True, 8),
        )

    def test_the_automatic_approvals_never_come_from_the_settings(self):
        V.call("PATCH", "/api/v1/settings", V.OWNER, body={"web": False, "mode": "research"})
        V.call(
            "PATCH",
            "/api/v1/settings/tool-safety",
            V.OWNER,
            body={"auto_approve_writes": True, "auto_approve_commands": True},
        )
        answer = V.call("GET", self.path, V.OWNER)[1]
        self.assertEqual(
            (answer["auto_approve_writes"], answer["auto_approve_commands"]),
            (False, False),
            "ticked for the machine is not ticked for this conversation",
        )
        self.assertEqual(
            (answer["web"], answer["mode"]),
            (False, "research"),
            "the other options follow the settings until the conversation says otherwise",
        )

    def test_a_change_is_stored_for_this_conversation_only_under_the_french_names(self):
        status, answer = V.call(
            "PATCH",
            self.path,
            V.OWNER,
            body={
                "auto_approve_commands": True,
                "mode": "mission",
                "mission_hours": 4,
                "thinking": True,
                "num_predict": 2048,
            },
        )
        self.assertEqual(
            (
                status,
                answer["auto_approve_commands"],
                answer["mode"],
                answer["mission_hours"],
                answer["thinking"],
                answer["num_predict"],
            ),
            (200, True, "mission", 4, True, 2048),
        )
        self.assertEqual(
            A.options_read(self.identifier),
            {"auto_commandes": True, "mode": "mission", "mission_duree_h": 4, "reflexion": True, "num_predict": 2048},
        )
        other = V.call("POST", "/api/v1/conversations", V.OWNER, body={})[1]["id"]
        self.assertEqual(
            V.call("GET", f"/api/v1/conversations/{other}/options", V.OWNER)[1]["auto_approve_commands"], False
        )
        self.assertEqual(
            V.call("PATCH", self.path, V.OWNER, body={})[1],
            V.call("GET", self.path, V.OWNER)[1],
            "nothing asked, nothing changed",
        )

    def test_a_write_is_all_or_nothing_and_each_refusal_has_a_code(self):
        before = V.call("GET", self.path, V.OWNER)[1]
        self.assertEqual(
            V.call("PATCH", self.path, V.OWNER, body={"web": False, "auto": 1}),
            (400, {"error": {"code": "invalid_request", "message": "Réglage inconnu : auto."}}),
        )
        for body, name, expected in (
            ({"dry_run": "yes"}, "dry_run", "boolean"),
            ({"mode": "polyvalent"}, "mode", "general, technical, scenario, research, chat, mission"),
            ({"num_predict": 100}, "num_predict", "0, 512, 1024, 2048, 4096, 8192, 16384, 32768"),
            ({"mission_hours": True}, "mission_hours", "1, 2, 4, 8, 12, 24, 48, 72"),
            ({"auto_approve_writes": 1}, "auto_approve_writes", "boolean"),
        ):
            self.assertEqual(
                V.call("PATCH", self.path, V.OWNER, body=dict({"web": False}, **body)), invalid(name, expected), body
            )
        self.assertEqual(V.call("GET", self.path, V.OWNER)[1], before, "nothing was written by a refused request")

    def test_an_unknown_or_malformed_conversation_is_not_found_and_nothing_is_created(self):
        for identifier in ("ffffffff", "..%2F..%2Fconfig", "A" * 8):
            for method in ("GET", "PATCH"):
                status, answer = V.call(
                    method,
                    f"/api/v1/conversations/{identifier}/options",
                    V.OWNER,
                    body={} if method == "PATCH" else None,
                )
                self.assertEqual((status, answer["error"]["code"]), (404, "not_found"), (method, identifier))
        self.assertFalse((A.DATA / "options" / "ffffffff.json").exists())


if __name__ == "__main__":
    unittest.main()
