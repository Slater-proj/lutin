"""The skills and the memory notes of Lutin, and the third-party skills: their sources, the search, their install,
update and removal."""

from __future__ import annotations

import threading
import urllib.error

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import github as _github
from .. import invisible_text
from .. import network_words
from .. import offline as _offline
from .. import operations as _operations
from .. import skill_versions as _versions
from .. import storage as _storage
from .. import store as _store
from .. import third_party_skills as _skills
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route


# ---------------------------------------------------------------------------------------------------- skills and memory
# A skill is a sheet of your own (`skills/NAME.md` in the Lutin folder): how you want something done. Only its title and
# its « read when… » line are given to the model; it opens the sheet when it needs it. The memory is two notes the model
# always has: the context (who you are, what you work on) and the memory (what to remember). Writing them is for the
# machine itself.
def _skill_entry(name, title):
    """A skill in the list; `hidden` counts the characters the model reads and the screen does not show (E-4)."""
    try:
        hidden = invisible_text.count(_m.read_skill(name))
    except (OSError, ValueError):
        hidden = 0
    return {
        "name": name,
        "title": title,
        "read_when": _m.skill_description(name),
        "locked": _versions.locked(_key(name)),
        "hidden": hidden,
    }


def _key(name):
    """The skill a name of `skills/` is, for its versions and its lock (404 for a name that cannot be a skill)."""
    try:
        return _versions.key_of(_storage._skill_file(name))
    except ValueError:
        raise ApiError(404, "not_found", _t("Cette fiche n'existe pas.")) from None


def _skill_text(name):
    try:
        return _m.read_skill(name)
    except FileNotFoundError:
        raise ApiError(404, "not_found", _t("Cette fiche n'existe pas.")) from None


@route("GET", "/skills", SESSION)
def skills(request):
    """The skills: `name` (the file), `title` (its first « # » line) and `read_when` (its « À lire quand… » line, empty
    when it has none)."""
    return {"skills": [_skill_entry(name, title) for name, title in _m.list_skills()]}


@route("GET", "/skills/{name}", SESSION)
def skill(request):
    """One skill with its whole `text`."""
    return {"name": request.params["name"], "text": _skill_text(request.params["name"])}


@route("POST", "/skills", CONFIGURATOR)
def add_skill(request):
    """{"name": "my-notes.md", "text"}: a new skill (letters, digits, hyphens, spaces and the `.md` ending; 60 000
    characters at most). Refused (409) when the name is taken: change it with PATCH."""
    body = request.body
    if set(body) != {"name", "text"} or not isinstance(body["name"], str) or not isinstance(body["text"], str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("name, text"))
    if any(name == body["name"] for name, _title in _m.list_skills()):
        raise ApiError(409, "exists", _t("Cette fiche existe déjà."))
    _m.write_skill(body["name"], body["text"])
    return 201, skill_view(body["name"])


def skill_view(name):
    return {"name": name, "text": _skill_text(name)}


@route("PATCH", "/skills/{name}", CONFIGURATOR)
def change_skill(request):
    """{"text"}: replaces the text of the skill."""
    if set(request.body) != {"text"} or not isinstance(request.body["text"], str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("text"))
    _skill_text(request.params["name"])
    _m.write_skill(request.params["name"], request.body["text"])
    return skill_view(request.params["name"])


@route("DELETE", "/skills/{name}", CONFIGURATOR)
def delete_skill(request):
    """Deletes the skill file for good."""
    _skill_text(request.params["name"])
    _m.delete_skill(request.params["name"])
    return skills(request)


@route("GET", "/skills/{name}/versions", SESSION)
def skill_versions(request):
    """Every version of a skill, the newest first (V2 A-2): `version`, `text`, `author` (`file`: the text before the
    first change followed; `model`, `user`), `source` (a conversation, `page`, `undo`, `version N`), `time`; and whether
    it is `locked`. A deleted skill keeps its versions (the last one has an empty text). 409 before the data update M-6."""
    key = _key(request.params["name"])
    if not _versions.ready():
        raise ApiError(
            409,
            "skill_versions_not_migrated",
            _t(
                "Les versions des skills arrivent avec la mise à jour des données : accepte-la dans Réglages, puis reviens ici."
            ),
        )
    return {"name": request.params["name"], "versions": _versions.versions(key), "locked": _versions.locked(key)}


@route("GET", "/deleted-skills", SESSION)
def deleted_skills(request):
    """The skills of `skills/` that were deleted and can come back (V2 A-2): `name`, `deleted` (when) and `version`, the
    last version with a text, to give to POST /skills/{name}/restore. Empty before the data update M-6."""
    found = []
    for entry in _versions.deleted():
        folder, _slash, name = entry["key"].partition("/")
        if folder != "skills" or not name or "/" in name or any(name.lower() == n.lower() for n, _ in _m.list_skills()):
            continue  # a skill of a Claude project, or one written again since
        found.append({"name": name, "deleted": entry["deleted"], "version": entry["version"]})
    return {"skills": found}


@route("POST", "/skills/{name}/restore", CONFIGURATOR)
def restore_skill(request):
    """{"version": N}: the skill takes that version's text again, as a new version (a deleted skill comes back)."""
    name = request.params["name"]
    key = _key(name)
    body = request.body
    if set(body) != {"version"} or not isinstance(body["version"], int) or isinstance(body["version"], bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("version"))
    if not _versions.ready():
        raise ApiError(
            409, "skill_versions_not_migrated", _t("Les versions des skills arrivent avec la mise à jour des données.")
        )
    found = next((v for v in _versions.versions(key) if v["version"] == body["version"]), None)
    if found is None:
        raise ApiError(404, "not_found", _t("Version introuvable."))
    if not found["text"]:
        raise ApiError(
            400,
            "invalid_request",
            _t("Cette version est la suppression de la skill : choisis une version avec un texte."),
        )
    _m.write_skill(name, found["text"], source="version {}".format(found["version"]))
    return skill_view(name)


@route("POST", "/skills/{name}/lock", CONFIGURATOR)
def lock_skill(request):
    """{"locked": true|false}: a locked skill is refused to the model, even with an approval (the page still changes it)."""
    body = request.body
    if set(body) != {"locked"} or not isinstance(body["locked"], bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("locked"))
    key = _key(request.params["name"])
    _versions.set_locked(key, body["locked"])
    return {"name": request.params["name"], "locked": _versions.locked(key)}


MEMORY_NOTES = {"context": "CONTEXTE.md", "memory": "MEMOIRE.md"}


@route("GET", "/memory", SESSION)
def memory(request):
    """The two notes the model always has: `context` and `memory`, as text."""
    return {key: _m.read_memory(name) for key, name in MEMORY_NOTES.items()}


@route("PATCH", "/memory", CONFIGURATOR)
def change_memory(request):
    """{"context": text} and/or {"memory": text}: replaces the note (60 000 characters at most). With `base`
    ({"context": text, "memory": text}, the notes as the caller read them), what changed since (a note added in the
    memory centre, another tab, the model) is kept with what is written; when both changed the same text: 409 `stale`,
    nothing written."""
    body = dict(request.body or {})
    base = body.pop("base", None)
    if (
        not body
        or set(body) - set(MEMORY_NOTES)
        or not all(isinstance(value, str) for value in body.values())
        or (base is not None and (not isinstance(base, dict) or not all(isinstance(v, str) for v in base.values())))
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("context, memory, base"))
    with _store.LOCK:  # a note added between the reading and the writing would be lost
        for key in body:
            if base is None or key not in base:
                continue
            merged = _storage.merge_edit(base[key], body[key], _m.read_memory(MEMORY_NOTES[key]))
            if merged is None:
                raise ApiError(
                    409,
                    "stale",
                    _t(
                        "Cette note a changé ailleurs pendant que tu l'écrivais. Rien n'est perdu : choisis ton texte ou l'autre."
                    ),
                )
            body[key] = merged
        for key, text in body.items():
            try:
                _m.write_memory(MEMORY_NOTES[key], text)
            except ValueError as refused:  # too long, or (after M-4) a note that holds a secret: nothing was written
                raise ApiError(400, "invalid_request", str(refused)) from refused
    return memory(request)


# --------------------------------------------------------------------------------------------------- third-party skills
# Skills published on GitHub (a folder with a SKILL.md): find them, look inside, copy one into a project, update it,
# remove it. A skill is text the model follows, so nothing is copied without `{"confirm": true}`, the card analyses it
# first (hidden orders, downloads, scripts) and a dangerous or unlicensed one needs its own acceptance. Nothing is ever
# run. Everything that reads GitHub is for the machine itself (`configurator`: it spends the GitHub account of the
# person) and is refused in strict offline mode (409 `offline`). The GitHub token is written and never given back.
def _require_online(verb):
    if _offline.is_active():
        raise ApiError(
            409,
            "offline",
            _t("Mode hors ligne strict : impossible de {}. Désactive-le pour continuer (lutin offline off).").format(
                verb
            ),
        )


def _skill_body(body, texts, flags):
    names = tuple(texts) + tuple(flags)
    if (
        set(body) - set(names)
        or any(not isinstance(body.get(key, ""), str) for key in texts)
        or any(not isinstance(body.get(key, False), bool) for key in flags)
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(names)))


def _skill_repo(text):
    """The repository written as « owner/name » or by its address, only when it is in the list of sources."""
    repo = "/".join(_skills.read_repo(text))
    if repo not in {source["depot"] for source in _skills.sources()}:
        raise ApiError(400, "invalid_request", _t("Ce dépôt n'est pas dans ta liste."))
    return repo


def _skill_roots():
    """{id: folder} of the projects."""
    return {entry["id"]: entry["chemin"] for entry in _m.works_state()["liste"]}


def _skill_project(identifier):
    """(id, folder) of the project to install in: the one asked for, else the current one."""
    roots = _skill_roots()
    identifier = identifier or _m.works_state()["actif"]
    if identifier not in roots:
        raise ApiError(
            400, "invalid_request", _t("Choisis le dossier de travail où installer la skill (écran Projets).")
        )
    return identifier, roots[identifier]


def _skill_sources(listing):
    return [{"repo": source["depot"], "name": source["nom"], "default": bool(source["defaut"])} for source in listing]


def _github_view():
    view = _github.view()
    return {
        "configured": bool(view["configure"]),
        "source": {"environnement": "environment", "reglages": "settings"}.get(view["source"], ""),
    }


_TRANSLATED_MAX = 3000


def _skill_page(value, default=1):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _skill_severity(value):
    return {"aucune": "none"}.get(value, value)


def _skill_hit(skill):
    return {
        "repo": skill["depot"],
        "dir": skill["dir"],
        "name": skill["nom"],
        "sha": skill["sha"],
        "files": skill["fichiers"],
        "bytes": skill["octets"],
        "scripts": bool(skill["scripts"]),
        "description": skill.get("description", ""),
        "license": skill.get("licence", ""),
        "tokens": skill["jetons"],
    }


@route("GET", "/third-party-skills", SESSION)
def third_party_skills(request):
    """What the page needs when it opens, from this machine only (no network): the `sources` (repositories searched;
    `default` ones cannot be removed), the `github` account
    (`configured`, and where its token comes from: `environment` or `settings`; the token itself is never given), the
    `projects` a skill can go in and the `current` one, the
    `indexing` of each repository being read (`done`, `total`, `finished`, `error`) and whether strict `offline` mode is
    on."""
    state = _m.works_state()
    return {
        "sources": _skill_sources(_skills.sources()),
        "github": _github_view(),
        "projects": [{"id": entry["id"], "name": entry["nom"]} for entry in state["liste"]],
        "current": state["actif"],
        "indexing": {
            repo: {"done": item["fait"], "total": item["total"], "finished": item["fini"], "error": item["erreur"]}
            for repo, item in dict(_skills.INDEXING).items()
        },
        "offline": bool(_offline.is_active()),
    }


@route("POST", "/translate", SESSION)
def translate_text(request):
    """{"text", "target": "fr" or "en"}: the text translated by the model of the small tasks, on the person's click (a
    description in a language other than the one of the page, when the browser cannot translate it itself). 3000
    characters at most. Answers `{text, model}`; the model is the main one unless the setting of the small tasks names
    another."""
    _skill_body(request.body, ("text", "target"), ())
    text, target = request.body.get("text", ""), request.body.get("target", "")
    if not text.strip() or len(text) > _TRANSLATED_MAX or target not in ("fr", "en"):
        raise ApiError(
            400, "invalid_request", _t("Champs acceptés : {}.").format("text (3000 caractères), target (fr, en)")
        )
    settings = _m.settings()
    try:
        return {"text": _m.translate_text(text, target, settings), "model": settings["modele"]}
    except ValueError as failed:
        raise ApiError(502, "engine_failed", str(failed)) from None
    except (OSError, urllib.error.URLError) as failed:
        raise ApiError(503, "engine_unreachable", network_words.plain(failed)) from None


@route("POST", "/third-party-skills/sources", CONFIGURATOR)
def add_skill_source(request):
    """{"repo": "owner/name" or its address}: adds a repository to search (30 at most). Nothing is read from GitHub yet.
    Answers `{"sources"}`."""
    _skill_body(request.body, ("repo",), ())
    return 201, {"sources": _skill_sources(_skills.add_source(request.body.get("repo")))}


@route("DELETE", "/third-party-skills/sources", CONFIGURATOR)
def remove_skill_source(request):
    """`?repo=owner/name`: removes a repository that was added (the ones offered at the start stay). Answers
    `{"sources"}`."""
    return {"sources": _skill_sources(_skills.remove_source(request.query.get("repo", "")))}


@route("GET", "/github", SESSION)
def github_account(request):
    """Whether a GitHub account is used (`configured`) and where its token comes from (`source`: environment or
    settings), never the token. Lutin reads
    GitHub for the new versions of its engines, its own update and the third-party skills: without an account, 60
    requests an hour."""
    return {"github": _github_view(), "offline": bool(_offline.is_active())}


@route("PATCH", "/github", CONFIGURATOR)
def set_github_token(request):
    """{"token": text}: keeps the GitHub token (it lifts the limit of 60 requests an hour); an empty text removes it.
    Answers `{"github"}` without the token."""
    _skill_body(request.body, ("token",), ())
    if "token" not in request.body:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("token"))
    _github.save(request.body["token"])
    return {"github": _github_view()}


@route("POST", "/github/test", CONFIGURATOR)
def test_github_token(request):
    """What GitHub says about the account in use: `{"limit", "remaining", "resets_at", "authenticated", "account"}`."""
    _require_online(_t("essayer le compte GitHub"))
    result = _github.test_token(_skills.default_http)
    return {
        "limit": result["limite"],
        "remaining": result["restantes"],
        "resets_at": result["retour"],
        "authenticated": result["identifie"],
        "account": result["compte"],
    }


@route("GET", "/third-party-skills/search", CONFIGURATOR)
def search_third_party_skills(request):
    """`?q=words&repos=a/b,c/d&page=1` (all the sources without `repos`): the skills whose name, path or description
    holds every word, 20 a page, `{"skills", "total", "page", "more",
    "truncated", "described", "count"}`. Each skill: `repo`, `dir`, `name`, `sha`, `files`, `bytes`, `scripts`, `tokens`
    and, once read, `description` and `license`."""
    _require_online(_t("chercher des skills sur GitHub"))
    repos = [_skill_repo(item) for item in request.query.get("repos", "").split(",") if item] or [
        source["depot"] for source in _skills.sources()
    ]
    found = _skills.search(request.query.get("q", "")[:200], repos, _skill_page(request.query.get("page")))
    return {
        "skills": [_skill_hit(skill) for skill in found["skills"]],
        "total": found["total"],
        "page": found["page"],
        "more": bool(found["suite"]),
        "truncated": bool(found["tronque"]),
        "described": found["decrits"],
        "count": found["nombre"],
    }


@route("GET", "/third-party-skills/repos", CONFIGURATOR)
def find_skill_repositories(request):
    """`?q=words`: repositories of skills found on GitHub by topic, most followed first (`repo`, `stars`, `description`,
    `updated`); with `listed=1`, the repositories the community lists
    point to, most quoted first (`repo`, `citations`). Adding one to the sources is a separate step."""
    _require_online(_t("chercher des dépôts de skills sur GitHub"))
    query = request.query.get("q", "")[:100]
    if request.query.get("listed") == "1":
        return {
            "repos": [{"repo": item["depot"], "citations": item["citations"]} for item in _skills.listed_repos(query)]
        }
    return {
        "repos": [
            {
                "repo": item["depot"],
                "stars": item["etoiles"],
                "description": item["description"],
                "updated": item["maj"],
            }
            for item in _skills.search_repos(query)
        ]
    }


@route("GET", "/third-party-skills/directory", CONFIGURATOR)
def search_skill_directory(request):
    """`?q=words`: the skills of the public directory skills.sh that match, in its order (the most installed first),
    `{"skills": [{repo, skill, name, installs, url, listed}], "directory"}`. Only the skills published on GitHub are kept.
    The words searched are sent to skills.sh and nothing else (not the GitHub account); that is why the page says so before
    it asks. `listed` says the repository is already in the sources: when it is not, the page adds it (a click) before it reads
    anything from it. Nothing is read from a repository here, and nothing is installed."""
    _require_online(_t("chercher dans l'annuaire des skills"))
    try:
        found = _skills.directory_search(request.query.get("q", ""))
    except ValueError as failed:
        raise ApiError(502, "directory_failed", str(failed)) from None
    listed = {source["depot"].lower() for source in _skills.sources()}
    return {
        "skills": [
            {
                "repo": item["depot"],
                "skill": item["skill"],
                "name": item["nom"],
                "installs": item["installs"],
                "url": _skills.DIRECTORY_PAGE + item["depot"] + "/" + item["skill"],
                "listed": item["depot"].lower() in listed,
            }
            for item in found
        ],
        "directory": _skills.DIRECTORY_PAGE,
    }


@route("GET", "/third-party-skills/resolve", CONFIGURATOR)
def resolve_directory_skill(request):
    """`?repo=owner/name&skill=name`: the folder of a repository of the sources where the skill of that name is (the
    directory gives a name, the card needs a folder). `{"repo", "dir"}`; 404 `not_found` when the repository has no
    such skill any more. The repository must be in the sources: the same gate as the card."""
    _require_online(_t("chercher une skill dans son dépôt"))
    repo = _skill_repo(request.query.get("repo", ""))
    try:
        return {"repo": repo, "dir": _skills.resolve_skill_dir(repo, request.query.get("skill", ""))}
    except ValueError as failed:
        raise ApiError(404, "not_found", str(failed)) from None


@route("POST", "/third-party-skills/index", CONFIGURATOR)
def index_skill_repository(request):
    """{"repo"}: reads the description of every skill of a source in the background, so that a search also looks in them
    (long for a large repository). Follow it in `indexing`.
    Answers `{"started": true}`, or `{"started": false}` when it is already running."""
    _skill_body(request.body, ("repo",), ())
    repo = _skill_repo(request.body.get("repo"))
    _require_online(_t("lire les descriptions des skills"))
    if not (_skills.INDEXING.get(repo) or {}).get("fini", True):
        return {"started": False}
    threading.Thread(target=lambda: _skills.build_index(repo), daemon=True, name="skills-indexing").start()
    return 202, {"started": True}


@route("GET", "/third-party-skills/card", CONFIGURATOR)
def third_party_skill_card(request):
    """`?repo=owner/name&dir=path`: all that is needed to decide, read from GitHub and analysed before anything is
    copied: the text of SKILL.md, the files, the licence, the weight for a small
    model (`heavy`) and the `findings` of the analysis (`severity` `danger` or `attention`; `severity` of the card is
    `none`, `attention` or `danger`). `installable` says the size is allowed."""
    _require_online(_t("lire la fiche d'une skill"))
    card = _skills.card(_skill_repo(request.query.get("repo", "")), request.query.get("dir", ""))
    return {
        "repo": card["depot"],
        "dir": card["dir"],
        "sha": card["sha"],
        "name": card["nom"],
        "description": card["description"],
        "license": card["licence"],
        "license_file": card["licence_fichier"],
        "license_repo": card["licence_depot"],
        "text": card["texte"],
        "text_truncated": card["texte_coupe"],
        "files": [{"path": item["chemin"], "bytes": item["octets"]} for item in card["fichiers"]],
        "file_count": card["nombre_fichiers"],
        "bytes": card["octets"],
        "scripts": card["scripts"],
        "tokens": card["jetons_skill"],
        "heavy": card["lourd"],
        "claude_fields": card["champs_claude"],
        "findings": [
            {
                "severity": item["gravite"],
                "pattern": item["motif"],
                "explanation": item["explication"],
                "file": item["fichier"],
                "line": item["ligne"],
                "excerpt": item["extrait"],
            }
            for item in card["constats"]
        ],
        "severity": _skill_severity(card["gravite"]),
        "too_big": card["trop_gros"],
        "analysed": card["analyses"],
        "installable": card["installable"],
    }


def _skill_report(report):
    if not report:
        return None
    return {
        "severity": _skill_severity(report.get("gravite") or "aucune"),
        "findings": [
            {
                "severity": item.get("gravite"),
                "pattern": item.get("motif"),
                "file": item.get("fichier"),
                "line": item.get("ligne"),
            }
            for item in report.get("constats") or []
        ],
        "license": report.get("licence") or "",
        "scripts": list(report.get("scripts") or []),
        "analysed": report.get("analyses") or 0,
    }


def _installed_skill(skill):
    view = {
        "project": skill["travail"],
        "name": skill["nom"],
        "folder": skill["dossier"],
        "repo": skill["depot"],
        "dir": skill["dir"],
        "sha": skill["sha"],
        "installed_at": skill["installe"],
        "license": skill["licence"],
        "severity": _skill_severity(skill["gravite"] or "aucune"),
        "tokens": skill["jetons"],
        "description": skill["description"],
        # SECURITY-010: `quarantine` (just installed or updated), `altered` (files changed since the analysis) or
        # `validated`; the hash of its files and the report of its analysis
        "state": skill["etat"] or "validated",
        "hash": skill["hash"],
        "validated_at": skill["valide"],
        "report": _skill_report(skill["rapport"]),
    }
    if "maj" in skill:
        view.update(update=bool(skill["maj"]), gone=bool(skill["disparu"]), error=skill["erreur"])
    return view


@route("GET", "/third-party-skills/installed", SESSION)
def installed_third_party_skills(request):
    """The skills Lutin copied, in every project: `project` (its id), `name`, `folder`, `repo`, `dir`, `sha`,
    `installed_at`, `license`, `severity`, `tokens`, `description`. Local only."""
    return {"installed": [_installed_skill(skill) for skill in _skills.installed(_skill_roots())]}


@route("GET", "/third-party-skills/updates", CONFIGURATOR)
def third_party_skill_updates(request):
    """The same list, each skill with `update` (it changed in its repository), `gone` (it is not there any more) and
    `error` (why it could not be checked): one request a repository."""
    _require_online(_t("chercher des mises à jour de skills"))
    return {
        "installed": [_installed_skill(skill) for skill in _skills.available_updates(_skills.installed(_skill_roots()))]
    }


def _skill_done(done, repo, folder):
    _m.log_event(_t("Skill tierce installée : {} ({}, {}).").format(done["nom"], repo, folder))
    return {"name": done["nom"], "folder": done["dossier"], "files": done["fichiers"], "ignored": done["ignores"]}


@route("POST", "/third-party-skills/install", CONFIGURATOR)
def install_third_party_skill(request):
    """{"repo", "dir", "project": optional id (else the current one), "confirm": true, "accept_danger",
    "accept_no_license"}: copies the folder into `<project>/.claude/skills/<name>/` with its
    signature; nothing is run. `confirm` is always needed. A dangerous card needs `accept_danger`, a skill without any
    licence needs `accept_no_license`, a name already taken by something
    Lutin did not install is refused. Answers `{"name", "folder", "files", "ignored"}`."""
    body = request.body
    _skill_body(body, ("repo", "dir", "project"), ("confirm", "accept_danger", "accept_no_license"))
    if not body.get("confirm"):
        raise ApiError(
            400,
            "confirmation_required",
            _t(
                "Installer copie les fichiers de cette skill depuis GitHub dans ton dossier de travail : confirme pour continuer."
            ),
        )
    _require_online(_t("installer une skill"))
    repo = _skill_repo(body.get("repo"))
    _, root = _skill_project(body.get("project"))
    with _operations.track("skill", str(body.get("dir") or repo).rstrip("/").rpartition("/")[2], "install"):
        done = _skills.install(
            repo,
            body.get("dir", ""),
            root,
            danger_ok=bool(body.get("accept_danger")),
            licence_ok=bool(body.get("accept_no_license")),
        )
    return 201, _skill_done(done, repo, body.get("dir", ""))


@route("POST", "/third-party-skills/installed/{name}/update", CONFIGURATOR)
def update_third_party_skill(request):
    """{"project": optional id (else the current one), "confirm": true, "accept_danger", "accept_no_license"}: copies
    the skill again from where it came, replacing the copy Lutin made.
    The same checks as an installation. Answers `{"name", "folder", "files", "ignored"}`."""
    body = request.body
    _skill_body(body, ("project",), ("confirm", "accept_danger", "accept_no_license"))
    if not body.get("confirm"):
        raise ApiError(
            400,
            "confirmation_required",
            _t("Mettre à jour copie de nouveau les fichiers de cette skill depuis GitHub : confirme pour continuer."),
        )
    _require_online(_t("mettre à jour une skill"))
    project, root = _skill_project(body.get("project"))
    current = next(
        (skill for skill in _skills.installed({project: root}) if skill["nom"] == request.params["name"]), None
    )
    if current is None:
        raise ApiError(404, "not_found", _t("Cette skill n'a pas été installée par Lutin."))
    with _operations.track("skill", current["nom"], "update"):
        done = _skills.install(
            current["depot"],
            current["dir"],
            root,
            danger_ok=bool(body.get("accept_danger")),
            licence_ok=bool(body.get("accept_no_license")),
            remplacer=True,
            nom=current["nom"],
        )
    return _skill_done(done, current["depot"], current["dir"])


@route("POST", "/third-party-skills/installed/{name}/validate", CONFIGURATOR)
def validate_third_party_skill(request):
    """{"project": optional id (else the current one), "confirm": true}: the person read the report and lets the model
    use the skill (out of quarantine). Refused when its files changed since the analysis: an update analyses it again.
    Nothing is run. Answers the list of installed skills."""
    body = request.body
    _skill_body(body, ("project",), ("confirm",))
    if not body.get("confirm"):
        raise ApiError(
            400,
            "confirmation_required",
            _t("Valider laisse l'assistant lire et suivre cette skill : confirme après avoir lu son rapport."),
        )
    project, root = _skill_project(body.get("project"))
    if not any(skill["nom"] == request.params["name"] for skill in _skills.installed({project: root})):
        raise ApiError(404, "not_found", _t("Cette skill n'a pas été installée par Lutin."))
    try:
        _skills.validate(root, request.params["name"])
    except ValueError as refused:
        raise ApiError(409, "skill_changed", str(refused)) from refused
    _m.log_event(_t("Skill tierce validée : {}.").format(request.params["name"][:60]))
    return installed_third_party_skills(request)


@route("DELETE", "/third-party-skills/installed/{name}", CONFIGURATOR)
def remove_third_party_skill(request):
    """`?project=id` (else the current one): deletes a skill Lutin installed, and only that: a folder without Lutin's
    signature is never touched. Answers the list of what is left."""
    project, root = _skill_project(request.query.get("project", ""))
    if not any(skill["nom"] == request.params["name"] for skill in _skills.installed({project: root})):
        raise ApiError(404, "not_found", _t("Cette skill n'a pas été installée par Lutin."))
    _skills.remove(root, request.params["name"])
    _m.log_event(_t("Skill tierce retirée : {}.").format(request.params["name"][:60]))
    return installed_third_party_skills(request)
