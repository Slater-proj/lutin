"""Review of a request's changes (undo file by file) and assisted git (state, commit message, commit)."""

from datetime import datetime
from pathlib import Path
from .i18n import counted
from .i18n import t as _t
import json
import re
import secrets
import shutil
import subprocess
import time
from . import app_context as _context, gate, git_safe
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy


# --------------------------------------------------------------------------- review of a request's changes, and git
def read_utf8(f):
    try:
        return Path(f).read_bytes().decode("utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return None


def restore_file(folder, path, e, force=False):
    """Puts a file back in its state from before the request. Returns (succeeded, reason for the failure). `force`: the
    person chose this file although it was changed since (ADR 0030)."""
    try:
        f = _m.safe_path(path, ecriture=True)
    except _m.ToolError:
        return False, "chemin refusé"
    if e.get("trop_gros"):
        return False, "trop gros pour être gardé"
    if not force and e.get("apres") and _m.file_sha(f) != e["apres"]:
        return False, "modifié depuis"
    from . import skill_versions

    skill_before = skill_versions.text_before(f)  # None: not a skill
    if e.get("avant"):
        source = folder / path
        if not source.is_file():
            return False, "sauvegarde absente"
        f.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, f)
    elif f.is_file():
        # the request had created the file: to Lutin's trash, never deleted for good (V2 SECURITY-004)
        from . import trash

        try:
            trash.put(f, _context.root(), reason="undo")
        except trash.TrashError as error:
            return False, str(error)
    skill_versions.record(f, skill_before, skill_versions.text_before(f) or "", author="user", source="undo")
    return True, ""


def undoable_turns(conv):
    """The undoable turns of a conversation, oldest first: `{id, fichiers, commandes, date}`. A 1.x conversation has only
    `annulable` (its last request)."""
    listed = [e for e in conv.get("annulables") or [] if isinstance(e, dict) and e.get("id")]
    if not listed and isinstance(conv.get("annulable"), dict) and conv["annulable"].get("id"):
        listed = [conv["annulable"]]
    return [
        {
            "id": str(e["id"]),
            "fichiers": list(e.get("fichiers") or []),
            "commandes": list(e.get("commandes") or []),
            "date": e.get("date") or _turn_time(str(e["id"])),
        }
        for e in listed
    ]


def _turn_time(ident):
    try:
        return int(datetime.strptime(ident[:15], "%Y%m%d-%H%M%S").timestamp())
    except ValueError:
        return 0


def set_turns(conv, turns):
    """Writes the list back, and `annulable` (the last one) as 1.x reads it."""
    if turns:
        conv["annulables"] = turns
        conv["annulable"] = {"id": turns[-1]["id"], "fichiers": turns[-1]["fichiers"]}
    else:
        conv.pop("annulables", None)
        conv.pop("annulable", None)


def keep_turn(conv, tour, settings):
    """At the end of a turn that touched files: it joins the undoable turns, and only the last `annulation_tours` stay
    (their backups are then left to the purge)."""
    entry = {
        "id": tour["id"],
        "fichiers": sorted(tour["fichiers"]),
        "commandes": list(tour.get("commandes") or []),
        "date": int(time.time()),
    }
    from . import rewind

    rewind.mark(conv, entry["id"])
    turns = [*undoable_turns(conv), entry]
    set_turns(conv, turns[-max(1, int(settings.get("annulation_tours", 10))) :])


def manifest_of(turn_id):
    """What a turn kept of the files it changed (`fichiers`, `annule`), or None when its backups are gone."""
    manifest = _m.read_json(_m.DATA / "sauvegardes" / str(turn_id) / "_tour.json", None)
    return manifest if isinstance(manifest, dict) and isinstance(manifest.get("fichiers"), dict) else None


def changed_since(path, state):
    """Was this file changed after the turn that kept `state` of it?"""
    try:
        return bool(state.get("apres")) and _m.file_sha(_m.safe_path(path)) != state["apres"]
    except _m.ToolError:
        return True


def _find_turn(conv, turn):
    """The undoable turn `turn` (the last one when None); LookupError when there is none."""
    turns = undoable_turns(conv)
    if not turns:
        raise LookupError(_t("Aucune modification de fichier à annuler dans cette conversation."))
    if turn is None:
        return turns[-1]
    for entry in turns:
        if entry["id"] == turn:
            return entry
    raise LookupError(_t("Cette demande n'est plus annulable."))


def undoable_manifest(ident, turn=None):
    """The conversation, its backup folder, its manifest and its entry for an undoable request (the last one when `turn`
    is None); ValueError when there is none."""
    if ident in _m.ACTIVE_TURNS:
        raise ValueError("Une réponse est en cours dans cette conversation : arrête-la d'abord.")
    conv = _m.conv_read(ident)
    try:
        entry = _find_turn(conv, turn)
    except LookupError as missing:
        raise ValueError(str(missing)) from None
    folder = _m.DATA / "sauvegardes" / entry["id"]
    manifest = _m.read_json(folder / "_tour.json", None)
    if not manifest:
        raise ValueError("Les sauvegardes de cette demande ont disparu (purge après 60 jours ?).")
    return conv, folder, manifest, entry


def turn_review(ident, turn=None):
    """For each file touched by a request (the last one when `turn` is None): state, lines added and removed,
    differences; with the commands it ran and the list of undoable requests. LookupError for an unknown `turn`."""
    conv = _m.conv_read(ident)
    turns = undoable_turns(conv)
    if not turns and turn is None:
        return {"tour": None, "fichiers": [], "commandes": [], "tours": []}
    entry = _find_turn(conv, turn)
    folder = _m.DATA / "sauvegardes" / entry["id"]
    manifest = _m.read_json(folder / "_tour.json", None) or {"fichiers": {}}
    out = []
    for path, e in manifest["fichiers"].items():
        if e.get("annule"):
            continue
        try:
            f = _m.safe_path(path)
        except _m.ToolError:
            continue
        avant = read_utf8(folder / path) if e.get("avant") and not e.get("trop_gros") else ""
        apres = read_utf8(f) if f.is_file() else ""
        binaire = avant is None or apres is None
        hidden = binaire or e.get("trop_gros")
        diff, added, removed = ("", 0, 0) if hidden else _m.counted_difference(avant, apres, path)
        out.append(
            {
                "chemin": path,
                "etat": "créé" if not e.get("avant") else ("supprimé" if not f.is_file() else "modifié"),
                "binaire": binaire,
                "diff": diff,
                "plus": added,
                "moins": removed,
                "modifie_depuis": bool(e.get("apres")) and _m.file_sha(f) != e["apres"],
                "trop_gros": bool(e.get("trop_gros")),
            }
        )
    return {"tour": entry["id"], "fichiers": out, "commandes": entry["commandes"], "tours": turns[::-1]}


def undo_turn(ident, only=None, turn=None, force=False):
    """Puts back the files modified or created by a request (the last one when `turn` is None) with the tools that write
    files; the commands it ran are not undone and are said (`non_annulees`). A file modified since by someone else is
    not touched, unless the person chose it (`only` with `force`). only: a path, to undo only that one. The request
    leaves the undoable list once nothing is left to put back."""
    conv, folder, manifest, entry = undoable_manifest(ident, turn)
    restored, skipped = [], []
    for path, e in manifest["fichiers"].items():
        if e.get("annule") or (only is not None and path != only):
            continue
        ok, reason = restore_file(folder, path, e, force=force and only is not None)
        if ok:
            restored.append(path)
            e["annule"] = True
        else:
            skipped.append(f"{path} ({reason})")
    if only is not None and not restored:
        raise ValueError(
            _t("Pas rétabli : {}").format(
                skipped[0] if skipped else _t("{} ne fait pas partie de cette demande.").format(only)
            )
        )
    remaining = [c for c, e in manifest["fichiers"].items() if not e.get("annule") and not e.get("trop_gros")]
    manifest["annule"] = not remaining
    _m.write_atomic(folder / "_tour.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    turns = undoable_turns(conv)
    for kept in turns:
        if kept["id"] == entry["id"]:
            kept["fichiers"] = sorted(remaining)
    set_turns(conv, [kept for kept in turns if kept["id"] != entry["id"] or remaining])
    commands = entry["commandes"]
    conv["messages"].append(
        {
            "role": "user",
            "content": "[Note automatique : l'utilisateur a annulé des modifications de fichiers d'une demande précédente. Rétablis : {}.{}{} Ne considère plus ces modifications comme faites.]".format(
                ", ".join(restored) or "aucun",
                (" Non rétablis : " + ", ".join(skipped) + ".") if skipped else "",
                (" Les commandes lancées par cette demande ne sont pas annulées : " + " ; ".join(commands) + ".")
                if commands
                else "",
            ),
        }
    )
    _m.conv_write(conv)
    _m.log_event(
        counted("Demande annulée (conversation {}) : {} fichier(s) rétabli(s), {} ignoré(s).").format(
            str(ident), len(restored), len(skipped)
        )
    )
    return {"ok": True, "retablis": restored, "ignores": skipped, "non_annulees": commands}


GIT_STATES = {
    "??": "nouveau",
    "M": "modifié",
    "A": "ajouté",
    "D": "supprimé",
    "R": "renommé",
    "C": "copié",
    "U": "conflit",
}


def git_state():
    """The changes waiting in the project's repository, for the Git screen. When there is nothing to show, `code` says
    why: `no_git` (git is not installed), `not_repo` (the work folder is not a repository), `refused` (git does not trust the
    folder), `no_answer` or `failed`."""
    if not shutil.which("git"):
        return {"dispo": False, "code": "no_git", "raison": _t("git n'est pas installé sur cette machine.")}
    try:
        code, out, error = _m.git(["status", "--porcelain=v1"])
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"dispo": False, "code": "no_answer", "raison": _t("git n'a pas répondu : {}").format(e)}
    if code != 0:
        if git_safe.refused_for_ownership(error) or "safe.directory" in error:
            return {
                "dispo": False,
                "code": "refused",
                "raison": _t(
                    'git refuse ce dossier (propriétaire différent, fréquent sur un partage réseau). Lutin ne contourne pas ce contrôle de git. Si tu fais confiance à ce dossier, lance une fois dans un terminal : git config --global --add safe.directory "{}"'
                ).format(str(_context.root()).replace("\\", "/")),
            }
        # the usual case, said plainly: git's own sentence (in English, with its path) said nothing more
        if "not a git repository" in error:
            return {
                "dispo": False,
                "code": "not_repo",
                "raison": _t("Le dossier de travail n'est pas un dépôt git : il n'y a rien à montrer ici."),
            }
        return {"dispo": False, "code": "failed", "raison": _t("git a échoué : {}").format(error.strip()[:200])}
    modified = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        xy, path = line[:2], line[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        state = (
            GIT_STATES.get(xy.strip()) or GIT_STATES.get(xy.strip()[:1]) or GIT_STATES.get(xy.strip()[-1:], "modifié")
        )
        modified.append({"chemin": path, "etat": state})
    code2, branch, _ = _m.git(["rev-parse", "--abbrev-ref", "HEAD"])
    return {
        "dispo": True,
        "branche": branch.strip() if code2 == 0 else "(aucun commit)",
        "modifies": modified[:400],
        "total": len(modified),
    }


def git_init_refusal(folder):
    """Why `git init` is not offered in `folder`, in words ("" when it is): the person's home folder (or a folder that
    holds it), the root of a drive or of the file system, and Lutin's own data folder (or a folder that holds it)."""
    path = Path(folder).resolve()
    if path.parent == path:
        return _t("C'est la racine d'un disque : y activer git suivrait tout le disque. Choisis un dossier de projet.")
    home = Path.home().resolve()
    if path == home or path in home.parents:
        return _t(
            "C'est ton dossier personnel (ou un dossier qui le contient) : y activer git suivrait tout ce qu'il contient. Choisis un dossier de projet."
        )
    data = Path(_m.DATA).resolve()
    if path == data or path in data.parents or data in path.parents:
        return _t("C'est le dossier où Lutin garde ses propres données : il n'a pas à être suivi par git.")
    return ""


def git_init(folder):
    """`git init` in the current work folder, once the person confirmed it by naming it (`folder` must be that folder: a
    page left open on another project does not start one elsewhere). Nothing is committed and no file is touched: git
    only creates its `.git` folder. Returns the folder; raises ValueError with the reason when it is not done."""
    root = Path(_context.root()).resolve()
    if not isinstance(folder, str) or Path(folder).resolve() != root:
        raise ValueError(_t("Ce n'est plus le dossier de travail actuel : recommence depuis la page."))
    state = git_state()
    if state.get("dispo"):
        raise ValueError(_t("Ce dossier est déjà suivi par git."))
    if state.get("code") == "no_git":
        raise ValueError(state["raison"])
    if state.get("code") != "not_repo":
        raise ValueError(state.get("raison") or _t("git a échoué : {}").format(""))
    refusal = git_init_refusal(root)
    if refusal:
        raise ValueError(refusal)
    code, out, error = _m.git(["init"])
    if code != 0:
        raise ValueError(_t("git init a échoué : {}").format((error or out).strip()[:400]))
    return str(root)


def git_paths(files):
    if not isinstance(files, list) or not files or len(files) > 300:
        raise ValueError("Choisis entre 1 et 300 fichiers.")
    clean_paths = []
    for x in files:
        try:
            p = _m.safe_path(str(x))
        except _m.ToolError as e:
            raise ValueError(str(e)) from e
        clean_paths.append(_m.rel(p) if p.exists() else str(x).replace("\\", "/").strip("/"))
    return clean_paths


def git_message_of(files, r=None):
    """Has the model write a commit message from the changes of the chosen files (nothing is committed)."""
    r = r or _m.settings()
    files = git_paths(files)
    _code, out, _ = _m.git(["status", "--porcelain=v1", "--", *files])
    new_files = [line[3:].strip().strip('"') for line in out.splitlines() if line.startswith("??")]
    tracked = [f for f in files if f not in new_files]
    diff = ""
    if tracked:
        c, stat, _ = _m.git(["diff", "--no-ext-diff", "--no-textconv", "HEAD", "--stat", "--", *tracked])
        _c2, body, _ = _m.git(["diff", "--no-ext-diff", "--no-textconv", "HEAD", "-U1", "--", *tracked])
        # repository without a commit: look at what is already added
        if c != 0:
            stat, body = "", _m.git(["diff", "--no-ext-diff", "--no-textconv", "--cached", "-U1", "--", *tracked])[1]
        diff = stat + "\n" + body
    for n in new_files[:6]:
        p = _m.safe_path(n)
        excerpt = "\n".join((read_utf8(p) or "(fichier non texte)").splitlines()[:40]) if p.is_file() else "(dossier)"
        diff += f"\n\nNouveau fichier {n} :\n{excerpt}"
    if not diff.strip():
        raise ValueError("Aucune différence à décrire pour ces fichiers.")
    if len(diff) > 14000:
        diff = diff[:14000] + "\n[... différences coupées]"
    _, log, _ = _m.git(["log", "-8", "--pretty=%s"])
    instruction = (
        "Écris le message de commit de ces changements.\n"
        "Format : une première ligne de 72 caractères au plus (ce qui change, en français, au présent ou à l'infinitif), une ligne vide, puis 2 à 6 puces « - » avec les changements importants.\n"
        "Pas de guillemets autour, pas de blabla : réponds UNIQUEMENT avec le message.\n"
        "Style des commits récents du projet :\n" + (log.strip() or "(aucun)") + "\n\nCHANGEMENTS :\n" + diff
    )
    body = {
        "model": r["modele"],
        "messages": [{"role": "user", "content": instruction}],
        "stream": False,
        "think": False,
        "options": _m.model_options(r, 0.3),
    }
    from . import agent

    # the chosen engine (Ollama, llama.cpp, another machine), not always Ollama
    origin = gate.of_folder(_context.root(), gate.COMMIT_MESSAGE)
    reply = gate.chat(agent.current_engine(r), body, 300, origin)
    text = (reply.get("message", {}).get("content") or "").strip()
    text = re.sub(r"^```\w*\n|\n```$", "", text).strip().strip('"')
    if not text:
        raise ValueError("Le modèle n'a pas répondu.")
    return {"message": text[:3000]}


def git_commit(message, files):
    """Commits only the chosen files (no push)."""
    message = str(message or "").strip()
    if not message or len(message) > 4000:
        raise ValueError("Écris un message de commit (4 000 caractères au plus).")
    files = git_paths(files)
    code, out, error = _m.git(["add", "--", *files])
    if code != 0:
        raise ValueError(_t("git add a échoué : {}").format((error or out).strip()[:400]))
    message_file = _m.DATA / ("commit-" + secrets.token_hex(3) + ".txt")
    try:
        message_file.parent.mkdir(parents=True, exist_ok=True)
        message_file.write_text(message + "\n", encoding="utf-8")
        has_commit = _m.git(["rev-parse", "--verify", "-q", "HEAD"])[0] == 0
        # "--only": only these files go into the commit, even if others are already added to the index
        if has_commit:
            code, out, error = _m.git(["commit", "--only", "-F", str(message_file), "--", *files], timeout=120)
        # the first commit of the repository: the index only holds what was just added
        else:
            code, out, error = _m.git(["commit", "-F", str(message_file)], timeout=120)
    finally:
        message_file.unlink(missing_ok=True)
    if code != 0:
        raise ValueError(_t("git commit a échoué : {}").format((error.strip() or out.strip())[:500]))
    _m.log_event(
        counted("Commit de {} fichier(s) depuis l'assistant : {}").format(len(files), message.splitlines()[0][:80])
    )
    return {"ok": True, "sortie": out.strip()[:600]}


def pin_conversation(ident, pinned):
    """Pins or unpins a conversation, without moving it up the list."""
    c = _m.conv_read(ident)
    c["epingle"] = bool(pinned)
    # without touching the "maj" date: pinning does not move the conversation up
    _m.conv_write_as_is(c)
    return {"ok": True, "epingle": c["epingle"]}


# pinned messages at most per conversation (they take room in every answer)
PINS_MAX = 8


def pin_message(ident, index, pinned):
    """Marks a message as important: it is never removed from the model's context (neither by the context reduction nor by
    the summary), within the limit of a quarter of the window."""
    if ident in _m.ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la."))
    c = _m.conv_read(ident)
    try:
        i = int(index)
    except (TypeError, ValueError):
        raise ValueError(_t("Message inconnu.")) from None
    msgs = c["messages"]
    if (
        not 0 <= i < len(msgs)
        or msgs[i].get("role") not in ("user", "assistant")
        or not (msgs[i].get("content") or "").strip()
    ):
        raise ValueError(_t("Ce message ne peut pas être épinglé."))
    if pinned:
        if not msgs[i].get("epingle") and sum(1 for m in msgs if m.get("epingle")) >= PINS_MAX:
            raise ValueError(_t("{} messages épinglés au plus : désépingle-en un d'abord.").format(PINS_MAX))
        msgs[i]["epingle"] = True
    else:
        msgs[i].pop("epingle", None)
    # without touching the "maj" date
    _m.conv_write_as_is(c)
    return {"ok": True, "epingles": sum(1 for m in msgs if m.get("epingle"))}


def delete_media(ident, media_id):
    """Removes an image created by a tool: from the conversation, from the copy kept by Lutin when nothing cites it any more,
    and from the ComfyUI output folder (never a file outside that folder)."""
    from pathlib import Path
    from . import addons, images

    if ident in _m.ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la."))
    c = _m.conv_read(ident)
    found_message = next((m for m in c["messages"] if media_id in (m.get("medias") or [])), None)
    if found_message is None:
        raise ValueError(_t("Cette image n'est plus dans la conversation."))
    path = (found_message.get("medias_fichiers") or {}).get(media_id, "")
    found_message["medias"] = [x for x in found_message["medias"] if x != media_id]
    (found_message.get("medias_fichiers") or {}).pop(media_id, None)
    if not found_message["medias"]:
        found_message.pop("medias", None)
        found_message.pop("medias_fichiers", None)
    _m.conv_write_as_is(c)
    deleted = False
    folder = addons.settings("comfyui").get("dossier") or ""
    if path and folder:
        out = (Path(folder) / "output").resolve()
        try:
            p = Path(path).resolve()
            if out in p.parents and p.is_file():
                p.unlink()
                deleted = True
        except OSError:
            pass
    if media_id not in images.referenced():
        try:
            images.path_of(media_id).unlink()
        except (OSError, ValueError):
            pass
    return {"ok": True, "fichier_supprime": deleted}


def _call_tool(name, args, ctx):
    if not isinstance(args, dict):
        raise _m.ToolError("Arguments invalides.")
    if name.startswith("mcp__"):
        from . import mcp

        return mcp.call(name, args, ctx)
    if name == "lister":
        return _m.list_tool(args.get("dossier", "."))
    if name == "lire":
        return _m.read_tool(args.get("chemin"), args.get("debut"), args.get("fin"), ctx.get("plafond_lecture"))
    if name == "chercher":
        return _m.search_tool(
            args.get("motif", ""), args.get("dossier", "."), args.get("contexte", 0), args.get("fichiers", "")
        )
    if name == "trouver":
        from . import find_tools

        return find_tools.tool_find(args.get("motif", ""), args.get("dossier", "."))
    if name == "calculer":
        from . import find_tools

        return find_tools.tool_calculate(args.get("expression", ""))
    if name == "symboles":
        return _m.symbols_tool(args.get("nom", ""), args.get("dossier", "."))
    if name == "lire_plusieurs":
        return _m.read_many_tool(args.get("fichiers"), ctx.get("plafond_lecture"))
    if name == "carte":
        from . import map_jobs, projects

        return map_jobs.tool_text(projects.of_conversation(ctx.get("conv") or {}), args.get("noeud") or None)
    if name == "decisions":
        from . import decision_log, projects

        return decision_log.tool_text(projects.of_conversation(ctx.get("conv") or {}), str(args.get("sujet") or ""))
    if name == "lire_source":
        from . import source_reading

        return source_reading.lire_source(args, ctx)
    if name == "sous_question":
        from . import source_reading

        return source_reading.sous_question(args, ctx)
    if name == "rappeler":
        return _m.recall_tool(
            args.get("requete", ""), args.get("nombre"), (ctx.get("conv") or {}).get("id", ""), bool(args.get("ici"))
        )
    if name == "modifier":
        return _m.edit_tool(args.get("chemin"), str(args.get("ancien", "")), str(args.get("nouveau", "")), ctx)
    if name == "modifier_plusieurs":
        return _m.edit_many_tool(args.get("chemin"), args.get("remplacements"), ctx)
    if name == "ecrire":
        return _m.write_tool(args.get("chemin"), str(args.get("contenu", "")), ctx)
    if name == "executer":
        # a followed job only when the model can read it back (commande_suivie offered in this turn)
        offered = ctx.get("outils_autorises")
        follow = args.get("suivre") is True and (offered is None or "commande_suivie" in offered)
        return _m.run_tool(args.get("commande", ""), ctx, args.get("shell", "cmd"), follow=follow)
    if name == "commande_suivie":
        from . import followed_jobs

        return followed_jobs.tool(args.get("id"), args.get("action"), ctx)
    if name == "memoriser":
        from . import projects

        conv = ctx.get("conv") or {}
        # in a project, the note belongs to its memory (ADR 0029, point 4)
        # the conversation is the note's source (MEMORY-005); a turn without an id still says where the note came from
        source = str(conv.get("id") or "conversation")
        return _m.add_note(args.get("note", ""), source=source, project=projects.of_conversation(conv))
    if name == "web_chercher":
        return _m.tool_web_search(
            args.get("requete", ""),
            args.get("nombre"),
            ctx,
            args.get("lire"),
            args.get("periode"),
            args.get("site"),
            bool(args.get("actualites")),
        )
    if name == "web_lire":
        return _m.tool_web_read(args.get("url", ""), args.get("debut"), ctx, bool(args.get("liens")))
    if name == "taches":
        given = args.get("liste")
        if given is None:  # the list under another name: read as nothing, it would erase the tasks
            given = next((value for value in args.values() if isinstance(value, list)), [])
        return _m.tool_tasks(given, ctx)
    if name == "apercu_page":
        from . import page_preview

        return page_preview.tool_preview(args.get("chemin"), args.get("largeur"), args.get("hauteur"), ctx)
    if name == "creation":
        from . import creations

        return creations.tool(args, ctx)
    if name == "creer_document":
        from . import creations

        if creations.meant(args, ctx):
            title = args.get("titre") or Path(str(args["chemin"])).stem.replace("_", " ").replace("-", " ").capitalize()
            return creations.tool({"titre": title, "type": "page", "contenu": args["contenu"]}, ctx)
        return _m.document_tool(args.get("chemin"), str(args.get("contenu", "")), args.get("titre", ""), ctx)
    if name in ("mission_terminer", "mission_bloquee"):
        from . import mission

        if not ctx.get("mission"):
            raise _m.ToolError("Cet outil n'existe que pendant une mission longue.")
        return mission.report(
            ctx["mission"],
            "terminee" if name == "mission_terminer" else "bloquee",
            args.get("bilan") or args.get("question") or "",
        )
    if name == "confier":
        from . import team_helpers

        try:
            return team_helpers.ask(ctx.get("mission") or "", args.get("agents"))
        except team_helpers.Refused as error:
            raise _m.ToolError(str(error)) from None
    if name == "suivi":
        from . import progress_sheet

        conv = ctx.get("conv")
        if conv is None:
            raise _m.ToolError("Pas de conversation active.")
        return progress_sheet.modify(conv["id"], args.get("section", ""), args.get("texte", ""), args.get("mode", ""))
    if name in ("comfy_modeles", "comfy_generer"):
        from . import addons, addons_comfyui

        if not addons.actif("comfyui"):
            raise _m.ToolError("L'addon ComfyUI n'est pas activé.")
        return addons_comfyui.text_models() if name == "comfy_modeles" else addons_comfyui.generate_tool(args, ctx)
    if name.startswith("voix_"):
        from . import addons_voicestudio

        return addons_voicestudio.voice_tool(name, args, ctx)
    if name.startswith("blender_"):
        from . import addons_blender

        return addons_blender.blender_tool(name, args, ctx)
    if name == "musique_generer":
        from . import addons_acestep

        return addons_acestep.acestep_tool(name, args, ctx)
    if name == "demander":
        from . import forms

        return forms.ask(args, ctx, _m.ToolError)
    if name == "suggerer_connecteur":
        from . import connector_suggestion

        return connector_suggestion.suggest(args.get("connecteur", ""), ctx, _m.ToolError)
    if name == "etat_outil":
        return _m.state_tool()
    if name == "installer_module":
        return _m.install_module_tool(args.get("module", ""), ctx)
    raise _m.ToolError("Outil inconnu : " + str(name))


def call_tool(name, args, ctx):
    """Runs a tool; the actions that change something (files, commands, modules) are written to the action log. What
    comes from outside (web, MCP, a skill, the memory) reaches the model with its hidden characters shown (E-4) and a
    warning first when it looks like an injection (SECURITY-009), which also suspends the automatic approval."""
    from . import invisible_text, prompt_injection, skill_quarantine

    # SECURITY-010: a third-party skill in quarantine is not read by the model until the person validates it
    if refusal := skill_quarantine.check_tool(name, args):
        raise _m.ToolError(refusal)
    raw = _logged_call(name, args, ctx)
    return prompt_injection.guard(name, args, raw, invisible_text.guard(name, args, raw), ctx)


def _logged_call(name, args, ctx):
    if name not in _m.LOGGED_TOOLS or not isinstance(args, dict):
        return _call_tool(name, args, ctx)
    ctx.pop("dernier_accord", None)
    try:
        result = _call_tool(name, args, ctx)
    except _m.ToolError as e:
        _m.record_action(ctx, name, args, "erreur : " + str(e))
        raise
    except _m.TurnStopped:
        _m.record_action(ctx, name, args, "arrêté")
        raise
    _m.record_action(ctx, name, args, "refusé" if str(result).startswith("Refusé par l'utilisateur") else "ok")
    return result
