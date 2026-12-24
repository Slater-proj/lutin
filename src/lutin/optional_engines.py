"""Optional engines for very large models: Strata, Basalt and Basalt-Ada (3.0 E.7, ADR 0060).

Each is a community project led by one person. The person installs it; Lutin says whether this machine's graphics card can
run it, and reaches it through the OpenAI-compatible engine like any other server: there is no second way to answer.

- **Strata** keeps its models and its server itself (its desktop app, or `strata launch`): Lutin only looks whether it
  answers.
- **Basalt** and its fork for the RTX 40 cards, **Basalt-Ada**: from the folder the person unpacked or built, Lutin starts
  `basalt serve` on this machine only, with a settings file of its own, and stops it. It reads its own `.basalt` files. A GGUF
  can be **converted into a separate file**: the space it needs is checked first, the GGUF is never touched, and a
  conversion that fails leaves nothing behind.

The commands come from the projects' documentation (read on 2026-12-24); **none of the three was run with a model by
Lutin**. Colibri, the fourth optional engine, has its own module (`colibri`)."""

import atexit
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import app_context as _context
from . import child_env, command_safety, engines, gguf_parts, local_ports, model_fit, process_limits
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

FILE = "moteurs_optionnels.json"
HOST, PORT = "127.0.0.1", 8080  # what the three listen on by default; never another address
ADDRESS = f"http://{HOST}:{PORT}"
START_S = 30  # to answer; the model then loads behind, for minutes
CONVERT_S = 6 * 3600
SPARE = 1.1  # a pack is about the size of its GGUF: a tenth more is asked
KEEP_FREE = 5_000_000_000  # bytes left on the disk after a conversion
WINDOW_LEAST = 8192
PACK = ".basalt"

KNOWN = {
    "strata": {"name": "Strata", "site": "https://github.com/Niko1221/Strata", "own_format": False},
    "basalt": {"name": "Basalt", "site": "https://github.com/jesdga95/basalt", "own_format": True},
    "basalt-ada": {"name": "Basalt-Ada", "site": "https://github.com/ilfarpro/basalt-ada", "own_format": True},
}
SYSTEMS = {"strata": ("windows", "linux", "macos"), "basalt": ("windows", "linux"), "basalt-ada": ("windows", "linux")}

# (what the name of an NVIDIA card holds, its CUDA compute capability). « Ada » before the numbers: an « RTX 5000 Ada » is
# not a card of the RTX 50 series, nor is a « Quadro RTX 5000 ».
LEVELS = (
    (r"blackwell", 12.0),
    (r"\bada\b", 8.9),
    (r"quadro rtx", 7.5),
    (r"geforce rtx 50\d\d", 12.0),
    (r"geforce rtx 40\d\d", 8.9),
    (r"geforce rtx 30\d\d|rtx a\d{4}", 8.6),
    (r"geforce rtx 20\d\d|gtx 16\d\d", 7.5),
    (r"gtx 10\d\d|quadro p\d|tesla p\d", 6.1),
)

_cancel = {"event": None}  # set to stop the conversion under way
TASK = {"kind": "", "engine": "", "running": False, "text": "", "error": "", "done": 0, "total": 0}
RUNNING = {"engine": "", "process": None, "limits": None}  # the server Lutin started; `limits` ends it with Lutin
ENDED = {"engine": "", "text": ""}  # one that stopped by itself after it answered, and the end of its log
LEFT = "conversion.txt"  # the file being written, so that one left by a Lutin that was killed is removed later
_lock = threading.Lock()


class OptionalError(ValueError):
    """What stops an optional engine from being started, or a file from being converted, in words for the person."""


# ------------------------------------------------------------------------------------------------ what the machine allows


def level(name):
    """The CUDA compute capability of a card from its name, or None when the name says nothing."""
    return next((value for pattern, value in LEVELS if re.search(pattern, str(name), re.IGNORECASE)), None)


def _system():
    return {"win": "windows", "dar": "macos"}.get(sys.platform[:3], "linux")


def verdict(ident, cards, system, docker=False):
    """`(possible, why)`: can this engine run here? `cards`: `(name, maker)` of each. A card whose name says nothing is not
    refused: the engine's own check decides."""
    if docker:
        return False, _t("Pas dans Docker : le conteneur n'a pas ce qu'il lui faut.")
    if system not in SYSTEMS[ident]:
        return False, _t("Il n'existe pas pour ce système.")
    if ident == "strata" and any(maker in ("amd", "apple", "intel") for _name, maker in cards):
        return True, ""
    nvidia = [name for name, maker in cards if maker == "nvidia"]
    if not nvidia:
        return False, _t("Il demande une carte graphique, et Lutin n'en a pas reconnu une qui convienne.")
    levels = [level(name) for name in nvidia]
    best = max((value for value in levels if value), default=None)
    if best is None:
        return True, _t("Lutin ne reconnaît pas ta carte ({}) : vérifie dans sa documentation.").format(nvidia[0])
    if ident == "strata":
        if best >= 7.5:
            return True, ""
        return True, _t("Sur ta carte ({}), son auteur le dit à l'essai seulement.").format(nvidia[0])
    if ident == "basalt":
        return (
            (True, "")
            if best >= 12
            else (False, _t("Il demande une carte NVIDIA RTX 50 ; la tienne : {}.").format(nvidia[0]))
        )
    if 8.9 in levels:
        return True, ""
    if best >= 12:
        return False, _t("Il est fait pour les cartes RTX 40 : la tienne marche avec Basalt.")
    return False, _t("Il demande une carte NVIDIA RTX 40 ; la tienne : {}.").format(nvidia[0])


# ------------------------------------------------------------------------------------------------------- what is kept


def _kept():
    try:
        found = json.loads((Path(_m.DATA) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def folder_of(ident):
    """The folder where the person put this engine, or None."""
    kept = _kept().get(ident)
    return Path(kept) if isinstance(kept, str) and kept else None


def set_folder(ident, path):
    """Remember where the engine is ("" forgets it). OptionalError when nothing of it is there."""
    if ident not in KNOWN or not KNOWN[ident]["own_format"]:
        raise OptionalError(_t("Strata se lance lui-même : il n'a pas de dossier à indiquer."))
    path = str(path or "").strip()
    if path:
        folder = Path(path).expanduser()
        if not folder.is_absolute() or not folder.is_dir():
            raise OptionalError(_t("Ce dossier n'existe pas : {}").format(folder))
        if program(folder) is None:
            raise OptionalError(
                _t(
                    "Le programme « basalt » n'est pas dans ce dossier : choisis celui qui contient « bin » et « serve »."
                )
            )
        path = str(folder)
    with _lock:
        kept = {**_kept(), ident: path}
        target = Path(_m.DATA) / FILE
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".tmp")
        partial.write_text(json.dumps({k: v for k, v in kept.items() if v}, ensure_ascii=False), encoding="utf-8")
        partial.replace(target)


def program(folder):
    """The `basalt` program of this folder, or None."""
    names = ("basalt.exe", "basalt.cmd") if os.name == "nt" else ("basalt",)
    found = next((Path(folder, "bin", name) for name in names if Path(folder, "bin", name).is_file()), None)
    return found if found and os.access(found, os.X_OK) else None  # an archive may be unpacked without that right


def packs(folder):
    """The models of the engine: `{"name", "path", "bytes"}`, a pack in several parts counted once."""
    found = {}
    for file in sorted(Path(folder, "models").glob("*" + PACK)):
        part = re.search(r"-(\d\d)$", file.stem)
        name = file.stem[:-3] if part else file.stem
        entry = found.setdefault(name, {"name": name, "path": "", "bytes": 0})
        entry["bytes"] += file.stat().st_size
        if not part or part.group(1) == "01":
            entry["path"] = str(file)  # the only part the engine is given
    return [entry for entry in found.values() if entry["path"]]


def _python(folder):
    inside = Path(folder, ".venv", *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))
    return inside if inside.is_file() else None


def converter(folder):
    """The converter of this folder, or None: a release may come without it, a copy of the sources has it."""
    script = Path(folder, "tools", "convert", "convert.py")
    return script if script.is_file() and _python(folder) else None


# --------------------------------------------------------------------------------------------------------- the server


def health(address=ADDRESS):
    """What answers at the address: None, or `{"basalt": bool, "loaded": bool, "percent"}`. Only Basalt says `loaded`."""
    if local_ports.down(address):
        return None
    ready = True
    try:
        with urllib.request.urlopen(address + "/health", timeout=2) as answer:
            told = json.loads(answer.read(200_000).decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as refused:  # it answers: without that page, or not ready yet
        told, ready = {}, refused.code < 500
        refused.close()
    except ValueError:
        told = {}  # something answers, not in JSON
    except OSError:
        if not _alive():
            return None
        told = {"loaded": False}  # the one Lutin started, too busy loading its model to answer in time
    told = told if isinstance(told, dict) else {}
    load = told.get("load") if isinstance(told.get("load"), dict) else {}
    percent = load.get("percent")
    return {
        "basalt": "loaded" in told,
        "loaded": bool(told.get("loaded", ready)),
        "percent": percent if isinstance(percent, (int, float)) and not isinstance(percent, bool) else None,
    }


def _alive():
    process = RUNNING["process"]
    return process is not None and process.poll() is None


def running_here():
    """The engine whose server Lutin started and that still runs, or ""."""
    return RUNNING["engine"] if _alive() else ""


def _home():
    return Path(_m.DATA) / "moteurs-optionnels"


def _allowed(argv):
    decided = command_safety.configured(argv)
    if decided.effect != command_safety.ALLOW:
        raise OptionalError(_t("commande toujours refusée sans ton accord ({})").format(decided.reason))
    return argv


def _env():
    """What Lutin gives any program, and where CUDA is: the engine loads its libraries when it starts."""
    return child_env.minimal(given={k: v for k, v in os.environ.items() if k.upper().startswith("CUDA_PATH")})


def _tail(log):
    try:
        return log.read_text(encoding="utf-8", errors="replace")[-600:].strip()
    except OSError:
        return ""


def start(ident, pack, window=0):
    """Start `basalt serve` with this pack. OptionalError says what is missing, with the end of its log when it stops."""
    folder = folder_of(ident) if ident in KNOWN and KNOWN[ident]["own_format"] else None
    found = program(folder) if folder else None
    if found is None:
        raise OptionalError(_t("Indique d'abord le dossier où tu as mis {}.").format(KNOWN[ident]["name"]))
    chosen = next((one for one in packs(folder) if one["name"] == pack), None)
    if chosen is None:
        raise OptionalError(_t("Ce modèle n'est pas dans le dossier « models » du moteur."))
    with _lock:
        if _alive() or health() is not None:
            raise OptionalError(_t("Un serveur répond déjà sur le port {} : arrête-le d'abord.").format(PORT))
        ENDED.update(engine="", text="")
        _m.free_vram(tout=True)  # it needs the card for itself
        home = _home()
        home.mkdir(parents=True, exist_ok=True)
        model = {"model": chosen["path"], "alias": pack, "gpu": 0, "max-context": max(WINDOW_LEAST, int(window or 0))}
        settings = home / f"{ident}.json"
        settings.write_text(
            json.dumps({"version": 2, "models": [model], "server": {"host": HOST, "port": PORT}}), encoding="utf-8"
        )
        log = home / f"{ident}.log"
        with log.open("wb") as output:
            argv = _allowed([str(found), "serve", "--config", str(settings)])
            try:
                process = subprocess.Popen(
                    argv,
                    cwd=str(folder),
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    env=_env(),
                    **({} if os.name == "nt" else {"start_new_session": True}),
                )
            except OSError as error:
                raise OptionalError(_t("{} ne se lance pas : {}").format(KNOWN[ident]["name"], error)) from None
            limits = process_limits.Limits()
            limits.attach(process)  # on Windows, it ends with Lutin whatever way Lutin ends
        RUNNING.update(engine=ident, process=process, limits=limits)
    end = time.monotonic() + START_S
    while time.monotonic() < end:
        if process.poll() is not None:
            RUNNING.update(engine="", process=None, limits=None)
            raise OptionalError(
                _t("{} s'est arrêté au démarrage. Fin de son journal :\n{}").format(KNOWN[ident]["name"], _tail(log))
            )
        if health() is not None:
            return
        time.sleep(0.2)
    stop()
    raise OptionalError(_t("{} ne répond pas après {} s.").format(KNOWN[ident]["name"], START_S))


def stop():
    """Stop the server Lutin started; its name, or "" when there is none. One the person started is left alone."""
    from .tools import kill_tree

    ident = running_here()
    if ident:
        process = RUNNING["process"]
        kill_tree(process.pid)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
    RUNNING.update(engine="", process=None, limits=None)
    return KNOWN[ident]["name"] if ident else ""


# ----------------------------------------------------------------------------------------------------- the conversion


def _size(gguf):
    return sum(Path(name).stat().st_size for name in gguf_parts.files_of(str(gguf)))


def plan(ident, gguf):
    """What a conversion would write: `{"source", "target", "bytes", "free", "fits", "exists"}`. Nothing is written."""
    folder = folder_of(ident) if ident in KNOWN else None
    if folder is None or converter(folder) is None:
        raise OptionalError(
            _t("Son outil de conversion n'est pas dans ce dossier : il est dans la copie de ses sources.")
        )
    gguf = Path(str(gguf or ""))
    if not gguf.is_absolute() or gguf.suffix.lower() != ".gguf" or not gguf.is_file():
        raise OptionalError(_t("Donne le chemin complet d'un fichier GGUF de cette machine."))
    place, _total = gguf_parts.split_of(gguf.name)
    try:
        needed = round(_size(gguf) * SPARE)
    except OSError:
        raise OptionalError(_t("Il manque une partie de ce modèle à côté du fichier.")) from None
    if place != 1 or not gguf_parts.is_model_file(gguf.name):
        raise OptionalError(_t("Ce fichier n'est qu'une partie d'un modèle : donne le premier."))
    target = folder / "models" / (Path(gguf_parts.whole_name(gguf.name)).stem + PACK)
    free = shutil.disk_usage(folder).free
    return {
        "source": str(gguf),
        "target": str(target),
        "bytes": needed,
        "free": free,
        "fits": free - needed >= KEEP_FREE,
        "exists": target.exists(),
    }


def _images(asked):
    """The part that reads images, when it is beside the GGUF; the converter wants to be told when there is none."""
    source = Path(asked["source"])
    beside = gguf_parts.projector_of(source)
    if beside is None:  # one with another name belongs to this model only when the folder holds no other
        files = list(source.parent.glob("*.gguf"))
        images = [file for file in files if "mmproj" in file.name.lower()]
        models = {gguf_parts.whole_name(file.name) for file in files if file not in images}
        beside = images[0] if len(images) == 1 and len(models) == 1 else None
    return ["--mmproj", str(beside)] if beside else ["--no-vision"]


def convert(ident, gguf):
    """Start the conversion of a GGUF into a pack beside the others; `TASK` says where it is."""
    asked = plan(ident, gguf)
    if asked["exists"]:
        raise OptionalError(_t("Ce modèle est déjà converti : {}").format(asked["target"]))
    if not asked["fits"]:
        raise OptionalError(
            _t("Pas assez de place : il faut {} Go, et 5 Go libres ensuite.").format(round(asked["bytes"] / 1e9, 1))
        )
    folder = folder_of(ident)
    partial = Path(asked["target"] + ".partiel")
    argv = [
        str(_python(folder)),
        str(converter(folder)),
        "--gguf",
        asked["source"],
        "--out",
        str(partial),
        *_images(asked),
    ]
    with _lock:
        if TASK["running"]:
            raise OptionalError(_t("Une conversion est déjà en cours."))
        _cancel["event"] = threading.Event()
        TASK.update(kind="convert", engine=ident, running=True, text="", error="", done=0, total=asked["bytes"])
    threading.Thread(target=_convert, args=(argv, folder, partial, asked), daemon=True, name="convert-pack").start()


def _convert(argv, folder, partial, asked):
    from .tools import process

    def told(chunk):
        lines = [line.strip() for line in chunk.decode("utf-8", "replace").splitlines() if line.strip()]
        if lines:
            TASK["text"] = lines[-1][:200]
        try:
            TASK["done"] = partial.stat().st_size
        except OSError:
            pass

    error = ""
    try:
        partial.parent.mkdir(parents=True, exist_ok=True)
        _home().mkdir(parents=True, exist_ok=True)
        (_home() / LEFT).write_text(str(partial), encoding="utf-8")
        if command_safety.configured(argv).effect != command_safety.ALLOW:
            raise OptionalError(
                _t("Son outil de conversion n'est pas dans ce dossier : il est dans la copie de ses sources.")
            )
        code, output, reason = process.start_process(
            argv, False, str(folder), _cancel["event"], timeout=CONVERT_S, env=_env(), watch=told
        )
        if reason == "stop":
            error = _t("Conversion arrêtée : rien n'a été gardé, et le GGUF n'a pas changé.")
        elif reason or code != 0 or not partial.is_file():
            last = [line for line in output.decode("utf-8", "replace").splitlines() if line.strip()][-3:]
            error = _t("La conversion a échoué, et le GGUF n'a pas changé : {}").format(" ".join(last)[:400])
        else:
            partial.replace(asked["target"])
    except Exception as problem:  # noqa: BLE001 — the page must say it: nobody waits for this thread
        error = _t("La conversion a échoué, et le GGUF n'a pas changé : {}").format(problem)
    finally:
        if not _removed(partial):
            error = " ".join((error, _t("Ce fichier n'a pas pu être supprimé : {}").format(partial))).strip()
        TASK.update(
            running=False, error=error, text="" if error else _t("Converti : {}").format(Path(asked["target"]).name)
        )


def _removed(partial, tries=20):
    """Remove what a conversion was writing. False when it is still held (an antivirus, a program that is ending): it is then
    removed the next time the page asks."""
    for _ in range(tries):
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            time.sleep(0.25)
            continue
        with contextlib.suppress(OSError):
            (_home() / LEFT).unlink(missing_ok=True)
        return True
    return False


def _clear_left():
    """The unfinished file of a conversion that a killed Lutin could not remove: only the one it wrote down itself."""
    if TASK["running"]:
        return
    try:
        partial = Path((_home() / LEFT).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return
    if partial.name.endswith(PACK + ".partiel"):
        _removed(partial, 1)


def close():
    """Lutin stops: the conversion ends and what it wrote is removed, then the server."""
    if cancel():
        end = time.monotonic() + 10
        while TASK["running"] and time.monotonic() < end:
            time.sleep(0.05)
    stop()


def cancel():
    """Ask the conversion to stop. False when none runs."""
    if _cancel["event"] is not None:
        _cancel["event"].set()
    return TASK["running"]


# --------------------------------------------------------------------------------------------------------- the page


def view():
    """Each engine for the page. `detected` is false while the graphics cards are not known yet."""
    profile = model_fit.ready_profile()
    cards = [(card.nom, card.fabricant) for card in profile.gpus] if profile else []
    _clear_left()
    if RUNNING["process"] is not None and not _alive():  # it stopped by itself: its log says why
        ident = RUNNING["engine"]
        ENDED.update(engine=ident, text=_tail(_home() / f"{ident}.log"))
        RUNNING.update(engine="", process=None, limits=None)
    answers, here = health(), running_here()
    shown = []
    for ident, engine in KNOWN.items():
        possible, why = verdict(ident, cards, _system(), engines.CONTEXT["en_docker"]())
        folder = folder_of(ident)
        folder = folder if folder and program(folder) else None
        shown.append(
            {
                "id": ident,
                **engine,
                "possible": possible,
                "reason": why,
                "folder": str(folder or ""),
                "packs": packs(folder) if folder else [],
                "converts": bool(folder and converter(folder)),
                "started": here == ident,
                "ended": _t("{} s'est arrêté tout seul. Fin de son journal :\n{}").format(engine["name"], ENDED["text"])
                if ENDED["engine"] == ident
                else "",
            }
        )
    return {
        "detected": profile is not None,
        "engines": shown,
        "address": ADDRESS,
        "server": answers,
        "task": {key: TASK[key] for key in ("kind", "engine", "running", "text", "error", "done", "total")},
    }


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, TASK, initial=True)
_context.register(__name__, RUNNING, initial=True)
_context.register(__name__, _cancel, initial=True)
_context.register(__name__, ENDED, initial=True)
atexit.register(close)
