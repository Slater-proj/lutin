"""This Lutin lends its engine to another machine (see lutin.machines): the /api/noeud/* routes that a node token opens.

Part of `lutin.server.Handler`; state and business functions stay in `core` (read as `_m.NAME` at every call).
"""

import json
import threading
import time
from typing import ClassVar

from .. import access, engines, managed_models, power
from .. import core as _m
from .. import machines as _machines


class NodeMixin:
    _catalogue_colibri = staticmethod(
        lambda engine, installes, query: managed_models.colibri_catalog(engine, installes, query)
    )

    def _noeud_etat(self):
        if not _machines.node_token_valid(self.headers.get("X-Noeud")):
            return self._envoyer(401, {"erreur": "machine non autorisée"})
        engine = engines.by_id(_m.settings().get("moteur") or engines.OLLAMA)
        return self._envoyer(
            200,
            _machines.node_state(
                engine,
                engine.modeles(),
                self.request.getsockname()[0],
                _machines.node_load(bool(_m.ACTIVE_TURNS), self.NOEUD_ACTIFS["n"]),
                _machines.node_token_valid(self.headers.get("X-Noeud")) or "",
            ),
        )

    def _noeud_appairer(self, data):
        if not _m.PIN_LIMITER.autoriser(self.client_address[0]):
            return self._envoyer(429, {"erreur": "Trop d'essais : attends une minute."})
        try:
            return self._envoyer(
                200, _machines.node_exchange(data.get("code"), data.get("nom"), self.request.getsockname()[0])
            )
        except ValueError as error:
            return self._envoyer(403, {"erreur": str(error)})

    def _noeud_eteindre(self, data):
        name = _machines.node_token_valid(self.headers.get("X-Noeud"))
        if not name:
            return self._envoyer(401, {"erreur": "machine non autorisée"})
        if not _machines.node().get("extinction"):
            return self._envoyer(403, {"erreur": "l'extinction à distance n'est pas autorisée sur cette machine"})
        if data.get("annuler"):
            return self._envoyer(200, {"annulee": power.cancel_shutdown(_machines.log_event)})
        try:
            return self._envoyer(200, {"dans_s": power.schedule_shutdown(name, journaliser=_machines.log_event)})
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})

    def _noeud_maj(self):
        if not _machines.node_token_valid(self.headers.get("X-Noeud")):
            return self._envoyer(401, {"erreur": "machine non autorisée"})
        if not _machines.node().get("maj"):
            return self._envoyer(403, {"erreur": "la mise à jour à distance n'est pas autorisée sur cette machine"})
        try:
            _machines.log_event("mise à jour demandée par une machine appairée")
            return self._envoyer(200, {"ok": True, "maj": access.update()})
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})

    # The machine routes reached with a node token (everything under /api/noeud/ except pairing and the relay).
    NOEUD_JETON_REQUIS = (
        "/api/noeud/chat",
        "/api/noeud/partage",
        "/api/noeud/capacites",
        "/api/noeud/eteindre",
        "/api/noeud/maj",
        "/api/noeud/demande",
    )

    # At most two machine requests at a time: a single graphics card.
    NOEUD_PLACES = threading.BoundedSemaphore(2)

    # Requests from other machines in progress here (shown in the node state).
    NOEUD_ACTIFS: ClassVar[dict] = {"n": 0}

    # A request from another machine lets the user of THIS machine go first: at most this wait before going anyway.
    ATTENTE_LOCAL_S = 120

    def _laisser_passer_l_utilisateur_local(self):
        """The engine is shared: if someone uses Lutin on this machine, the other machine's request waits for the end
        of their turn (at most ATTENTE_LOCAL_S), then goes. The owner of the graphics card goes first."""
        deadline = time.monotonic() + self.ATTENTE_LOCAL_S
        while _m.ACTIVE_TURNS and time.monotonic() < deadline:
            time.sleep(0.5)

    def _noeud_chat(self, data):
        if not _machines.node_token_valid(self.headers.get("X-Noeud")):
            return self._envoyer(401, {"erreur": "machine non autorisée"})
        try:
            corps = _machines.allowed_body(data.get("corps"))
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})
        # The engine of THIS machine: never another machine (no chain).
        engine = engines.by_id(_m.settings().get("moteur") or engines.OLLAMA)
        if corps["model"] not in engine.modeles()["installes"]:
            return self._envoyer(404, {"erreur": "modèle absent de cette machine"})
        if not self.NOEUD_PLACES.acquire(blocking=False):
            return self._envoyer(429, {"erreur": "cette machine répond déjà à d'autres demandes"})
        self.NOEUD_ACTIFS["n"] += 1
        try:
            if not corps.get("stream"):
                self._laisser_passer_l_utilisateur_local()
                return self._envoyer(200, engine.chat(corps, 900))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                self._laisser_passer_l_utilisateur_local()
                with engine.chat_flux(corps, 900) as flux:
                    for stream_event in flux:
                        self.wfile.write(json.dumps(stream_event, ensure_ascii=False).encode("utf-8") + b"\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionError, OSError):
                # The other machine hung up (Stop): leaving the "with" closes the engine, which stops generating.
                pass
            except ValueError as error:
                try:
                    self.wfile.write(json.dumps({"error": str(error)}, ensure_ascii=False).encode("utf-8") + b"\n")
                except OSError:
                    pass
        finally:
            self.NOEUD_ACTIFS["n"] = max(0, self.NOEUD_ACTIFS["n"] - 1)
            self.NOEUD_PLACES.release()
