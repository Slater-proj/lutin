"""Lutin without a console (notification-area icon): no program started opens a black window that flashes."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import no_console

SRC = Path(__file__).resolve().parent.parent / "src"

# A program started by pythonw (so without a console): it starts `ping` and notes the visible windows that appear meanwhile.
SONDE = r"""
import ctypes, json, subprocess, sys, threading, time
from ctypes import wintypes
mode, sortie = sys.argv[1], sys.argv[2]
if mode == "avec":
    sys.path.insert(0, %r)
    from lutin import no_console
    no_console.enable()
user32 = ctypes.windll.user32
Proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

def fenetres():
    classes = []
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            t = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, t, 256)
            if not t.value.startswith("Chrome_WidgetWin"):          # Chrome and Electron programs of the desktop (VS Code…): never a console, they made the test fail while someone worked
                classes.append(t.value)
        return True
    user32.EnumWindows(Proc(cb), 0)
    return classes

avant = fenetres()
fil = threading.Thread(target=lambda: subprocess.run(["ping", "-n", "4", "127.0.0.1"], capture_output=True))
fil.start()
vues = set()
debut = time.time()
while time.time() - debut < 3:
    courant = fenetres()
    vues.update(c for c in set(courant) if courant.count(c) > avant.count(c))
    time.sleep(0.05)
fil.join()
json.dump({"nouvelles": sorted(vues)}, open(sortie, "w"))
""" % str(SRC)


class Rule(unittest.TestCase):
    def test_a_program_started_without_console_opens_no_window(self):
        self.assertEqual(no_console.flags(0), no_console.CREATE_NO_WINDOW)
        self.assertEqual(
            no_console.flags(0x200),
            0x200 | no_console.CREATE_NO_WINDOW,
            "les autres drapeaux de l'appelant sont gardés",
        )

    def test_a_detached_process_or_a_wanted_console_are_not_touched(self):
        for wanted in (no_console.DETACHED_PROCESS, no_console.CREATE_NEW_CONSOLE, no_console.CREATE_NO_WINDOW):
            self.assertEqual(no_console.flags(wanted), wanted)

    def test_popen_receives_the_flags(self):
        calls = []
        wrapper = no_console.wrap(lambda self, *a, **kw: calls.append(kw))
        wrapper(object(), ["x"])
        wrapper(object(), ["x"], creationflags=no_console.CREATE_NEW_CONSOLE)
        self.assertEqual(
            [c["creationflags"] for c in calls], [no_console.CREATE_NO_WINDOW, no_console.CREATE_NEW_CONSOLE]
        )

    def test_in_a_real_terminal_nothing_is_changed(self):
        with (
            mock.patch.object(no_console, "console_is_visible", return_value=True),
            mock.patch.object(no_console, "_enabled", False),
            mock.patch.object(no_console.os, "name", "nt"),
        ):
            before = subprocess.Popen.__init__
            self.assertFalse(no_console.enable())
            self.assertIs(subprocess.Popen.__init__, before)

    def test_outside_windows_nothing_is_done(self):
        with mock.patch.object(no_console.os, "name", "posix"):
            self.assertFalse(no_console.enable(force=True))

    def test_the_package_enables_it_on_loading(self):
        source = (SRC / "lutin" / "__init__.py").read_text(encoding="utf-8")
        self.assertIn("no_console.enable()", source)


@unittest.skipUnless(sys.platform == "win32", "fenêtres Windows")
class Real(unittest.TestCase):
    """A real pythonw process: without the rule, the console of a started program shows (the flashing); with the rule, no window."""

    def measure(self, mode):
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        if not pythonw.is_file():
            self.skipTest("pas de pythonw.exe")
        tmp = Path(tempfile.mkdtemp(prefix="sansconsole-"))
        script, output = tmp / "sonde.py", tmp / "sortie.json"
        script.write_text(SONDE, encoding="utf-8")
        subprocess.run([str(pythonw), str(script), mode, str(output)], timeout=60)
        return json.loads(output.read_text())["nouvelles"]

    def test_with_the_rule_no_window_appears(self):
        witness = self.measure("sans")
        if not witness:
            self.skipTest(
                "cette session n'affiche pas de fenêtre de console (le témoin ne voit rien) : mesure impossible ici"
            )
        self.assertEqual(self.measure("avec"), [], f"le témoin voit {witness} : la règle doit les supprimer")


class Investigation(unittest.TestCase):
    def test_the_trace_notes_each_program_started_and_removes_itself(self):
        import os

        with tempfile.TemporaryDirectory() as d:
            file_path = os.path.join(d, "trace.log")
            before = subprocess.Popen.__init__
            try:
                self.assertEqual(no_console.start_trace(file_path), file_path)
                subprocess.run([sys.executable, "-c", "pass"], capture_output=True)
                subprocess.run(sys.executable + " -c pass", shell=True, capture_output=True)
                subprocess.Popen(args=[sys.executable, "-c", "pass"]).wait()
            finally:
                no_console.stop_trace()
            self.assertIs(subprocess.Popen.__init__, before, "la trace se retire proprement")
            with open(file_path, encoding="utf-8") as trace:
                lines = trace.read().splitlines()
            self.assertEqual(len(lines), 3)
            self.assertIn("fenetre_masquee=", lines[0])
            self.assertIn("shell=True", lines[1])
            self.assertIn("-c pass", lines[2], "même appelé avec args=")


if __name__ == "__main__":
    unittest.main()
