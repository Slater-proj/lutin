"""The engines' settings file (`donnees/moteurs.json`): reading and writing it safely, one engine's section, and the
small setters that need no engine class (address, key, folder check)."""

import json
import os
import re
import threading
import time
from pathlib import Path

from .. import engines
from ..i18n import t as _t
from .common import EngineError


def _config_path():
    d = engines.CONTEXT["donnees"]()
    return (Path(d) / "moteurs.json") if d else None


CONFIG_ATTEMPTS = 20  # moteurs.json tenu un instant (Windows : en cours de remplacement, antivirus) : relu ou remplacé toutes les 50 ms, une seconde au plus


CONFIG_LOCK = threading.Lock()


def read_config():
    """Les réglages des moteurs. Un fichier tenu un instant est relu un peu plus tard : lu vide, il était réécrit par l'appelant avec le seul
    changement, et les moteurs externes et leurs clés étaient perdus."""
    f = _config_path()
    donnees = {}
    for essai in range(CONFIG_ATTEMPTS):
        try:
            donnees = json.loads(f.read_text(encoding="utf-8")) if f and f.is_file() else {}
            break
        except PermissionError:
            if essai == CONFIG_ATTEMPTS - 1:
                raise EngineError(
                    _t(
                        "Les réglages des moteurs (moteurs.json) ne se lisent pas : un autre programme les tient. Réessaie dans un moment."
                    )
                ) from None
            time.sleep(0.05)
        except (OSError, ValueError):
            donnees = {}
            break
    return donnees if isinstance(donnees, dict) else {}


def write_config(config):
    f = _config_path()
    if f is None:
        raise EngineError(_t("Dossier de données inconnu."))
    f.parent.mkdir(parents=True, exist_ok=True)
    with CONFIG_LOCK:  # deux écritures à la fois partageaient moteurs.json.tmp
        tmp = f.with_name(f"{f.name}.{threading.get_ident()}.tmp")
        try:
            tmp.write_text(json.dumps(config, ensure_ascii=False, indent=1), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)  # il peut contenir une clé d'accès
            except OSError:
                pass
            for essai in range(CONFIG_ATTEMPTS):
                try:
                    os.replace(tmp, f)
                    break
                except PermissionError:
                    if essai == CONFIG_ATTEMPTS - 1:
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
    c = read_config().get(engines.OPENAI)
    return str(c.get("serveur") or "") if isinstance(c, dict) else ""


def forget_old_server():
    """The person chose the `openai` engine itself: its old choice of server must no longer turn it into that server (engines.chosen_id)."""
    config = read_config()
    c = config.get(engines.OPENAI)
    if isinstance(c, dict) and c.get("serveur"):
        c.pop("serveur")
        write_config(config)


def normalize_address(adresse):
    """« http://hote:8080 » -> « http://hote:8080/v1 » ; « » reste « ». Lève ErreurMoteur si l'adresse n'est pas http(s)."""
    adresse = str(adresse or "").strip().rstrip("/")
    if not adresse:
        return ""
    if not re.match(r"^https?://[^\s/]+", adresse, re.I):
        raise EngineError(_t("L'adresse doit commencer par http:// ou https://."))
    return adresse if re.search(r"/v\d+$", adresse) else adresse + "/v1"


def configure(moteur, adresse=None, cle=None, **autres):
    """Enregistre l'adresse (et la clé) d'un moteur compatible OpenAI. Une adresse vide remet llama.cpp en mode « géré par Lutin »."""
    config = read_config()
    c = config.setdefault(moteur, {})
    if adresse is not None:
        c["url"] = normalize_address(adresse)
    if cle is not None:
        c["cle"] = str(cle).strip()
    for k, v in autres.items():
        if v is not None:
            c[k] = v
    write_config(config)


def validate_folder(chemin, installe, nom="llama.cpp"):
    """Le dossier choisi pour un moteur : absolu, utilisable en écriture. Chaîne vide = revenir au dossier par défaut. Refusé tant que le moteur est installé ailleurs (rien n'est déplacé en douce)."""
    chemin = str(chemin or "").strip()
    if installe:
        raise EngineError(
            _t(
                "{} est déjà installé : désinstalle-le d'abord (tes modèles restent où ils sont), puis change de dossier."
            ).format(nom)
        )
    if not chemin:
        return ""
    p = Path(chemin).expanduser()
    if not p.is_absolute():
        raise EngineError(_t("Donne un chemin complet (par exemple D:/IA/llama.cpp)."))
    try:
        p.mkdir(parents=True, exist_ok=True)
        essai = p / ".lutin-ecriture"
        essai.write_text("ok", encoding="utf-8")
        essai.unlink()
    except OSError as e:
        raise EngineError(_t("Ce dossier n'est pas utilisable en écriture : {}").format(e))
    return str(p)
