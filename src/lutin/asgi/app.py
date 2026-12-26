"""The application: Starlette, one middleware in front, the handlers of `lutin.server` behind.

`Admission` applies `lutin.server.admission.decide` to every request: the host name, the origin and the right its address
declares, before the body is kept and before any handler. The endpoint takes from it what was decided, and fails without
it: there is no way around the middleware, and nothing behind it decides again.
"""

from anyio import to_thread
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Mount

from ..server import admission
from .adapter import adapted


class Admission:
    """ASGI middleware: decides on the headers, answers the refusals, reads the body of what it lets in."""

    def __init__(self, app, handler_class):
        self.app, self.exchange_class = app, adapted(handler_class)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        exchange = self.exchange_class(scope, receive, send)
        try:
            # In a thread: the right to configure reads a file, a session may write one.
            admitted = await to_thread.run_sync(self._decide, exchange)
            if admitted is None:
                await exchange.finish()
                return
            await exchange.read_ahead(admitted.limit)
        except (ConnectionError, TimeoutError):
            return  # the caller left before the end of its request, or stopped sending it: no one waits for an answer
        scope["lutin.exchange"], scope["lutin.admitted"] = exchange, admitted
        await self.app(scope, receive, send)

    @staticmethod
    def _decide(exchange):
        """What was decided, None when `exchange` already holds the answer of the refusal."""
        if not hasattr(exchange, "do_" + exchange.command):
            exchange.send_error(501, f"Unsupported method ({exchange.command!r})")
            return None
        decision = admission.decide(exchange, exchange.command)
        if isinstance(decision, admission.Answer):
            decision.send(exchange)
            return None
        return decision


async def handlers(scope, receive, send):
    """The handlers of `lutin.server`, for a request the middleware let in (`KeyError` for any other)."""
    exchange, admitted = scope["lutin.exchange"], scope["lutin.admitted"]
    await exchange.run(lambda: exchange._answer(exchange.command, admitted))


def application(handler_class):
    """The ASGI application that answers with `handler_class` (`lutin.server.Handler`)."""
    return Starlette(routes=[Mount("/", app=handlers)], middleware=[Middleware(Admission, handler_class=handler_class)])
