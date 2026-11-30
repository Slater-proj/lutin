"""A stand-in for `lutin.core` that imports it on first use.

`core` imports a few modules (`storage`, `health`, `notifications`) to re-export their names, and those modules read
the state held by `core` (`_m.DATA`, `_m.settings()`...). A module-level `from . import core as _m` in them makes
`import lutin.storage` as the very first import fail with a circular `ImportError`. They bind `_m` to this proxy
instead: attribute reads reach `core` at call time, exactly as before, and nothing is imported at module load.
"""

import importlib


def _core():
    """The `lutin.core` module (imported on the first call)."""
    return importlib.import_module(".core", __package__)


class CoreProxy:
    """Reads (`_m.NAME`) are forwarded to `lutin.core`, imported when the first one happens."""

    def __getattr__(self, name):
        return getattr(_core(), name)

    # Writes and deletions reach `core` too, so `patch.object(module._m, "NAME", ...)` patches the real state exactly as it
    # did when `_m` was the module itself.
    def __setattr__(self, name, value):
        setattr(_core(), name, value)

    def __delattr__(self, name):
        delattr(_core(), name)


lazy_core = CoreProxy()
