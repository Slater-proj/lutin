"""The engine catalogue: signed data, never code.

A JSON file describes the engines Lutin knows (OpenAI-compatible servers: LM Studio, vLLM, SGLang...): their usual
address, their strengths and weaknesses, a link to their site. Adding an engine that already speaks the OpenAI API is
adding ONE entry to this file, without a new Lutin release. No remote code is ever run: these are texts and addresses.

Trust: the file is signed with Ed25519 (see ed25519.py). Lutin ships TWO public keys (only one is used; the second lets
the key change without breaking existing installs). A catalogue whose signature matches no known key, or that has been
changed by a single comma, is refused.

Reading order: the copy fetched online (cache) if it is valid, signed and newer; otherwise the copy shipped with Lutin,
which is enough offline. The copy fetched online may have been written for a later version of Lutin: once its signature
is checked, what this version does not know is left out of it (`readable`), and the rest is used.
File format: {"catalogue": {...}, "cle": "<key id>", "signature": "<base 64>"}; the signature covers `canonical(catalogue)`."""

import base64
import json
import re
import threading
import time
from pathlib import Path

from . import ed25519, engines
from .i18n import language
from . import app_context as _context

# The public keys (hexadecimal). The private keys are NEVER in the repository (see docs/ENGINE_CATALOG.md for rotation).
PUBLIC_KEYS = {
    "2026a": "495c4a818f70bc686b909854d2efc93cdb61c081ff7061423a7a309e3ef3e915",
    "2026b": "f40eb2f7e4241babeb07a7b0db7163cf2f9f7599fc40f84b7185c5559e418434",
}
SHIPPED_FILE = Path(__file__).resolve().parent / "data" / "moteurs.json"
# `catalogue_moteurs_url` in the configuration replaces it ("" = no online reading)
DEFAULT_URL = "https://raw.githubusercontent.com/Slater-proj/lutin/main/src/lutin/data/moteurs.json"
MAX_SIZE = 256 * 1024
# « ollama »: only for the Ollama engine managed by Lutin
KINDS = ("openai", "ollama")
SYSTEMS = ("windows", "linux", "macos")
# « materiel »: at least one card of one of these makers is required (absent: no requirement)
HARDWARE = (
    "nvidia",
    "amd",
    "intel",
    "apple",
)
# « gere »: an engine that Lutin installs and drives itself (its card comes from the catalogue, its code stays in Lutin)
TYPES = (
    "externe",
    "gere",
)
MANAGED = ("ollama", "llamacpp")
RE_REPO = re.compile(r"^[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99}$")
REQUIRED = ("id", "nom", "genre", "description")


class CatalogueError(ValueError):
    """Raised when a catalogue is malformed, badly signed, or contains a text or an address that is not allowed."""


def canonical(catalogue):
    """The bytes that are signed: the catalogue as sorted, compact JSON in ASCII (so identical everywhere)."""
    return json.dumps(catalogue, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def sign(catalogue, graine, cle):
    """The signed envelope of a catalogue (for the signing tool and the tests)."""
    return {
        "catalogue": catalogue,
        "cle": cle,
        "signature": base64.b64encode(ed25519.sign(graine, canonical(catalogue))).decode("ascii"),
    }


def _text(value, context, maximum=400):
    """A text, or a {fr, en} dictionary of short texts."""
    texts = value.values() if isinstance(value, dict) else [value]
    if isinstance(value, dict) and not (value and set(value) <= {"fr", "en"} and "fr" in value):
        raise CatalogueError(f"{context} : texte à fournir en français (« fr »), éventuellement en anglais (« en »)")
    for item in texts:
        if not isinstance(item, str) or not item.strip() or len(item) > maximum:
            raise CatalogueError(f"{context} : texte vide ou trop long")


def _valid_address(address):
    return isinstance(address, str) and (
        address == "" or (address.startswith(("http://", "https://")) and " " not in address)
    )


FIELDS = set(REQUIRED) | {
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


def _check_engine(item):
    """Raises CatalogueError at the first defect of an entry."""
    if not isinstance(item, dict):
        raise CatalogueError("entrée de moteur invalide")
    for field in REQUIRED:
        if field not in item:
            raise CatalogueError("{} : champ « {} » manquant".format(item.get("id", "?"), field))
    ident = item["id"]
    if item.get("type", "externe") not in TYPES:
        raise CatalogueError(f"{ident} : type inconnu")
    managed = item.get("type") == "gere"
    if (
        not isinstance(ident, str)
        or not ident.replace("-", "").replace("_", "").isalnum()
        or not ident.islower()
        or ident == "openai"
        or (ident in MANAGED) != managed
    ):
        raise CatalogueError(f"identifiant invalide, réservé ou en double : {ident!r}")
    if set(item) - FIELDS:
        raise CatalogueError(f"{ident} : champ inconnu « {sorted(set(item) - FIELDS)[0]} »")
    if "depot" in item and not (isinstance(item["depot"], str) and RE_REPO.match(item["depot"])):
        raise CatalogueError(f"{ident} : dépôt invalide (« propriétaire/nom »)")
    if "etiquette" in item:
        try:
            if not isinstance(item["etiquette"], str) or len(item["etiquette"]) > 60:
                raise ValueError
            re.compile(item["etiquette"])
        except (ValueError, re.error):
            raise CatalogueError(f"{ident} : motif d'étiquette invalide") from None
    if "experimental" in item and not isinstance(item["experimental"], bool):
        raise CatalogueError(f"{ident} : « experimental » doit être vrai ou faux")
    if "version_testee" in item and not (
        isinstance(item["version_testee"], str) and 0 < len(item["version_testee"]) <= 40
    ):
        raise CatalogueError(f"{ident} : version testée invalide")
    if item["genre"] not in KINDS or (item["genre"] == "ollama" and ident != "ollama"):
        raise CatalogueError(f"{ident} : genre inconnu")
    if not isinstance(item["nom"], str) or not item["nom"].strip() or len(item["nom"]) > 60:
        raise CatalogueError(f"{ident} : nom invalide")
    _text(item["description"], ident + " (description)")
    for field_name in ("points_forts", "points_faibles"):
        if field_name in item:
            if not isinstance(item[field_name], list) or len(item[field_name]) > 6:
                raise CatalogueError(f"{ident} : « {field_name} » doit être une courte liste")
            for text_item in item[field_name]:
                _text(text_item, f"{ident} ({field_name})")
    if "remarque" in item:
        _text(item["remarque"], ident + " (remarque)")
    if not _valid_address(item.get("adresse_defaut", "")):
        raise CatalogueError(f"{ident} : adresse invalide")
    if not _valid_address(item.get("site", "")) or (item.get("site") and not item["site"].startswith("https://")):
        raise CatalogueError(f"{ident} : site invalide (https seulement)")
    if "cle_requise" in item and not isinstance(item["cle_requise"], bool):
        raise CatalogueError(f"{ident} : « cle_requise » doit être vrai ou faux")
    if "plateformes" in item and (
        not isinstance(item["plateformes"], list) or not set(item["plateformes"]) <= set(SYSTEMS)
    ):
        raise CatalogueError(f"{ident} : plateformes inconnues")
    if "materiel" in item and (
        not isinstance(item["materiel"], list) or not item["materiel"] or not set(item["materiel"]) <= set(HARDWARE)
    ):
        raise CatalogueError(f"{ident} : matériel inconnu")
    if "docker" in item and not isinstance(item["docker"], bool):
        raise CatalogueError(f"{ident} : « docker » doit être vrai ou faux")


def _check_frame(catalogue):
    """What holds the entries: a list of engines and a version."""
    if not isinstance(catalogue, dict) or not isinstance(catalogue.get("moteurs"), list) or not catalogue["moteurs"]:
        raise CatalogueError("catalogue vide ou mal formé")
    if not isinstance(catalogue.get("version"), int) or isinstance(catalogue.get("version"), bool):
        raise CatalogueError("numéro de version manquant")


def validate(catalogue):
    """Raises CatalogueError at the first defect; returns the catalogue otherwise. The schema is strict:
    an unknown field is refused."""
    _check_frame(catalogue)
    unknown = set(catalogue) - {"version", "date", "moteurs"}
    if unknown:
        raise CatalogueError(f"champ inconnu : {sorted(unknown)[0]}")
    seen = set()
    for item in catalogue["moteurs"]:
        _check_engine(item)
        if item["id"] in seen:
            raise CatalogueError("identifiant invalide, réservé ou en double : {!r}".format(item["id"]))
        seen.add(item["id"])
    return catalogue


def _known_languages(value):
    """A text in several languages without those the interface does not have; any other value as it is."""
    if isinstance(value, dict):
        return {language: words for language, words in value.items() if language in ("fr", "en")}
    return [_known_languages(one) for one in value] if isinstance(value, list) else value


def readable(catalogue):
    """The part of a well signed online catalogue this version of Lutin understands: an unknown field is dropped, an
    entry it cannot use is left out. CatalogueError when nothing is left."""
    _check_frame(catalogue)
    kept = {}
    for item in catalogue["moteurs"]:
        try:
            known = {field: _known_languages(value) for field, value in item.items() if field in FIELDS}
            for field, values in (("plateformes", SYSTEMS), ("materiel", HARDWARE)):
                if isinstance(known.get(field), list):
                    known[field] = [one for one in known[field] if one in values]
            _check_engine(known)
        except (CatalogueError, TypeError, KeyError, AttributeError):
            continue
        kept.setdefault(known["id"], known)
    if not kept:
        raise CatalogueError("aucun moteur lisible par cette version de Lutin")
    return {"version": catalogue["version"], "date": catalogue.get("date", ""), "moteurs": list(kept.values())}


def check(enveloppe, schema=validate):
    """The catalogue held in a signed envelope, after checking the signature, then the schema (`validate`, or `readable`
    for a copy fetched online). Raises CatalogueError."""
    if not isinstance(enveloppe, dict) or set(enveloppe) != {"catalogue", "cle", "signature"}:
        raise CatalogueError("enveloppe mal formée")
    key = PUBLIC_KEYS.get(enveloppe["cle"])
    if key is None:
        raise CatalogueError("clé de signature inconnue")
    try:
        signature = base64.b64decode(enveloppe["signature"], validate=True)
    except (ValueError, TypeError):
        raise CatalogueError("signature illisible") from None
    if not ed25519.check(bytes.fromhex(key), canonical(enveloppe["catalogue"]), signature):
        raise CatalogueError("signature invalide : catalogue modifié ou non signé par une clé de confiance")
    return schema(enveloppe["catalogue"])


def read_file(path, schema=validate):
    """The checked catalogue of a signed file on disk."""
    return check(json.loads(Path(path).read_text(encoding="utf-8")), schema)


def load(cache=None, fichier=SHIPPED_FILE):
    """The catalogue to use. The shipped copy must be valid (otherwise it is a defect of the distribution: the error
    is raised). `cache`: the copy fetched online, taken only if it is signed, valid and newer."""
    shipped = read_file(fichier)
    if cache and Path(cache).is_file():
        try:
            remote = read_file(cache, readable)
            if (remote["version"], remote.get("date", "")) > (shipped["version"], shipped.get("date", "")):
                return remote
        except (OSError, ValueError):  # CatalogueError is one: a damaged, forged or badly signed cache is ignored
            pass
    return shipped


def download(url, cache, http):
    """Online catalogue -> cache/moteurs.json, only if it is signed and valid.

    `http(url, headers)` returns (status, headers, body). Returns 'maj' (updated), 'echec' (failed) or 'absent'."""
    if not url:
        return "absent"
    try:
        status, _, body = http(url, {})
    except OSError:
        return "echec"
    if status != 200 or len(body) > MAX_SIZE:
        return "echec"
    try:
        check(json.loads(body.decode("utf-8")), readable)
    except (ValueError, UnicodeDecodeError):
        # a catalogue that is changed, badly signed or invalid is never kept
        return "echec"
    cache = Path(cache)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(body)
    return "maj"


def text(value):
    """A catalogue text in the interface language (French when the English one is missing)."""
    if isinstance(value, dict):
        return value.get(language()) or value["fr"]
    return value


def engine_card(ident, catalogue=None):
    """The card of an engine that Lutin manages itself ("ollama", "llamacpp"), as the catalogue describes it:
    {description, points_forts, points_faibles, site, remarque, version_testee} in the current language, or None if
    the catalogue does not hold it (the page then keeps the texts written in the code)."""
    try:
        for item in (catalogue or running())["moteurs"]:
            if item["id"] == ident and item.get("type") == "gere":
                card = view(item)
                card["version_testee"] = item.get("version_testee", "")
                return card
    except (OSError, ValueError):
        pass
    return None


def entry(ident, catalogue=None):
    """The catalogue entry with this id, whatever its type, or None: what the card of that engine says about where
    it runs (`view` form)."""
    try:
        for item in (catalogue or running())["moteurs"]:
            if item["id"] == ident:
                return view(item)
    except (OSError, ValueError, KeyError):
        pass
    return None


def view(moteur):
    """A catalogue entry, ready for the page: texts in the current language."""
    return {
        "id": moteur["id"],
        "nom": moteur["nom"],
        "adresse": moteur.get("adresse_defaut", ""),
        "cle_requise": bool(moteur.get("cle_requise")),
        "site": moteur.get("site", ""),
        "description": text(moteur["description"]),
        "points_forts": [text(item) for item in moteur.get("points_forts", [])],
        "points_faibles": [text(item) for item in moteur.get("points_faibles", [])],
        "remarque": text(moteur["remarque"]) if moteur.get("remarque") else "",
        "plateformes": list(moteur.get("plateformes", SYSTEMS)),
        "experimental": bool(moteur.get("experimental")),
        "materiel": list(moteur.get("materiel", [])),
        "docker": bool(moteur.get("docker", True)),
    }


def compatibility(card, systeme, en_docker, fabricants):
    """(compatible, reason): can this server run on THIS machine? `systeme`: windows | linux | macos;
    `fabricants`: the makers of the graphics cards detected.

    A machine whose cards are unknown is not excluded by mistake: only a KNOWN and different maker excludes it."""
    from .i18n import t

    if systeme not in card.get("plateformes", SYSTEMS):
        return False, t("pas disponible sous {}").format(
            {"windows": "Windows", "linux": "Linux", "macos": "macOS"}.get(systeme, systeme)
        )
    if en_docker and not card.get("docker", True):
        return False, t(
            "ne s'installe pas dans Docker (pas de carte graphique ni d'environnement Python dédié dans le conteneur)"
        )
    wanted = card.get("materiel") or []
    known = {f for f in (fabricants or []) if f and f != "inconnu"}
    if wanted and known and not (known & set(wanted)):
        return False, t("demande une carte graphique {}").format(
            " ou ".join(v.upper() if v != "apple" else "Apple" for v in wanted)
        )
    if wanted and not known:
        return False, t("demande une carte graphique {} (aucune carte détectée)").format(
            " ou ".join(v.upper() if v != "apple" else "Apple" for v in wanted)
        )
    return True, ""


def presets(cache=None):
    """The external servers offered with one click (not the engines Lutin manages itself)."""
    return [view(item) for item in load(cache)["moteurs"] if item.get("type", "externe") == "externe"]


# --------------------------------------------------------------------------- reading online (at most once a week, in the background)

INTERVAL_S = 7 * 24 * 3600
TRIAL = {"quand": 0.0, "actif": False}


def cache_file():
    """Where the copy fetched online is kept, or None when the data folder is not set."""
    data = engines.CONTEXT["donnees"]()
    return Path(data) / "moteurs_catalogue.json" if data else None


MEMORY = {"cle": None, "catalogue": None}


def running():
    """The catalogue to use now (the shipped copy, or a newer and well signed copy fetched online).

    Kept in memory while the files do not change (the page asks for it often)."""
    cache = cache_file()
    try:
        stamp = (
            str(cache),
            cache.stat().st_mtime_ns if cache and cache.is_file() else 0,
            SHIPPED_FILE.stat().st_mtime_ns,
            tuple(sorted(PUBLIC_KEYS.items())),
        )
    except OSError:
        stamp = None
    if stamp is not None and MEMORY["cle"] == stamp:
        return MEMORY["catalogue"]
    catalogue = load(cache)
    MEMORY.update(cle=stamp, catalogue=catalogue)
    return catalogue


def in_background(url=None, http=None):
    """Fetches the catalogue online if the kept copy is more than a week old (at most one try every 6 h).

    Never blocking, never noisy. `url`: None = the default address, "" = disabled."""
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

    def work():
        try:
            from . import updates

            download(DEFAULT_URL if url is None else url, cache, http or updates.http_get)
        except Exception:  # noqa: BLE001 (never blocking: the shipped copy is enough)
            pass
        finally:
            TRIAL["actif"] = False

    threading.Thread(target=work, daemon=True, name="catalogue-moteurs").start()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, MEMORY, TRIAL, initial=True)
