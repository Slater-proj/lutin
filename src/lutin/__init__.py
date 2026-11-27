"""Lutin: a local AI assistant, simple to install, which picks the models that fit your machine.

Importing the package has side effects, in this order: the environment variable names are mapped (`environment.apply`),
then the console is hidden on Windows (`no_console.enable`), then an optional process trace starts. They run before
anything else reads the environment or launches a program, which is why the imports below are late (E402).
"""

import re
from importlib.metadata import PackageNotFoundError, distributions, version

NAME = "Lutin"


def _numbers(text):
    """Parses the leading `major.minor.patch` of a version string; `(0, 0, 0)` when it cannot be read."""
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(n) for n in m.groups()) if m else (0, 0, 0)


def installed_version():
    """The installed version of Lutin: the highest of the metadata found.

    An update written over an existing folder (Windows installer, copy) can leave the metadata of an old version next
    to the new one. Taking the first one found would then show the old version while the new code runs.
    """
    try:
        versions = [d.version for d in distributions(name="lutin") if d.version]
    except Exception:  # noqa: BLE001 - never blocks start-up
        versions = []
    if versions:
        return max(versions, key=_numbers)
    return version("lutin")


try:
    # Installed: the version comes from the git tags (see pyproject.toml).
    __version__ = installed_version()
except PackageNotFoundError:
    # Run from the sources, without installation (tests, development).
    __version__ = "0.0.0+source"

from . import environment  # noqa: E402

# The English variable names (LUTIN_ROOT...) fill the original ones (LUTIN_RACINE...) before anything reads them.
environment.apply()

from . import no_console  # noqa: E402

# Windows without a console (notification-area icon): no program Lutin launches opens a black window.
no_console.enable()

import os  # noqa: E402

# Debugging a window that flashes: each program Lutin launches is noted in the given file.
if os.environ.get("LUTIN_TRACE_PROCESSUS"):
    no_console.start_trace(os.environ["LUTIN_TRACE_PROCESSUS"])
