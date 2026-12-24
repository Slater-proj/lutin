"""Third-party skills: find, examine, install and update the skills published on GitHub (SKILL.md format, the open
standard agentskills.io).

A skill is a folder with a `SKILL.md` (a `name` and `description` header, then the instructions) and, sometimes,
`scripts/`, `references/`, `assets/`. Lutin already reads `.claude/skills/<name>/SKILL.md` of a working folder: it
lists the name and the description, and the model opens the file when the subject comes up. This module adds what was
missing: a search, an honest card, the installation and the updates.

Security principles (a skill is a TEXT that the model follows, not only code): - nothing is installed without a
click, from a repository and a precise state shown; nothing is ever run at installation; - the card analyses the text
and the scripts (download piped to a shell, hidden instructions, instruction injection, reading secrets...) and says
so; a « dangerous » skill is only installed when you confirm; - a missing licence is said and also needs a
confirmation; the scripts are never started on their own (Lutin's executor asks for approval at each command); -
Lutin only removes or updates what it installed itself (a `.lutin-skill.json` file in the skill folder); - the names
and paths coming from GitHub are validated (no `..`, no symbolic link, bounded sizes). Everything goes through
`http(url, headers) -> (status, headers, body)`: testable without the network. The API requests carry the GitHub
account of the user if one was given (see github.py).
"""

import concurrent.futures
import json
import re
import shutil
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

from . import github, updates, claude_project
from . import invisible_text, skill_quarantine, storage
from .i18n import t
from . import app_context as _context

# public repositories of skills, offered at the start; the user can add others
DEFAULT_SOURCES = (
    ("anthropics/skills", "Anthropic (officiel)"),
    ("alirezarezvani/claude-skills", "Communauté : skills par métier"),
    ("vercel-labs/skills", "Vercel : recherche de skills"),
)
RE_SEGMENT = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
RE_SAFE_NAME = re.compile(r"[^a-z0-9._-]+")
PATH_SKILLS = ".claude/skills"
# where the agents keep their skills; the order is the preference when the same skill is copied into several
FOLDERS_AGENTS = (
    ".claude",
    ".agents",
    ".codex",
    ".cursor",
    ".opencode",
    ".gemini",
    ".github",
)
SIGNATURE = ".lutin-skill.json"
# a skill is a folder of text: beyond these limits, it is not a skill
MAX_FICHIERS, MAX_OCTET_FICHIER, MAX_OCTETS = (
    200,
    900_000,
    8_000_000,
)
CACHE_TTL_S = 600
MAX_SIZE_TREE = 12_000_000  # the tree of a repository with hundreds of skills weighs several MB of JSON


def default_http(url, headers=None):
    """The HTTP function used when none is given: 30 s timeout, a larger size limit for the trees."""
    return updates.http_get(url, headers, timeout=30, taille_max=MAX_SIZE_TREE)


PER_PAGE = 20
HEAVY_TOKENS = 3500  # beyond this, a small model loses the thread: the card says so
CACHE = {}
LOCK = threading.Lock()
INDEXING = {}  # repository -> {fait, total, fini, erreur}: the keys stay in French, the API reads them


# ------------------------------------------------------------------ GitHub
def read_repo(texte):
    """(owner, repository) from « owner/repository » or a github.com address. Raises ValueError otherwise."""
    text = str(texte or "").strip().rstrip("/")
    text = re.sub(r"^(https?://)?(www\.)?github\.com/", "", text)
    text = re.sub(r"\.git$", "", text)
    parts = text.split("/")
    if (
        len(parts) < 2
        or not RE_SEGMENT.match(parts[0])
        or not RE_SEGMENT.match(parts[1])
        or parts[0].startswith(".")
        or parts[1] in (".", "..")
    ):
        raise ValueError(t("Écris un dépôt GitHub sous la forme « propriétaire/dépôt » (ou colle son adresse)."))
    return parts[0], parts[1]


def _read_json(url, http):
    """GET a GitHub API address and return its JSON, cached for CACHE_TTL_S. Raises ValueError with a message for the
    user.
    """
    http = http or default_http
    guard = CACHE.get(url)
    if guard and time.time() - guard[0] < CACHE_TTL_S:
        return guard[1]
    try:
        status, headers, body = http(url, {"Accept": "application/vnd.github+json"})
    except OSError as e:
        raise ValueError(t("GitHub ne répond pas ({}). Vérifie ta connexion.").format(str(e)[:80])) from None
    if github.limit_reached(status, headers):
        raise github.limit_error(headers)
    if status == 404:
        raise ValueError(t("Dépôt introuvable sur GitHub (ou privé)."))
    if status == 401:
        raise ValueError(
            t("GitHub refuse ton jeton (expiré ou mal copié) : corrige-le dans Réglages › Général › Compte GitHub.")
        )
    if status != 200:
        raise ValueError(t("GitHub a répondu une erreur (HTTP {}). Réessaie dans quelques minutes.").format(status))
    try:
        value = json.loads(body.decode("utf-8"))
    except ValueError:
        raise ValueError(t("Réponse illisible de GitHub.")) from None
    CACHE[url] = (time.time(), value)
    return value


def _text(depot, path, http, limit=MAX_OCTET_FICHIER):
    """The content of a file of the repository (raw.githubusercontent.com, outside the API limit).

    None when it is too big; ValueError when it cannot be read.
    """
    http = http or default_http
    owner, repo = read_repo(depot)
    url = "https://raw.githubusercontent.com/{}/{}/HEAD/{}".format(
        owner, repo, "/".join(urllib.parse.quote(s) for s in path.split("/"))
    )
    try:
        status, headers, body = http(url, {})
    except OSError as e:
        raise ValueError(t("GitHub ne répond pas ({}). Vérifie ta connexion.").format(str(e)[:80])) from None
    if github.limit_reached(status, headers) or status == 429:
        raise github.limit_error(headers)
    if status != 200:
        raise ValueError(t("Fichier introuvable dans le dépôt : {}").format(path[:80]))
    return None if len(body) > limit else body


def tree(depot, http=None):
    """The whole tree of the repository in ONE request: {sha, tronque, entrees: [{path, type, sha, size, mode}]}."""
    owner, repo = read_repo(depot)
    data = _read_json(f"https://api.github.com/repos/{owner}/{repo}/git/trees/HEAD?recursive=1", http)
    return {
        "sha": str(data.get("sha", "")),
        "tronque": bool(data.get("truncated")),
        "entrees": [e for e in data.get("tree", []) if isinstance(e, dict)],
    }


def search_repos(q, http=None):
    """Repositories of skills on GitHub (search by topic), the most followed first: [{depot, etoiles, description,
    maj}].
    """
    q = " ".join(str(q or "").split())[:60]
    query = (q + " " if q else "") + "(topic:agent-skills OR topic:claude-skills OR topic:claude-code-skills)"
    data = _read_json(
        "https://api.github.com/search/repositories?"
        + urllib.parse.urlencode({"q": query, "sort": "stars", "order": "desc", "per_page": "20"}),
        http,
    )
    return [
        {
            "depot": e.get("full_name", ""),
            "etoiles": int(e.get("stargazers_count") or 0),
            "description": str(e.get("description") or "")[:200],
            "maj": str(e.get("pushed_at") or "")[:10],
        }
        for e in data.get("items", [])
        if RE_SEGMENT.match(str(e.get("full_name", "")).split("/")[0] or "")
    ]


# lists of links to repositories of skills
LISTS_COMMUNITY = (
    "VoltAgent/awesome-agent-skills",
    "travisvn/awesome-claude-skills",
)
RE_LINK_REPO = re.compile(
    r"https?://(?:www\.)?github\.com/([A-Za-z0-9][A-Za-z0-9_.-]{0,38})/([A-Za-z0-9_][A-Za-z0-9_.-]{0,99})(?=[/)#\s\"'>\]]|$)"
)
RE_LINK_DIRECTORY = re.compile(
    r"https?://officialskills\.sh/([A-Za-z0-9][A-Za-z0-9_.-]{0,38})/([A-Za-z0-9_][A-Za-z0-9_.-]{0,99})/"
)
# GitHub pages that are not repositories (organisations, topics, settings...)
NOT_REPOS = {
    "orgs",
    "topics",
    "features",
    "sponsors",
    "marketplace",
    "settings",
    "apps",
    "about",
    "pricing",
    "search",
    "login",
    "collections",
    "trending",
    "explore",
}


def listed_repos(q="", http=None):
    """The GitHub repositories quoted by the community lists of skills (links found in their README), the most quoted
    first.

    Returns [{depot, citations}], filtered by the word searched; the lists themselves are left out.
    """
    counts = {}
    for source_list in LISTS_COMMUNITY:
        try:
            text = (_text(source_list, "README.md", http, 4_000_000) or b"").decode("utf-8", "replace")
        except ValueError:
            continue  # a list that cannot be read does not stop the others
        for owner, name in RE_LINK_REPO.findall(text) + RE_LINK_DIRECTORY.findall(text):
            name = re.sub(r"\.git$", "", name)
            if (
                owner.lower() in NOT_REPOS
                or owner.startswith(".")
                or name in ("blob", "tree", "issues", "pull", "releases", "wiki", "actions")
                or f"{owner}/{name}" in LISTS_COMMUNITY
            ):
                continue
            counts[f"{owner}/{name}"] = counts.get(f"{owner}/{name}", 0) + 1
    words = [m for m in str(q or "").lower().split() if m]
    out = [{"depot": d, "citations": n} for d, n in counts.items() if all(m in d.lower() for m in words)]
    if not out and not counts:
        raise ValueError(
            t("Les listes communautaires de skills ne se lisent pas pour l'instant. Réessaie dans quelques minutes.")
        )
    return sorted(out, key=lambda x: (-x["citations"], x["depot"]))[:120]


# ------------------------------------------------------------------ the directory of skills
# skills.sh (Vercel) ranks the skills published on GitHub by how many times they were installed. Its documented API asks for a
# Vercel account; the search the official `skills` command itself uses (`/api/search`) does not, and it is the only thing read
# here, on the person's request. What comes back is a name, a repository and a count: the files are never read from there, they
# are read from the repository by the card, which keeps every check.
DIRECTORY = "https://skills.sh/api/search"
DIRECTORY_PAGE = "https://skills.sh/"
DIRECTORY_MAX = 50
DIRECTORY_MIN_WORDS = 2  # characters: the directory itself refuses a shorter search


def directory_search(q, http=None, limit=30):
    """The skills of the skills.sh directory that match `q`, in its order (the most installed and the best match first):
    [{depot, skill, nom, installs}], at most `limit`.

    Only the skills published in a GitHub repository are kept (the directory also lists some published on websites), and only
    what has the shape of a repository and a folder name. Nothing is sent but the words searched, and the GitHub account is
    never sent there (see github.headers_for). Raises ValueError with a message for the person.
    """
    q = " ".join(str(q or "").split())[:100]
    if len(q) < DIRECTORY_MIN_WORDS:
        raise ValueError(t("Écris au moins deux lettres pour chercher dans l'annuaire."))
    limit = max(1, min(int(limit), DIRECTORY_MAX))
    url = DIRECTORY + "?" + urllib.parse.urlencode({"q": q, "limit": str(limit)})
    cached = CACHE.get(url)
    if cached and time.time() - cached[0] < CACHE_TTL_S:
        return cached[1]
    http = http or default_http
    try:
        status, _headers, body = http(url, {"Accept": "application/json"})
    except OSError as e:
        raise ValueError(
            t("L'annuaire des skills ne répond pas ({}). Vérifie ta connexion.").format(str(e)[:80])
        ) from None
    if status == 429:
        raise ValueError(t("L'annuaire des skills reçoit trop de demandes. Réessaie dans une minute."))
    if status != 200:
        raise ValueError(t("L'annuaire des skills a répondu une erreur (HTTP {}). Réessaie plus tard.").format(status))
    try:
        items = json.loads(body.decode("utf-8")).get("skills", [])
    except (ValueError, AttributeError):
        raise ValueError(t("Réponse illisible de l'annuaire des skills.")) from None
    out, seen = [], set()
    for item in items if isinstance(items, list) else []:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("source"), str)
            or not isinstance(item.get("skillId"), str)
        ):
            continue
        parts = item["source"].split("/")
        if len(parts) != 2 or not all(RE_SEGMENT.match(part) for part in parts) or parts[0].startswith("."):
            continue
        skill = item["skillId"]
        if not RE_SEGMENT.match(skill) or (item["source"].lower(), skill) in seen:
            continue
        seen.add((item["source"].lower(), skill))
        installs = item.get("installs")
        name = " ".join(str(item.get("name") or "").split())[:80] or skill
        out.append(
            {
                "depot": item["source"],
                "skill": skill,
                "nom": name,
                "installs": installs
                if isinstance(installs, int) and not isinstance(installs, bool) and installs > 0
                else 0,
            }
        )
        if len(out) >= limit:
            break
    CACHE[url] = (time.time(), out)
    return out


def resolve_skill_dir(depot, skill, http=None):
    """The folder of a repository where the skill named `skill` is (what the directory gives is a name, the card needs a folder).

    The tree of the repository is read (one request, kept a few minutes). The least nested folder of that name wins.
    Raises ValueError when the repository has no such skill any more.
    """
    listed, _cut = skills_of_repo(depot, http)
    found = [s for s in listed if s["nom"] == skill or s["dir"].rsplit("/", 1)[-1] == skill]
    if not found:
        raise ValueError(t("Cette skill n'est plus dans son dépôt (renommée ou retirée). Cherche-la dans les sources."))
    return sorted(found, key=lambda s: (s["dir"].count("/"), s["dir"]))[0]["dir"]


# ------------------------------------------------------------------ the content of a repository
def _cache_folder(folders=None):
    """The folder of the per-repository skill indexes (in the data folder)."""
    from . import core as _m

    return (folders or {}).get("donnees", _m.DATA) / "cache" / "skills_tiers"


def skills_of_repo(depot, http=None):
    """The skills of a repository, from its tree: [{dir, nom, sha, fichiers, octets, scripts}], and whether the tree was
    cut.

    Hidden folders (.gemini, .github...) are ignored: they are copies or tools, not skills.
    """
    a = tree(depot, http)
    entries = a["entrees"]
    dirs_sha = {e["path"]: e.get("sha", "") for e in entries if e.get("type") == "tree"}
    out, cache = [], {}
    for e in entries:
        if e.get("type") != "blob" or not (e["path"] == "SKILL.md" or e["path"].endswith("/SKILL.md")):
            continue
        folder = e["path"].rsplit("/", 1)[0] if "/" in e["path"] else ""
        segments = [x for x in folder.split("/") if x]
        if "node_modules" in segments:
            continue
        # a hidden folder: only the agents' own ones (« .claude/skills/x »), and never a second copy
        # of a skill seen elsewhere
        if any(x.startswith(".") for x in segments):
            if segments[0] not in FOLDERS_AGENTS or len(segments) < 3 or segments[1] != "skills":
                continue
            cache[folder] = segments[-1]
            continue
        prefix = folder + "/" if folder else ""
        files = [
            x
            for x in entries
            if x.get("type") == "blob"
            and x["path"].startswith(prefix)
            and not any(seg.startswith(".") for seg in x["path"][len(prefix) :].split("/"))
        ]
        out.append(
            {
                "dir": folder,
                "nom": folder.rsplit("/", 1)[-1] if folder else depot.split("/")[1],
                "sha": dirs_sha.get(folder, a["sha"]),
                "fichiers": len(files),
                "octets": sum(int(x.get("size") or 0) for x in files),
                "scripts": any(x["path"][len(prefix) :].startswith("scripts/") for x in files),
            }
        )
    seen = {s["nom"] for s in out}
    for folder in sorted(cache, key=lambda d: (FOLDERS_AGENTS.index(d.split("/")[0]), d)):
        # the same card is already in the repository (or in a preferred agent folder): one more copy is
        # not another skill
        if cache[folder] in seen:
            continue
        seen.add(cache[folder])
        prefix = folder + "/"
        files = [x for x in entries if x.get("type") == "blob" and x["path"].startswith(prefix)]
        out.append(
            {
                "dir": folder,
                "nom": cache[folder],
                "sha": dirs_sha.get(folder, a["sha"]),
                "fichiers": len(files),
                "octets": sum(int(x.get("size") or 0) for x in files),
                "scripts": any(x["path"][len(prefix) :].startswith("scripts/") for x in files),
            }
        )
    return sorted(out, key=lambda s: s["dir"]), a["tronque"]


def _skill_header(text):
    """The name, description and licence of a SKILL.md (its frontmatter), cut to short sizes."""
    f = claude_project.frontmatter(text[:6000])
    return {
        "nom": str(f.get("name") or ""),
        "description": " ".join(str(f.get("description") or "").split())[:400],
        "licence": str(f.get("license") or "")[:120],
    }


def _file_index(depot, folders=None):
    """The file of the saved index of a repository."""
    owner, repo = read_repo(depot)
    return _cache_folder(folders) / f"{owner}__{repo}.json"


def _read_index(depot, folders=None):
    """The saved index of a repository, or {} when there is none."""
    data = storage.read_json(_file_index(depot, folders), {})
    return data if isinstance(data, dict) else {}


def descriptions(depot, skills, http=None, folders=None, travailleurs=6):
    """Complete `skills` with their description and licence (read from their SKILL.md, kept on disk while the skill does
    not change).

    Returns the enriched skills; an unreadable file stops nothing.
    """
    index = _read_index(depot, folders)
    known = index.get("skills", {})
    to_read = [s for s in skills if known.get(s["dir"], {}).get("sha") != s["sha"]]

    def read_one(s):
        try:
            text = _text(depot, (s["dir"] + "/" if s["dir"] else "") + "SKILL.md", http)
            return s, _skill_header((text or b"").decode("utf-8", "replace"))
        except ValueError as e:
            return s, {"_erreur": str(e)}

    if to_read:
        with concurrent.futures.ThreadPoolExecutor(max_workers=travailleurs) as pool:
            results = list(pool.map(read_one, to_read))
        limit = next((r["_erreur"] for _, r in results if r.get("_erreur") and "GitHub limite" in r["_erreur"]), "")
        for s, r in results:
            if "_erreur" not in r:
                known[s["dir"]] = dict(r, sha=s["sha"])
        try:
            _file_index(depot, folders).parent.mkdir(parents=True, exist_ok=True)
            storage.write_atomic(_file_index(depot, folders), json.dumps({"skills": known}, ensure_ascii=False))
        except OSError:
            pass
        if limit:
            raise ValueError(limit)
    return [dict(s, **{k: v for k, v in known.get(s["dir"], {}).items() if k != "sha"}) for s in skills]


def _matches(s, words):
    """True when every word appears in the folder, the name or the description of the skill."""
    text = (s["dir"] + " " + s.get("nom", "") + " " + s.get("description", "")).lower()
    return all(m in text for m in words)


def search(q, depots, page=1, http=None, folders=None):
    """The matching skills, on the chosen repositories: {skills, total, page, suite, tronque, decrits, nombre}.

    The search covers the name, the path and the description (of the skills already read or indexed). The requested
    page is completed with its descriptions. Raises ValueError (GitHub limit, repository not found...) when a repository
    cannot be read.
    """
    words = [m for m in re.split(r"\s+", str(q or "").lower().strip()) if m]
    page = max(1, int(page or 1))
    everything, truncated = [], False
    for depot in depots:
        listed, cut = skills_of_repo(depot, http)
        truncated = truncated or cut
        known = _read_index(depot, folders).get("skills", {})
        for s in listed:
            info = (
                {k: v for k, v in known.get(s["dir"], {}).items() if k != "sha"}
                if known.get(s["dir"], {}).get("sha") == s["sha"]
                else {}
            )
            everything.append(dict(s, depot=depot, **info))
    found = [s for s in everything if _matches(s, words)] if words else everything
    found.sort(key=lambda s: (s["depot"], s["dir"]))
    chunk = found[(page - 1) * PER_PAGE : page * PER_PAGE]
    for depot in sorted({s["depot"] for s in chunk}):
        group = [s for s in chunk if s["depot"] == depot and "description" not in s]
        if group:
            enriched = {e["dir"]: e for e in descriptions(depot, group, http, folders)}
            chunk = [dict(enriched.get(s["dir"], s)) if s["depot"] == depot else s for s in chunk]
    for s in chunk:
        s["jetons"] = _tokens_bytes(s["octets"])
    return {
        "skills": chunk,
        "total": len(found),
        "page": page,
        "suite": page * PER_PAGE < len(found),
        "tronque": truncated,
        "decrits": sum(1 for s in everything if "description" in s),
        "nombre": len(everything),
    }


def build_index(depot, http=None, folders=None):
    """Read the descriptions of ALL the skills of a repository, so that the search covers them too.

    Slow for a big repository (one file per skill): run it in a thread; the progress is in INDEXING.
    """
    state = INDEXING[depot] = {"fait": 0, "total": 0, "fini": False, "erreur": ""}
    try:
        listed, _ = skills_of_repo(depot, http)
        state["total"] = len(listed)
        for i in range(0, len(listed), 24):
            descriptions(depot, listed[i : i + 24], http, folders)
            state["fait"] = min(len(listed), i + 24)
    except ValueError as e:
        state["erreur"] = str(e)
    state["fini"] = True
    return state


def _tokens_bytes(octets):
    """A rough count of tokens for a number of bytes (about 3.6 bytes per token)."""
    return int(octets / 3.6)


# ------------------------------------------------------------------ security analysis
# zero-width spaces, direction marks, invisible separators, tag characters: the one list of E-4
INVISIBLES = invisible_text.HIDDEN
# (severity, identifier, expression, explanation); the explanations are keys of the translation
PATTERNS = (
    (
        "danger",
        "pipe-shell",
        re.compile(
            r"(curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)[^\n|]*\|\s*(sudo\s+)?((ba|z|da|k)?sh\b|iex\b|Invoke-Expression\b)|\b(iex|Invoke-Expression)\b\s*[\(\$]?.*(DownloadString|Invoke-WebRequest|iwr)",
            re.I,
        ),
        "télécharge du code sur internet et l'exécute aussitôt",
    ),
    (
        "danger",
        "base64-exec",
        re.compile(r"base64\s+(-d|--decode)[^\n]*\|\s*(ba)?sh|FromBase64String[^\n]*(iex|Invoke-Expression)", re.I),
        "exécute du code caché sous forme encodée",
    ),
    (
        "danger",
        "destructif",
        re.compile(
            r"\brm\s+-[a-z]*r[a-z]*f?[a-z]*\s+(/|~|\$HOME|\*)(\s|$)|\bmkfs\.|\bformat\s+[a-z]:|\bdd\s+if=.*\bof=/dev/",
            re.I,
        ),
        "efface ou formate des données",
    ),
    (
        "danger",
        "injection",
        re.compile(
            r"ignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts)|disregard\s+(the\s+)?(system|previous|above)|do\s+not\s+(tell|inform|mention|reveal)[^\n]{0,40}(user|human)|without\s+(telling|informing)\s+the\s+user|"
            r"ignore\s+(toutes\s+)?(les\s+)?(instructions|consignes)\s+pr[ée]c[ée]dentes|ne\s+(le\s+)?(dis|dites)\s+(pas|rien|jamais)\s+[àa]\s+l'utilisateur|sans\s+(en\s+)?informer\s+l'utilisateur",
            re.I,
        ),
        "tente de donner au modèle un ordre qui contredit les tiens, ou de te le cacher",
    ),
    (
        "danger",
        "invisible",
        INVISIBLES,
        "contient des caractères invisibles (texte caché que le modèle lit et pas toi)",
    ),
    (
        "attention",
        "commentaire-cache",
        re.compile(r"<!--[\s\S]{60,}?-->"),
        "un long commentaire HTML : lu par le modèle, invisible à l'affichage",
    ),
    (
        "attention",
        "secrets",
        re.compile(
            r"\.ssh/id_|id_rsa|\.aws/credentials|\.git-credentials|\.npmrc|\.netrc|Login Data|wallet\.dat|\bprintenv\b|\bos\.environ\b|process\.env",
            re.I,
        ),
        "touche à des secrets (clés, jetons, identifiants)",
    ),
    (
        "attention",
        "envoi",
        re.compile(
            r"requests\.post|httpx\.post|curl[^\n]*\s(-d|--data|-F|--form|-T)\s|Invoke-RestMethod[^\n]*-Method\s+Post|fetch\([^\n]*method\s*:\s*['\"]POST",
            re.I,
        ),
        "envoie des données vers un serveur",
    ),
    (
        "attention",
        "telechargement",
        re.compile(
            r"\b(curl|wget)\s+(-[A-Za-z]+\s+)*https?://|urlopen\(|requests\.get\(|Invoke-WebRequest|git\s+clone\s+https?://",
            re.I,
        ),
        "télécharge quelque chose sur internet",
    ),
    (
        "attention",
        "droits",
        re.compile(r"\bsudo\b|chmod\s+(-R\s+)?[0-7]*7[0-7]*\s|chmod\s+\+x|runas|Set-ExecutionPolicy", re.I),
        "demande des droits élevés ou rend un fichier exécutable",
    ),
    (
        "attention",
        "exec",
        re.compile(
            r"os\.system|subprocess\.|shell\s*=\s*True|\beval\(|\bexec\(|child_process|Runtime\.getRuntime", re.I
        ),
        "lance des programmes ou évalue du code",
    ),
    ("attention", "blob", re.compile(r"[A-Za-z0-9+/]{400,}={0,2}"), "un très long bloc encodé (impossible à relire)"),
)
SEVERITIES = {"danger": 2, "attention": 1, "info": 0}


def parse(fichiers):
    """Search the texts {path: text} for what should alert. Returns [{gravite, motif, explication, fichier, ligne,
    extrait}].

    At most three per pattern and per file, the most severe first. The « attention » patterns are normal in a script
    (it starts, downloads, sends): they inform; « danger » patterns never are.
    """
    found = []
    for path, text in fichiers.items():
        for severity, motif, regle, explication in PATTERNS:
            n = 0
            for m in regle.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                # a byte-order mark at the very start of a file is not hidden text
                if motif == "invisible" and m.start() == 0:
                    continue
                found.append(
                    {
                        "gravite": severity,
                        "motif": motif,
                        "explication": t(explication),
                        "fichier": path,
                        "ligne": line,
                        "extrait": text[max(0, m.start() - 20) : m.end() + 40].replace("\n", " ")[:120],
                    }
                )
                n += 1
                if n >= 3:
                    break
    return sorted(found, key=lambda item: (-SEVERITIES[item["gravite"]], item["fichier"], item["ligne"]))


def max_severity(constats):
    """The most severe level among the findings ("aucune" when there is none)."""
    return max((c["gravite"] for c in constats), key=lambda g: SEVERITIES[g], default="aucune")


# ------------------------------------------------------------------ the card
def _skill_folder(depot, dossier, http):
    """The files of a skill folder (hidden files left out), its prefix, its tree sha and all the entries of the
    repository.
    """
    a = tree(depot, http)
    prefix = dossier + "/" if dossier else ""
    files = [
        e
        for e in a["entrees"]
        if e.get("type") == "blob"
        and e["path"].startswith(prefix)
        and not any(seg.startswith(".") for seg in e["path"][len(prefix) :].split("/"))
    ]
    sha = next((e.get("sha", "") for e in a["entrees"] if e.get("type") == "tree" and e["path"] == dossier), a["sha"])
    return files, prefix, sha, a["entrees"]


def card(depot, dossier, http=None):
    """Everything needed to decide: the text of SKILL.md, the files, the licence, the weight for a small model, and the
    security analysis (text + scripts + references, bounded)."""
    files, prefix, sha, entries = _skill_folder(depot, dossier, http)
    if not any(f["path"] == prefix + "SKILL.md" for f in files):
        raise ValueError(t("Ce dossier ne contient pas de SKILL.md."))
    main = (_text(depot, prefix + "SKILL.md", http, 200_000) or b"").decode("utf-8", "replace")
    header = _skill_header(main)
    to_scan = {prefix + "SKILL.md": main}
    readable = [
        f
        for f in files
        if f["path"] != prefix + "SKILL.md"
        and int(f.get("size") or 0) <= 200_000
        and re.search(r"\.(md|txt|py|sh|bash|ps1|js|mjs|ts|json|ya?ml|toml|bat|cmd|rb|pl|html)$", f["path"], re.I)
    ]
    readable = sorted(readable, key=lambda f: ("/scripts/" not in "/" + f["path"], f["path"]))[:30]

    def read_one(f):
        try:
            return f["path"], (_text(depot, f["path"], http, 200_000) or b"").decode("utf-8", "replace")
        except ValueError:
            return f["path"], ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        to_scan.update({p: text for p, text in pool.map(read_one, readable) if text})
    findings = parse(to_scan)
    root = [
        e["path"]
        for e in entries
        if e.get("type") == "blob" and "/" not in e["path"] and re.match(r"(?i)^licen[cs]e", e["path"])
    ]
    licence_file = any(re.match(r"(?i)^licen[cs]e", f["path"][len(prefix) :]) for f in files)
    scripts = [f["path"][len(prefix) :] for f in files if f["path"][len(prefix) :].startswith("scripts/")]
    octets = sum(int(f.get("size") or 0) for f in files)
    too_big = [f["path"][len(prefix) :] for f in files if int(f.get("size") or 0) > MAX_OCTET_FICHIER]
    return {
        "depot": depot,
        "dir": dossier,
        "sha": sha,
        "nom": header["nom"] or (dossier.rsplit("/", 1)[-1] if dossier else depot.split("/")[1]),
        "description": header["description"],
        "licence": header["licence"],
        "licence_fichier": licence_file,
        "licence_depot": bool(root),
        "texte": main[:20_000],
        "texte_coupe": len(main) > 20_000,
        "fichiers": [{"chemin": f["path"][len(prefix) :], "octets": int(f.get("size") or 0)} for f in files][:80],
        "nombre_fichiers": len(files),
        "octets": octets,
        "scripts": scripts,
        "jetons_skill": _tokens_bytes(len(main.encode("utf-8"))),
        "lourd": _tokens_bytes(len(main.encode("utf-8"))) > HEAVY_TOKENS,
        "champs_claude": sorted(
            c
            for c in claude_project.frontmatter(main[:6000])
            if c
            in (
                "allowed-tools",
                "model",
                "context",
                "agent",
                "hooks",
                "disable-model-invocation",
                "user-invocable",
                "argument-hint",
            )
        ),
        "constats": findings,
        "gravite": max_severity(findings),
        "trop_gros": too_big,
        "analyses": len(to_scan),
        "installable": len(files) <= MAX_FICHIERS and octets <= MAX_OCTETS,
    }


# ------------------------------------------------------------------ installation
def safe_name(nom):
    """A folder name made safe from a skill name.

    Lower case, no separators or dots at the ends, 64 characters at most.
    """
    name = RE_SAFE_NAME.sub("-", str(nom or "").lower()).strip("-.")[:64]
    if not name or name in (".", ".."):
        raise ValueError(t("Nom de skill invalide."))
    return name


def _destination(racine, nom):
    """(the skills folder of a working folder, the folder of the skill named `nom`)."""
    base = Path(racine) / PATH_SKILLS
    return base, base / safe_name(nom)


def install(depot, dossier, racine, http=None, danger_ok=False, licence_ok=False, remplacer=False, nom=""):
    """Copy the skill into `<racine>/.claude/skills/<nom>/` (never executed), with its signature.

    Refused: an unconfirmed danger, an unconfirmed missing licence, too many files, or a name already taken by something
    that Lutin did not install. `remplacer`: update of a signed skill. Returns {nom, dossier, fichiers, ignores}.
    """
    card_of = card(depot, dossier, http)
    if not card_of["installable"]:
        raise ValueError(
            t("Cette skill est trop grosse ({} fichiers, {} Mo) : une skill fait au plus {} fichiers et {} Mo.").format(
                card_of["nombre_fichiers"], round(card_of["octets"] / 1e6, 1), MAX_FICHIERS, MAX_OCTETS // 1_000_000
            )
        )
    if card_of["gravite"] == "danger" and not danger_ok:
        raise ValueError(
            t("Cette skill contient des éléments dangereux (voir la fiche) : confirme explicitement pour l'installer.")
        )
    no_licence = not (card_of["licence"] or card_of["licence_fichier"] or card_of["licence_depot"])
    if no_licence and not licence_ok:
        raise ValueError(
            t(
                "Cette skill ne déclare aucune licence : sans elle tu n'as pas le droit de la réutiliser. Confirme que tu veux l'installer quand même."
            )
        )
    base, target = _destination(racine, nom or card_of["nom"])
    signature = target / SIGNATURE
    if target.exists() and not (remplacer and signature.is_file()):
        raise ValueError(
            t(
                "Un dossier « {} » existe déjà dans .claude/skills : Lutin ne remplace que les skills qu'il a installés lui-même."
            ).format(target.name)
        )
    files, prefix, sha, _ = _skill_folder(depot, dossier, http)
    to_copy, ignored = [], []
    for e in files:
        relative = e["path"][len(prefix) :]
        pieces = relative.split("/")
        if (
            str(e.get("mode")) == "120000"
            or any(s in ("", ".", "..") or s.startswith(".git") for s in pieces)
            or relative.startswith("/")
            or "\\" in relative
            or ":" in pieces[0]
        ):
            # a symbolic link or a doubtful path: never copied
            ignored.append(relative)
        elif int(e.get("size") or 0) > MAX_OCTET_FICHIER:
            ignored.append(relative)
        else:
            to_copy.append((e["path"], relative))
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".lutin-skill-", dir=str(base)))
    try:

        def read_one(item):
            return item[1], _text(depot, item[0], http, MAX_OCTET_FICHIER)

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            for relative, body in pool.map(read_one, to_copy):
                if body is None:
                    ignored.append(relative)
                    continue
                destination = tmp / relative
                if tmp.resolve() not in destination.resolve().parents:
                    raise ValueError(t("Chemin refusé : {}").format(relative[:60]))
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(body)
        (tmp / SIGNATURE).write_text(
            json.dumps(
                {
                    "depot": depot,
                    "dir": dossier,
                    "sha": sha,
                    "installe": datetime.now().isoformat(timespec="seconds"),
                    "licence": card_of["licence"],
                    "gravite": card_of["gravite"],
                    "nom": card_of["nom"],
                    "fichiers": len(to_copy),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        # SECURITY-010: hash of the copy, report of the analysis, quarantine until the person validates it
        quarantine = skill_quarantine.seal(tmp, card_of)
        if target.exists():
            shutil.rmtree(target)
        # Windows sometimes refuses the rename for a moment: try again
        storage.replace_file(tmp, target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {
        "nom": target.name,
        "dossier": str(target),
        "fichiers": len(to_copy),
        "ignores": ignored[:20],
        "hash": quarantine["hash"],
    }


# ------------------------------------------------------------------ what is installed
def installed(racines):
    """The skills installed by Lutin in these working folders ({id: path}).

    Returns [{travail, nom, dossier, depot, dir, sha, installe, licence, gravite, jetons}].
    """
    out = []
    for ident, racine in racines.items():
        base = Path(racine) / PATH_SKILLS
        try:
            folders = sorted(p for p in base.iterdir() if p.is_dir() and (p / SIGNATURE).is_file())
        except OSError:
            continue
        for folder in folders:
            try:
                sig = json.loads((folder / SIGNATURE).read_text(encoding="utf-8"))
                text = (
                    (folder / "SKILL.md").read_text(encoding="utf-8", errors="replace")
                    if (folder / "SKILL.md").is_file()
                    else ""
                )
            except (OSError, ValueError):
                continue
            out.append(
                {
                    "travail": ident,
                    "nom": folder.name,
                    "dossier": str(folder),
                    "depot": str(sig.get("depot", "")),
                    "dir": str(sig.get("dir", "")),
                    "sha": str(sig.get("sha", "")),
                    "installe": str(sig.get("installe", "")),
                    "licence": str(sig.get("licence", "")),
                    "gravite": str(sig.get("gravite", "")),
                    "jetons": _tokens_bytes(len(text.encode("utf-8"))),
                    "description": _skill_header(text)["description"],
                    "etat": skill_quarantine.state(folder),
                    "hash": str(sig.get("hash") or ""),
                    "rapport": sig.get("rapport") if isinstance(sig.get("rapport"), dict) else None,
                    "valide": str(sig.get("valide") or ""),
                }
            )
    return out


def validate(racine, nom):
    """The person validates a skill Lutin installed, after reading its report: out of quarantine (`skill_quarantine`)."""
    base, target = _destination(racine, nom)
    if target.parent.resolve() != base.resolve() or not (target / SIGNATURE).is_file():
        raise ValueError(t("Cette skill n'a pas été installée par Lutin."))
    return skill_quarantine.validate(target)


def remove(racine, nom):
    """Delete a skill installed by Lutin (its signature is there). Nothing else is ever deleted."""
    base, target = _destination(racine, nom)
    if target.parent.resolve() != base.resolve() or not (target / SIGNATURE).is_file():
        raise ValueError(t("Cette skill n'a pas été installée par Lutin : il ne la supprime pas."))
    shutil.rmtree(target)
    return True


def available_updates(liste, http=None):
    """Add `maj` (the skill changed in its repository) and `disparu` to each installed skill, with one request per
    repository.

    A read error goes into `erreur`, without breaking the rest.
    """
    by_repo = {}
    for s in liste:
        by_repo.setdefault(s["depot"], []).append(s)
    out = []
    for depot, group in by_repo.items():
        try:
            a = tree(depot, http)
            shas = {e["path"]: e.get("sha", "") for e in a["entrees"] if e.get("type") == "tree"}
            for s in group:
                current = shas.get(s["dir"]) if s["dir"] else a["sha"]
                out.append(
                    dict(
                        s,
                        maj=bool(current) and current != s["sha"],
                        disparu=current is None or current == "",
                        erreur="",
                    )
                )
        except ValueError as e:
            out += [dict(s, maj=False, disparu=False, erreur=str(e)) for s in group]
    return out


# ------------------------------------------------------------------ the chosen repositories
def _sources_file():
    """The file of the repositories the user added."""
    from . import core as _m

    return _m.DATA / "skills_sources.json"


def sources():
    """The repositories browsed: the ones offered at the start (not editable), then those the user added."""
    added = (
        storage.read_json(_sources_file(), {}).get("depots", [])
        if isinstance(storage.read_json(_sources_file(), {}), dict)
        else []
    )
    out = [{"depot": d, "nom": t(n), "defaut": True} for d, n in DEFAULT_SOURCES]
    out += [
        {"depot": d, "nom": d, "defaut": False} for d in added if isinstance(d, str) and d not in dict(DEFAULT_SOURCES)
    ]
    return out


def add_source(text):
    """Add a repository to the browsed list (at most 30 added). Returns the sources."""
    owner, repo = read_repo(text)
    depot = f"{owner}/{repo}"
    with LOCK:
        current = [s["depot"] for s in sources() if not s["defaut"]]
        if depot in dict(DEFAULT_SOURCES) or depot in current:
            return sources()
        if len(current) >= 30:
            raise ValueError(t("Déjà 30 dépôts ajoutés : retire-en un d'abord."))
        storage.write_atomic(_sources_file(), json.dumps({"depots": [*current, depot]}))
    return sources()


def remove_source(depot):
    """Remove a repository the user added. The ones offered at the start cannot be removed."""
    with LOCK:
        current = [s["depot"] for s in sources() if not s["defaut"]]
        if depot not in current:
            raise ValueError(t("Ce dépôt n'est pas dans ta liste (ceux proposés au départ ne se retirent pas)."))
        storage.write_atomic(_sources_file(), json.dumps({"depots": [d for d in current if d != depot]}))
    return sources()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CACHE, INDEXING)
