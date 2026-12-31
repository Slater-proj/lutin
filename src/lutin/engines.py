"""Model engines: what actually runs a language model behind Lutin.

Lutin used to talk to Ollama directly. This layer names what Lutin asks of an engine, so that another one (llama.cpp
server, LM Studio, vLLM, Strata... through their OpenAI-compatible interface) can take Ollama's place without touching
the rest: conversation, tools, memory, missions, connectors.

What an engine can do (`Engine`):
  - chat as a stream (`chat_stream`) or in one go (`chat`): messages travel in Ollama's format (messages, tools, stream
    events {message, done, ...}); an engine of another kind translates at its borders;
  - say whether it answers (`is_active`), which models it offers (`models`), what a model can do (`model_capabilities`) and the
    memory it takes (`in_memory`);
  - describe itself (`strengths`, `weaknesses`, `description`) and say what is POSSIBLE with it (`actions`):
    install, uninstall, reinstall, start, stop, download or delete a model. The page shows only what is possible, with
    the reason for what is not (Docker, system, rights);
  - run these actions as a background task (`launch_task`), whose progress is shown in the status bar.
No dependency, and no import of core.py (no cycle): the Ollama engine is defined in agent.py, next to the functions it
wraps.
"""

import os
import queue
import socket
import sys
import threading
import time

from . import engine_capabilities
from . import locality
from .i18n import t as _t
from . import app_context as _context

OLLAMA = "ollama"
LLAMACPP = "llamacpp"
OPENAI = "openai"  # a server reached by its address alone
EXLLAMAV3 = "exllamav3"
LMSTUDIO = "lmstudio"
COLIBRI = "colibri"
# The servers Lutin installs and starts itself, each an engine of its own (ADR 0020). Before, they were a choice
# (`serveur`) inside the settings of the `openai` engine; such an old setting is read as the engine it names (see
# `chosen_id`), without rewriting anything.
MANAGED_SERVERS = (EXLLAMAV3, LMSTUDIO, COLIBRI)
LOCK = threading.Lock()
# The capability grid: for each function, what the engine does "natif" (itself), "adapte" (Lutin translates or
# completes), "non" (impossible) or "non_teste" (not verified). The conformance suite
# (tests/test_engine_conformance.py) checks every "natif" or "adapte" cell against a fake server: the grid does not lie.
FUNCTIONS = (
    "discuter",
    "flux",
    "arret",
    "outils",
    "reflexion",
    "vision",
    "embeddings",
    "plusieurs_modeles",
    "telechargement",
    "installation",
)
STATES = ("natif", "adapte", "non", "non_teste")
# The engine contract (V2 E-2, PROVIDER-001, D-3): what every engine answers the same way, the five managed ones
# (Ollama, llama.cpp, ExLlamaV3, LM Studio, Colibri) and a server reached by its address. The quirks of each stay inside
# its adapter. `tests/test_engine_conformance.py` plays it on the six engines against fake servers; the grid (FUNCTIONS)
# then says what each one does beyond it.
CONTRACT = {
    "is_active": "True when the engine answers; never raises",
    "models": "{actif, installes, tailles}; actif False when nothing answers; never raises",
    "model_capabilities": "a set of capabilities, or None when the engine does not say",
    "in_memory": "{taille, vram} when the model is loaded, else None",
    "chat": (
        "the whole answer, in Ollama's format, within `timeout`. A refusal raises urllib.error.HTTPError whose body holds"
        " the server's message (the loop shows it); a silent engine raises TimeoutError, an unreachable one"
        " urllib.error.URLError"
    ),
    "chat_stream": (
        "a context manager of events in Ollama's format ({message, done, ...}, {error} inside the stream); the same"
        " exceptions as `chat` before the first event; leaving it closes the connection and stops the generation"
    ),
    "embeddings": "one vector per text, or ValueError when the engine has none",
    "status": "{installe, actif, version, detail}",
    "actions": "{action: {possible, raison}} for each of ACTIONS",
    "grid": "{function: (state, note)} for each of FUNCTIONS, a note for every « non » or « non_teste »",
    "loop_capabilities": "engine_capabilities.EngineCapabilities, consistent with the grid",
}
# The operations an engine must write itself (the others have a default that says « not known » or « not possible »).
REQUIRED = ("is_active", "models", "chat", "chat_stream", "grid")
ENGINES = {}  # identifier -> instance (see `save`)
TASKS = {}  # engine identifier -> {action, statut, texte, fait, total, erreur, debut}
ACTIONS = ("installer", "desinstaller", "reinstaller", "demarrer", "arreter", "mettre_a_jour")
# What the engines need to know about Lutin without importing it (filled in by agent.py): the data folder, Docker,
# offline mode, the machine profile.
CONTEXT = {
    "donnees": lambda: None,
    "en_docker": lambda: False,
    "hors_ligne": lambda: False,
    "profil": lambda: None,
    "profil_attendu": None,
    "dossier_ollama": lambda: None,
    "journal": lambda text: None,  # a line in Lutin's events log
}


def is_local(adresse):
    """Does the address designate this machine (see `locality`, which also knows the containers beside Lutin's)?"""
    return locality.is_this_machine(adresse)


class Engine:
    """The common interface. Attributes describe the engine for the page; methods are what Lutin asks of it."""

    id = ""
    name = ""
    kind = ""  # "ollama" or "openai" (llama.cpp, LM Studio, vLLM, Strata...)
    manages_models = False  # true: Lutin can download and delete models through this engine
    description = ""
    strengths = ()
    weaknesses = ()
    editable_address = False  # true: the engine address is set in the page (external engine)
    online = False  # true: a provider on the Internet that wants a key and bills each request (providers/)
    # true: on the Internet, each request may be billed: it needs a price and room in the month's budget. A program the
    # person runs on a machine of their own (Ollama, llama.cpp) bills nothing, wherever it is.
    bills = False

    # -- what Lutin asks to chat
    def is_active(self):
        """Does the engine answer?"""
        raise NotImplementedError

    def models(self):
        """{actif, installes: [names], tailles: {name: bytes}}: the models the engine offers."""
        raise NotImplementedError

    def model_capabilities(self, model):
        """Set of the model's capabilities ("tools", "thinking", "vision"...), or None if the engine does not say."""
        return

    def in_memory(self, model):
        """{taille, vram} if the model is loaded, else None."""
        return

    def window_limit(self, model):
        """Tokens one request may hold on this engine, as the engine says it, or None when it does not say.

        Ollama is sent the window with every request (`num_ctx`), so it has none of its own. A server started with its own
        window (llama-server `-c`, a model LM Studio loaded with its default) does not read it: the turn fits itself to
        this figure when it is smaller than the setting.
        """
        return

    def load_is_known(self):
        """True if `in_memory` can tell "loaded" from "not loaded".

        Otherwise its None means "the engine does not say", and the page shows nothing rather than being wrong.
        """
        return False

    def reserved_cache(self, model, ctx):
        """Bytes the engine reserves on the card at load time for the cache of a `ctx`-token window.

        Only for an engine that cannot spill over to the processor (the guard counts them with the weights). 0: the
        engine reserves nothing of the kind, or it spills over instead of failing.
        """
        return 0

    # `chat`, `chat_stream` and `embeddings` are called by the outbound gate only (gate.py): it knows where the engine is
    # and what the project lets leave.
    def destination(self):
        """The address the requests go to, or "" for an engine that runs in this process. An engine reached over the network
        MUST say it: the gate decides on it."""
        address = getattr(self, "address", None)
        return str(address() or "") if callable(address) else ""

    def wire(self, method, body):
        """The JSON body this engine sends for `method` ("chat", "chat_stream", "embeddings"): what the outbound log keeps."""
        return body

    def price(self, model):
        """What this model costs when the engine is on the Internet (`providers.prices.of`), or None when nobody gave it: the
        gate then sends it nothing."""
        from .providers import prices

        return prices.of(self.id, model)

    def chat(self, body, timeout=60):
        """A complete answer (no stream): returns the answer dictionary, in Ollama's format."""
        raise NotImplementedError

    def chat_stream(self, body, timeout=900):
        """Context manager yielding the events of a streamed answer, in Ollama's format.

        Events are {message, done, ...}, or {error} on failure. Closing the manager stops the generation.
        """
        raise NotImplementedError

    # -- what the page asks to manage the engine
    def status(self):
        """{installe, actif, version, detail}: the state of the engine itself.

        `a_la_demande`, when it is there and true: nothing runs yet, the first request starts it (see `ready`)."""
        return {"installe": True, "actif": bool(self.is_active()), "version": "", "detail": ""}

    def actions(self):
        """{action: {possible: bool, raison: text}} for each action of ACTIONS.

        "raison" says why an action is not possible (or what it does).
        """
        return {action: {"possible": False, "raison": ""} for action in ACTIONS}

    def perform(self, action, progress):
        """Do an action of `actions()`; `progression(text, done, total)` shows the progress.

        Raises ValueError with a clear message on failure.
        """
        raise ValueError("Action impossible avec ce moteur.")

    def grid(self):
        """{function: (state, note)} for each function of FUNCTIONS: what this engine does, and how (see STATES).

        By default, nothing is verified.
        """
        return dict.fromkeys(FUNCTIONS, ("non_teste", ""))

    def loop_capabilities(self):
        """What the agent LOOP must know to drive this engine (engine_capabilities.EngineCapabilities).

        That is: how tool calls reach the model, whether the start of a request is re-read, what happens when the model
        does not fit in video memory, whether the loop may start the engine. By default, nothing is assumed. The grid
        above says what a person can do with the engine.
        """
        return engine_capabilities.CAUTIOUS

    def start_on_demand(self):
        """Start the engine when the loop finds that it does not answer.

        Called only for an engine whose capabilities say `starts_on_demand`. Raises ValueError, with a clear message,
        when starting is impossible.
        """
        raise ValueError(_t("Ce moteur ne se démarre pas tout seul."))

    def embeddings(self, model, texts, timeout=60):
        """The vectors (lists of numbers) of these texts, for search by meaning. Raises ValueError if unsupported."""
        raise ValueError(_t("Ce moteur ne fournit pas d'embeddings."))

    # -- what a person says (lutin.speech); called by the outbound gate only, which never lets a recording leave
    audio_kinds = ("wav",)  # what `transcribe` reads
    audio_in_chat = False  # true: a message may carry a recording, for a model that hears

    def hears(self, model):
        """True when the engine says that this model understands a recording. Never a guess: False when it does not say."""
        return False

    def transcribe(self, data, kind, model, context=0, timeout=600):
        """The words said in this recording (`data`, of the kind "wav", "mp3" or "flac"). Raises ValueError if unsupported."""
        raise ValueError(_t("Ce moteur n'écoute pas les enregistrements."))

    def downloadable(self):
        """How to get models with this engine: {possible, raison, genre} (genre: "bibliotheque", "huggingface", "aucun")."""
        return {"possible": False, "raison": "", "genre": "aucun"}

    def delete_model(self, name):
        """Delete a model of this engine; the default says that Lutin cannot."""
        raise ValueError(_t("Ce moteur ne supprime pas ses modèles depuis Lutin."))

    def compatibility(self):
        """(possible, reason): can this engine run on THIS machine?

        From the signed catalog (systems, Docker, graphics card maker, engine_catalog.compatibility). An engine absent
        from the catalog, or a machine not measured yet, is never ruled out: the card shows it, the installation will
        say the rest.
        """
        try:
            from . import engine_catalog

            entry = engine_catalog.entry(self.id)
            if not entry:
                return True, ""
            profile = CONTEXT["profil"]()
            makers = (
                None
                if profile is None
                else {getattr(gpu, "fabricant", "") for gpu in (getattr(profile, "gpus", None) or [])}
            )
            system = "windows" if os.name == "nt" else ("macos" if sys.platform == "darwin" else "linux")
            if makers is None:
                # Cards not known yet: only what does not depend on them rules the engine out.
                entry = dict(entry, materiel=[])
            return engine_catalog.compatibility(entry, system, bool(CONTEXT["en_docker"]()), makers or set())
        except Exception:  # noqa: BLE001  (the page never depends on the catalog to display)
            return True, ""

    def card(self):
        """The engine card from the signed catalog (description, strengths, weaknesses, site, tested version).

        None when there is none: the texts written in the code are used then.
        """
        try:
            from . import engine_catalog

            return engine_catalog.engine_card(self.id)
        except Exception:  # noqa: BLE001  (the page never depends on the catalog to display)
            return None

    def view(self, current=False):
        """What the page displays."""
        card = self.card() or {}
        return {
            "id": self.id,
            "nom": self.name,
            "genre": self.kind,
            "gere_modeles": self.manages_models,
            "description": card.get("description") or self.description,
            "courant": bool(current),
            "points_forts": card.get("points_forts") or list(self.strengths),
            "points_faibles": card.get("points_faibles") or list(self.weaknesses),
            "adresse_modifiable": self.editable_address,
            "site": card.get("site", ""),
            "version_testee": card.get("version_testee", ""),
            "remarque": card.get("remarque", ""),
            "source_fiche": "catalogue" if card else "code",
            "grille": [
                {"fonction": function, "etat": state, "note": note}
                for function, (state, note) in (
                    (function, self.grid().get(function, ("non_teste", ""))) for function in FUNCTIONS
                )
            ],
        }


def abandon(reponse):
    """Cut an HTTP connection that is being read, even if another thread is blocked on it.

    The model server sees the connection close and stops generating.
    """
    try:
        reponse.fp.raw._sock.shutdown(socket.SHUT_RDWR)
    except (AttributeError, OSError, ValueError):
        pass


def cut_answer():
    """The last event of a stream that ended before its answer did (the engine crashed, the network dropped): an error, so
    that nobody takes the half received for the whole."""
    return {"error": _t("La réponse a été coupée avant la fin."), "cut": True}


def until_done(events):
    """The events of a stream in Ollama's format, then `cut_answer()` when it ends without having said that it was done."""
    ended = False
    for event in events:
        ended = ended or (isinstance(event, dict) and bool(event.get("done") or event.get("error")))
        yield event
    if not ended:
        yield cut_answer()


class InterruptibleStream:
    """The events of a streamed answer, read in a separate thread so that the Stop button ALWAYS works.

    Both opening the connection (a loading model can take minutes to answer) and reading (a model that freezes) are
    covered. `ouvrir()` returns the engine's stream manager; `stop` is the Stop button's event. When it is set, the
    connection is cut and an event {"__stop__": True} is returned: the caller sees it like any other stop. Engine errors
    (HTTP, network) are raised in the caller, as before.
    """

    def __init__(self, opener, stop, sondage=0.4):
        self.ouvrir, self.stop, self.sondage = opener, stop, sondage
        self.file, self.flux, self.fini = queue.Queue(), None, False

    def _read(self):
        try:
            self.flux = self.ouvrir()
            if self.fini:
                self.abandonner()
                try:
                    # Releases what the engine counts (answers in progress).
                    self.flux.__exit__(None, None, None)
                except Exception:  # noqa: BLE001
                    pass
                return
            with self.flux:
                for event in self.flux:
                    self.file.put(("e", event))
            self.file.put(("fin", None))
        except BaseException as error:  # noqa: BLE001  (raised in the caller)
            self.file.put(("err", error))

    def __enter__(self):
        threading.Thread(target=self._read, daemon=True, name="flux-moteur").start()
        return self

    def __exit__(self, *_):
        self.fini = True
        self.abandonner()
        return False

    def abandonner(self):
        """Cut the connection of the stream being read, if one is open."""
        response = getattr(self.flux, "reponse", None)
        if response is not None:
            abandon(response)

    def __iter__(self):
        while True:
            try:
                kind, value = self.file.get(timeout=self.sondage)
            except queue.Empty:
                if self.stop is not None and self.stop.is_set():
                    self.fini = True
                    self.abandonner()
                    yield {"__stop__": True}
                    return
                continue
            if kind == "e":
                yield value
            elif kind == "fin":
                return
            else:
                raise value


def save(moteur):
    """Register an engine under its identifier and return it."""
    with LOCK:
        ENGINES[moteur.id] = moteur
    return moteur


def entries():
    """The registered engines."""
    with LOCK:
        return list(ENGINES.values())


def ready(status):
    """Can an engine with this `status()` be asked something now? It runs, or it starts by itself at the first request.

    « Does it run » is another question: llama.cpp is stopped whenever nobody uses it, and has no button to start it. What
    asked it to run first refused to measure a model that « Optimise », beside, started without a word."""
    return bool(status.get("actif") or status.get("a_la_demande"))


def by_id(ident):
    """The engine with this identifier; Ollama if the identifier is unknown or empty.

    An old setting must never prevent chatting.
    """
    with LOCK:
        return ENGINES.get(ident) or ENGINES.get(OLLAMA)


def valid(ident):
    """Is this identifier a registered engine?"""
    with LOCK:
        return ident in ENGINES


def chosen_id(stored, legacy_server=""):
    """The engine a stored `moteur` setting names.

    `openai` with the old `serveur` setting of that engine set to one of MANAGED_SERVERS is that server: it was chosen
    in a select inside the settings of the `openai` engine before ADR 0020. Nothing is rewritten here.
    """
    stored = str(stored or OLLAMA)
    legacy_server = str(legacy_server or "")
    return legacy_server if stored == OPENAI and legacy_server in MANAGED_SERVERS else stored


# --------------------------------------------------------------------------- background tasks of an engine
# (installation, uninstallation, start...)


def task(ident):
    """A copy of the current (or last) task of this engine, {} if none."""
    with LOCK:
        return dict(TASKS.get(ident) or {})


def all_tasks():
    """A copy of the tasks of every engine."""
    with LOCK:
        return {ident: dict(entry) for ident, entry in TASKS.items()}


class StartFailed(ValueError):
    """An engine could not start a model, for a reason it knows: the message says it in plain words.

    `reason`: a short code; `actions`: what the page offers beside the message (`frontend/src/lib/engine_failure.ts`)."""

    reason, actions = "unknown", ()


class TaskCancelled(ValueError):
    """The user cancelled the running operation (installation, update, download).

    What was already downloaded is kept: starting again resumes where it stopped.
    """


def cancel_task(ident):
    """Ask the running operation of this engine to stop. True if an operation was running."""
    with LOCK:
        entry = TASKS.get(ident)
        if entry and entry.get("statut") == "en cours":
            entry["annule"] = True
            return True
    return False


END_RESULT_S = 25  # a successful result stays displayed this long in the top bar
END_ERROR_S = 600  # an error stays longer (until it is closed)


def recent_ends(now=None):
    """Engine operations finished recently: [{id, nom, statut (termine | erreur), action, texte}] for the top bar.

    Nothing disappears without saying how it ended.
    """
    now = now or time.time()
    with LOCK:
        result = []
        for ident, entry in TASKS.items():
            if ident not in ENGINES or not entry.get("fin"):
                continue
            age = now - entry["fin"]
            if entry.get("statut") == "termine" and entry.get("resultat") and age < END_RESULT_S:
                result.append(
                    {
                        "id": ident,
                        "nom": ENGINES[ident].name,
                        "statut": "termine",
                        "action": entry.get("action", ""),
                        "texte": entry["resultat"],
                        "fin": entry["fin"],
                    }
                )
            elif entry.get("statut") == "erreur" and age < END_ERROR_S:
                result.append(
                    {
                        "id": ident,
                        "nom": ENGINES[ident].name,
                        "statut": "erreur",
                        "action": entry.get("action", ""),
                        "texte": entry.get("erreur", ""),
                        "fin": entry["fin"],
                    }
                )
        return result


def launch_task(moteur, action, executor=None, synchrone=False):
    """Run `moteur.faire(action, progression)` in a thread (or at once if `synchrone`, for tests).

    One task at a time per engine.
    """
    with LOCK:
        running = TASKS.get(moteur.id)
        if running and running.get("statut") == "en cours":
            raise ValueError(_t("Une opération est déjà en cours avec ce moteur : attends sa fin."))
        TASKS[moteur.id] = {
            "action": action,
            "statut": "en cours",
            "texte": "",
            "fait": 0,
            "total": 0,
            "erreur": "",
            "debut": time.time(),
        }

    def progression(text="", fait=0, total=0):
        with LOCK:
            if TASKS[moteur.id].get("annule"):
                raise TaskCancelled(
                    _t("Opération annulée : ce qui est déjà téléchargé est gardé, relance pour reprendre.")
                )
            TASKS[moteur.id].update({"texte": str(text), "fait": int(fait or 0), "total": int(total or 0)})
            if text:
                TASKS[moteur.id]["dernier"] = str(text)

    def work():
        try:
            (executor or moteur.perform)(action, progression)
            with LOCK:
                # The result stays readable for a while in the top bar: "Installed: Colibri 2.1.0" must not
                # disappear without a word.
                TASKS[moteur.id].update(
                    {
                        "statut": "termine",
                        "resultat": TASKS[moteur.id].get("dernier", ""),
                        "texte": "",
                        "fait": 0,
                        "total": 0,
                        "fin": time.time(),
                    }
                )
            try:
                from . import engine_updates

                # The installed version may have changed: the next check will find out again.
                engine_updates.forget(moteur.id)
            except Exception:  # noqa: BLE001  (unimportant for the task)
                pass
        except Exception as error:  # noqa: BLE001  (the failure is shown in the page, never a trace)
            with LOCK:
                cause = error
                while cause is not None and not isinstance(cause, TaskCancelled):
                    cause = cause.__cause__ or cause.__context__
                if cause is not None:
                    TASKS[moteur.id].update({"statut": "annule", "erreur": "", "texte": "", "fait": 0, "total": 0})
                else:
                    TASKS[moteur.id].update({"statut": "erreur", "erreur": str(error)[:500], "fin": time.time()})

    if synchrone:
        work()
    else:
        threading.Thread(target=work, daemon=True, name="moteur-" + moteur.id).start()
    return task(moteur.id)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, TASKS)
_context.register(__name__, ENGINES, keep="the engines Lutin knows, filled at import by save")
