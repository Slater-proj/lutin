"""Start the Lutin server: folders, security level, Ollama, and the checks of models and engines in the background."""

import os
import threading
import time
from pathlib import Path

from . import config, hardware, updates, ollama_client, security, workspaces
from .i18n import t


def prepare_environment(cfg, dossiers):
    """Set the environment the engine reads when it is imported. Must run BEFORE that import.

    Returns the working folder.
    """
    config.prepare(dossiers)
    active = workspaces.active(cfg)
    workspace = Path(active["chemin"] if active else Path.home() / "Lutin")
    workspace.mkdir(parents=True, exist_ok=True)
    cache_catalogue = Path(dossiers["cache"]) / "catalogue.json"
    general_model = cfg["modeles"]["choisis"].get("polyvalent") or next(iter(cfg["modeles"]["choisis"].values()), "")
    env = {
        "LUTIN_RACINE": str(workspace),
        "LUTIN_DONNEES": str(dossiers["donnees"]),
        "LUTIN_MEMOIRE": str(dossiers["memoire"]),
        "LUTIN_PORT": str(cfg["securite"]["port"]),
        "LUTIN_PROPOSITIONS": str(Path(dossiers["cache"]) / "propositions.json"),
        "LUTIN_BENCH": str(Path(dossiers["cache"]) / "bench.json"),
        "LUTIN_CONFIG": str(Path(dossiers["config"]) / "config.json"),
        "LUTIN_VERSION_CACHE": str(updates.version_file(dossiers)),
    }
    if general_model:
        env["LUTIN_MODELE"] = general_model
    if cache_catalogue.is_file():
        env["LUTIN_CATALOGUE"] = str(cache_catalogue)
    os.environ.update(env)
    return workspace


def ensure_ollama_runs(cfg, profil, ecrire=print):
    """Start Ollama if it is installed but stopped. Returns True when it answers."""
    ollama = ollama_client.Ollama()
    if ollama.is_active():
        return True
    exe = ollama_client.find_executable(config.system_info())
    if not exe:
        # Docker: normal on the first launch, the page offers to install an engine
        if not os.environ.get("LUTIN_DOCKER"):
            ecrire(t("Ollama n'est pas installé : lance « lutin setup »."))
        return False
    # `locations` imports `core`, which reads the environment when imported: this runs once the folders are set.
    from . import locations

    ollama_client.start_server(
        exe,
        ollama_client.variables_server(
            profil, cfg["emplacements"]["modeles"] or os.environ.get("OLLAMA_MODELS") or locations.seen_folder()
        ),
        config.system_info(),
    )
    for _ in range(30):
        if ollama.is_active():
            return True
        time.sleep(0.5)
    ecrire(t("Ollama ne répond pas après son démarrage."))
    return False


def start_server(cfg, dossiers, ouvrir_navigateur=True, ecrire=print):
    """Prepare everything, start Ollama and the background checks, then run the server (blocks until it stops)."""
    profile = hardware.detect()
    prepare_environment(cfg, dossiers)
    if not ouvrir_navigateur:
        os.environ["LUTIN_SANS_NAVIGATEUR"] = "1"
    ensure_ollama_runs(cfg, profile, ecrire)
    # `core` reads the environment when imported: `prepare_environment` above must have run first.
    from . import core

    core.SECURITY = security.Security.depuis_dict(cfg["securite"])
    core.PORT = int(cfg["securite"]["port"])
    core.DEVICES = security.Devices(Path(dossiers["config"]) / "appareils.json")

    def check_on_demand(portee):
        """Buttons of the Models tab: the configuration is read again each time (proposals refused meanwhile count)."""
        return updates.check(
            profile, config.load(dossiers), dossiers, ollama_client.Ollama(), force=True, portee=portee
        )

    core.MODEL_CHECKER = check_on_demand
    if cfg.get("verifier_maj", True):

        def check_models():
            try:
                updates.check(profile, cfg, dossiers, ollama_client.Ollama())
            except Exception as e:  # noqa: BLE001 — never blocking
                ecrire(t("(vérification des modèles impossible : {})").format(e))

        threading.Thread(target=check_models, daemon=True, name="verification-modeles").start()

        def check_lutin_loop():
            while True:
                try:
                    updates.check_lutin(dossiers)
                except Exception:  # noqa: BLE001 — never blocking, never noisy
                    pass
                # The server can run for weeks: check again. The cache allows at most one request per 24 h.
                time.sleep(6 * 3600)

        threading.Thread(target=check_lutin_loop, daemon=True, name="verification-lutin").start()

        def check_engines_loop():
            time.sleep(20)  # after start-up: neither the page nor Ollama waits for this check
            while True:
                try:
                    # Imported here, off the start-up path: this check only runs in the background.
                    from . import engine_updates

                    engine_updates.in_background()
                    from . import engine_catalog

                    engine_catalog.in_background(config.load(dossiers).get("catalogue_moteurs_url"))
                except Exception:  # noqa: BLE001 — never blocking, never noisy
                    pass
                time.sleep(6 * 3600)

        threading.Thread(target=check_engines_loop, daemon=True, name="verification-moteurs-boucle").start()
    core.main()
