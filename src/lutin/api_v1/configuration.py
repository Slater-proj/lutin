"""The routes of Lutin's own settings: the status the page draws itself from, the settings and the interface language,
the backup of Lutin's data, the strict offline mode and the web search keys (with « Verify », a web search shown without
the model)."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .. import app_context as _context
from .. import gate
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import i18n
from .. import machines as machine_registry
from .. import offline
from .. import produced_files
from .. import turn_state
from ..i18n import t as _t
from .routing import ACCESS_LEVELS, ApiError, Binary, CONFIGURATOR, SESSION, route
from .lutin_version import _new_version


# --------------------------------------------------------------------------------------------------------------- status
def _turns_view():
    """`turn_state.snapshot()`, each turn also saying what it is: `holder` is "task" (a scheduled task at work),
    "mission" or "conversation" (an answer, whoever asked for it), and `name` the name of the task or mission, or the
    title of the conversation. A page that waits for the engine tells the person what it waits for."""
    from .. import mission, scheduled_tasks, store

    turns = turn_state.snapshot()
    if not turns:
        return turns
    working = dict(scheduled_tasks.RUNNING)
    tasks = {
        task["derniere_conv"]: task
        for task in scheduled_tasks.read()
        if task["id"] in working and task.get("derniere_conv")
    }
    missions = {entry["conv"]: entry for entry in mission.read() if entry.get("lie") and entry.get("conv")}
    for turn in turns:
        ident = turn["conversation"]
        if ident in tasks:
            turn["holder"], turn["name"] = "task", str(tasks[ident].get("nom") or "")
        elif ident in missions:
            turn["holder"], turn["name"] = "mission", str(missions[ident].get("nom") or "")
        else:
            try:
                summary = store.summary(ident)
            except sqlite3.Error:  # the title is a courtesy: the status never fails for it
                summary = None
            turn["holder"], turn["name"] = "conversation", str((summary or {}).get("titre") or "")
    return turns


def in_front(request):
    """Is the browser on the machine of Lutin, with a screen? Elsewhere, « open » would open a window nobody sees. It only says
    what to show: the routes that open declare their right."""
    return bool(request.handler._strict_configurator() and produced_files.opening_possible())


@route("GET", "/status", SESSION)
def status(request):
    """What the page needs to draw itself: who is asking, which engine and model answer, what is running. Deliberately
    small: each area has its own routes."""
    settings = _m.settings()
    engine = _m.current_engine(settings)
    state = _m.engine_state()
    from .. import access

    return {
        "version": _m.VERSION,
        # A newer Lutin announced by the launch check, for the banner (null: none, or ignored).
        "new_version": _new_version(),
        "restart": {
            "needed": bool(access.restart_needed()),
            "possible": bool(access.can_restart()),
        },  # a change waits for the next start
        "language": i18n.language(),
        "access": {
            "level": ACCESS_LEVELS.get(_m.SECURITY.niveau, _m.SECURITY.niveau),
            "can_configure": bool(request.handler._configurator()),
            # a device paired without the write right (SECURITY-017): the page hides what it may not do
            "read_only": bool(request.handler._read_only_device()),
            # what only this machine may change (access level, pairing, remote administration): the `local` routes
            "here": bool(request.handler._strict_configurator()),
            # in a container, what is done « on Lutin's machine » is a command: the page gives it
            "docker": bool(access.in_docker()),
        },
        "offline": bool(offline.is_active()),
        # `place`: this_machine, local_network or internet, so that every screen says where the answers come from
        "engine": {
            "id": engine.id,
            "name": engine.name,
            "running": bool(state["actif"]),
            "place": gate.place_shown(engine),
        },
        "model": str(settings.get("modele") or ""),
        "automatic": bool(settings.get("routage")),  # a model is chosen for each question
        "installed_models": list(state["installes"]),
        "workspace": {"path": str(_context.root())},
        "can_open_files": in_front(request),  # « Open » asks this machine's system to open a file
        "active_turns": sorted(_m.ACTIVE_TURNS),
        # Where each running turn is: running, waiting_approval, stalled or cancelled, and in which part of the loop
        # (turn_state.py).
        "turns": _turns_view(),
        "pending_approvals": sorted({a.conv for a in _m.PendingApproval.PENDING.values() if a.conv}),
    }


# ------------------------------------------------------------------------------------------------------------- settings
# The settings (defaults of new conversations, and settings of this machine) under their v1 names: {v1 name: (stored
# key, kind)}. A kind ending with "?" also accepts null, which means « automatic ». The names of engine parameters
# (num_ctx, top_p…) are kept: they are the engines' own names. tests/test_api_v1_settings.py compares this table with
# lutin.core.REGLAGES_DEFAUT: a setting added without a v1 name fails a test.
SETTINGS = {
    "model": ("modele", "string"),
    "engine": ("moteur", "string"),
    "fallback_chain": ("repli_fournisseurs", "strings"),
    "machine": ("machine", "string"),
    "models_by_engine": ("modeles_par_moteur", "object"),
    "auxiliary_model": ("modele_annexe", "string"),
    "auxiliary_models": ("modeles_annexes", "object"),
    "embedding_model": ("modele_embeddings", "string"),
    "mode": ("mode", "string"),
    "advanced": ("avance", "boolean"),
    "web": ("web", "boolean"),
    "dry_run": ("essai_a_blanc", "boolean"),
    "thinking": ("reflexion", "boolean"),
    "thinking_steps": ("reflexion_tours", "string"),
    "max_steps": ("tours_max", "integer"),
    "auto_approve_writes": ("auto_ecriture", "boolean"),
    "auto_approve_commands": ("auto_commandes", "boolean"),
    "docker_image": ("docker_image", "string"),
    "docker_network": ("docker_reseau", "boolean"),
    "num_ctx": ("num_ctx", "integer"),
    "num_ctx_auto": ("fenetre_auto", "boolean?"),
    "num_ctx_by_model": ("fenetres_par_modele", "object"),
    "num_predict": ("num_predict", "integer"),
    "temperature": ("temperature", "number?"),
    "top_p": ("top_p", "number?"),
    "top_k": ("top_k", "number?"),
    "min_p": ("min_p", "number?"),
    "repeat_penalty": ("repeat_penalty", "number?"),
    "num_thread": ("num_thread", "integer?"),
    "keep_alive_min": ("garde_min", "integer?"),
    "resource_guard": ("garde_ressources", "boolean"),
    "ram_threshold_gb": ("seuil_ram_go", "number"),
    "disk_threshold_gb": ("seuil_disque_go", "number"),
    "data_cap_gb": ("plafond_donnees_go", "number"),
    "memory_budget_gb": ("budget_go", "number"),
    # what the person does on the PC while a model runs ("" until they say) and what they want left free (null: decided
    # by that use)
    "pc_use": ("usage_pc", "string"),
    "reserve_vram_gb": ("reserve_vram_go", "number?"),
    "reserve_ram_gb": ("reserve_ram_go", "number?"),
    "reserve_disk_gb": ("reserve_disque_go", "number?"),
    "command_ram_limit_gb": ("limite_ram_commande_go", "number"),
    "command_process_limit": ("limite_processus_commande", "integer"),
    "trash_max_gb": ("corbeille_go", "number"),
    "trash_max_days": ("corbeille_jours", "integer"),
    "snapshot_max_gb": ("instantane_max_go", "number"),
    "snapshots_per_folder": ("instantanes_par_dossier", "integer"),
    "snapshots_total_gb": ("instantanes_total_go", "number"),
    "free_for_comfyui": ("liberer_si_comfy", "boolean"),
    "machine_advice": ("conseil_machine", "boolean"),
    "routing": ("routage", "boolean"),
    "answer_place": ("lieu_reponses", "string"),  # local_only, prefer_local, prefer_online or online_only
    "online_model": ("modele_en_ligne", "string"),  # "engine|model" of the online model that answers first, "" for any
    "online_advice": ("conseil_en_ligne", "string"),  # off, economy, balanced or quality
    "self_check": ("relecture_reponse", "boolean"),  # rereads a hard answer before saying nothing (agent/self_check.py)
    "cluster": ("cluster", "boolean?"),
    "conversation_backup": ("copie_conversations", "boolean"),
    "long_memory": ("memoire_longue", "string"),
    "progress_sheet_share": ("fiche_part", "integer"),
    "progress_sheet_scribe": ("fiche_scribe", "boolean"),
    "auto_recall": ("rappels_auto", "string"),
    "semantic_search": ("recherche_sens", "boolean"),
    "project_file_index": ("index_fichiers_projet", "boolean"),
    "project_maps": ("carte_projets", "object"),  # {project: "on" | "paused"} (ADR 0038)
    "disabled_tools": ("outils_desactives", "strings"),
    "tool_command_timeout_s": ("outil_delai_commande_s", "integer"),
    "tool_output_max": ("outil_sortie_max", "integer"),
    "tool_read_max": ("outil_lecture_max", "integer"),
    "tool_search_timeout_s": ("outil_chercher_delai_s", "integer"),
    "commands_without_approval": ("commandes_sans_accord", "strings"),
    "extra_ignored_folders": ("dossiers_ignores_en_plus", "strings"),
    "traces": ("traces", "string"),
    "trace_retention_days": ("traces_jours", "integer"),
    "team_mode": ("mode_equipe", "boolean"),
    "otlp_export": ("export_otlp", "boolean"),
    "otlp_endpoint": ("otlp_adresse", "string"),
    "otlp_allow_remote": ("otlp_distant", "boolean"),
    "otlp_content": ("otlp_contenu", "boolean"),
    "auto_migrate": ("migration_auto", "boolean"),
    "undo_turns": ("annulation_tours", "integer"),
    "undo_file_max_mb": ("annulation_fichier_max_mo", "integer"),
    "plan_first": ("plan_dabord", "boolean"),
    "tool_grammar": ("outils_grammaire", "boolean"),
    "loop_guard": ("garde_boucles", "string"),
    "learning_auto": ("apprentissage_auto", "strings"),
    "locked_skills": ("competences_verrouillees", "strings"),
    "curator": ("curateur", "boolean"),
    "curator_days": ("curateur_jours", "integer"),
}
# Settings whose value is a word: {v1 name: {stored word: v1 word}}. Tool names (disabled_tools) are what the models
# see: not translated (ADR 0007).
SETTING_WORDS = {
    "mode": {
        "polyvalent": "general",
        "technique": "technical",
        "scenario": "scenario",
        "recherche": "research",
        "discussion": "chat",
    },
    "thinking_steps": {"toujours": "always", "premier": "first"},
    "long_memory": {
        "resume": "summary",
        "fichier": "file",
        "demander": "ask",
    },  # all three accepted, all mean the progress sheet (ADR 0019): read back as « file »
    "auto_recall": {"scenario": "scenario", "toujours": "always", "jamais": "never"},
    "traces": {"metadonnees": "metadata", "contenu": "content", "aucune": "off"},
    "loop_guard": {"strict": "strict", "normal": "normal", "souple": "lenient"},
}
KINDS = {
    "boolean": lambda v: isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "string": lambda v: isinstance(v, str),
    "strings": lambda v: isinstance(v, list) and all(isinstance(item, str) for item in v),
    "object": lambda v: isinstance(v, dict) and all(isinstance(item, str) for item in v.values()),
}


def _settings(stored):
    shown = {}
    for name, (key, _) in SETTINGS.items():
        value = stored.get(key)
        shown[name] = SETTING_WORDS[name].get(value, value) if name in SETTING_WORDS else value
    return shown


@route("GET", "/language", SESSION)
def language(request):
    """The language of the page and of the messages: `language` is the one in use, `choice` what was chosen (`fr`, `en`,
    or `auto` to follow the system)."""
    return {"language": i18n.language(), "choice": i18n.configured_language() or "auto"}


@route("PATCH", "/language", SESSION)
def set_language(request):
    """{"language": "fr" | "en" | "auto"}. The pages read the language when they load: the caller loads the page
    again."""
    value = request.body.get("language")
    if value not in ("fr", "en", "auto"):
        raise ApiError(400, "invalid_request", _t("Langue inconnue (fr, en ou auto)."))
    i18n.save_language(value)
    return {"language": i18n.language(), "choice": i18n.configured_language() or "auto"}


@route("GET", "/settings", SESSION)
def settings(request):
    """The current settings, as PATCH /settings takes them."""
    return _settings(_m.settings())


# What may run without an approval, which tools exist and how long a command may run: a stronger « allow » than an
# approval rule, so the same right (configurator) changes them, on a route of their own (decided by the maintainer on
# 2026-11-24, review of 1.0).
# The settings only whoever can configure Lutin changes: what the tools may do, the agreement to migrate the data
# at start (auto_migrate is the same agreement as POST /data-migrations), and what widens power or destroys data.
TOOL_SAFETY = (
    "commands_without_approval",
    "disabled_tools",
    "tool_command_timeout_s",
    "auto_migrate",
    # team mode starts workers that write files and run checks on their own (ADR 0028)
    "team_mode",
    # what leaves the machine (OBS-006): only whoever can configure Lutin turns the export on or points it somewhere
    "otlp_export",
    "otlp_endpoint",
    "otlp_allow_remote",
    "otlp_content",
    # Review of 2.0: a paired device (session right) must not widen what Lutin may do on its own, open the network of the
    # workspace, record message text, route a turn to another engine or lower a bound that purges data. The settings
    # of the chat (model, engine, machine, mode, web, thinking...) stay with the session: they are chosen in a
    # conversation and only change what that person sees. The per-conversation options (auto_approve_* in
    # /conversations/{id}/options) are the documented way to let one conversation act alone; these two are the
    # general defaults.
    "auto_approve_writes",
    "auto_approve_commands",
    "docker_network",
    "docker_image",
    "traces",
    "trace_retention_days",
    "trash_max_gb",
    "trash_max_days",
    "snapshot_max_gb",
    "snapshots_per_folder",
    "snapshots_total_gb",
    "undo_turns",
    "undo_file_max_mb",
    "learning_auto",
    "curator",
    "curator_days",
    "locked_skills",
    "cluster",
    "fallback_chain",
    "command_ram_limit_gb",
    "command_process_limit",
    # Turning off a safeguard needs the same right as widening power (decided by the maintainer before 2.0.0rc1): the
    # guard of the machine resources, the guard against a model that loops, and the copy of the conversations.
    "resource_guard",
    "loop_guard",
    "conversation_backup",
    # the thresholds of that guard empty it as surely as turning it off, and a lower data cap purges the file backups
    "ram_threshold_gb",
    "disk_threshold_gb",
    "data_cap_gb",
    # « Only this machine » is a promise about what leaves it: a paired device must not lift it for everybody
    "answer_place",
)


@route("PATCH", "/settings", SESSION)
def update_settings(request):
    """Changes some settings: {"temperature": 0.4, "web": false}. All or nothing: one unknown name or one value of the
    wrong kind and nothing is written. A `num_ctx` alone is for every model; with `"num_ctx_auto": true`, for the model in use
    alone. The values are then checked and bounded by the function the French route calls;
    the answer is every setting as it now stands. A `model` without `routing` turns `routing` off: a model picked by hand is
    never replaced. The settings of TOOL_SAFETY are refused here: they go through PATCH /settings/tool-safety."""
    reserved = sorted(set(request.body) & set(TOOL_SAFETY))
    if reserved:
        raise ApiError(
            400,
            "invalid_request",
            _t("Réglage à changer par PATCH /settings/tool-safety (droit de configurer Lutin) : {}.").format(
                ", ".join(reserved)
            ),
        )
    return _patch_settings(request.body)


@route("PATCH", "/settings/tool-safety", CONFIGURATOR)
def update_tool_safety(request):
    """The settings of TOOL_SAFETY, for whoever can configure Lutin; the answer is every setting as it now stands."""
    others = sorted(set(request.body) - set(TOOL_SAFETY))
    if others:
        raise ApiError(400, "invalid_request", _t("Réglage inconnu : {}.").format(", ".join(others)))
    return _patch_settings(request.body)


def _patch_settings(body):
    changed = {}
    unknown = sorted(set(body) - set(SETTINGS))
    if unknown:
        raise ApiError(400, "invalid_request", _t("Réglage inconnu : {}.").format(", ".join(unknown)))
    if not body:
        return _settings(_m.settings())
    for name, value in body.items():
        key, kind = SETTINGS[name]
        words = {v1: stored for stored, v1 in SETTING_WORDS.get(name, {}).items()}
        expected = ", ".join(words) if words else kind.rstrip("?") + (" or null" if kind.endswith("?") else "")
        if not ((value is None and kind.endswith("?")) or (value is not None and KINDS[kind.rstrip("?")](value))) or (
            words and value not in words
        ):
            raise ApiError(
                400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format(name, expected)
            )
        changed[key] = words[value] if words else value
    if "modele" in changed and "routage" not in changed:
        changed["routage"] = False  # a model picked by hand is the one that answers: the automatic choice stops
    stored = _m.save_settings(changed)
    if "mode_equipe" in changed:  # a running team is paused, or goes on, now rather than at the next start
        from .. import team

        team.switch_changed(bool(stored.get("mode_equipe")))
    if changed.get("cluster") is False:
        # Multi-machine mode switched off: no model and no conversation of another machine is kept.
        machine_registry.clear_lists()
    return _settings(stored)


# --------------------------------------------------------------------------------------------------------------- backup
# One .zip of the data (settings, conversations, memory), and putting one back (docs/modernization/PARITY.md, item 3).
# Both need `configurator`: an archive holds every conversation and the memory (the old page let any session download
# it: tightened here). A restore keeps the state before it in a zip of its own and asks for a restart.
def _backup_folders():
    config = _m.config_path()
    return {"config": config.parent if config else None, "donnees": _m.DATA, "memoire": _m.MEMORY}


@route("GET", "/backup/where", SESSION)
def backup_where(request):
    """Where this Lutin keeps its data: the folders a backup takes, and the folder of the backups made before a
    migration or a restore."""
    folders = _backup_folders()
    return {
        "config": str(folders["config"] or ""),
        "data": str(folders["donnees"]),
        "memory": str(folders["memoire"]),
        "backups": str(Path(_m.DATA) / "sauvegardes"),
    }


@route("GET", "/backup", CONFIGURATOR)
def backup_download(request):
    """The .zip of the data, to keep elsewhere (lutin restore, or POST /backup/restore, puts it back)."""
    import io
    from datetime import datetime
    from .. import backup

    buffer = io.BytesIO()
    try:
        backup.export(_backup_folders(), buffer)
    except backup.BackupError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None
    name = "lutin-backup-{}.zip".format(datetime.now().strftime("%Y%m%d-%H%M%S"))
    return Binary(buffer.getvalue(), "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})


@route("POST", "/backup/restore", CONFIGURATOR, raw=True, limit=1024**3)
def backup_restore(request):
    """The bytes of a .zip made by Lutin as the body: checked whole before anything is written, the state before it kept
    in donnees/import/, then put back. Answers {files, files_blocked, memories, memories_problem, work, work_problem,
    kept_before, access_kept, version, date, restart_needed}: `files_blocked` names those another program held,
    `memories` counts those that came back, `memories_problem` says why they could not.
    `work` counts the scheduled tasks, missions, goals, heartbeats and recipes that came back, all paused, and the
    creations. The access level and the remote administration stay those of this machine; `access_kept` is true when the
    backup had others."""
    import io
    from .. import access

    done = access.restore_stream(io.BytesIO(request.raw), len(request.raw))
    return {
        "files": done["fichiers"],
        "files_blocked": done["fichiers_bloques"],
        "memories": done["memoires"],
        "memories_problem": done["memoires_probleme"],
        "work": {
            "scheduled_tasks": done["travail"].get("scheduled", 0),
            "missions": done["travail"].get("mission", 0),
            "goals": done["travail"].get("goal", 0),
            "heartbeats": done["travail"].get("heartbeat", 0),
            "recipes": done["travail"].get("recipe", 0),
            "creations": done["travail"].get("creation", 0),
        },
        "work_problem": done["travail_probleme"],
        "kept_before": done["secours"],
        "access_kept": bool(done["acces_garde"]),
        "version": done["version"],
        "date": done["date"],
        "restart_needed": bool(done.get("redemarrage_necessaire")),
    }


# -------------------------------------------------------------------------------------------------- strict offline mode
# The switch of lutin.offline: no connection leaves for the Internet, only this machine and the services the person set
# up. Anyone with a session may turn it on (it only takes something away); turning it off needs `configurator`, as on
# the old page: a paired phone cannot open this machine to the network. LUTIN_HORS_LIGNE=1 forces it for the whole
# launch: the page then says so and nothing can turn it off.
OFFLINE_BLOCKS = ("web_search", "online_catalogue", "model_downloads", "lutin_update", "third_party_skills")


def _offline_view(request):
    forced = offline._truthy(os.environ.get("LUTIN_HORS_LIGNE", ""))
    return {
        "active": bool(offline.is_active()),
        "forced": forced,
        "can_turn_off": bool(request.handler._configurator()) and not forced,
        "allowed_hosts": sorted(offline.allowed_hosts()),
        "blocks": list(OFFLINE_BLOCKS),
    }


@route("GET", "/offline", SESSION)
def offline_state(request):
    """Whether strict offline mode is on: `active`, `forced` by LUTIN_HORS_LIGNE (nothing turns it off then), whether
    this caller `can_turn_off` it, the `allowed_hosts` Lutin still speaks to, and what it `blocks`."""
    return _offline_view(request)


@route("POST", "/offline", SESSION)
def offline_on(request):
    """Turns strict offline mode on (kept in config.json). 409 `not_available` when this launch has no configuration
    file."""
    try:
        offline.set_mode(True)
    except ValueError as missing:
        raise ApiError(409, "not_available", str(missing)) from None
    return _offline_view(request)


@route("DELETE", "/offline", CONFIGURATOR)
def offline_off(request):
    """Turns strict offline mode off, from this machine only. 409 `forced` when LUTIN_HORS_LIGNE keeps it on for this
    launch."""
    if offline._truthy(os.environ.get("LUTIN_HORS_LIGNE", "")):
        raise ApiError(409, "forced", _t("Le mode hors ligne est imposé par LUTIN_HORS_LIGNE=1 pour ce lancement."))
    try:
        offline.set_mode(False)
    except ValueError as missing:
        raise ApiError(409, "not_available", str(missing)) from None
    return _offline_view(request)


# ----------------------------------------------------------------------------------------------------------- web search
# Where a web search goes (lutin.web_search, lutin.web): the engines in the order they are tried (the ones the person
# set up first, then DuckDuckGo and Bing), a SearXNG of their own (the one local address a search may reach) and the
# personal keys of Brave, Tavily, Exa and Perplexity. A key is never sent back: only whether one is kept and its last
# four characters. Changing them is `configurator`, as on the old page (a key is a secret, the address opens a host of
# the network).
WEB_SEARCH_KEYS = ("brave", "tavily", "exa", "perplexity")


def _web_search_view(request):
    from .. import web_search

    kept = web_search.view()
    return {
        "searxng": kept["searxng"],
        "keys": [
            {"provider": name, "kept": bool(kept[name]), "ends_with": kept[name + "_fin"]} for name in WEB_SEARCH_KEYS
        ],
        "engines": [
            {
                "id": e["nom"],
                "configured": bool(e["configure"]),
                "paused_s": int(e["en_pause_s"]),
                "at_home": web_search.is_at_home(e["nom"]),
            }
            for e in _m.etat_moteurs_recherche()
        ],
        "can_configure": bool(request.handler._configurator()),
        "offline": bool(offline.is_active()),
    }


@route("GET", "/web-search", SESSION)
def web_search_state(request):
    """How the web is searched: `searxng` (its address, or ""), the `keys` kept (`{provider, kept, ends_with}`, never
    the key), the `engines` in the order they are tried (`{id, configured, paused_s, at_home}`: paused a few minutes
    after giving nothing; at home = the query stays on the local network), whether this caller `can_configure`, and
    `offline`."""
    return _web_search_view(request)


@route("PATCH", "/web-search", CONFIGURATOR)
def web_search_change(request):
    """Changes `searxng` (an http(s) address, "" to remove it) and/or `keys` `{brave?, tavily?, exa?, perplexity?}` (""
    removes a key). Fields left out are untouched. 400 `invalid_request` for an address or a key that cannot be one."""
    from .. import web_search

    body, change = request.body, {}
    if "searxng" in body:
        change["searxng"] = str(body.get("searxng") or "")[:500]
    keys = body.get("keys") or {}
    if not isinstance(keys, dict) or set(keys) - set(WEB_SEARCH_KEYS):
        raise ApiError(400, "invalid_request", _t("Fournisseur inconnu."))
    for name, value in keys.items():
        change[name + "_cle"] = str(value or "")[:400]
    web_search.save(**change)
    return _web_search_view(request)


@route("POST", "/web-search/test", SESSION)
def web_search_test(request):
    """« Test the search »: asks each engine separately, at once (at most 40 s), without changing their pauses. Answers
    {results: [{id, ok, count, ms, error, example}]}. 409 `offline` in strict offline mode: nothing would leave."""
    if offline.is_active():
        raise ApiError(
            409,
            "offline",
            _t("Mode hors ligne strict : impossible de {}. Désactive-le pour continuer (lutin offline off).").format(
                _t("tester la recherche web")
            ),
        )
    return {
        "results": [
            {
                "id": r["nom"],
                "ok": bool(r["ok"]),
                "count": int(r["nombre"]),
                "ms": int(r["ms"]),
                "error": str(r["erreur"]),
                "example": str(r["exemple"]),
            }
            for r in _m.tester_moteurs_recherche()
        ]
    }


# « Verify »: the raw results of a web search for the question asked, without the model (PARITY.md, item 18).
@route("POST", "/web-search/preview", SESSION)
def web_search_preview(request):
    """« Verify »: `{q}` (the question asked) searched on the web, the raw results shown to the person and never sent to
    the model. What is personal is taken out of the query first (`removed`); `reasons` says why an engine gave nothing.
    409 `offline`."""
    from .. import outbound
    from .. import web
    from .. import web_search

    query = str(request.body.get("q") or "").strip()[:300]
    if len(query) < 2:
        raise ApiError(
            400, "invalid_request", _t("Écris quelques mots à chercher, par exemple /web prix du kWh en France.")
        )
    if offline.is_active():
        raise ApiError(
            409,
            "offline",
            _t("Mode hors ligne strict : impossible de {}. Désactive-le pour continuer (lutin offline off).").format(
                _t("tester la recherche web")
            ),
        )
    clean, removed = outbound.clean_query(query)
    found, reasons = (
        web.search_results(clean or query, 8)
        if clean
        else ([], [_t("requête vide une fois les données personnelles retirées")])
    )
    return {
        "query": clean,
        "removed": list(removed),
        "reasons": list(reasons),
        "results": [
            {
                "title": x.get("titre", ""),
                "url": x.get("url", ""),
                "extract": str(x.get("extrait", ""))[:300],
                "date": x.get("date", ""),
                "source": x.get("source", ""),
                "domain": web_search.domain(x.get("url", "")),
            }
            for x in found
        ],
    }
