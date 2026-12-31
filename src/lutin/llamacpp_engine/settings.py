"""The settings of the llama.cpp and external engines, as the API shows and changes them.

Advanced options, managed server, models folder, engines folder, and the settings view.
"""

import os
import re
from pathlib import Path

from .. import engines
from . import command_line
from ..gguf_header import MAX_LAYERS as MAX_CPU_MOE_LAYERS
from ..i18n import t as _t
from .common import DEFAULT_MAX_MODELS, RE_VERSION, SERVER, EngineError, free_space
from .config_file import configure, read_config, section, section_to_write, validate_folder, write_config
from .external import ExternalEngine, ManagedServerEngine
from .llamacpp import LlamaCppEngine


def configure_advanced(moteur, data):
    """Change the settings specific to llama.cpp managed by Lutin.

    They are: router mode (several models without restarting the server), number of models kept in memory, expert
    layers left to the processor ("mixture of experts" models), pinned version. Each value is checked; an empty value
    restores the default. The server is stopped so the change counts at the next message.
    """
    engine = engines.ENGINES.get(moteur)
    if not isinstance(engine, LlamaCppEngine):
        return False
    SERVER["prudence"] = {}  # other settings: each model is started the usual way again
    config = read_config()
    section_data = config.setdefault(moteur, {})
    if "routeur" in data:
        if data["routeur"] and not engine.router_possible():
            raise EngineError(
                _t(
                    "Ce llama-server ne sait pas faire le mode routeur : mets-le à jour (Modèles › Moteurs › Mettre à jour)."
                )
            )
        section_data["routeur"] = bool(data["routeur"])
    if "speculation_ngram" in data:
        if not isinstance(data["speculation_ngram"], bool):
            raise EngineError(_t("La spéculation n-gram se règle par oui ou non."))
        if data["speculation_ngram"]:
            section_data.pop("speculation_ngram", None)  # on by default
        else:
            section_data["speculation_ngram"] = False
    if "placement_planifie" in data:
        if not isinstance(data["placement_planifie"], bool):
            raise EngineError(_t("Le placement calculé par Lutin se règle par oui ou non."))
        if data["placement_planifie"]:
            section_data.pop("placement_planifie", None)  # on by default
        else:
            section_data["placement_planifie"] = False
    if "recherche_experts" in data:
        choice = str(data["recherche_experts"] or "safe")
        if choice not in command_line.EXPERT_SEARCH:
            raise EngineError(_t("Choisis « sûr » ou « rapide » pour Qwen 4 sous Windows."))
        if choice == "safe":
            section_data.pop("recherche_experts", None)  # the default
        else:
            section_data["recherche_experts"] = choice
    if "type_cache" in data or "attention_flash" in data:
        kind = str(data.get("type_cache", section_data.get("type_cache") or "") or "")
        attention = str(data.get("attention_flash", section_data.get("attention_flash") or "") or "")
        if kind not in ("", *command_line.CACHE_KINDS) or attention not in ("", *command_line.ATTENTION):
            raise EngineError(_t("Choisis une des valeurs proposées pour la mémoire de la conversation."))
        if attention == "off" and kind not in ("", "f16"):
            raise EngineError(
                _t("Une mémoire de conversation compressée demande l'attention « flash » : laisse-la sur automatique.")
            )
        for key, value in (("type_cache", kind), ("attention_flash", attention)):
            if value:
                section_data[key] = value
            else:
                section_data.pop(key, None)
        SERVER.pop("cache_8_refuse", None)  # another choice: tried again
    if "modeles_max" in data:
        try:
            count = int(data["modeles_max"] or DEFAULT_MAX_MODELS)
        except (TypeError, ValueError):
            raise EngineError(_t("Nombre de modèles invalide.")) from None
        if not 1 <= count <= 8:
            raise EngineError(_t("Entre 1 et 8 modèles en mémoire."))
        section_data["modeles_max"] = count
    if "n_cpu_moe" in data:
        try:
            count = int(data["n_cpu_moe"] or 0)
        except (TypeError, ValueError):
            raise EngineError(_t("Nombre de couches invalide.")) from None
        if not 0 <= count <= MAX_CPU_MOE_LAYERS:
            raise EngineError(_t("Entre 0 et 512 couches."))
        if count:
            section_data["n_cpu_moe"] = count
        else:
            section_data.pop("n_cpu_moe", None)
    if "version_epinglee" in data:
        version = str(data["version_epinglee"] or "").strip().lower()
        if version and not RE_VERSION.match(version):
            raise EngineError(_t("Une version de llama.cpp s'écrit « b » suivi de son numéro, par exemple b6500."))
        if version:
            section_data["version_epinglee"] = version
        else:
            section_data.pop("version_epinglee", None)
    write_config(config)
    engine.stop()
    return True


def configure_server(moteur, data):
    """Change the OpenAI-compatible server chosen in the list ("serveur") and, for Colibri, its model folder and port.

    Returns True if one of these settings was in the request.
    """
    engine = engines.ENGINES.get(moteur)
    if not isinstance(engine, ExternalEngine) or not any(
        k in data for k in ("serveur", "modele_colibri", "port_colibri", "port_lmstudio", "port_exllamav3")
    ):
        return False
    config = read_config()
    section_data = section_to_write(config, moteur)
    # The old select of the `openai` engine (ADR 0020): still read from an old client, never shown.
    if "serveur" in data:
        if engine.serveur:
            raise EngineError(_t("Ce moteur n'a pas de serveur à choisir."))
        server = str(data["serveur"] or "").strip().lower()
        if not re.match(r"^[a-z0-9-]{0,30}$", server):
            raise EngineError(_t("Serveur inconnu."))
        previous = engines.ENGINES.get(str(section_data.get("serveur") or ""))
        if server != str(section_data.get("serveur") or "") and isinstance(previous, ManagedServerEngine):
            # One OpenAI-compatible server at a time: the one Lutin started is stopped (its memory is returned), never
            # left running unseen.
            previous.stop_managed()
        if server:
            section_data["serveur"] = server
        else:
            section_data.pop("serveur", None)
    if "modele_colibri" in data:
        model_dir = str(data["modele_colibri"] or "").strip()
        if model_dir:
            path = Path(model_dir).expanduser()
            if not path.is_absolute():
                raise EngineError(_t("Donne un chemin complet (par exemple D:/IA/colibri-modele)."))
            if not path.is_dir():
                raise EngineError(_t("Ce dossier n'existe pas : {}").format(path))
            section_data["modele_colibri"] = str(path)
        else:
            section_data.pop("modele_colibri", None)
    if "port_colibri" in data:
        try:
            port = int(data["port_colibri"] or 0)
        except (TypeError, ValueError):
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535).")) from None
        if port and not 1024 <= port <= 65535:
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535)."))
        if port:
            section_data["port_colibri"] = port
        else:
            section_data.pop("port_colibri", None)
    if "port_lmstudio" in data:
        try:
            port = int(data["port_lmstudio"] or 0)
        except (TypeError, ValueError):
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535).")) from None
        if port and not 1024 <= port <= 65535:
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535)."))
        if port:
            section_data["port_lmstudio"] = port
        else:
            section_data.pop("port_lmstudio", None)
    if "port_exllamav3" in data:
        try:
            port = int(data["port_exllamav3"] or 0)
        except (TypeError, ValueError):
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535).")) from None
        if port and not 1024 <= port <= 65535:
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535)."))
        if port:
            section_data["port_exllamav3"] = port
        else:
            section_data.pop("port_exllamav3", None)
    write_config(config)
    return True


def set_models_folder(moteur, path):
    """Change the folder where llama.cpp keeps its models (empty: the "modeles" subfolder of its folder).

    Models already downloaded are not moved.
    """
    engine = engines.ENGINES.get(moteur)
    exllamav3_chosen = isinstance(engine, ExternalEngine) and engine.is_exllamav3_chosen()
    if not isinstance(engine, LlamaCppEngine) and not exllamav3_chosen:
        raise EngineError(_t("Les modèles de ce moteur se règlent dans l'onglet Modèles."))
    value = validate_folder(path, False, "ExLlamaV3" if exllamav3_chosen else "llama.cpp")
    config = read_config()
    section_data = section_to_write(config, moteur)
    if exllamav3_chosen:
        # TabbyAPI reads its models folder at startup: stopped here, it restarts on the new folder at the next "Start".
        engine.stop_managed()
    if value:
        section_data["dossier_modeles"] = value
    else:
        section_data.pop("dossier_modeles", None)
    write_config(config)


def engines_installed_by_lutin():
    """Return the engines Lutin installed in the engines folder (those a change of folder would leave behind)."""
    from .. import docker_engines

    found = []
    llama = engines.ENGINES.get("llamacpp")
    if isinstance(llama, LlamaCppEngine) and not llama.config().get("dossier") and llama.server_installed() is not None:
        found.append("llama.cpp")
    if engines.CONTEXT["en_docker"]() and docker_engines.ollama_installed_by_lutin():
        found.append("Ollama")
    other = engines.ENGINES.get(engines.OPENAI)
    if isinstance(other, ExternalEngine) and other._colibri() is not None:
        found.append("Colibri")
    if isinstance(other, ExternalEngine) and other._exllamav3() is not None:
        found.append("ExLlamaV3")
    return found


def engines_folder_view():
    """Return what the page shows for the engines folder.

    That is where it is, why there, the free space, what is installed in it, and why /engines is not used when that is
    the case.
    """
    from .. import docker_engines

    detail = docker_engines.detail_folder_engines()
    current = detail["dossier"]
    data_folder = engines.CONTEXT["donnees"]()
    default = docker_engines.default_folder(data_folder) if data_folder else None
    in_docker = engines.CONTEXT["en_docker"]()
    if in_docker and docker_engines.is_mounted(docker_engines.MOUNT) and os.access(docker_engines.MOUNT, os.W_OK):
        # Without a choice from the person, this is the one that would be taken.
        default = Path(docker_engines.MOUNT)
    proposed = None
    try:
        ollama = engines.CONTEXT["dossier_ollama"]()
        # Ollama in a folder of its own (not the one in its profile): the other engines can live next to it.
        if ollama and not in_docker:
            ollama_path = Path(ollama)
            if not (
                ollama_path == Path.home() / ".ollama" / "models"
                or (Path.home() in ollama_path.parents and ".ollama" in ollama_path.parts)
            ) and ollama_path.parent != Path(current or "."):
                proposed = ollama_path.parent
    except Exception:  # noqa: BLE001  (one more suggestion: never a broken page)
        proposed = None
    return {
        "actuel": str(current or ""),
        "defaut": str(default or ""),
        "propose": str(proposed or ""),
        "libre_go_propose": free_space(proposed) if proposed else None,
        "source": detail["source"],
        "probleme": detail["probleme"],
        "docker": in_docker,
        "montage": docker_engines.MOUNT,
        "modifiable": detail["source"] != "env",
        "personnalise": detail["source"] == "reglage",
        "libre_go": free_space(current),
        "installes": engines_installed_by_lutin(),
        "sous_dossiers": ["ollama", "llamacpp", "colibri", "exllamav3"],
    }


def set_engines_folder(path):
    """Choose the engines folder (one subfolder per engine is created in it). An empty string restores the default.

    Nothing is moved behind the person's back: refused while an engine installed by Lutin is in the old folder.
    """
    from .. import docker_engines

    if docker_engines.detail_folder_engines()["source"] == "env":
        raise EngineError(
            _t("Le dossier des moteurs est fixé par la variable LUTIN_ENGINES du docker-compose : change-la là.")
        )
    installed = engines_installed_by_lutin()
    if installed:
        raise EngineError(
            _t(
                "{} est déjà installé dans le dossier actuel : désinstalle-le d'abord (tes modèles restent où ils sont), puis change de dossier."
            ).format(", ".join(installed))
        )
    value = validate_folder(path, False, _t("Le dossier des moteurs"))
    config = read_config()
    if value:
        config["dossier_moteurs"] = value
    else:
        config.pop("dossier_moteurs", None)
    write_config(config)


def set_folder(moteur, path):
    """Change the installation folder of an engine managed by Lutin (see `validate_folder`)."""
    engine = engines.ENGINES.get(moteur)
    if not hasattr(engine, "folder_info") or not engine.folder_info().get("modifiable"):
        raise EngineError(_t("Ce moteur n'a pas de dossier d'installation."))
    value = validate_folder(path, engine.server_installed() is not None, engine.name)
    config = read_config()
    section_data = config.setdefault(moteur, {})
    if value:
        section_data["dossier"] = value
    else:
        section_data.pop("dossier", None)
    write_config(config)


def apply_settings(mo, data):
    """Apply what the page changes on an engine in one request (old page and /api/v1).

    That is: installation folder, models folder, chosen OpenAI-compatible server and its ports, advanced llama.cpp
    settings, address, key and variant. EngineError (a ValueError) says what is wrong.
    """
    if "dossier" in data:
        set_folder(mo.id, data.get("dossier"))
    if "dossier_modeles" in data:
        set_models_folder(mo.id, data.get("dossier_modeles"))
    # Colibri: choice of the server, model folder, port.
    server_set = configure_server(mo.id, data)
    advanced = configure_advanced(
        mo.id,
        {
            k: data[k]
            for k in (
                "routeur",
                "modeles_max",
                "n_cpu_moe",
                "version_epinglee",
                "speculation_ngram",
                "placement_planifie",
                "recherche_experts",
                "type_cache",
                "attention_flash",
            )
            if k in data
        },
    )
    if not mo.editable_address:
        # A managed server: its port, Colibri's model.
        if advanced or server_set or "dossier" in data or "dossier_modeles" in data:
            return
        raise EngineError(_t("Ce moteur n'a pas d'adresse à régler."))
    if mo.id == "llamacpp" and "url" not in data and "variante" not in data and advanced:
        return
    if server_set and "url" not in data and "cle" not in data:
        return
    configure(
        mo.id,
        data.get("url"),
        data.get("cle"),
        variante=data.get("variante") if data.get("variante") in ("auto", "cuda", "vulkan", "cpu", "metal") else None,
    )


def settings_view(moteur):
    """Return the settings of an engine as the page shows them (the key is never included, only whether it is set)."""
    section_data = section(read_config(), moteur)
    view = {
        "url": section_data.get("url", ""),
        "cle_definie": bool(section_data.get("cle")),
        "variante": section_data.get("variante", "auto"),
    }
    mo = engines.ENGINES.get(moteur)
    if isinstance(mo, LlamaCppEngine):
        view["avance"] = {
            "routeur": bool(section_data.get("routeur")),
            "routeur_possible": mo.router_possible(),
            "modeles_max": int(section_data.get("modeles_max") or DEFAULT_MAX_MODELS),
            "n_cpu_moe": int(section_data.get("n_cpu_moe") or 0),
            "n_cpu_moe_possible": mo.option_available("--n-cpu-moe"),
            "version_epinglee": section_data.get("version_epinglee", ""),
            "type_cache": section_data.get("type_cache", ""),
            "type_cache_possible": mo.option_available("--cache-type-k") and mo.option_available("--cache-type-v"),
            "attention_flash": section_data.get("attention_flash", ""),
            "attention_flash_possible": mo.option_available("--flash-attn"),
            "cache_refuse": bool(SERVER.get("cache_8_refuse")),
            "placement_planifie": section_data.get("placement_planifie", True) is not False,
            "placement_planifie_possible": mo.option_available("--fit-target"),
            "recherche_experts": section_data.get("recherche_experts", "safe"),
            # the choice only means something where the fault is: Windows, an NVIDIA card, a cache of experts
            "recherche_experts_possible": os.name == "nt"
            and "cuda" in (section_data.get("variante_installee"), section_data.get("variante"))
            and mo.option_available("--moe-cache-fit"),
            "speculation_ngram": section_data.get("speculation_ngram", True) is not False,
            "speculation_ngram_possible": bool(
                mo.server_ready() and command_line.ngram_speculation(command_line.server_help(mo.server_ready()))
            ),
        }
    if hasattr(mo, "folder_info"):
        folder_info = mo.folder_info()
        if folder_info:
            view["dossier"] = folder_info
    if isinstance(mo, ExternalEngine):
        view["serveur"] = mo.serveur or str(section_data.get("serveur") or "")
        if mo.is_colibri_chosen():
            model = mo.colibri_model()
            view["colibri"] = {
                "modele": model,
                "modele_ok": bool(model) and Path(model).is_dir(),
                "port": mo.colibri_port(),
                "installe": mo._colibri() is not None,
            }
        if mo.is_lmstudio_chosen():
            view["lmstudio"] = {"port": mo.lmstudio_port(), "installe": mo._lmstudio() is not None}
        if mo.is_exllamav3_chosen():
            view["exllamav3"] = {"port": mo.exllamav3_port(), "installe": mo._exllamav3() is not None}
        # The list of servers says which ones are installed.
        view["serveurs_geres"] = {
            "exllamav3": mo._exllamav3() is not None,
            "colibri": mo._colibri() is not None,
            "lmstudio": mo._lmstudio() is not None,
        }
    return view
