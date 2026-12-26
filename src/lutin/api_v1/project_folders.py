"""The projects (the working folders): the list, a folder added, moved or removed, the import of a Claude project and
the takeover of the data of another assistant."""

from __future__ import annotations

from pathlib import Path

from .. import claude_project, outbound_policy, project_permissions
from .. import projects as _projects
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import workspaces
from ..i18n import t as _t
from .routing import ApiError, Binary, CONFIGURATOR, SESSION, route


# --------------------------------------------------------------------------------------------------------- projects
# A project is a working folder: where Lutin reads and writes files for the conversations. The present page calls them «
# dossiers de travail ».
# What a folder of code holds at its root: the page then suggests to explain it or to fix it, and everyday things elsewhere.
CODE_MARKS = (
    ".git",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "Makefile",
)


def _projects_view():
    state = _m.works_state()
    _projects.sync(_m.read_config())  # a folder added since: its project (P-1)
    projects = []
    for entry in state["liste"]:
        problem = workspaces.diagnostic(Path(entry["chemin"]))
        found = _projects.get(entry["id"]) or {}
        projects.append(
            {
                "id": entry["id"],
                "name": entry["nom"],
                "path": entry["chemin"],
                "usable": not problem,
                "problem": problem or "",
                # its settings once M-4 is done (null before): instructions, model preset, secret ids it may use
                "instructions": found.get("instructions"),
                "preset": found.get("preset"),
                "secret_ids": found.get("secret_ids"),
                "conversations": found.get("conversations", 0),
                "code": not problem and any((Path(entry["chemin"]) / mark).exists() for mark in CODE_MARKS),
                "agents_md": (Path(entry["chemin"]) / "AGENTS.md").is_file(),
            }
        )
    return {"projects": projects, "current": state["actif"]}


@route("GET", "/projects", SESSION)
def projects(request):
    """The working folders and the one in use. `usable` is false, with the reason in `problem`, for a folder that cannot
    be used now (gone, read-only, on a disk that does not answer)."""
    return _projects_view()


@route("POST", "/projects", CONFIGURATOR)
def add_project(request):
    """{"path": "/home/me/code", "name": "optional"}: adds a folder to the list (it is not made the current one).
    Refused with the reason when the folder cannot be used."""
    path = request.body.get("path")
    if not isinstance(path, str) or not path.strip() or not isinstance(request.body.get("name", ""), str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("path, name"))
    _m.add_work(path.strip(), request.body.get("name", ""))
    return 201, _projects_view()


@route("POST", "/projects/map/refresh", SESSION)
def refresh_project_map(request):
    """Rebuilds the map of the project (its files and functions, what the model reads to find its way) in the background
    now, as « /plan » did on the old page. Answers 202 at once; a rebuild already running is left to end."""
    _m.refresh_plan(force=True)
    return 202, {"started": True}


@route("GET", "/projects/folders", CONFIGURATOR)
def browse_folders(request):
    """The sub-folders of `?path=` (never files), sorted, with the `parent` to go up. Without a path: the starting
    points (home, documents, drives) and an empty `parent`. Refused with the reason when the folder cannot be read. For
    the person at this machine only: it shows the disk."""
    listing = _m.list_folders(request.query.get("path", ""))
    return {
        "path": listing["chemin"],
        "parent": listing["parent"],
        "folders": [{"name": entry["nom"], "path": entry["chemin"]} for entry in listing["dossiers"]],
        "truncated": bool(listing.get("tronque")),
    }


CLAUDE_FOUND = {
    "contexte": "context",
    "regles": "rules",
    "skills": "skills",
    "commandes": "commands",
    "agents": "agents",
}


def _claude_found(found):
    """What a folder holds on Claude's side, in English names: `context` and `rules` are file paths, the others lists of
    {name, description, path}."""
    view = {}
    for french, english in CLAUDE_FOUND.items():
        items = found.get(french) or []
        view[english] = [
            {"name": item["nom"], "description": item.get("description") or "", "path": item["chemin"]}
            if isinstance(item, dict)
            else item
            for item in items
        ]
    return view


@route("GET", "/projects/claude", CONFIGURATOR)
def detect_claude_project(request):
    """What the folder `?path=` holds of a Claude project (CLAUDE.md, a `.claude/` folder): `is_claude_project`, a
    `summary` sentence and the `found` lists. Nothing is written."""
    path = request.query.get("path", "").strip()
    if not path:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("path"))
    folder = Path(path).expanduser()
    problem = workspaces.diagnostic(folder)
    if problem:
        raise ApiError(400, "invalid_request", problem)
    found = claude_project.detect(folder)
    empty = claude_project.is_empty(found)
    return {
        "path": str(folder),
        "is_claude_project": not empty,
        "summary": "" if empty else claude_project.summary(found),
        "found": _claude_found(found),
    }


CLAUDE_IMPORT_MODES = {"in_place": "ici", "copy": "copie"}


@route("POST", "/projects/import-claude", CONFIGURATOR)
def import_claude_project(request):
    """{"path", "mode": "in_place" | "copy", "to": optional folder for the copy, "name": optional}. `in_place`: Lutin
    works in the folder itself; `copy`: in a copy, and the original is never touched. The folder joins the list and
    becomes the current one, unless an answer is being written elsewhere (`current` then stays and `selected` is
    false)."""
    body = request.body
    if (
        set(body) - {"path", "mode", "to", "name"}
        or not isinstance(body.get("path"), str)
        or not body["path"].strip()
        or any(not isinstance(body.get(key, ""), str) for key in ("to", "name"))
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("path, mode, to, name"))
    if body.get("mode") not in CLAUDE_IMPORT_MODES:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("mode", "in_place, copy")
        )
    done = _m.import_claude_project(
        body["path"], CLAUDE_IMPORT_MODES[body["mode"]], body.get("to", ""), body.get("name", "")
    )
    return dict(
        _projects_view(), mode=body["mode"], path=done["chemin"], summary=done["resume"], selected=bool(done["actif"])
    )


@route("POST", "/projects/{id}/select", SESSION)
def select_project(request):
    """Makes this folder the one the next conversations work in. A running answer keeps its own folder (F-3a)."""
    _m.choose_work(request.params["id"])
    return _projects_view()


def _previous_assistant(found):
    """What another assistant left in a folder (lutin.migrate.describe), under English names."""
    return {
        "conversations": int(found.get("conversations") or 0),
        "memory": list(found.get("memoire") or []),
        "skills": int(found.get("skills") or 0),
        "settings": bool(found.get("reglages")),
    }


@route("GET", "/projects/{id}/preview", SESSION)
def project_preview(request):
    """What Lutin finds and uses in this folder, said after it is added (parity with the old page): `{id, error, files,
    truncated, reads, conversation_copies, git, previous_assistant}`. `previous_assistant`: another assistant's data
    found there (null when none), with `new` what Lutin does not have yet and `to_take_over` whether there is any (POST
    /takeover brings it). `error`: the folder cannot be read (a network share switched off…). Nothing is written."""
    seen = _m.work_preview(request.params["id"])
    if seen.get("erreur"):
        return {
            "id": seen["id"],
            "error": seen["erreur"],
            "files": 0,
            "truncated": False,
            "reads": [],
            "conversation_copies": 0,
            "git": False,
            "previous_assistant": None,
        }
    old = seen.get("ancien")
    previous = None
    if old:
        new = old.get("nouvelles") or {}
        previous = dict(
            _previous_assistant(old),
            folder=old.get("dossier", ""),
            to_take_over=bool(old.get("a_reprendre")),
            new={
                "conversations": int(new.get("conversations") or 0),
                "memory": int(new.get("memoire") or 0),
                "skills": int(new.get("skills") or 0),
            },
        )
    return {
        "id": seen["id"],
        "error": "",
        "files": int(seen.get("fichiers") or 0),
        "truncated": bool(seen.get("tronque")),
        "reads": list(seen.get("lus") or []),
        "conversation_copies": int(seen.get("copies") or 0),
        "git": bool(seen.get("git")),
        "previous_assistant": previous,
    }


@route("POST", "/projects/{id}/move", CONFIGURATOR)
def move_project(request):
    """`{"parent": "D:/work", "name"?: "new name"}`: moves the folder, its files with it, and updates the list (parity
    with the old page). Refused while an answer works in it. Answers the projects with `old_path`, `new_path` and `left`
    (what could not be moved, kept where it was)."""
    body = request.body
    if (
        set(body) - {"parent", "name"}
        or not isinstance(body.get("parent"), str)
        or not body["parent"].strip()
        or not isinstance(body.get("name", ""), str)
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("parent, name"))
    moved = _m.move_work(request.params["id"], body["parent"].strip(), body.get("name", "").strip())
    return dict(
        _projects_view(),
        old_path=moved.get("ancien", ""),
        new_path=moved.get("nouveau", ""),
        left=[str(item) for item in moved.get("restes") or []],
    )


@route("PATCH", "/projects/{id}", CONFIGURATOR)
def change_project_path(request):
    """`{"path": "E:/code/site"}`: the folder was moved by hand, this is where it is now. Nothing is moved.
    Or any of `{"instructions": text, "preset": {"model", "engine", "mode", "num_ctx"}, "secret_ids": [names]}`: the
    project's settings (after the data update M-4, else 409). Instructions guide the model; they grant no right.
    What the project sets aside is left as it is, whatever the preset says: it has its own route (`/tools`)."""
    settings = {"instructions", "preset", "secret_ids"}
    if request.body and set(request.body) <= settings:
        if not _projects._ready():
            raise ApiError(
                409,
                "projects_not_migrated",
                _t("Les réglages d'un projet arrivent avec la mise à jour des données : accepte-la dans Réglages."),
            )
        try:
            _projects.update_settings(request.params["id"], **request.body)
        except LookupError as missing:
            raise ApiError(404, "not_found", str(missing)) from missing
        except ValueError as refused:
            raise ApiError(400, "invalid_request", str(refused)) from refused
        return _projects_view()
    if set(request.body) != {"path"} or not isinstance(request.body["path"], str) or not request.body["path"].strip():
        raise ApiError(
            400, "invalid_request", _t("Champs acceptés : {}.").format("path, instructions, preset, secret_ids")
        )
    _m.change_work_path(request.params["id"], request.body["path"].strip())
    return _projects_view()


def _tools_view(ident):
    """What a project may use: its skills, and the connectors of this machine that are turned on."""
    from .. import mcp

    entry = next((e for e in _m.works_state()["liste"] if e["id"] == ident), None)
    found = _projects.get(ident)
    if entry is None or found is None:
        raise ApiError(404, "not_found", _t("Projet inconnu."))
    skills_off, connectors_off = (set(found["preset"].get(key) or ()) for key in _projects.SET_ASIDE)
    return {
        "skills": [
            {"name": name, "title": title, "on": name not in skills_off}
            for name, title in _m.list_skills(entry["chemin"])
        ],
        "connectors": [
            {
                "id": connector["id"],
                "name": connector["nom"],
                "active": bool(connector["actif"]),
                "read_only": bool(connector["lecture_seule"]),
                "tools": sum(1 for tool in connector["outils"] if tool["autorise"]),
                "on": connector["id"] not in connectors_off,
            }
            for connector in mcp.view()
        ],
    }


@route("GET", "/projects/{id}/tools", SESSION)
def project_tools(request):
    """The skills of the project's folder and the connectors of this machine, each with `on`: whether the project uses it.
    `active` and `tools` (the tools allowed one by one) come from the connector itself."""
    _settings_ready()
    return _tools_view(request.params["id"])


@route("PUT", "/projects/{id}/tools", CONFIGURATOR)
def set_project_tools(request):
    """`{"skills_off": [names], "connectors_off": [ids]}`, one or both: what the project sets aside. The model is no longer
    shown those skills, and may no longer call those connectors in the conversations of the project. Nothing is deleted."""
    _settings_ready()
    body = request.body
    if not body or set(body) - set(_projects.SET_ASIDE) or not all(isinstance(names, list) for names in body.values()):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(_projects.SET_ASIDE)))
    try:
        _projects.set_aside(request.params["id"], **body)
    except LookupError as missing:
        raise ApiError(404, "not_found", str(missing)) from missing
    except (TypeError, ValueError) as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused
    return _tools_view(request.params["id"])


# The export of a project and its import into a project of this machine (ADR 0029 point 5, `project_transfer`): one .zip
# with its settings, its memory and its permissions, never its files, conversations or secret values. Both are for the
# machine itself: the file holds the project's memory, and an import may grant permissions.
def _settings_ready():
    if not _projects._ready():
        raise ApiError(
            409,
            "projects_not_migrated",
            _t("Les réglages d'un projet arrivent avec la mise à jour des données : accepte-la dans Réglages."),
        )


@route("GET", "/projects/{id}/export", CONFIGURATOR)
def project_export(request):
    """The .zip of the project: lutin-project.json, memory.json, INSTRUCTIONS.md."""
    from .. import project_transfer

    _settings_ready()
    try:
        data = project_transfer.export_zip(request.params["id"])
    except LookupError as missing:
        raise ApiError(404, "not_found", str(missing)) from missing
    name = project_transfer.file_name(_projects.get(request.params["id"]) or {})
    return Binary(data, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})


@route("POST", "/projects/{id}/import", CONFIGURATOR, raw=True, limit=20 * 1024 * 1024)
def project_import(request):
    """The bytes of a .zip made by « export » as the body. `?dry_run=0` writes (a dry run otherwise); `?permissions=1`
    takes the permissions too. Answers what came in, or would: {dry_run, name, exported, instructions, preset,
    secret_names, permissions, memory}."""
    from .. import project_transfer

    _settings_ready()
    try:
        return project_transfer.import_into(
            request.params["id"],
            request.raw,
            dry_run=request.query.get("dry_run", "1") != "0",
            permissions=request.query.get("permissions") == "1",
        )
    except LookupError as missing:
        raise ApiError(404, "not_found", str(missing)) from missing
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused


# The data of another assistant (an earlier Lutin, a folder of the same layout, or its .zip): what can be taken over,
# then the taking over, the present state kept in a .zip first (lutin.migrate). Parity with the old page; also `lutin
# migrate`. A folder or an archive that cannot be read is a 400 (MigrationError).
TAKEOVER_CHOICES = {"conversations": "conversations", "memory": "memoire", "skills": "skills", "settings": "reglages"}


@route("POST", "/takeover/detect", CONFIGURATOR)
def takeover_detect(request):
    """`{"path", "skills_folder"?}`: what that folder or archive holds (`conversations`, `memory`, `skills`,
    `settings`), the folder it was read from, the projects where its skills can go and the folder they go to by default
    (`target_skills`). Nothing is written."""
    body = request.body
    if (
        set(body) - {"path", "skills_folder"}
        or not isinstance(body.get("path"), str)
        or not body["path"].strip()
        or not isinstance(body.get("skills_folder", ""), str)
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("path, skills_folder"))
    found = _m.resume_detect(body["path"].strip(), body.get("skills_folder", ""))
    return dict(
        _previous_assistant(found),
        skills_folder=str(found.get("dossier_skills") or ""),
        folder=str(found.get("dossier_utilise") or ""),
        projects=[
            {"id": entry["id"], "name": entry["nom"], "path": entry["chemin"]} for entry in found.get("travaux", [])
        ],
        current=found.get("actif") or "",
        target_skills=str(found.get("cible_skills") or ""),
    )


@route("POST", "/takeover", CONFIGURATOR)
def takeover(request):
    """`{"path", "choices": ["conversations", "memory", "skills", "settings"], "overwrite"?, "project"?,
    "skills_folder"?, "confirm": true}`: takes over what is chosen. The present data is kept in a .zip first; a memory
    file that differs from Lutin's is put beside it, not over it, unless `overwrite`. `project`: the project whose
    folder receives the skills (the current one by default). Answers `{summary: [lines]}`."""
    body = request.body
    choices = body.get("choices")
    if (
        set(body) - {"path", "choices", "overwrite", "project", "skills_folder", "confirm"}
        or not isinstance(body.get("path"), str)
        or not body["path"].strip()
        or not isinstance(choices, list)
        or not choices
        or any(choice not in TAKEOVER_CHOICES for choice in choices)
        or not isinstance(body.get("overwrite", False), bool)
        or not isinstance(body.get("project", ""), str)
        or not isinstance(body.get("skills_folder", ""), str)
    ):
        raise ApiError(
            400,
            "invalid_request",
            _t("Champs acceptés : {}.").format(
                "path, choices (conversations, memory, skills, settings), overwrite, project, skills_folder, confirm"
            ),
        )
    if body.get("confirm") is not True:
        raise ApiError(
            400,
            "confirmation_required",
            _t("La reprise modifie les données de Lutin (une sauvegarde est faite avant) : confirme pour la lancer."),
        )
    report = _m.resume_import(
        body["path"].strip(),
        [TAKEOVER_CHOICES[choice] for choice in choices],
        body.get("skills_folder", ""),
        body.get("overwrite", False),
        body.get("project", ""),
    )
    summary = report.get("resume") or []
    return {
        "summary": [
            str(line)
            for line in (summary if isinstance(summary, list) else str(summary).splitlines())
            if str(line).strip()
        ]
    }


@route("DELETE", "/projects/{id}", CONFIGURATOR)
def remove_project(request):
    """Takes the folder out of the list. Nothing in it is deleted, except with `?clean=1`: the copies of conversations
    that Lutin itself wrote there, never another file."""
    result = _m.remove_work(request.params["id"], request.query.get("clean") == "1")
    # a folder added again later starts with nothing granted (ADR 0044)
    project_permissions.revoke(request.params["id"])
    outbound_policy.forget(request.params["id"])
    return dict(_projects_view(), copies_removed=result.get("copies_supprimees", 0))
