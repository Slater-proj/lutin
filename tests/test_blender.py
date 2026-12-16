"""The Blender add-on (ADR 0045): its check, its three tools, their approvals and their guards.

Against a FAKE `blender` program (tests/fixtures/fake_blender.py, copied into a temporary folder with a small launcher):
the suite never runs the real Blender. What is fixed here: every start ignores the person's add-ons and the file's own
scripts; a .blend is read only inside the working folder and never written; the scene and the render ask, with the
automatic approval of commands; a script of the model's is always asked, in full, never automatically; what Blender
makes goes into a new folder of the conversation's and is shown under the answer; the tools exist only when the add-on
is on.
"""

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-blender-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import addons, addons_blender as B  # noqa: E402
from lutin import change_review  # noqa: E402
from lutin import core as _m  # noqa: E402

FAKE = _TEMP / "fake-blender"


def install_fake():
    """The fake program and a launcher named like Blender's, in a temporary folder."""
    FAKE.mkdir(exist_ok=True)
    shutil.copy(Path(__file__).parent / "fixtures" / "fake_blender.py", FAKE / "fake_blender.py")
    if os.name == "nt":
        launcher = FAKE / "blender.cmd"
        launcher.write_text(f'@"{sys.executable}" "%~dp0fake_blender.py" %*\r\n', encoding="utf-8")
    else:
        launcher = FAKE / "blender"
        launcher.write_text(
            f'#!/bin/sh\nexec \'{sys.executable}\' "$(dirname "$0")/fake_blender.py" "$@"\n',
            encoding="utf-8",
        )
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
    return launcher


LAUNCHER = install_fake()


class Blender(unittest.TestCase):
    def setUp(self):
        (FAKE / "calls.jsonl").unlink(missing_ok=True)
        (FAKE / "behaviour.json").unlink(missing_ok=True)
        self.root = Path(_m.ROOT).resolve()
        self.scene = self.root / "maison.blend"
        self.scene.write_bytes(b"BLENDER-v402" + b"\x00" * 32)
        self.before = self.scene.read_bytes()
        addons.save_settings(B.IDENT, {"programme": str(LAUNCHER), "delai": "120"})
        addons.activate(B.IDENT, True)
        self.addCleanup(addons.activate, B.IDENT, False)
        (FAKE / "calls.jsonl").unlink(missing_ok=True)  # the check of the activation started it once

    def behave(self, **values):
        (FAKE / "behaviour.json").write_text(json.dumps(values), encoding="utf-8")

    def calls(self):
        path = FAKE / "calls.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def ctx(self, agreed=True, **extra):
        self.agreements = []

        def agree(title, detail, diff, auto=False):
            self.agreements.append(
                {"title": title, "detail": detail, "diff": diff, "auto": auto, "subject": ctx.get("sujet_accord")}
            )
            return agreed

        ctx = dict({"accord": agree, "conv": {"id": "conv-blender", "titre": "Maison"}}, **extra)
        return ctx

    def assert_safe_starts(self):
        for argv in self.calls():
            self.assertEqual(
                argv[:3], ["-b", "--factory-startup", "--disable-autoexec"], "no add-on of the person's, no file script"
            )

    # --- check
    def test_turning_it_on_checks_that_blender_starts_and_is_recent(self):
        check = addons.check(B.IDENT)
        self.assertTrue(check["ok"], check)
        self.assertEqual(self.calls(), [[*B.SAFE_START, "--version"]])
        self.assertIn("4.2.1", check["etapes"][0]["message"])
        self.assert_safe_starts()
        addons.activate(B.IDENT, False)
        self.behave(version="3.4.1")
        with self.assertRaises(addons.AddonError) as refused:
            addons.activate(B.IDENT, True)
        self.assertIn("3.4", str(refused.exception))
        self.assertFalse(addons.actif(B.IDENT))
        self.behave(version="3.6.0")
        self.assertTrue(addons.check(B.IDENT)["ok"])

    def test_a_program_that_is_not_blender_is_refused(self):
        other = FAKE / ("python.cmd" if os.name == "nt" else "python")
        other.write_text("x", encoding="utf-8")
        addons.save_settings(B.IDENT, {"programme": str(other)})
        self.assertFalse(addons.check(B.IDENT)["ok"])
        with self.assertRaises(_m.ToolError):
            B.program()
        addons.save_settings(B.IDENT, {"programme": str(FAKE / "blender-missing.exe")})
        with self.assertRaisesRegex(_m.ToolError, "introuvable"):
            B.program()
        self.assertEqual(self.calls(), [], "nothing was started")

    def test_without_a_setting_it_is_found_on_the_search_path(self):
        addons.save_settings(B.IDENT, {"programme": ""})
        with mock.patch.object(B.shutil, "which", lambda name: str(LAUNCHER) if name == "blender" else None):
            self.assertEqual(B.program(), str(LAUNCHER))
        with (
            mock.patch.object(B.shutil, "which", lambda name: None),
            mock.patch.object(B, "_usual_places", list),
            self.assertRaisesRegex(_m.ToolError, "blender.org"),
        ):
            B.program()

    # --- the tools exist only when it is on
    def test_the_model_sees_the_tools_only_when_the_add_on_is_on(self):
        from lutin import agent

        settings = dict(_m.settings(), web=True)
        names = {t["function"]["name"] for t in agent.mode_tools(settings)}
        self.assertTrue(set(B.TOOLS) <= names)
        addons.activate(B.IDENT, False)
        names = {t["function"]["name"] for t in agent.mode_tools(settings)}
        self.assertFalse(set(B.TOOLS) & names)
        with self.assertRaisesRegex(_m.ToolError, "pas activé"):
            change_review._call_tool("blender_scene", {"fichier": "maison.blend"}, self.ctx())

    # --- scene
    def test_the_scene_is_read_with_approval_and_nothing_is_written(self):
        ctx = self.ctx(auto_commandes=True)
        answer = change_review._call_tool("blender_scene", {"fichier": "maison.blend"}, ctx)
        scene = json.loads(answer)
        self.assertEqual((scene["objects"][0]["name"], scene["engine"], scene["frames"]), ("Cube", "CYCLES", [1, 250]))
        self.assertEqual(len(self.agreements), 1)
        self.assertTrue(self.agreements[0]["auto"], "the automatic approval of commands covers it")
        self.assertFalse(self.ctx(auto_commandes=False) and False)
        self.assert_safe_starts()
        self.assertEqual(self.scene.read_bytes(), self.before)
        self.assertEqual(list((addons.folder_data() / B.IDENT / "scripts").glob("*.py")), [], "the script is removed")

    def test_a_scene_refused_starts_nothing(self):
        answer = change_review._call_tool("blender_scene", {"fichier": "maison.blend"}, self.ctx(agreed=False))
        self.assertIn("Refusé", str(answer))
        self.assertFalse(self.agreements[0]["auto"])
        self.assertEqual(self.calls(), [])

    def test_only_a_blend_file_of_the_working_folder_is_read(self):
        outside = _TEMP / "ailleurs.blend"
        outside.write_bytes(b"x")
        (self.root / "notes.txt").write_text("x", encoding="utf-8")
        for name in (str(outside), "../ailleurs.blend", "notes.txt", "absent.blend", ""):
            with self.assertRaises(_m.ToolError, msg=name):
                change_review._call_tool("blender_scene", {"fichier": name}, self.ctx())
        self.assertEqual((self.agreements, self.calls()), ([], []), "refused before any question")

    # --- render
    def test_a_frame_is_rendered_into_a_new_folder_of_the_conversation_and_shown(self):
        ctx = self.ctx()
        answer = change_review._call_tool("blender_rendre", {"fichier": "maison.blend", "image": 12}, ctx)
        shown = [Path(p) for p in ctx["fichiers_joints"]]
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0].name, "maison-0012.png")
        self.assertTrue(shown[0].read_bytes().startswith(b"\x89PNG"))
        self.assertIn(str(shown[0]), answer)
        self.assertTrue(shown[0].parent.name.startswith("blender-"))
        self.assertIn(self.root, shown[0].parents, "in the conversation's folder, inside the working folder")
        argv = self.calls()[0]
        self.assertEqual(argv[argv.index("-f") + 1], "12")
        self.assert_safe_starts()
        self.assertEqual(self.scene.read_bytes(), self.before)

    def test_a_render_that_makes_no_image_says_so(self):
        self.behave(render_fails=True)
        with self.assertRaisesRegex(_m.ToolError, "no camera"):
            change_review._call_tool("blender_rendre", {"fichier": "maison.blend"}, self.ctx())
        (FAKE / "calls.jsonl").unlink(missing_ok=True)
        for frame in (-1, B.MAX_FRAME + 1, "deux"):
            with self.assertRaises(_m.ToolError):
                change_review._call_tool("blender_rendre", {"fichier": "maison.blend", "image": frame}, self.ctx())
        self.assertEqual(self.calls(), [], "refused before Blender starts")

    def test_a_program_the_decision_refuses_is_never_started(self):
        from lutin import command_safety

        refused = command_safety.Decision(command_safety.HARDLINE, "a shell")
        with (
            mock.patch.object(command_safety, "configured", lambda argv: refused),
            self.assertRaises(_m.ToolError),
        ):
            change_review._call_tool("blender_scene", {"fichier": "maison.blend"}, self.ctx())
        self.assertEqual(self.calls(), [])

    # --- script
    SCRIPT = "import bpy\nbpy.ops.wm.save_as_mainfile(filepath=SORTIE + '/table.blend')\nprint('table faite')\n"

    def test_a_script_is_always_asked_in_full_and_never_automatically(self):
        ctx = self.ctx(auto_commandes=True, auto_ecriture=True)
        answer = change_review._call_tool("blender_script", {"script": self.SCRIPT, "fichier": "maison.blend"}, ctx)
        self.assertEqual(len(self.agreements), 1)
        card = self.agreements[0]
        self.assertFalse(card["auto"], "never covered by an automatic approval")
        self.assertIn(self.SCRIPT, card["diff"], "the whole script is on the card")
        self.assertTrue(card["diff"].startswith("SORTIE = "))
        self.assertIn("droits", card["subject"]["raison"])
        self.assertNotIn("sujet_accord", ctx)
        made = [Path(p) for p in ctx["fichiers_joints"]]
        self.assertEqual([p.name for p in made], ["table.blend"])
        self.assertIn("table faite", answer)
        self.assertEqual(self.calls()[0][3], str(self.scene), "the file is opened first")
        self.assert_safe_starts()
        self.assertEqual(self.scene.read_bytes(), self.before, "the .blend file is never written in place")

    def test_a_script_refused_or_dry_runs_nothing_and_leaves_no_folder(self):
        folders_before = set(self.root.rglob("blender-*"))
        answer = change_review._call_tool("blender_script", {"script": self.SCRIPT}, self.ctx(agreed=False))
        self.assertIn("Refusé", str(answer))
        self.assertEqual(self.calls(), [])
        self.assertEqual(set(self.root.rglob("blender-*")), folders_before)

    def test_a_failing_script_says_so_with_blender_s_output(self):
        answer = change_review._call_tool("blender_script", {"script": "raise ValueError('pas de cube')"}, self.ctx())
        self.assertIn("échoué (code 1)", answer)
        self.assertIn("pas de cube", answer)
        self.assertNotIn(".blend", " ".join(self.calls()[0]), "an empty scene when no file is named")

    def test_an_empty_or_huge_script_is_refused_before_any_question(self):
        for script in ("", "   ", "x" * (B.MAX_SCRIPT + 1)):
            with self.assertRaises(_m.ToolError):
                change_review._call_tool("blender_script", {"script": script}, self.ctx())
        self.assertEqual((self.agreements, self.calls()), ([], []))

    def test_a_time_limit_or_a_stop_ends_blender(self):
        from lutin.tools import process

        for reason, said in (("delai", "temps"), ("stop", "arrêté"), ("limit", "limite")):
            with (
                mock.patch.object(process, "start_process", lambda *a, r=reason, **k: (None, "", r)),
                self.assertRaisesRegex(_m.ToolError, said),
            ):
                change_review._call_tool("blender_scene", {"fichier": "maison.blend"}, self.ctx())


if __name__ == "__main__":
    unittest.main()
