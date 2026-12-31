"""Starting, stopping and restarting the Ollama process (needed when the models folder changes).

Re-exported by `core` under the same names. Every shared name (ollama_state, ACTIVE_TURNS...) is read from `core` at call
time: the tests patch it there.
"""

import os
import subprocess
import time

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t


def start_ollama():
    """Start Ollama and wait up to 15 seconds for it to answer. Raises ValueError when it is missing or silent."""
    exe = _m.ollama_path()
    if not exe:
        raise ValueError(
            _t("Ollama n'est pas installé : installe-le dans Modèles › Moteurs, ou lance « lutin setup ».")
        )
    if _m.ollama_state()["actif"]:
        return _t("Ollama tourne déjà.")
    if os.environ.get("LUTIN_DOCKER"):
        from . import docker_engines

        docker_engines.start_ollama(lambda: _m.ollama_state()["actif"])
        return _t("Ollama démarré.")
    env = dict(os.environ, **_m.ENV_OLLAMA)
    from . import locations

    if locations.read_models_config() and not os.environ.get("OLLAMA_MODELS"):
        # The folder chosen at install time, even if the Windows variable did not reach this process.
        env["OLLAMA_MODELS"] = locations.read_models_config()
    elif not os.environ.get("OLLAMA_MODELS") and locations.seen_folder():
        # No known setting: the last folder where Ollama had models (otherwise it starts from an empty folder and
        # everything looks lost).
        env["OLLAMA_MODELS"] = locations.seen_folder()
    # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, above all NOT DETACHED_PROCESS: with no console at all, every console
    # program Ollama starts (the engine of each loaded model) opens its own flashing black window. With a hidden
    # console they share it and nothing shows.
    flags = 0x08000000 | 0x00000200 if os.name == "nt" else 0
    subprocess.Popen([exe, "serve"], env=env, creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    from . import local_ports

    for _ in range(30):
        time.sleep(0.5)
        # It was just started: an earlier refusal no longer counts.
        local_ports.forget()
        if _m.ollama_state()["actif"]:
            return _t("Ollama démarré.")
    raise ValueError(_t("Ollama ne répond pas après 15 secondes."))


def stop_ollama():
    """Stop Ollama (its service and tray icon included) at the user's request: needed so it re-reads OLLAMA_MODELS.

    Returns True if it no longer answers afterwards.
    """
    if os.environ.get("LUTIN_DOCKER"):
        from . import docker_engines

        docker_engines.stop_ollama()
        return not _m.ollama_state()["actif"]
    if os.name == "nt":
        for name in ("ollama.exe", "ollama app.exe"):
            subprocess.run(["taskkill", "/F", "/IM", name], capture_output=True, timeout=20)
    else:
        subprocess.run(["pkill", "-x", "ollama"], capture_output=True, timeout=20)
    for _ in range(20):
        time.sleep(0.5)
        if not _m.ollama_state()["actif"]:
            return True
    return False


def restart_ollama():
    """Stop then restart Ollama with the chosen models folder.

    The models loaded in memory are lost (reloaded at the next question).
    """
    if _m.ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours : attends sa fin avant de redémarrer Ollama."))
    if not _m.stop_ollama():
        raise ValueError(
            _t(
                "Ollama ne s'arrête pas : quitte-le toi-même (icône en bas à droite) puis clique sur « Démarrer Ollama »."
            )
        )
    return _m.start_ollama()
