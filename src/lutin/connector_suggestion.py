"""The model suggests a connector, the person decides.

When a task needs something Lutin can plug in (GitHub, a database, a notes app...), the model may call the tool
`suggerer_connecteur` with the id of a connector of the catalogue and a short reason. Nothing is installed, nothing is
contacted and no file is touched: the call only records that the page should show a card (name, what it needs, the
reason) with a button that opens the usual set-up in the store (Extensions > Store > Connectors). That set-up asks for the
values, tries the connector and allows its read-only tools first, exactly as when the person comes to the store by
themselves.

What the model is told back says so, so that it neither claims the connector is plugged in nor insists.
"""

from . import mcp_catalog
from .i18n import t as _t

TOOL = "suggerer_connecteur"
KEY = (
    "suggestions_connecteurs"  # in the context of a turn: the ids already suggested, so that one is not suggested twice
)


def ids():
    """The ids of the catalogue, in its order: what the tool description lists (a test keeps both equal)."""
    return [entry["id"] for entry in mcp_catalog.load()]


def suggest(connector, ctx, error):
    """The answer given back to the model. `error` is the exception raised for a bad call (the caller's ToolError)."""
    connector = str(connector or "").strip()
    known = {entry["id"]: entry for entry in mcp_catalog.entries()}
    if connector not in known:
        raise error(_t("Connecteur inconnu. Ceux du catalogue : {}.").format(", ".join(known)))
    entry = known[connector]
    if entry["installe"]:
        return _t("« {} » est déjà branché : utilise ses outils s'ils sont autorisés.").format(entry["nom"])
    already = ctx.setdefault(KEY, set())
    if connector in already:
        return _t("« {} » a déjà été proposé pendant ce tour : n'insiste pas.").format(entry["nom"])
    already.add(connector)
    return _t(
        "Proposition montrée à l'utilisateur : « {} ». Il décide dans Extensions > Boutique > Connecteurs ; rien n'est installé. "
        "Continue sans ce connecteur et ne dis pas qu'il est branché."
    ).format(entry["nom"])
