"""The Ollama engine: its HTTP API (JSON requests, streamed answers, keep-alive), the capabilities it announces, its
state and the path of its program."""

from pathlib import Path
from .. import llamacpp_engine
from .. import engines
from .. import engine_capabilities
from .. import ollama_client
from .. import offline
from ..i18n import t as _t
import json
import os
import shutil
import sys
import tempfile
import urllib.request
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .. import app_context as _context
from .. import message_order
from . import prompts
from .. import model_info

# Model -> capabilities announced by Ollama ("tools", "thinking"...), kept in memory.
CAPABILITIES = {}
# Model -> True when it thinks whatever it is asked (`model_info.always_thinks`), read in the same answer.
ALWAYS_THINKS = {}
# Model -> True when its template reads how long to think (gpt-oss: low, medium, high), read in the same answer.
THINK_LEVELS = {}
# What only llama.cpp knows: Ollama would warn about it at each request.
NOT_OLLAMA = ("dry_multiplier", "xtc_probability")
# The models Ollama only relays: they run on its cloud, not on this machine (same answer).
RELAYED = set()


def ollama_capabilities(model):
    """What the model can do according to Ollama (/api/show).

    None if Ollama does not say (old version) or does not answer.
    """
    if model in CAPABILITIES:
        return CAPABILITIES[model]
    try:
        show = agent.ollama_json("/api/show", {"model": model}, 5)
        caps = show.get("capabilities")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if isinstance(caps, list):
        CAPABILITIES[model] = set(caps)
        ALWAYS_THINKS[model] = model_info.always_thinks(show)
        THINK_LEVELS[model] = "ThinkLevel" in str(show.get("template") or "")
        if show.get("remote_host") or show.get("remote_model"):
            RELAYED.add(model)
        return CAPABILITIES[model]
    return None


def keep_alive_duration():
    """How long Ollama keeps the model in memory after an answer.

    With "Unload the model when ComfyUI generates", it can be kept for a long time (no 30 s to 2 min reload between two
    questions): the monitoring unloads it by itself as soon as ComfyUI needs the card. Otherwise, Ollama's own setting
    (5 minutes).
    """
    r = _m.settings()
    if r.get("garde_min") is not None:
        # Set by hand: 0 = unloaded as soon as the answer ends.
        return "{}m".format(r["garde_min"])
    return "30m" if r.get("liberer_si_comfy", True) else None


def with_keep_alive(body):
    """Add the model keep-alive duration to a /api/chat request (otherwise Ollama resets its default 5-minute delay
    with every request)."""
    keep_alive = keep_alive_duration() if isinstance(body, dict) and "keep_alive" not in body else None
    return dict(body, keep_alive=keep_alive) if keep_alive else body


def as_it_thinks(body):
    """The request the model can hold: asked not to think, one that always does would write its reflection as the answer.
    How long to think (`effort`) goes to a model that has levels; another would refuse it, or think as usual."""
    model = body.get("model")
    if body.get("messages") and prompts.needs_order(model):
        body = dict(body, messages=message_order.in_order(body["messages"]))
    options = body.get("options") or {}
    if any(name in options for name in NOT_OLLAMA):
        body = dict(body, options={name: value for name, value in options.items() if name not in NOT_OLLAMA})
    if "effort" in body:
        effort = body["effort"]
        body = {name: value for name, value in body.items() if name != "effort"}
        if body.get("think") and ollama_capabilities(model) and THINK_LEVELS.get(model):
            return dict(body, think=effort)
    asked = body.get("think") is False and not body.get("format") and "thinking" in (ollama_capabilities(model) or ())
    return model_info.with_room_to_think(body) if asked and ALWAYS_THINKS.get(model) else body


def ollama_json(path, body=None, timeout=8):
    """Send a JSON request to the Ollama API and return the decoded JSON answer."""
    if path in ("/api/chat", "/api/generate"):
        body = with_keep_alive(body)
    else:
        from .. import local_ports

        # A read (list, state): a stopped local Ollama is known in 0.25 s, not 2 s on Windows.
        local_ports.check(_m.OLLAMA)
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(_m.OLLAMA + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def ps_ollama(name):
    """Is the model in memory, and how much of it is on the graphics card? (None = not loaded or Ollama silent)"""
    try:
        for m in agent.ollama_json("/api/ps", None, 3).get("models", []):
            if m.get("name") == name or m.get("model") == name:
                return {"taille": m.get("size") or 0, "vram": m.get("size_vram") or 0}
    except (urllib.error.URLError, OSError, ValueError):
        pass
    return None


class _OllamaStream:
    """The events of a streamed Ollama answer (one JSON line per event).

    Closing the context manager closes the connection: Ollama stops generating.
    """

    def __init__(self, response):
        # `reponse` is read by name in engines.InterruptibleStream.
        self.reponse = response

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.reponse.close()
        return False

    def __iter__(self):
        return engines.until_done(self._events())

    def _events(self):
        for raw in self.reponse:
            try:
                yield json.loads(raw.decode("utf-8"))
            except ValueError:
                continue


class OllamaEngine(engines.Engine):
    """Ollama: Lutin's original engine.

    It wraps the functions of this module (ollama_json, ollama_state, ollama_capabilities, ps_ollama): nothing that
    worked changes.
    """

    id = engines.OLLAMA
    name = "Ollama"
    kind = "ollama"
    manages_models = True

    @property
    def description(self):
        return _t(
            "Le moteur installé et géré par Lutin : modèles téléchargés depuis la bibliothèque d'Ollama, réglages de vitesse et de mémoire."
        )

    @property
    def strengths(self):
        return (
            _t(
                "Le plus simple : un clic pour télécharger un modèle de sa bibliothèque, qui garde plusieurs modèles prêts."
            ),
            _t("Décharge tout seul un modèle inutilisé et en recharge un autre à la demande."),
            _t("Lutin sait le régler (cœurs, mémoire, contexte) et en mesurer la vitesse."),
        )

    @property
    def weaknesses(self):
        return (
            _t("Un peu moins rapide que llama.cpp utilisé directement, surtout avec les modèles à experts."),
            _t("Reçoit les nouveaux modèles et les optimisations avec un peu de retard."),
            _t("Un service de plus qui tourne en arrière-plan."),
        )

    def config(self):
        return llamacpp_engine.read_config().get(self.id, {})

    def server_installed(self):
        return ollama_path()

    def default_folder(self):
        if os.name == "nt":
            from .. import docker_engines

            # A folder was chosen for all engines: Ollama installs there too (ollama subfolder).
            chosen = docker_engines.setting_folder_engines()
            if chosen:
                return Path(chosen) / "ollama"
        base = os.environ.get("LOCALAPPDATA")
        return Path(base) / "Programs" / "Ollama" if base and os.name == "nt" else None

    def install_folder(self):
        """The folder passed to the Ollama installer (Windows).

        The one chosen for Ollama alone, else the engines folder if one was chosen, else Ollama's usual location
        (None).
        """
        own = self.config().get("dossier")
        if own:
            return own
        from .. import docker_engines

        return str(self.default_folder()) if os.name == "nt" and docker_engines.setting_folder_engines() else None

    def folder_info(self):
        """As for llama.cpp: where it installs and where its models are.

        Where it installs is chosen before the installation, on Windows only (the Ollama installer accepts a folder);
        its models are set in the Models tab.
        """
        exe = ollama_path()
        default = self.default_folder()
        chosen = self.config().get("dossier")
        current = Path(exe).parent if exe else (Path(chosen) if chosen else default)
        if os.environ.get("LUTIN_DOCKER"):
            from .. import docker_engines

            default = docker_engines.ollama_folder()
            current = Path(exe).parent.parent if exe and default and str(default) in exe else (default or current)
        models = __import__("lutin.locations", fromlist=["x"]).models_folder()
        return {
            "actuel": str(current or ""),
            "propose": "",
            "defaut": str(default or ""),
            "personnalise": bool(chosen),
            "libre_go": {
                "actuel": llamacpp_engine.free_space(current),
                "propose": None,
                "defaut": llamacpp_engine.free_space(default),
            },
            "installe": exe is not None,
            "modifiable": os.name == "nt" and not os.environ.get("LUTIN_DOCKER"),
            "modeles": {"actuel": str(models), "libre_go": llamacpp_engine.free_space(models), "modifiable": False},
        }

    def _remember_models_folder(self):
        """The folder where Ollama keeps its models BEFORE an installation, if it holds models.

        An installation (or a reinstallation) can make it fall back to the empty default folder.
        """
        try:
            from .. import locations

            folder = locations.models_folder()
            if (Path(folder) / "manifests").is_dir():
                locations.remember_seen_folder(folder)
                return str(folder)
        except (OSError, ValueError):
            pass
        return ""

    def _restore_models_folder(self, folder):
        """After the installation: the same models folder is put back (Lutin's configuration + the user variable), if
        it was not Ollama's default folder."""
        if not folder or Path(folder) == Path.home() / ".ollama" / "models":
            return
        try:
            from .. import locations

            locations.set_models_folder(folder)
        except (OSError, ValueError) as error:
            _m.log_event(f"Dossier des modèles d'Ollama non rétabli après l'installation ({error!r}).")

    def status(self):
        active = ollama_state()["actif"]
        installed = bool(ollama_path()) or active
        return {
            "installe": installed,
            "actif": active,
            "version": "",
            "mode": "gere",
            "detail": _t("Ollama répond.")
            if active
            else (_t("Installé, mais arrêté.") if installed else _t("Pas installé.")),
        }

    def actions(self):
        if os.environ.get("LUTIN_DOCKER"):
            from .. import docker_engines

            status = self.status()
            return docker_engines.actions_ollama(status["installe"], status["actif"], offline.is_active())
        status = self.status()
        offline_mode = offline.is_active()
        not_installed, already = _t("Pas installé."), _t("Déjà installé.")
        start = {
            "possible": status["installe"] and not status["actif"],
            "raison": _t("Démarre Ollama.") if status["installe"] else not_installed,
        }
        stop = {
            "possible": status["actif"],
            "raison": _t("Arrête Ollama et libère la mémoire.") if status["actif"] else _t("Il n'est pas démarré."),
        }
        if os.name == "nt":
            uninstaller = ollama_client.windows_uninstaller()
            kept = _t("Tes modèles téléchargés sont gardés.")
            update = {
                "possible": status["installe"] and not offline_mode,
                "raison": _t(
                    "Installe la dernière version par-dessus l'actuelle (sans désinstaller) ; tes modèles, leur dossier et tes réglages sont gardés."
                )
                if status["installe"]
                else not_installed,
            }
            if offline_mode:
                update["raison"] = _t("Hors ligne : aucun téléchargement.")
            return {
                "mettre_a_jour": update,
                "installer": {
                    "possible": not status["installe"] and not offline_mode,
                    "raison": (
                        _t("Hors ligne : aucun téléchargement.")
                        if offline_mode
                        else _t(
                            "Télécharge l'installateur officiel, vérifie sa signature et l'installe pour toi (sans droits administrateur)."
                        )
                    )
                    if not status["installe"]
                    else already,
                },
                "desinstaller": {
                    "possible": status["installe"] and uninstaller is not None,
                    "raison": _t("Désinstalle Ollama. ") + kept
                    if uninstaller
                    else (
                        not_installed
                        if not status["installe"]
                        else _t("Désinstalleur introuvable : utilise « Applications installées » de Windows.")
                    ),
                },
                "reinstaller": {
                    "possible": status["installe"] and uninstaller is not None and not offline_mode,
                    "raison": _t("Désinstalle puis réinstalle la dernière version. ") + kept
                    if status["installe"]
                    else not_installed,
                },
                "demarrer": start,
                "arreter": stop,
            }
        if sys.platform == "darwin":
            install_hint = _t("Télécharge Ollama sur https://ollama.com/download, puis ouvre-le.")
            remove_hint = _t("Glisse l'application Ollama dans la corbeille.")
        else:
            install_hint = _t(
                "Sous Linux, l'installation demande les droits administrateur : lance dans un terminal « {} »."
            ).format(ollama_client.COMMAND_LINUX)
            remove_hint = _t(
                "Sous Linux, la désinstallation demande les droits administrateur : suis la procédure de https://docs.ollama.com/linux#uninstall."
            )
        return {
            "mettre_a_jour": {
                "possible": False,
                "raison": _t("Relance la commande d'installation dans un terminal.")
                if status["installe"]
                else not_installed,
            },
            "installer": {"possible": False, "raison": already if status["installe"] else install_hint},
            "desinstaller": {"possible": False, "raison": remove_hint if status["installe"] else not_installed},
            "reinstaller": {
                "possible": False,
                "raison": _t("Relance la commande d'installation dans un terminal.")
                if status["installe"]
                else not_installed,
            },
            "demarrer": start,
            "arreter": stop,
        }

    def perform(self, action, progress):
        info = self.actions().get(action) or {}
        if not info.get("possible"):
            raise ValueError(info.get("raison") or _t("Action impossible avec ce moteur."))
        if os.environ.get("LUTIN_DOCKER"):
            from .. import docker_engines

            try:
                gpus = getattr(engines.CONTEXT["profil"](), "gpus", None) or []
                docker_engines.do_ollama(
                    action,
                    progress,
                    lambda: ollama_state()["actif"],
                    rocm=any(getattr(g, "fabricant", "") == "amd" for g in gpus),
                )
            finally:
                CAPABILITIES.clear()
            return
        cache = Path(tempfile.gettempdir()) / "lutin-ollama"
        models_folder = (
            self._remember_models_folder() if action in ("mettre_a_jour", "reinstaller", "installer") else ""
        )
        try:
            if action == "demarrer":
                progress(_t("Démarrage d'Ollama…"), 0, 0)
                _m.start_ollama()
            elif action == "arreter":
                _m.stop_ollama()
            elif action == "mettre_a_jour":
                progress(_t("Arrêt d'Ollama…"), 0, 0)
                _m.stop_ollama()
                # On top of the existing install: the same folder, nothing is uninstalled.
                ollama_client.install_windows(cache, progress)
                self._restore_models_folder(models_folder)
                _m.start_ollama()
            elif action in ("desinstaller", "reinstaller"):
                progress(_t("Arrêt d'Ollama…"), 0, 0)
                _m.stop_ollama()
                progress(_t("Désinstallation…"), 0, 0)
                ollama_client.uninstall_windows()
                if action == "reinstaller":
                    ollama_client.install_windows(cache, progress, dossier=self.install_folder())
                    self._restore_models_folder(models_folder)
                    _m.start_ollama()
            elif action == "installer":
                ollama_client.install_windows(cache, progress, dossier=self.install_folder())
                self._restore_models_folder(models_folder)
                _m.start_ollama()
        except ollama_client.OllamaError as error:
            raise ValueError(str(error)) from error
        CAPABILITIES.clear()

    def downloadable(self):
        if offline.is_active():
            return {"possible": False, "raison": _t("Hors ligne : aucun téléchargement."), "genre": "bibliotheque"}
        return {
            "possible": True,
            "raison": _t("La bibliothèque d'Ollama : un clic par modèle."),
            "genre": "bibliotheque",
        }

    def delete_model(self, name):
        return agent.delete_model(name)

    def is_active(self):
        return ollama_state()["actif"]

    def models(self):
        return ollama_state()

    def model_capabilities(self, model):
        return ollama_capabilities(model)

    def in_memory(self, model):
        return ps_ollama(model)

    def load_is_known(self):
        return True

    def loop_capabilities(self):
        # Ollama reads and writes tool calls itself, keeps the start of a request by itself, accepts a JSON schema
        # ("format"), has no room reserved per conversation; a model too big for the card spills onto the processor
        # instead of failing; and Lutin knows how to start it.
        # Ollama >= 0.30 launches llama-server, whose `--fit` places the experts; before that, it splits by layers.
        return engine_capabilities.EngineCapabilities(
            tools=engine_capabilities.NATIVE,
            grammar=engine_capabilities.YES,
            slots=engine_capabilities.NO,
            prompt_cache=engine_capabilities.AUTOMATIC,
            embeddings=engine_capabilities.YES,
            token_counts=engine_capabilities.YES,
            starts_on_demand=True,
            spills_to_cpu=True,
            experts_in_ram=True,
        )

    def start_on_demand(self):
        return _m.start_ollama()

    def grid(self):
        native = ("natif", "")
        return {
            "discuter": native,
            "flux": native,
            "arret": native,
            "outils": native,
            "reflexion": native,
            "vision": native,
            "embeddings": native,
            "plusieurs_modeles": (
                "natif",
                _t("Ollama garde plusieurs modèles en mémoire et décharge les plus anciens."),
            ),
            "telechargement": native,
            "installation": native,
        }

    def embeddings(self, model, texts, timeout=60):
        body = json.dumps({"model": model, "input": [str(t) for t in texts]}).encode("utf-8")
        req = urllib.request.Request(_m.OLLAMA + "/api/embed", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        vectors = data.get("embeddings")
        if (
            not isinstance(vectors, list)
            or len(vectors) != len(texts)
            or not all(isinstance(v, list) and v for v in vectors)
        ):
            raise ValueError(_t("Réponse d'embeddings inattendue."))
        return vectors

    def hears(self, model):
        """Ollama announces "audio" for a model that hears. One that runs on its cloud is left out: a recording stays here."""
        if str(model).rpartition(":")[2].endswith("cloud"):
            return False
        return "audio" in (ollama_capabilities(model) or ()) and model not in RELAYED

    def transcribe(self, data, kind, model, context=0, timeout=600):
        """`/v1/audio/transcriptions` of Ollama: WAV only (docs.ollama.com/api/audio-transcriptions). Its documentation has no
        recording in a chat: `audio_in_chat` stays false, and an attached recording is written down instead."""
        from ..openai_engine import form

        body, content_type = form({"model": model, "response_format": "json"}, data, kind)
        req = urllib.request.Request(
            _m.OLLAMA + "/v1/audio/transcriptions", data=body, headers={"Content-Type": content_type}
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            said = json.loads(r.read().decode("utf-8"))
        return str(said.get("text") or "") if isinstance(said, dict) else ""

    def destination(self):
        return _m.OLLAMA

    def goes_on(self, model):
        """A last message of the assistant is one being written: the model goes on from its last word."""
        return True

    def wire(self, method, body):
        return body if method == "embeddings" else with_keep_alive(body)

    def chat(self, body, timeout=60):
        return agent.ollama_json("/api/chat", as_it_thinks(body), timeout)

    def chat_stream(self, body, timeout=900):
        req = urllib.request.Request(
            _m.OLLAMA + "/api/chat",
            data=json.dumps(with_keep_alive(as_it_thinks(body))).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        # The connection or HTTP error is raised here, in the caller.
        return _OllamaStream(urllib.request.urlopen(req, timeout=timeout))


def ollama_state():
    """Ollama itself: its installed models and whether it answers (see engine_state for the chosen engine)."""
    try:
        tags = agent.ollama_json("/api/tags", None, 3)
        return {
            "actif": True,
            "installes": [m["name"] for m in tags.get("models", [])],
            "tailles": {m["name"]: int(m.get("size") or 0) for m in tags.get("models", [])},
        }
    except (urllib.error.URLError, OSError, ValueError):
        return {"actif": False, "installes": [], "tailles": {}}


def ollama_path():
    """Path of the Ollama program, or "" when it is not installed."""
    if os.environ.get("LUTIN_DOCKER"):
        from .. import docker_engines

        # The one Lutin installed in the engines folder (volume).
        return docker_engines.path_ollama()
    exe = shutil.which("ollama")
    if exe:
        return exe
    # Tests never look at the real machine's standard install folders (tests/context.py also removes Ollama from the
    # PATH).
    if os.environ.get("LUTIN_TESTS") == "1":
        return ""
    # "ProgramFiles" keeps Windows' own spelling of the variable.
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):  # noqa: SIM112
        candidate = Path(base) / "Programs" / "Ollama" / "ollama.exe" if base else None
        if candidate and candidate.is_file():
            return str(candidate)
    return ""


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CAPABILITIES, ALWAYS_THINKS, THINK_LEVELS, RELAYED)
