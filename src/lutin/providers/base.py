"""What the online providers share: a fixed address, a key, and the models the person chose.

`models()` is asked every few seconds by the pages: the provider's list is read once an hour at most, by one thread, and
never before there is a key. It answers with the CHOSEN models only (a provider offers up to several hundred);
`catalogue()` gives them all, with what each one can do and costs.
"""

from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request

from .. import cut_calls, engine_capabilities, engines
from ..i18n import t as _t
from ..llamacpp_engine.config_file import read_config, section, section_to_write, write_config
from ..openai_engine import OpenAIEngine
from . import prices

LIST_TTL, FAILED_TTL = 3600, 60  # seconds a list, or the failure to read it, is kept
MODELS_MAX = 60  # chosen at once: they fill the menus
ANSWER_MAX = 16_000  # tokens of an answer without a setting of its own: the budget counts with the longest one
CHOSEN = "modeles"
FREE = "gratuit"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key is for this address: a redirection is a failure, never a way for it to go elsewhere."""

    def redirect_request(self, *_):
        return None


def model(ident, name="", context=0, output=0, capabilities=(), aliases=()):
    """One model as the providers' lists describe it. `capabilities`: None when the list does not say."""
    return {
        "id": ident,
        "name": name or ident,
        "context": int(context or 0),
        "output": int(output or 0),
        "capabilities": None if capabilities is None else sorted(set(capabilities)),
        "aliases": list(aliases),
    }


class OnlineEngine(OpenAIEngine):
    """A provider on the Internet. Subclasses say where it is and how to read its list."""

    online = bills = True
    base = ""  # its address, "/v1" or alike included
    key_page = ""  # where the person creates a key
    site = ""
    free_plan = False  # it gives keys that bill nothing, within limits of its own
    _opener = urllib.request.build_opener(_NoRedirect, *cut_calls.HANDLERS)

    def __init__(self):
        self._lock = threading.Lock()
        self._list = {"key": "", "until": 0.0, "models": [], "error": ""}

    # -- where, who
    def address(self):
        return self.base

    def config(self):
        return section(read_config(), self.id)

    def api_key(self):
        return str(self.config().get("cle") or "")

    def set_key(self, key):
        """Keep the key (encrypted, `secret_files.ENGINES`), or forget it when it is empty."""
        config = read_config()
        section_to_write(config, self.id)["cle"] = str(key or "").strip()
        write_config(config)
        self.forget_list()

    def is_free(self):
        """Did the person say that their key is on the free plan?"""
        return self.free_plan and self.config().get(FREE) is True

    def set_free(self, free):
        config = read_config()
        section_to_write(config, self.id)[FREE] = bool(free) and self.free_plan
        write_config(config)

    def forget_list(self):
        with self._lock:
            self._list = {"key": "", "until": 0.0, "models": [], "error": ""}

    def _open(self, request, timeout):
        if engines.CONTEXT["hors_ligne"]():
            raise urllib.error.URLError(_t("mode hors ligne : ce moteur distant n'est pas joint"))
        return self._opener.open(request, timeout=timeout)

    # -- its models
    def _read_list(self):
        """The models that chat, each made by `model()`. Raises OSError or ValueError."""
        raise NotImplementedError

    def _listed(self, wait=True):
        """The list kept, read again when it is too old. `wait` False: what is known now, without asking."""
        key = self.api_key()
        if not key:
            return {"models": [], "error": ""}
        with self._lock:
            if self._list["key"] == key and (not wait or time.monotonic() < self._list["until"]):
                return self._list
            if not wait:
                return {"models": [], "error": ""}
            known = self._list["models"] if self._list["key"] == key else []
            try:
                found, error, ttl = self._read_list(), "", LIST_TTL
            except (OSError, ValueError, AttributeError, TypeError, KeyError) as failure:
                found, error, ttl = known, self._explain(failure), FAILED_TTL
            self._list = {"key": key, "until": time.monotonic() + ttl, "models": found, "error": error}
            return self._list

    def _explain(self, failure):
        code = getattr(failure, "code", None)
        if isinstance(failure, urllib.error.HTTPError):
            failure.close()
        if code in (401, 403):
            return _t("{} refuse la clé : vérifie-la, ou crée-en une autre.").format(self.name)
        if code == 429:
            return _t("{} reçoit trop de demandes : réessaie dans un moment.").format(self.name)
        if code:
            return _t("{} a répondu par une erreur ({}).").format(self.name, code)
        if engines.CONTEXT["hors_ligne"]():
            return _t("Mode hors ligne : {} n'est pas joint.").format(self.name)
        return _t("{} ne répond pas.").format(self.name)

    def catalogue(self):
        """Every model that chats, with `price` (None: unknown) and `chosen`."""
        chosen = self.chosen()
        return [
            dict(entry, price=self.price(entry["id"]), chosen=entry["id"] in chosen)
            for entry in self._listed()["models"]
        ]

    def error(self):
        """Why the list could not be read, or ''."""
        return self._listed()["error"]

    def chosen(self):
        kept = self.config().get(CHOSEN)
        return [name for name in kept if isinstance(name, str)] if isinstance(kept, list) else []

    def choose(self, names):
        """Keep the models the person wants in the menus. ValueError when one is unknown or there are too many."""
        known = {entry["id"] for entry in self._listed()["models"]}
        if not isinstance(names, list) or any(not isinstance(name, str) or name not in known for name in names):
            raise ValueError(_t("Modèle inconnu chez {}.").format(self.name))
        if len(names) > MODELS_MAX:
            raise ValueError(_t("{} modèles au plus.").format(MODELS_MAX))
        config = read_config()
        section_to_write(config, self.id)[CHOSEN] = list(dict.fromkeys(names))
        write_config(config)

    def offers(self):
        """The chosen models with what is known of them now, without waiting for the provider."""
        found = ((name, self._entry(name, wait=False) or {}) for name in self.chosen())
        return [
            {
                "engine": self.id,
                "name": self.name,
                "model": name,
                "price": self.price(name),
                "capabilities": entry.get("capabilities"),
            }
            for name, entry in found
        ]

    def _entry(self, name, wait=True):
        return next((entry for entry in self._listed(wait)["models"] if entry["id"] == name), None)

    def price(self, model):
        if self.is_free():
            return prices.free()
        entry = self._entry(model, wait=False)
        return prices.of(self.id, model, entry["aliases"] if entry else ())

    # -- what Lutin asks of an engine
    def is_active(self):
        listed = self._listed()
        return bool(self.api_key() and listed["models"] and not listed["error"])

    def models(self):
        active = self.is_active()
        return {"actif": active, "installes": self.chosen() if active else [], "tailles": {}}

    def in_memory(self, model):
        """Nothing is loaded here."""
        return

    def model_capabilities(self, model):
        entry = self._entry(model)
        return None if entry is None or entry["capabilities"] is None else set(entry["capabilities"])

    def window_limit(self, model):
        entry = self._entry(model)
        return (entry or {}).get("context") or None

    def longest_answer(self, body):
        """The most tokens the answer to this request may have: what it asks for, else ANSWER_MAX, within the model's own."""
        asked = int((body.get("options") or {}).get("num_predict") or 0)
        limit = (self._entry(str(body.get("model") or "")) or {}).get("output") or 0
        wanted = asked if asked > 0 else ANSWER_MAX
        return min(wanted, limit) if limit else wanted

    def status(self):
        if not self.api_key():
            return {"installe": False, "actif": False, "version": "", "detail": _t("Ajoute une clé pour l'utiliser.")}
        active, chosen = self.is_active(), len(self.chosen())
        detail = self.error() or (
            _t("{} modèle(s) choisi(s).").format(chosen) if chosen else _t("Clé acceptée : choisis au moins un modèle.")
        )
        return {"installe": True, "actif": active, "version": "", "detail": detail}

    def actions(self):
        reason = _t("Sans objet : ce service est en ligne, il n'y a rien à installer.")
        return {action: {"possible": False, "raison": reason} for action in engines.ACTIONS}

    def grid(self):
        nothing = ("non", _t("Sans objet : ce service est en ligne, il n'y a rien à installer."))
        return {
            "discuter": ("natif", ""),
            "flux": ("natif", ""),
            "arret": ("natif", _t("La connexion est coupée : le service arrête de générer.")),
            "outils": ("natif", _t("Si le modèle les propose.")),
            "reflexion": ("adapte", _t("Si le modèle la montre.")),
            "vision": ("adapte", _t("Si le modèle lit les images.")),
            "embeddings": ("natif", ""),
            "plusieurs_modeles": ("natif", ""),
            "telechargement": nothing,
            "installation": nothing,
        }

    def loop_capabilities(self):
        return engine_capabilities.EngineCapabilities(
            tools=engine_capabilities.NATIVE,
            grammar=engine_capabilities.YES,
            slots=engine_capabilities.NO,
            prompt_cache=engine_capabilities.AUTOMATIC,
            embeddings=engine_capabilities.YES,
            token_counts=engine_capabilities.YES,
        )

    def downloadable(self):
        return {"possible": False, "raison": _t("Les modèles restent chez le service."), "genre": "aucun"}
