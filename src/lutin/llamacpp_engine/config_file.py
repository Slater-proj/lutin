"""The engines' settings file (`donnees/moteurs.json`).

Reading and writing it safely, one engine's section, and the small setters that need no engine class (address, key,
folder check).
"""

import json
import os
import re
import threading
import time
from pathlib import Path

from .. import engines, sealed_store, secret_files
from ..i18n import t as _t
from .common import EngineError


def _config_path():
    data_folder = engines.CONTEXT["donnees"]()
    return (Path(data_folder) / "moteurs.json") if data_folder else None


# moteurs.json held for a moment (Windows: being replaced, antivirus): read or replaced again every 50 ms, one second
# at most.
CONFIG_ATTEMPTS = 20

CONFIG_LOCK = threading.Lock()


def read_config():
    """Return the settings of the engines.

    A file held for a moment is read again a little later: read as empty, it used to be rewritten by the caller with
    the single change, and the external engines and their keys were lost.
    """
    path = _config_path()
    data = {}
    for attempt in range(CONFIG_ATTEMPTS):
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path else {}  # no file: the OSError below
            break
        except PermissionError:
            if attempt == CONFIG_ATTEMPTS - 1:
                raise EngineError(
                    _t(
                        "Les réglages des moteurs (moteurs.json) ne se lisent pas : un autre programme les tient. Réessaie dans un moment."
                    )
                ) from None
            time.sleep(0.05)
        except (OSError, ValueError):
            data = {}
            break
    return secret_files.opened(secret_files.ENGINES, data, path.parent) if path and isinstance(data, dict) else {}


def write_config(config):
    """Write the engines' settings atomically (own temporary file, replacement retried), readable by the owner only."""
    path = _config_path()
    if path is None:
        raise EngineError(_t("Dossier de données inconnu."))
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        config = secret_files.sealed(secret_files.ENGINES, config, path.parent)  # the file keeps names only (ADR 0061)
    except sealed_store.SealedError as error:
        raise EngineError(str(error)) from None
    # Two writes at once used to share moteurs.json.tmp.
    with CONFIG_LOCK:
        tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
        try:
            tmp.write_text(json.dumps(config, ensure_ascii=False, indent=1), encoding="utf-8")
            try:
                # It may contain an access key (a 2.2 installation before its migration).
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            for attempt in range(CONFIG_ATTEMPTS):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:
                    if attempt == CONFIG_ATTEMPTS - 1:
                        raise
                    time.sleep(0.05)
        finally:
            tmp.unlink(missing_ok=True)


# What a managed server kept in the section of the `openai` engine before it became an engine of its own (ADR 0020).
LEGACY_KEYS = {
    engines.EXLLAMAV3: ("port_exllamav3", "dossier_modeles"),
    engines.LMSTUDIO: ("port_lmstudio",),
    engines.COLIBRI: ("port_colibri", "modele_colibri"),
}


def section(config, moteur):
    """The settings of one engine in `config` (moteurs.json read), not to be modified. A managed server that has no section yet reads what the
    `openai` engine kept for it: the old settings work without being migrated."""
    own = config.get(moteur)
    if isinstance(own, dict):
        return own
    old = config.get(engines.OPENAI) if moteur in LEGACY_KEYS else None
    return {k: old[k] for k in LEGACY_KEYS[moteur] if k in old} if isinstance(old, dict) else {}


def section_to_write(config, moteur):
    """The section of `config` that a change of this engine's settings writes into: created from `section` the first time, so a managed server keeps what
    it had in the old section of `openai`."""
    if not isinstance(config.get(moteur), dict):
        config[moteur] = dict(section(config, moteur))
    return config[moteur]


def old_server():
    """The old choice of server inside the settings of the `openai` engine (« exllamav3 », « lmstudio », « colibri »), or ""."""
    section_data = read_config().get(engines.OPENAI)
    return str(section_data.get("serveur") or "") if isinstance(section_data, dict) else ""


def forget_old_server():
    """The person chose the `openai` engine itself: its old choice of server must no longer turn it into that server (engines.chosen_id)."""
    config = read_config()
    section_data = config.get(engines.OPENAI)
    if isinstance(section_data, dict) and section_data.get("serveur"):
        section_data.pop("serveur")
        write_config(config)


def normalize_address(adresse):
    """Turn "http://host:8080" into "http://host:8080/v1"; an empty address stays empty.

    Raises EngineError if the address is not http(s).
    """
    adresse = str(adresse or "").strip().rstrip("/")
    if not adresse:
        return ""
    if not re.match(r"^https?://[^\s/]+", adresse, re.I):
        raise EngineError(_t("L'adresse doit commencer par http:// ou https://."))
    return adresse if re.search(r"/v\d+$", adresse) else adresse + "/v1"


def configure(moteur, adresse=None, cle=None, **autres):
    """Save the address (and the key) of an OpenAI-compatible engine.

    An empty address puts llama.cpp back in "managed by Lutin" mode.
    """
    config = read_config()
    section_data = config.setdefault(moteur, {})
    if adresse is not None:
        section_data["url"] = normalize_address(adresse)
    if cle is not None:
        section_data["cle"] = str(cle).strip()
    for key, value in autres.items():
        if value is not None:
            section_data[key] = value
    write_config(config)


def validate_folder(path, installe, nom="llama.cpp"):
    """Check the folder chosen for an engine: absolute and writable. An empty string means the default folder.

    Refused while the engine is installed elsewhere (nothing is moved behind the person's back).
    """
    path = str(path or "").strip()
    if installe:
        raise EngineError(
            _t(
                "{} est déjà installé : désinstalle-le d'abord (tes modèles restent où ils sont), puis change de dossier."
            ).format(nom)
        )
    if not path:
        return ""
    folder = Path(path).expanduser()
    if not folder.is_absolute():
        raise EngineError(_t("Donne un chemin complet (par exemple D:/IA/llama.cpp)."))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".lutin-ecriture"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as error:
        raise EngineError(_t("Ce dossier n'est pas utilisable en écriture : {}").format(error)) from error
    return str(folder)
