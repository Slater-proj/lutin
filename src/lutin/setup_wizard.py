"""The first-time setup wizard (`lutin setup`): machine, security, locations, models, Ollama, downloads.

The same steps serve the interactive and the automatic mode (`--yes`: every question takes its advised value or the
value of the options), which makes it testable without a keyboard. Nothing is installed or downloaded without the user
having seen the size and confirmed it (except with `--yes`).
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import bench, model_catalog, config, offline, i18n, hardware, ollama_client, security, model_selection
from .i18n import t as _t

GB = 1024**3
# The one entry point for system commands. Tests replace it: patching subprocess.run itself would disturb the
# other threads.
_launch = subprocess.run


class Es:
    """The inputs and outputs of the wizard. `oui` (yes): ask nothing, take the advised values."""

    def __init__(self, entree=input, sortie=print, oui=False):
        self.entree, self.sortie, self.oui = entree, sortie, oui

    def dire(self, text=""):
        """Writes one line."""
        self.sortie(text)

    def demander(self, question, defaut=""):
        """Asks a question.

        Returns the answer, or `defaut` when the answer is empty, the input ends, or `oui` is set.
        """
        if self.oui:
            return defaut
        try:
            reponse = self.entree("{}{} ".format(question, f" [{defaut}]" if defaut else "")).strip()
        except EOFError:
            return defaut
        return reponse or defaut

    def confirmer(self, question, defaut=True):
        """Asks a yes/no question. The default is taken when the answer is empty."""
        if self.oui:
            return defaut
        r = self.demander(question + (" [O/n]" if defaut else " [o/N]"), "").lower()
        return defaut if not r else r in ("o", "oui", "y", "yes")


# The three security levels, with the text shown for each.
LEVELS_TEXT = {
    security.LOCAL: ("1", "Cette machine seulement", "Personne d'autre ne peut y accéder. Recommandé."),
    security.RESEAU: (
        "2",
        "Mon réseau local",
        "Téléphone, tablette, autre PC de la maison, avec un code PIN à chaque nouvel appareil.",
    ),
    security.PROXY: (
        "3",
        "Depuis Internet, derrière un proxy",
        "Lutin n'est pas exposé directement : un proxy (Authelia, Authentik…) s'occupe de l'identité.",
    ),
}
WARNING_NETWORK = (
    "Attention : toute personne qui connaît le code PIN et se trouve sur ton réseau pourra demander à Lutin de lire les fichiers du dossier de travail. "
    "Les accords automatiques se règlent conversation par conversation (désactivés par défaut) : ne les active pas pour une conversation ouverte depuis un appareil que tu ne maîtrises pas."
)
WARNING_PROXY = (
    "Attention : exposer un assistant capable de lire des fichiers et de lancer des commandes à Internet est risqué. Ne le fais que derrière une "
    "authentification forte (idéalement avec second facteur) et un HTTPS valide. Les accords automatiques se règlent conversation par conversation (désactivés par défaut) : active-les avec prudence."
)


def has_a_screen(env=None, system=sys.platform):
    """Can a browser open here? Not through SSH, nor on a Linux without a desktop."""
    env = os.environ if env is None else env
    if env.get("SSH_CONNECTION") or env.get("SSH_TTY"):
        return False
    return system in ("win32", "darwin") or bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))


def in_the_browser(es, options, screen):
    """The one question of a first start with a screen: go on in the browser, where one button prepares everything, or answer
    here. Not asked when the command line already answers (an option, --yes) or when nobody is there to answer."""
    if es.oui or not screen or any(value not in (None, False) for value in options.values()):
        return False
    es.dire(_t("Lutin se prépare dans ton navigateur, en un bouton."))
    es.dire("  1. " + _t("L'ouvrir maintenant (conseillé)"))
    es.dire("  2. " + _t("Tout régler ici, dans le terminal"))
    return es.demander(_t("Ton choix"), "1") != "2"


def keep_defaults(cfg, folders, profil=None):
    """What the browser needs to go on: this machine only, the usual folders, nothing downloaded. The rest is chosen there.
    A port, an access or a folder already written in the configuration is kept."""
    quiet = Es(oui=True, sortie=lambda _text="": None)
    access, places = cfg.get("securite") or {}, cfg.get("emplacements") or {}
    options = {
        "sans_modeles": True,
        "sans_ollama": True,
        "niveau": access.get("niveau"),
        "port": access.get("port"),
        "ecoute": access.get("ecoute"),
        "url": access.get("url_publique"),
        "proxy_ips": access.get("proxy_ips"),
        "travail": places.get("travail"),
        "dossier_modeles": places.get("modeles") or None,
    }
    return run(cfg, folders, quiet, options, profil)


def choose_language(es, options, cfg):
    """The first question of the installation: the language (French or English).

    It is asked only when nothing has set it yet (option, LUTIN_LANGUE variable, existing setting), and never with
    --yes.
    """
    wanted = options.get("langue")
    if not wanted:
        if (
            es.oui
            or cfg.get("langue") in i18n.LANGUAGES
            or os.environ.get("LUTIN_LANGUE", "").strip().lower() in i18n.LANGUAGES
        ):
            return
        es.dire("\nLangue / Language :\n  1. Français\n  2. English")
        r = es.demander("1 / 2", "2" if i18n.system_language() == "en" else "1").lower()
        wanted = "en" if r in ("2", "en", "english", "anglais") else "fr"
    cfg["langue"] = None if wanted == "auto" else wanted
    i18n.force(cfg["langue"])


def choose_security(es, options):
    """Asks who may use Lutin, and returns the security settings. Raises ValueError when they are not valid."""
    if options.get("niveau"):
        level = options["niveau"]
    else:
        es.dire(_t("\nQui doit pouvoir utiliser Lutin ?"))
        for number, title, detail in LEVELS_TEXT.values():
            es.dire(f"  {number}. {_t(title)} : {_t(detail)}")
        r = es.demander(_t("Ton choix"), "1")
        level = next((key for key, (number, _, _) in LEVELS_TEXT.items() if number == r or key == r), security.LOCAL)
    settings = security.Security(
        niveau=level, port=int(options.get("port") or 8777), ecoute=str(options.get("ecoute") or "")
    )
    if level == security.RESEAU:
        es.dire("\n" + _t(WARNING_NETWORK))
    if level == security.PROXY:
        es.dire("\n" + _t(WARNING_PROXY))
        settings.url_publique = options.get("url") or es.demander(_t("Adresse publique (https://…)"), "")
        proxies = options.get("proxy_ips") or [
            x
            for x in es.demander(_t("Adresse du proxy de confiance (celle qu'il a vue de Lutin, ex. 192.168.1.10)"), "")
            .replace(",", " ")
            .split()
            if x
        ]
        settings.proxy_ips = list(proxies)
        if not es.oui and not es.confirmer(_t("J'ai compris les risques et je veux continuer"), False):
            es.dire(_t("Retour au niveau « cette machine seulement »."))
            return security.Security(port=settings.port)
    problems = settings.valider()
    if problems:
        raise ValueError(_t("Sécurité : ") + " ; ".join(problems))
    return settings


def choose_locations(es, options, profil, besoin_go):
    """The working folder and the models folder. The models folder is asked only when several disks exist."""
    places = {"modeles": "", "travail": ""}
    home = Path.home()
    work = options.get("travail") or es.demander(
        _t("\nDossier de travail (le seul endroit où Lutin pourra lire et modifier des fichiers)"),
        str(home / "Lutin"),
    )
    places["travail"] = str(Path(work).expanduser())
    if options.get("dossier_modeles") is not None:
        places["modeles"] = options["dossier_modeles"]
    elif len(profil.disques) > 1 and not es.oui:
        es.dire(_t("\nOù ranger les modèles ? (compte {:g} Go pour ceux proposés)").format(besoin_go))
        for i, d in enumerate(profil.disques, 1):
            es.dire(_t("  {}. {}  ({:g} Go libres sur {:g})").format(i, d.racine, d.libre_go, d.total_go))
        r = es.demander(_t("Numéro du disque, ou Entrée pour l'emplacement habituel d'Ollama"), "")
        if r.isdigit() and 1 <= int(r) <= len(profil.disques):
            places["modeles"] = str(Path(profil.disques[int(r) - 1].racine) / "Lutin" / "modeles")
    return places


def show_choices(es, choix, coches, profil):
    """Shows the models chosen for this machine, and returns the roles in the order they are numbered."""
    es.dire(_t("\nModèles adaptés à ta machine ({}) :").format(profil.resume()))
    es.dire(_t("(un modèle peut servir à plusieurs rôles ; la taille est celle du téléchargement)\n"))
    order = [r for r in model_catalog.ROLES if choix.get(r)]
    for i, role in enumerate(order, 1):
        choice = choix[role]
        title, _ = (_t(x) for x in model_catalog.LABELS[role])
        place = {
            "gpu": "",
            "partiel": _t("  · plus lent : déborde en mémoire vive"),
            "cpu": "  · sans carte graphique : lent",
        }[choice.tient]
        es.dire("  {}. {}{}".format(i, title, _t("   ← conseillé") if role in coches else ""))
        es.dire("     {}  ({:g} Go){}".format(choice.modele["nom"], choice.modele["go"], place))
        es.dire("     {}".format(choice.modele["phrase"]))
    return order


def choose_roles(es, options, choix, profil):
    """The roles to install: the advised ones with --yes, else the numbers the person types (0 = none)."""
    ticked = model_selection.default_choice(choix)
    if options.get("sans_modeles"):
        return []
    if options.get("roles") is not None:
        return [r for r in options["roles"] if choix.get(r)]
    order = show_choices(es, choix, ticked, profil)
    if es.oui:
        return ticked
    default = " ".join(str(order.index(r) + 1) for r in ticked)
    r = es.demander(_t("\nLesquels installer ? (numéros séparés par des espaces, 0 = aucun)"), default)
    if r.strip() == "0":
        return []
    return [order[int(x) - 1] for x in r.replace(",", " ").split() if x.isdigit() and 1 <= int(x) <= len(order)]


def bar(es):
    """The progress of a download: one line every 10 % (readable in a terminal as in a log)."""
    seen = {"palier": -1, "texte": ""}

    def progression(text, done, total):
        pct = int(100 * done / total) if total else -1
        step = pct // 10 if pct >= 0 else -1
        if step != seen["palier"] or text != seen["texte"]:
            seen["palier"], seen["texte"] = step, text
            es.dire("   {}{}".format(text[:40], f"  {pct} %" if pct >= 0 else ""))

    return progression


def install_ollama_if_needed(es, profil, cfg, options, cache):
    """Installs Ollama when it is missing (after asking). Returns True when Ollama can be used."""
    if options.get("sans_ollama"):
        return True
    client = ollama_client.Ollama()
    system = profil.systeme
    if client.is_active() or ollama_client.find_executable(system):
        return True
    es.dire(_t("\nOllama (le moteur qui fait tourner les modèles) n'est pas installé."))
    if not es.confirmer("L'installer maintenant ?", True):
        es.dire(_t("D'accord : installe-le depuis https://ollama.com/download puis relance « lutin setup »."))
        return False
    try:
        if system == "windows":
            ollama_client.install_windows(cache, lambda t, f, tot: None)
        elif system == "linux":
            es.dire(
                _t("Commande exécutée (le script officiel d'Ollama, il peut demander ton mot de passe) :\n   ")
                + ollama_client.COMMAND_LINUX
            )
            try:
                succeeded = _launch(["sh", "-c", ollama_client.COMMAND_LINUX]).returncode == 0
            except OSError as e:
                raise ollama_client.OllamaError(
                    _t("impossible de lancer le script d'installation : {}").format(e)
                ) from e
            if not succeeded:
                raise ollama_client.OllamaError(_t("le script d'installation a échoué"))
        else:
            es.dire(_t("Télécharge Ollama sur https://ollama.com/download, installe-le, puis relance « lutin setup »."))
            return False
    except ollama_client.OllamaError as e:
        es.dire("✘ " + str(e))
        es.dire(_t("Tu peux l'installer à la main : https://ollama.com/download"))
        return False
    es.dire(_t("✔ Ollama installé."))
    return True


def set_variables_user(variables, systeme, launcher=hardware.launch):
    """Makes the variables permanent (Windows: user variables), so that Ollama finds its models at each start.

    `variables` is {name: value} (here OLLAMA_MODELS). Nothing is done on the other systems.
    """
    if systeme == "windows":
        for k, v in variables.items():
            launcher(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "[Environment]::SetEnvironmentVariable('{}', '{}', 'User')".format(k, str(v).replace("'", "''")),
                ],
                20,
            )


RECONFIGURATION_KEYS = ("niveau", "port", "url", "proxy_ips", "travail", "dossier_modeles", "roles")


def installed_already(cfg, folders, es, ollama=None):
    """Lutin is already in place: it looks, and changes nothing.

    The one exception, on request: download again a model that has disappeared.
    """
    es.dire(_t("Lutin est déjà installé : rien à faire."))
    security_cfg = cfg["securite"]
    es.dire(
        _t("  Accès : {}   Dossier de travail : {}").format(
            security_cfg["niveau"], cfg["emplacements"]["travail"] or _t("(par défaut)")
        )
    )
    client = ollama or ollama_client.Ollama()
    try:
        installed = set(client.installed())
    except ollama_client.OllamaError:
        es.dire(_t("  Ollama ne répond pas pour le moment (« lutin » le démarre au lancement)."))
        installed = None
    missing = []
    for role, ident in cfg["modeles"]["choisis"].items():
        ok = installed is None or ident in installed
        es.dire(
            "  {} {} : {}{}".format(
                "✔" if ok else "✘",
                _t(model_catalog.LABELS.get(role, (role,))[0]),
                ident,
                "" if ok else _t("  (n'est plus installé)"),
            )
        )
        if not ok:
            missing.append(ident)
    if missing and es.confirmer(_t("Retélécharger les modèles manquants ?"), False):
        for ident in missing:
            try:
                client.download(ident, bar(es))
                es.dire(_t("✔ {} installé.").format(ident))
            except (ollama_client.OllamaError, offline.OfflineError) as e:
                es.dire("✘ " + str(e))
    es.dire(_t("Mises à jour : lutin update      Tout reconfigurer : lutin setup --reconfigure"))
    return cfg


def run(cfg, folders, es, options=None, profil=None, ollama=None):
    """The full set of steps. Returns the final configuration (already saved).

    If Lutin is already installed, it does nothing (unless `reconfigurer`, or an option asks for a change). What is
    already downloaded is never downloaded again.
    """
    options = options or {}
    if cfg.get("installe") and not (
        options.get("reconfigurer") or any(options.get(k) not in (None, False) for k in RECONFIGURATION_KEYS)
    ):
        return installed_already(cfg, folders, es, ollama)
    choose_language(es, options, cfg)
    profil = profil or hardware.detect()
    es.dire(_t("Lutin {} : installation guidée.").format(__import__("lutin").__version__))
    es.dire(_t("\nTa machine : ") + profil.resume())
    if profil.sans_gpu():
        es.dire(
            _t(
                "(Pas de carte graphique utilisable détectée : les modèles tourneront sur le processeur, plus lentement. Les petits modèles restent agréables.)"
            )
        )
    catalogue = model_catalog.load(Path(folders["cache"]) / "catalogue.json")
    choix = model_selection.choose(profil, catalogue)

    cfg["securite"] = vars(choose_security(es, options)).copy()
    cfg["securite"]["proxy_ips"] = list(cfg["securite"]["proxy_ips"])
    need_gb = sum(
        c.modele["go"] for c in {choix[r].id: choix[r] for r in model_selection.default_choice(choix)}.values()
    )
    # update: the other working folders already added are kept.
    cfg["emplacements"].update(choose_locations(es, options, profil, need_gb))
    roles = choose_roles(es, options, choix, profil)
    client = ollama or ollama_client.Ollama()
    try:
        already = set(client.installed())
    except ollama_client.OllamaError:
        already = set()
    to_fetch, total = model_selection.to_download(choix, roles, already)
    for r in roles:
        if choix[r] and choix[r].id in already:
            # Already installed: kept, and not downloaded again.
            cfg["modeles"]["choisis"][r] = choix[r].id

    config.prepare(folders)
    Path(cfg["emplacements"]["travail"]).mkdir(parents=True, exist_ok=True)
    target = Path(cfg["emplacements"]["modeles"] or Path.home())
    try:
        free_gb = shutil.disk_usage(target if target.exists() else Path(target.anchor or ".")).free / GB
    except OSError:
        free_gb = 0
    if total:
        es.dire(
            _t("\nÀ télécharger : {:g} Go ({}). Espace libre : {:g} Go.").format(
                total, ", ".join(c.id for c in to_fetch), round(free_gb, 1)
            )
        )
        if free_gb and total * 1.1 > free_gb:
            es.dire(
                _t(
                    "✘ Pas assez de place sur ce disque. Choisis un autre emplacement (lutin setup) ou moins de modèles."
                )
            )
            to_fetch = []
        elif not es.confirmer(_t("Lancer le téléchargement ?"), True):
            to_fetch = []

    if (
        (to_fetch or not options.get("sans_ollama"))
        and install_ollama_if_needed(es, profil, cfg, options, folders["cache"])
        and to_fetch
    ):
        variables = ollama_client.variables_server(profil, cfg["emplacements"]["modeles"])
        if cfg["emplacements"]["modeles"]:
            set_variables_user({"OLLAMA_MODELS": cfg["emplacements"]["modeles"]}, profil.systeme)
        if not client.is_active():
            exe = ollama_client.find_executable(profil.systeme)
            if exe:
                ollama_client.start_server(exe, variables, profil.systeme)
                for _ in range(40):
                    if client.is_active():
                        break
                    time.sleep(0.5)
        if not client.is_active():
            es.dire(_t("✘ Ollama ne répond pas : relance « lutin setup » dans une nouvelle fenêtre."))
        else:
            for c in to_fetch:
                es.dire(_t("\nTéléchargement de {} ({:g} Go)…").format(c.id, c.modele["go"]))
                try:
                    client.download(c.id, bar(es))
                except (ollama_client.OllamaError, offline.OfflineError) as e:
                    es.dire("✘ " + str(e))
                    continue
                for r in roles:
                    if choix[r] and choix[r].id == c.id:
                        cfg["modeles"]["choisis"][r] = c.id
                es.dire(_t("✔ {} installé.").format(c.id))

    main_model = cfg["modeles"]["choisis"].get("polyvalent") or next(iter(cfg["modeles"]["choisis"].values()), "")
    if (
        main_model
        and any(c.id == main_model for c in to_fetch)
        and es.confirmer(
            _t("Tester la vitesse de {} maintenant ? (une vingtaine de secondes)").format(main_model), False
        )
    ):
        try:
            measure = bench.run(
                ollama or ollama_client.Ollama(), main_model, rapide=True, resume_machine=profil.resume()
            )
            bench.save(Path(folders["cache"]) / "bench.json", measure)
            es.dire(f"  {main_model} : {bench.summary(measure)}")
        except (ollama_client.OllamaError, OSError) as e:
            es.dire(_t("  (test de vitesse impossible : {})").format(e))
    cfg["installe"] = True
    config.save(folders, cfg)
    es.dire(_t("\nTerminé. Pour démarrer :  lutin"))
    es.dire(_t("Dans le terminal :     lutin chat"))
    if cfg["securite"]["niveau"] == security.RESEAU:
        es.dire(
            _t(
                "Pour connecter un téléphone : lance « lutin », puis ouvre l'adresse affichée et entre le code PIN (« lutin pin » en donne un nouveau)."
            )
        )
    return cfg
