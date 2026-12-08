"""Runs several test files in one process, one after the other, each in a context of its own (ADR 0014, item 6: stage 5).

    python tests/group_runner.py test_a.py test_b.py ...

For each file: a fresh application context built from the environment (`app_context.scope`), the file imported under its
own name and its tests run, then the threads of the registered parts closed (`close_parts`), their state put back as at
import (`reset_parts`), and the environment variables, the working folder, `sys.argv`, `sys.path` and the modules the
file imported restored. Prints one JSON line per file: its name, the counts of tests run, failures, errors and skipped,
and its output. `run_tests.py` uses it for the files that declare `GROUPED = True`.

A file can join the group when it sets nothing at import (no environment variable, no server, no folder): its setup is
in `setUp`, `setUpClass` or `setUpModule`. `test_test_groups.py` checks that each grouped file gives the same results
here as in a process of its own.
"""

import importlib.util
import io
import json
import os
import sys
import time
import unittest
from pathlib import Path

import context  # noqa: F401

from lutin import app_context  # noqa: E402

HERE = Path(__file__).resolve().parent
MARKER = "GROUPED = True"


def is_grouped(path):
    """A file declares that it can share a process: a line `GROUPED = True` at its top level (not indented)."""
    return any(line.split("#")[0].rstrip() == MARKER for line in Path(path).read_text(encoding="utf-8").splitlines())


def _in_tests(module):
    file = getattr(module, "__file__", None)
    return bool(file) and Path(file).resolve().is_relative_to(HERE)


def run_one(path):
    path = Path(path).resolve()
    environ, cwd, argv, search = dict(os.environ), os.getcwd(), list(sys.argv), list(sys.path)
    modules_before = set(sys.modules)
    stream = io.StringIO()
    start = time.monotonic()
    counts = {"run": 0, "failures": 0, "errors": 1, "skipped": 0}
    try:
        with app_context.scope(app_context.AppContext.from_env()):
            try:
                spec = importlib.util.spec_from_file_location(path.stem, path)
                module = importlib.util.module_from_spec(spec)
                sys.modules[path.stem] = module
                spec.loader.exec_module(module)
                suite = unittest.defaultTestLoader.loadTestsFromModule(module)
                result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
                counts = {
                    "run": result.testsRun,
                    "failures": len(result.failures) + len(result.unexpectedSuccesses),
                    "errors": len(result.errors),
                    "skipped": len(result.skipped),
                }
            except BaseException as error:  # noqa: BLE001 — a file that cannot even load counts as one error
                stream.write(f"\n{path.name} : {error!r}\n")
            finally:
                late = app_context.close_parts(5.0)
                if late:
                    stream.write(f"\nthreads still running after the file: {', '.join(late)}\n")
                app_context.reset_parts()
    finally:
        os.environ.clear()
        os.environ.update(environ)
        os.chdir(cwd)
        sys.argv[:] = argv
        sys.path[:] = search
        for name in set(sys.modules) - modules_before:  # the test files and helpers, so the next file imports its own
            if _in_tests(
                sys.modules.get(name)
            ):  # Lutin and the standard library stay: their state is reset, not reloaded
                sys.modules.pop(name, None)
    return {"file": path.name, **counts, "duration": round(time.monotonic() - start, 2), "output": stream.getvalue()}


def main(paths):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    failed = False
    for path in paths:
        outcome = run_one(HERE / path if not Path(path).is_absolute() else path)
        failed = failed or outcome["failures"] or outcome["errors"] or not outcome["run"]
        print(json.dumps(outcome, ensure_ascii=False), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
