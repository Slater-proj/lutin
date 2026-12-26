"""The exact list of Lutin's dependencies, shipped inside its wheel (`data/requirements.txt`, ADR 0053).

pip would otherwise choose the newest version of each dependency on the day of the installation. Every way to install or
update Lutin reads this list from the new wheel and installs it with `--require-hashes` before replacing Lutin: a
dependency that is missing or altered leaves the version in place untouched.
"""

import re
import sys
import zipfile
from pathlib import Path

IN_THE_WHEEL = "lutin/data/requirements.txt"


def of_wheel(wheel):
    """The text of the list inside `wheel`, or "" when there is none to install (older version, address, empty list)."""
    if not str(wheel).endswith(".whl") or not Path(wheel).is_file():
        return ""
    try:
        with zipfile.ZipFile(wheel) as archive:
            text = archive.read(IN_THE_WHEEL).decode("utf-8")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return ""
    return text if any(line.strip() and not line.lstrip().startswith("#") for line in text.splitlines()) else ""


def python_too_old(wheel, running=None):
    """The version of Python the wheel asks for ("3.14") when the one running Lutin is older, or "". pip refuses the wheel
    too, but in words that say nothing of what to do."""
    try:
        with zipfile.ZipFile(wheel) as archive:
            name = next(one for one in archive.namelist() if one.endswith(".dist-info/METADATA"))
            text = archive.read(name).decode("utf-8", "replace")
    except (OSError, KeyError, StopIteration, zipfile.BadZipFile):
        return ""
    found = re.search(r"^Requires-Python:.*?>=\s*(\d+)\.(\d+)", text, re.MULTILINE)
    if not found or tuple(running or sys.version_info[:2]) >= (int(found.group(1)), int(found.group(2))):
        return ""
    return f"{found.group(1)}.{found.group(2)}"


def install_command(file):
    """The pip command that installs the list written in `file`: these versions, these files, never a source archive."""
    return [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--quiet",
        "--require-hashes",
        "--only-binary",
        ":all:",
        "-r",
        str(file),
    ]
