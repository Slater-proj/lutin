"""The pages served to the browser: the sign-in page, the new interface under /app/ and the phone files (manifest, icons).

Part of `lutin.server.Handler`; state and business functions stay in `core` (read as `_m.NAME` at every call).
"""

import re

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import i18n as _i18n
from .. import web_app as _web_app
from ..i18n import t as _t


class PagesMixin:
    def _login_page(self):
        page = _m.LOGIN_PAGE
        if _i18n.language() != "fr":
            for sentence in _m.LOGIN_PAGE_TEXTS:
                page = page.replace(sentence, _t(sentence))
            page = page.replace('<html lang="fr">', f'<html lang="{_i18n.language()}">')
        return self._send(200, page, "text/html; charset=utf-8")

    def _new_interface(self, path):
        """`/app/`: the page built from `frontend/` and its files (lutin.web_app).

        Nothing is served without a session; the page receives the token as the old one did.
        """
        remaining = path[len(_web_app.PREFIX) :]
        if remaining.startswith("assets/"):
            if not self._is_authenticated():
                return self._send(401, {"erreur": "authentification requise"})
            file_data = _web_app.asset(remaining[len("assets/") :])
            if file_data is None:
                return self._send(404, {"erreur": "introuvable"})
            return self._send(200, file_data[0], file_data[1], {"Cache-Control": _web_app.ASSET_CACHE})
        # The isolated frame that draws the diagrams (ADR 0011): its own policy, no token or session inside.
        if remaining == _web_app.DIAGRAM:
            if not self._is_authenticated():
                return self._send(401, {"erreur": "authentification requise"})
            frame = _web_app.diagram_page()
            if frame is None:
                return self._send(404, {"erreur": "introuvable"})
            return self._send(200, frame[0], "text/html; charset=utf-8", {"Content-Security-Policy": frame[1]})
        if remaining not in ("", "index.html"):
            return self._send(404, {"erreur": "introuvable"})
        if not self._is_authenticated():
            return self._login_page()
        page = _web_app.page(_m.TOKEN, _m.VERSION, _i18n.language())
        if page is None:
            return self._send(404, _web_app.NOT_BUILT, "text/html; charset=utf-8")
        return self._send(200, page, "text/html; charset=utf-8", {"Content-Security-Policy": _web_app.CSP})

    def _pwa_static(self, path):
        """Manifest and icons for "Add to home screen" (phone).

        The icons are drawn by the server: no image file to supply.
        """
        if path == "/manifest.webmanifest":
            manifest = {
                "name": "Lutin",
                "short_name": "Lutin",
                "description": "Assistant IA local",
                "start_url": "/",
                "scope": "/",
                "display": "standalone",
                "background_color": "#0b0f14",
                "theme_color": "#0b0f14",
                "icons": [
                    {"src": "/icone-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                    {"src": "/icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                ],
            }
            return self._send(200, manifest, "application/manifest+json; charset=utf-8")
        if path in ("/icone.svg", "/logo.svg"):
            return self._send(200, _m.ICONE_SVG, "image/svg+xml; charset=utf-8")
        return self._send(200, _m.icon_png(int(re.search(r"(\d+)", path).group(1))), "image/png")
