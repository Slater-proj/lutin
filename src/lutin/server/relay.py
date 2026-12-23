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
from . import admission

RELAY_PREFIX = "/api/noeud/relais"


class RelayMixin:
    def _image(self):
        """An attached image: raw body (the type is recognised from the content), at most 8 MB."""
        size = self._body_size()
        if size > _images.MAX_SIZE:
            return self._send(
                413, {"erreur": _t("Image trop grosse ({} Mo au plus).").format(_images.MAX_SIZE // (1024 * 1024))}
            )
        try:
            return self._send(200, {"id": _images.save(self.rfile.read(size))})
        except ValueError as error:
            return self._send(400, {"erreur": str(error)})

    def _document(self):
        """An attached document or text file: raw body, name in the X-Nom header (URL-encoded), at most 20 MB.

        The text is extracted right away.
        """
        size = self._body_size()
        if size > attachments.MAX_SIZE:
            return self._send(
                413, {"erreur": _t("Fichier trop gros ({} Mo au plus).").format(attachments.MAX_SIZE // (1024 * 1024))}
            )
        try:
            conversation_id, name, caracteres = attachments.save(
                self.rfile.read(size), urllib.parse.unquote(self.headers.get("X-Nom") or "")
            )
            return self._send(200, {"id": conversation_id, "nom": name, "caracteres": caracteres})
        except ValueError as error:
            return self._send(400, {"erreur": str(error)})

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

    def _lead_refusal(self, method):
        """Why a paired machine may not lead a conversation here, or None (called by `admission.decide`).

        Right "piloter" (unchecked by default) and a closed list of paths: nothing that changes access is reachable.
        """
        if not _machines.node().get("piloter"):
            return admission.Answer(
                403,
                {
                    "erreur": _t(
                        "Cette machine n'accepte pas de conversations pilotées à distance : son propriétaire doit cocher « Laisser les machines appairées mener des conversations ici » dans l'Modèles › Autres machines."
                    )
                },
            )
        inner_path = self.path[len(RELAY_PREFIX) :]
        known = self.RELAIS_GET.match(inner_path) if method == "GET" else inner_path.split("?")[0] in self.RELAIS_POST
        return None if known else admission.Answer(404, {"erreur": "chemin inconnu"})

    def _relay(self, method):
        """This machine (the host) runs what a paired machine asks in one of ITS conversations.

        The whole turn, with its models, tools and add-ons; the files stay here. This machine's rules (folders,
        approvals) apply.
        """
        self._via_relais, self.path = self._machine, self.path[len(RELAY_PREFIX) :]
        if self.path.split("?")[0] == "/api/chat":
            _machines.log_event(f"conversation menée ici par {self._via_relais}")
        return self._answer_get() if method == "GET" else self._answer_post()
