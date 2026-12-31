"""The ASGI server of Lutin (ADR 0054): Starlette and uvicorn, and nowhere else in the code.

`adapter` gives a request to the handlers of `lutin.server` as the connection they expect; `app` is the application and
its middleware; `server` listens. The rest of Lutin knows only `server.LutinServer`, built like the server of 2.x it
replaces, so another ASGI server can take its place without touching a handler.
"""
