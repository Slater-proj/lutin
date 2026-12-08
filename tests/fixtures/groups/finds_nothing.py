"""Run after `leaves_traces.py` in one process by `group_runner`: nothing it left is still there."""

import os
import threading
import unittest

import context  # noqa: F401

from lutin import app_context, background_jobs, traces  # noqa: E402

START_FOLDER = os.environ["LUTIN_GROUP_START"]  # set by the test that runs the group: the folder it started in


class FindsNothing(unittest.TestCase):
    def test_the_environment_is_back(self):
        self.assertNotIn("LUTIN_GROUP_PROBE", os.environ)

    def test_the_working_folder_is_back(self):
        self.assertEqual(os.path.normcase(os.getcwd()), os.path.normcase(START_FOLDER))

    def test_the_module_state_is_back(self):
        self.assertEqual(traces._STATE["swept"], 0.0)

    def test_the_service_has_stopped(self):
        # by name among the threads of the process: the reset puts a new ALIVE back, with no thread in it
        self.assertEqual(background_jobs.ALIVE["fil"], None)
        self.assertNotIn("travail-de-fond", [t.name for t in threading.enumerate()])

    def test_the_settings_are_read_again(self):
        self.assertNotEqual(app_context.current().settings.port, 4321)


if __name__ == "__main__":
    unittest.main()
