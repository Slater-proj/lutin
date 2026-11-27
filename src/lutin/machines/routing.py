"""Routing a request to another machine: the models of the paired machines (to choose them like local ones) and the
engine that sends a request to the chosen machine when it is operational, else lets the local engine answer, silently."""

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
    liste = []
    avant = {d["id"]: d for d in REMOTES["v"]}
    for m in read():
        r = probing.probe(m, "")
        modeles = list(r.get("modeles") or []) or list(
            (avant.get(m["id"]) or {}).get("modeles") or []
        )  # une machine éteinte garde sa dernière liste (grisée dans le choix)
        if modeles:
            liste.append({"id": m["id"], "nom": m["nom"], "etat": r["etat"], "modeles": modeles})
    with LOCK:
        REMOTES.update(t=time.monotonic(), v=liste, en_cours=False)
    _sync_done("modeles", [m["id"] for m in read()])


def remote_models(attente=False):
    """Les modèles des machines appairées qui répondent : [{id, nom, etat, modeles}]. Ce qui est gardé en mémoire est rendu tout de suite (la page ne doit jamais attendre une machine éteinte) ;
    une mise à jour part en arrière-plan quand la dernière date de plus de 15 s. `attente=True` (tests) la fait sur place."""
    if not read():
        return []
    probing.watch(attente)
    with LOCK:
        vieux = time.monotonic() - REMOTES["t"] > 15
        lancer = vieux and not REMOTES["en_cours"]
        if lancer:
            REMOTES["en_cours"] = True
    if lancer:
        if attente:
            _refresh_remotes()
        else:

            def travail():
                try:
                    _refresh_remotes()
                except Exception:  # noqa: BLE001
                    with LOCK:
                        REMOTES["en_cours"] = False

            threading.Thread(target=travail, daemon=True, name="machines-modeles").start()
    ids = {
        m["id"] for m in read() if LAST_STATE.get(m["id"]) == "operationnel" and _recent(m["id"])
    }  # une machine qui ne répond pas n'est plus proposée
    return [dict(d) for d in REMOTES["v"] if d["id"] in ids]


def remote_model(reglages, installes_locaux):
    """La machine qui porte le modèle choisi quand celui-ci n'existe QUE là-bas (réglages `machine` + `modele`), sinon None."""
    ident = str((reglages or {}).get("machine") or "")
    modele = str((reglages or {}).get("modele") or "")
    if not ident or not modele or modele in (installes_locaux or []):
        return None
    m = find(ident)
    if m is None:
        return None
    gardee = next((d for d in REMOTES["v"] if d["id"] == ident), None)
    return m if gardee is None or modele in gardee["modeles"] else None


class NodeStream:
    """Les évènements d'une réponse en flux d'un nœud (une ligne JSON par évènement, au format d'Ollama). Fermer ferme la connexion : le nœud arrête de générer."""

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
        for brut in self.reponse:
            ligne = (
                brut.decode("utf-8", "replace").strip() if isinstance(brut, (bytes, bytearray)) else str(brut).strip()
            )
            if ligne:
                try:
                    yield json.loads(ligne)
                except ValueError:
                    continue


class Routing:
    """Le moteur local, devant lequel se place une machine : la demande part vers la machine SI elle est opérationnelle pour ce modèle, sinon (ou si elle échoue avant la première réponse) le moteur local répond, en silence.
    Tout le reste (modèles installés, mémoire, installation…) reste celui de ce Lutin."""

    def __init__(self, local, machine, ouvrir=None):
        self.local, self.machine, self.ouvrir = local, machine, ouvrir

    def __getattr__(self, nom):
        return getattr(self.local, nom)

    def _modele_local(self, modele):
        try:
            return modele in self.local.modeles().get("installes", [])
        except Exception:  # noqa: BLE001
            return True

    def capacites(self, modele):
        """Les capacités du modèle : celles du moteur local s'il l'a, sinon celles que la machine distante déclare (gardées 5 minutes)."""
        if self._modele_local(modele):
            return self.local.capacites(modele)
        cle = (self.machine["id"], modele)
        gardee = REMOTE_CAPABILITIES.get(cle)
        if gardee and time.monotonic() - gardee[0] < 300:
            return gardee[1]
        try:
            rep = client._json(self.machine, "/api/noeud/capacites", {"modele": modele}, ouvrir=self.ouvrir)
            caps = set(rep["capacites"]) if isinstance(rep.get("capacites"), list) else None
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            return None
        REMOTE_CAPABILITIES[cle] = (time.monotonic(), caps)
        return caps

    def _repli(self, corps):
        """Le moteur local répond à la place de la machine, en silence — sauf si le modèle n'existe que sur la machine : une erreur claire vaut mieux qu'un « modèle introuvable » du moteur local."""
        modele = corps.get("model", "")
        connu_la_bas = next((d for d in REMOTES["v"] if d["id"] == self.machine["id"] and modele in d["modeles"]), None)
        if connu_la_bas is not None and not self._modele_local(modele):
            raise ValueError(
                _t(
                    "Le modèle « {} » n'existe que sur la machine « {} », qui ne répond pas pour l'instant (éteinte, hors réseau ou Lutin arrêté). Réveille-la dans l'onglet Machines, ou choisis un modèle de cette machine-ci."
                ).format(modele, self.machine.get("nom", "?"))
            )

    def _occupee(self, corps):
        """La machine est occupée (trop de demandes à la fois) : le moteur d'ici répond si le modèle y est, sinon on dit de réessayer — jamais « injoignable »."""
        modele = corps.get("model", "")
        if not self._modele_local(modele):
            raise ValueError(
                _t("La machine « {} » répond déjà à d'autres demandes : réessaie dans un instant.").format(
                    self.machine.get("nom", "?")
                )
            )

    def _ouvrir_noeud(self, corps, delai):
        if probing.probe(self.machine, corps.get("model", ""), self.ouvrir)["etat"] != "operationnel":
            self._repli(corps)
            return None
        try:
            # Le nœud répond tout de suite (état vérifié juste avant) mais peut attendre son moteur : son propre utilisateur, un modèle à charger. Le délai est donc celui de la demande, pas 30 s.
            return client.request(
                self.machine, "/api/noeud/chat", {"corps": allowed_body(corps)}, delai=delai, ouvrir=self.ouvrir
            )
        except urllib.error.HTTPError as e:
            if e.code == 429:  # la machine répond déjà à d'autres demandes : elle n'est pas en panne
                self._occupee(corps)
                return None
            report_failure(self.machine, corps.get("model", ""))
            self._repli(corps)
            return None
        except (urllib.error.URLError, OSError, ValueError):
            report_failure(self.machine, corps.get("model", ""))
            self._repli(corps)
            return None  # repli silencieux

    def chat(self, corps, delai=60):
        rep = self._ouvrir_noeud(dict(corps, stream=False), delai)
        if rep is None:
            return self.local.chat(corps, delai)
        try:
            with rep:
                return json.loads(rep.read(20_000_000).decode("utf-8", "replace") or "{}")
        except (urllib.error.URLError, OSError, ValueError):
            report_failure(self.machine, corps.get("model", ""))
            return self.local.chat(corps, delai)

    def chat_flux(self, corps, delai=900):
        rep = self._ouvrir_noeud(dict(corps, stream=True), delai)
        if rep is None:
            return self.local.chat_flux(corps, delai)
        return NodeStream(rep)


def route(local, reglages, ouvrir=None):
    """Le moteur à utiliser pour cette demande : `local`, ou `local` derrière la machine choisie dans les réglages (`machine`). Une machine retirée du registre est ignorée."""
    ident = str((reglages or {}).get("machine") or "")
    if not ident:
        return local
    m = find(ident)
    return Routing(local, m, ouvrir) if m else local
