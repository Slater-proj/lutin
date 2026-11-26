"""Settings commands: security level, strict offline mode, language, workspaces, MCP connectors."""

import os
import sys
from pathlib import Path

from .. import config, offline, i18n, security, workspaces
from ..i18n import t as _t
from .installation import context


def command_offline(args):
    d, _ = context()
    chemin = Path(d["config"]) / "config.json"
    if args.etat != "etat":
        offline.set_mode(args.etat == "oui", chemin)
    actif = offline.is_active(chemin)
    print(
        _t("Mode hors ligne strict : {}.").format(
            _t("ACTIF (aucune connexion vers Internet)") if actif else _t("coupé")
        )
    )
    if args.etat != "etat":
        print(_t("Si Lutin tourne, il en tient compte tout de suite."))
    return 0


def command_works(args):
    d, cfg = context()
    interdits = [d["config"], d["donnees"], d["memoire"], d["cache"]]
    try:
        if args.action == "ajouter":
            t = workspaces.add(cfg, args.valeur, args.nom, interdits)
            config.save(d, cfg)
            print(_t("✔ Dossier de travail « {} » : {}").format(t["nom"], t["chemin"]))
        elif args.action == "retirer":
            workspaces.remove(cfg, args.valeur or "")
            config.save(d, cfg)
            print(_t("✔ Retiré de la liste (les fichiers ne sont pas touchés)."))
        elif args.action == "actif":
            t = workspaces.choose(cfg, args.valeur or "")
            config.save(d, cfg)
            print(_t("✔ Dossier actif : {} ({})").format(t["nom"], t["chemin"]))
            print(_t("Si Lutin tourne déjà, choisis aussi ce dossier dans l'interface (ou relance Lutin)."))
    except workspaces.WorkError as e:
        print("✘ " + str(e), file=sys.stderr)
        return 1
    actif = workspaces.active(cfg)
    for t in workspaces.entries(cfg):
        print(
            "{} {:<14} {:<22} {}".format(
                "→" if actif and t["id"] == actif["id"] else " ", t["id"], t["nom"], t["chemin"]
            )
        )
    if not workspaces.entries(cfg):
        print(_t("Aucun dossier de travail : lutin workspaces add <chemin>"))
    return 0


def command_mcp(args):
    """Les connecteurs MCP en ligne de commande (utile dans Docker, où la page ne peut pas les modifier)."""
    d, cfg = context()
    actif = workspaces.active(
        cfg
    )  # le moteur lit ces dossiers à l'import : on les fixe sans rien créer (ni dossier de travail, ni réglage)
    os.environ.setdefault("LUTIN_RACINE", str(actif["chemin"] if actif else Path.home() / "Lutin"))
    os.environ.setdefault("LUTIN_DONNEES", str(d["donnees"]))
    os.environ.setdefault("LUTIN_MEMOIRE", str(d["memoire"]))
    from .. import mcp

    try:
        if args.action == "ajouter":
            if not args.nom or not args.cible:
                raise ValueError(_t("lutin mcp add <nom> <commande ou adresse>"))
            env = dict(x.split("=", 1) for x in args.env if "=" in x)
            ident = mcp.add(
                args.nom,
                None if args.cible.lower().startswith(("http://", "https://")) else args.cible,
                args.cible if args.cible.lower().startswith(("http://", "https://")) else "",
                env,
            )
            print(_t("✔ Connecteur « {} » ajouté. Étape suivante : lutin mcp refresh {}").format(ident, ident))
        elif args.action == "retirer":
            mcp.remove(mcp.identifier(args.nom))
            print(_t("✔ Connecteur retiré."))
        elif args.action == "actualiser":
            n = mcp.refresh(mcp.identifier(args.nom))
            mcp.close()
            print(
                _t(
                    "✔ {} outil(s) trouvé(s). Autorise ceux que le modèle peut utiliser : lutin mcp allow {} <outil>"
                ).format(n, args.nom)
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
    except ValueError as e:
        print("✘ " + str(e), file=sys.stderr)
        return 1
    for c in mcp.view():
        print(
            "{:<16} {:<8} {}".format(
                c["id"],
                _t("lecture seule") if c["lecture_seule"] else _t("écriture"),
                (c["url"] or " ".join(c["commande"] or []))[:60],
            )
        )
        for o in c["outils"]:
            print(
                "    {} {:<28} {}".format(
                    "☑" if o["autorise"] else "☐",
                    o["nom"],
                    _t("lecture") if o["lecture"] else _t("modifie quelque chose"),
                )
            )
    if not mcp.view():
        print(_t("Aucun connecteur : lutin mcp add <nom> <commande ou adresse>"))
    return 0


def command_security(args):
    d, cfg = context()
    if getattr(args, "admin_distance", None):
        cfg["admin_a_distance"] = args.admin_distance == "on"
        config.save(d, cfg)
        print(_t("✔ Administration à distance {}.").format(_t("ouverte") if cfg["admin_a_distance"] else _t("fermée")))
    s = security.Security.depuis_dict(cfg["securite"])
    texte = {
        security.LOCAL: _t("cette machine seulement"),
        security.RESEAU: _t("réseau local (code PIN)"),
        security.PROXY: _t("derrière un proxy"),
    }[s.niveau]
    print(_t("Niveau : {} — {}").format(s.niveau, texte))
    if s.niveau == security.PROXY:
        print(_t("Adresse publique : {}   Proxy de confiance : {}").format(s.url_publique, ", ".join(s.proxy_ips)))
    for p in s.valider():
        print("⚠ " + p)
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
    """Sans argument : affiche la langue. Avec fr, en ou auto : l'enregistre (auto = suivre la langue du système)."""
    d, _ = context()
    chemin = Path(d["config"]) / "config.json"
    if args.valeur:
        try:
            i18n.save_language(args.valeur.strip().lower(), chemin)
        except ValueError as e:
            print("✘ " + str(e), file=sys.stderr)
            return 2
    print(_t("Langue : {}").format(LANGUAGE_NAMES[i18n.language()]))
    imposee = os.environ.get("LUTIN_LANGUE", "").strip().lower()
    if imposee in i18n.LANGUAGES:
        print(_t("La variable LUTIN_LANGUE ({}) l'emporte sur ce réglage.").format(imposee))
    elif not args.valeur:
        print(_t("Pour changer : lutin language fr|en|auto (auto : suivre la langue du système)"))
    return 0
