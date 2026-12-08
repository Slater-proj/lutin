"""Access page: who may connect (security level), paired devices, PIN code and QR code, restart, backup restore.

The level can only be changed from this machine, and applies at the next start (the listening address is chosen at
launch). In Docker it comes from the LUTIN_NIVEAU variable, applied again at every start.
Lutin's state (SECURITY, DEVICES…) stays in `core`: this module reads it as `_m.NAME`.
"""

import os
import tempfile
import threading
from pathlib import Path

from . import setup_wizard, backup
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import security as _sec
from .i18n import t as _t
from . import app_context as _context

# Exit code meaning "restart me": the supervisor (lutin / lutin serve) restarts at once, without counting a crash.
RESTART_CODE = 75
MAX_RESTORE = 1024**3


def in_docker():
    return bool(os.environ.get("LUTIN_DOCKER"))


def can_restart():
    """True if something will restart Lutin after it exits: the `lutin` supervisor, or the container restart policy."""
    return bool(os.environ.get("LUTIN_SUPERVISE")) or in_docker()


def saved_security():
    return _sec.Security.depuis_dict(_m.read_config().get("securite"))


# A backup restored during this run: it is only fully taken into account at the next start.
RESTORED = {"fait": False}


def restart_needed():
    """True when a change waits for the next start.

    That is: the saved access level differs from the running one, a backup was restored, or an update was installed
    with no supervisor to restart Lutin (state "fini").
    """
    return saved_security() != _m.SECURITY or RESTORED["fait"] or UPDATE["etat"] == "fini"


def state(configurateur, strict=None, admin_distance=False):
    """Everything the Access page shows."""
    running = _m.SECURITY
    on_disk = saved_security()
    return {
        "niveau": running.niveau,
        "port": running.port,
        "url_publique": running.url_publique,
        "proxy_ips": list(running.proxy_ips),
        "ecoute": running.ecoute,
        "enregistre": {
            "niveau": on_disk.niveau,
            "url_publique": on_disk.url_publique,
            "proxy_ips": list(on_disk.proxy_ips),
        },
        "redemarrage_necessaire": on_disk != running,
        "modifiable": bool(configurateur) and not in_docker(),
        "docker": in_docker(),
        "admin_distance": {
            "actif": bool(admin_distance),
            "docker": in_docker(),
            "modifiable": bool(configurateur if strict is None else strict) and not in_docker(),
        },
        "peut_redemarrer": can_restart(),
        "adresse": f"http://{_m.IP_LAN or _m.local_ip()}:{running.port}/",
        "appareils": _m.DEVICES.liste(),
        "avertissements": {"reseau": _t(setup_wizard.WARNING_NETWORK), "proxy": _t(setup_wizard.WARNING_PROXY)},
        "niveaux": {
            level: {"titre": _t(title), "detail": _t(detail)}
            for level, (_, title, detail) in setup_wizard.LEVELS_TEXT.items()
        },
    }


def apply(data, configurateur):
    """Save the new access level in the configuration (for the next start).

    Automatic approvals do not depend on the level: they are set per conversation (decision of 2026-10-31).
    """
    if in_docker():
        raise ValueError(
            _t(
                "Dans Docker, le niveau d'accès vient de la variable LUTIN_NIVEAU du conteneur : change-la là (docs/DOCKER.md)."
            )
        )
    if not configurateur:
        raise ValueError(_t("Le niveau d'accès ne se change que depuis cette machine."))
    level = str(data.get("niveau", ""))
    if level not in _sec.LEVELS:
        raise ValueError(_t("Niveau inconnu : {}").format(level))
    current = _m.SECURITY
    new_security = _sec.Security(
        niveau=level,
        port=current.port,
        ecoute=current.ecoute if level != _sec.LOCAL else "",
        url_publique=str(data.get("url_publique", "")).strip() if level == _sec.PROXY else "",
        proxy_ips=[x for x in str(" ".join(data.get("proxy_ips") or [])).replace(",", " ").split() if x]
        if level == _sec.PROXY
        else [],
    )
    if level != _sec.LOCAL and not data.get("comprend"):
        raise ValueError(_t("Coche « J'ai compris les risques » pour ouvrir l'accès."))
    problems = new_security.valider()
    if problems:
        raise ValueError(_t("Sécurité : ") + " ; ".join(problems))
    cfg = _m.read_config()
    cfg["securite"] = dict(vars(new_security), proxy_ips=list(new_security.proxy_ips))
    _m.write_config(cfg)
    _m.log_event(f"Niveau d'accès enregistré : {level} (actif au prochain démarrage)")
    return {"redemarrage_necessaire": new_security != current}


def restart():
    """Exit with the "restart me" code after answering. Refused while the model is answering."""
    if not can_restart():
        raise ValueError(_t("Lutin n'a pas été lancé par la commande « lutin » : relance-le toi-même."))
    if _m.ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours : attends la fin avant de redémarrer."))
    _m.log_event("Redémarrage demandé depuis la page.")
    threading.Timer(0.8, os._exit, [RESTART_CODE]).start()
    return {"ok": True}


UPDATE = {"etat": "", "lignes": [], "avant": "", "apres": ""}
_update_lock = threading.Lock()


def update():
    """Update Lutin from the page (same as `lutin update --app`).

    It then restarts by itself when it runs under the supervision of `lutin` or of the tray icon.
    Progress is read with `update_state()`.
    """
    from . import offline

    if in_docker():
        raise ValueError(
            _t(
                "Dans Docker, la mise à jour se fait en récupérant la nouvelle image : docker compose pull && docker compose up -d"
            )
        )
    if offline.is_active():
        raise ValueError(_t("Mode hors ligne strict : Lutin n'est pas mis à jour."))
    if _m.ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours : attends la fin avant de mettre à jour."))
    with _update_lock:
        if UPDATE["etat"] == "en cours":
            raise ValueError(_t("Une mise à jour est déjà en cours."))
        UPDATE.update(etat="en cours", lignes=[_t("Recherche de la dernière version…")], avant="", apres="")

    def work():
        from . import cli

        try:
            code, before, after = cli.detailed_update(UPDATE["lignes"].append, UPDATE["lignes"].append, capturer=True)
        except Exception as error:  # noqa: BLE001 — the page must always learn how it ended
            UPDATE.update(etat="erreur")
            UPDATE["lignes"].append(str(error)[:300])
            return
        UPDATE.update(avant=before, apres=after or "")
        if code != 0:
            UPDATE["etat"] = "erreur"
        elif not after:
            UPDATE["etat"] = "a_jour"
        elif can_restart():
            UPDATE["etat"] = "redemarrage"
            UPDATE["lignes"].append(_t("Redémarrage de Lutin pour appliquer la mise à jour…"))
            # Leave the page time to read the state.
            threading.Timer(1.5, restart).start()
        else:
            UPDATE["etat"] = "fini"
            UPDATE["lignes"].append(_t("Relance Lutin toi-même pour appliquer la mise à jour (fermer puis rouvrir)."))

    threading.Thread(target=work, daemon=True, name="mise-a-jour").start()
    return dict(UPDATE)


def update_state():
    return dict(UPDATE)


def restore_stream(flux, size):
    """Restore a backup (.zip) received as a stream.

    The archive is checked entirely before anything is written; the current state is kept in a zip first.
    """
    if size <= 0 or size > MAX_RESTORE:
        raise ValueError(_t("Archive vide ou trop grande."))
    config_file = _m.config_path()
    folders = {"config": config_file.parent if config_file else None, "donnees": _m.DATA, "memoire": _m.MEMORY}
    with tempfile.TemporaryDirectory(prefix="lutin-restauration-") as tmp:
        archive = Path(tmp) / "sauvegarde.zip"
        with open(archive, "wb") as output:
            remaining = size
            while remaining > 0:
                chunk = flux.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                output.write(chunk)
                remaining -= len(chunk)
        if remaining:
            raise ValueError(_t("Envoi interrompu."))
        result = backup.restore(folders, archive, dossier_secours=_m.DATA / "import")
    _m.log_event("Sauvegarde restaurée : {} fichiers".format(result["fichiers"]))
    RESTORED["fait"] = True
    return dict(result, redemarrage_necessaire=True)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, RESTORED, UPDATE, initial=True)
