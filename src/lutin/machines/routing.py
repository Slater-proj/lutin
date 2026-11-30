"""Routing a request to another machine.

The models of the paired machines (to choose them like local ones), and the engine that sends a request to the chosen
machine when it is operational, else lets the local engine answer, silently.
"""

import json
import threading
import time
import urllib.error

from ..i18n import t as _t
from . import client, probing
from .node import allowed_body
from .probing import _recent, _sync_done, report_failure
from .registry import find, read
from .state import LAST_STATE, LOCK, REMOTE_CAPABILITIES, REMOTES


def _refresh_remotes():
    """Probe every paired machine and rebuild the list of their models."""
    entries = []
    previous = {entry["id"]: entry for entry in REMOTES["v"]}
    for m in read():
        result = probing.probe(m, "")
        # A machine that is off keeps its last list (greyed out in the choice).
        models = list(result.get("modeles") or []) or list((previous.get(m["id"]) or {}).get("modeles") or [])
        if models:
            entries.append({"id": m["id"], "nom": m["nom"], "etat": result["etat"], "modeles": models})
    with LOCK:
        REMOTES.update(t=time.monotonic(), v=entries, en_cours=False)
    _sync_done("modeles", [m["id"] for m in read()])


def remote_models(attente=False):
    """Return the models of the paired machines that answer: [{id, nom, etat, modeles}].

    What is kept in memory is returned at once (the page must never wait for a machine that is off); an update starts in
    the background when the last one is older than 15 s. `attente=True` (tests) does it in place.
    """
    if not read():
        return []
    probing.watch(attente)
    with LOCK:
        stale = time.monotonic() - REMOTES["t"] > 15
        start = stale and not REMOTES["en_cours"]
        if start:
            REMOTES["en_cours"] = True
    if start:
        if attente:
            _refresh_remotes()
        else:

            def work():
                try:
                    _refresh_remotes()
                except Exception:  # noqa: BLE001
                    with LOCK:
                        REMOTES["en_cours"] = False

            threading.Thread(target=work, daemon=True, name="machines-modeles").start()
    # A machine that does not answer is no longer offered.
    ids = {m["id"] for m in read() if LAST_STATE.get(m["id"]) == "operationnel" and _recent(m["id"])}
    return [dict(entry) for entry in REMOTES["v"] if entry["id"] in ids]


def remote_model(reglages, installes_locaux):
    """Return the machine that holds the chosen model when it exists ONLY there (settings `machine` + `modele`), else None."""
    machine_id = str((reglages or {}).get("machine") or "")
    model = str((reglages or {}).get("modele") or "")
    if not machine_id or not model or model in (installes_locaux or []):
        return None
    machine = find(machine_id)
    if machine is None:
        return None
    cached = next((entry for entry in REMOTES["v"] if entry["id"] == machine_id), None)
    return machine if cached is None or model in cached["modeles"] else None


class NodeStream:
    """The events of a streamed answer from a node (one JSON line per event, in Ollama's format).

    Closing it closes the connection: the node stops generating.
    """

    def __init__(self, reponse):
        self.reponse = reponse

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            self.reponse.close()
        except OSError:
            pass
        return False

    def __iter__(self):
        for raw in self.reponse:
            line = raw.decode("utf-8", "replace").strip() if isinstance(raw, (bytes, bytearray)) else str(raw).strip()
            if line:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


class Routing:
    """The local engine, with a machine placed in front of it.

    The request goes to the machine IF it is operational for this model; otherwise (or if it fails before the first
    answer) the local engine answers, silently. Everything else (installed models, memory, installation...) stays that of
    this Lutin.
    """

    def __init__(self, local, machine, ouvrir=None):
        self.local, self.machine, self.ouvrir = local, machine, ouvrir

    def __getattr__(self, nom):
        return getattr(self.local, nom)

    def _is_local_model(self, model):
        try:
            return model in self.local.models().get("installes", [])
        except Exception:  # noqa: BLE001
            return True

    def model_capabilities(self, model):
        """Return the capabilities of the model: the local engine's if it has it, else those the remote machine declares.

        The remote ones are kept 5 minutes.
        """
        if self._is_local_model(model):
            return self.local.model_capabilities(model)
        key = (self.machine["id"], model)
        cached = REMOTE_CAPABILITIES.get(key)
        if cached and time.monotonic() - cached[0] < 300:
            return cached[1]
        try:
            reply = client._json(self.machine, "/api/noeud/capacites", {"modele": model}, ouvrir=self.ouvrir)
            caps = set(reply["capacites"]) if isinstance(reply.get("capacites"), list) else None
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            return None
        REMOTE_CAPABILITIES[key] = (time.monotonic(), caps)
        return caps

    def _fallback(self, body):
        """Let the local engine answer in place of the machine, silently.

        Except when the model exists only on the machine: a clear error beats a "model not found" from the local engine.
        """
        model = body.get("model", "")
        known_there = next(
            (entry for entry in REMOTES["v"] if entry["id"] == self.machine["id"] and model in entry["modeles"]), None
        )
        if known_there is not None and not self._is_local_model(model):
            raise ValueError(
                _t(
                    "Le modèle « {} » n'existe que sur la machine « {} », qui ne répond pas pour l'instant (éteinte, hors réseau ou Lutin arrêté). Réveille-la dans l'onglet Machines, ou choisis un modèle de cette machine-ci."
                ).format(model, self.machine.get("nom", "?"))
            )

    def _busy(self, body):
        """The machine is busy (too many requests at once): the engine here answers if it has the model, else say to retry.

        Never "unreachable".
        """
        model = body.get("model", "")
        if not self._is_local_model(model):
            raise ValueError(
                _t("La machine « {} » répond déjà à d'autres demandes : réessaie dans un instant.").format(
                    self.machine.get("nom", "?")
                )
            )

    def _open_node(self, body, delai):
        if probing.probe(self.machine, body.get("model", ""), self.ouvrir)["etat"] != "operationnel":
            self._fallback(body)
            return None
        try:
            # The node answers at once (state checked just before) but may wait for its engine: its own user, a model to
            # load. So the timeout is the request's, not 30 s.
            return client.request(
                self.machine, "/api/noeud/chat", {"corps": allowed_body(body)}, delai=delai, ouvrir=self.ouvrir
            )
        except urllib.error.HTTPError as error:
            error.close()
            # The machine is already answering other requests: it is not down.
            if error.code == 429:
                self._busy(body)
                return None
            report_failure(self.machine, body.get("model", ""))
            self._fallback(body)
            return None
        except (urllib.error.URLError, OSError, ValueError):
            report_failure(self.machine, body.get("model", ""))
            self._fallback(body)
            # Silent fallback.
            return None

    def chat(self, body, timeout=60):
        """Answer a chat request in one piece: by the node when it is operational, else by the local engine."""
        reply = self._open_node(dict(body, stream=False), timeout)
        if reply is None:
            return self.local.chat(body, timeout)
        try:
            with reply:
                return json.loads(reply.read(20_000_000).decode("utf-8", "replace") or "{}")
        except (urllib.error.URLError, OSError, ValueError):
            report_failure(self.machine, body.get("model", ""))
            return self.local.chat(body, timeout)

    def chat_stream(self, body, timeout=900):
        """Answer a chat request as a stream: from the node when it is operational, else from the local engine."""
        reply = self._open_node(dict(body, stream=True), timeout)
        if reply is None:
            return self.local.chat_stream(body, timeout)
        return NodeStream(reply)


def route(local, reglages, ouvrir=None):
    """Return the engine to use for this request: `local`, or `local` behind the machine chosen in the settings.

    A machine removed from the registry is ignored.
    """
    machine_id = str((reglages or {}).get("machine") or "")
    if not machine_id:
        return local
    machine = find(machine_id)
    return Routing(local, machine, ouvrir) if machine else local
