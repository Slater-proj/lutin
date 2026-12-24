"""Makes the package importable without installing it: `import context` at the top of each test file.

It also fixes the language of the tests: the expected messages are in French (the English-language test changes LUTIN_LANGUE
itself, for the length of one test)."""

import atexit
import contextlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

# The tests create temporary folders (mkdtemp) and never removed them: hundreds of folders, gigabytes on the disk.
# The ones a test creates are removed at the end of its process.
_CREATED = []
_mkdtemp = tempfile.mkdtemp


def _mkdtemp_tracked(*args, **kwargs):
    folder = _mkdtemp(*args, **kwargs)
    _CREATED.append(folder)
    return folder


tempfile.mkdtemp = _mkdtemp_tracked


def _remove_created():
    # Windows refuses to delete an open file: the database first
    if store := sys.modules.get("lutin.store"):
        with contextlib.suppress(Exception):
            store.close()
    for folder in _CREATED:
        shutil.rmtree(folder, ignore_errors=True)


atexit.register(_remove_created)

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
os.environ["LUTIN_LANGUE"] = "fr"
# Guard: during the tests, nothing writes to the real Windows registry and nothing installs a real program
# (see alimentation.RegistreWindows, ollama_client.installer_windows).
os.environ["LUTIN_TESTS"] = "1"

# Hermetic tests: the result must not depend on what is installed on the machine that runs them. A developer machine usually has a real Ollama
# (a server on 127.0.0.1:11434, an executable on the PATH, OLLAMA_MODELS pointing at its models); the CI has none, so tests passed there and failed here.
# A test that needs an Ollama starts a fake one and sets OLLAMA_URL itself (after this import, by assignment).
os.environ.setdefault("OLLAMA_URL", "http://127.0.0.1:9")  # port 9 (discard): nothing answers
os.environ.pop("OLLAMA_MODELS", None)
os.environ["PATH"] = os.pathsep.join(
    d
    for d in os.environ.get("PATH", "").split(os.pathsep)
    if d and not any((Path(d) / name).is_file() for name in ("ollama", "ollama.exe"))
)
