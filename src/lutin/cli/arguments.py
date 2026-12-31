"""The argument parser of the `lutin` command: the general help, the English names and their French aliases."""

import argparse

from .. import __version__, i18n
from ..i18n import t as _t

HELP_GENERAL = "Lutin : un assistant IA local qui choisit les modèles adaptés à ta machine."

# What each command does, for the general help. Aligned when shown (`general_help`): the columns were spaced by hand for the
# old French names and drifted when the commands took their English names.
HELP_COMMANDS = (
    ("lutin", "ouvre Lutin : la console ici, la page dans le navigateur (la première fois : installation guidée)"),
    ("lutin serve", "le serveur seul, sans console (service, script, autre machine)"),
    ("lutin setup", "installation guidée (sans effet si Lutin est déjà installé ; --reconfigure pour changer)"),
    ("lutin update", "met à jour Lutin et cherche des mises à jour de modèles"),
    ("lutin chat", "la console seule, sans ouvrir le navigateur"),
    ('lutin run "tâche"', "une tâche sans personne pour répondre (--json : événements NDJSON, code de sortie)"),
    ("lutin models", "modèles conseillés pour ta machine, installés, mises à jour"),
    ("lutin pin", "code PIN pour connecter un appareil (niveau « réseau »)"),
    ("lutin devices", "appareils connectés / révoquer, donner ou retirer l'écriture"),
    ("lutin security", "niveau d'accès actuel"),
    ("lutin offline", "mode hors ligne strict (aucune connexion vers Internet)"),
    ("lutin workspaces", "dossiers de travail (lister, ajouter, retirer, actif)"),
    ("lutin import-project", "reprendre un projet Claude (CLAUDE.md, .claude/) : travailler dedans ou en copie"),
    ("lutin migrate", "reprendre les données d'un autre assistant (conversations, mémoire, skills, réglages)"),
    ("lutin log", "ce que Lutin a modifié ou lancé, avec quel accord"),
    ("lutin bench", "mesurer un modèle sur cette machine (vitesse, outils, code, français)"),
    ("lutin bench-engines", "comparer les moteurs (Ollama, llama.cpp) sur le même modèle"),
    ("lutin backup", "exporter tes données dans un .zip ; lutin restore pour les remettre"),
    ("lutin export --conversations", "tes conversations en fichiers de la version 0.x (retour arrière)"),
    ("lutin doctor", "diagnostic (à joindre à un rapport de problème)"),
    ("lutin metrics", "comptes et durées calculés sur ce poste à partir des événements enregistrés"),
    ("lutin replay", "rejouer, en lecture seule, ce qu'une conversation a montré, tour par tour"),
    ("lutin colibri", "Colibri (expérimental) : installer (somme vérifiée), démarrer, arrêter"),
)
HELP_COLUMN = 20  # a longer command has its text on the next line, under the others


def general_help():
    """The general help: what Lutin is, then one aligned line per command, in the language of the interface."""
    lines = [_t(HELP_GENERAL), ""]
    for command, text in HELP_COMMANDS:
        command = _t(command) if '"' in command else command  # only the argument of `run` is a word to translate
        if len(command) <= HELP_COLUMN:
            lines.append(f"  {command.ljust(HELP_COLUMN)} {_t(text)}")
        else:
            lines += ["  " + command, "  " + " " * HELP_COLUMN + " " + _t(text)]
    return "\n".join(lines) + "\n"


def values(table):
    """Build a choice that accepts the English name (official, shown in the help) and the French one (the old name).

    `table`: {internal value (French): (English name, other names...)}. Returns (conversion function for `type=`,
    help text for `metavar=`); the program keeps working with the internal values.
    """
    known = {}
    for internal, names in table.items():
        for name in (internal, *names):
            known[name.lower()] = internal
    official = [names[0] for names in table.values()]

    def convert(text):
        internal = known.get(str(text).strip().lower())
        if internal is None:
            raise argparse.ArgumentTypeError(
                _t("valeur inconnue « {} » (choix : {})").format(text, ", ".join(official))
            )
        return internal

    return convert, "{" + ",".join(official) + "}"


# Each command has an official ENGLISH name and keeps its old French name as an alias: nothing written in an earlier
# script or document breaks.
COMMAND_ALIASES = {
    "models": "modeles",
    "devices": "appareils",
    "security": "securite",
    "workspaces": "travaux",
    "batch": "lot",
    "batch-status": "etat-lot",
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
    """Build the argument parser of the `lutin` command with all its sub-commands."""
    p = argparse.ArgumentParser(
        prog="lutin",
        description=general_help(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_t("« lutin <commande> --help » détaille chaque commande."),
    )
    p.add_argument("--version", action="version", version="Lutin " + __version__)
    sp = p.add_subparsers(dest="commande", metavar="<command>")

    def command(name, **kw):
        old_name = COMMAND_ALIASES.get(name)
        return sp.add_parser(name, aliases=[old_name] if old_name else [], **kw)

    levels, mv_levels = values({"local": ("local",), "reseau": ("network", "lan"), "proxy": ("proxy",)})
    s = command("setup", help=_t("installation guidée"))
    s.add_argument(
        "--yes",
        "--oui",
        dest="oui",
        action="store_true",
        help=_t("ne rien demander : valeurs conseillées ou options données"),
    )
    s.add_argument("--level", "--niveau", dest="niveau", type=levels, metavar=mv_levels)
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
        choices=(*i18n.LANGUAGES, "auto"),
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
    sv = command("serve", help=_t("démarrer le serveur"))
    sv.add_argument("--no-browser", "--sans-navigateur", dest="sans_navigateur", action="store_true")
    sv.add_argument(
        "--migrate",
        "--migrer",
        dest="migrer",
        action="store_true",
        help=_t("mettre à jour les données pour cette version (une sauvegarde d'abord)"),
    )
    sv.add_argument(
        "--no-supervisor",
        "--sans-superviseur",
        dest="sans_superviseur",
        action="store_true",
        help=_t("ne pas relancer automatiquement le serveur s'il s'arrête sur une erreur"),
    )
    u = command("update", help=_t("mettre à jour Lutin et les modèles"))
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
    ru = command("run", help=_t("une tâche sans personne pour répondre ; ce qui demande un accord est refusé et dit"))
    ru.add_argument("task", nargs="+", help=_t("la tâche, en une phrase"))
    ru.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        help=_t("événements NDJSON sur la sortie, puis une ligne « result »"),
    )
    ru.add_argument("--mode", choices=("general", "technical", "scenario", "research", "chat"))
    ru.add_argument(
        "--auto-writes", dest="auto_writes", action="store_true", help=_t("écrire les fichiers sans demander")
    )
    ru.add_argument(
        "--auto-commands", dest="auto_commands", action="store_true", help=_t("lancer les commandes sans demander")
    )
    c = command("chat", help=_t("la console seule, sans ouvrir le navigateur"))
    c.add_argument("message", nargs="*", help=_t("un message à envoyer tout de suite (sinon, mode interactif)"))
    model_actions, mv_models = values(
        {
            "recommander": ("recommend", "suggest"),
            "lister": ("list",),
            "installer": ("install",),
            "supprimer": ("delete", "remove"),
            "maj": ("update",),
        }
    )
    m = command("models", help=_t("modèles"))
    m.add_argument("action", nargs="?", type=model_actions, metavar=mv_models, default="recommander")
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
    pn = command("pin", help=_t("nouveau code PIN"))
    pn.add_argument(
        "--write",
        "--ecriture",
        dest="ecriture",
        action="store_true",
        help=_t("l'appareil pourra écrire (envoyer, accepter, régler) ; sans cela il ne fait que lire"),
    )
    device_actions, mv_devices = values(
        {"lister": ("list",), "revoquer": ("revoke",), "ecriture": ("write",), "lecture": ("read",)}
    )
    a = command("devices", help=_t("appareils connectés"))
    a.add_argument("action", nargs="?", type=device_actions, metavar=mv_devices, default="lister")
    a.add_argument("id", nargs="?")
    se = command("security", help=_t("niveau d'accès et administration à distance"))
    se.add_argument(
        "--remote-admin",
        "--admin-distance",
        dest="admin_distance",
        choices=("on", "off"),
        help=_t("ouvre (on) ou ferme (off) la configuration depuis la page aux appareils déjà connectés"),
    )
    workspace_actions, mv_workspaces = values(
        {"lister": ("list",), "ajouter": ("add",), "retirer": ("remove",), "actif": ("active",)}
    )
    tr = command("workspaces", help=_t("dossiers de travail"))
    tr.add_argument("action", nargs="?", type=workspace_actions, metavar=mv_workspaces, default="lister")
    tr.add_argument("valeur", nargs="?", metavar="value", help=_t("chemin (ajouter) ou identifiant (retirer, actif)"))
    tr.add_argument("--name", "--nom", dest="nom", default="", help=_t("nom affiché (ajouter)"))
    bt = command("batch", help=_t("appliquer une consigne à une liste de fichiers (lot pour les scripts)"))
    bt.add_argument("consigne", metavar="instruction", help=_t("la consigne appliquée à chaque fichier"))
    bt.add_argument(
        "--files", "--fichiers", dest="fichiers", metavar="FILE", nargs="+", help=_t("les fichiers à traiter")
    )
    bt.add_argument(
        "--folder", "--dossier", dest="dossier", metavar="FOLDER", help=_t("ou un dossier de travail à parcourir")
    )
    bt.add_argument(
        "--patterns",
        "--motifs",
        dest="motifs",
        metavar="PATTERNS",
        default="",
        help=_t("types de fichiers du dossier (*.jpg)"),
    )
    bt.add_argument(
        "--output", "--sortie", dest="sortie", metavar="FOLDER", required=True, help=_t("dossier des résultats")
    )
    bt.add_argument("--parallel", dest="paralleles", metavar="N", type=int, help=_t("appels en même temps (1 à 4)"))
    bt.add_argument(
        "--per-minute", "--par-minute", dest="par_minute", metavar="N", type=int, help=_t("appels par minute au plus")
    )
    bt.add_argument("--json", action="store_true", help=_t("réponses en JSON"))
    bt.add_argument(
        "--model", "--modele", dest="modele", metavar="MODEL", default="", help=_t("modèle (celui des réglages sinon)")
    )
    bt.add_argument("--name", "--nom", dest="nom", metavar="NAME", default="", help=_t("nom affiché"))
    bt.add_argument("--wait", "--attendre", dest="attendre", action="store_true", help=_t("suivre jusqu'à la fin"))
    bs = command("batch-status", help=_t("où en est un lot"))
    bs.add_argument("etat", metavar="id")
    jo = command("log", help=_t("journal des actions"))
    jo.add_argument("-n", type=int, default=30, help=_t("nombre d'actions affichées (30)"))
    bench_modes, mv_bench_modes = values({"rapide": ("fast", "quick"), "approfondi": ("deep", "thorough")})
    bm = command("bench-engines", help=_t("compare les moteurs (Ollama, llama.cpp) sur le même modèle"))
    bm.add_argument(
        "modele",
        nargs="?",
        metavar="model",
        help=_t("modèle à mesurer (défaut : le modèle principal) ; il doit exister sur chaque moteur comparé"),
    )
    bm.add_argument(
        "--mode",
        type=bench_modes,
        metavar=mv_bench_modes,
        default="rapide",
        help=_t("rapide (environ 1 minute) ou approfondi (environ 5 minutes)"),
    )
    bm.add_argument(
        "--output", "--sortie", dest="sortie", help=_t("écrit le résultat en JSON dans ce fichier, à partager")
    )
    be = command("bench", help=_t("banc d'essai d'un modèle"))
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
    be.add_argument(
        "--capabilities",
        "--capacites",
        dest="capacites",
        action="store_true",
        help=_t(
            "mesure les capacités (outils, schéma, plan, code, recherche, français, consignes, boucles), pas seulement la vitesse"
        ),
    )
    be.add_argument(
        "--only",
        "--seulement",
        dest="seulement",
        default="",
        help=_t("avec --capabilities : les capacités à mesurer, séparées par des virgules"),
    )
    be.add_argument(
        "--speed",
        "--vitesse",
        dest="vitesse",
        action="store_true",
        help=_t("avec --capabilities : mesure aussi la vitesse"),
    )
    sa = command("backup", help=_t("exporter tes données dans un .zip"))
    sa.add_argument(
        "fichier", nargs="?", metavar="file", help=_t("fichier de destination (défaut : lutin-sauvegarde-<date>.zip)")
    )
    sx = command("secrets", help=_t("coffre chiffré des secrets : état, migration, retour arrière"))
    sx.add_argument("action", nargs="?", choices=("status", "migrate", "password", "undo", "restore"), default="status")
    sx.add_argument("fichier", nargs="?", metavar="file", help=_t("sauvegarde à remettre (restore)"))
    sx.add_argument("--yes", "--oui", dest="oui", action="store_true", help=_t("ne pas demander confirmation"))
    re_ = command("restore", help=_t("remettre une sauvegarde"))
    re_.add_argument("fichier", metavar="file")
    re_.add_argument("--yes", "--oui", dest="oui", action="store_true", help=_t("ne pas demander de confirmation"))
    re_.add_argument(
        "--force",
        "--forcer",
        dest="forcer",
        action="store_true",
        help=_t("restaurer même si Lutin tourne (déconseillé)"),
    )
    offline_states, mv_offline = values(
        {"oui": ("on", "yes", "true"), "non": ("off", "no", "false"), "etat": ("status",)}
    )
    hl = command("offline", help=_t("mode hors ligne strict (aucune connexion vers Internet)"))
    hl.add_argument("etat", nargs="?", type=offline_states, metavar=mv_offline, default="etat")
    command("doctor", help=_t("diagnostic"))
    mt = command(
        "metrics", help=_t("comptes et durées calculés à partir des événements enregistrés (rien n'est envoyé)")
    )
    mt.add_argument("--conversation", default=None, help=_t("une seule conversation (identifiant)"))
    mt.add_argument("--since", default="", help=_t("les tours commencés à partir de cette date (ISO)"))
    mt.add_argument("--json", action="store_true", help=_t("réponse en JSON"))
    rp = command(
        "replay", help=_t("rejoue, en lecture seule, ce qu'une conversation a montré (événements enregistrés)")
    )
    rp.add_argument("conversation", help=_t("identifiant de la conversation"))
    rp.add_argument("--turn", type=int, default=None, help=_t("un seul tour (son numéro, à partir de 1)"))
    rp.add_argument("--json", action="store_true", help=_t("réponse en JSON"))
    ex = command(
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
    colibri_actions, mv_colibri_actions = values(
        {"etat": ("status",), "installer": ("install",), "demarrer": ("start",), "arreter": ("stop",)}
    )
    co = command("colibri", help=_t("Colibri (moteur expérimental) : installer avec somme vérifiée, démarrer, arrêter"))
    co.add_argument("action", nargs="?", type=colibri_actions, metavar=mv_colibri_actions, default="etat")
    co.add_argument(
        "--model", "--modele", dest="modele", help=_t("dossier de modèle préparé par Colibri (pour « demarrer »)")
    )
    co.add_argument("--port", type=int, default=8000, help=_t("port local (8000 par défaut)"))
    co.add_argument("--version", dest="version_colibri", help=_t("version à installer (la dernière par défaut)"))
    autostart_actions, mv_autostart = values(
        {"etat": ("status",), "installer": ("install", "enable"), "retirer": ("remove", "disable")}
    )
    da = command(
        "autostart",
        help=_t("démarrer Lutin à l'ouverture de ta session (Windows : clé « Run » de ta session, Linux : systemd)"),
    )
    da.add_argument("action", nargs="?", type=autostart_actions, metavar=mv_autostart, default="etat")
    rp = command(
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
    im = command("import-project", help=_t("reprendre un projet Claude (CLAUDE.md, .claude/) comme dossier de travail"))
    im.add_argument(
        "chemin", metavar="path", help=_t("le dossier du projet (celui qui contient CLAUDE.md ou .claude/)")
    )
    group = im.add_mutually_exclusive_group()
    group.add_argument(
        "--here", "--ici", dest="ici", action="store_true", help=_t("travailler dans le dossier lui-même")
    )
    group.add_argument(
        "--copy",
        "--copie",
        dest="copie",
        action="store_true",
        help=_t("travailler dans une copie ; l'original n'est jamais touché"),
    )
    im.add_argument("--to", "--vers", dest="vers", help=_t("dossier de la copie (défaut : ~/Lutin/<nom du projet>)"))
    im.add_argument("--name", "--nom", dest="nom", default="", help=_t("nom affiché"))
    lg = command("language", help=_t("langue de l'application (fr, en ou auto)"))
    lg.add_argument("valeur", nargs="?", metavar="value", help="fr | en | auto")
    em = command(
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
    mcp_actions, mv_mcp_actions = values(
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
    mc = command("mcp", help=_t("connecteurs MCP (serveurs d'outils)"))
    mc.add_argument("action", nargs="?", type=mcp_actions, metavar=mv_mcp_actions, default="lister")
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
    mc.add_argument("--header", action="append", default=[], help=_t("en-tête HTTP NOM=VALEUR (ajouter), répétable"))
    zo = command(
        "zone",
        help=_t(
            "Lutin dans la zone de notification de Windows, sans fenêtre de console (code PIN, redémarrer, quitter)"
        ),
    )
    zo.add_argument(
        "--no-browser", action="store_true", help=_t("n'ouvre pas l'interface au lancement (démarrage automatique)")
    )
    return p
