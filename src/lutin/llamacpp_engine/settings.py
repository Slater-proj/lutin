"""The settings of the llama.cpp and external engines as the API shows and changes them: advanced options, managed
server, models folder, engines folder, and the settings view."""

import os
import re
from pathlib import Path

from .. import engines
from ..i18n import t as _t
from .common import DEFAULT_MAX_MODELS, RE_VERSION, EngineError, free_space
from .config_file import configure, read_config, section, section_to_write, validate_folder, write_config
from .external import ExternalEngine, ManagedServerEngine
from .llamacpp import LlamaCppEngine


def configure_advanced(moteur, donnees):
    """Les réglages propres à llama.cpp géré par Lutin : mode routeur (plusieurs modèles sans redémarrer le serveur), nombre de modèles gardés en mémoire, couches d'experts laissées au processeur
    (modèles « à experts »), version épinglée. Chaque valeur est contrôlée ; une valeur vide remet le réglage par défaut. Le serveur est arrêté pour que le changement compte au prochain message."""
    mo = engines.ENGINES.get(moteur)
    if not isinstance(mo, LlamaCppEngine):
        return False
    config = read_config()
    c = config.setdefault(moteur, {})
    if "routeur" in donnees:
        if donnees["routeur"] and not mo.routeur_possible():
            raise EngineError(
                _t(
                    "Ce llama-server ne sait pas faire le mode routeur : mets-le à jour (Réglages > Moteur > Mettre à jour)."
                )
            )
        c["routeur"] = bool(donnees["routeur"])
    if "modeles_max" in donnees:
        try:
            n = int(donnees["modeles_max"] or DEFAULT_MAX_MODELS)
        except (TypeError, ValueError):
            raise EngineError(_t("Nombre de modèles invalide."))
        if not 1 <= n <= 8:
            raise EngineError(_t("Entre 1 et 8 modèles en mémoire."))
        c["modeles_max"] = n
    if "n_cpu_moe" in donnees:
        try:
            n = int(donnees["n_cpu_moe"] or 0)
        except (TypeError, ValueError):
            raise EngineError(_t("Nombre de couches invalide."))
        if not 0 <= n <= 512:
            raise EngineError(_t("Entre 0 et 512 couches."))
        if n:
            c["n_cpu_moe"] = n
        else:
            c.pop("n_cpu_moe", None)
    if "version_epinglee" in donnees:
        v = str(donnees["version_epinglee"] or "").strip().lower()
        if v and not RE_VERSION.match(v):
            raise EngineError(_t("Une version de llama.cpp s'écrit « b » suivi de son numéro, par exemple b6500."))
        if v:
            c["version_epinglee"] = v
        else:
            c.pop("version_epinglee", None)
    write_config(config)
    mo.arreter()
    return True


def configure_server(moteur, donnees):
    """Le serveur compatible OpenAI choisi dans la liste (« serveur ») et, pour Colibri, le dossier de son modèle et son port. Renvoie vrai si un de ces réglages était dans la demande."""
    mo = engines.ENGINES.get(moteur)
    if not isinstance(mo, ExternalEngine) or not any(
        k in donnees for k in ("serveur", "modele_colibri", "port_colibri", "port_lmstudio", "port_exllamav3")
    ):
        return False
    config = read_config()
    c = section_to_write(config, moteur)
    if (
        "serveur" in donnees
    ):  # the old select of the `openai` engine (ADR 0020): still read from an old client, never shown
        if mo.serveur:
            raise EngineError(_t("Ce moteur n'a pas de serveur à choisir."))
        s = str(donnees["serveur"] or "").strip().lower()
        if not re.match(r"^[a-z0-9-]{0,30}$", s):
            raise EngineError(_t("Serveur inconnu."))
        avant = engines.ENGINES.get(str(c.get("serveur") or ""))
        if s != str(c.get("serveur") or "") and isinstance(avant, ManagedServerEngine):
            avant.arreter_gere()  # un seul serveur compatible OpenAI à la fois : celui que Lutin a lancé est arrêté (sa mémoire est rendue), jamais laissé tourner en cachette
        if s:
            c["serveur"] = s
        else:
            c.pop("serveur", None)
    if "modele_colibri" in donnees:
        m = str(donnees["modele_colibri"] or "").strip()
        if m:
            p = Path(m).expanduser()
            if not p.is_absolute():
                raise EngineError(_t("Donne un chemin complet (par exemple D:/IA/colibri-modele)."))
            if not p.is_dir():
                raise EngineError(_t("Ce dossier n'existe pas : {}").format(p))
            c["modele_colibri"] = str(p)
        else:
            c.pop("modele_colibri", None)
    if "port_colibri" in donnees:
        try:
            n = int(donnees["port_colibri"] or 0)
        except (TypeError, ValueError):
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535)."))
        if n and not 1024 <= n <= 65535:
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535)."))
        if n:
            c["port_colibri"] = n
        else:
            c.pop("port_colibri", None)
    if "port_lmstudio" in donnees:
        try:
            n = int(donnees["port_lmstudio"] or 0)
        except (TypeError, ValueError):
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535)."))
        if n and not 1024 <= n <= 65535:
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535)."))
        if n:
            c["port_lmstudio"] = n
        else:
            c.pop("port_lmstudio", None)
    if "port_exllamav3" in donnees:
        try:
            n = int(donnees["port_exllamav3"] or 0)
        except (TypeError, ValueError):
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535)."))
        if n and not 1024 <= n <= 65535:
            raise EngineError(_t("Port invalide (un nombre entre 1024 et 65535)."))
        if n:
            c["port_exllamav3"] = n
        else:
            c.pop("port_exllamav3", None)
    write_config(config)
    return True


def set_models_folder(moteur, chemin):
    """Change le dossier où llama.cpp range ses modèles (vide : le sous-dossier « modeles » de son dossier). Les modèles déjà téléchargés ne sont pas déplacés."""
    mo = engines.ENGINES.get(moteur)
    exl = isinstance(mo, ExternalEngine) and mo.exllamav3_choisi()
    if not isinstance(mo, LlamaCppEngine) and not exl:
        raise EngineError(_t("Les modèles de ce moteur se règlent dans l'onglet Modèles."))
    valeur = validate_folder(chemin, False, "ExLlamaV3" if exl else "llama.cpp")
    config = read_config()
    c = section_to_write(config, moteur)
    if exl:
        mo.arreter_gere()  # TabbyAPI lit son dossier de modèles au démarrage : arrêté ici, il repart sur le nouveau dossier au prochain « Démarrer »
    if valeur:
        c["dossier_modeles"] = valeur
    else:
        c.pop("dossier_modeles", None)
    write_config(config)


def engines_installed_by_lutin():
    """Les moteurs que Lutin a installés dans le dossier des moteurs (ceux qu'un changement de dossier laisserait derrière)."""
    from .. import docker_engines

    trouves = []
    llama = engines.ENGINES.get("llamacpp")
    if isinstance(llama, LlamaCppEngine) and not llama.config().get("dossier") and llama.serveur_installe() is not None:
        trouves.append("llama.cpp")
    if engines.CONTEXT["en_docker"]() and docker_engines.ollama_installed_by_lutin():
        trouves.append("Ollama")
    autre = engines.ENGINES.get(engines.OPENAI)
    if isinstance(autre, ExternalEngine) and autre._colibri() is not None:
        trouves.append("Colibri")
    if isinstance(autre, ExternalEngine) and autre._exl() is not None:
        trouves.append("ExLlamaV3")
    return trouves


def engines_folder_view():
    """Ce que la page montre pour le dossier des moteurs : où, pourquoi là, la place libre, ce qui y est installé, et pourquoi /engines n'est pas utilisé quand c'est le cas."""
    from .. import docker_engines

    detail = docker_engines.detail_folder_engines()
    actuel = detail["dossier"]
    donnees = engines.CONTEXT["donnees"]()
    defaut = docker_engines.default_folder(donnees) if donnees else None
    docker = engines.CONTEXT["en_docker"]()
    if docker and docker_engines.is_mounted(docker_engines.MOUNT) and os.access(docker_engines.MOUNT, os.W_OK):
        defaut = Path(docker_engines.MOUNT)  # sans choix de ta part, c'est lui qui serait pris
    propose = None
    try:
        ollama = engines.CONTEXT["dossier_ollama"]()
        if (
            ollama and not docker
        ):  # Ollama dans un dossier à lui (pas celui de son profil) : les autres moteurs peuvent vivre à côté de lui
            o = Path(ollama)
            if not (
                o == Path.home() / ".ollama" / "models" or (Path.home() in o.parents and ".ollama" in o.parts)
            ) and o.parent != Path(actuel or "."):
                propose = o.parent
    except Exception:  # noqa: BLE001  (une proposition de plus : jamais une page cassée)
        propose = None
    return {
        "actuel": str(actuel or ""),
        "defaut": str(defaut or ""),
        "propose": str(propose or ""),
        "libre_go_propose": free_space(propose) if propose else None,
        "source": detail["source"],
        "probleme": detail["probleme"],
        "docker": docker,
        "montage": docker_engines.MOUNT,
        "modifiable": detail["source"] != "env",
        "personnalise": detail["source"] == "reglage",
        "libre_go": free_space(actuel),
        "installes": engines_installed_by_lutin(),
        "sous_dossiers": ["ollama", "llamacpp", "colibri", "exllamav3"],
    }


def set_engines_folder(chemin):
    """Choisit le dossier des moteurs (un sous-dossier par moteur y est créé). Chaîne vide : revenir au dossier par défaut. Rien n'est déplacé en douce : refusé tant qu'un moteur installé par Lutin est dans l'ancien dossier."""
    from .. import docker_engines

    if docker_engines.detail_folder_engines()["source"] == "env":
        raise EngineError(
            _t("Le dossier des moteurs est fixé par la variable LUTIN_ENGINES du docker-compose : change-la là.")
        )
    installes = engines_installed_by_lutin()
    if installes:
        raise EngineError(
            _t(
                "{} est déjà installé dans le dossier actuel : désinstalle-le d'abord (tes modèles restent où ils sont), puis change de dossier."
            ).format(", ".join(installes))
        )
    valeur = validate_folder(chemin, False, _t("Le dossier des moteurs"))
    config = read_config()
    if valeur:
        config["dossier_moteurs"] = valeur
    else:
        config.pop("dossier_moteurs", None)
    write_config(config)


def set_folder(moteur, chemin):
    """Change le dossier d'installation d'un moteur géré par Lutin (voir valider_dossier)."""
    mo = engines.ENGINES.get(moteur)
    if not hasattr(mo, "info_dossier") or not mo.info_dossier().get("modifiable"):
        raise EngineError(_t("Ce moteur n'a pas de dossier d'installation."))
    valeur = validate_folder(chemin, mo.serveur_installe() is not None, mo.nom)
    config = read_config()
    c = config.setdefault(moteur, {})
    if valeur:
        c["dossier"] = valeur
    else:
        c.pop("dossier", None)
    write_config(config)


def apply_settings(mo, donnees):
    """Ce que la page change d'un moteur, en une demande (ancienne page et /api/v1) : dossier d'installation, dossier des modèles, serveur compatible
    OpenAI choisi et ses ports, réglages avancés de llama.cpp, adresse, clé et variante. ErreurMoteur (un ValueError) dit ce qui ne va pas."""
    if "dossier" in donnees:
        set_folder(mo.id, donnees.get("dossier"))
    if "dossier_modeles" in donnees:
        set_models_folder(mo.id, donnees.get("dossier_modeles"))
    serveur_regle = configure_server(mo.id, donnees)  # Colibri : choix du serveur, dossier du modèle, port
    avance = configure_advanced(
        mo.id, {k: donnees[k] for k in ("routeur", "modeles_max", "n_cpu_moe", "version_epinglee") if k in donnees}
    )
    if not mo.adresse_modifiable:
        if (
            avance or serveur_regle or "dossier" in donnees or "dossier_modeles" in donnees
        ):  # a managed server: its port, Colibri's model
            return
        raise EngineError(_t("Ce moteur n'a pas d'adresse à régler."))
    if mo.id == "llamacpp" and "url" not in donnees and "variante" not in donnees and avance:
        return
    if serveur_regle and "url" not in donnees and "cle" not in donnees:
        return
    configure(
        mo.id,
        donnees.get("url"),
        donnees.get("cle"),
        variante=donnees.get("variante")
        if donnees.get("variante") in ("auto", "cuda", "vulkan", "cpu", "metal")
        else None,
    )


def settings_view(moteur):
    c = section(read_config(), moteur)
    vue = {"url": c.get("url", ""), "cle_definie": bool(c.get("cle")), "variante": c.get("variante", "auto")}
    mo = engines.ENGINES.get(moteur)
    if isinstance(mo, LlamaCppEngine):
        vue["avance"] = {
            "routeur": bool(c.get("routeur")),
            "routeur_possible": mo.routeur_possible(),
            "modeles_max": int(c.get("modeles_max") or DEFAULT_MAX_MODELS),
            "n_cpu_moe": int(c.get("n_cpu_moe") or 0),
            "n_cpu_moe_possible": mo.option_possible("--n-cpu-moe"),
            "version_epinglee": c.get("version_epinglee", ""),
        }
    if hasattr(mo, "info_dossier"):
        info = mo.info_dossier()
        if info:
            vue["dossier"] = info
    if isinstance(mo, ExternalEngine):
        vue["serveur"] = mo.serveur or str(c.get("serveur") or "")
        if mo.colibri_choisi():
            modele = mo.modele_colibri()
            vue["colibri"] = {
                "modele": modele,
                "modele_ok": bool(modele) and Path(modele).is_dir(),
                "port": mo.port_colibri(),
                "installe": mo._colibri() is not None,
            }
        if mo.lmstudio_choisi():
            vue["lmstudio"] = {"port": mo.port_lmstudio(), "installe": mo._lms() is not None}
        if mo.exllamav3_choisi():
            vue["exllamav3"] = {"port": mo.port_exllamav3(), "installe": mo._exl() is not None}
        vue["serveurs_geres"] = {
            "exllamav3": mo._exl() is not None,
            "colibri": mo._colibri() is not None,
            "lmstudio": mo._lms() is not None,
        }  # la liste des serveurs dit lesquels sont installés
    return vue
