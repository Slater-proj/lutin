"""GET /openapi: the OpenAPI 3.1 description of `/api/v1`, made from the route table at each call (ADR 0054).

Nothing is written twice: the address, the right and the body come from `@route`, the words from the docstring of the
handler. What the table does not know is not invented: the fields of a body or of an answer are in the description of the
route, not in a schema.
"""

from __future__ import annotations

import inspect
import re

from .. import __version__, security
from . import routing
from .routing import CONFIGURATOR, LOCAL, PREFIX, PUBLIC, READ, SESSION, WITH_BODY, route

__all__ = ["describe_api"]

ASKS = {
    PUBLIC: "Open to any caller.",
    SESSION: "Asks a session and the page token.",
    READ: "Asks a session, without the page token: a browser tag may fetch it.",
    CONFIGURATOR: "Asks a session, the page token, and the right to configure Lutin.",
    LOCAL: "Asks the page token, from the machine Lutin runs on.",
}
SECURITY = {PUBLIC: [], READ: [{"session": []}]}
ERROR = {"$ref": "#/components/responses/Error"}


def _operation(entry):
    """What OpenAPI says of one route."""
    words = inspect.getdoc(entry.handler) or ""
    area = entry.handler.__module__.rpartition(".")[2]
    operation = {
        "operationId": f"{area}.{entry.handler.__name__}",
        "tags": [area.replace("_", " ")],
        "summary": re.split(r"(?<=[.:])\s", " ".join(words.split()), maxsplit=1)[0][:160],
        "description": f"{words}\n\n{ASKS[entry.right]}".strip(),
        "security": SECURITY.get(entry.right, [{"session": [], "page_token": []}]),
        "x-lutin-right": entry.right,
        "responses": {"2XX": {"description": "Done: see the description."}, "default": ERROR},
    }
    names = re.findall(r"\{(\w+)\}", entry.template)
    if names:
        operation["parameters"] = [
            {"name": name, "in": "path", "required": True, "schema": {"type": "string"}} for name in names
        ]
    if entry.raw:
        content = {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}
        operation["requestBody"] = {"required": True, "content": content, "x-lutin-max-bytes": entry.limit}
    elif entry.method in WITH_BODY:
        content = {"application/json": {"schema": {"type": "object"}}}
        operation["requestBody"] = {"content": content, "x-lutin-max-bytes": routing.BODY_MAX}
    return operation


def document():
    """The whole description, a dict ready for JSON."""
    paths = {}
    for entry in sorted(routing.ROUTES, key=lambda r: (r.template, r.method)):
        paths.setdefault(PREFIX + entry.template, {})[entry.method.lower()] = _operation(entry)
    text = {"type": "string"}
    shape = {
        "type": "object",
        "required": ["error"],
        "properties": {
            "error": {
                "type": "object",
                "required": ["code", "message"],
                "properties": {"code": text, "message": text},
            }
        },
    }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Lutin",
            "version": __version__,
            "description": "The API of the interface. A refusal carries a code for programs and a message for people.",
        },
        "paths": paths,
        "components": {
            "securitySchemes": {
                "session": {
                    "type": "apiKey",
                    "in": "cookie",
                    "name": security.NAME_COOKIE,
                    "description": "Given by pairing; not asked when only this machine can reach Lutin.",
                },
                "page_token": {"type": "apiKey", "in": "header", "name": "X-Token"},
            },
            "schemas": {"Error": shape},
            "responses": {
                "Error": {
                    "description": "Refused or failed.",
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
                }
            },
        },
    }


@route("GET", "/openapi", SESSION)
def describe_api(request):
    """This description: every route, the right it asks and the body it takes, in OpenAPI 3.1."""
    return document()
