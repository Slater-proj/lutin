"""Where Lutin keeps its files, what each place weighs, and the Ollama models folder (visible and changeable).

Nothing is hidden: the "Locations" page lists every folder used, with its size and the free space of the disk that holds
it. Sizes are measured with a time limit (a huge folder or a slow network share does not block the page) and kept for
one minute.
"""

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from .config import LONG_WAIT, replace_retrying
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import health
from .i18n import t as _t
from . import app_context as _context

MEASURE_TIMEOUT = 2.0


def docker():
    """True when Lutin runs in Docker (the LUTIN_DOCKER variable)."""
    return bool(os.environ.get("LUTIN_DOCKER"))


def read_models_config():
    """The models folder set in Lutin's configuration ('' if there is none).

    `null` or a meaningless value counts as absent.
    """
    value = (_m.read_config().get("emplacements") or {}).get("modeles")
    return value.strip() if isinstance(value, str) and value.strip() and value.strip().lower() != "null" else ""


def _seen_file():
    return _m.DATA / "dossier_modeles_vu.json"


def remember_seen_folder(folder):
    """Keeps the models folder that Ollama used when it answered (and that held models).

    If Ollama is ever started again WITHOUT its usual setting (for example started by Lutin before the Ollama app
    applied it, or after a restart), it would fall back to the empty default folder, and all the models would seem
    lost. With this memory, Lutin knows where they are.
    """
    folder = str(folder or "").strip()
    if not folder or not (Path(folder) / "manifests").is_dir():
        return
    try:
        _m.write_atomic(_seen_file(), json.dumps({"dossier": folder}))
    except OSError:
        pass


def seen_folder():
    """The last models folder seen by Ollama, if it still exists and holds models; '' otherwise."""
    try:
        seen = str(json.loads(_seen_file().read_text(encoding="utf-8")).get("dossier") or "")
    except (OSError, ValueError, AttributeError):
        return ""
    return seen if seen and (Path(seen) / "manifests").is_dir() else ""


SUBFOLDERS = (
    "",
    "Ollama",
    "ollama",
    "models",
    "Ollama/models",
    "ollama/models",
    "OLLAMA/models",
    "Models/Ollama",
    "models/ollama",
)


RE_FROM = re.compile(r"^FROM\s+(.+)$", re.M)
RE_BLOB = re.compile(r"^(.*)[\\/]blobs[\\/][^\\/]+$")
_REAL = {"t": 0.0, "v": "", "nom": ""}


def from_modelfile(text):
    """The models folder, from the "Modelfile" of an installed model.

    Its FROM line gives the path of the real file (.../models/blobs/sha256-...). '' if none is found.
    """
    for raw in RE_FROM.findall(text or ""):
        m = RE_BLOB.match(raw.strip().strip('"'))
        if m:
            return m.group(1)
    return ""


def folder_reported_by_ollama(now=time.time):
    """The models folder as Ollama ITSELF uses it: it is asked (the Modelfile of an installed model).

    Nothing is guessed from variables that are not necessarily the server's own: the Ollama app's setting, for example,
    is not visible to Lutin. Kept for one minute. '' if Ollama is stopped or has no model.
    """
    if now() - _REAL["t"] < 60:
        return _REAL["v"]
    found = ""
    try:
        state = _m.ollama_state()
        if state["actif"]:
            from . import agent

            for name in state["installes"][:3]:
                try:
                    found = from_modelfile(agent.ollama_json("/api/show", {"model": name}, 5).get("modelfile"))
                except (OSError, ValueError):
                    continue
                if found:
                    break
    except (OSError, ValueError, KeyError):
        found = ""
    _REAL.update(t=now(), v=found)
    if found:
        remember_seen_folder(found)
    return found


def models_folder():
    """The Ollama models folder.

    The one Ollama says it uses, if it answers; else the OLLAMA_MODELS variable; else Lutin's configuration; else the
    usual
    place.
    """
    real = folder_reported_by_ollama()
    return Path(real or os.environ.get("OLLAMA_MODELS") or read_models_config() or (Path.home() / ".ollama" / "models"))


def set_models_folder(path):
    """Changes the models folder (configuration, the Windows user variable, this process). Models already downloaded are NOT moved.

    Returns the folder kept.
    """
    path = str(path or "").strip().strip('"')
    if not path:
        raise ValueError(_t("Indique un dossier."))
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise ValueError(_t("Donne un chemin complet (par exemple D:\\Modeles)."))
    if docker():
        raise ValueError(
            _t(
                "Dans Docker, le dossier des modèles est le volume monté sur /models : il se change dans le fichier docker-compose."
            )
        )
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".lutin-essai"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        raise ValueError(_t("Ce dossier n'est pas utilisable ({}).").format(e)) from e
    cfg = _m.read_config()
    cfg.setdefault("emplacements", {})["modeles"] = str(p)
    _m.write_config(cfg)
    os.environ["OLLAMA_MODELS"] = str(p)
    _m.ENV_OLLAMA["OLLAMA_MODELS"] = str(p)
    if os.name == "nt":
        from . import setup_wizard

        setup_wizard.set_variables_user({"OLLAMA_MODELS": str(p)}, "windows")
    health.forget_measures("disques")
    _REAL["t"] = 0.0  # Ollama's answer is asked again (it changes only when Ollama restarts)
    return p


def size_of(path):
    """The size in bytes of a folder (measured with a time limit), 0 if it is not a folder, None if it cannot be read."""
    try:
        return health.folder_size(path, MEASURE_TIMEOUT) if Path(path).is_dir() else 0
    except OSError:
        return None


def location_row(key, name, path, explanation, **extra):
    """One row of the locations page: {cle, nom, chemin, explication, existe, taille, disque} plus the `extra` fields.

    `mesurer=False` in `extra` skips the size measurement.
    """
    path = Path(path)
    disk = health.disk_space(path)
    return dict(
        {
            "cle": key,
            "nom": name,
            "chemin": str(path),
            "explication": explanation,
            "existe": path.exists(),
            "taille": size_of(path) if extra.pop("mesurer", True) else None,
            "disque": {"libre": disk["libre"], "total": disk["total"], "racine": disk["racine"]} if disk else None,
        },
        **extra,
    )


def list_locations():
    """Every place used: [{cle, nom, chemin, explication, existe, taille, disque}], and the detail of the data folder."""
    from . import config

    folders = config.folders()
    config_file = _m.config_path()
    rows = [
        location_row(
            "programme",
            _t("Programme"),
            Path(sys.prefix),
            _t("Lutin et son Python (supprimés par la désinstallation)."),
        )
    ]
    rows.append(
        location_row(
            "config",
            _t("Configuration de Lutin"),
            config_file.parent if config_file else folders["config"],
            _t("config.json : niveau d'accès, dossiers de travail, langue."),
        )
    )
    rows.append(
        location_row(
            "donnees",
            _t("Données"),
            _m.DATA,
            _t("Conversations, images et fichiers joints, sauvegardes avant import, journal, réglages."),
        )
    )
    rows.append(location_row("memoire", _t("Mémoire"), _m.MEMORY, _t("Contexte du projet et notes de l'assistant.")))
    rows.append(
        location_row(
            "cache",
            _t("Cache (fichiers temporaires)"),
            folders["cache"],
            _t("Catalogue et numéro de version récupérés en ligne (sans risque à supprimer)."),
        )
    )
    ollama = _m.ollama_state()
    models_row = location_row(
        "modeles",
        _t("Modèles d'Ollama"),
        models_folder(),
        _t("Les modèles téléchargés : c'est en général le plus gros."),
        mesurer=False,
        modifiable=not docker(),
        source="ollama"
        if folder_reported_by_ollama()
        else ("OLLAMA_MODELS" if os.environ.get("OLLAMA_MODELS") else ("config" if read_models_config() else "defaut")),
    )
    if ollama["actif"] and ollama.get("tailles"):
        # The sum announced by Ollama: exact and instant.
        models_row["taille"] = sum(ollama["tailles"].values())
    else:
        models_row["taille"] = size_of(models_folder())
    rows.append(models_row)
    rows.extend(
        location_row(
            "travail:" + entry["id"],
            _t("Dossier de travail : {}").format(entry["nom"]),
            entry["chemin"],
            _t("Les fichiers que Lutin peut lire et, avec ton accord, modifier."),
            mesurer=False,
        )
        for entry in _m.works_state().get("liste") or []
    )
    detail = []
    try:
        detail.extend(
            {"nom": sub.name, "taille": size_of(sub)}
            for sub in sorted(p for p in Path(_m.DATA).iterdir() if p.is_dir())
        )
    except OSError:
        pass
    return {"lignes": rows, "donnees_detail": sorted(detail, key=lambda x: -(x["taille"] or 0))[:8]}


def _gauge():
    if os.environ.get("LUTIN_DEMO"):
        # Documentation screenshots: a fake disk and a fake path.
        ollama = _m.ollama_state()
        return {
            "chemin": r"C:\Users\demo\.ollama\models",
            "libre": 412 * 10**9,
            "total": 931 * 10**9,
            "modeles": sum((ollama.get("tailles") or {}).values()),
            "racine": "C:\\",
        }
    folder = models_folder()
    disk = health.disk_space(folder)
    if not disk:
        return None
    ollama = _m.ollama_state()
    return {
        "chemin": str(folder),
        "libre": disk["libre"],
        "total": disk["total"],
        "modeles": sum((ollama.get("tailles") or {}).values()),
        "racine": disk["racine"],
    }


def models_gauge():
    """The free space of the disk that holds the models: {chemin, libre, total, modeles} (bytes), or None if the disk does not answer.

    Kept for a few seconds: the page asks for it at each refresh.
    """
    return health.memo("jauge", _gauge)


# --- Changing the models folder: copy of the models already downloaded, throughput ------------------------------
COPY = {"etat": "", "fait": 0, "total": 0, "fichier": "", "erreur": "", "source": "", "cible": ""}
_copy_lock = threading.Lock()
TEST_THROUGHPUT_MB = 16
# Below this, loading a big model takes minutes: the user is warned.
SLOW_THROUGHPUT_MB_S = 100


def measure_throughput(folder):
    """Write speed in MB/s to this folder (a 16 MB test file, deleted afterwards), or None if the write fails.

    A slow network share shows up at once.
    """
    probe_file = Path(folder) / ".lutin-debit"
    block = os.urandom(1024 * 1024)
    try:
        start = time.time()
        with open(probe_file, "wb") as out:
            for _ in range(TEST_THROUGHPUT_MB):
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
        duration = max(time.time() - start, 1e-3)
        return round(TEST_THROUGHPUT_MB / duration, 1)
    except OSError:
        return None
    finally:
        probe_file.unlink(missing_ok=True)


def analyze_folder(path):
    """What to know before using this folder for models: network or local, speed, free space, models already there."""
    from . import workspaces

    p = Path(str(path).strip().strip('"'))
    network = workspaces.is_network(p) or (os.name == "nt" and p.drive[:1].isalpha() and _network_drive(p.drive))
    warnings = []
    done, present = workspaces.with_timeout(p.is_dir, 4)  # an off share must not freeze the page
    present = bool(done and present)
    speed = measure_throughput(p) if present else None
    if network:
        warnings.append(
            _t(
                "C'est un dossier réseau : Ollama relit le modèle depuis le réseau à chaque chargement (un modèle de 17 Go prend plusieurs minutes sur un réseau gigabit) et ne marche plus si le NAS est éteint ou injoignable."
            )
        )
        if p.drive[:1].isalpha() and not workspaces.is_network(p):
            warnings.append(
                _t(
                    "Préfère l'adresse réseau complète (\\\\serveur\\partage\\dossier) à une lettre de lecteur : une lettre mappée n'existe pas pour Ollama quand il tourne en service ou dans une autre session."
                )
            )
    if speed is not None and speed < SLOW_THROUGHPUT_MB_S:
        warnings.append(
            _t(
                "Débit d'écriture mesuré : {} Mo/s. C'est lent pour des modèles de plusieurs Go : prévois {} min pour copier 17 Go."
            ).format(speed, round(17 * 1024 / max(speed, 1) / 60))
        )
    disk = health.disk_space(p)
    previous = models_folder()
    return {
        "chemin": str(p),
        "reseau": bool(network),
        "debit": speed,
        "avertissements": warnings,
        "libre": disk["libre"] if disk else None,
        "existe": present,
        "modeles_ici": present and (p / "manifests").is_dir(),
        "source": str(previous),
        "source_existe": previous.is_dir(),
        "source_octets": installed_models_size(),
    }


def _network_drive(letter):
    """True if the drive letter is a network drive (Windows)."""
    try:
        import ctypes

        return ctypes.windll.kernel32.GetDriveTypeW(letter + "\\") == 4  # DRIVE_REMOTE
    except (AttributeError, OSError):
        return False


def installed_models_size():
    """The total size of the models Ollama has installed (0 when Ollama is stopped)."""
    ollama = _m.ollama_state()
    return sum((ollama.get("tailles") or {}).values()) if ollama.get("actif") else 0


def _files(source):
    """The files of the models folder: its blobs and manifests."""
    for sub in ("blobs", "manifests"):
        root = Path(source) / sub
        if root.is_dir():
            for f in root.rglob("*"):
                if f.is_file():
                    yield f


def copy_models(target):
    """Copies the models already downloaded (blobs and manifests) to the new folder, in the background.

    The source is NEVER deleted here. A file already copied (same size) is skipped, so the copy can be run again.
    """
    source, target = models_folder(), Path(target)
    if source.resolve() == target.resolve():
        raise ValueError(_t("C'est déjà le dossier des modèles."))
    if not source.is_dir():
        raise ValueError(_t("Il n'y a pas de modèle à copier : le dossier actuel n'existe pas."))
    if str(target.resolve()).startswith(str(source.resolve()) + os.sep):
        raise ValueError(_t("Le nouveau dossier ne peut pas être dans l'ancien."))
    files = list(_files(source))
    total = sum(f.stat().st_size for f in files)
    disk = health.disk_space(target)
    if disk and total > disk["libre"] * 0.98:
        raise ValueError(
            _t("Pas assez de place : il faut {} Go et il en reste {} sur ce disque.").format(
                round(total / 1e9, 1), round(disk["libre"] / 1e9, 1)
            )
        )
    with _copy_lock:
        if COPY["etat"] == "en cours":
            raise ValueError(_t("Une copie est déjà en cours."))
        COPY.update(etat="en cours", fait=0, total=total, fichier="", erreur="", source=str(source), cible=str(target))

    def work():
        try:
            for f in files:
                dest = target / f.relative_to(source)
                COPY["fichier"] = f.name[:40]
                if dest.is_file() and dest.stat().st_size == f.stat().st_size:
                    COPY["fait"] += f.stat().st_size
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".lutin-tmp")
                with open(f, "rb") as source_file, open(tmp, "wb") as out:
                    while True:
                        chunk = source_file.read(8 * 1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        COPY["fait"] += len(chunk)
                replace_retrying(tmp, dest, LONG_WAIT)
            mismatched = [
                f.name
                for f in files
                if not (target / f.relative_to(source)).is_file()
                or (target / f.relative_to(source)).stat().st_size != f.stat().st_size
            ]
            if mismatched:
                raise OSError(
                    _t("Copie incomplète : {} fichier(s) différent(s) ({}).").format(
                        len(mismatched), ", ".join(mismatched[:3])
                    )
                )
            COPY["etat"] = "fini"
        except OSError as e:
            COPY.update(etat="erreur", erreur=str(e))

    threading.Thread(target=work, daemon=True, name="copie-modeles").start()
    return dict(COPY)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, COPY, _REAL, initial=True)
