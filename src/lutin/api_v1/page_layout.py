"""/api/v1/layout: the width of the panels of the interface, kept for each device (`lutin.page_layout`)."""

from __future__ import annotations

from .. import page_layout as _layout
from ..i18n import t as _t
from .routing import SESSION, ApiError, route


def _view(widths):
    return {"widths": widths, "bounds": {name: list(bounds) for name, bounds in _layout.PANELS.items()}}


@route("GET", "/layout", SESSION)
def page_layout(request):
    """`{widths: {panel: pixels}, bounds: {panel: [narrowest, widest]}}` for the device that asks: only the panels it
    resized."""
    return _view(_layout.of_device(_layout.device_of(request.handler)))


@route("PATCH", "/layout", SESSION)
def change_page_layout(request):
    """`{"list": 320}` keeps this width for the device that asks; null gives the usual one back. 400 for an unknown panel or
    a width out of its bounds."""
    try:
        return _view(_layout.change(_layout.device_of(request.handler), request.body))
    except ValueError:
        raise ApiError(400, "invalid_request", _t("Panneau ou largeur hors des limites.")) from None
