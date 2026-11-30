"""The relay: a paired machine runs a turn in one of the host's conversations (right "piloter"), plus the two upload routes it reaches.

Part of `lutin.server.Handler`; state and business functions stay in `core` (read as `_m.NAME` at every call).
"""

import re
import urllib.parse
import urllib.request

from .. import attachments
from .. import images as _images
from .. import machines as _machines
from ..i18n import t as _t


class RelayMixin:
    def _image(self):
        """An attached image: raw body (the type is recognised from the content), at most 8 MB."""
        if not self._authentifie():
            return self._envoyer(401, {"erreur": "authentification requise"})
        if not self._jeton_valide():
            return self._envoyer(403, {"erreur": "jeton invalide : recharge la page"})
        size = self._taille_corps()
        if size > _images.MAX_SIZE:
            return self._envoyer(
                413, {"erreur": _t("Image trop grosse ({} Mo au plus).").format(_images.MAX_SIZE // (1024 * 1024))}
            )
        try:
            return self._envoyer(200, {"id": _images.save(self.rfile.read(size))})
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})

    def _document(self):
        """An attached document or text file: raw body, name in the X-Nom header (URL-encoded), at most 20 MB.

        The text is extracted right away.
        """
        if not self._authentifie():
            return self._envoyer(401, {"erreur": "authentification requise"})
        if not self._jeton_valide():
            return self._envoyer(403, {"erreur": "jeton invalide : recharge la page"})
        size = self._taille_corps()
        if size > attachments.MAX_SIZE:
            return self._envoyer(
                413, {"erreur": _t("Fichier trop gros ({} Mo au plus).").format(attachments.MAX_SIZE // (1024 * 1024))}
            )
        try:
            conversation_id, name, caracteres = attachments.save(
                self.rfile.read(size), urllib.parse.unquote(self.headers.get("X-Nom") or "")
            )
            return self._envoyer(200, {"id": conversation_id, "nom": name, "caracteres": caracteres})
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})

    RELAIS_GET = re.compile(
        r"^/(api/conversation\?id=[0-9a-f]{8}|image/[A-Za-z0-9_.\-]{1,80}|piece/[A-Za-z0-9_.\-]{1,80}(\?nom=[^&\s]{0,300})?|fichier/[0-9a-f]{8}/[A-Za-z0-9_.\-]{1,80})$"
    )

    RELAIS_POST = (
        "/api/chat",
        "/api/arreter",
        "/api/approuver",
        "/api/annuler-tour",
        "/api/memoire-choix",
        "/api/image",
        "/api/document",
        "/api/renommer",
        "/api/epingler",
        "/api/supprimer",
    )

    def _relais(self, method):
        """This machine (the host) runs what a paired machine asks in one of ITS conversations.

        The whole turn, with its models, tools and add-ons; the files stay here.
        Right "piloter" (unchecked by default), node token, allow-list of paths; this machine's rules (folders,
        approvals) apply and nothing that changes access is reachable.
        """

        def refuse(code, corps):
            # A refusal without reading the body resets the connection on the caller's side: read it (bounded), then
            # drop it.
            if method == "POST":
                remaining = min(self._taille_corps(), 64 * 1024 * 1024)
                while remaining > 0:
                    chunk = self.rfile.read(min(remaining, 65536))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            return self._envoyer(code, corps)

        name = _machines.node_token_valid(self.headers.get("X-Noeud"))
        if not name:
            return refuse(401, {"erreur": "machine non autorisée"})
        if not _machines.node().get("piloter"):
            return refuse(
                403,
                {
                    "erreur": _t(
                        "Cette machine n'accepte pas de conversations pilotées à distance : son propriétaire doit cocher « Laisser les machines appairées mener des conversations ici » dans l'onglet Machines."
                    )
                },
            )
        inner_path = self.path[len("/api/noeud/relais") :]
        chemin = inner_path.split("?")[0]
        if not (self.RELAIS_GET.match(inner_path) if method == "GET" else chemin in self.RELAIS_POST):
            return refuse(404, {"erreur": "chemin inconnu"})
        if chemin == "/api/chat":
            _machines.log_event(f"conversation menée ici par {name}")
        self._via_relais, self.path = name, inner_path
        return self.do_GET() if method == "GET" else self.do_POST()
