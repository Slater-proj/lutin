"""The temporary folders a test creates (`mkdtemp`) are removed at the end of its process: import this before the first one.

They were never removed: hundreds of folders, gigabytes on the disk."""

import atexit
import contextlib
import shutil
import sys
import tempfile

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
