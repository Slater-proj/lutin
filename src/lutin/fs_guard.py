"""Checks on file system paths that need nothing from the rest of Lutin (V2 SECURITY-004).

Links and Windows junctions, Windows device and stream names, special files (devices, named pipes, sockets), a relative
path kept inside a folder, and what a walk of a folder leaves out. `tools.paths`, the walks of the file tools,
`ephemeral`, `trash` and `snapshots` use them.
"""

import os
import stat
from pathlib import Path

# Windows opens a device, not a file, for these names, whatever the extension ("nul.txt") and the trailing spaces.
_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{kind}{digit}" for kind in ("COM", "LPT") for digit in "123456789\u00b9\u00b2\u00b3"
}


def reserved_name(part):
    """True for a name Windows does not keep as a file name: a device (`CON`, `nul.txt`, `COM1`...), an alternate data
    stream (`file.txt:hidden`), or a name ending with a dot or a space (Windows drops them, so it names another file)."""
    part = str(part)
    if ":" in part or (part not in (".", "..") and part != part.rstrip(". ")):
        return True
    return part.split(".")[0].rstrip(" ").upper() in _DEVICES


def is_special(path):
    """True for a device, a named pipe or a socket (reading a pipe waits forever; a device is not a file). A missing
    path, a file or a folder is not special."""
    try:
        mode = os.stat(path).st_mode
    except (OSError, ValueError):
        return False
    return stat.S_ISCHR(mode) or stat.S_ISBLK(mode) or stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)


def is_junction(path):
    """True for a Windows junction (a link to a folder that is not a symbolic link)."""
    try:
        return Path(path).is_junction()
    except AttributeError:  # Python before 3.12; the attribute exists on Windows only, where junctions are
        return bool(os.path.isdir(path) and getattr(os.lstat(path), "st_file_attributes", 0) & 0x400)
    except OSError:
        return False


def is_link(path):
    """A symbolic link or a Windows junction."""
    try:
        return Path(path).is_symlink() or (os.name == "nt" and is_junction(path))
    except OSError:
        return False


def within(path, root):
    """True when `path` (resolved) is `root` or under it."""
    try:
        path, root = Path(path).resolve(), Path(root).resolve()
    except (OSError, RuntimeError):
        return False
    return path == root or root in path.parents


def inside(root, relative):
    """The path of `relative` inside `root`, or None when it leaves it: `..`, an absolute path, a drive, or a link or a
    junction anywhere on the way (the last part included)."""
    relative = str(relative or "")
    if not relative or Path(relative).is_absolute() or relative.startswith(("/", "\\")) or ":" in relative:
        return None
    parts = Path(relative).parts
    if any(part in ("..", "") for part in parts):
        return None
    current = Path(root)
    for part in parts:
        current = current / part
        if is_link(current):
            return None
    resolved = current.resolve()
    return resolved if Path(root).resolve() in resolved.parents else None


def skipped_in_walk(path, root):
    """What a walk of `root` leaves out: a folder that is a link or a junction (it can lead out of `root`, or back up
    into a loop), a file link whose target is outside `root`, and special files (reading a pipe waits forever)."""
    path = Path(path)
    if is_link(path):
        if path.is_dir():
            return True
        return not within(path, root) or is_special(path)
    return os.name != "nt" and is_special(path)  # Windows has no pipe nor device in a folder
