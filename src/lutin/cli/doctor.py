"""`lutin doctor`: a diagnostic with nothing personal in it, to attach to a problem report."""

import os
from pathlib import Path

from .. import __version__, hardware, ollama_client, security
from ..i18n import t as _t
from .installation import context


def diagnostic(cfg, folders, profil, ollama):
    """Return [(level, text)] about the machine and the setup.

    No conversation and nothing personal: it can be pasted into a problem report.
    """
    lines = [
        ("info", "Lutin " + __version__),
        ("info", _t("Machine : {}").format(profil.resume())),
        ("info", _t("Système : {} {}").format(profil.systeme, profil.architecture)),
    ]
    if profil.sans_gpu():
        lines.append(("attention", _t("Pas de carte graphique utilisable : les modèles tourneront sur le processeur.")))
        if os.environ.get("LUTIN_DOCKER"):
            lines.append(
                (
                    "attention",
                    _t(
                        "Dans un conteneur, la carte doit être donnée au conteneur : NVIDIA avec --gpus all, AMD avec l'image :rocm et /dev/kfd + /dev/dri (docs/DOCKER.md)."
                    ),
                )
            )
    lines.extend(
        ("info", _t("Carte : {} ({:g} Go, source : {})").format(gpu.nom, gpu.vram_go, gpu.source))
        for gpu in profil.gpus
    )
    try:
        lines.append(("ok", _t("Ollama {} répond").format(ollama.version())))
        installed = ollama.installed()
        lines.append(("ok" if installed else "attention", _t("{} modèle(s) installé(s)").format(len(installed))))
    except ollama_client.OllamaError:
        lines.append(
            (
                "erreur",
                _t("Ollama ne répond pas (installé : {})").format(
                    "oui" if ollama_client.find_executable(profil.systeme) else "non"
                ),
            )
        )
    security_policy = security.Security.depuis_dict(cfg["securite"])
    lines.append(("info", _t("Niveau de sécurité : ") + security_policy.niveau))
    lines += [("erreur", problem) for problem in security_policy.valider()]
    lines.extend(
        (
            "attention" if disk.libre_go < 20 else "info",
            f"Disque {disk.racine} : {disk.libre_go:g} Go libres",
        )
        for disk in profil.disques
    )
    lines.append(
        (
            "ok" if cfg["installe"] else "attention",
            _t("Installation guidée : ") + ("faite" if cfg["installe"] else _t("à faire (lutin setup)")),
        )
    )
    return lines


def diagnostic_base(dossier_donnees):
    """Return [(level, text)] about the conversation database (ADR 0017, points 7 and 8).

    Covers a network share, whether the database is readable (opened read-only) and the copies set aside. Nothing
    personal: no title, no content.
    """
    os.environ.setdefault("LUTIN_DONNEES", str(dossier_donnees))
    from .. import store

    lines = []
    database = Path(dossier_donnees) / "lutin.db"
    if store.network_notice(dossier_donnees):
        lines.append(("attention", store.network_notice(dossier_donnees)))
    if database.is_file():
        import sqlite3

        try:
            con = sqlite3.connect(f"file:{database.resolve().as_posix()}?mode=ro", uri=True, timeout=5)
            try:
                state = con.execute("PRAGMA quick_check").fetchone()[0]
                count = con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            finally:
                con.close()
            lines.append(
                ("ok", _t("Base des conversations : {} conversation(s), vérifiée").format(count))
                if state == "ok"
                else (
                    "erreur",
                    _t(
                        "Base des conversations abîmée ({}) : arrête Lutin, puis lutin export --conversations pour sauver ce qui se lit, ou lutin restore avec une sauvegarde."
                    ).format(state),
                )
            )
        except sqlite3.Error as error:
            lines.append(
                (
                    "erreur",
                    _t(
                        "Base des conversations illisible ({}) : au prochain démarrage, Lutin la mettra de côté et repartira d'une base vide. Sauvegardes : {}"
                    ).format(error, Path(dossier_donnees) / "sauvegardes"),
                )
            )
    else:
        lines.append(("info", _t("Pas encore de base des conversations : elle sera créée au premier démarrage.")))
    lines.extend(
        (
            "attention",
            _t("Base illisible mise de côté : {} (sauvegardes : {})").format(
                copy_path, Path(dossier_donnees) / "sauvegardes"
            ),
        )
        for copy_path in store.set_aside_copies()[:3]
    )
    return lines


def diagnostic_secrets(data_folder):
    """Return [(level, text)] about the store of secrets (ADR 0061): counts only, never a name nor a value."""
    from .. import sealed_store, secret_files, secret_migration

    try:
        store = secret_files.store(data_folder)
        view, waiting = store.view(), secret_migration.preview(data_folder)["secrets"]
        names = store.names() if view["in_use"] and view["state"] == "ready" else []
        unread = sum(store.value(name) is None for name in names)
    except (sealed_store.SealedError, OSError) as error:
        return [("erreur", str(error))]
    lines = []
    if view["in_use"] and view["state"] != "ready":
        lines.append(("erreur" if view["state"] == "damaged" else "attention", store.explain()))
    elif view["in_use"]:
        lines.append(("ok", _t("Coffre des secrets : {} secret(s) chiffré(s), relus").format(len(names) - unread)))
    if unread:
        lines.append(("erreur", _t("{} secret(s) du coffre ne se relisent pas : à saisir à nouveau.").format(unread)))
    if waiting:
        text = _t("{} secret(s) de la version précédente encore lisible(s) : « lutin secrets migrate » les chiffre.")
        lines.append(("attention", text.format(waiting)))
    return lines


def diagnostic_workspaces():
    """Return [(level, text)] about the followed jobs, the ephemeral workspaces and the Docker workspaces (OBS-004): their
    state and size, and what a crash or a deletion left behind. Read-only; no command, folder or name."""
    from .. import workspace_doctor

    return workspace_doctor.lines(workspace_doctor.diagnose())


def command_doctor(args):
    """`lutin doctor`: print the diagnostic lines, one per finding."""
    folders, cfg = context()
    from .. import docker_doctor

    for level, text in (
        diagnostic(cfg, folders, hardware.detect(), ollama_client.Ollama())
        + diagnostic_base(folders["donnees"])
        + diagnostic_secrets(folders["donnees"])
        + docker_doctor.diagnose()
        + diagnostic_workspaces()
    ):
        print("{} {}".format({"ok": "✔", "info": " ", "attention": "⚠", "erreur": "✘"}[level], text))
    return 0
