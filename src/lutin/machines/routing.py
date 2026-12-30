"""Routing a request to another machine.

The models of the paired machines (to choose them like local ones), and the engine that sends a request to the chosen
machine when it is operational, else lets the local engine answer, silently. A team worker (ADR 0028, gap G-4) asks
for `fallback=False`: it never gets another engine than the one it was given, the call fails with `MachineLost`.
"""

import json
import threading
import time
import urllib.error

from .. import engines, gate, outbound_log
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


def remote_models(wait=False):
    """Return the models of the paired machines that answer: [{id, nom, etat, modeles}].

    What is kept in memory is returned at once (the page must never wait for a machine that is off); an update starts in
    the background when the last one is older than 15 s. `wait=True` (tests) does it in place.
    """
    if not read():
        return []
    probing.watch(wait)
    with LOCK:
        stale = time.monotonic() - REMOTES["t"] > 15
        start = stale and not REMOTES["en_cours"]
        if start:
            REMOTES["en_cours"] = True
    if start:
        if wait:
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


def remote_model(settings, installes_locaux):
    """Return the machine that holds the chosen model when it exists ONLY there (settings `machine` + `modele`), else None."""
    machine_id = str((settings or {}).get("machine") or "")
    model = str((settings or {}).get("modele") or "")
    if not machine_id or not model or model in (installes_locaux or []):
        return None
    machine = find(machine_id)
    if machine is None:
        return None
    cached = next((entry for entry in REMOTES["v"] if entry["id"] == machine_id), None)
    return machine if cached is None or model in cached["modeles"] else None


class MachineLost(Exception):
    """The paired machine meant for this request did not answer, and the local engine was not allowed to take its place
    (`Routing(..., fallback=False)`). `reason` is `unreachable` (not operational, a failed request or a dropped answer) or
    `busy` (it answers other requests)."""

    def __init__(self, machine, model, reason="unreachable"):
        super().__init__(f"{machine} / {model}: {reason}")
        self.machine, self.model, self.reason = machine, model, reason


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
        return engines.until_done(self._events())

    def _events(self):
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

    routes = True  # the gate hands it the request, and it comes back to the gate for the machine or the engine here

    def __init__(self, local, machine, opener=None, fallback=True, on_lost=None):
        self.local, self.machine, self.ouvrir = local, machine, opener
        self.fallback = fallback  # False: a request is never answered by the local engine in place of the machine
        self.on_lost = on_lost  # called with machine, model and reason (keywords) before MachineLost is raised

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
            reply = client._json(self.machine, "/api/noeud/capacites", {"modele": model}, opener=self.ouvrir)
            caps = set(reply["capacites"]) if isinstance(reply.get("capacites"), list) else None
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            return None
        REMOTE_CAPABILITIES[key] = (time.monotonic(), caps)
        return caps

    def _lost(self, body, reason):
        """No fallback allowed (a team worker): say so, then fail the call."""
        model = body.get("model", "")
        name = self.machine.get("nom", "?")
        if self.on_lost is not None:
            self.on_lost(machine=name, model=model, reason=reason)
        raise MachineLost(name, model, reason)

    def _fallback(self, body):
        """Let the local engine answer in place of the machine, silently.

        Except when the model exists only on the machine: a clear error beats a "model not found" from the local engine.
        """
        if not self.fallback:
            self._lost(body, "unreachable")
        model = body.get("model", "")
        known_there = next(
            (entry for entry in REMOTES["v"] if entry["id"] == self.machine["id"] and model in entry["modeles"]), None
        )
        if known_there is not None and not self._is_local_model(model):
            raise ValueError(
                _t(
                    "Le modèle « {} » n'existe que sur la machine « {} », qui ne répond pas pour l'instant (éteinte, hors réseau ou Lutin arrêté). Réveille-la dans Machines › Machines appairées, ou choisis un modèle de cette machine-ci."
                ).format(model, self.machine.get("nom", "?"))
            )

    def _busy(self, body):
        """The machine is busy (too many requests at once): the engine here answers if it has the model, else say to retry.

        Never "unreachable".
        """
        if not self.fallback:
            self._lost(body, "busy")
        model = body.get("model", "")
        if not self._is_local_model(model):
            raise ValueError(
                _t("La machine « {} » répond déjà à d'autres demandes : réessaie dans un instant.").format(
                    self.machine.get("nom", "?")
                )
            )

    def _open_node(self, body, timeout):
        if probing.probe(self.machine, body.get("model", ""), self.ouvrir)["etat"] != "operationnel":
            self._fallback(body)
            return None
        try:
            # The node answers at once (state checked just before) but may wait for its engine: its own user, a model to
            # load. So the timeout is the request's, not 30 s.
            sent = allowed_body(body)
            return gate.paired(
                self.machine,
                sent,
                lambda: client.request(
                    self.machine, "/api/noeud/chat", {"corps": sent}, timeout=timeout, opener=self.ouvrir
                ),
            )
        except gate.Refused:
            raise  # a refusal is not a failure of the machine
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
            return gate.chat(self.local, body, timeout, gate.routed_origin())
        reply, send = reply
        try:
            with reply:
                answer = json.loads(reply.read(20_000_000).decode("utf-8", "replace") or "{}")
            send.end(outbound_log.DONE, answer)
            return answer
        except (urllib.error.URLError, OSError, ValueError):
            send.end(outbound_log.FAILED)
            report_failure(self.machine, body.get("model", ""))
            if not self.fallback:
                self._lost(body, "unreachable")
            return gate.chat(self.local, body, timeout, gate.routed_origin())

    def chat_stream(self, body, timeout=900):
        """Answer a chat request as a stream: from the node when it is operational, else from the local engine."""
        reply = self._open_node(dict(body, stream=True), timeout)
        if reply is None:
            return gate.chat_stream(self.local, body, timeout, gate.routed_origin())
        reply, send = reply
        return gate.logged(NodeStream(reply), send)


def route(local, settings, opener=None, fallback=True, on_lost=None):
    """Return the engine to use for this request: `local`, or `local` behind the machine chosen in the settings.

    A machine removed from the registry is ignored. `fallback=False` is for a team worker (ADR 0028, gap G-4).
    """
    machine_id = str((settings or {}).get("machine") or "")
    if not machine_id:
        return local
    machine = find(machine_id)
    return Routing(local, machine, opener, fallback, on_lost) if machine else local
