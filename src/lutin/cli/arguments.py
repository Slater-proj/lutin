"""The argument parser of the `lutin` command: the general help, the English names and their French aliases."""

import argparse

from .. import __version__, i18n
from ..i18n import t as _t


HELP_GENERAL = """Lutin : un assistant IA local qui choisit les modèles adaptés à ta machine.

  lutin               démarre (la première fois : installation guidée ; sinon il ne change rien)
  lutin setup         installation guidée (sans effet si Lutin est déjà installé ; --reconfigure pour changer)
  lutin update        met à jour Lutin et cherche des mises à jour de modèles
  lutin chat          discuter dans le terminal
  lutin models       modèles conseillés pour ta machine, installés, mises à jour
  lutin pin           code PIN pour connecter un appareil (niveau « réseau »)
  lutin devices     appareils connectés / révoquer
  lutin security      niveau d'accès actuel
  lutin offline    mode hors ligne strict (aucune connexion vers Internet)
  lutin workspaces       dossiers de travail (lister, ajouter, retirer, actif)
  lutin import-project      reprendre un projet Claude (CLAUDE.md, .claude/) : travailler dedans ou en copie
  lutin migrate     reprendre les données d'un autre assistant (conversations, mémoire, skills, réglages)
  lutin log       ce que Lutin a modifié ou lancé, avec quel accord
  lutin bench         mesurer un modèle sur cette machine (vitesse, outils, code, français)
  lutin bench-engines comparer les moteurs (Ollama, llama.cpp) sur le même modèle
  lutin backup    exporter tes données dans un .zip ; lutin restore pour les remettre
  lutin export --conversations   tes conversations en fichiers de la version 0.x (retour arrière)
  lutin doctor        diagnostic (à joindre à un rapport de problème)
  lutin colibri       Colibri (expérimental) : installer (somme vérifiée), démarrer, arrêter
"""


def values(table):
    """Un choix qui accepte l'anglais (le nom officiel, montré dans l'aide) ET le français (l'ancien nom, toujours accepté). `table` : {valeur interne (français): (nom anglais, autres noms…)}.
    Renvoie (fonction de conversion pour `type=`, texte d'aide pour `metavar=`) ; le programme continue de travailler avec les valeurs internes."""
    connus = {}
    for interne, noms in table.items():
        for nom in (interne,) + tuple(noms):
            connus[nom.lower()] = interne
    officiels = [noms[0] for noms in table.values()]

    def convertir(texte):
        interne = connus.get(str(texte).strip().lower())
        if interne is None:
            raise argparse.ArgumentTypeError(
                _t("valeur inconnue « {} » (choix : {})").format(texte, ", ".join(officiels))
            )
        return interne

    return convertir, "{" + ",".join(officiels) + "}"


# Chaque commande a un NOM ANGLAIS officiel et garde son ancien nom français comme alias : rien de ce qui est écrit dans un script ou une documentation d'avant ne casse.
COMMAND_ALIASES = {
    "models": "modeles",
    "devices": "appareils",
    "security": "securite",
    "workspaces": "travaux",
    "log": "journal",
    "bench-engines": "bench-moteurs",
    "backup": "sauvegarde",
    "restore": "restaurer",
    "offline": "hors-ligne",
    "autostart": "demarrage-auto",
    "migrate": "reprendre",
    "import-project": "importer",
    "language": "langue",
    "engine-trial": "essai-moteur",
    "export": "exporter",
}


def parser():
    p = argparse.ArgumentParser(
        prog="lutin",
        description=_t(HELP_GENERAL),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_t("« lutin <commande> --help » détaille chaque commande."),
    )
    p.add_argument("--version", action="version", version="Lutin " + __version__)
    sp = p.add_subparsers(dest="commande", metavar="<command>")

    def commande(nom, **kw):
        ancien = COMMAND_ALIASES.get(nom)
        return sp.add_parser(nom, aliases=[ancien] if ancien else [], **kw)

    niveaux, mv_niveaux = values({"local": ("local",), "reseau": ("network", "lan"), "proxy": ("proxy",)})
    s = commande("setup", help=_t("installation guidée"))
    s.add_argument(
        "--yes",
        "--oui",
        dest="oui",
        action="store_true",
        help=_t("ne rien demander : valeurs conseillées ou options données"),
    )
    s.add_argument("--level", "--niveau", dest="niveau", type=niveaux, metavar=mv_niveaux)
    s.add_argument("--port", type=int)
    s.add_argument("--url", help=_t("adresse publique (niveau proxy)"))
    s.add_argument(
        "--proxy-ip",
        action="append",
        dest="proxy_ips",
        help=_t("adresse du proxy de confiance (niveau proxy), répétable"),
    )
    s.add_argument("--workspace", "--travail", dest="travail", help=_t("dossier de travail"))
    s.add_argument("--models-dir", "--dossier-modeles", dest="dossier_modeles", help=_t("où ranger les modèles"))
    s.add_argument(
        "--roles", help=_t("rôles à installer, séparés par des virgules (polyvalent,rapide,creatif,code,vision)")
    )
    s.add_argument("--no-models", "--sans-modeles", dest="sans_modeles", action="store_true")
    s.add_argument("--no-ollama", "--sans-ollama", dest="sans_ollama", action="store_true")
    s.add_argument(
        "--listen",
        "--ecoute",
        dest="ecoute",
        help=_t("adresse d'écoute imposée (conteneur : 0.0.0.0) ; interdite au niveau « local »"),
    )
    s.add_argument(
        "--language",
        "--langue",
        dest="langue",
        choices=i18n.LANGUAGES + ("auto",),
        help=_t("langue de l'application (fr, en ou auto)"),
    )
    s.add_argument(
        "--reconfigure",
        "--reconfigurer",
        dest="reconfigurer",
        action="store_true",
        help=_t(
            "refaire l'installation guidée même si Lutin est déjà installé (les modèles déjà là ne sont pas retéléchargés)"
        ),
    )
    sv = commande("serve", help=_t("démarrer le serveur"))
    sv.add_argument("--no-browser", "--sans-navigateur", dest="sans_navigateur", action="store_true")
    sv.add_argument(
        "--no-supervisor",
        "--sans-superviseur",
        dest="sans_superviseur",
        action="store_true",
        help=_t("ne pas relancer automatiquement le serveur s'il s'arrête sur une erreur"),
    )
    u = commande("update", help=_t("mettre à jour Lutin et les modèles"))
    u.add_argument("--app", action="store_true", help=_t("seulement Lutin"))
    u.add_argument(
        "--models",
        "--modeles",
        dest="modeles",
        action="store_true",
        help=_t("seulement la recherche de mises à jour de modèles"),
    )
    u.add_argument(
        "--rollback-to",
        "--revenir-a",
        dest="revenir_a",
        metavar="X.Y.Z",
        help=_t("réinstaller une version publiée (retour arrière), après une sauvegarde de tes données"),
    )
    c = commande("chat", help=_t("discuter dans le terminal"))
    c.add_argument("message", nargs="*", help=_t("un message à envoyer tout de suite (sinon, mode interactif)"))
    actions_modeles, mv_modeles = values(
        {
            "recommander": ("recommend", "suggest"),
            "lister": ("list",),
            "installer": ("install",),
            "supprimer": ("delete", "remove"),
            "maj": ("update",),
        }
    )
    m = commande("models", help=_t("modèles"))
    m.add_argument("action", nargs="?", type=actions_modeles, metavar=mv_modeles, default="recommander")
    m.add_argument("modele", nargs="?", metavar="model")
    m.add_argument(
        "--advanced",
        "--avance",
        dest="avance",
        action="store_true",
        help=_t("inclure les modèles avancés (sans filtre)"),
    )
    m.add_argument(
        "--engine",
        "--moteur",
        dest="moteur",
        default="",
        help=_t(
            "recommander pour ce moteur (ollama, llamacpp…) : seuls les modèles qu'il sait faire tourner sont proposés"
        ),
    )
    commande("pin", help=_t("nouveau code PIN"))
    actions_appareils, mv_appareils = values({"lister": ("list",), "revoquer": ("revoke",)})
    a = commande("devices", help=_t("appareils connectés"))
    a.add_argument("action", nargs="?", type=actions_appareils, metavar=mv_appareils, default="lister")
    a.add_argument("id", nargs="?")
    se = commande("security", help=_t("niveau d'accès et administration à distance"))
    se.add_argument(
        "--remote-admin",
        "--admin-distance",
        dest="admin_distance",
        choices=("on", "off"),
        help=_t("ouvre (on) ou ferme (off) la configuration depuis la page aux appareils déjà connectés"),
    )
    actions_travaux, mv_travaux = values(
        {"lister": ("list",), "ajouter": ("add",), "retirer": ("remove",), "actif": ("active",)}
    )
    tr = commande("workspaces", help=_t("dossiers de travail"))
    tr.add_argument("action", nargs="?", type=actions_travaux, metavar=mv_travaux, default="lister")
    tr.add_argument("valeur", nargs="?", metavar="value", help=_t("chemin (ajouter) ou identifiant (retirer, actif)"))
    tr.add_argument("--name", "--nom", dest="nom", default="", help=_t("nom affiché (ajouter)"))
    jo = commande("log", help=_t("journal des actions"))
    jo.add_argument("-n", type=int, default=30, help=_t("nombre d'actions affichées (30)"))
    modes_banc, mv_modes = values({"rapide": ("fast", "quick"), "approfondi": ("deep", "thorough")})
    bm = commande("bench-engines", help=_t("compare les moteurs (Ollama, llama.cpp) sur le même modèle"))
    bm.add_argument(
        "modele",
        nargs="?",
        metavar="model",
        help=_t("modèle à mesurer (défaut : le modèle principal) ; il doit exister sur chaque moteur comparé"),
    )
    bm.add_argument(
        "--mode",
        type=modes_banc,
        metavar=mv_modes,
        default="rapide",
        help=_t("rapide (environ 1 minute) ou approfondi (environ 5 minutes)"),
    )
    bm.add_argument(
        "--output", "--sortie", dest="sortie", help=_t("écrit le résultat en JSON dans ce fichier, à partager")
    )
    be = commande("bench", help=_t("banc d'essai d'un modèle"))
    be.add_argument("modeles", nargs="*", metavar="models", help=_t("modèles à mesurer (défaut : le modèle principal)"))
    be.add_argument(
        "--fast", "--rapide", dest="rapide", action="store_true", help=_t("vitesse seulement (environ 20 secondes)")
    )
    be.add_argument(
        "--engine",
        "--moteur",
        dest="moteur",
        default="ollama",
        help=_t("moteur à mesurer : ollama (défaut), llamacpp ou openai"),
    )
    be.add_argument(
        "--export",
        "--exporter",
        dest="exporter",
        action="store_true",
        help=_t("affiche le résultat en JSON, à coller dans une proposition de note au catalogue"),
    )
    sa = commande("backup", help=_t("exporter tes données dans un .zip"))
    sa.add_argument(
        "fichier", nargs="?", metavar="file", help=_t("fichier de destination (défaut : lutin-sauvegarde-<date>.zip)")
    )
    re_ = commande("restore", help=_t("remettre une sauvegarde"))
    re_.add_argument("fichier", metavar="file")
    re_.add_argument("--yes", "--oui", dest="oui", action="store_true", help=_t("ne pas demander de confirmation"))
    re_.add_argument(
        "--force",
        "--forcer",
        dest="forcer",
        action="store_true",
        help=_t("restaurer même si Lutin tourne (déconseillé)"),
    )
    etats_hl, mv_hl = values({"oui": ("on", "yes", "true"), "non": ("off", "no", "false"), "etat": ("status",)})
    hl = commande("offline", help=_t("mode hors ligne strict (aucune connexion vers Internet)"))
    hl.add_argument("etat", nargs="?", type=etats_hl, metavar=mv_hl, default="etat")
    commande("doctor", help=_t("diagnostic"))
    ex = commande(
        "export", help=_t("écrire tes conversations en fichiers JSON de la version 0.x (retour arrière, lecture seule)")
    )
    ex.add_argument(
        "--conversations",
        action="store_true",
        help=_t("les conversations de la base (seul export possible pour l'instant)"),
    )
    ex.add_argument(
        "dossier", nargs="?", metavar="folder", help=_t("dossier de destination (défaut : lutin-conversations-<date>)")
    )
    actions_colibri, mv_colibri = values(
        {"etat": ("status",), "installer": ("install",), "demarrer": ("start",), "arreter": ("stop",)}
    )
    co = commande(
        "colibri", help=_t("Colibri (moteur expérimental) : installer avec somme vérifiée, démarrer, arrêter")
    )
    co.add_argument("action", nargs="?", type=actions_colibri, metavar=mv_colibri, default="etat")
    co.add_argument(
        "--model", "--modele", dest="modele", help=_t("dossier de modèle préparé par Colibri (pour « demarrer »)")
    )
    co.add_argument("--port", type=int, default=8000, help=_t("port local (8000 par défaut)"))
    co.add_argument("--version", dest="version_colibri", help=_t("version à installer (la dernière par défaut)"))
    actions_auto, mv_auto = values(
        {"etat": ("status",), "installer": ("install", "enable"), "retirer": ("remove", "disable")}
    )
    da = commande(
        "autostart",
        help=_t("démarrer Lutin à l'ouverture de ta session (Windows : clé « Run » de ta session, Linux : systemd)"),
    )
    da.add_argument("action", nargs="?", type=actions_auto, metavar=mv_auto, default="etat")
    rp = commande(
        "migrate", help=_t("reprendre les données d'un autre assistant (conversations, mémoire, skills, réglages)")
    )
    rp.add_argument(
        "source", help=_t("le dossier de l'ancien assistant (avec donnees/ et memoire/), ou une archive .zip")
    )
    rp.add_argument("--conversations", action="store_true", help=_t("reprendre les conversations"))
    rp.add_argument(
        "--memory",
        "--memoire",
        dest="memoire",
        action="store_true",
        help=_t("reprendre la mémoire (CONTEXTE.md, MEMOIRE.md)"),
    )
    rp.add_argument("--skills", action="store_true", help=_t("reprendre les skills (dans le dossier de travail actif)"))
    rp.add_argument(
        "--settings",
        "--reglages",
        dest="reglages",
        action="store_true",
        help=_t("reprendre les réglages (jamais le modèle ni les accords automatiques)"),
    )
    rp.add_argument("--all", "--tout", dest="tout", action="store_true", help=_t("tout reprendre"))
    rp.add_argument(
        "--skills-dir",
        "--dossier-skills",
        dest="dossier_skills",
        help=_t("où sont les skills de l'ancien assistant (défaut : skills/ à côté)"),
    )
    rp.add_argument(
        "--overwrite",
        "--ecraser",
        dest="ecraser",
        action="store_true",
        help=_t("remplacer ce qui existe déjà (sinon rien n'est écrasé)"),
    )
    rp.add_argument(
        "--target",
        "--cible",
        dest="cible",
        help=_t(
            "identifiant du dossier de travail où poser les skills (défaut : le dossier actif ; voir lutin workspaces)"
        ),
    )
    im = commande(
        "import-project", help=_t("reprendre un projet Claude (CLAUDE.md, .claude/) comme dossier de travail")
    )
    im.add_argument(
        "chemin", metavar="path", help=_t("le dossier du projet (celui qui contient CLAUDE.md ou .claude/)")
    )
    groupe = im.add_mutually_exclusive_group()
    groupe.add_argument(
        "--here", "--ici", dest="ici", action="store_true", help=_t("travailler dans le dossier lui-même")
    )
    groupe.add_argument(
        "--copy",
        "--copie",
        dest="copie",
        action="store_true",
        help=_t("travailler dans une copie ; l'original n'est jamais touché"),
    )
    im.add_argument("--to", "--vers", dest="vers", help=_t("dossier de la copie (défaut : ~/Lutin/<nom du projet>)"))
    im.add_argument("--name", "--nom", dest="nom", default="", help=_t("nom affiché"))
    lg = commande("language", help=_t("langue de l'application (fr, en ou auto)"))
    lg.add_argument("valeur", nargs="?", metavar="value", help="fr | en | auto")
    em = commande(
        "engine-trial",
        help=_t("essai réel d'un moteur (installation, démarrage, conversation, appel d'outil) avec un rapport"),
    )
    em.add_argument(
        "moteur", nargs="?", default="llamacpp", choices=("llamacpp",), metavar="engine", help=_t("le moteur à essayer")
    )
    em.add_argument("--model", "--modele", dest="modele", help=_t("modèle à télécharger : auteur/dépôt/fichier.gguf"))
    em.add_argument("--local-model", "--modele-local", dest="modele_local", help=_t("nom d'un modèle déjà téléchargé"))
    em.add_argument(
        "--test-model",
        "--modele-test",
        dest="modele_test",
        action="store_true",
        help=_t("un modèle minuscule (1 Mo) : prouve que le serveur démarre et répond, rien de plus"),
    )
    em.add_argument(
        "--yes", "--oui", dest="oui", action="store_true", help=_t("répond « oui » aux demandes de téléchargement")
    )
    em.add_argument(
        "--no-tools", "--sans-outils", dest="sans_outils", action="store_true", help=_t("n'essaie pas l'appel d'outil")
    )
    em.add_argument("--ctx", type=int, default=8192, help=_t("taille de la fenêtre de contexte"))
    em.add_argument(
        "--variant",
        "--variante",
        dest="variante",
        choices=("auto", "cuda", "vulkan", "cpu"),
        help=_t("version du programme à installer (auto : d'après la carte graphique)"),
    )
    em.add_argument(
        "--folder",
        "--dossier",
        dest="dossier",
        help=_t(
            "dossier d'installation et de modèles (par défaut : à côté de celui d'Ollama s'il a été déplacé, sinon le dossier de Lutin)"
        ),
    )
    actions_mcp, mv_mcp = values(
        {
            "lister": ("list",),
            "ajouter": ("add",),
            "retirer": ("remove",),
            "actualiser": ("refresh",),
            "autoriser": ("allow",),
            "interdire": ("deny",),
            "ecriture": ("write",),
        }
    )
    mc = commande("mcp", help=_t("connecteurs MCP (serveurs d'outils)"))
    mc.add_argument("action", nargs="?", type=actions_mcp, metavar=mv_mcp, default="lister")
    mc.add_argument("nom", nargs="?", metavar="name", help=_t("nom du connecteur"))
    mc.add_argument(
        "cible",
        nargs="?",
        metavar="target",
        help=_t("commande à lancer ou adresse http (ajouter) ; nom de l'outil (autoriser, interdire)"),
    )
    mc.add_argument(
        "--env", action="append", default=[], help=_t("variable d'environnement CLE=VALEUR (ajouter), répétable")
    )
    zo = commande(
        "zone",
        help=_t(
            "Lutin dans la zone de notification de Windows, sans fenêtre de console (code PIN, redémarrer, quitter)"
        ),
    )
    zo.add_argument(
        "--no-browser", action="store_true", help=_t("n'ouvre pas l'interface au lancement (démarrage automatique)")
    )
    return p
