"""Lutin's HTTP server: the request handler (pages, JSON API, conversation stream).

`Handler` is assembled in `handler.py` from one mixin per route family (transport, guards, pages, node, relay, chat
stream). State and business functions stay in `core`; the modules reach them as `_m.NAME` (read at every call).
"""

from .handler import Handler

__all__ = ["Handler"]
