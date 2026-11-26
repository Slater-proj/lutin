"""Vérification des modèles au lancement : y a-t-il une mise à jour d'un modèle installé, ou un meilleur modèle pour ta machine ?

Règles : jamais bloquant (thread), au plus une fois par 24 h, silencieux hors ligne, ne télécharge JAMAIS de modèle tout seul : il PROPOSE. La nouvelle version de Lutin lui-même est annoncée de la même façon (verifier_lutin).
Seules données envoyées : des requêtes GET anonymes (le catalogue, et le registre d'Ollama pour comparer des empreintes). Désactivable (réglage `verifier_maj`).
"""

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import model_catalog as cat
from . import offline, model_selection
from .i18n import t as _t

DEFAULT_CATALOGUE_URL = "https://raw.githubusercontent.com/Slater-proj/lutin/main/src/lutin/data/modeles.json"  # le catalogue de la branche principale ; `catalogue_url` dans la configuration le remplace ("" = pas de catalogue en ligne)
REPO = "Slater-proj/lutin"
REGISTRY = "https://registry.ollama.ai/v2"
INTERVAL_S = 24 * 3600
MAX_SIZE = 1_000_000
ACCEPT_MANIFEST = "application/vnd.docker.distribution.manifest.v2+json"


def http_get(url, entetes=None, delai=10, ouvrir=urllib.request.urlopen, taille_max=None):
    """(statut, en-têtes en minuscules, corps). Lève OSError si le réseau est absent. HTTPS obligatoire."""
    if not url.startswith("https://"):
        raise OSError(_t("adresse non sécurisée refusée"))
    offline.guard(url)
    from . import github as _github

    req = urllib.request.Request(
        url, headers=dict(_github.headers_for(url), **dict(entetes or {}), **{"User-Agent": "lutin"})
    )  # le compte GitHub (facultatif) lève la limite de requêtes ; il ne part que vers api.github.com
    try:
        with ouvrir(req, timeout=delai) as r:
            corps = r.read((taille_max or MAX_SIZE) + 1)
            return (
                r.status,
                dict({k.lower(): v for k, v in r.headers.items()}, **{"x-lutin-url-finale": r.geturl()}),
                corps,
            )  # l'adresse après redirections : la page des publications y met le numéro de version
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, b""


def followup_error(cause):
    """La fin d'un message « impossible de lire sur GitHub » : le conseil du compte GitHub si la cause est la limite de requêtes, sinon patienter."""
    from . import github as _github

    return _github.error_followup(cause)


def split_model_name(modele):
    """« huihui_ai/x:27b » -> (« huihui_ai », « x », « 27b ») ; « qwen3:8b » -> (« library », « qwen3 », « 8b »)."""
    nom, _, tag = modele.partition(":")
    espace, _, court = nom.rpartition("/")
    return espace or "library", court, tag or "latest"


def registry_digest(modele, http=http_get):
    """Empreinte (hexadécimale) du manifeste du modèle dans le registre, ou None (modèle inconnu, hors ligne)."""
    espace, nom, tag = split_model_name(modele)
    try:
        statut, entetes, corps = http(f"{REGISTRY}/{espace}/{nom}/manifests/{tag}", {"Accept": ACCEPT_MANIFEST})
    except OSError:
        return None
    if statut != 200:
        return None
    d = entetes.get("docker-content-digest") or "sha256:" + hashlib.sha256(corps).hexdigest()
    return d.split(":", 1)[-1]


def available_updates(installes, http=http_get):
    """Modèles installés dont le contenu a changé dans le registre (même nom, nouvelle version)."""
    sortie = []
    for nom, info in installes.items():
        local = (info.get("digest") or "").split(":", 1)[-1]
        distant = registry_digest(nom, http)
        if local and distant and local != distant:
            sortie.append(
                {
                    "cle": "maj:" + nom,
                    "type": "maj",
                    "modele": nom,
                    "raison": _t("Une version plus récente de ce modèle est disponible."),
                }
            )
    return sortie


def obsolete(catalogue, installes, ignores=()):
    """Modèles installés que le catalogue dit remplacés (`remplace_par`) par un autre qui est installé lui aussi : on propose de libérer la place. Rien n'est supprimé sans clic."""
    par_id = cat.by_id(catalogue)
    sortie = []
    for nom in installes:
        vieux = par_id.get(nom)
        nouveau = (vieux or {}).get("remplace_par")
        cle = "obsolete:" + nom
        if not nouveau or nouveau not in installes or cle in ignores:
            continue
        sortie.append(
            {
                "cle": cle,
                "type": "obsolete",
                "modele": nom,
                "remplace_par": nouveau,
                "go": vieux.get("go", 0),
                "raison": _t(
                    "{} est remplacé par {}, déjà installé : tu peux supprimer l'ancien pour libérer de la place."
                ).format(nom, nouveau),
            }
        )
    return sortie


def news(profil, catalogue, choisis, installes, ignores=()):
    """Meilleurs choix pour CETTE machine, comparés à ce que l'utilisateur a installé pour chaque rôle."""
    meilleurs = model_selection.choose(profil, catalogue)
    par_id = cat.by_id(catalogue)
    budget = profil.budget_go()
    sortie = []
    for role, ancien in (choisis or {}).items():
        if role not in meilleurs or ancien not in installes:
            continue
        nouveau = meilleurs[role]
        if nouveau is None or nouveau.id == ancien or nouveau.id in installes:
            continue
        vieux = par_id.get(ancien)
        raison = ""
        if vieux is None:
            raison = _t("Ton modèle n'est plus dans le catalogue ; celui-ci est recommandé pour ta machine.")
        elif vieux.get("remplace_par") == nouveau.id:
            raison = _t("Le modèle installé est remplacé par celui-ci.")
        elif model_selection.best_context(vieux, budget, model_selection.ram_for_experts(profil)) is None:
            raison = _t("Le modèle installé ne tient plus dans la mémoire disponible.")
        elif nouveau.modele["notes"].get(role, 0) >= vieux["notes"].get(role, 0) + 1:
            raison = _t("Mieux noté pour ce rôle ({} contre {}).").format(
                nouveau.modele["notes"][role], vieux["notes"].get(role, 0)
            )
        if not raison:
            continue
        cle = f"nouveau:{role}:{nouveau.id}"
        if cle in ignores:
            continue
        sortie.append(
            {
                "cle": cle,
                "type": "nouveau",
                "role": role,
                "modele": nouveau.id,
                "ancien": ancien,
                "phrase": nouveau.modele["phrase"],
                "go": nouveau.modele["go"],
                "raison": raison,
            }
        )
    return sortie


def download_catalogue(url, cache, http=http_get):
    """Catalogue en ligne -> cache/catalogue.json (seulement s'il est valide). Renvoie 'maj' | 'inchange' | 'echec' | 'absent'."""
    if not url:
        return "absent"
    cache = Path(cache)
    fichier, etag_f = cache / "catalogue.json", cache / "catalogue.etag"
    entetes = {}
    if fichier.is_file() and etag_f.is_file():
        entetes["If-None-Match"] = etag_f.read_text(encoding="utf-8").strip()
    try:
        statut, h, corps = http(url, entetes)
    except OSError:
        return "echec"
    if statut == 304:
        return "inchange"
    if statut != 200 or len(corps) > MAX_SIZE:
        return "echec"
    try:
        cat.validate(json.loads(corps.decode("utf-8")))
    except (ValueError, cat.CatalogError):
        return "echec"  # un catalogue invalide n'est jamais appliqué
    cache.mkdir(parents=True, exist_ok=True)
    fichier.write_bytes(corps)
    if h.get("etag"):
        etag_f.write_text(h["etag"], encoding="utf-8")
    return "maj"


def version_from_page(depot=REPO, http=http_get):
    """La dernière version d'après la page publique des publications (github.com/…/releases/latest redirige vers …/tag/vX.Y.Z), sans passer par l'API de GitHub. Lève OSError."""
    _, entetes, _ = http(f"https://github.com/{depot}/releases/latest", {"Accept": "text/html"})
    m = re.search(r"/releases/tag/v?(\d+\.\d+\.\d+[^/?#]*)$", entetes.get("x-lutin-url-finale", ""))
    return m.group(1) if m else None


RE_LABEL = re.compile(r"/releases/tag/([^/?#]+)$")


def release_from_page(depot, etiquette="", http=http_get):
    """Une publication GitHub reconstruite depuis les pages PUBLIQUES de github.com, sans l'API : {tag_name, assets: [{name, browser_download_url}]} (tailles et empreintes inconnues).
    L'API de GitHub limite à 60 requêtes par heure et par adresse (HTTP 403 ensuite : un réseau partagé, une installation répétée) ; ces pages n'ont pas cette limite. Lève OSError ou ValueError."""
    if not etiquette:
        _, entetes, _ = http(f"https://github.com/{depot}/releases/latest", {"Accept": "text/html"})
        m = RE_LABEL.search(entetes.get("x-lutin-url-finale", ""))
        if not m:
            raise ValueError(_t("Aucune publication trouvée."))
        etiquette = urllib.parse.unquote(m.group(1))
    jeton = urllib.parse.quote(etiquette, safe="")
    statut, _, corps = http(f"https://github.com/{depot}/releases/expanded_assets/{jeton}", {"Accept": "text/html"})
    if statut != 200:
        raise ValueError(f"github.com : HTTP {statut}")
    page = corps.decode("utf-8", "replace")
    noms = []
    for brut in re.findall(rf'href="/{re.escape(depot)}/releases/download/{re.escape(jeton)}/([^"?#]+)"', page):
        nom = urllib.parse.unquote(brut)
        if nom not in noms:
            noms.append(nom)
    return {
        "tag_name": etiquette,
        "assets": [
            {
                "name": n,
                "browser_download_url": f"https://github.com/{depot}/releases/download/{jeton}/{urllib.parse.quote(n)}",
            }
            for n in noms
        ],
    }


def releases_from_page(depot, motif=r".+", nombre=4, etiquette="", http=http_get):
    """Les dernières publications d'un dépôt (étiquette conforme à `motif`, la plus récente d'abord), reconstruites sans l'API de GitHub : le flux public des publications donne les étiquettes, la page
    de chacune ses fichiers. Utile quand « la dernière publication » n'est pas une version à installer (un dépôt qui publie aussi des étiquettes de maintenance). Lève ValueError si rien n'est lisible."""
    if etiquette:
        etiquettes = [etiquette]
    else:
        statut, _, corps = http(f"https://github.com/{depot}/releases.atom", {"Accept": "application/atom+xml"})
        if statut != 200:
            raise ValueError(f"github.com : HTTP {statut}")
        etiquettes = []
        for brute in re.findall(r"/releases/tag/([^\"<]+)", corps.decode("utf-8", "replace")):
            e = urllib.parse.unquote(brute)
            if re.fullmatch(motif, e) and e not in etiquettes:
                etiquettes.append(e)
        etiquettes = etiquettes[:nombre]
    publications = []
    for e in etiquettes:
        try:
            publications.append(release_from_page(depot, e, http))
        except (OSError, ValueError):
            continue
    if not publications:
        raise ValueError(_t("Aucune publication trouvée."))
    return publications


def latest_release_detail(depot=REPO, http=http_get):
    """(version sans « v », adresse de la roue, cause de l'échec) de la dernière publication. L'API de GitHub d'abord ; si elle ne répond pas (réseau d'entreprise, API bloquée),
    la page publique des publications. Sans réponse : (None, None, texte de l'erreur)."""
    erreur = ""
    try:
        statut, _, corps = http(
            f"https://api.github.com/repos/{depot}/releases/latest", {"Accept": "application/vnd.github+json"}
        )
        if statut == 200:
            d = json.loads(corps.decode("utf-8"))
            roue = next(
                (a.get("browser_download_url") for a in d.get("assets", []) if str(a.get("name", "")).endswith(".whl")),
                None,
            )
            version = str(d.get("tag_name", "")).lstrip("v") or None
            if version:
                return version, roue, ""
            erreur = _t("aucune publication trouvée")
        else:
            erreur = f"api.github.com : HTTP {statut}"
            if statut in (403, 429):
                from . import github as _github

                erreur += " — " + _github.advice()
    except (OSError, ValueError) as e:
        erreur = f"api.github.com : {e}"
    try:
        version = version_from_page(depot, http)
        if version:
            return (
                version,
                f"https://github.com/{depot}/releases/download/v{version}/lutin-{version}-py3-none-any.whl",
                "",
            )
    except OSError as e:
        erreur = f"{erreur} ; github.com : {e}"
    return None, None, erreur


def latest_release(depot=REPO, http=http_get):
    """(version sans « v », adresse de la roue) de la dernière publication GitHub ; (None, None) si le réseau ou la publication manque."""
    version, roue, _ = latest_release_detail(depot, http)
    return version, roue


class VerificationError(ValueError):
    """La roue téléchargée n'est pas celle que la publication annonce : on ne l'installe pas."""


MAX_SIZE_WHEEL = 60_000_000
PAUSES = (
    2,
    5,
    12,
)  # secondes entre les essais quand GitHub est momentanément indisponible (504, 502, 503, 429, coupure) : 4 essais en tout


def _transient_failure(statut):
    return statut >= 500 or statut == 429


def _with_retries(action, pauses=PAUSES, dormir=None):
    """`action()` -> (statut, en-têtes, corps) ; recommence quand GitHub répond par une panne passagère (5xx, 429) ou que le réseau coupe un instant. Le dernier résultat est rendu tel quel : jamais de contournement,
    seulement de la patience (la vérification de la somme reste obligatoire)."""
    for pause in (*pauses, None):
        try:
            statut, entetes, corps = action()
        except OSError:
            if pause is None:
                raise
        else:
            if not _transient_failure(statut) or pause is None:
                return statut, entetes, corps
        (dormir or time.sleep)(pause)


RE_NAME_WHEEL = re.compile(r"^lutin-[0-9A-Za-z.+_-]+-py3-none-any\.whl$")


def expected_digest(texte, nom_fichier):
    """La somme SHA-256 de `nom_fichier` dans un SHA256SUMS.txt (« <64 chiffres hexa>  nom », comme `sha256sum`), ou None si le fichier n'y figure pas."""
    for ligne in str(texte).splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", ligne)
        if m and m.group(2) == nom_fichier:
            return m.group(1).lower()
    return None


def download_verified_wheel(
    url_roue,
    dossier,
    http=http_get,
    ouvrir=urllib.request.urlopen,
    nom_valide=RE_NAME_WHEEL,
    exiger_sommes=False,
    prefixe="https://",
    pauses=PAUSES,
):
    """Télécharge la roue dans `dossier`, calcule sa somme SHA-256 pendant la lecture et la compare au SHA256SUMS.txt publié à côté. Renvoie (chemin, verifie).
    `verifie` est faux seulement quand la publication n'a pas de SHA256SUMS.txt (anciennes versions) : l'appelant le dit. Une somme qui ne correspond pas, un fichier absent de la liste ou une roue trop grosse lèvent ErreurVerification ;
    le réseau absent lève OSError. L'installation se fait ensuite depuis CE fichier : aucun octet non vérifié n'est installé."""
    nom = str(url_roue).rsplit("/", 1)[-1]
    if not str(url_roue).startswith(prefixe) or not nom_valide.match(nom):
        raise VerificationError(_t("Adresse de roue inattendue : {}").format(str(url_roue)[:120]))
    adresse_sommes = str(url_roue).rsplit("/", 1)[0] + "/SHA256SUMS.txt"
    statut, _, corps = _with_retries(
        lambda: http(adresse_sommes, delai=20), pauses
    )  # GitHub a parfois un 504 d'une minute : on patiente avant de renoncer
    attendue = None
    if statut == 200:
        attendue = expected_digest(corps.decode("utf-8", "replace"), nom)
        if attendue is None:
            raise VerificationError(_t("{} ne figure pas dans SHA256SUMS.txt : mise à jour refusée.").format(nom))
    elif (
        statut != 404 or exiger_sommes
    ):  # `exiger_sommes` : pour un programme d'un tiers, pas de somme publiée = pas de téléchargement
        if _transient_failure(statut):
            raise VerificationError(
                _t(
                    "GitHub est momentanément indisponible (HTTP {}) : la somme de contrôle de la mise à jour n'a pas pu être lue après plusieurs essais. Rien n'a été installé ; réessaie dans quelques minutes."
                ).format(statut)
            )
        raise VerificationError(_t("SHA256SUMS.txt illisible (HTTP {}) : mise à jour refusée.").format(statut))
    offline.guard(url_roue)
    requete = urllib.request.Request(url_roue, headers={"User-Agent": "lutin"})
    chemin = Path(dossier) / nom

    def lire():
        h, total = hashlib.sha256(), 0
        with ouvrir(requete, timeout=60) as r, open(chemin, "wb") as sortie:
            while True:
                bloc = r.read(1 << 16)
                if not bloc:
                    break
                total += len(bloc)
                if total > MAX_SIZE_WHEEL:
                    raise VerificationError(_t("Roue anormalement grosse : mise à jour refusée."))
                h.update(bloc)
                sortie.write(bloc)
        return h

    for pause in (
        *pauses,
        None,
    ):  # une coupure en cours de téléchargement : on recommence au début (le fichier est vérifié en entier)
        try:
            h = lire()
            break
        except OSError:
            if pause is None:
                raise
            time.sleep(pause)
    if attendue and h.hexdigest() != attendue:
        chemin.unlink(missing_ok=True)
        raise VerificationError(
            _t("La somme SHA-256 de {} ne correspond pas à celle de la publication : mise à jour refusée.").format(nom)
        )
    return chemin, bool(attendue)


def wheel_of_version(version, depot=REPO):
    """L'adresse de la roue d'une version publiée (retour arrière), ou ValueError si le numéro n'a pas la forme X.Y.Z (rien d'autre n'est jamais passé à pip)."""
    v = str(version or "").strip().lstrip("v")
    if not re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", v):
        raise ValueError(_t("Numéro de version invalide (exemple : 0.22.0)."))
    return v, f"https://github.com/{depot}/releases/download/v{v}/lutin-{v}-py3-none-any.whl"


def numbers(version):
    """(1, 2, 3) pour « 1.2.3rc4+x » ; () si illisible."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(version or ""))
    return tuple(int(x) for x in m.groups()) if m else ()


def newer(distante, locale):
    """Vrai si la version distante est strictement plus récente (jamais de retour en arrière, même si la version locale est une candidate ou illisible)."""
    return bool(numbers(distante)) and numbers(distante) > (numbers(locale) or (0, 0, 0))


def update_command():
    """La commande à donner pour se mettre à jour : dans un conteneur, c'est l'image qu'on remplace."""
    return (
        "docker compose pull && docker compose up -d"
        if os.path.exists("/.dockerenv") or os.environ.get("LUTIN_DOCKER")
        else "lutin update"
    )


def version_file(dossiers):
    return Path(dossiers["cache"]) / "lutin-version.json"


def read_version_file(chemin):
    try:
        d = json.loads(Path(chemin).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def check_lutin(dossiers, depot=REPO, http=http_get, maintenant=time.time, force=False):
    """Y a-t-il une version de Lutin plus récente ? Au plus une fois par 24 h, jamais bloquant (une seule requête GET anonyme vers l'API de GitHub), silencieux hors ligne.
    Le résultat est gardé dans cache/lutin-version.json ; la page l'affiche, rien n'est installé sans toi."""
    chemin = version_file(dossiers)
    d = read_version_file(chemin)
    if not force and maintenant() - float(d.get("date") or 0) < INTERVAL_S:
        return d
    version, _, erreur = latest_release_detail(depot, http)
    if version:
        d.update(date=maintenant(), version=version, depot=depot)
        d.pop("erreur", None)
    else:
        d["erreur"] = (
            erreur  # la page la montre (« Impossible de joindre GitHub : … ») ; la date ne bouge pas : on réessaiera
        )
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(json.dumps(d, indent=1), encoding="utf-8")
    except OSError:
        pass
    return d


def new_version(chemin, locale):
    """{version, actuelle, page, commande} si le fichier du cache annonce une version plus récente que la locale et que tu ne l'as pas ignorée ; None sinon. Jamais de réseau."""
    d = read_version_file(chemin)
    v = str(d.get("version") or "")
    if not newer(v, locale) or v == d.get("ignoree"):
        return None
    return {
        "version": v,
        "actuelle": locale,
        "page": "https://github.com/{}/releases/tag/v{}".format(d.get("depot") or REPO, v),
        "commande": update_command(),
    }


def ignore_version(chemin, version):
    """« Ignorer cette version » : plus de rappel pour elle (la suivante sera annoncée)."""
    d = read_version_file(chemin)
    d["ignoree"] = str(version)
    Path(chemin).parent.mkdir(parents=True, exist_ok=True)
    Path(chemin).write_text(json.dumps(d, indent=1), encoding="utf-8")


SCOPES = ("maj", "nouveaux", "tout")


def check(profil, cfg, dossiers, ollama, http=http_get, maintenant=time.time, force=False, portee="tout"):
    """Une vérification. Écrit cache/propositions.json et renvoie son contenu. Ne lève jamais d'exception.

    portee « maj » : seulement les mises à jour des modèles installés ; « nouveaux » : le catalogue en ligne puis les meilleurs modèles pour cette machine ; « tout » : les deux.
    Une vérification partielle garde les propositions de l'autre sorte. Seule la vérification complète automatique est limitée à une fois par 24 h."""
    if portee not in SCOPES:
        raise ValueError(_t("portée inconnue : {}").format(portee))
    cache = Path(dossiers["cache"])
    cache.mkdir(parents=True, exist_ok=True)
    etat = cache / "derniere-verification.json"
    if not force:
        try:
            if maintenant() - json.loads(etat.read_text(encoding="utf-8")).get("date", 0) < INTERVAL_S:
                return read_proposals(dossiers)
        except (OSError, ValueError):
            pass
    ancien = read_proposals(dossiers)
    resultat = {"date": maintenant(), "propositions": [], "erreurs": [], "catalogue": "absent", "portee": portee}
    hors_ligne = offline.is_active(Path(dossiers.get("config", "")) / "config.json" if dossiers.get("config") else None)
    if hors_ligne:
        resultat["erreurs"].append(
            _t(
                "mode hors ligne strict : seule la liste livrée avec Lutin est comparée, les mises à jour de modèles ne sont pas cherchées"
            )
        )
        portee_reseau = False
    else:
        portee_reseau = True
    try:
        if portee in ("nouveaux", "tout") and portee_reseau:
            url = cfg.get("catalogue_url")
            resultat["catalogue"] = download_catalogue(DEFAULT_CATALOGUE_URL if url is None else url, cache, http)
            if resultat["catalogue"] == "echec":
                resultat["erreurs"].append(_t("catalogue en ligne indisponible : copie locale utilisée"))
        catalogue = cat.load(cache / "catalogue.json")
        installes = ollama.installes()
        ignores = set(cfg.get("modeles", {}).get("ignores", []))
        nouvelles, recalcule = [], []
        if portee in ("maj", "tout") and portee_reseau:
            nouvelles += available_updates(installes, http)
            recalcule.append("maj")
        if portee in ("nouveaux", "tout"):
            nouvelles += news(profil, catalogue, cfg.get("modeles", {}).get("choisis", {}), installes, ignores)
            nouvelles += obsolete(catalogue, installes, ignores)
            recalcule += ["nouveau", "obsolete"]
        gardees = [p for p in ancien.get("propositions", []) if p.get("type") not in recalcule]
        resultat["propositions"] = [p for p in gardees + nouvelles if p["cle"] not in ignores]
    except Exception as e:  # noqa: BLE001 — la vérification ne doit jamais gêner le démarrage
        resultat["erreurs"].append(_t("vérification impossible : {}").format(e))
        resultat["propositions"] = ancien.get("propositions", [])
    try:
        (cache / "propositions.json").write_text(json.dumps(resultat, ensure_ascii=False, indent=1), encoding="utf-8")
        if portee == "tout":
            etat.write_text(json.dumps({"date": resultat["date"]}), encoding="utf-8")
    except OSError:
        pass
    return resultat


def read_proposals(dossiers):
    try:
        d = json.loads((Path(dossiers["cache"]) / "propositions.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {"propositions": [], "erreurs": [], "date": 0}
    except (OSError, ValueError):
        return {"propositions": [], "erreurs": [], "date": 0}
