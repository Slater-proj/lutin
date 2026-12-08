"""A test file that leaves everything behind it: an environment variable, a working folder, module state, a running
service, a changed setting. `group_runner` must clean up after it, so that `finds_nothing.py`, run next, sees none of it."""

import os
import tempfile
import unittest

import context  # noqa: F401

from lutin import app_context, background_jobs, traces  # noqa: E402


class LeavesTraces(unittest.TestCase):
    def test_leaves_everything(self):
        os.environ["LUTIN_GROUP_PROBE"] = "left behind"
        os.chdir(tempfile.mkdtemp(prefix="lutin-group-"))
        traces._STATE["swept"] = 123.0
        step = background_jobs.one_step
        background_jobs.one_step = lambda: False  # harmless steps: the loop only waits
        self.addCleanup(setattr, background_jobs, "one_step", step)  # a patch is the file's to undo, not the runner's
        background_jobs.start()  # but the thread it started is left running
        app_context.change(port=4321)
        self.assertTrue(background_jobs.ALIVE["fil"].is_alive())


if __name__ == "__main__":
    unittest.main()
