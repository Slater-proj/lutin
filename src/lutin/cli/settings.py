"""Settings commands: security level, strict offline mode, language, workspaces, MCP connectors."""

import os
import sys
from pathlib import Path

from .. import config, offline, i18n, security, workspaces
from ..i18n import t as _t
from .installation import context


def command_offline(args):
    """`lutin offline`: show or change the strict offline mode."""
    folders, _ = context()
    config_path = Path(folders["config"]) / "config.json"
    if args.etat != "etat":
        offline.set_mode(args.etat == "oui", config_path)
    active = offline.is_active(config_path)
    print(
        _t("Mode hors ligne strict : {}.").format(
            _t("ACTIF (aucune connexion vers Internet)") if active else _t("coupé")
        )
    )
    if args.etat != "etat":
        print(_t("Si Lutin tourne, il en tient compte tout de suite."))
    return 0


def command_works(args):
    """`lutin workspaces`: list, add, remove or choose the work folders."""
    folders, cfg = context()
    forbidden = [folders["config"], folders["donnees"], folders["memoire"], folders["cache"]]
    try:
        if args.action == "ajouter":
            workspace = workspaces.add(cfg, args.valeur, args.nom, forbidden)
            config.save(folders, cfg)
            print(_t("✔ Dossier de travail « {} » : {}").format(workspace["nom"], workspace["chemin"]))
        elif args.action == "retirer":
            workspaces.remove(cfg, args.valeur or "")
            config.save(folders, cfg)
            print(_t("✔ Retiré de la liste (les fichiers ne sont pas touchés)."))
        elif args.action == "actif":
            workspace = workspaces.choose(cfg, args.valeur or "")
            config.save(folders, cfg)
            print(_t("✔ Dossier actif : {} ({})").format(workspace["nom"], workspace["chemin"]))
            print(_t("Si Lutin tourne déjà, choisis aussi ce dossier dans l'interface (ou relance Lutin)."))
    except workspaces.WorkError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    active = workspaces.active(cfg)
    for workspace in workspaces.entries(cfg):
        print(
            "{} {:<14} {:<22} {}".format(
                "→" if active and workspace["id"] == active["id"] else " ",
                workspace["id"],
                workspace["nom"],
                workspace["chemin"],
            )
        )
    if not workspaces.entries(cfg):
        print(_t("Aucun dossier de travail : lutin workspaces add <chemin>"))
    return 0


def _pairs(option, given):
    """The NAME=VALUE pairs of a repeatable option; one without its « = » is refused, never left out without a word."""
    for pair in given:
        if "=" not in pair:
            # The value may be a key typed without its name: it is not repeated on the screen.
            raise ValueError(_t("{} attend NOM=VALEUR.").format(option))
    return dict(pair.split("=", 1) for pair in given)


def command_mcp(args):
    """`lutin mcp`: the MCP connectors on the command line (useful in Docker, where the page cannot edit them)."""
    folders, cfg = context()
    active = workspaces.active(cfg)
    # The core reads these folders at import: set them without creating anything (no work folder, no setting).
    os.environ.setdefault("LUTIN_RACINE", str(active["chemin"] if active else Path.home() / "Lutin"))
    os.environ.setdefault("LUTIN_DONNEES", str(folders["donnees"]))
    os.environ.setdefault("LUTIN_MEMOIRE", str(folders["memoire"]))
    from .. import mcp

    try:
        if args.action == "ajouter":
            if not args.nom or not args.cible:
                raise ValueError(_t("lutin mcp add <nom> <commande ou adresse>"))
            connector_id = mcp.add(
                args.nom,
                None if args.cible.lower().startswith(("http://", "https://")) else args.cible,
                args.cible if args.cible.lower().startswith(("http://", "https://")) else "",
                _pairs("--env", args.env),
                _pairs("--header", args.header),
            )
            print(
                _t("✔ Connecteur « {} » ajouté. Étape suivante : lutin mcp refresh {}").format(
                    connector_id, connector_id
                )
            )
        elif args.action == "retirer":
            mcp.remove(mcp.identifier(args.nom))
            print(_t("✔ Connecteur retiré."))
        elif args.action == "actualiser":
            count = mcp.refresh(mcp.identifier(args.nom))
            mcp.close()
            print(
                _t(
                    "✔ {} outil(s) trouvé(s). Autorise ceux que le modèle peut utiliser : lutin mcp allow {} <outil>"
                ).format(count, args.nom)
            )
        elif args.action in ("autoriser", "interdire"):
            mcp.set_value(mcp.identifier(args.nom), outil=args.cible, autorise=args.action == "autoriser")
            print(_t("✔ Fait."))
        elif args.action == "ecriture":
            mcp.set_value(mcp.identifier(args.nom), lecture_seule=False)
            print(
                _t(
                    "✔ Ce connecteur n'est plus en lecture seule : ses outils qui modifient quelque chose restent soumis à ton accord, à chaque appel."
                )
            )
    except ValueError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    for connector in mcp.view():
        print(
            "{:<16} {:<8} {}".format(
                connector["id"],
                _t("lecture seule") if connector["lecture_seule"] else _t("écriture"),
                (connector["url"] or " ".join(connector["commande"] or []))[:60],
            )
        )
        for tool in connector["outils"]:
            print(
                "    {} {:<28} {}".format(
                    "☑" if tool["autorise"] else "☐",
                    tool["nom"],
                    _t("lecture") if tool["lecture"] else _t("modifie quelque chose"),
                )
            )
    if not mcp.view():
        print(_t("Aucun connecteur : lutin mcp add <nom> <commande ou adresse>"))
    return 0


def command_security(args):
    """`lutin security`: show the access level and open or close remote administration."""
    folders, cfg = context()
    if getattr(args, "admin_distance", None):
        cfg["admin_a_distance"] = args.admin_distance == "on"
        config.save(folders, cfg)
        print(_t("✔ Administration à distance {}.").format(_t("ouverte") if cfg["admin_a_distance"] else _t("fermée")))
    policy = security.Security.depuis_dict(cfg["securite"])
    label = {
        security.LOCAL: _t("cette machine seulement"),
        security.RESEAU: _t("réseau local (code PIN)"),
        security.PROXY: _t("derrière un proxy"),
    }[policy.niveau]
    print(_t("Niveau : {} — {}").format(policy.niveau, label))
    if policy.niveau == security.PROXY:
        print(
            _t("Adresse publique : {}   Proxy de confiance : {}").format(
                policy.url_publique, ", ".join(policy.proxy_ips)
            )
        )
    for problem in policy.valider():
        print("⚠ " + problem)
    print(
        _t("Administration à distance : {}").format(
            _t("ouverte (tout appareil connecté peut configurer)")
            if cfg.get("admin_a_distance")
            else _t("fermée (seule cette machine configure)")
        )
    )
    print(_t("Pour changer : lutin setup --level local|reseau|proxy ; lutin security --remote-admin on|off"))
    return 0


LANGUAGE_NAMES = {"fr": "Français", "en": "English"}


def command_language(args):
    """`lutin language`: show the language; with fr, en or auto, save it (auto = follow the system language)."""
    folders, _ = context()
    config_path = Path(folders["config"]) / "config.json"
    if args.valeur:
        try:
            i18n.save_language(args.valeur.strip().lower(), config_path)
        except ValueError as error:
            print("✘ " + str(error), file=sys.stderr)
            return 2
    print(_t("Langue : {}").format(LANGUAGE_NAMES[i18n.language()]))
    forced = os.environ.get("LUTIN_LANGUE", "").strip().lower()
    if forced in i18n.LANGUAGES:
        print(_t("La variable LUTIN_LANGUE ({}) l'emporte sur ce réglage.").format(forced))
    elif not args.valeur:
        print(_t("Pour changer : lutin language fr|en|auto (auto : suivre la langue du système)"))
    return 0
