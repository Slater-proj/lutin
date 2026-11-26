"""`lutin doctor`: a diagnostic with nothing personal in it, to attach to a problem report."""

import os
from pathlib import Path

from .. import __version__, hardware, ollama_client, security
from ..i18n import t as _t
from .installation import context


def diagnostic(cfg, dossiers, profil, ollama):
    """[(niveau, texte)] — sans conversation ni contenu personnel : peut être collé dans un rapport de problème."""
    lignes = [
        ("info", "Lutin " + __version__),
        ("info", _t("Machine : {}").format(profil.resume())),
        ("info", _t("Système : {} {}").format(profil.systeme, profil.architecture)),
    ]
    if profil.sans_gpu():
        lignes.append(
            ("attention", _t("Pas de carte graphique utilisable : les modèles tourneront sur le processeur."))
        )
        if os.environ.get("LUTIN_DOCKER"):
            lignes.append(
                (
                    "attention",
                    _t(
                        "Dans un conteneur, la carte doit être donnée au conteneur : NVIDIA avec --gpus all, AMD avec l'image :rocm et /dev/kfd + /dev/dri (docs/DOCKER.md)."
                    ),
                )
            )
    for g in profil.gpus:
        lignes.append(("info", _t("Carte : {} ({:g} Go, source : {})").format(g.nom, g.vram_go, g.source)))
    try:
        lignes.append(("ok", _t("Ollama {} répond").format(ollama.version())))
        installes = ollama.installes()
        lignes.append(("ok" if installes else "attention", _t("{} modèle(s) installé(s)").format(len(installes))))
    except ollama_client.OllamaError:
        lignes.append(
            (
                "erreur",
                _t("Ollama ne répond pas (installé : {})").format(
                    "oui" if ollama_client.find_executable(profil.systeme) else "non"
                ),
            )
        )
    s = security.Security.depuis_dict(cfg["securite"])
    lignes.append(("info", _t("Niveau de sécurité : ") + s.niveau))
    lignes += [("erreur", p) for p in s.valider()]
    for disque in profil.disques:
        lignes.append(
            (
                "attention" if disque.libre_go < 20 else "info",
                f"Disque {disque.racine} : {disque.libre_go:g} Go libres",
            )
        )
    lignes.append(
        (
            "ok" if cfg["installe"] else "attention",
            _t("Installation guidée : ") + ("faite" if cfg["installe"] else _t("à faire (lutin setup)")),
        )
    )
    return lignes


def diagnostic_base(dossier_donnees):
    """[(niveau, texte)] sur la base des conversations (ADR 0017, points 7 et 8) : partage réseau, base lisible ou non (ouverte en lecture seule),
    copies mises de côté. Rien de personnel : ni titre ni contenu."""
    os.environ.setdefault("LUTIN_DONNEES", str(dossier_donnees))
    from .. import store

    lignes = []
    base = Path(dossier_donnees) / "lutin.db"
    if store.network_notice(dossier_donnees):
        lignes.append(("attention", store.network_notice(dossier_donnees)))
    if base.is_file():
        import sqlite3

        try:
            con = sqlite3.connect(f"file:{base.resolve().as_posix()}?mode=ro", uri=True, timeout=5)
            try:
                etat = con.execute("PRAGMA quick_check").fetchone()[0]
                nombre = con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            finally:
                con.close()
            lignes.append(
                ("ok", _t("Base des conversations : {} conversation(s), vérifiée").format(nombre))
                if etat == "ok"
                else (
                    "erreur",
                    _t(
                        "Base des conversations abîmée ({}) : arrête Lutin, puis lutin export --conversations pour sauver ce qui se lit, ou lutin restore avec une sauvegarde."
                    ).format(etat),
                )
            )
        except sqlite3.Error as e:
            lignes.append(
                (
                    "erreur",
                    _t(
                        "Base des conversations illisible ({}) : au prochain démarrage, Lutin la mettra de côté et repartira d'une base vide. Sauvegardes : {}"
                    ).format(e, Path(dossier_donnees) / "sauvegardes"),
                )
            )
    else:
        lignes.append(("info", _t("Pas encore de base des conversations : elle sera créée au premier démarrage.")))
    for copie in store.set_aside_copies()[:3]:
        lignes.append(
            (
                "attention",
                _t("Base illisible mise de côté : {} (sauvegardes : {})").format(
                    copie, Path(dossier_donnees) / "sauvegardes"
                ),
            )
        )
    return lignes


def command_doctor(args):
    d, cfg = context()
    from .. import docker_doctor

    for niveau, texte in (
        diagnostic(cfg, d, hardware.detect(), ollama_client.Ollama())
        + diagnostic_base(d["donnees"])
        + docker_doctor.diagnose()
    ):
        print("{} {}".format({"ok": "✔", "info": " ", "attention": "⚠", "erreur": "✘"}[niveau], texte))
    return 0
