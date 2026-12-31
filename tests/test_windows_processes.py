"""What runs on Windows, read from the system itself (src/lutin/windows_processes.py), and the way back to the programs when it does not answer."""

import context  # noqa: F401  (isolates the data)
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

from lutin import loaded_resources, windows_processes


@unittest.skipUnless(os.name == "nt", "Windows only")
class OnWindows(unittest.TestCase):
    def test_this_process_is_found_with_its_parent_and_its_memory(self):
        found = {pid: (parent, name, size) for pid, parent, name, size in windows_processes.processes()}
        parent, name, size = found[os.getpid()]
        self.assertEqual(parent, os.getppid())
        self.assertTrue(name.lower().startswith("python"), name)
        self.assertGreater(size, 1 << 20)

    def test_the_command_line_of_a_child_is_read_whole(self):
        said = "a word with spaces, é and « quotes »"
        with subprocess.Popen(
            [sys.executable, "-c", "import sys; print('ready', flush=True); sys.stdin.read()", said],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as child:
            child.stdout.readline()
            exe, command = windows_processes.origin(child.pid)
            child.stdin.close()
        self.assertTrue(exe.lower().endswith(".exe"), exe)
        self.assertIn(said, command)

    def test_a_process_that_does_not_exist_or_is_closed_to_us_has_no_origin(self):
        self.assertEqual(windows_processes.origin(0), ("", ""))
        self.assertEqual(windows_processes.origin(4)[1], "")

    def test_the_names_are_those_of_tasklist(self):
        listed = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=60).stdout.decode(
            "oem", "replace"
        )
        old = {name for name, _ in loaded_resources.parse_tasklist(listed)}
        new = {name for name, _ in windows_processes.names()}
        self.assertGreater(len(old & new), 0.8 * len(old))

    def test_the_chosen_ones_have_the_fields_of_the_script(self):
        found = windows_processes.chosen(re.compile("^python", re.I))
        mine = next(entry for entry in found if entry["pid"] == os.getpid())
        self.assertEqual(set(mine), {"pid", "ppid", "nom", "exe", "cmd", "ram", "vram", "shared"})
        self.assertFalse(mine["nom"].lower().endswith(".exe"))

    def test_a_card_that_is_not_counted_is_unknown_not_empty(self):
        with mock.patch.object(windows_processes, "card_memory", side_effect=OSError):
            mine = next(e for e in windows_processes.chosen(re.compile("^python", re.I)) if e["pid"] == os.getpid())
        self.assertIsNone(mine["vram"])
        self.assertIsNone(mine["shared"])

    def test_no_program_is_started_for_the_page(self):
        memo = mock.patch.dict(loaded_resources.MEMO, clear=True)
        with memo, mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a program was started")):
            loaded_resources.snapshot_process(force=True)
            self.assertTrue(loaded_resources._list_process(subprocess.run))


class WayBack(unittest.TestCase):
    def test_a_system_that_refuses_leaves_the_programs_to_answer(self):
        self.assertIsNone(loaded_resources._from_windows(mock.Mock(side_effect=OSError("refused"))))
        self.assertIsNone(loaded_resources._from_windows(mock.Mock(side_effect=AttributeError("no such function"))))
        self.assertEqual(loaded_resources._from_windows(lambda name: [name], "x"), ["x"])


if __name__ == "__main__":
    unittest.main()
