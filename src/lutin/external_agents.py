"""Coding programs of others as agents of a team (3.0 F.3, decision D-5): Aider, Claude Code and Codex, through their own
command line, installed by the person and never modified.

An agent profile may name one of them (`agent_profiles`, field `program`). The agent then works as every other one does,
in an ephemeral copy whose changes are held to its part of the plan, checked and read before they reach the project
(`team`, ADR 0028); only its turn differs: `turn` starts the program in the copy instead of asking a model.

What holds whatever the program:

- **the person's own API key**, from the encrypted store of the online providers, given to that process alone. Lutin
  never reads the session of another program: each one gets an empty configuration folder of its own;
- **the same permissions as a request**: the project must allow the Internet, the strict offline mode refuses, and the
  amount set for a run is reserved on the month's budget before it starts. What it really cost replaces it when the
  program says so; when it does not, the whole amount stays counted;
- **no command** for Aider and Claude Code; Codex runs its own inside its own sandbox. Lutin runs the checks of the plan;
- **no file that usually holds keys** in the copy while the program works (`.env`, `*.pem`...): they are set aside, then
  put back, after a crash too (`_put_back`).

What Lutin cannot do: read what such a program sends, so nothing is masked in it. The screen says so.

Aider can also use a model of this machine through Ollama: then nothing leaves and nothing is spent.
OpenHands is not here: its command line is no longer maintained (its documentation, read on 2026-12-24)."""

from __future__ import annotations

import json
import re
import shutil
import threading
import time
from pathlib import Path

from . import app_context as _context
from . import child_env, command_safety, engines, gate, locality, outbound_log, secret_detector
from .config import replace_retrying
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t
from .providers import budget, prices

RUN_S = 3600  # one run at most, in seconds
BUDGET_DEFAULT, BUDGET_MAX = 1.0, 50.0  # dollars for one run
MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,159}$")  # it goes on a command line
FILES_MAX = 20  # named to Aider, which opens them at once
SAID_MAX = 4000
VERSION_TTL = 600

# provider of Lutin -> how Aider names its models, and the variable its key goes in
AIDER_KEYS = {
    "anthropic": ("anthropic/", "ANTHROPIC_API_KEY"),
    "openai_online": ("openai/", "OPENAI_API_KEY"),
    "openrouter": ("openrouter/", "OPENROUTER_API_KEY"),
    "gemini": ("gemini/", "GEMINI_API_KEY"),
    "mistral": ("mistral/", "MISTRAL_API_KEY"),
}
AIDER_SETTINGS = (".aider.conf.yml", ".aider.model.settings.yml", ".aider.model.metadata.json")
PROGRAMS = {
    "aider": {"name": "Aider", "command": "aider", "page": "https://aider.chat/docs/install.html", "provider": ""},
    "claude": {
        "name": "Claude Code",
        "command": "claude",
        "page": "https://code.claude.com/docs/en/setup",
        "provider": "anthropic",
    },
    "codex": {
        "name": "Codex",
        "command": "codex",
        "page": "https://github.com/openai/codex",
        "provider": "openai_online",
    },
}
_versions: dict = {}


class Refused(ValueError):
    """The program cannot work now; the message says why and what to do."""


# ------------------------------------------------------------------------------------------------- what is installed


def path_of(ident):
    return shutil.which(PROGRAMS[ident]["command"]) or ""


def version(ident):
    """`x.y.z`, or "" when it does not say. Kept ten minutes: some of these programs take seconds to start."""
    from .tools import process

    exe = path_of(ident)
    known = _versions.get(exe)
    if not exe or (known and time.monotonic() - known[0] < VERSION_TTL):
        return known[1] if known and exe else ""
    asked = [exe, "--version"]
    try:
        if command_safety.configured(asked).effect != command_safety.ALLOW:
            raise OSError("not allowed")
        code, output, _reason = process.start_process(asked, False, None, timeout=20)
    except OSError:
        code, output = 1, b""
    found = re.search(rb"\d+(?:\.\d+)+", output) if code == 0 else None
    _versions[exe] = (time.monotonic(), found.group().decode() if found else "")
    return _versions[exe][1]


def _engine(provider):
    return engines.by_id(provider)


def listing():
    """Each program for the page: installed or not, whether its key is there, and the models it can be given."""
    shown = []
    for ident, program in PROGRAMS.items():
        used = [program["provider"]] if program["provider"] else list(AIDER_KEYS)
        ready = [provider for provider in used if _engine(provider).api_key()]
        models = [
            (f"{provider}:{model}" if ident == "aider" else model)
            for provider in ready
            for model in sorted(_engine(provider).chosen())
        ]
        shown.append(
            {
                "id": ident,
                "name": program["name"],
                "page": program["page"],
                "installed": bool(path_of(ident)),
                "version": version(ident),
                "key": bool(ready),
                "provider": program["provider"],
                "local": ident == "aider",  # it can use a model of this machine
                "models": models,
            }
        )
    return shown


def clean(ident, model, amount):
    """`(program, model, budget)` of a profile, checked; ValueError says what is wrong."""
    if ident not in PROGRAMS:
        raise ValueError(_t("Programmes possibles : {}.").format(", ".join(PROGRAMS)))
    if model and not MODEL.match(model):
        raise ValueError(_t("Ce nom de modèle ne peut pas être donné à un programme."))
    if ident == "aider" and model and model.partition(":")[0] not in AIDER_KEYS:
        raise ValueError(_t("Pour Aider, écris le modèle « fournisseur:modèle », ou laisse vide pour celui de ce PC."))
    amount = BUDGET_DEFAULT if amount in (None, 0) else amount
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 0.01 <= amount <= BUDGET_MAX:
        raise ValueError(_t("« {} » : une valeur de {} à {} est attendue.").format("budget", 0.01, BUDGET_MAX))
    return ident, model, round(float(amount), 2)


def provider_of(ident, model):
    """The online provider a run would pay, "" when it uses a model of this machine."""
    return PROGRAMS[ident]["provider"] or (model.partition(":")[0] if model else "")


# --------------------------------------------------------------------------------------------------- how each is asked


def _claude(exe, home, model, amount, _files):
    """`--bare`: the key of the environment only, no hook, no connector, no instruction file. Its tools are to read and to
    edit, so there is no command to approve."""
    argv = [exe, "--bare", "-p", "--output-format", "stream-json", "--verbose", "--no-session-persistence"]
    argv += ["--permission-mode", "acceptEdits", "--tools", "Read,Edit,Write,Glob,Grep"]
    argv += ["--setting-sources", "user", "--strict-mcp-config", "--max-budget-usd", f"{amount:.2f}"]
    return argv + (["--model", model] if model else []), {"CLAUDE_CONFIG_DIR": str(home)}, "ANTHROPIC_API_KEY"


def _codex(exe, home, model, _amount, _files):
    argv = [exe, "exec", "--sandbox", "workspace-write", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config"]
    argv += ["--json", "-o", str(home / "last.txt")]
    return [*argv, *(["-m", model] if model else []), "-"], {"CODEX_HOME": str(home)}, "CODEX_API_KEY"


def _aider(exe, home, model, _amount, files):
    """`model` here is already `provider:model`, or `ollama_chat/<model>` for one of this machine."""
    provider, _, name = model.partition(":")
    env, variable = {}, ""
    if model.startswith("ollama_chat/"):
        env["OLLAMA_API_BASE"] = _m.OLLAMA
    else:
        prefix, variable = AIDER_KEYS[provider]
        model = prefix + name
    for empty in ("aider.yml", "aider.env"):
        (home / empty).write_text("", encoding="utf-8")
    # it also reads its settings, its keys and a `.env` in the person's folder, whatever file it is given
    env |= {"HOME": str(home), "USERPROFILE": str(home)}
    argv = [exe, "--message-file", str(home / "prompt.txt"), "--model", model, "--yes-always"]
    argv += ["--config", str(home / "aider.yml"), "--env-file", str(home / "aider.env")]
    argv += ["--chat-history-file", str(home / "chat.md"), "--input-history-file", str(home / "input")]
    argv += ["--no-auto-commits", "--no-dirty-commits", "--no-gitignore", "--no-auto-lint", "--no-auto-test"]
    argv += ["--no-suggest-shell-commands", "--no-detect-urls", "--no-analytics", "--no-check-update"]
    argv += ["--no-show-release-notes", "--no-show-model-warnings", "--no-stream", "--no-pretty"]
    return argv + [f"--file={file}" for file in files], env, variable


COMMANDS = {"claude": _claude, "codex": _codex, "aider": _aider}


class _Reader:
    """What a program says while it works, in the way each one says it: its last answer, its cost, its errors."""

    def __init__(self, ident, note):
        self.ident, self.note = ident, note
        self.rest, self.said, self.error, self.lines = b"", "", "", []
        self.cost, self.read, self.cached, self.written = None, 0, 0, 0

    def feed(self, chunk):
        *lines, self.rest = (self.rest + chunk).split(b"\n")
        for line in lines:
            try:
                self._line(line.decode("utf-8", "replace").strip())
            except (AttributeError, TypeError, ValueError):
                continue  # another version of the program says it otherwise: the reading goes on

    def end(self):
        self.feed(b"\n")

    def _line(self, line):
        if not line:
            return
        if self.ident == "aider":
            self._aider(line)
            return
        try:
            event = json.loads(line)
        except ValueError:
            self.lines = [*self.lines, line][-20:]
            return
        if isinstance(event, dict):
            (self._claude if self.ident == "claude" else self._codex)(event)

    def _claude(self, event):
        if event.get("type") == "result":
            self.said = str(event.get("result") or "")
            self.cost = event.get("total_cost_usd")
            if event.get("is_error") or str(event.get("subtype") or "success") != "success":
                self.error = self.said or str(event.get("subtype") or "error")
        elif event.get("type") == "assistant":
            for block in (event.get("message") or {}).get("content") or []:
                if block.get("type") == "tool_use":
                    given = block.get("input") if isinstance(block.get("input"), dict) else {}
                    self.note(f"⚙ {block.get('name', '')} {given.get('file_path') or given.get('pattern') or ''}")
                elif block.get("type") == "text" and str(block.get("text") or "").strip():
                    self.note(str(block["text"]))

    def _codex(self, event):
        item = event.get("item") if isinstance(event.get("item"), dict) else {}
        if event.get("type") == "item.completed":
            if item.get("type") == "agent_message":
                self.said = str(item.get("text") or "")
                self.note(self.said)
            elif item.get("type") == "command_execution":
                self.note(f"⚙ {item.get('command', '')}")
            elif item.get("type") == "file_change":
                changed = [str(c.get("path", "")) for c in item.get("changes") or [] if isinstance(c, dict)]
                self.note("⚙ " + ", ".join(changed))
        elif event.get("type") == "turn.completed":
            used = event.get("usage") or {}
            self.read += int(used.get("input_tokens") or 0)
            self.cached += int(used.get("cached_input_tokens") or 0)
            self.written += int(used.get("output_tokens") or 0)
            self.error = ""  # what it said before was a try that it did again (« Reconnecting… 1/5 »)
        elif event.get("type") in ("error", "turn.failed"):
            failure = event.get("error") if isinstance(event.get("error"), dict) else {}
            self.error = str(event.get("message") or failure.get("message") or "error")

    def _aider(self, line):
        self.lines = [*self.lines, line][-60:]
        cost = re.search(r"Cost: \$[\d.]+ message, \$([\d.]+) session", line)
        if cost:
            self.cost = float(cost.group(1).rstrip("."))
        if line.startswith(("Applied edit to", "Creating empty file")):
            self.note("⚙ " + line)
        self.said = "\n".join(self.lines)


# -------------------------------------------------------------------------------------------------------- one run


def _home(mission_id):
    return Path(_m.DATA) / "external_agents" / re.sub(r"[^a-z0-9]", "", str(mission_id))


def _put_back(home, work):
    """The files set aside, back in the copy; what the program wrote under the same name is replaced. Nowhere when the copy
    was thrown away meanwhile: these files are the person's own, and theirs are still in the project."""
    aside = home / "aside"
    if not work.is_dir():
        return
    for file in sorted(aside.rglob("*")) if aside.is_dir() else []:
        if file.is_file():
            target = work / file.relative_to(aside)
            target.parent.mkdir(parents=True, exist_ok=True)
            replace_retrying(file, target)


def recover(missions):
    """At start-up: what a run cut short by a stop of Lutin had set aside goes back in its copy, and its folder goes."""
    folder = Path(_m.DATA) / "external_agents"
    works = {_home(m["id"]).name: m.get("dossier") or "" for m in missions}
    for home in folder.iterdir() if folder.is_dir() else []:
        if works.get(home.name):
            _put_back(home, Path(works[home.name]))
        shutil.rmtree(home, ignore_errors=True)


def _settings_above(work):
    """The settings of Aider in the git project that holds the copy, when the copy is not one itself: it reads them too."""
    if (work / ".git").exists():
        return None
    above = next((folder for folder in work.parents if (folder / ".git").exists()), None)
    return (
        next((above / name for name in (*AIDER_SETTINGS, ".env") if (above / name).is_file()), None) if above else None
    )


def _set_aside(home, work, program):
    from . import ephemeral
    from .batches import holds_keys

    for relative in ephemeral.files_of(work):
        name = Path(relative).name
        # the settings of the project may name a command to run, or another address for the key
        if holds_keys(name) or (program == "aider" and name.lower() in AIDER_SETTINGS):
            target = home / "aside" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            replace_retrying(work / relative, target)


def _model_here():
    """The model of this machine, as Aider names it. Refused when the engine is not Ollama."""
    settings = _m.settings()
    if settings.get("moteur") != engines.OLLAMA or not settings.get("modele") or settings.get("machine"):
        raise Refused(_t("Aider n'utilise un modèle de ce PC qu'avec Ollama : choisis un modèle en ligne pour lui."))
    return "ollama_chat/" + settings["modele"]


def _allowed(provider, project):
    """The engine of the provider, once the project, the offline mode and the key allow it. Raises `Refused`."""
    engine = _engine(provider)
    refused = gate.refusal(locality.INTERNET, engine.address(), project, engine.name)
    if refused is not None:
        raise Refused(str(refused))
    if not engine.api_key():
        raise Refused(_t("Il manque la clé de {} : Modèles › En ligne.").format(engine.name))
    return engine


def _cost(reader, provider, model, amount):
    """Dollars of the run: what the program says, else its tokens at their price, else the whole amount reserved."""
    if isinstance(reader.cost, (int, float)) and not isinstance(reader.cost, bool):
        return max(0.0, float(reader.cost))
    price = prices.of(provider, model.partition(":")[2] or model) if model and reader.read else None
    return prices.cost(price, reader.read, reader.written, reader.cached) if price else amount


def run(ident, work, prompt, *, mission_id, project, model="", amount=BUDGET_DEFAULT, files=(), stop=None, note=None):
    """One run of the program in the copy `work`: `{"said", "error", "cost", "stopped"}`. Raises `Refused`, or
    `budget.Exceeded`, before anything starts."""
    from .tools import process

    exe, work, provider = path_of(ident), Path(work), provider_of(ident, model)
    if not exe:
        raise Refused(_t("{} n'est pas installé sur cette machine.").format(PROGRAMS[ident]["name"]))
    if ident == "aider" and (found := _settings_above(work)):
        raise Refused(
            _t("Aider lirait aussi {}, hors de la copie de l'agent : déplace ce fichier d'abord.").format(found)
        )
    asked = model or (_model_here() if ident == "aider" else "")
    key = _allowed(provider, project).api_key() if provider else ""
    home = _home(mission_id)
    _put_back(home, work)  # a run a crash cut short
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    (home / "prompt.txt").write_text(prompt, encoding="utf-8")
    argv, env, variable = COMMANDS[ident](exe, home, asked, amount, _existing(work, files))
    decided = command_safety.configured(argv)
    if decided.effect != command_safety.ALLOW:
        raise Refused(_t("commande toujours refusée sans ton accord ({})").format(decided.reason))
    if variable:
        env[variable] = key

    def hide(text):
        return secret_detector.redact(str(text).replace(key, "…") if key else str(text))

    reader = _Reader(ident, lambda line: note(hide(" ".join(line.split()))[:160]) if note and line.strip() else None)
    send = f"{ident}-{mission_id}-{time.time_ns()}"
    if provider:
        budget.reserve(send, provider, amount, "")
    before, reason, code = {p.name for p in work.iterdir()}, None, None
    try:
        _set_aside(home, work, ident)
        with (home / "prompt.txt").open("rb") as given:
            code, output, reason = process.start_process(
                argv,
                False,
                str(work),
                stop,
                timeout=RUN_S,
                env=child_env.minimal(given=env),
                stdin=given,
                watch=reader.feed,
            )
        reader.end()
    finally:
        _put_back(home, work)
        _tidy(work, before)
        ran = code is not None or reason is not None
        cost = _cost(reader, provider, model, amount) if provider and ran else 0.0
        if provider:
            budget.settle(send, provider, project, cost, reader.read, reader.written)
            outbound_log.note(
                outbound_log.AGENT,
                service=PROGRAMS[ident]["name"],
                address=_engine(provider).address(),
                detail=model,
                ok=code == 0,
                project=project,
                cost=cost,
            )
        shutil.rmtree(home, ignore_errors=True)
    said, error = hide(reader.said).strip()[-SAID_MAX:], reader.error
    if reason == "delai":
        error = _t("il n'a pas fini en {} minutes").format(RUN_S // 60)
    elif reason is None and code != 0 and not error:
        last = [line for line in output.decode("utf-8", "replace").splitlines() if line.strip()][-3:]
        error = " ".join(reader.lines[-3:] or last) or _t("code de sortie {}").format(code)
    return {"said": said, "error": hide(error)[:600], "cost": round(cost, 4), "stopped": reason == "stop"}


def _existing(work, files):
    found = [file for file in files if (work / file).is_file()]
    return found if len(found) <= FILES_MAX else []


def _tidy(work, before):
    """Aider leaves its cache of the project at the top of the folder: not a change of the agent."""
    for path in work.glob(".aider*"):
        if path.name not in before:
            shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)


def turn(m):
    """The turn of an agent whose profile names a program: one run, then its report or a question for the person. Returns
    True (`mission.advance`)."""
    from . import mission

    program, stop = m["programme"], threading.Event()
    mission.ALIVE["arrets"][m["id"]] = stop
    name = PROGRAMS.get(program["id"], {}).get("name", program["id"])
    journal = list(m.get("journal") or [])

    def note(line):
        journal.append(line)
        try:
            mission.modify(m["id"], message=line, journal=journal[-mission.MAX_LOG :])
        except ValueError:
            pass  # deleted meanwhile

    began, answer, error = time.monotonic(), {}, ""
    note(_t("{} travaille…").format(name))
    asked = [m["cahier"], m.get("note") or "", m.get("controle_echoue") or ""]
    asked.append(_t("Termine par un court bilan de ce que tu as changé et de ce qui reste imparfait."))
    mission.modify(m["id"], lance=True)  # Lutin may stop meanwhile: `mission.recover` then asks before it starts again
    try:
        answer = run(
            program["id"],
            m["dossier"],
            "\n\n".join(part for part in asked if part),
            mission_id=m["id"],
            project=m["travail"],
            model=program.get("model") or "",
            amount=program.get("budget") or BUDGET_DEFAULT,
            files=m.get("fichiers") or (),
            stop=stop,
            note=note,
        )
        error = answer["error"]
    except (Refused, budget.Exceeded, OSError) as refused:
        error = secret_detector.redact(str(refused))[:600]
    finally:
        mission.ALIVE["arrets"].pop(m["id"], None)
    current = mission.find(m["id"])
    if current is None:
        return True
    fields = {
        "tours": current["tours"] + 1,
        "message": "",
        "lance": False,
        "secondes": round(float(current.get("secondes") or 0) + time.monotonic() - began, 1),
        "depense": round(float(current.get("depense") or 0) + answer.get("cost", 0), 4),
    }
    if answer.get("stopped") or current["etat"] != "en_cours":
        if current["etat"] == "en_cours":
            fields.update(etat="pause", message=_t("Arrêtée par toi. Écris « continue » ou clique sur Reprendre."))
        mission.modify(m["id"], **fields)
        return True
    if current.get("note") == m.get("note"):
        fields["note"] = ""
    if error:
        # money may have been spent: never tried again without the person
        question = _t("{} s'est arrêté : {}\nCorrige la cause, puis réponds pour qu'il réessaie.").format(name, error)
        mission.modify(m["id"], etat="bloquee", question=question, **fields)
        return True
    mission.modify(m["id"], controle_echoue="", **fields)
    mission.report(m["id"], "terminee", answer["said"] or _t("{} n'a rien écrit.").format(name))
    return True


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _versions)
