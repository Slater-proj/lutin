"""Start Lutin's demonstration MCP server from the source tree, for the tests that play a catalogue entry.

A catalogue server gets the minimal environment of `child_env` (V2 F-7): it no longer inherits a `PYTHONPATH` that the
test would set in Lutin's own environment. In an installed Lutin `python -m lutin.mcp_demo` finds the package; in the
source tree this launcher puts `src` first on the import path, then runs the server as `python -m` would.
"""

import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "src"))
runpy.run_module("lutin.mcp_demo", run_name="__main__", alter_sys=True)
