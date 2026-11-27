"""The command line of llama-server: the router's preset file, the options this llama-server knows (read from its help)
and the options adapted to the machine (threads, memory cache, --fit)."""

import subprocess
from pathlib import Path

from .common import EMBEDDING_WORDS, RE_PRESET_NAME


def is_embedding(nom):
    """Ce modèle vectorise-t-il (recherche par le sens) au lieu de discuter ? D'après son nom."""
    n = str(nom).lower()
    return any(m in n for m in EMBEDDING_WORDS)


def preset_text(modeles, ctx, reglages):
    """Le fichier de préréglages du mode routeur (format INI de llama-server) : une section par modèle, avec son fichier, son éventuel projecteur d'images et ses réglages.
    `modeles` : [(nom, fichier, projecteur ou None)] ; `reglages` : {fils, n_cpu_moe, ngl}."""
    lignes = ["version = 1", "", "[*]", f"c = {int(ctx)}"]
    if reglages.get("fils"):
        lignes.append("threads = {}".format(int(reglages["fils"])))
    if reglages.get("n_cpu_moe"):
        lignes.append("n-cpu-moe = {}".format(int(reglages["n_cpu_moe"])))
    if reglages.get("ngl"):
        lignes.append("n-gpu-layers = {}".format(int(reglages["ngl"])))
    if reglages.get("sans_mmap"):
        lignes.append("no-mmap = true")
    elif reglages.get("chargement_direct"):
        lignes.append("load-mode = none")  # llama.cpp 1.0 : `no-mmap` n'existe plus
    if reglages.get("cache_ram") is not None:
        lignes.append("cache-ram = {}".format(int(reglages["cache_ram"])))
    if reglages.get("cache_8_bits"):
        lignes += ["flash-attn = on", "cache-type-k = q8_0", "cache-type-v = q8_0"]
    for nom, fichier, projecteur in modeles:
        if not RE_PRESET_NAME.match(str(nom)):
            continue
        lignes += ["", f"[{nom}]", "model = {}".format(str(fichier).replace("\\", "/"))]
        if projecteur:
            lignes.append("mmproj = {}".format(str(projecteur).replace("\\", "/")))
        if is_embedding(nom):
            lignes.append("embeddings = true")
    return "\n".join(lignes) + "\n"


HELP_CACHE = {}


def server_help(exe):
    """Le texte d'aide de ce llama-server (en minuscules), pour ne passer que les options qu'il connaît : elles changent d'une version à l'autre, et une option inconnue l'empêcherait de démarrer. Gardé en mémoire."""
    cle = str(exe)
    if cle not in HELP_CACHE:
        try:
            r = subprocess.run([cle, "--help"], capture_output=True, timeout=20, cwd=str(Path(cle).parent))
            HELP_CACHE[cle] = (r.stdout + r.stderr).decode("utf-8", "replace").lower()
        except (OSError, subprocess.SubprocessError):
            HELP_CACHE[cle] = ""
    return HELP_CACHE[cle]


def ram_cache_mb(profil):
    """La mémoire vive (en Mio) que llama-server peut garder pour son cache de conversations (`--cache-ram`). Les versions récentes en prennent jusqu'à 8 Go par défaut,
    EN PLUS du modèle : sur une machine où le modèle est dans la carte graphique, la mémoire vive se remplissait quand même au fil des messages (« chargé deux fois »).
    Lutin le borne à 5 % de la mémoire vive, 2 Go au plus, et le coupe (0) sous 12 Go : le cache du créneau en cours, lui, reste (il est avec le modèle)."""
    ram = float(getattr(profil, "ram_go", 0) or 0)
    if ram < 12:
        return 0
    return int(min(2048, ram * 1024 * 0.05))


def without_projector(aide):
    """Les arguments qui chargent le modèle sans projeter son fichier en mémoire, dans les mots du serveur : `--no-mmap` jusqu'à llama.cpp 0.x, `--load-mode none`
    depuis que ces options sont réunies dans `--load-mode` (llama.cpp 1.0, `--no-mmap` retiré). [] si le serveur ne connaît ni l'un ni l'autre."""
    if "--no-mmap" in aide:
        return ["--no-mmap"]
    if "--load-mode" in aide:
        return ["--load-mode", "none"]
    return []


def compressed_cache(aide, variante):
    """Le cache de conversation en 8 bits (`-ctk q8_0 -ctv q8_0`), comme Lutin le demande à Ollama (OLLAMA_KV_CACHE_TYPE) et à TabbyAPI (cache_mode Q8) : la moitié
    de la mémoire pour la même fenêtre. Sans lui, llama.cpp réservait 9,4 Go de cache pour un 32B à 36 864 jetons, Ollama 4,7. Le cache des valeurs compressé
    exige l'attention « flash » : demandée avec, et seulement sur une carte où elle est sûre (CUDA, Metal). [] si le serveur ne connaît pas ces options."""
    if variante not in ("cuda", "metal") or not all(
        o in aide for o in ("--cache-type-k", "--cache-type-v", "--flash-attn")
    ):
        return []
    return (["-fa", "on"] if "[on|off|auto]" in aide else ["-fa"]) + ["-ctk", "q8_0", "-ctv", "q8_0"]


def without_fit(machine):
    """`machine` (reglages_machine) sans `--fit on`."""
    sortie, i = [], 0
    while i < len(machine):
        if machine[i] == "--fit":
            i += 2
            continue
        sortie.append(machine[i])
        i += 1
    return sortie


def machine_settings(aide, variante, taille_go, profil):
    """Ce que llama.cpp sait régler et que Lutin règle d'après la machine : (arguments, ajuste).
    - le nombre de fils de calcul = les cœurs physiques (llama.cpp en prend parfois trop, ce qui ralentit) ;
    - le cache de conversations en mémoire vive, borné (voir cache_ram_mo) ;
    - sur une carte graphique, un modèle qui ne tient pas entièrement (jugement de Lutin, comme pour Ollama) : `--fit` laisse llama.cpp répartir les couches entre la carte et le processeur, au lieu de tout y forcer.
    `ajuste` vaut True dans ce second cas : l'appelant ne force alors pas toutes les couches sur la carte. Sans profil de machine ou sans l'option dans l'aide, rien n'est ajouté."""
    arguments, ajuste = [], False
    if profil is None:
        return arguments, ajuste
    if getattr(profil, "coeurs", 0) and "--threads" in aide:
        arguments += ["--threads", str(int(profil.coeurs))]
    if "--cache-ram" in aide:
        arguments += ["--cache-ram", str(ram_cache_mb(profil))]
    if variante in ("cuda", "vulkan", "metal") and taille_go and "--fit" in aide:
        from .. import model_fit

        if model_fit.judge({"go": taille_go}, profil).get("niveau") in ("limite", "trop_gros"):
            arguments += ["--fit", "on"]
            ajuste = True
    return arguments, ajuste
