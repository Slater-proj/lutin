"""Partie vivante de l'addon ComfyUI : détecter ComfyUI, voir les modèles installés, et le piloter (générer une image, une vidéo, un son) à la demande du modèle de langage.

Lutin ne contient AUCUN workflow en dur : les « workflows » (le graphe de nœuds de ComfyUI, au format API) sont dans le flux de l'addon, donc modifiables : un workflow d'image est livré ; pour la vidéo ou le son,
on colle son propre workflow (ComfyUI : « Enregistrer (format API) »), avec des marques {prompt}, {largeur}, {hauteur}, {graine}, {pas}, {cfg}, {negatif}, {modele} là où Lutin doit mettre ses valeurs.

Règles de solidité :
- désactivé par défaut ; ComfyUI n'a pas besoin d'être ouvert : Lutin le lance quand tu demandes une image (après avoir rendu la mémoire au modèle de langage) et le referme ensuite s'il l'a lancé lui-même ;
- chaque génération demande ton accord (comme une modification de fichier), sauf accord automatique ; dans une tâche planifiée ou un message Telegram (lecture seule) elle est simulée, jamais faite ;
- la carte graphique est libérée du modèle de langage avant de générer (ils se la partagent) ;
- les appels ne visent que ComfyUI sur cette machine (adresse déclarée par le manifeste) ;
- l'attente d'un résultat s'arrête sur le bouton Arrêter et au bout d'un délai (réglable par type de workflow)."""

import atexit
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import addons
from . import core as _m
from . import net_guard as _net_guard
from .i18n import t as _t

IDENT = "comfyui"
EXTENSIONS = (".safetensors", ".ckpt", ".pt", ".pth", ".gguf", ".bin", ".sft")
FOLDERS_MODELS = (
    "checkpoints",
    "loras",
    "vae",
    "diffusion_models",
    "unet",
    "text_encoders",
    "clip",
    "controlnet",
    "upscale_models",
)
NODES = {
    "checkpoints": "objets_checkpoints",
    "loras": "objets_loras",
    "vae": "objets_vae",
    "diffusion_models": "objets_unet",
    "text_encoders": "objets_clip",
}
ALIAS = {"unet": "diffusion_models", "clip": "text_encoders"}  # anciens noms de dossiers : mêmes modèles
FAMILIES = (
    ("image_zimage", ("z_image", "zimage", "z-image")),
    ("image_qwen", ("qwen",)),
    ("image_flux", ("flux",)),
)  # le nom du fichier dit quelle famille de modèle (donc quels nœuds) il faut
RE_MARKER = re.compile(r"\{([a-z_][a-z_0-9]*)\}")
RE_WHOLE_MARKER = re.compile(r"^\{([a-z_][a-z_0-9]*)\}$")
TYPES = ("image", "video", "son")
DEFAULT_TIMEOUT = {"image": 600, "video": 3600, "son": 900}
HOSTS_DOWNLOAD = (
    "huggingface.co",
    "hf.co",
    "civitai.com",
)  # et leurs sous-domaines (les fichiers sont servis par des réseaux de diffusion de ces sites)
KINDS_DOWNLOAD = ("checkpoints", "loras", "vae", "diffusion_models", "text_encoders", "controlnet", "upscale_models")
MAX_SIZE_MODEL = 60 * 1024**3
DOWNLOAD = {"etat": "", "nom": "", "fait": 0, "total": 0, "erreur": "", "arret": threading.Event()}
LOCK_DOWNLOAD = threading.Lock()
TIMEOUT_STARTUP = 240  # secondes laissées à ComfyUI pour répondre après son lancement (le premier démarrage charge beaucoup de choses)
PROCESS = {"popen": None}  # le ComfyUI lancé par Lutin (celui de l'utilisateur n'est jamais fermé par Lutin)
CACHE = {"modeles": (0, None)}
DETECTION = {
    "dossier": ""
}  # le dernier dossier d'installation trouvé : le chercher dans les processus coûte (PowerShell), donc seulement à la demande


def start():
    pass  # rien à faire tourner en arrière-plan : ComfyUI est piloté à la demande


def stop():  # never called inside this module: the `stop` arguments below (an Event) do not hide it
    pass


# --------------------------------------------------------------------------- détection
def _absolute_argv(r):
    """Le chemin de main.py annoncé par ComfyUI lui-même (system_stats), s'il est absolu."""
    argv = ((r.get("donnees") or {}).get("system") or {}).get("argv") or []
    for a in argv:
        if str(a).lower().endswith("main.py") and os.path.isabs(str(a)):
            return str(a)
    return ""


def _from_process():
    """La ligne de commande des processus qui lancent ComfyUI (best effort : Windows via PowerShell, Linux/macOS via ps)."""
    try:
        if os.name == "nt":
            sortie = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'main\\.py' } | ForEach-Object { $_.CommandLine }",
                ],
                capture_output=True,
                text=True,
                timeout=20,
            ).stdout
        else:
            sortie = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for ligne in sortie.splitlines():
        m = re.search(r'((?:[A-Za-z]:)?[\\/][^"\n]*?main\.py)', ligne)
        if m and "comfy" in ligne.lower():
            return m.group(1).strip()
    return ""


def _usual():
    base = Path.home()
    for c in (
        base / "ComfyUI",
        base / "Documents" / "ComfyUI",
        base / "Desktop" / "ComfyUI",
        base / "Downloads" / "ComfyUI",
        Path("C:/ComfyUI"),
        Path("D:/ComfyUI"),
        Path("/opt/ComfyUI"),
    ):
        yield c


def valid_folder(c):
    c = Path(c)
    return c.is_dir() and (c / "main.py").is_file() and (c / "models").is_dir()


def find_folder(argv="", profond=True):
    """Le dossier d'installation de ComfyUI, ou ''. Ordre : ce qu'annonce ComfyUI, la ligne de commande du processus (seulement si profond : lent), les emplacements usuels."""
    for source in (argv, _from_process() if profond else ""):
        if source:
            c = Path(source).parent
            if valid_folder(c):
                return str(c)
    for c in _usual():
        if valid_folder(c):
            return str(c)
    return ""


def normalize_folder(chemin):
    """Le dossier qui contient main.py : celui qu'on a donné, ou ComfyUI/ dedans (la version portable range ComfyUI dans un sous-dossier)."""
    p = Path(str(chemin or "").strip())
    for c in (p, p / "ComfyUI", p / "ComfyUI_windows_portable" / "ComfyUI"):
        if valid_folder(c):
            return str(c)
    return str(p)


def folder_diagnosis(dossier):
    """(valide, raison) : ce dossier est-il bien celui de ComfyUI, et sinon pourquoi."""
    if not dossier:
        return False, _t("Dossier de ComfyUI non défini.")
    p = Path(dossier)
    if not p.is_dir():
        return False, _t("Ce dossier n'existe pas.")
    if not (p / "main.py").is_file():
        return False, _t(
            "Il n'y a pas de main.py dans ce dossier : choisis celui de ComfyUI (il contient main.py et models)."
        )
    if not (p / "models").is_dir():
        return False, _t("Il n'y a pas de dossier models ici : ce n'est pas une installation de ComfyUI.")
    return True, ""


def folder_comfy():
    """Le dossier de ComfyUI à utiliser : celui qui est réglé s'il est valide, sinon celui qu'on trouve tout seul."""
    regle = addons.settings(IDENT).get("dossier") or ""
    if regle and valid_folder(regle):
        return regle
    return find_folder("", profond=False) or ""


def candidate_pythons(dossier):
    d = Path(dossier)
    racine = d.parent
    candidats = [racine / "python_embeded" / "python.exe", d / "python_embeded" / "python.exe"]
    for v in (".venv", "venv"):
        for base in (d, racine):
            candidats += [base / v / "Scripts" / "python.exe", base / v / "bin" / "python"]
    return candidats


def launch_command(dossier, port):
    """La commande qui démarre ComfyUI avec SON Python (celui de la version portable ou de son environnement virtuel), sans ouvrir de navigateur. [] si on ne trouve pas ce Python."""
    for py in candidate_pythons(dossier):
        if py.is_file():
            commande = [str(py), "-s", "main.py", "--port", str(port), "--disable-auto-launch"]
            if "python_embeded" in str(py):
                commande.append("--windows-standalone-build")
            return commande
    return []


def running():
    return addons.call(IDENT, "etat", delai=2)["ok"]


def ensure_comfyui(stop=None):
    """Fait en sorte que ComfyUI tourne. S'il ne tourne pas, Lutin le lance : il rend d'abord la mémoire au modèle de langage (ils ne tiennent pas ensemble), démarre ComfyUI et attend qu'il réponde.
    Renvoie True si c'est Lutin qui l'a lancé (il le refermera ensuite)."""
    if running():
        return False
    dossier = folder_comfy()
    if not dossier:
        raise _m.ToolError(
            _t(
                "Je ne trouve pas ComfyUI : l'utilisateur doit choisir son dossier (Automatisation > Extensions > ComfyUI)."
            )
        )
    port = addons.settings(IDENT).get("port") or "8188"
    commande = launch_command(dossier, port)
    if not commande:
        raise _m.ToolError(
            _t(
                "ComfyUI ne tourne pas et je ne trouve pas son Python pour le lancer : l'utilisateur doit le lancer lui-même."
            )
        )
    try:
        _m.free_vram()  # le modèle de langage cède la carte graphique et la mémoire
    except Exception as erreur:  # noqa: BLE001
        _m.log_event(f"ComfyUI : libération de la mémoire impossible ({erreur!r}).")
    journal = open(_m.DATA / "comfyui.log", "ab")
    options = {"creationflags": 0x08000000} if os.name == "nt" else {}  # pas de fenêtre de console
    try:
        processus = subprocess.Popen(
            commande, cwd=dossier, stdout=journal, stderr=journal, stdin=subprocess.DEVNULL, **options
        )
    except OSError as erreur:
        raise _m.ToolError(_t("Impossible de lancer ComfyUI : {}").format(erreur))
    finally:
        journal.close()
    PROCESS["popen"] = processus
    _m.log_event("ComfyUI lancé par Lutin ({}).".format(" ".join(commande[:3])))
    fin = time.time() + TIMEOUT_STARTUP
    while time.time() < fin:
        if (
            stop is not None and stop.is_set()
        ):  # « Arrêter » pendant le démarrage de ComfyUI : on le referme et on rend la main
            stop_comfyui()
            raise _m.TurnStopped()
        if processus.poll() is not None:
            PROCESS["popen"] = None
            raise _m.ToolError(_t("ComfyUI s'est arrêté au démarrage (voir donnees/comfyui.log)."))
        if running():
            return True
        time.sleep(2)
    stop_comfyui()
    raise _m.ToolError(
        _t("ComfyUI n'a pas répondu après {} secondes (voir donnees/comfyui.log).").format(TIMEOUT_STARTUP)
    )


def stop_comfyui():
    """Ferme le ComfyUI lancé par Lutin (jamais celui de l'utilisateur)."""
    processus, PROCESS["popen"] = PROCESS["popen"], None
    if processus is None or processus.poll() is not None:
        return
    processus.terminate()
    try:
        processus.wait(15)
    except subprocess.TimeoutExpired:
        processus.kill()
    _m.log_event("ComfyUI refermé par Lutin.")


atexit.register(stop_comfyui)


def check():
    """La vérification de l'addon : trouve (ou valide) le dossier de ComfyUI et regarde si Lutin saura le lancer. ComfyUI n'a PAS besoin de tourner."""
    etapes = []
    regle = addons.settings(IDENT).get("dossier") or ""
    dossier = regle or find_folder("", profond=True)  # un dossier choisi est jugé tel quel ; sinon on le cherche
    valide, raison = folder_diagnosis(dossier)
    if not valide:
        return [
            {
                "appel": "dossier",
                "ok": False,
                "message": raison
                if regle
                else _t("Je ne trouve pas ComfyUI tout seul : choisis son dossier (celui qui contient main.py)."),
            }
        ]
    if dossier != regle:
        addons.save_settings(IDENT, {"dossier": dossier})  # trouvé tout seul : retenu
    n = sum(len(v) for v in _scan_folder(dossier).values())
    etapes.append(
        {"appel": "dossier", "ok": True, "message": _t("ComfyUI trouvé dans {} ({} modèle(s))").format(dossier, n)}
    )
    tourne = running()
    lanceur = launch_command(dossier, addons.settings(IDENT).get("port") or "8188")
    if lanceur or tourne:
        etapes.append(
            {
                "appel": "lancement",
                "ok": True,
                "message": _t("il tourne en ce moment")
                if tourne
                else _t("Lutin saura le lancer quand tu demanderas une image"),
            }
        )
    else:
        etapes.append(
            {
                "appel": "lancement",
                "ok": False,
                "message": _t(
                    "je ne trouve pas son Python (python_embeded ou venv) : lance ComfyUI toi-même avant de demander une image"
                ),
            }
        )
    return etapes


def detect(profond=True):
    """Cherche ComfyUI : tourne-t-il (réponse sur son port), quelle version, sur quelle carte, et où est-il installé ? Ne modifie rien. profond=False : sonde légère (le panneau se rafraîchit toutes les 4 secondes)."""
    r = addons.call(IDENT, "etat", delai=4 if profond else 1.5)
    trouve = find_folder(_absolute_argv(r), profond)
    if profond or trouve:
        DETECTION["dossier"] = trouve
    resultat = {
        "tourne": r["ok"],
        "erreur": "" if r["ok"] else r["erreur"],
        "version": (r["extrait"] or {}).get("version") or "",
        "gpu": (r["extrait"] or {}).get("gpu") or "",
        "dossier": trouve or DETECTION["dossier"],
        "dossier_regle": addons.settings(IDENT).get("dossier", ""),
    }
    return resultat


# --------------------------------------------------------------------------- modèles installés
def _scan_folder(dossier):
    sortie = {}
    for genre in FOLDERS_MODELS:
        d = Path(dossier) / "models" / genre
        if d.is_dir():
            noms = []
            for racine, _, fichiers in os.walk(str(d)):
                for nom in sorted(fichiers):
                    if nom.lower().endswith(EXTENSIONS):
                        noms.append(str((Path(racine) / nom).relative_to(d)).replace("\\", "/"))
                if len(noms) > 2000:
                    break
            if noms:
                sortie[genre] = noms
    return sortie


def _options(entree):
    """Les choix d'une entrée de liste de ComfyUI : l'ancien format est [[choix…], {…}], le nouveau ["COMBO", {"options": [choix…], …}]."""
    if isinstance(entree, list) and entree:
        if isinstance(entree[0], list):
            return entree[0]
        if entree[0] == "COMBO" and len(entree) > 1 and isinstance(entree[1], dict):
            return entree[1].get("options") or []
    return []


def list_models(forcer=False):
    """Les modèles installés : par l'API de ComfyUI s'il tourne (ce qu'il voit vraiment), sinon en lisant le dossier d'installation. {source, modeles: {genre: [noms]}}."""
    quand, valeur = CACHE["modeles"]
    if not forcer and valeur is not None and time.time() - quand < 10:
        return valeur
    modeles, source = {}, "aucune"
    for genre, appel in NODES.items():
        r = addons.call(IDENT, appel, delai=6)
        if r["ok"]:
            source = "api"
            noms = _options((r["extrait"] or {}).get("liste"))
            if noms:
                modeles[genre] = [str(n) for n in noms][:2000]
    if source == "aucune":
        dossier = folder_comfy()
        if dossier and valid_folder(dossier):
            modeles, source = _scan_folder(dossier), "dossier"
    for ancien, nouveau in ALIAS.items():
        if ancien in modeles:
            modeles[nouveau] = sorted(set(modeles.get(nouveau, []) + modeles.pop(ancien)))
    valeur = {"source": source, "modeles": modeles}
    CACHE["modeles"] = (time.time(), valeur)
    return valeur


def usable_models():
    """[{nom, genre, famille}] : les checkpoints (workflow « image ») et les modèles de diffusion dont la famille est connue. Les autres ne sont pas proposés : Lutin ne saurait pas les faire tourner."""
    r = list_models().get("modeles", {})
    sortie = [{"nom": n, "genre": "checkpoint", "famille": _t("Checkpoint")} for n in r.get("checkpoints", [])]
    for n in r.get("diffusion_models", []):
        cle = family_of(n)
        if cle:
            sortie.append({"nom": n, "genre": "diffusion", "famille": family_label(cle)})
    return sortie


def unusable_models():
    """Les modèles de diffusion dont la famille est inconnue (aucun workflow pour eux)."""
    return [n for n in list_models().get("modeles", {}).get("diffusion_models", []) if not family_of(n)]


def engines():
    """Ce que Lutin peut produire : {type: [moteurs]}. L'image a toujours des moteurs livrés ; la vidéo et le son n'en ont que si l'utilisateur a collé un workflow (clés « video… » et « son… »)."""
    ws = addons.stream(IDENT).get("workflows") or {}
    sortie = {"image": sorted({"Checkpoint"} | {family_label(c) for c, _ in known_families() if c in ws})}
    for type_ in ("video", "son"):
        sortie[type_] = sorted(k for k in ws if k == type_ or k.startswith(type_ + "_"))
    return sortie


def choices(cle):
    """Les valeurs d'un réglage à liste déroulante dynamique (addons.decrire) : le modèle à utiliser = « automatique » ou l'un des modèles que Lutin sait faire tourner."""
    if cle != "modele":
        return None
    return [["", _t("Automatique (le premier installé, ou celui que Lutin choisit selon ta demande)")]] + [
        [m["nom"], "{} — {}".format(m["nom"], m["famille"])] for m in usable_models()
    ]


def adapt_tool(outil):
    """Une copie de l'outil comfy_generer qui ne propose que ce qui marche : les types qui ont un workflow, et les modèles que Lutin sait faire tourner."""
    import copy

    o = copy.deepcopy(outil)
    props = o["function"]["parameters"]["properties"]
    types = [t for t, m in engines().items() if m]
    props["type"] = {
        "type": "string",
        "enum": types,
        "description": _t("Ce qu'il faut générer (défaut : image). Seuls les types disponibles sont proposés."),
    }
    noms = [m["nom"] for m in usable_models()]
    if noms:
        reglage = str(addons.settings(IDENT).get("modele") or "").strip()
        props["modele"] = {
            "type": "string",
            "description": _t("Nom exact d'un de ces modèles (les autres ne fonctionnent pas) : {}.").format(
                ", ".join(noms[:30]) + (" …" if len(noms) > 30 else "")
            )
            + (
                _t(
                    " L'utilisateur a choisi « {} » dans ses réglages : ne propose un autre modèle que s'il l'a demandé."
                ).format(reglage)
                if reglage
                else ""
            ),
        }
    return o


def text_models():
    r = list_models()
    if r["source"] == "aucune":
        return _t(
            "ComfyUI ne répond pas et aucun dossier d'installation n'est réglé : impossible de lister les modèles."
        )
    lignes = [
        _t("Modèles installés (lus {}) :").format(
            _t("dans ComfyUI") if r["source"] == "api" else _t("dans le dossier d'installation")
        )
    ]
    for genre, noms in r["modeles"].items():
        lignes.append(
            "- {} ({}) : {}".format(genre, len(noms), ", ".join(noms[:40]) + (" …" if len(noms) > 40 else ""))
        )
        if genre == "diffusion_models":
            lignes.append(
                "  "
                + _t("Famille reconnue : ")
                + ", ".join("{} → {}".format(n, family_of(n) or _t("inconnue")) for n in noms[:15])
            )
    if len(lignes) == 1:
        lignes.append(_t("(aucun modèle trouvé)"))
    return "\n".join(lignes)


# --------------------------------------------------------------------------- générer
def fill_workflow(wf, valeurs):
    """Remplace les marques {nom} d'un workflow par leurs valeurs. Une marque qui occupe toute la valeur garde son type (nombre)."""
    if isinstance(wf, dict):
        return {k: fill_workflow(v, valeurs) for k, v in wf.items()}
    if isinstance(wf, list):
        return [fill_workflow(v, valeurs) for v in wf]
    if isinstance(wf, str):
        m = RE_WHOLE_MARKER.match(wf)
        if m and m.group(1) in valeurs:
            return valeurs[m.group(1)]
        return RE_MARKER.sub(lambda mo: str(valeurs[mo.group(1)]) if mo.group(1) in valeurs else mo.group(0), wf)
    return wf


def remaining_markers(wf):
    trouvees = set()
    if isinstance(wf, dict):
        for v in wf.values():
            trouvees |= remaining_markers(v)
    elif isinstance(wf, list):
        for v in wf:
            trouvees |= remaining_markers(v)
    elif isinstance(wf, str):
        trouvees |= set(RE_MARKER.findall(wf))
    return trouvees


def _integer(valeur, nom, mini, maxi, defaut):
    if valeur in (None, ""):
        return defaut
    try:
        n = int(float(valeur))
    except (TypeError, ValueError):
        raise _m.ToolError(_t("« {} » doit être un nombre.").format(nom))
    return max(mini, min(maxi, n))


FAMILY_LABELS = {"image_flux": "Flux", "image_qwen": "Qwen-Image", "image_zimage": "Z-Image"}


def known_families():
    """Les familles de modèles que Lutin sait faire tourner : celles qui sont livrées (Flux, Qwen-Image, Z-Image) et celles que l'utilisateur ajoute dans le flux, SI le workflow du même nom existe :
    {"familles": {"image_hidream": ["hidream"]}, "workflows": {"image_hidream": {…}}, "ressources": {"image_hidream": {…}}}."""
    f = addons.stream(IDENT)
    workflows = f.get("workflows") or {}
    ajoutees = []
    for cle, mots in (f.get("familles") or {}).items():
        if isinstance(mots, list) and str(cle) in workflows:
            ajoutees.append((str(cle), tuple(str(m).lower() for m in mots if str(m).strip())))
    return tuple(ajoutees) + FAMILIES  # les siennes d'abord : il peut remplacer une famille livrée


def family_label(cle):
    return FAMILY_LABELS.get(cle) or str(cle).replace("image_", "").replace("_", " ").strip().title()


def family_of(nom):
    """La famille d'un modèle de diffusion d'après son nom de fichier (« image_flux », « image_qwen », « image_zimage », ou une famille ajoutée par l'utilisateur), ou ''."""
    n = str(nom).lower()
    for cle, mots in known_families():
        if any(m in n for m in mots):
            return cle
    return ""


def _installed(genre):
    return list(list_models().get("modeles", {}).get(genre, []))


def _matches(liste, voulu):
    """Le fichier installé qui correspond à ce que demande le modèle : le même nom, ou à la casse près, ou un seul fichier qui contient ces mots."""
    voulu = str(voulu).strip().lower()
    for n in liste:
        if n.lower() == voulu or n.lower().rsplit("/", 1)[-1] == voulu:
            return n
    contenant = [n for n in liste if voulu and voulu in n.lower()]
    return contenant[0] if len(contenant) == 1 else ""


TRIVIAL_WORDS = {
    "safetensors",
    "ckpt",
    "base",
    "fp8",
    "fp16",
    "fp32",
    "bf16",
    "dev",
    "pruned",
    "emaonly",
    "ema",
    "final",
    "model",
    "models",
    "checkpoint",
    "diffusion",
    "scaled",
    "lora",
    "vae",
}


def _named(nom, demande, message):
    """L'utilisateur a-t-il nommé ce modèle dans ses messages ? Par le nom que propose le modèle de langage, par le nom du fichier, ou par un mot distinctif du fichier (« sdxl », « flux »…)."""
    msg = str(message or "").lower()
    if not msg:
        return False
    racine = str(nom).rsplit("/", 1)[-1].lower().rsplit(".", 1)[0]
    mots = {str(demande).lower().strip(), racine} | {
        m for m in re.split(r"[^a-z0-9]+", racine) if len(m) >= 4 and m not in TRIVIAL_WORDS and not m.isdigit()
    }
    return any(m and m in msg for m in mots)


def choose_model(demande="", message="", detail=False):
    """(clé du workflow, nom du fichier) : un checkpoint → le workflow « image » ; un modèle de diffusion (Flux, Qwen-Image, Z-Image…) → celui de sa famille. Sans demande : le réglage, puis le premier modèle utilisable."""
    reglage = str(addons.settings(IDENT).get("modele") or "").strip()
    demande = str(demande or "").strip()
    checkpoints, diffusion = _installed("checkpoints"), _installed("diffusion_models")
    if not checkpoints and not diffusion:
        raise _m.ToolError(
            _t(
                "Je ne vois aucun modèle d'image dans ComfyUI (ni dans checkpoints ni dans diffusion_models) : l'utilisateur doit en installer un."
            )
        )
    ecarte = ""
    if reglage and demande:
        proposee = _matches(checkpoints, demande) or _matches(diffusion, demande) or demande
        if not _named(proposee, demande, message):
            ecarte, demande = (
                demande,
                "",
            )  # le modèle de langage propose un modèle que l'utilisateur n'a pas nommé : le réglage de l'utilisateur l'emporte

    def fin(r):
        return r + ((ecarte,) if detail else ())

    source_reglage = bool(reglage) and not demande
    demande = demande or reglage
    if demande:
        trouve = _matches(checkpoints, demande)
        if trouve:
            return fin(("image", trouve))
        trouve = _matches(diffusion, demande)
        if trouve:
            cle = family_of(trouve)
            if not cle:
                raise _m.ToolError(
                    _t(
                        "Je ne connais pas la famille du modèle « {} » (Flux, Qwen-Image et Z-Image sont gérés) : l'utilisateur peut coller son propre workflow dans « Flux… »."
                    ).format(trouve)
                )
            return fin((cle, trouve))
        raise _m.ToolError(
            _t("Le modèle « {} » n'est pas installé{}. Disponibles : {}").format(
                demande,
                _t(" (c'est le réglage de l'utilisateur)") if source_reglage else "",
                ", ".join((checkpoints + diffusion)[:25]),
            )
        )
    if checkpoints:
        return fin(("image", checkpoints[0]))
    for n in diffusion:
        if family_of(n):
            return fin((family_of(n), n))
    raise _m.ToolError(
        _t(
            "Aucun de tes modèles de diffusion n'est d'une famille que je connais (Flux, Qwen-Image, Z-Image) : {}"
        ).format(", ".join(diffusion[:15]))
    )


def resources_for(cle, flux_actuel):
    """Les fichiers dont le workflow a besoin en plus du modèle (encodeur de texte, VAE) : choisis parmi ceux qui sont installés, d'après les mots du flux (« ressources »)."""
    voulues = (flux_actuel.get("ressources") or {}).get(cle) or {}
    trouvees = {}
    for nom, (genre, mots) in {
        "clip": ("text_encoders", voulues.get("clip")),
        "clip2": ("text_encoders", voulues.get("clip2")),
        "vae": ("vae", voulues.get("vae")),
    }.items():
        if not mots:
            continue
        installes = _installed(genre)
        found = next((n for mot in mots for n in installes if mot.lower() in n.lower().rsplit("/", 1)[-1]), "")
        if not found:
            raise _m.ToolError(
                _t(
                    "Il me manque un fichier pour ce modèle : {} (dossier {}, nom contenant {}). L'utilisateur doit l'installer."
                ).format(
                    {"clip": _t("encodeur de texte"), "clip2": _t("second encodeur de texte"), "vae": "VAE"}[nom],
                    genre,
                    " / ".join(mots),
                )
            )
        trouvees[nom] = found
    return trouvees


def parameters(args, flux_actuel, type_):
    """Les valeurs mises dans le workflow : défauts du flux, réglage de l'addon, puis ce que le modèle a demandé (borné)."""
    base = dict((flux_actuel.get("parametres") or {}).get(type_) or {})
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        raise _m.ToolError(_t("Il faut une description (« prompt »)."))
    v = {
        "prompt": prompt[:2000],
        "negatif": str(args.get("negatif") if args.get("negatif") is not None else base.get("negatif", ""))[:1000],
        "largeur": _integer(args.get("largeur"), "largeur", 64, 4096, int(base.get("largeur", 1024))),
        "hauteur": _integer(args.get("hauteur"), "hauteur", 64, 4096, int(base.get("hauteur", 1024))),
        "pas": _integer(args.get("pas"), "pas", 1, 150, int(base.get("pas", 25))),
        "graine": _integer(args.get("graine"), "graine", 0, 2**53, secrets.randbelow(2**40)),
    }
    v["largeur"], v["hauteur"] = v["largeur"] // 8 * 8, v["hauteur"] // 8 * 8
    try:
        v["cfg"] = max(
            1.0, min(30.0, float(args.get("cfg") if args.get("cfg") not in (None, "") else base.get("cfg", 6.5)))
        )
    except (TypeError, ValueError):
        raise _m.ToolError(_t("« {} » doit être un nombre.").format("cfg"))
    v["guidance"] = float(base.get("guidance", 3.5))
    v["decalage"] = float(base.get("decalage", 3.0))
    v["modele"] = str(args.get("modele") or addons.settings(IDENT).get("modele") or base.get("modele") or "").strip()
    return v


def generate_tool(args, ctx):
    """L'outil « comfy_generer » : image, vidéo ou son. Demande ton accord, libère la carte graphique, envoie le workflow et attend le résultat."""
    type_ = str(args.get("type") or "image").lower()
    if type_ not in TYPES:
        raise _m.ToolError(_t("Type inconnu : « {} » (image, video ou son).").format(type_))
    f = addons.stream(IDENT)
    ecrit = " ".join(
        str(m.get("content") or "")
        for m in ((ctx.get("conv") or {}).get("messages") or [])[-40:]
        if m.get("role") == "user"
    )  # ce que l'utilisateur a écrit : un modèle qu'il nomme lui-même est respecté
    if ctx.get("mission"):
        from . import mission as _mission

        cahier = _mission.find(ctx["mission"]) or {}
        ecrit += (
            " " + str(cahier.get("cahier") or "") + " " + str(cahier.get("note") or "")
        )  # dans une mission, la demande est le cahier des charges
    cle, modele, ignore = (
        choose_model(args.get("modele"), ecrit, detail=True) if type_ == "image" else (type_, "", "")
    )  # image : le modèle choisi décide du workflow (checkpoint, Flux, Qwen-Image, Z-Image)
    wf = (f.get("workflows") or {}).get(cle)
    if not wf:
        raise _m.ToolError(
            _t(
                "Aucun workflow « {} » dans le flux de l'addon ComfyUI : l'utilisateur doit en coller un, ou revenir à la version livrée (Extensions > ComfyUI > Flux…)."
            ).format(cle)
        )
    v = parameters(args, f, cle)
    if modele:
        v["modele"] = modele
        v.update(resources_for(cle, f))
    complet = fill_workflow(wf, v)
    restantes = remaining_markers(complet)
    if restantes:
        raise _m.ToolError(
            _t("Le workflow contient des marques que Lutin ne sait pas remplir : {}.").format(
                ", ".join(sorted("{" + x + "}" for x in restantes))
            )
        )
    detail = _t("Description : {}\nTaille : {}×{} · modèle : {}").format(
        v["prompt"][:300], v["largeur"], v["hauteur"], v["modele"] or _t("(celui du workflow)")
    )
    auto = bool(
        ctx.get("auto_commandes")
    )  # générer lance ComfyUI et prend la carte graphique : la case « Commandes automatiques » vaut aussi pour cela
    if not ctx["accord"](
        _t("Générer {} avec ComfyUI").format(
            {"image": _t("une image"), "video": _t("une vidéo"), "son": _t("un son")}[type_]
        ),
        detail,
        "",
        auto=auto,
    ):
        from . import tools

        return tools.refusal(ctx, _t("Refusé par l'utilisateur."))
    lance = ensure_comfyui(ctx.get("stop"))
    try:
        res = _submit_and_wait(f, v, complet, type_, ctx)
        if ignore:
            res += _t(
                "\nModèle utilisé : {} (réglage de l'utilisateur) ; le modèle « {} » que tu demandais n'a pas été retenu car l'utilisateur ne l'a pas nommé."
            ).format(modele, ignore)
        return res
    finally:
        if lance and addons.settings(IDENT).get("fermer_apres", "oui") != "non":
            stop_comfyui()  # ComfyUI rend la mémoire : le modèle de langage la retrouve à la prochaine question


def _join(fichiers, ctx):
    """Les fichiers qui ne sont pas des images (vidéo, son) : une carte sous le message pour les ouvrir, les télécharger ou les supprimer."""
    dossier = addons.settings(IDENT).get("dossier") or ""
    if not dossier:
        return
    sortie = (Path(dossier) / "output").resolve()
    for f_ in fichiers[:8]:
        try:
            p = (sortie / f_).resolve()
            if (
                sortie in p.parents
                and p.is_file()
                and p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif")
            ):
                ctx.setdefault("fichiers_joints", []).append(str(p))
        except OSError:
            continue


def detail_error(corps):
    """Le diagnostic d'un refus de ComfyUI (HTTP 400) : le message général, puis pour chaque nœud fautif sa classe et ses erreurs (« Value not in list: ckpt_name… »). Le texte brut si ce n'est pas du JSON de ComfyUI."""
    try:
        d = json.loads(corps)
    except (TypeError, ValueError):
        return str(corps or "")[:600]
    if not isinstance(d, dict):
        return str(corps)[:600]
    lignes = []
    e = d.get("error")
    if isinstance(e, dict):
        lignes.append(" — ".join(str(x) for x in (e.get("type"), e.get("message"), e.get("details")) if x))
    elif e:
        lignes.append(str(e))
    for noeud, info in list((d.get("node_errors") or {}).items())[:8]:
        if not isinstance(info, dict):
            continue
        erreurs = "; ".join(
            " ".join(str(x) for x in (x_.get("message"), x_.get("details")) if x)
            for x_ in (info.get("errors") or [])[:3]
            if isinstance(x_, dict)
        )
        lignes.append(_t("Nœud {} ({}) : {}").format(noeud, info.get("class_type", "?"), erreurs or "?"))
    return "\n".join(lignes)[:1500] or str(corps)[:600]


def detail_execution(messages):
    """L'erreur d'exécution d'un travail raté (historique de ComfyUI) : nœud, type d'exception, message."""
    for m in reversed(messages or []):
        if isinstance(m, list) and len(m) == 2 and m[0] == "execution_error" and isinstance(m[1], dict):
            x = m[1]
            return _t("Nœud {} ({}) : {} — {}").format(
                x.get("node_id", "?"),
                x.get("node_type", "?"),
                x.get("exception_type", "?"),
                str(x.get("exception_message", "")).strip()[:600],
            )
    return ""


def _show(fichiers, ctx):
    """Copie les images produites (PNG, JPEG, WebP, GIF animé) dans les images de Lutin et les attache au résultat de l'outil : la page les affiche dans la conversation. Renvoie les identifiants."""
    from . import images

    dossier = addons.settings(IDENT).get("dossier") or ""
    if not dossier:
        return []
    sortie = (Path(dossier) / "output").resolve()
    ids = []
    for f_ in fichiers[:4]:
        try:
            p = (sortie / f_).resolve()
            if sortie in p.parents and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif") and p.is_file():
                ident = images.save(p.read_bytes())
                ids.append(ident)
                ctx.setdefault("medias_fichiers", {})[ident] = str(p)
        except (OSError, ValueError):
            continue  # trop grosse, illisible : le chemin reste dans le résultat
    if ids:
        ctx.setdefault("medias", []).extend(ids)
    return ids


def _submit_and_wait(f, v, complet, type_, ctx):
    try:
        if _m.settings().get("liberer_si_comfy", True):
            _m.free_vram()  # le modèle de langage cède la carte graphique à ComfyUI
    except Exception as erreur:  # noqa: BLE001  (ne pas échouer pour ça)
        _m.log_event(f"ComfyUI : libération de la carte impossible ({erreur!r}).")
    r = addons.call(IDENT, "soumettre", {"workflow": complet}, delai=30)
    if not r["ok"]:
        return _t("ComfyUI a refusé le travail :\n{}").format(
            detail_error(r.get("corps")) if r.get("corps") else r["erreur"]
        )
    ident = (r["extrait"] or {}).get("id")
    if not ident:
        return _t("ComfyUI n'a pas donné d'identifiant de travail.")
    delai = int((f.get("parametres") or {}).get(type_, {}).get("delai", DEFAULT_TIMEOUT[type_]))
    fin = time.time() + delai
    stop = ctx.get("stop")
    while time.time() < fin:
        if stop is not None and stop.is_set():
            addons.call(IDENT, "interrompre", {}, delai=5)
            raise _m.TurnStopped()
        h = addons.call(IDENT, "historique", {"id": ident}, delai=15)
        entree = ((h["donnees"] or {}).get(ident) or {}) if h["ok"] else {}
        if entree:
            statut = (entree.get("status") or {}).get("status_str")
            if statut == "error":
                brut = (entree.get("status") or {}).get("messages", [])
                return _t("ComfyUI a échoué : {}").format(
                    detail_execution(brut) or json.dumps(brut[-2:], ensure_ascii=False)[:400]
                )
            fichiers = []
            for sortie in (entree.get("outputs") or {}).values():
                for genre in ("images", "gifs", "videos", "audio"):
                    for x in sortie.get(genre, []) or []:
                        if isinstance(x, dict) and x.get("filename") and x.get("type", "output") == "output":
                            fichiers.append("/".join(p for p in (x.get("subfolder"), x["filename"]) if p))
            if fichiers or statut == "success":
                dossier = addons.settings(IDENT).get("dossier") or ""
                chemins = [str(Path(dossier) / "output" / f_) if dossier else "output/" + f_ for f_ in fichiers]
                montrees = _show(fichiers, ctx)
                _join(fichiers, ctx)
                return _t("Terminé ({} fichier(s)) :\n{}\nGraine : {}.").format(
                    len(fichiers), "\n".join(chemins) or _t("(ComfyUI n'a rien enregistré)"), v["graine"]
                ) + (
                    _t(
                        "\nL'image est affichée à l'utilisateur dans la conversation : ne la montre pas toi-même et ne répète pas son chemin."
                    )
                    if montrees
                    else ""
                )
        time.sleep(2)
    return _t("ComfyUI n'a pas fini dans le délai ({} s) : le travail continue peut-être de son côté.").format(delai)


# --------------------------------------------------------------------------- télécharger un modèle
def download_host_allowed(hote):
    hote = (hote or "").lower()
    if _net_guard.local_test_mode() and hote in ("127.0.0.1", "localhost"):  # pour les tests seulement
        return True
    return any(hote == h or hote.endswith("." + h) for h in HOSTS_DOWNLOAD)


def name_of_file(url, entete=""):
    """Le nom du fichier à créer : celui de l'en-tête de téléchargement ou de l'adresse, réduit à un simple nom (jamais un chemin), avec une extension de modèle."""
    nom = ""
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', entete or "")
    if m:
        nom = urllib.parse.unquote(m.group(1))
    if not nom:
        nom = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1])
    nom = re.sub(r"[^A-Za-z0-9._ -]", "_", Path(nom.replace(chr(92), "/")).name).strip(" .")
    if not nom.lower().endswith(EXTENSIONS):
        raise addons.AddonError(_t("Ce n'est pas un fichier de modèle ({}).").format(", ".join(EXTENSIONS[:3]) + "…"))
    return nom[:150]


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    """Une redirection n'est suivie que vers un site permis, en https : la vérification a lieu AVANT de contacter le nouveau site."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urllib.parse.urlsplit(newurl)
        local = _net_guard.local_test_mode() and p.hostname in ("127.0.0.1", "localhost")
        if (p.scheme != "https" and not local) or not download_host_allowed(p.hostname):
            raise addons.AddonError(
                _t("Le site redirige vers {} : refusé (seuls Hugging Face et Civitai sont permis).").format(
                    p.hostname or "?"
                )
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url, destination_dossier):
    t = DOWNLOAD
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Lutin"})
        with urllib.request.build_opener(_CheckedRedirect).open(req, timeout=60) as r:
            final = urllib.parse.urlsplit(r.geturl())
            if final.scheme != "https" and not (
                _net_guard.local_test_mode() and final.hostname in ("127.0.0.1", "localhost")
            ):
                raise addons.AddonError(_t("Le site redirige vers une adresse non chiffrée : refusé."))
            if not download_host_allowed(final.hostname):
                raise addons.AddonError(
                    _t("Le site redirige vers {} : refusé (seuls Hugging Face et Civitai sont permis).").format(
                        final.hostname
                    )
                )
            if not _net_guard.local_test_mode():
                from . import web

                web.check_host_web(r.geturl())
            nom = name_of_file(r.geturl(), r.headers.get("Content-Disposition", "")) if not t["nom"] else t["nom"]
            if r.headers.get_content_type() == "text/html":
                raise addons.AddonError(
                    _t(
                        "Le site a renvoyé une page web, pas un fichier (le modèle demande peut-être une connexion à ton compte)."
                    )
                )
            t["total"] = int(r.headers.get("Content-Length") or 0)
            if t["total"] > MAX_SIZE_MODEL:
                raise addons.AddonError(_t("Fichier trop gros ({} Go au plus).").format(MAX_SIZE_MODEL // 1024**3))
            Path(destination_dossier).mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(str(destination_dossier)).free < t["total"] + 2 * 1024**3:
                raise addons.AddonError(
                    _t("Pas assez de place sur le disque pour ce fichier ({} Go).").format(round(t["total"] / 1e9, 1))
                )
            cible = Path(destination_dossier) / nom
            if cible.exists():
                raise addons.AddonError(_t("Un fichier « {} » existe déjà : rien n'est écrasé.").format(nom))
            t["nom"] = nom
            partiel = cible.with_name(nom + ".part")
            try:
                with open(partiel, "wb") as sortie:
                    while True:
                        bloc = r.read(1024 * 1024)
                        if not bloc:
                            break
                        if t["arret"].is_set():
                            raise addons.AddonError(_t("Téléchargement annulé."))
                        sortie.write(bloc)
                        t["fait"] += len(bloc)
                        if t["fait"] > MAX_SIZE_MODEL:
                            raise addons.AddonError(
                                _t("Fichier trop gros ({} Go au plus).").format(MAX_SIZE_MODEL // 1024**3)
                            )
                if t["total"] and t["fait"] != t["total"]:
                    raise addons.AddonError(
                        _t("Téléchargement incomplet ({} sur {} octets).").format(t["fait"], t["total"])
                    )
                partiel.replace(cible)
            finally:
                partiel.unlink(missing_ok=True)
        t["etat"] = "fini"
        CACHE["modeles"] = (0, None)
    except addons.AddonError as erreur:
        t.update(etat="erreur", erreur=str(erreur))
    except (urllib.error.URLError, OSError, ValueError) as erreur:
        t.update(etat="erreur", erreur=_t("Téléchargement impossible : {}").format(erreur))


def start_download(url, genre):
    """Lance le téléchargement d'un modèle dans models/<genre> de ComfyUI, en arrière-plan. Seuls Hugging Face et Civitai sont permis, en https ; rien n'est écrasé."""
    url = str(url or "").strip()
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" and not (_net_guard.local_test_mode() and p.scheme == "http"):
        raise addons.AddonError(_t("Colle l'adresse complète du fichier (https://…)."))
    if not download_host_allowed(p.hostname):
        raise addons.AddonError(_t("Seuls les téléchargements depuis Hugging Face et Civitai sont permis."))
    if genre not in KINDS_DOWNLOAD:
        raise addons.AddonError(_t("Type de modèle inconnu."))
    dossier = addons.settings(IDENT).get("dossier") or ""
    if not dossier or not valid_folder(dossier):
        raise addons.AddonError(_t("Choisis d'abord le dossier d'installation de ComfyUI."))
    nom = name_of_file(url)
    with LOCK_DOWNLOAD:
        if DOWNLOAD["etat"] == "en cours":
            raise addons.AddonError(_t("Un téléchargement est déjà en cours."))
        DOWNLOAD.update(etat="en cours", nom=nom, fait=0, total=0, erreur="")
        DOWNLOAD["arret"].clear()
    threading.Thread(
        target=_download, args=(url, Path(dossier) / "models" / genre), daemon=True, name="comfy-telechargement"
    ).start()


# --------------------------------------------------------------------------- panneau de la page
def state():
    r = detect(profond=False)
    regle = addons.settings(IDENT).get("dossier") or ""
    r["dossier"] = regle or r["dossier"]
    r["valide"], r["raison"] = folder_diagnosis(r["dossier"])
    r["lancement"] = bool(r["valide"] and launch_command(r["dossier"], addons.settings(IDENT).get("port") or "8188"))
    r["modeles"] = list_models()
    r["familles"] = {n: family_of(n) for n in r["modeles"].get("modeles", {}).get("diffusion_models", [])}
    r["libelles_familles"] = {c: family_label(c) for c, _ in known_families()}
    r["workflows"] = sorted((addons.stream(IDENT).get("workflows") or {}).keys())
    r["moteurs"] = engines()
    r["inutilisables"] = unusable_models()
    r["telechargement"] = {k: v for k, v in DOWNLOAD.items() if k != "arret"}
    r["genres"] = list(KINDS_DOWNLOAD)
    return r


def action(nom, donnees):
    if nom == "detecter":
        dossier = find_folder("", profond=True)
        if dossier:
            addons.save_settings(IDENT, {"dossier": dossier})
            CACHE["modeles"] = (0, None)
        DETECTION["dossier"] = dossier
        return dict(state(), introuvable=not dossier)
    if nom == "modeles":
        return list_models(forcer=True)
    if nom == "telecharger":
        start_download(donnees.get("url"), str(donnees.get("genre") or ""))
        return state()
    if nom == "annuler_telechargement":
        DOWNLOAD["arret"].set()
        return state()
    if nom == "utiliser_dossier":
        dossier = normalize_folder(donnees.get("dossier"))
        valide, raison = folder_diagnosis(dossier)
        if not valide:
            raise addons.AddonError(raison)
        addons.save_settings(IDENT, {"dossier": dossier})
        CACHE["modeles"] = (0, None)
        return state()
    raise addons.AddonError(_t("Action inconnue."))
