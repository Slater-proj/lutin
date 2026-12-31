"""`LlamaCppEngine`: llama.cpp driven by Lutin.

It starts `llama-server` on demand (one model, or the router for several), restarts it when the model changes, never
under a running answer, and reports its state and actions.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import app_context as _context
from .. import engine_capabilities, engines, gguf_header, gguf_model, gguf_parts, secret_detector
from ..i18n import t as _t
from ..openai_engine import OpenAIEngine
from . import command_line, common, start_failure
from .common import (
    DEFAULT_CTX,
    DEFAULT_MAX_MODELS,
    DEFAULT_PORT,
    ROUTER,
    SERVER,
    STARTUP_MAX_S,
    EngineError,
    free_space,
)
from .config_file import normalize_address, read_config, write_config
from .install import LlamaCppInstallMixin, find_server_in
from .local_files import LlamaCppLocalFilesMixin
from .model_files import LlamaCppModelFilesMixin

# the keys of the servers started here, for as long as Lutin runs: engine id -> key
SERVER_KEYS = {}
_context.register(__name__, SERVER_KEYS)


class _CountedStream:
    """The stream of an answer, which says when it is finished (closed): while an answer is running, the server is not restarted."""

    def __init__(self, stream, on_finished):
        self.stream, self.on_finished, self.counting = stream, on_finished, True

    def __enter__(self):
        self.stream.__enter__()
        return self

    def __iter__(self):
        return iter(self.stream)

    def __exit__(self, *exc_info):
        try:
            return self.stream.__exit__(*exc_info)
        finally:
            if self.counting:
                self.counting = False
                self.on_finished()

    def __getattr__(self, name):
        return getattr(self.stream, name)


# What llama-server writes when it cannot use an adapter (`common/common.cpp`, `src/llama-adapter.cpp`).
_ADAPTER_REFUSED = re.compile(r"(?:fail|error|unable)[^\n]{0,80}lora|wrong base model", re.IGNORECASE)

FOUND = {}  # where the system has its llama-server: {"for": what was asked, "at": when, "path": the answer}
FOUND_FOR = 5  # seconds
_context.register(__name__ + ".found", FOUND)


def _server_of_the_system():
    """The llama-server of the PATH, or None. Looking through every folder of the PATH takes tens of milliseconds, and a list
    of models asks for it at each line: the answer is kept for a moment."""
    asked = (os.environ.get("PATH"), shutil.which)
    if FOUND.get("for") != asked or time.monotonic() - FOUND["at"] > FOUND_FOR:
        found = shutil.which("llama-server")
        FOUND.update({"for": asked, "at": time.monotonic(), "path": Path(found) if found else None})
    return FOUND["path"]


LOG_READ = 400_000  # characters of the log of a start that failed, where its cause is looked for
SLOWEST_DISK = 80e6  # bytes per second: a start is given the time to read its file from such a disk

SLOTS_KEPT = 8  # the caches of conversations kept on disk, one per model and setting
SLOTS_MAX_BYTES = 4 * 1024**3  # and their room at most: the oldest go first


def projector_beside(path, shared):
    """The image projector of the model at `path`: the one of its Ollama model (`shared`), or the one downloaded with it
    from Hugging Face; None for a model that does not see images."""
    if shared is not None and Path(path) == shared["fichier"]:
        return shared.get("projecteur")
    return gguf_parts.projector_of(Path(path))


class LlamaCppEngine(LlamaCppInstallMixin, LlamaCppModelFilesMixin, LlamaCppLocalFilesMixin, OpenAIEngine):
    """llama.cpp as an engine: managed by Lutin, or an external `llama-server` reached by its address."""

    id = engines.LLAMACPP
    name = "llama.cpp"
    manages_models = True
    editable_address = True

    @property
    def description(self):
        """The text shown on the engine card."""
        return _t(
            "Le moteur de référence sur lequel Ollama est construit, utilisé directement : llama-server, avec son interface compatible OpenAI. Lutin peut l'installer, le démarrer et télécharger ses modèles (fichiers GGUF), ou se connecter à un llama-server déjà lancé."
        )

    @property
    def strengths(self):
        """The strengths shown on the engine card."""
        return (
            _t(
                "Un peu plus rapide qu'Ollama à l'écriture, surtout avec les modèles à experts (quelques % à une vingtaine de %, d'après des mesures publiques, à vérifier sur ta machine)."
            ),
            _t("Reçoit les nouveaux modèles et les nouvelles optimisations avant Ollama."),
            _t("Tous les réglages sont accessibles (mémoire, répartition carte graphique / processeur)."),
            _t("Léger : un seul programme, sans service en arrière-plan."),
        )

    @property
    def weaknesses(self):
        """The weaknesses shown on the engine card."""
        return (
            _t("Un seul modèle à la fois, rechargé quand tu en changes."),
            _t(
                "Les modèles sont des fichiers GGUF à choisir (quantification) : moins guidé que la bibliothèque d'Ollama."
            ),
            _t("Le premier chargement d'un modèle est plus long qu'avec le cache d'Ollama."),
        )

    # -- where the server is
    def config(self):
        """Return the settings section of this engine, completed by the Docker environment variables."""
        section_data = read_config().get(self.id, {})
        # Docker: the llama.cpp container next to Lutin (docker-compose.moteurs.yml); an address set in the page wins.
        env_url = os.environ.get("LUTIN_LLAMACPP_URL", "").strip()
        if env_url and not section_data.get("url"):
            section_data = dict(
                section_data,
                url=normalize_address(env_url),
                cle=section_data.get("cle") or os.environ.get("LUTIN_LLAMACPP_CLE", ""),
            )
        return section_data

    def is_external(self):
        """Tell whether an external llama-server address is set (Lutin then manages nothing)."""
        return bool(self.config().get("url"))

    def address(self):
        """Return the address of the server: the external one, else the local port."""
        if self.is_external():
            return self.config()["url"]
        return "http://127.0.0.1:%d/v1" % int(self.config().get("port") or DEFAULT_PORT)

    def api_key(self):
        """Return the access key: the external one, else the key of the server Lutin starts."""
        if self.is_external():
            return self.config().get("cle", "")
        return self._server_key()

    def _server_key(self):
        """Return the access key of the server Lutin starts.

        It is generated once and kept (ADR 0061): nobody else on the machine or the local network can talk to the
        server. While it cannot be kept (a locked store), the same one serves until Lutin stops.
        """
        config = read_config()
        section_data = config.setdefault(self.id, {})
        if not section_data.get("cle_serveur"):
            import secrets

            section_data["cle_serveur"] = SERVER_KEYS.setdefault(self.id, secrets.token_urlsafe(24))
            try:
                write_config(config)
            except (OSError, EngineError):
                return section_data["cle_serveur"]
        return section_data["cle_serveur"]

    def option_available(self, option):
        """Tell whether the installed llama-server knows this option (from its help; False if it cannot be read)."""
        exe = self.server_ready()
        return exe is not None and option in command_line.server_help(exe)

    def expert_cache_possible(self):
        """Tell whether the experts asked most often can be kept on the card (`--moe-cache-fit`, NVIDIA cards)."""
        return self.config().get("variante_installee") == "cuda" and self.option_available("--moe-cache-fit")

    def _measured(self, model):
        """The options a search measured for this model and the person kept (`llamacpp_sweep`)."""
        from .. import llamacpp_sweep

        return llamacpp_sweep.clean((self.config().get(llamacpp_sweep.SETTING) or {}).get(model))

    def draft_file(self, options):
        """The file of the draft model among these options of a model (`_measured`), None when there is none or when it is
        not here any more."""
        if not options.get("brouillon"):
            return None
        try:
            return self._model_file(options["brouillon"])
        except EngineError:
            return None

    def draft_bytes(self, model, context, options=None):
        """The memory the draft model of `model` takes for a conversation of `context` tokens; 0 without one."""
        from .. import fit_assistant

        if self.router_active():
            return 0
        path = self.draft_file(self._measured(model) if options is None else options)
        return fit_assistant.draft_bytes(path, context) if path else 0

    def cache_choice(self):
        """(type of the conversation cache, « flash » attention) the person chose, "" for automatic. Automatic too once this
        machine refused to start with them, until the next change."""
        config = self.config()
        kind, attention = config.get("type_cache"), config.get("attention_flash")
        if SERVER.get("cache_8_refuse"):
            return "", ""
        return (
            kind if kind in command_line.CACHE_KINDS else "",
            attention if attention in command_line.ATTENTION else "",
        )

    def cache_type(self):
        """The type of the conversation cache when the person's choices decide it, None when it is automatic."""
        kind, attention = self.cache_choice()
        return kind or ("f16" if attention == "off" else None)

    def _cache_arguments(self, help_text, variant):
        if SERVER.get("cache_8_refuse"):
            return []
        return command_line.cache_arguments(help_text, variant, *self.cache_choice())

    def _planned(self, *asked, **more):
        """The options that put this model where the planner said (`command_line.planned`), [] for the usual start."""
        return self._placed(*asked, **more)[0]

    def _step(self, model):
        """How careful the start of this model must be (`command_line.cautious`): as planned, unless it failed a moment ago
        and the memory has not come back since."""
        known = SERVER["prudence"].get(model)
        if not known:
            return command_line.AS_PLANNED
        lacked = known["cause"] == start_failure.MEMORY  # an option refused stays refused
        if lacked and not known["en_cours"] and self._free_memory() - known["memoire"] > 4 << 30:
            self._forget_care(model)
            return command_line.AS_PLANNED
        return known["etape"]

    @staticmethod
    def _forget_care(model):
        SERVER["prudence"] = {name: kept for name, kept in SERVER["prudence"].items() if name != model}

    @staticmethod
    def _free_memory():
        """The bytes a program can still get now, 0 when the machine does not say."""
        from .. import fit_assistant

        try:
            memory = fit_assistant.memory_now(fit_assistant.machine())
        except Exception:  # noqa: BLE001  (an unread machine: the careful start stays)
            return 0
        return min(value for value in (memory["commit_free"], memory["free"], 1 << 60) if value) % (1 << 60)

    def _more_careful(self, model, failure):
        """Choose the next way of starting a model that failed, False when none is left. Without a card there is one only."""
        step, without_plan = SERVER["etape"], False
        if self._on_trial() or not SERVER["carte"] or step >= command_line.NO_CARD:
            return False
        if failure.code == start_failure.MEMORY:
            step += 1
            if step == command_line.CAREFUL and not SERVER["plan_possible"]:
                step += 1  # nothing to be careful with: `--fit` was not told anything
        elif SERVER.get("plan") and step == command_line.AS_PLANNED and not SERVER["reste_disque"]:
            without_plan = True  # an option this build or this card refuses: the usual start
        elif SERVER.get("plan"):
            step = command_line.LIGHT  # the usual start would copy the whole file to the memory
        else:
            return False
        SERVER["prudence"] = {
            **SERVER["prudence"],
            # "en_cours": this very start goes on, whatever the memory does meanwhile
            model: {
                "etape": step,
                "memoire": self._free_memory(),
                "cause": failure.code,
                "en_cours": True,
                "sans_plan": without_plan,
            },
        }
        return True

    @staticmethod
    def _on_trial():
        """During the search for the best setting, a start that fails is a result: nothing is tried in its place."""
        return SERVER.get("essai_moe") is not None or SERVER.get("essai_options") is not None

    def careful_start(self, model):
        """What to tell the person about the way this model had to be started, "" for the usual one."""
        known = SERVER["prudence"].get(model)
        if not known or SERVER["modele"] != model or SERVER["etape"] == command_line.AS_PLANNED:
            return ""
        if known["cause"] != start_failure.MEMORY:
            return _t(
                "llama.cpp refusait les réglages prévus pour « {} » : il a démarré avec des réglages plus simples, il peut répondre plus lentement."
            ).format(model)
        if SERVER["etape"] == command_line.NO_CARD:
            return _t(
                "« {} » n'a pas pu démarrer sur la carte graphique : il tourne sur le processeur, c'est nettement plus lent. Une version plus légère ira plus vite."
            ).format(model)
        return _t(
            "La mémoire libre était trop juste pour « {} » : j'en ai laissé une plus grande partie sur le disque, il répondra plus lentement. En fermant des programmes, il retrouvera sa vitesse."
        ).format(model)

    def _placed(self, help_text, variant, path, ctx, projector=None, places=1, draft=None, step=0):
        """(`_planned`, the plan behind it or None). `draft`: the file of the draft model that goes with this one. `step`:
        how careful to be."""
        if variant not in ("cuda", "vulkan", "metal") or SERVER.get("plan_refuse"):
            return [], None
        if self.config().get("placement_planifie", True) is False:
            return [], None
        from .. import fit_assistant

        try:
            size = Path(projector).stat().st_size if projector else 0
            companion = fit_assistant.draft_bytes(draft, ctx * places) if draft else 0
            beside = {"draft": companion} if companion else {}
            plan = fit_assistant.launch_plan(self, path, ctx, size, places, **beside)
            if not plan:
                return [], None
            margin = plan["margin"]
            if companion and "--spec-draft-model" not in help_text:
                margin += plan["vram"].get("draft", 0)  # an older `--fit` does not count the draft model itself
            return command_line.planned(help_text, plan, margin, step), plan
        except Exception as error:  # noqa: BLE001  (a plan must never prevent a start)
            (engines.CONTEXT.get("journal") or (lambda text: None))(
                f"Placement non calculé pour {Path(path).name} ({error}) : démarrage habituel."
            )
            return [], None

    def router_possible(self):
        """Tell whether this llama-server can run in router mode."""
        return self.option_available("--models-preset")

    def router_active(self):
        """Tell whether the router mode is on (managed server, setting on, supported)."""
        return not self.is_external() and bool(self.config().get("routeur")) and self.router_possible()

    def default_folder(self):
        """Return the default folder of llama.cpp inside the engines folder."""
        from .. import docker_engines

        # The engines folder: chosen in the page, or /engines (Docker), or engines/ in Lutin's data.
        base = docker_engines.base_engines()
        return base / "llamacpp" if base else None

    def folder(self):
        """Return where llama.cpp lives (program, models, log): the folder the user chose, else Lutin's."""
        chosen = self.config().get("dossier")
        return Path(chosen) if chosen else self.default_folder()

    def proposed_folder(self):
        """Return the folder equivalent to Ollama's, on the same disk.

        It sits next to Ollama's models folder when the user chose one ("D:/IA/ollama/models" -> "D:/IA/llama.cpp").
        None when Ollama is at its usual place (in the user's profile): nothing equivalent to suggest, Lutin's folder
        will do.
        """
        ollama_folder = engines.CONTEXT["dossier_ollama"]()
        if not ollama_folder:
            return None
        ollama_folder = Path(ollama_folder)
        if ollama_folder == Path.home() / ".ollama" / "models" or (
            Path.home() in ollama_folder.parents and ".ollama" in ollama_folder.parts
        ):
            return None
        return ollama_folder.parent / "llama.cpp"

    def folder_info(self):
        """Return what the page shows: the folder in use, the suggested one, the default, and the free space on each.

        Then the models folder.
        """
        free = free_space
        current, proposed, default = self.folder(), self.proposed_folder(), self.default_folder()
        return {
            "actuel": str(current or ""),
            "propose": str(proposed or ""),
            "defaut": str(default or ""),
            "personnalise": bool(self.config().get("dossier")),
            "libre_go": {
                "actuel": free(current),
                "propose": free(proposed) if proposed else None,
                "defaut": free(default),
            },
            "installe": self.server_installed() is not None,
            "modifiable": True,
            "modeles": {
                "actuel": str(self.models_folder()),
                "libre_go": free(self.models_folder()),
                "modifiable": True,
                "personnalise": bool(self.config().get("dossier_modeles")),
            },
        }

    def models_folder(self):
        """Return the folder where the GGUF models are kept."""
        custom = self.config().get("dossier_modeles")
        if not custom and engines.CONTEXT["en_docker"]():
            # Docker: next to Ollama's models, in the models volume.
            return Path(os.environ.get("OLLAMA_MODELS") or "/models") / "gguf"
        return Path(custom) if custom else (self.folder() / "modeles")

    def server_installed(self):
        """Return the path of the llama-server installed by Lutin, or None."""
        folder = self.folder()
        return find_server_in(folder / "bin") if folder and (folder / "bin").is_dir() else None

    def server_ready(self):
        """Return the program to start: Lutin's, or a llama-server found in the PATH."""
        return self.server_installed() or _server_of_the_system()

    def version(self):
        """Return the installed version of llama.cpp ("" when unknown)."""
        folder = self.folder()
        try:
            return (folder / "version.txt").read_text(encoding="utf-8").strip() if folder else ""
        except OSError:
            return ""

    # -- chat interface
    def is_active(self):
        """Tell whether the engine can be used (an external server answering, or a program ready to start)."""
        if self.is_external():
            return super().is_active()
        # Managed: the server starts on demand.
        return self.server_ready() is not None

    def library(self):
        """Return the folder of the models Lutin downloads for llama.cpp from the Ollama library.

        They are stored as Ollama does (see ollama_registry.py), with the same names as in Ollama.
        """
        return self.models_folder() / "ollama"

    def models(self):
        """Return the models available: {actif, installes, tailles, partages}."""
        if self.is_external():
            return super().models()
        folder = self.models_folder()
        names, sizes = [], {}
        if folder.is_dir():
            # An image projector or a multi-token prediction head is a part of a model, and a model in several files is one
            # model (gguf_parts).
            files = {path.relative_to(folder).as_posix(): path.stat().st_size for path in folder.rglob("*.gguf")}
            for file, size in sorted(gguf_parts.grouped(files).items()):
                name = gguf_parts.whole_name(file)[: -len(".gguf")]
                if name not in sizes:
                    names.append(name)
                    sizes[name] = size
        # The files used where another tool put them; one that is away (a disk unplugged) cannot answer: not listed here.
        for name, entry in self.added().items():
            if name not in sizes and entry["taille"] is not None:
                names.append(name)
                sizes[name] = entry["taille"]
        shared = self.shared()
        # Under their Ollama names: the same list of models from one engine to the other.
        for name in sorted(shared):
            if name not in sizes:
                names.append(name)
                sizes[name] = shared[name]["taille"]
        return {
            "actif": self.server_ready() is not None,
            "installes": names,
            "tailles": sizes,
            "partages": [name for name in sorted(shared) if shared[name].get("origine") == "ollama"],
        }

    def load_is_known(self):
        """Tell whether Lutin knows which model is loaded.

        For the server Lutin manages it knows whether it runs; a remote server does not say.
        """
        return not self.is_external()

    def in_memory(self, model):
        """Return {taille, vram} if the model is loaded in the running server, else None."""
        if self.is_external():
            return super().in_memory(model)
        with SERVER["verrou"]:
            process = SERVER["proc"]
            if (
                process is not None
                and process.poll() is None
                and SERVER.get("pret", True)
                and (SERVER["modele"] == model or (SERVER["modele"] == ROUTER and model in SERVER["noms"]))
            ):
                return {"taille": 0, "vram": 0}  # started but still reading its model: not yet
        return None

    def embeddings(self, model, texts, timeout=60):
        """Return the vectors of these texts.

        With a managed llama-server, only the router mode can serve an embeddings model next to the chat model without
        unloading it.
        """
        if not self.is_external():
            if not self.router_active():
                raise EngineError(
                    _t(
                        "Avec llama.cpp, la recherche par le sens demande le mode routeur (Modèles › Moteurs › Mode routeur)."
                    )
                )
            self.start(model, DEFAULT_CTX)
        return super().embeddings(model, texts, timeout)

    def loop_capabilities(self):
        """Return the capabilities of this engine."""
        # From the llama-server documentation (tools/server/README.md): `grammar` and `json_schema` constrain the output,
        # `id_slot` gives a request a slot, `cache_prompt` (true by default) avoids reading again the common start of two
        # requests. Lutin does not send `id_slot` or `cache_prompt` yet (plan, step 6, point 2). Tools go through the
        # model's template (--jinja). A model that does not fit in video memory does not load; and it is this engine, not
        # the loop, that starts its server.
        return engine_capabilities.EngineCapabilities(
            tools=engine_capabilities.TEMPLATE,
            grammar=engine_capabilities.YES,
            slots=engine_capabilities.YES,
            prompt_cache=engine_capabilities.ON_REQUEST,
            embeddings=engine_capabilities.YES,
            token_counts=engine_capabilities.YES,
            starts_on_demand=False,
            spills_to_cpu=False,
            experts_in_ram=self.experts_in_ram(),
        )

    def experts_in_ram(self):
        """Tell whether the server can keep the experts of a mixture-of-experts model in RAM.

        `--fit` places them itself, `--n-cpu-moe` puts them there on request. Not installed yet: yes, Lutin installs a
        recent version that knows both.
        """
        exe = self.server_ready()
        if exe is None:
            return True
        help_text = command_line.server_help(exe)
        return "--fit" in help_text or "--n-cpu-moe" in help_text

    def grid(self):
        """Return the capability grid of this engine (what is native, adapted, untested or missing)."""
        return {
            "discuter": ("natif", ""),
            "flux": ("natif", ""),
            "arret": ("natif", _t("La connexion est coupée : le serveur arrête de générer.")),
            "outils": ("adapte", _t("Lutin lance le serveur avec --jinja et traduit les appels d'outils.")),
            "reflexion": ("adapte", _t("Le raisonnement du modèle est lu dans le flux du serveur.")),
            "vision": (
                "adapte",
                _t(
                    "Les images partent en data-URL ; le projecteur (--mmproj) est ajouté tout seul pour les modèles d'Ollama."
                ),
            ),
            "embeddings": (
                "adapte",
                _t("Demande le mode routeur : le modèle de recherche reste chargé à côté de celui de conversation."),
            ),
            "plusieurs_modeles": (
                "adapte",
                _t("En mode routeur ; sinon un seul modèle à la fois (le serveur redémarre quand on change)."),
            ),
            "telechargement": ("adapte", _t("Depuis la bibliothèque d'Ollama (sans Ollama) ou depuis Hugging Face.")),
            "installation": ("adapte", _t("Lutin télécharge le programme officiel adapté à la machine.")),
        }

    def _ensure_server(self, body):
        """Managed: make the server run with the wanted model and context window.

        It is started or restarted if needed, never under a running answer. Counts this request as active; the caller
        MUST call `_answer_finished()` afterwards. Returns False for an external engine (nothing to count).
        """
        if self.is_external():
            return False
        model = body.get("model", "")
        ctx = int((body.get("options") or {}).get("num_ctx") or DEFAULT_CTX)
        with SERVER["verrou"]:
            # Checked with the count, under the lock the search claims the engine with (lutin.llamacpp_tuning.start).
            if SERVER.get("essai_moe") is not None:
                raise EngineError(
                    _t(
                        "Lutin cherche le meilleur réglage de llama.cpp pour ce modèle (Modèles › Moteurs) : réessaie dans quelques minutes, ou arrête la recherche."
                    )
                )
            SERVER["actifs"] += 1
            SERVER["vu"] = time.monotonic()
        try:
            self.start(model, ctx, own=1)
        except BaseException:
            self._answer_finished()
            raise
        return True

    @staticmethod
    def _answer_finished():
        """One answer less is running."""
        with SERVER["verrou"]:
            SERVER["actifs"] = max(0, SERVER["actifs"] - 1)
            SERVER["vu"] = time.monotonic()

    def chat(self, body, timeout=60):
        """Answer a chat request in one piece, after making sure the server runs the wanted model."""
        counted = self._ensure_server(body)
        try:
            return super().chat(body, timeout)
        finally:
            if counted:
                self._answer_finished()

    def hears(self, model):
        """Managed: read in the model's projector, so that no model is loaded to know it. External: what the server says."""
        if self.is_external():
            return super().hears(model)
        try:
            projector = projector_beside(self._model_file(model), self.shared().get(str(model)))
            stamp = (str(projector), Path(projector).stat().st_mtime_ns) if projector else None
        except (EngineError, OSError):
            return False
        if stamp is None:
            return False
        cache = self.__dict__.setdefault("_projectors", {})
        if stamp not in cache:
            cache[stamp] = gguf_model.projector_hears(projector)
        return cache[stamp]

    def transcribe(self, data, kind, model, context=0, timeout=600):
        """The words said in a recording, after making sure the server runs the wanted model."""
        counted = self._ensure_server({"model": model, "options": {"num_ctx": context}})
        try:
            return super().transcribe(data, kind, model, context, timeout)
        finally:
            if counted:
                self._answer_finished()

    def chat_stream(self, body, timeout=900):
        """Answer a chat request as a stream; the server is not restarted until the stream is closed."""
        counted = self._ensure_server(body)
        try:
            stream = super().chat_stream(body, timeout)
        except BaseException:
            if counted:
                self._answer_finished()
            raise
        return _CountedStream(stream, self._answer_finished) if counted else stream

    # -- the managed server
    def _needs_restart(self, model, ctx, router):
        """True if the running server does not suit this request.

        A context SMALLER than the current one suits: the server is never restarted to shrink.
        """
        process = SERVER["proc"]
        if process is None or process.poll() is not None:
            # Nothing to interrupt.
            return False
        if router:
            return not (SERVER["modele"] == ROUTER and model in SERVER["noms"] and ctx - SERVER["ctx"] < 1024)
        if SERVER["places_voulues"] > SERVER["places"]:
            return True
        return not (SERVER["modele"] == model and ctx - SERVER["ctx"] < 1024)

    def hold(self, places):
        """How many conversations the server holds at the same time from its next start (a team of agents at work,
        `team_room`). A server that holds more is not restarted to hold fewer."""
        SERVER["places_voulues"] = max(1, int(places))

    def _wait_for_answers(self, model, ctx, router, own, max_wait=900):
        """Another model or a larger context needs a restart: wait for the running answers to finish (else they would be cut midway)."""
        deadline = time.time() + max_wait
        with SERVER["verrou"]:
            SERVER["attentes"] += own
        try:
            while time.time() < deadline:
                with SERVER["verrou"]:
                    # Two requests that both wait for a restart are not answering: each would wait for the other.
                    if SERVER["actifs"] - SERVER["attentes"] <= 0 or not self._needs_restart(model, ctx, router):
                        return
                time.sleep(0.3)
        finally:
            with SERVER["verrou"]:
                SERVER["attentes"] -= own

    def start(self, model, ctx=DEFAULT_CTX, wait=STARTUP_MAX_S, own=0):
        """Start (or restart) llama-server for this model and context, and wait until it answers.

        `own` is the number of running answers that belong to the caller (they do not block a restart).
        """
        SERVER["vu"] = time.monotonic()
        if self._launch(model, ctx, wait, own):
            self._wait_until_ready(self._patience(self._model_file(model), wait))

    def _wait_until_ready(self, wait):
        """Another request started the server that suits this one: wait for its model to be in memory, as that request
        does. When that start fails, its own request says why; this one meets a server that does not answer."""
        deadline = time.time() + wait
        gone = 0
        while time.time() < deadline and gone < 10:
            with SERVER["verrou"]:
                process, ready = SERVER["proc"], SERVER.get("pret", True)
            if process is None:
                return
            if process.poll() is not None:
                gone += 1  # stopped at once: that request may be starting it again with other options
            elif ready or self._is_ready():
                return
            time.sleep(0.2)

    def _launch(self, model, ctx, wait, own):
        """Start the server when the running one does not suit. True: one that suits is there, still loading its model."""
        exe = self.server_ready()
        if exe is None:
            raise EngineError(_t("llama.cpp n'est pas installé : Modèles › Moteurs › Installer."))
        model_file = self._model_file(model)
        router = self.router_active()
        self._wait_for_answers(model, ctx, router, own)
        with SERVER["verrou"]:
            process = SERVER["proc"]
            if process is not None and process.poll() is None and not self._needs_restart(model, ctx, router):
                # The server (or the router, which loads and unloads by itself) already suits.
                return not SERVER.get("pret", True)
            self.save_slot()
            self.stop()
            port = int(self.config().get("port") or DEFAULT_PORT)
            variant = self.config().get("variante_installee") or "cpu"
            help_text = command_line.server_help(exe)
            command = [str(exe), "--host", "127.0.0.1", "--port", str(port), "--jinja"]
            environment = None
            # The key goes through the server's environment: on the command line, any program of the machine could read
            # it in the process list.
            if "llama_api_key" in help_text:
                environment = dict(os.environ, LLAMA_API_KEY=self._server_key())
            # A version that does not read the variable: the old way.
            elif "--api-key" in help_text:
                command += ["--api-key", self._server_key()]
            adapters = self._ready_adapters(model, router)
            places = 1 if router else SERVER["places_voulues"]
            try:
                size_gb = gguf_parts.weight(Path(model_file)) / 1e9
                machine_args, fitted = command_line.machine_settings(
                    help_text, variant, size_gb, (engines.CONTEXT.get("profil_attendu") or engines.CONTEXT["profil"])()
                )
            except Exception:  # noqa: BLE001  (the adapted settings must never prevent a start)
                machine_args, fitted = [], False
            trial = SERVER.get("essai_moe")
            moe = int(trial) if trial is not None else int(self.config().get("n_cpu_moe") or 0)
            step = command_line.AS_PLANNED if router or self._on_trial() else self._step(model)
            if step >= command_line.LIGHT:
                moe = 0  # the careful start says itself where the experts go
            SERVER.update({"etape": step, "carte": variant in ("cuda", "vulkan", "metal") and not router})
            SERVER["plan_possible"] = False
            if router:
                ctx = max(ctx, DEFAULT_CTX)
                names, preset_content = self._preset(ctx, variant, fitted, machine_args, moe)
                preset_path = self.folder() / "modeles.ini"
                preset_path.parent.mkdir(parents=True, exist_ok=True)
                preset_path.write_text(preset_content, encoding="utf-8")
                command += [
                    "--models-preset",
                    str(preset_path),
                    "--models-max",
                    str(int(self.config().get("modeles_max") or DEFAULT_MAX_MODELS)),
                ]
                if "--cache-ram" in machine_args:
                    # The router passes it on to the servers it starts.
                    command += machine_args[machine_args.index("--cache-ram") : machine_args.index("--cache-ram") + 2]
                SERVER["noms"] = names
            else:
                # the length is the one of each conversation: the engine shares the whole between its places
                command += ["-m", str(model_file), "-c", str(ctx * places)]
                if places > 1:
                    command += command_line.places(help_text, places, ctx)
                command += command_line.adapters(help_text, adapters)
                eyes = self._projector(model, model_file)
                tried = SERVER.get("essai_options")  # {}: the usual options, measured first
                measured = self._measured(model) if tried is None else tried
                if model in SERVER["mesures_refuse"] or step:
                    measured = {}
                # Not with images: llama.cpp refuses a draft model beside a projector.
                draft = self.draft_file(measured) if command_line.draft_names(help_text) and not eyes else None
                plan = None
                if eyes:
                    command += ["--mmproj", str(eyes)]
                if moe and "--n-cpu-moe" in help_text:
                    # Experts imposed in the settings: `--fit` gives up when tensor placements are already given
                    # (common/fit.cpp: "tensor_buft_overrides already set by user, abort") and the layers would stay at
                    # llama.cpp's default choice. The usual recipe instead: all layers on the card, the experts of the
                    # first N layers on the processor.
                    machine_args, fitted = command_line.without_fit(machine_args), False
                    planned = []
                else:
                    projector = command[command.index("--mmproj") + 1] if "--mmproj" in command else None
                    asked = (help_text, variant, model_file, ctx, projector, places, draft)
                    if SERVER["prudence"].get(model, {}).get("sans_plan"):
                        planned, plan = [], None
                    else:
                        planned, plan = self._placed(*asked, **({"step": step} if step else {}))
                    SERVER["reste_disque"] = bool(plan and plan.get("mapped"))
                    SERVER["plan_possible"] = plan is not None and "--fit-target" in help_text
                    if step >= command_line.LIGHT:
                        header = gguf_header.layers_and_experts(model_file)
                        mixture = bool(header.get("experts"))
                        planned = command_line.cautious(help_text, step, header.get("layers", 0), mixture, plan)
                if planned:
                    machine_args, fitted = command_line.without_fit(machine_args), True
                    if ("--moe-cache-fit", None) in planned:
                        machine_args = command_line.spare_threads(machine_args, os.cpu_count())
                    careful = command_line.careful_cache(
                        planned,
                        gguf_header.layers_and_experts(model_file).get("architecture"),
                        os.name == "nt" and variant == "cuda",
                        os.environ,
                        self.config().get("recherche_experts", "safe"),
                    )
                    if careful:
                        environment = dict(environment or os.environ, **careful)
                    for option, value in planned:
                        command += [option] if value is None else [option, value]
                command += machine_args
                if moe and "--n-cpu-moe" in help_text:
                    # Mixture-of-experts model: its experts stay on the processor, the rest goes on the card.
                    command += ["--n-cpu-moe", str(moe)]
                gpu = variant in ("cuda", "vulkan", "metal")
                if gpu and not fitted:
                    # The whole model on the card; if it is too big for it, `--fit` (above) splits the layers with the
                    # processor.
                    command += ["-ngl", "99"]
                # Also with `--fit`: a model that is "borderline" for the card (22 GB on 24) was kept ENTIRELY in RAM on
                # top of its layers on the card.
                if gpu and not moe and not planned and not self._stays_on_disk(model_file):
                    # The file is not left in RAM once its weights are in the card (otherwise: 22 GB in VRAM AND 22 GB
                    # in RAM, and a PC that saturates). Not a file the memory cannot hold: read as it is needed.
                    command += command_line.without_projector(help_text)
                if step < command_line.LIGHT:
                    command += self._cache_arguments(help_text, variant)
                if "--slot-save-path" in help_text:
                    # the cache of a conversation kept on disk when Lutin leaves this model, given back when it returns
                    self._slot_folder().mkdir(parents=True, exist_ok=True)
                    command += ["--slot-save-path", str(self._slot_folder()) + os.sep]
                projector = "--mmproj" in command  # not measured with images: left out there
                ngram = self.config().get("speculation_ngram", True) and not SERVER.get("ngram_refuse")
                if ngram and not projector and step < command_line.LIGHT:
                    command += command_line.ngram_speculation(help_text)
                usual = command
                if measured:
                    layers = None if not gpu else 99 if plan is None or plan["vram"].get("draft") else 0
                    command = command_line.with_measured(command, measured, help_text, draft, layers)
                SERVER["mesures"] = command != usual
            log_path = self.folder() / "serveur.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            # The process keeps its own copy of the log file, so it is closed here as soon as it has started.
            with open(log_path, "wb") as log_file:
                try:
                    SERVER["proc"] = subprocess.Popen(
                        command,
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,
                        cwd=str(Path(exe).parent),
                        env=environment,
                    )
                except OSError as error:
                    raise EngineError(_t("Impossible de lancer llama-server : {}").format(error)) from error
            SERVER.update(
                {
                    "pret": False,
                    "modele": ROUTER if router else model,
                    "ctx": ctx,
                    "places": places,
                    "cache_8": "-ctk" in command or "cache-type-k = " in (preset_content if router else ""),
                    "attention": "-fa" in command or "flash-attn = " in (preset_content if router else ""),
                    "cache_autre": self._cache_said(command)
                    + "".join(f"|{a['fichier']}:{a['force']}" for a in adapters),
                    "adaptateurs": bool(adapters),
                    "ngram": "--spec-type" in command,
                    "plan": "--fit-target" in command or "fit-target = " in (preset_content if router else ""),
                }
            )
            # several conversations: the first place is not the one of the person's conversation any more
            kept = "--slot-save-path" in command and places == 1
            SERVER["slot"] = self._slot_name(model_file, ctx) if kept else ""
            # the secrets seen until now: one seen later is in this server's cache, which is then not kept (ADR 0037)
            SERVER["secrets_au_depart"] = secret_detector.held_total()
        started = SERVER["proc"]
        deadline = time.time() + self._patience(model_file, wait)
        while time.time() < deadline:
            if started is None or SERVER["proc"] is not started:
                raise EngineError(
                    _t("Le serveur llama.cpp a été arrêté ou remplacé pendant son démarrage : relance la demande.")
                )
            if started.poll() is not None:
                failure = start_failure.read(self._log_tail(LOG_READ))
                self._keep_failed_log()
                if SERVER.get("adaptateurs") and _ADAPTER_REFUSED.search(self._log_tail(4000)):
                    # Never started without: the answers would not be the ones of the model the person set up.
                    raise EngineError(
                        _t(
                            "llama.cpp refuse un adaptateur de « {} » : retire-le depuis la carte du modèle (Modèles › Installés). {}"
                        ).format(model, self._log_tail())
                    )
                if SERVER.get("mesures") and model not in SERVER["mesures_refuse"]:
                    # What a search measured is refused now (another version, less memory free): started without.
                    SERVER["mesures_refuse"] = SERVER["mesures_refuse"] | {model}  # this model only
                    (engines.CONTEXT.get("journal") or (lambda text: None))(
                        f"llama-server s'est arrêté au démarrage avec les réglages mesurés ({self._log_tail()}) : relancé sans."
                    )
                    return self.start(model, ctx, wait, own)
                if router and SERVER.get("plan") and not SERVER.get("plan_refuse"):
                    # Options this build refuses, in the file of the router: started the usual way, until the next version.
                    SERVER["plan_refuse"] = True
                    (engines.CONTEXT.get("journal") or (lambda text: None))(
                        f"llama-server s'est arrêté au démarrage avec le placement prévu ({self._log_tail()}) : relancé sans."
                    )
                    return self.start(model, ctx, wait, own)
                if failure.code in start_failure.FINAL:
                    self._forget_care(model)
                    raise start_failure.error(failure, model)
                if self._more_careful(model, failure):
                    (engines.CONTEXT.get("journal") or (lambda text: None))(
                        f"llama-server s'est arrêté au démarrage ({failure.code} : {failure.line or self._log_tail()}) :"
                        f" relancé plus prudemment, étape {SERVER['prudence'][model]['etape']}."
                    )
                    return self.start(model, ctx, wait, own)
                if (SERVER.get("cache_8") or SERVER.get("attention")) and not SERVER.get("cache_8_refuse"):
                    # A model or a card that refuses flash attention: started as before, for the rest of the session.
                    SERVER["cache_8_refuse"] = True
                    # through the context: importing core here would replace the engines' context (its data folder)
                    (engines.CONTEXT.get("journal") or (lambda text: None))(
                        f"llama-server s'est arrêté au démarrage avec le cache en 8 bits ({self._log_tail()}) : relancé sans."
                    )
                    return self.start(model, ctx, wait, own)
                if SERVER.get("ngram") and not SERVER.get("ngram_refuse"):
                    # A build or a model that refuses the n-gram speculation: started without, for the rest of the session.
                    SERVER["ngram_refuse"] = True
                    (engines.CONTEXT.get("journal") or (lambda text: None))(
                        f"llama-server s'est arrêté au démarrage avec la spéculation n-gram ({self._log_tail()}) : relancé sans."
                    )
                    return self.start(model, ctx, wait, own)
                self._forget_care(model)  # everything was tried: the next request starts from the beginning
                # asked of the machine only when it changes what is said, to a person who waits for an answer
                lacked = failure.code == start_failure.MEMORY and not self._on_trial()
                short = lacked and self._short_commit()
                raise start_failure.error(failure, model, self._log_tail(), short)
            if self._is_ready():
                if adapters and not router:
                    self._set_strengths(adapters)
                # The model is in memory: until now the pill says "loading".
                SERVER["pret"] = True
                if model in SERVER["prudence"]:
                    SERVER["prudence"][model]["en_cours"] = False
                self._restore_slot()
                return None
            time.sleep(0.5)
        self.stop()
        waited = round(self._patience(model_file, wait))
        raise EngineError(_t("llama-server ne répond pas après {} s : {}").format(waited, self._log_tail()))

    @staticmethod
    def _patience(model_file, wait):
        """The seconds a start may take: a file of tens of gigabytes on a slow disk needs more than the usual time."""
        try:
            return max(wait, gguf_parts.weight(Path(model_file)) / SLOWEST_DISK)
        except (OSError, TypeError):
            return wait

    def _stays_on_disk(self, model_file):
        from .. import fit_assistant

        try:
            return fit_assistant.stays_on_disk(self, gguf_parts.weight(Path(model_file)))
        except Exception:  # noqa: BLE001  (an unread machine must never prevent a start)
            return False

    @staticmethod
    def _short_commit():
        from .. import fit_assistant

        try:
            return fit_assistant.short_commit()
        except Exception:  # noqa: BLE001  (it only changes the advice given)
            return False

    def _keep_failed_log(self):
        """Keep the log of a start that failed beside the current one, which the next start writes again from nothing."""
        try:
            shutil.copyfile(self.folder() / "serveur.log", self.folder() / "serveur-echec.log")
        except OSError:
            pass

    def _preset(self, ctx, variant, fitted, machine_args, moe):
        """Return (model names, text of the preset file) for all installed chat and embeddings models."""
        models = []
        for name in self.models()["installes"]:
            try:
                path = self._model_file(name)
            except EngineError:
                continue
            models.append((name, path, self._projector(name, path)))
        threads = int(machine_args[machine_args.index("--threads") + 1]) if "--threads" in machine_args else 0
        moe = moe if moe and self.option_available("--n-cpu-moe") else 0
        # Experts imposed: all layers on the card (see `demarrer`).
        all_on_card = variant in ("cuda", "vulkan", "metal") and (not fitted or bool(moe))
        cache = int(machine_args[machine_args.index("--cache-ram") + 1]) if "--cache-ram" in machine_args else None
        gpu = variant in ("cuda", "vulkan", "metal")
        exe = self.server_ready()
        help_text = command_line.server_help(exe) if exe else ""
        planned = {name: self._planned(help_text, variant, path, ctx, eyes) for name, path, eyes in models if not moe}
        if any(planned.values()):
            # Each model its own placement; the ones without a plan keep the usual options, in their section too.
            usual = [("--n-gpu-layers", "99")] if all_on_card else []
            loaded = command_line.without_projector(help_text) if gpu else []
            usual += [(loaded[0], loaded[1] if len(loaded) > 1 else None)] if loaded else []
            settings = {"par_modele": {name: options or usual for name, options in planned.items()}}
            gpu = all_on_card = False
        else:
            settings = {}
        settings |= {
            "cache_ram": cache,
            "fils": threads,
            "n_cpu_moe": moe,
            "ngl": 99 if all_on_card else 0,
            "sans_mmap": bool(gpu and not moe and self.option_available("--no-mmap")),
            "chargement_direct": bool(
                gpu and not moe and not self.option_available("--no-mmap") and self.option_available("--load-mode")
            ),
            "cache": command_line.preset_cache(self._cache_arguments(help_text, variant)),
        }
        own = settings.setdefault("par_modele", {})
        for name in self.adapters() if "--lora" in help_text else ():
            present = [item for item in self.adapters(name) if item["present"]]
            said = command_line.preset_adapters(present, Path(exe).parent)
            if said:
                own[name] = [*own.get(name, []), *(("--" + option, value) for option, value in said)]
        return tuple(n for n, _, _ in models), command_line.preset_text(models, ctx, settings)

    # -- the cache of a conversation kept on disk (slot save and restore)
    def _slot_folder(self):
        return self.folder() / "slots"

    def _slot_name(self, model_file, ctx):
        """The file this model's cache is kept in. Its name says the model file (path, size, date), the context and the
        cache type: a file is only ever given back to the same, never to another model or setting. '' when the model
        file cannot be read."""
        try:
            info = Path(model_file).stat()
        except OSError:
            return ""
        # Another type, another attention, adapters: another cache too (nothing is added for the usual one).
        cache = ("q8_0" if SERVER.get("cache_8") else "f16") + SERVER.get("cache_autre", "")
        key = "|".join((str(Path(model_file)), str(info.st_size), str(int(info.st_mtime)), str(int(ctx)), cache))
        return "lutin-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24] + ".bin"

    def _slot_action(self, action, name, timeout=120):
        """POST /slots/0?action=save|restore on the server Lutin started (at its root, not under /v1)."""
        port = int(self.config().get("port") or DEFAULT_PORT)
        request = urllib.request.Request(
            "http://127.0.0.1:%d/slots/0?action=%s" % (port, action),
            data=json.dumps({"filename": name}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self._server_key()},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            answer = json.loads(response.read().decode("utf-8") or "{}")
        if isinstance(answer, dict) and answer.get("error"):
            raise ValueError(str(answer["error"])[:200])

    def save_slot(self):
        """Keep the cache of the conversation on disk before the server stops: when this model comes back, its long
        start is read again in a quarter of the time (measured). Never during the search for the best setting, never in
        router mode, and a failure only costs that gain."""
        process, name = SERVER.get("proc"), SERVER.get("slot")
        if not name or process is None or process.poll() is not None or not SERVER.get("pret"):
            return
        if SERVER.get("essai_moe") is not None or SERVER.get("modele") == ROUTER:
            return
        if secret_detector.held_total() != SERVER.get("secrets_au_depart"):
            # a turn saw a secret since this server started: its tokens may be in the cache, never on disk (ADR 0037)
            (engines.CONTEXT.get("journal") or (lambda text: None))(
                "Cache de la conversation non gardé : un secret a été vu depuis le démarrage de llama-server."
            )
            return
        try:
            self._slot_action("save", name)
        except (urllib.error.URLError, OSError, ValueError) as error:
            (engines.CONTEXT.get("journal") or (lambda text: None))(
                f"llama-server n'a pas gardé le cache de la conversation ({error}) : il sera relu au retour du modèle."
            )
            return
        self._prune_slots()

    def _restore_slot(self):
        name = SERVER.get("slot")
        if not name or not (self._slot_folder() / name).is_file():
            return
        try:
            self._slot_action("restore", name)
            os.utime(self._slot_folder() / name)  # the most recent: kept the longest
        except (urllib.error.URLError, OSError, ValueError) as error:
            (engines.CONTEXT.get("journal") or (lambda text: None))(
                f"llama-server n'a pas repris le cache gardé ({error}) : la conversation est relue."
            )

    def _prune_slots(self):
        """At most SLOTS_KEPT files and SLOTS_MAX_BYTES on disk: the oldest go first."""
        try:
            files = sorted(
                (p for p in self._slot_folder().glob("lutin-*.bin") if p.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            return
        total = 0
        for rank, path in enumerate(files):
            try:
                total += path.stat().st_size
                if rank >= SLOTS_KEPT or total > SLOTS_MAX_BYTES:
                    path.unlink()
            except OSError:
                continue

    def _is_ready(self):
        """Has the server finished loading the model?

        `/health` answers "ok" (503 while loading); an old version without /health: /models is enough.
        """
        try:
            return str(self._json("/health", None, 3).get("status", "ok")) == "ok"
        except urllib.error.HTTPError as error:
            error.close()
            if error.code == 404:
                return OpenAIEngine.is_active(self)
            # 503: it is still loading.
            return False
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def _log_tail(self, most=300):
        """Return the last lines of the server log: three of them on one line, or as many as `most` characters hold."""
        try:
            lines = (self.folder() / "serveur.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()
            if most == 300:
                return " ".join(lines[-3:])[-most:]
            return "\n".join(lines)[-most:]
        except OSError:
            return ""

    def stop_if_idle(self, minutes):
        """Stop the server when nothing was asked of it for this long: its model leaves the graphics card and the memory,
        and comes back by itself with the next message. Returns True when it stopped. Never under an answer, nor while its
        best setting is being looked for."""

        def idle():
            process = SERVER["proc"]
            return (
                process is not None
                and process.poll() is None
                and not SERVER["actifs"]
                and SERVER.get("essai_moe") is None
                and time.monotonic() - SERVER["vu"] >= minutes * 60
            )

        if self.is_external() or not idle():
            return False
        self.save_slot()
        with SERVER["verrou"]:  # a message may have come while the cache was written
            if not idle():
                return False
            self.stop()
        return True

    def stop(self, save=False):
        """Stop the llama-server that Lutin started, if any. During the search for the best setting, a stop from anything
        but the search itself (an unload, an update, a setting) interrupts it: its figures would be wrong. `save` keeps
        the cache of the conversation first (an unload asked by the person)."""
        if save:
            self.save_slot()
        if SERVER.get("essai_moe") is not None and SERVER.get("essai_fil") != threading.get_ident():
            from .. import llamacpp_tuning

            llamacpp_tuning.interrupted()
        with SERVER["verrou"]:
            process = SERVER["proc"]
            SERVER.update({"proc": None, "modele": "", "ctx": 0, "noms": (), "places": 1})
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                process.wait(8)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                except OSError:
                    pass

    def _projector(self, model, path):
        """The image projector that goes with this model, or None."""
        added = self._added_file(model)
        if added is not None:
            eyes = added["projecteur"]
            return eyes if eyes and eyes.is_file() else None
        return projector_beside(path, self.shared().get(str(model)))

    def _ready_adapters(self, model, router):
        """The adapters `model` is to be started with; EngineError when they cannot be used, for the answers would be those
        of another model without a word."""
        adapters = self.adapters(model)
        away = [item["fichier"].name for item in adapters if not item["present"]]
        if away:
            raise EngineError(
                _t(
                    "L'adaptateur « {} » n'est plus là où il était : remets le fichier, ou retire l'adaptateur depuis la carte du modèle (Modèles › Installés)."
                ).format(away[0])
            )
        if router and command_line.preset_adapters(adapters, Path(self.server_ready()).parent) is None:
            raise EngineError(
                _t(
                    "En mode routeur, un adaptateur rangé sur un autre disque que llama.cpp ne marche qu'avec une force de 1 : règle-la à 1, ou désactive le mode routeur."
                )
            )
        return adapters

    def _set_strengths(self, adapters):
        """Give the server that has just started the strength of each adapter, in the order of the command line."""
        if all(item["force"] == 1 for item in adapters):
            return
        port = int(self.config().get("port") or DEFAULT_PORT)
        request = urllib.request.Request(
            "http://127.0.0.1:%d/lora-adapters" % port,
            data=json.dumps([{"id": place, "scale": item["force"]} for place, item in enumerate(adapters)]).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self._server_key()},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                response.read()
        except (urllib.error.URLError, OSError) as error:
            self.stop()
            raise EngineError(_t("llama.cpp n'a pas pris la force des adaptateurs : {}").format(error)) from error

    @staticmethod
    def _cache_said(command):
        """What makes the cache of this server another one than usual, for the name of its file; "" when it is usual."""
        kind = command[command.index("-ctk") + 1] if "-ctk" in command else ""
        kind = "|" + kind if kind not in ("", "q8_0") else ""
        attention = "|fa-off" if "-fa" in command and command[command.index("-fa") + 1 :][:1] == ["off"] else ""
        return kind + attention

    def _model_file(self, model):
        added = self._added_file(model)
        if added is not None:
            if added["taille"] is None:
                raise EngineError(
                    _t("Le fichier de « {} » n'est plus là où il était : {}").format(model, added["fichier"])
                )
            return added["fichier"]
        shared = self.shared().get(str(model))
        if shared is not None and not gguf_parts.first_file(self.models_folder(), model).is_file():
            # An Ollama model: its GGUF file, read in place.
            return shared["fichier"]
        folder = self.models_folder()
        path = gguf_parts.first_file(folder, model).resolve()
        if folder.resolve() not in path.parents or not path.is_file():
            raise EngineError(_t("Modèle introuvable dans {} : « {} ».").format(folder, model))
        if not gguf_parts.is_model_file(path.name):
            # No longer listed, but settings written by 2.0.0rc1 may still name one: llama-server would refuse it.
            raise EngineError(
                _t(
                    "« {} » n'est pas un modèle mais une pièce d'un modèle (projecteur d'images ou tête de prédiction) :"
                    " llama-server ne peut pas la lancer seule. Choisis un autre modèle (Modèles › Installés) ; ce"
                    " fichier peut être supprimé de {}."
                ).format(model, folder)
            )
        return path

    # -- what the page can do
    def status(self):
        """Return the state of the engine as the page shows it (installed, running, version, detail, mode)."""
        if self.is_external():
            active = OpenAIEngine.is_active(self)
            return {
                "installe": True,
                "actif": active,
                "version": "",
                "detail": _t("Connecté à {}").format(self.address())
                if active
                else _t("Le serveur {} ne répond pas.").format(self.address()),
                "mode": "externe",
            }
        exe = self.server_installed()
        with SERVER["verrou"]:
            process = SERVER["proc"]
            running = process is not None and process.poll() is None
            model = SERVER["modele"] if running else ""
        detail = (
            (
                _t("Routeur démarré : {} modèle(s) disponibles, chargés à la demande.").format(len(SERVER["noms"]))
                if model == ROUTER
                else _t("Serveur démarré avec « {} ».").format(model)
            )
            if running
            else (_t("Installé : il démarre à la demande.") if exe or self.server_ready() else _t("Pas installé."))
        )
        program = self.server_ready() is not None
        return {
            "installe": program,
            "actif": running,
            "a_la_demande": program,
            "version": self.version(),
            "detail": detail,
            "mode": "gere",
            "installe_par_lutin": exe is not None,
        }

    def actions(self):
        """Return, for each action, whether it is possible and why."""
        system = common._system()
        empty_reason = _t("Sans objet avec un serveur externe : l'adresse est réglée ci-dessous.")
        if self.is_external():
            return {a: {"possible": False, "raison": empty_reason} for a in engines.ACTIONS}
        exe = self.server_installed()
        by_lutin = exe is not None
        install_action = {
            "possible": not by_lutin
            and system in ("windows", "linux", "macos")
            and not engines.CONTEXT["hors_ligne"](),
            "raison": _t(
                "Télécharge le programme officiel adapté à cette machine (de 25 Mo à environ 700 Mo selon la carte graphique)."
            )
            if not by_lutin
            else _t("Déjà installé."),
        }
        if engines.CONTEXT["hors_ligne"]():
            install_action["raison"] = _t("Mode hors ligne : aucun téléchargement.")
        elif system not in ("windows", "linux", "macos"):
            install_action["raison"] = _t("Système non pris en charge.")
        outside_lutin = self.server_ready() is not None and not by_lutin
        missing_text = _t("Pas installé par Lutin.") if outside_lutin else _t("Pas installé.")
        with SERVER["verrou"]:
            running = SERVER["proc"] is not None and SERVER["proc"].poll() is None
        return {
            "installer": install_action,
            "mettre_a_jour": {
                "possible": by_lutin and not engines.CONTEXT["hors_ligne"](),
                "raison": _t(
                    "Télécharge la dernière version et remplace l'actuelle ; tes modèles et ton dossier sont gardés."
                )
                if by_lutin
                else missing_text,
            },
            "desinstaller": {
                "possible": by_lutin,
                "raison": _t("Supprime le programme (tes modèles restent).") if by_lutin else missing_text,
            },
            "reinstaller": {
                "possible": by_lutin and not engines.CONTEXT["hors_ligne"](),
                "raison": _t("Télécharge de nouveau la dernière version, en gardant tes modèles.")
                if by_lutin
                else missing_text,
            },
            "demarrer": {"possible": False, "raison": _t("Il démarre tout seul quand tu discutes avec un modèle.")},
            "arreter": {
                "possible": running,
                "raison": _t("Arrête le serveur et libère la mémoire.") if running else _t("Il n'est pas démarré."),
            },
        }

    def perform(self, action, progress):
        """Carry out an action: install, reinstall, update, uninstall or stop."""
        if action in ("installer", "reinstaller", "mettre_a_jour"):
            return self.install(progress, reinstall=action != "installer")
        if action == "desinstaller":
            return self.uninstall()
        if action == "arreter":
            return self.stop()
        raise EngineError(_t("Action impossible avec ce moteur."))
