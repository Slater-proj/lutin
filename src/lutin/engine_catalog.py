"""Le catalogue des moteurs : de la donnée signée, jamais du code.

Un fichier JSON décrit les moteurs que Lutin connaît (serveurs compatibles OpenAI : LM Studio, vLLM, SGLang…) : leur adresse habituelle, leurs forces et faiblesses, un lien vers leur site. Ajouter un
moteur qui parle déjà l'interface OpenAI, c'est ajouter UNE entrée à ce fichier, sans nouvelle version de Lutin. Aucun code distant n'est jamais exécuté : ce sont des textes et des adresses.

Confiance : le fichier est signé en Ed25519 (voir ed25519.py). Lutin embarque DEUX clés publiques (une seule sert ; la seconde permet de changer de clé sans casser les installations existantes).
Un catalogue dont la signature ne correspond à aucune clé connue, ou qui a été modifié d'une virgule, est refusé.

Ordre de lecture : copie récupérée en ligne (cache) si elle est valide, signée et plus récente ; sinon copie livrée avec Lutin, qui suffit hors ligne.
Format du fichier : {"catalogue": {...}, "cle": "<identifiant de clé>", "signature": "<base 64>"} ; la signature porte sur `canonique(catalogue)`."""

import base64
import json
import re
import threading
import time
from pathlib import Path

from . import ed25519, engines
from .i18n import language

# Les clés publiques (hexadécimal). Les clés privées ne sont JAMAIS dans le dépôt (voir docs/ENGINE_CATALOG.md pour la rotation).
PUBLIC_KEYS = {
    "2026a": "495c4a818f70bc686b909854d2efc93cdb61c081ff7061423a7a309e3ef3e915",
    "2026b": "f40eb2f7e4241babeb07a7b0db7163cf2f9f7599fc40f84b7185c5559e418434",
}
SHIPPED_FILE = Path(__file__).resolve().parent / "data" / "moteurs.json"
DEFAULT_URL = "https://raw.githubusercontent.com/Slater-proj/lutin/main/src/lutin/data/moteurs.json"  # `catalogue_moteurs_url` dans la configuration le remplace ("" = pas de lecture en ligne)
MAX_SIZE = 256 * 1024
KINDS = ("openai", "ollama")  # « ollama » : seulement pour le moteur Ollama géré par Lutin
SYSTEMS = ("windows", "linux", "macos")
HARDWARE = (
    "nvidia",
    "amd",
    "intel",
    "apple",
)  # « materiel » : au moins une carte de ce fabricant est nécessaire (absent : aucune exigence)
TYPES = (
    "externe",
    "gere",
)  # « gere » : un moteur que Lutin installe et pilote lui-même (sa fiche vient du catalogue, son code reste dans Lutin)
MANAGED = ("ollama", "llamacpp")
RE_REPO = re.compile(r"^[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99}$")
REQUIRED = ("id", "nom", "genre", "description")


class CatalogueError(ValueError):
    pass


def canonical(catalogue):
    """Les octets qui sont signés : le catalogue en JSON trié, compact, en ASCII (donc identique partout)."""
    return json.dumps(catalogue, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def sign(catalogue, graine, cle):
    """L'enveloppe signée d'un catalogue (pour l'outil de signature et les tests)."""
    return {
        "catalogue": catalogue,
        "cle": cle,
        "signature": base64.b64encode(ed25519.sign(graine, canonical(catalogue))).decode("ascii"),
    }


def _text(valeur, contexte, maxi=400):
    """Un texte, ou un dictionnaire {fr, en} de textes courts."""
    textes = valeur.values() if isinstance(valeur, dict) else [valeur]
    if isinstance(valeur, dict) and not (valeur and set(valeur) <= {"fr", "en"} and "fr" in valeur):
        raise CatalogueError(f"{contexte} : texte à fournir en français (« fr »), éventuellement en anglais (« en »)")
    for t in textes:
        if not isinstance(t, str) or not t.strip() or len(t) > maxi:
            raise CatalogueError(f"{contexte} : texte vide ou trop long")


def _valid_address(adresse):
    return isinstance(adresse, str) and (
        adresse == "" or (adresse.startswith(("http://", "https://")) and " " not in adresse)
    )


def validate(catalogue):
    """Lève ErreurCatalogue au premier défaut ; renvoie le catalogue sinon. Schéma strict : un champ inconnu est refusé."""
    if not isinstance(catalogue, dict) or not isinstance(catalogue.get("moteurs"), list) or not catalogue["moteurs"]:
        raise CatalogueError("catalogue vide ou mal formé")
    if not isinstance(catalogue.get("version"), int) or isinstance(catalogue.get("version"), bool):
        raise CatalogueError("numéro de version manquant")
    inconnus = set(catalogue) - {"version", "date", "moteurs"}
    if inconnus:
        raise CatalogueError(f"champ inconnu : {sorted(inconnus)[0]}")
    autorises = set(REQUIRED) | {
        "adresse_defaut",
        "cle_requise",
        "points_forts",
        "points_faibles",
        "plateformes",
        "site",
        "remarque",
        "type",
        "depot",
        "version_testee",
        "etiquette",
        "experimental",
        "materiel",
        "docker",
    }
    vus = set()
    for m in catalogue["moteurs"]:
        if not isinstance(m, dict):
            raise CatalogueError("entrée de moteur invalide")
        for cle in REQUIRED:
            if cle not in m:
                raise CatalogueError("{} : champ « {} » manquant".format(m.get("id", "?"), cle))
        ident = m["id"]
        if m.get("type", "externe") not in TYPES:
            raise CatalogueError(f"{ident} : type inconnu")
        gere = m.get("type") == "gere"
        if (
            not isinstance(ident, str)
            or not ident.replace("-", "").replace("_", "").isalnum()
            or not ident.islower()
            or ident in vus
            or ident == "openai"
            or (ident in MANAGED) != gere
        ):
            raise CatalogueError(f"identifiant invalide, réservé ou en double : {ident!r}")
        vus.add(ident)
        if set(m) - autorises:
            raise CatalogueError(f"{ident} : champ inconnu « {sorted(set(m) - autorises)[0]} »")
        if "depot" in m and not (isinstance(m["depot"], str) and RE_REPO.match(m["depot"])):
            raise CatalogueError(f"{ident} : dépôt invalide (« propriétaire/nom »)")
        if "etiquette" in m:
            try:
                if not isinstance(m["etiquette"], str) or len(m["etiquette"]) > 60:
                    raise ValueError
                re.compile(m["etiquette"])
            except (ValueError, re.error):
                raise CatalogueError(f"{ident} : motif d'étiquette invalide")
        if "experimental" in m and not isinstance(m["experimental"], bool):
            raise CatalogueError(f"{ident} : « experimental » doit être vrai ou faux")
        if "version_testee" in m and not (isinstance(m["version_testee"], str) and 0 < len(m["version_testee"]) <= 40):
            raise CatalogueError(f"{ident} : version testée invalide")
        if m["genre"] not in KINDS or (m["genre"] == "ollama" and ident != "ollama"):
            raise CatalogueError(f"{ident} : genre inconnu")
        if not isinstance(m["nom"], str) or not m["nom"].strip() or len(m["nom"]) > 60:
            raise CatalogueError(f"{ident} : nom invalide")
        _text(m["description"], ident + " (description)")
        for liste in ("points_forts", "points_faibles"):
            if liste in m:
                if not isinstance(m[liste], list) or len(m[liste]) > 6:
                    raise CatalogueError(f"{ident} : « {liste} » doit être une courte liste")
                for t in m[liste]:
                    _text(t, f"{ident} ({liste})")
        if "remarque" in m:
            _text(m["remarque"], ident + " (remarque)")
        if not _valid_address(m.get("adresse_defaut", "")):
            raise CatalogueError(f"{ident} : adresse invalide")
        if not _valid_address(m.get("site", "")) or (m.get("site") and not m["site"].startswith("https://")):
            raise CatalogueError(f"{ident} : site invalide (https seulement)")
        if "cle_requise" in m and not isinstance(m["cle_requise"], bool):
            raise CatalogueError(f"{ident} : « cle_requise » doit être vrai ou faux")
        if "plateformes" in m and (not isinstance(m["plateformes"], list) or not set(m["plateformes"]) <= set(SYSTEMS)):
            raise CatalogueError(f"{ident} : plateformes inconnues")
        if "materiel" in m and (
            not isinstance(m["materiel"], list) or not m["materiel"] or not set(m["materiel"]) <= set(HARDWARE)
        ):
            raise CatalogueError(f"{ident} : matériel inconnu")
        if "docker" in m and not isinstance(m["docker"], bool):
            raise CatalogueError(f"{ident} : « docker » doit être vrai ou faux")
    return catalogue


def check(enveloppe):
    """Le catalogue contenu dans une enveloppe signée, après vérification de la signature puis du schéma. Lève ErreurCatalogue."""
    if not isinstance(enveloppe, dict) or set(enveloppe) != {"catalogue", "cle", "signature"}:
        raise CatalogueError("enveloppe mal formée")
    cle = PUBLIC_KEYS.get(enveloppe["cle"])
    if cle is None:
        raise CatalogueError("clé de signature inconnue")
    try:
        signature = base64.b64decode(enveloppe["signature"], validate=True)
    except (ValueError, TypeError):
        raise CatalogueError("signature illisible")
    if not ed25519.check(bytes.fromhex(cle), canonical(enveloppe["catalogue"]), signature):
        raise CatalogueError("signature invalide : catalogue modifié ou non signé par une clé de confiance")
    return validate(enveloppe["catalogue"])


def read_file(chemin):
    return check(json.loads(Path(chemin).read_text(encoding="utf-8")))


def load(cache=None, fichier=SHIPPED_FILE):
    """Le catalogue à utiliser. La copie livrée doit être valide (sinon c'est un défaut de la distribution : l'erreur remonte). `cache` : copie récupérée en ligne, prise seulement
    si elle est signée, valide et plus récente."""
    livre = read_file(fichier)
    if cache and Path(cache).is_file():
        try:
            distant = read_file(cache)
            if (distant["version"], distant.get("date", "")) > (livre["version"], livre.get("date", "")):
                return distant
        except (OSError, ValueError):  # ErreurCatalogue en est une : un cache abîmé, falsifié ou mal signé est ignoré
            pass
    return livre


def download(url, cache, http):
    """Catalogue en ligne -> cache/moteurs.json, seulement s'il est signé et valide. `http(url, entetes)` -> (statut, entetes, corps). Renvoie 'maj' | 'echec' | 'absent'."""
    if not url:
        return "absent"
    try:
        statut, _, corps = http(url, {})
    except OSError:
        return "echec"
    if statut != 200 or len(corps) > MAX_SIZE:
        return "echec"
    try:
        check(json.loads(corps.decode("utf-8")))
    except (ValueError, UnicodeDecodeError):
        return "echec"  # un catalogue modifié, mal signé ou invalide n'est jamais gardé
    cache = Path(cache)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(corps)
    return "maj"


def text(valeur):
    """Un texte du catalogue dans la langue de l'interface (le français si l'anglais manque)."""
    if isinstance(valeur, dict):
        return valeur.get(language()) or valeur["fr"]
    return valeur


def engine_card(ident, catalogue=None):
    """La fiche d'un moteur que Lutin gère lui-même (« ollama », « llamacpp ») telle que le catalogue la décrit : {description, points_forts, points_faibles, site, remarque, version_testee} dans la langue
    courante, ou None si le catalogue ne la contient pas (la page garde alors les textes écrits dans le code)."""
    try:
        for m in (catalogue or running())["moteurs"]:
            if m["id"] == ident and m.get("type") == "gere":
                v = view(m)
                v["version_testee"] = m.get("version_testee", "")
                return v
    except (OSError, ValueError):
        pass
    return None


def entry(ident, catalogue=None):
    """The entry of the catalogue with this id, whatever its type (`vue`), or None: what the card of that engine says about where it runs."""
    try:
        for m in (catalogue or running())["moteurs"]:
            if m["id"] == ident:
                return view(m)
    except (OSError, ValueError, KeyError):
        pass
    return None


def view(moteur):
    """Une entrée du catalogue prête pour la page : textes dans la langue courante."""
    return {
        "id": moteur["id"],
        "nom": moteur["nom"],
        "adresse": moteur.get("adresse_defaut", ""),
        "cle_requise": bool(moteur.get("cle_requise")),
        "site": moteur.get("site", ""),
        "description": text(moteur["description"]),
        "points_forts": [text(t) for t in moteur.get("points_forts", [])],
        "points_faibles": [text(t) for t in moteur.get("points_faibles", [])],
        "remarque": text(moteur["remarque"]) if moteur.get("remarque") else "",
        "plateformes": list(moteur.get("plateformes", SYSTEMS)),
        "experimental": bool(moteur.get("experimental")),
        "materiel": list(moteur.get("materiel", [])),
        "docker": bool(moteur.get("docker", True)),
    }


def compatibility(card, systeme, en_docker, fabricants):
    """(compatible, raison) : ce serveur peut-il tourner sur CETTE machine ? `systeme` : windows | linux | macos ; `fabricants` : les fabricants de cartes graphiques détectées.
    Une machine dont on ne connaît pas les cartes n'est pas écartée à tort : seul un fabricant CONNU et différent exclut."""
    from .i18n import t as _t

    if systeme not in card.get("plateformes", SYSTEMS):
        return False, _t("pas disponible sous {}").format(
            {"windows": "Windows", "linux": "Linux", "macos": "macOS"}.get(systeme, systeme)
        )
    if en_docker and not card.get("docker", True):
        return False, _t(
            "ne s'installe pas dans Docker (pas de carte graphique ni d'environnement Python dédié dans le conteneur)"
        )
    voulus = card.get("materiel") or []
    connus = {f for f in (fabricants or []) if f and f != "inconnu"}
    if voulus and connus and not (connus & set(voulus)):
        return False, _t("demande une carte graphique {}").format(
            " ou ".join(v.upper() if v != "apple" else "Apple" for v in voulus)
        )
    if voulus and not connus:
        return False, _t("demande une carte graphique {} (aucune carte détectée)").format(
            " ou ".join(v.upper() if v != "apple" else "Apple" for v in voulus)
        )
    return True, ""


def presets(cache=None):
    """Les serveurs externes proposés d'un clic (pas les moteurs que Lutin gère lui-même)."""
    return [view(m) for m in load(cache)["moteurs"] if m.get("type", "externe") == "externe"]


# --------------------------------------------------------------------------- lecture en ligne (au plus une par semaine, en arrière-plan)

INTERVAL_S = 7 * 24 * 3600
TRIAL = {"quand": 0.0, "actif": False}


def cache_file():
    donnees = engines.CONTEXT["donnees"]()
    return Path(donnees) / "moteurs_catalogue.json" if donnees else None


MEMORY = {"cle": None, "catalogue": None}


def running():
    """Le catalogue à utiliser maintenant (copie livrée, ou copie en ligne plus récente et bien signée). Gardé en mémoire tant que les fichiers ne changent pas (la page le demande souvent)."""
    cache = cache_file()
    try:
        cle = (
            str(cache),
            cache.stat().st_mtime_ns if cache and cache.is_file() else 0,
            SHIPPED_FILE.stat().st_mtime_ns,
            tuple(sorted(PUBLIC_KEYS.items())),
        )
    except OSError:
        cle = None
    if cle is not None and MEMORY["cle"] == cle:
        return MEMORY["catalogue"]
    c = load(cache)
    MEMORY.update(cle=cle, catalogue=c)
    return c


def in_background(url=None, http=None):
    """Va chercher le catalogue en ligne si la copie gardée a plus d'une semaine (et au plus un essai toutes les 6 h). Jamais bloquant, jamais bruyant. `url` : None = adresse par défaut, « » = désactivé."""
    cache = cache_file()
    if cache is None or TRIAL["actif"]:
        return
    try:
        if cache.is_file() and time.time() - cache.stat().st_mtime < INTERVAL_S:
            return
    except OSError:
        pass
    if time.time() - TRIAL["quand"] < 6 * 3600:
        return
    TRIAL.update(actif=True, quand=time.time())

    def travail():
        try:
            from . import updates

            download(DEFAULT_URL if url is None else url, cache, http or updates.http_get)
        except Exception:  # noqa: BLE001  (jamais bloquant : la copie livrée suffit)
            pass
        finally:
            TRIAL["actif"] = False

    threading.Thread(target=travail, daemon=True, name="catalogue-moteurs").start()
