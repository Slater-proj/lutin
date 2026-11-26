"""Starting Lutin: guided setup, the server and its supervisor, the tray icon, start with the session."""

import argparse
import os
import subprocess
import sys
import time

from .. import setup_wizard
from ..i18n import t as _t
from .installation import context


# Codes de sortie d'un arrêt voulu (Ctrl+C, arrêt demandé) : pas de relance automatique.
NORMAL_EXITS = {0, 130, -2, -15, 3221225786, -1073741510}
RESTART_CODE = (
    75  # « relance-moi » demandé depuis la page (voir lutin.access) : relance immédiate, ce n'est pas une panne
)


def supervise(lancer, attendre=time.sleep, horloge=time.time, maximum=5, fenetre=600, delai=3, ecrire=print):
    """Relance le serveur s'il s'arrête sur une erreur (au plus `maximum` fois par `fenetre` secondes), jamais s'il a été arrêté volontairement.
    `lancer(premiere_fois)` exécute le serveur et renvoie son code de sortie."""
    pannes, premiere = [], True
    while True:
        code = lancer(premiere)
        premiere = False
        if code in NORMAL_EXITS:
            return 0
        if code == RESTART_CODE:
            ecrire(_t("Redémarrage demandé : Lutin se relance."))
            continue
        maintenant = horloge()
        pannes = [t for t in pannes if maintenant - t < fenetre] + [maintenant]
        if len(pannes) > maximum:
            ecrire(
                _t(
                    "Lutin s'est arrêté {} fois en {} minutes (dernier code : {}) : je n'insiste pas. Voir le journal : lutin doctor."
                ).format(len(pannes), fenetre // 60, code)
            )
            return 1
        ecrire(
            _t("Lutin s'est arrêté sur une erreur (code {}). Relance dans {} s ({}/{}).").format(
                code, delai, len(pannes), maximum
            )
        )
        attendre(delai)


def command_setup(args, es=None):
    d, cfg = context()
    options = {
        "niveau": args.niveau,
        "port": args.port,
        "url": args.url,
        "proxy_ips": args.proxy_ips,
        "travail": args.travail,
        "dossier_modeles": args.dossier_modeles,
        "roles": [r.strip() for r in args.roles.split(",") if r.strip()] if args.roles else None,
        "sans_modeles": args.sans_modeles,
        "sans_ollama": args.sans_ollama,
        "reconfigurer": getattr(args, "reconfigurer", False),
        "ecoute": getattr(args, "ecoute", None),
        "langue": getattr(args, "langue", None),
    }
    es = es or setup_wizard.Es(oui=args.oui)
    try:
        setup_wizard.run(cfg, d, es, options)
    except ValueError as e:
        print("✘ " + str(e), file=sys.stderr)
        return 2
    return 0


def start_child(sans_navigateur):
    """Exécute `lutin serve --no-supervisor` dans un processus séparé et renvoie son code ; s'il faut s'arrêter, le processus enfant s'arrête avec nous."""
    commande = [sys.executable, "-m", "lutin", "serve", "--no-supervisor"] + (
        ["--no-browser"] if sans_navigateur else []
    )
    enfant = subprocess.Popen(commande, env=dict(os.environ, LUTIN_SUPERVISE="1"))
    try:
        return enfant.wait()
    except KeyboardInterrupt:
        enfant.terminate()
        try:
            enfant.wait(10)
        except subprocess.TimeoutExpired:
            enfant.kill()
        return 130
    finally:
        if enfant.poll() is None:
            enfant.kill()


def command_tray(args):
    from .. import tray

    d, cfg = context()
    return tray.command(d, cfg, ouvrir=not getattr(args, "no_browser", False))


def command_serve(args):
    from .. import startup

    d, cfg = context()
    if not cfg["installe"]:
        print(_t("Première utilisation : installation guidée.\n"))
        if command_setup(
            argparse.Namespace(
                oui=False,
                niveau=None,
                port=None,
                url=None,
                proxy_ips=None,
                travail=None,
                dossier_modeles=None,
                roles=None,
                sans_modeles=False,
                sans_ollama=False,
                reconfigurer=False,
            )
        ):
            return 2
        d, cfg = context()
    sans_navigateur = getattr(args, "sans_navigateur", False)
    if getattr(args, "sans_superviseur", False):
        startup.start_server(cfg, d, ouvrir_navigateur=not sans_navigateur)
        return 0
    return supervise(
        lambda premiere: start_child(sans_navigateur or not premiere)
    )  # le navigateur ne s'ouvre qu'au premier démarrage, pas à chaque relance


def command_autostart(args):
    from .. import power

    try:
        e = (
            power.install_startup()
            if args.action == "installer"
            else power.remove_startup()
            if args.action == "retirer"
            else power.startup_state()
        )
    except ValueError as err:
        print("✘ " + str(err), file=sys.stderr)
        return 1
    print(_t("Démarrage automatique : ") + (_t("activé") if e["installe"] else _t("désactivé")))
    print(e["limites"])
    return 0
