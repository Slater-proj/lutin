"""Importing a module of `lutin` as the first import must work, whatever it needs of `core`.

Each module is imported in a fresh interpreter (`python -I`): inside one process the first import decides which cycle
is met, so only a subprocess per module tells the truth. Hermetic: the data folders are temporary.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"

# The modules that import `core` (which imports them back): they failed with a circular ImportError when imported first.
FIRST_IMPORTS = ("storage", "health", "web_search", "observatory", "notifications", "core", "tools", "change_review")
# The gate, its policy and the engines need one another.
FIRST_IMPORTS += ("gate", "outbound", "outbound_policy", "providers", "llamacpp_engine", "speech")


class ImportedFirst(unittest.TestCase):
    def import_first(self, module):
        with tempfile.TemporaryDirectory(prefix="lutin-import-") as folder:
            env = {
                **os.environ,
                "LUTIN_RACINE": str(Path(folder) / "projet"),
                "LUTIN_DONNEES": str(Path(folder) / "donnees"),
                "LUTIN_MEMOIRE": str(Path(folder) / "memoire"),
                "LUTIN_SANS_DEMARRAGE": "1",
                "LUTIN_SANS_GARDE": "1",
                "LUTIN_TESTS": "1",
            }
            code = f"import sys; sys.path.insert(0, {str(SRC)!r}); import lutin.{module}"
            return subprocess.run(
                [sys.executable, "-B", "-I", "-c", code],
                capture_output=True,
                text=True,
                env=env,
                timeout=120,
                check=False,
            )

    def test_each_module_imports_first_without_a_circular_import(self):
        for module in FIRST_IMPORTS:
            with self.subTest(module=module):
                result = self.import_first(module)
                self.assertEqual(result.returncode, 0, result.stderr[-600:])


if __name__ == "__main__":
    unittest.main()
