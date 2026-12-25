"""Checks at start-up: is there an update of an installed model, or a better model for your machine?

Rules: never blocking (a thread), at most once per 24 h, silent offline, and NEVER downloads a model by itself: it
PROPOSES. The new version of Lutin itself is announced the same way (check_lutin).
The only data sent: anonymous GET requests (the catalogue, and the Ollama registry to compare fingerprints).
Can be turned off (setting `verifier_maj`).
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

from . import github
from . import model_catalog as cat
from . import offline, model_selection
from .i18n import t

# the catalogue of the main branch; `catalogue_url` in the configuration replaces it ("" = no online catalogue)
DEFAULT_CATALOGUE_URL = "https://raw.githubusercontent.com/Slater-proj/lutin/main/src/lutin/data/modeles.json"
REPO = "Slater-proj/lutin"
REGISTRY = "https://registry.ollama.ai/v2"
INTERVAL_S = 24 * 3600
MAX_SIZE = 1_000_000
ACCEPT_MANIFEST = "application/vnd.docker.distribution.manifest.v2+json"


def http_get(url, headers=None, timeout=10, opener=urllib.request.urlopen, taille_max=None):
    """Return (status, lower-case headers, body). Raises OSError when the network is missing. HTTPS is required."""
    if not url.startswith("https://"):
        raise OSError(t("adresse non sécurisée refusée"))
    offline.guard(url)
    req = urllib.request.Request(url, headers={"User-Agent": "lutin"})
    # the GitHub account (optional) lifts the request limit; it is only sent to api.github.com, never after a redirect
    for name, value in {**github.headers_for(url), **(headers or {})}.items():
        if name.lower() == "authorization":
            req.add_unredirected_header(name, value)
        else:
            req.add_header(name, value)
    try:
        with opener(req, timeout=timeout) as r:
            body = r.read((taille_max or MAX_SIZE) + 1)
            # the address after redirections: the releases page puts the version number in it
            return (
                r.status,
                dict({k.lower(): v for k, v in r.headers.items()}, **{"x-lutin-url-finale": r.geturl()}),
                body,
            )
    except urllib.error.HTTPError as e:
        e.close()
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, b""


def followup_error(cause):
    """The end of a message « cannot read from GitHub »: the GitHub account advice when the cause is the request limit,
    else wait.
    """
    return github.error_followup(cause)


def split_model_name(model):
    """« huihui_ai/x:27b » -> (« huihui_ai », « x », « 27b »); « qwen3:8b » -> (« library », « qwen3 », « 8b »)."""
    name, _, tag = model.partition(":")
    space, _, short = name.rpartition("/")
    return space or "library", short, tag or "latest"


def registry_digest(model, http=http_get):
    """The (hexadecimal) fingerprint of the model manifest in the registry, or None (unknown model, offline)."""
    space, name, tag = split_model_name(model)
    try:
        status, headers, body = http(f"{REGISTRY}/{space}/{name}/manifests/{tag}", {"Accept": ACCEPT_MANIFEST})
    except OSError:
        return None
    if status != 200:
        return None
    digest = headers.get("docker-content-digest") or "sha256:" + hashlib.sha256(body).hexdigest()
    return digest.split(":", 1)[-1]


def available_updates(installes, http=http_get):
    """Installed models whose content changed in the registry (same name, new version)."""
    out = []
    for nom, info in installes.items():
        local = (info.get("digest") or "").split(":", 1)[-1]
        remote = registry_digest(nom, http)
        if local and remote and local != remote:
            out.append(
                {
                    "cle": "maj:" + nom,
                    "type": "maj",
                    "modele": nom,
                    "raison": t("Une version plus récente de ce modèle est disponible."),
                }
            )
    return out


def obsolete(catalogue, installes, ignores=()):
    """Installed models that the catalogue says are replaced (`remplace_par`) by another one, also installed.

    The user is offered to free the space. Nothing is deleted without a click.
    """
    by_id = cat.by_id(catalogue)
    out = []
    for nom in installes:
        old = by_id.get(nom)
        new = (old or {}).get("remplace_par")
        cle = "obsolete:" + nom
        if not new or new not in installes or cle in ignores:
            continue
        out.append(
            {
                "cle": cle,
                "type": "obsolete",
                "modele": nom,
                "remplace_par": new,
                "go": old.get("go", 0),
                "raison": t(
                    "{} est remplacé par {}, déjà installé : tu peux supprimer l'ancien pour libérer de la place."
                ).format(nom, new),
            }
        )
    return out


def news(profil, catalogue, choisis, installes, ignores=()):
    """The best choices for THIS machine, compared with what the user installed for each role."""
    best = model_selection.choose(profil, catalogue)
    by_id = cat.by_id(catalogue)
    budget = profil.budget_go()
    out = []
    for role, old_id in (choisis or {}).items():
        if role not in best or old_id not in installes:
            continue
        new = best[role]
        if new is None or new.id == old_id or new.id in installes:
            continue
        old = by_id.get(old_id)
        reason = ""
        if old is None:
            reason = t("Ton modèle n'est plus dans le catalogue ; celui-ci est recommandé pour ta machine.")
        elif old.get("remplace_par") == new.id:
            reason = t("Le modèle installé est remplacé par celui-ci.")
        elif model_selection.best_context(old, budget, model_selection.ram_for_experts(profil)) is None:
            reason = t("Le modèle installé ne tient plus dans la mémoire disponible.")
        elif new.modele["notes"].get(role, 0) >= old["notes"].get(role, 0) + 1:
            reason = t("Mieux noté pour ce rôle ({} contre {}).").format(
                new.modele["notes"][role], old["notes"].get(role, 0)
            )
        if not reason:
            continue
        cle = f"nouveau:{role}:{new.id}"
        if cle in ignores:
            continue
        out.append(
            {
                "cle": cle,
                "type": "nouveau",
                "role": role,
                "modele": new.id,
                "ancien": old_id,
                "phrase": new.modele["phrase"],
                "go": new.modele["go"],
                "raison": reason,
            }
        )
    return out


def download_catalogue(url, cache, http=http_get):
    """Online catalogue -> cache/catalogue.json (only when it is valid). Returns 'maj' | 'inchange' | 'echec' |
    'absent'.
    """
    if not url:
        return "absent"
    cache = Path(cache)
    file, etag_file = cache / "catalogue.json", cache / "catalogue.etag"
    headers = {}
    if file.is_file() and etag_file.is_file():
        headers["If-None-Match"] = etag_file.read_text(encoding="utf-8").strip()
    try:
        status, h, body = http(url, headers)
    except OSError:
        return "echec"
    if status == 304:
        return "inchange"
    if status != 200 or len(body) > MAX_SIZE:
        return "echec"
    try:
        cat.validate(json.loads(body.decode("utf-8")))
    except (ValueError, cat.CatalogError):
        # an invalid catalogue is never applied
        return "echec"
    cache.mkdir(parents=True, exist_ok=True)
    file.write_bytes(body)
    if h.get("etag"):
        etag_file.write_text(h["etag"], encoding="utf-8")
    return "maj"


def version_from_page(depot=REPO, http=http_get):
    """The latest version from the public releases page (github.com/.../releases/latest redirects to .../tag/vX.Y.Z).

    No GitHub API involved. Raises OSError.
    """
    _, headers, _ = http(f"https://github.com/{depot}/releases/latest", {"Accept": "text/html"})
    m = re.search(r"/releases/tag/v?(\d+\.\d+\.\d+[^/?#]*)$", headers.get("x-lutin-url-finale", ""))
    return m.group(1) if m else None


RE_LABEL = re.compile(r"/releases/tag/([^/?#]+)$")


def release_from_page(depot, etiquette="", http=http_get):
    """A GitHub release rebuilt from the PUBLIC github.com pages, without the API: {tag_name, assets: [{name,
    browser_download_url}]}.

    Sizes and fingerprints are unknown. The GitHub API is limited to 60 requests per hour and per address (HTTP 403
    after that: a shared network, a repeated installation); these pages have no such limit. Raises OSError or
    ValueError.
    """
    if not etiquette:
        _, headers, _ = http(f"https://github.com/{depot}/releases/latest", {"Accept": "text/html"})
        m = RE_LABEL.search(headers.get("x-lutin-url-finale", ""))
        if not m:
            raise ValueError(t("Aucune publication trouvée."))
        etiquette = urllib.parse.unquote(m.group(1))
    token = urllib.parse.quote(etiquette, safe="")
    status, _, body = http(f"https://github.com/{depot}/releases/expanded_assets/{token}", {"Accept": "text/html"})
    if status != 200:
        raise ValueError(f"github.com : HTTP {status}")
    page = body.decode("utf-8", "replace")
    names = []
    for raw in re.findall(rf'href="/{re.escape(depot)}/releases/download/{re.escape(token)}/([^"?#]+)"', page):
        name = urllib.parse.unquote(raw)
        if name not in names:
            names.append(name)
    return {
        "tag_name": etiquette,
        "assets": [
            {
                "name": n,
                "browser_download_url": f"https://github.com/{depot}/releases/download/{token}/{urllib.parse.quote(n)}",
            }
            for n in names
        ],
    }


def releases_from_page(depot, motif=r".+", nombre=4, etiquette="", http=http_get):
    """The latest releases of a repository (tag matching `motif`, the most recent first), rebuilt without the GitHub
    API.

    The public releases feed gives the tags, and the page of each one gives its files. Useful when « the latest
    release » is not a version to install (a repository that also publishes maintenance tags). Raises ValueError when
    nothing can be read.
    """
    if etiquette:
        tags = [etiquette]
    else:
        status, _, body = http(f"https://github.com/{depot}/releases.atom", {"Accept": "application/atom+xml"})
        if status != 200:
            raise ValueError(f"github.com : HTTP {status}")
        tags = []
        for raw in re.findall(r"/releases/tag/([^\"<]+)", body.decode("utf-8", "replace")):
            tag = urllib.parse.unquote(raw)
            if re.fullmatch(motif, tag) and tag not in tags:
                tags.append(tag)
        tags = tags[:nombre]
    releases = []
    for tag in tags:
        try:
            releases.append(release_from_page(depot, tag, http))
        except (OSError, ValueError):
            continue
    if not releases:
        raise ValueError(t("Aucune publication trouvée."))
    return releases


def latest_release_detail(depot=REPO, http=http_get):
    """(version without « v », wheel address, cause of the failure) of the latest release.

    The GitHub API first; if it does not answer (company network, API blocked), the public releases page. Without an
    answer: (None, None, text of the error).
    """
    error = ""
    try:
        status, _, body = http(
            f"https://api.github.com/repos/{depot}/releases/latest", {"Accept": "application/vnd.github+json"}
        )
        if status == 200:
            data = json.loads(body.decode("utf-8"))
            wheel = next(
                (
                    a.get("browser_download_url")
                    for a in data.get("assets", [])
                    if str(a.get("name", "")).endswith(".whl")
                ),
                None,
            )
            version = str(data.get("tag_name", "")).lstrip("v") or None
            if version:
                return version, wheel, ""
            error = t("aucune publication trouvée")
        else:
            error = f"api.github.com : HTTP {status}"
            if status in (403, 429):
                error += " — " + github.advice()
    except (OSError, ValueError) as e:
        error = f"api.github.com : {e}"
    try:
        version = version_from_page(depot, http)
        if version:
            return (
                version,
                f"https://github.com/{depot}/releases/download/v{version}/lutin-{version}-py3-none-any.whl",
                "",
            )
    except OSError as e:
        error = f"{error} ; github.com : {e}"
    return None, None, error


def latest_release(depot=REPO, http=http_get):
    """(version without « v », wheel address) of the latest GitHub release; (None, None) when the network or the release
    is missing.
    """
    version, wheel, _ = latest_release_detail(depot, http)
    return version, wheel


class VerificationError(ValueError):
    """The downloaded wheel is not the one the release announces: it is not installed."""


MAX_SIZE_WHEEL = 60_000_000
# seconds between the attempts when GitHub is briefly unavailable (504, 502, 503, 429, cut): 4 attempts in all
PAUSES = (
    2,
    5,
    12,
)


def _transient_failure(status):
    """True for a temporary failure of the server (5xx or 429), which is worth another attempt."""
    return status >= 500 or status == 429


def _with_retries(action, pauses=PAUSES, sleep=None):
    """Call `action()` -> (status, headers, body), and try again on a temporary failure or a cut network.

    The last result is returned as it is: never a workaround, only patience (the checksum stays mandatory).
    """
    for pause in (*pauses, None):
        try:
            status, headers, body = action()
        except OSError:
            if pause is None:
                raise
        else:
            if not _transient_failure(status) or pause is None:
                return status, headers, body
        (sleep or time.sleep)(pause)
    return None


RE_NAME_WHEEL = re.compile(r"^lutin-[0-9A-Za-z.+_-]+-py3-none-any\.whl$")


def expected_digest(text, nom_fichier):
    """The SHA-256 sum of `nom_fichier` in a SHA256SUMS.txt (« <64 hex digits>  name », like `sha256sum`), or None when
    it is not listed.
    """
    for line in str(text).splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if m and m.group(2) == nom_fichier:
            return m.group(1).lower()
    return None


def download_verified_wheel(
    url_roue,
    dossier,
    http=http_get,
    opener=urllib.request.urlopen,
    nom_valide=RE_NAME_WHEEL,
    exiger_sommes=False,
    prefixe="https://",
    pauses=PAUSES,
):
    """Download the wheel into `dossier`, compute its SHA-256 while reading, and compare it with the SHA256SUMS.txt
    published next to it.

    Returns (path, verified). `verified` is False only when the release has no SHA256SUMS.txt (old versions): the caller
    says so. A sum that does not match, a file missing from the list, or a wheel that is too big raises
    VerificationError; no network raises OSError. The installation is then done from THIS file: no unverified byte is
    installed.
    """
    nom = str(url_roue).rsplit("/", 1)[-1]
    if not str(url_roue).startswith(prefixe) or not nom_valide.match(nom):
        raise VerificationError(t("Adresse de roue inattendue : {}").format(str(url_roue)[:120]))
    # GitHub sometimes answers 504 for a minute: wait before giving up
    sums_address = str(url_roue).rsplit("/", 1)[0] + "/SHA256SUMS.txt"
    status, _, body = _with_retries(lambda: http(sums_address, timeout=20), pauses)
    expected = None
    if status == 200:
        expected = expected_digest(body.decode("utf-8", "replace"), nom)
        if expected is None:
            raise VerificationError(t("{} ne figure pas dans SHA256SUMS.txt : mise à jour refusée.").format(nom))
    # exiger_sommes: for a third party's program, no published sum means no download
    elif status != 404 or exiger_sommes:
        if _transient_failure(status):
            raise VerificationError(
                t(
                    "GitHub est momentanément indisponible (HTTP {}) : la somme de contrôle de la mise à jour n'a pas pu être lue après plusieurs essais. Rien n'a été installé ; réessaie dans quelques minutes."
                ).format(status)
            )
        raise VerificationError(t("SHA256SUMS.txt illisible (HTTP {}) : mise à jour refusée.").format(status))
    offline.guard(url_roue)
    request = urllib.request.Request(url_roue, headers={"User-Agent": "lutin"})
    path = Path(dossier) / nom

    def read_wheel():
        hasher, total = hashlib.sha256(), 0
        with opener(request, timeout=60) as r, open(path, "wb") as out_file:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_SIZE_WHEEL:
                    raise VerificationError(t("Roue anormalement grosse : mise à jour refusée."))
                hasher.update(chunk)
                out_file.write(chunk)
        return hasher

    # a cut during the download: start again from the beginning (the whole file is verified)
    for pause in (
        *pauses,
        None,
    ):
        try:
            h = read_wheel()
            break
        except OSError:
            if pause is None:
                raise
            time.sleep(pause)
    if expected and h.hexdigest() != expected:
        path.unlink(missing_ok=True)
        raise VerificationError(
            t("La somme SHA-256 de {} ne correspond pas à celle de la publication : mise à jour refusée.").format(nom)
        )
    return path, bool(expected)


def wheel_of_version(version, depot=REPO):
    """The wheel address of a published version (for a rollback), or ValueError when the number is not X.Y.Z.

    Nothing else is ever passed to pip.
    """
    text = str(version or "").strip().lstrip("v")
    if not re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", text):
        raise ValueError(t("Numéro de version invalide (exemple : 0.22.0)."))
    return text, f"https://github.com/{depot}/releases/download/v{text}/lutin-{text}-py3-none-any.whl"


def numbers(version):
    """(1, 2, 3) for « 1.2.3rc4+x »; () when it cannot be read."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(version or ""))
    return tuple(int(x) for x in m.groups()) if m else ()


def _is_pre_release(version):
    """True for a published pre-release (3.0.0a2, 3.0.0b1, 3.0.0rc1). The build of a branch (3.0.0rc4+branch) is not one:
    who runs it chose it, and is not told that the release is out."""
    return bool(re.fullmatch(r"\d+\.\d+\.\d+(?:a|b|rc)\d+", str(version or "")))


def newer(distante, locale):
    """True when the remote version is strictly newer: a higher number, or the release of the pre-release in use.

    Never a step back, even when the local version is a candidate or cannot be read.
    """
    far, here = numbers(distante), numbers(locale) or (0, 0, 0)
    return bool(far) and (
        far > here or (far == here and _is_pre_release(locale) and not re.search(r"[a-z]", str(distante)))
    )


def update_command():
    """The command to give to update: in a container, it is the image that gets replaced."""
    return (
        "docker compose pull && docker compose up -d"
        if os.path.exists("/.dockerenv") or os.environ.get("LUTIN_DOCKER")
        else "lutin update"
    )


def version_file(folders):
    """The file where the last version check is kept (in the cache folder)."""
    return Path(folders["cache"]) / "lutin-version.json"


def read_version_file(path):
    """The content of the version file, or {} when it is missing or unreadable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def check_lutin(folders, depot=REPO, http=http_get, now=time.time, force=False):
    """Is there a newer version of Lutin? At most once per 24 h, never blocking (one anonymous GET to the GitHub API),
    silent offline.

    The result is kept in cache/lutin-version.json; the page shows it, nothing is installed without you.
    """
    path = version_file(folders)
    data = read_version_file(path)
    if not force and now() - float(data.get("date") or 0) < INTERVAL_S:
        return data
    version, _, error = latest_release_detail(depot, http)
    if version:
        data.update(date=now(), version=version, depot=depot)
        data.pop("erreur", None)
    else:
        # the page shows it (« Impossible de joindre GitHub : … »); the date does not move: it will be tried again
        data["erreur"] = error
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError:
        pass
    return data


def new_version(path, locale):
    """{version, actuelle, page, commande} when the cache file announces a version newer than the local one that you did
    not ignore; None otherwise.

    Never the network.
    """
    data = read_version_file(path)
    v = str(data.get("version") or "")
    if not newer(v, locale) or v == data.get("ignoree"):
        return None
    return {
        "version": v,
        "actuelle": locale,
        "page": "https://github.com/{}/releases/tag/v{}".format(data.get("depot") or REPO, v),
        "commande": update_command(),
    }


def ignore_version(path, version):
    """« Ignore this version »: no more reminder for it (the next one will be announced)."""
    data = read_version_file(path)
    data["ignoree"] = str(version)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=1), encoding="utf-8")


SCOPES = ("maj", "nouveaux", "tout")


def check(profil, cfg, folders, ollama, http=http_get, now=time.time, force=False, portee="tout"):
    """One check. Writes cache/propositions.json and returns its content. Never raises an exception.

    Scope « maj »: only the updates of the installed models; « nouveaux »: the online catalogue, then the best models
    for this machine; « tout »: both. A partial check keeps the proposals of the other kind. Only the automatic full
    check is limited to once per 24 h.
    """
    if portee not in SCOPES:
        raise ValueError(t("portée inconnue : {}").format(portee))
    cache = Path(folders["cache"])
    cache.mkdir(parents=True, exist_ok=True)
    state = cache / "derniere-verification.json"
    if not force:
        try:
            if now() - json.loads(state.read_text(encoding="utf-8")).get("date", 0) < INTERVAL_S:
                return read_proposals(folders)
        except (OSError, ValueError):
            pass
    previous = read_proposals(folders)
    result = {"date": now(), "propositions": [], "erreurs": [], "catalogue": "absent", "portee": portee}
    offline_mode = offline.is_active(Path(folders.get("config", "")) / "config.json" if folders.get("config") else None)
    if offline_mode:
        result["erreurs"].append(
            t(
                "mode hors ligne strict : seule la liste livrée avec Lutin est comparée, les mises à jour de modèles ne sont pas cherchées"
            )
        )
        network_scope = False
    else:
        network_scope = True
    try:
        if portee in ("nouveaux", "tout") and network_scope:
            url = cfg.get("catalogue_url")
            result["catalogue"] = download_catalogue(DEFAULT_CATALOGUE_URL if url is None else url, cache, http)
            if result["catalogue"] == "echec":
                result["erreurs"].append(t("catalogue en ligne indisponible : copie locale utilisée"))
        catalogue = cat.load(cache / "catalogue.json")
        installes = ollama.installed()
        ignores = set(cfg.get("modeles", {}).get("ignores", []))
        new_proposals, recomputed = [], []
        if portee in ("maj", "tout") and network_scope:
            new_proposals += available_updates(installes, http)
            recomputed.append("maj")
        if portee in ("nouveaux", "tout"):
            new_proposals += news(profil, catalogue, cfg.get("modeles", {}).get("choisis", {}), installes, ignores)
            new_proposals += obsolete(catalogue, installes, ignores)
            recomputed += ["nouveau", "obsolete"]
        kept = [p for p in previous.get("propositions", []) if p.get("type") not in recomputed]
        result["propositions"] = [p for p in kept + new_proposals if p["cle"] not in ignores]
    except Exception as e:  # noqa: BLE001 — the check must never slow the start-up
        result["erreurs"].append(t("vérification impossible : {}").format(e))
        result["propositions"] = previous.get("propositions", [])
    try:
        (cache / "propositions.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        if portee == "tout":
            state.write_text(json.dumps({"date": result["date"]}), encoding="utf-8")
    except OSError:
        pass
    return result


def read_proposals(folders):
    """The last saved proposals, or an empty list when there are none."""
    try:
        data = json.loads((Path(folders["cache"]) / "propositions.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"propositions": [], "erreurs": [], "date": 0}
    except (OSError, ValueError):
        return {"propositions": [], "erreurs": [], "date": 0}
