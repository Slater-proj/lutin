"""Revue des changements d'une demande (annulation fichier par fichier) et git assisté (état, message de commit, commit)."""

from pathlib import Path
from .i18n import t as _t
import json
import re
import secrets
import shutil
import subprocess
from . import core as _m


# --------------------------------------------------------------------------- revue des changements d'une demande, et git
def read_utf8(f):
    try:
        return Path(f).read_bytes().decode("utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return None


def restore_file(dossier, chemin, e):
    """Remet un fichier dans l'état d'avant la demande. Renvoie (réussi, raison de l'échec)."""
    try:
        f = _m.safe_path(chemin, ecriture=True)
    except _m.ToolError:
        return False, "chemin refusé"
    if e.get("apres") and _m.file_sha(f) != e["apres"]:
        return False, "modifié depuis"
    if e.get("avant"):
        source = dossier / chemin
        if not source.is_file():
            return False, "sauvegarde absente"
        f.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, f)
    elif f.is_file():
        f.unlink()  # le fichier avait été créé par la demande
    return True, ""


def undoable_manifest(ident):
    if ident in _m.ACTIVE_TURNS:
        raise ValueError("Une réponse est en cours dans cette conversation : arrête-la d'abord.")
    conv = _m.conv_read(ident)
    info = conv.get("annulable")
    if not info:
        raise ValueError("Aucune modification de fichier à annuler dans cette conversation.")
    dossier = _m.DATA / "sauvegardes" / info["id"]
    manifeste = _m.read_json(dossier / "_tour.json", None)
    if not manifeste:
        raise ValueError("Les sauvegardes de cette demande ont disparu (purge après 60 jours ?).")
    return conv, dossier, manifeste


def turn_review(ident):
    """Pour chaque fichier touché par la dernière demande : état, lignes ajoutées et retirées, différences."""
    conv = _m.conv_read(ident)
    if not conv.get("annulable"):
        return {"fichiers": []}
    dossier = _m.DATA / "sauvegardes" / conv["annulable"]["id"]
    manifeste = _m.read_json(dossier / "_tour.json", None) or {"fichiers": {}}
    sortie = []
    for chemin, e in manifeste["fichiers"].items():
        if e.get("annule"):
            continue
        try:
            f = _m.safe_path(chemin)
        except _m.ToolError:
            continue
        avant = read_utf8(dossier / chemin) if e.get("avant") else ""
        apres = read_utf8(f) if f.is_file() else ""
        binaire = avant is None or apres is None
        diff = "" if binaire else _m.difference(avant, apres, chemin)
        sortie.append(
            {
                "chemin": chemin,
                "etat": "créé" if not e.get("avant") else ("supprimé" if not f.is_file() else "modifié"),
                "binaire": binaire,
                "diff": diff,
                "plus": sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")),
                "moins": sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---")),
                "modifie_depuis": bool(e.get("apres")) and _m.file_sha(f) != e["apres"],
            }
        )
    return {"fichiers": sortie}


def undo_turn(ident, seulement=None):
    """Rétablit les fichiers modifiés ou créés par la dernière demande qui en a touché (outils « modifier », « ecrire » et « modifier_plusieurs » ;
    pas les effets des commandes). Un fichier modifié depuis par quelqu'un d'autre n'est pas touché. seulement : un chemin, pour n'annuler que celui-là."""
    conv, dossier, manifeste = undoable_manifest(ident)
    retablis, ignores = [], []
    for chemin, e in manifeste["fichiers"].items():
        if e.get("annule") or (seulement is not None and chemin != seulement):
            continue
        ok, raison = restore_file(dossier, chemin, e)
        if ok:
            retablis.append(chemin)
            e["annule"] = True
        else:
            ignores.append(f"{chemin} ({raison})")
    if seulement is not None and not retablis:
        raise ValueError(
            _t("Pas rétabli : {}").format(
                ignores[0] if ignores else _t("{} ne fait pas partie de la dernière demande.").format(seulement)
            )
        )
    restants = [c for c, e in manifeste["fichiers"].items() if not e.get("annule")]
    manifeste["annule"] = not restants
    _m.write_atomic(dossier / "_tour.json", json.dumps(manifeste, ensure_ascii=False, indent=1))
    if restants and seulement is not None:
        conv["annulable"]["fichiers"] = sorted(restants)
    else:
        conv.pop("annulable", None)
    conv["messages"].append(
        {
            "role": "user",
            "content": "[Note automatique : l'utilisateur a annulé des modifications de fichiers de la demande précédente. Rétablis : {}.{} Ne considère plus ces modifications comme faites.]".format(
                ", ".join(retablis) or "aucun", (" Non rétablis : " + ", ".join(ignores) + ".") if ignores else ""
            ),
        }
    )
    _m.conv_write(conv)
    _m.log_event(f"Demande annulée (conversation {ident}) : {len(retablis)} rétabli(s), {len(ignores)} ignoré(s).")
    return {"ok": True, "retablis": retablis, "ignores": ignores}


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
    """Les changements en attente dans le dépôt du projet, pour l'écran Git."""
    if not shutil.which("git"):
        return {"dispo": False, "raison": _t("git n'est pas installé sur cette machine.")}
    try:
        code, sortie, erreur = _m.git(["status", "--porcelain=v1"])
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"dispo": False, "raison": _t("git n'a pas répondu : {}").format(e)}
    if code != 0:
        if "dubious ownership" in erreur or "safe.directory" in erreur:
            return {
                "dispo": False,
                "raison": _t(
                    'git refuse encore ce dossier (propriétaire différent, fréquent sur un partage réseau), malgré l\'autorisation donnée à chaque appel : ta version de git est peut-être trop ancienne. Mets git à jour, ou lance une fois dans un terminal : git config --global --add safe.directory "{}"'
                ).format(str(_m.ROOT).replace("\\", "/")),
            }
        if (
            "not a git repository" in erreur
        ):  # the usual case, said plainly: git's own sentence (in English, with its path) said nothing more
            return {
                "dispo": False,
                "raison": _t("Le dossier de travail n'est pas un dépôt git : il n'y a rien à montrer ici."),
            }
        return {"dispo": False, "raison": _t("git a échoué : {}").format(erreur.strip()[:200])}
    modifies = []
    for ligne in sortie.splitlines():
        if len(ligne) < 4:
            continue
        xy, chemin = ligne[:2], ligne[3:].strip().strip('"')
        if " -> " in chemin:
            chemin = chemin.split(" -> ", 1)[1]
        etat = (
            GIT_STATES.get(xy.strip()) or GIT_STATES.get(xy.strip()[:1]) or GIT_STATES.get(xy.strip()[-1:], "modifié")
        )
        modifies.append({"chemin": chemin, "etat": etat})
    code2, branche, _ = _m.git(["rev-parse", "--abbrev-ref", "HEAD"])
    return {
        "dispo": True,
        "branche": branche.strip() if code2 == 0 else "(aucun commit)",
        "modifies": modifies[:400],
        "total": len(modifies),
    }


def git_paths(fichiers):
    if not isinstance(fichiers, list) or not fichiers or len(fichiers) > 300:
        raise ValueError("Choisis entre 1 et 300 fichiers.")
    propres = []
    for x in fichiers:
        try:
            p = _m.safe_path(str(x))
        except _m.ToolError as e:
            raise ValueError(str(e))
        propres.append(_m.rel(p) if p.exists() else str(x).replace("\\", "/").strip("/"))
    return propres


def git_message_of(fichiers, r=None):
    """Fait écrire par le modèle un message de commit à partir des changements des fichiers choisis (rien n'est commité)."""
    r = r or _m.settings()
    fichiers = git_paths(fichiers)
    code, sortie, _ = _m.git(["status", "--porcelain=v1", "--"] + fichiers)
    nouveaux = [l[3:].strip().strip('"') for l in sortie.splitlines() if l.startswith("??")]
    suivis = [f for f in fichiers if f not in nouveaux]
    diff = ""
    if suivis:
        c, stat, _ = _m.git(["diff", "HEAD", "--stat", "--"] + suivis)
        c2, corps, _ = _m.git(["diff", "HEAD", "-U1", "--"] + suivis)
        if c != 0:  # dépôt sans commit : on regarde ce qui est déjà ajouté
            stat, corps = "", _m.git(["diff", "--cached", "-U1", "--"] + suivis)[1]
        diff = stat + "\n" + corps
    for n in nouveaux[:6]:
        p = _m.safe_path(n)
        extrait = "\n".join((read_utf8(p) or "(fichier non texte)").splitlines()[:40]) if p.is_file() else "(dossier)"
        diff += f"\n\nNouveau fichier {n} :\n{extrait}"
    if not diff.strip():
        raise ValueError("Aucune différence à décrire pour ces fichiers.")
    if len(diff) > 14000:
        diff = diff[:14000] + "\n[... différences coupées]"
    _, journal, _ = _m.git(["log", "-8", "--pretty=%s"])
    consigne = (
        "Écris le message de commit de ces changements.\n"
        "Format : une première ligne de 72 caractères au plus (ce qui change, en français, au présent ou à l'infinitif), une ligne vide, puis 2 à 6 puces « - » avec les changements importants.\n"
        "Pas de guillemets autour, pas de blabla : réponds UNIQUEMENT avec le message.\n"
        "Style des commits récents du projet :\n" + (journal.strip() or "(aucun)") + "\n\nCHANGEMENTS :\n" + diff
    )
    corps = {
        "model": r["modele"],
        "messages": [{"role": "user", "content": consigne}],
        "stream": False,
        "think": False,
        "options": _m.model_options(r, 0.3),
    }
    from . import agent

    reponse = agent.current_engine(r).chat(
        corps, 300
    )  # le moteur choisi (Ollama, llama.cpp, une autre machine), pas toujours Ollama
    texte = (reponse.get("message", {}).get("content") or "").strip()
    texte = re.sub(r"^```\w*\n|\n```$", "", texte).strip().strip('"')
    if not texte:
        raise ValueError("Le modèle n'a pas répondu.")
    return {"message": texte[:3000]}


def git_commit(message, fichiers):
    """Commit des fichiers choisis uniquement (pas de push)."""
    message = str(message or "").strip()
    if not message or len(message) > 4000:
        raise ValueError("Écris un message de commit (4 000 caractères au plus).")
    fichiers = git_paths(fichiers)
    code, sortie, erreur = _m.git(["add", "--"] + fichiers)
    if code != 0:
        raise ValueError(_t("git add a échoué : {}").format((erreur or sortie).strip()[:400]))
    fichier_message = _m.DATA / ("commit-" + secrets.token_hex(3) + ".txt")
    try:
        fichier_message.parent.mkdir(parents=True, exist_ok=True)
        fichier_message.write_text(message + "\n", encoding="utf-8")
        a_un_commit = _m.git(["rev-parse", "--verify", "-q", "HEAD"])[0] == 0
        if (
            a_un_commit
        ):  # « --only » : seuls ces fichiers entrent dans le commit, même si d'autres sont déjà ajoutés à l'index
            code, sortie, erreur = _m.git(["commit", "--only", "-F", str(fichier_message), "--"] + fichiers, delai=120)
        else:  # tout premier commit du dépôt : l'index ne contient que ce qu'on vient d'ajouter
            code, sortie, erreur = _m.git(["commit", "-F", str(fichier_message)], delai=120)
    finally:
        fichier_message.unlink(missing_ok=True)
    if code != 0:
        raise ValueError(_t("git commit a échoué : {}").format((erreur.strip() or sortie.strip())[:500]))
    _m.log_event(f"Commit de {len(fichiers)} fichier(s) depuis l'assistant : {message.splitlines()[0][:80]}")
    return {"ok": True, "sortie": sortie.strip()[:600]}


def pin_conversation(ident, epingle):
    c = _m.conv_read(ident)
    c["epingle"] = bool(epingle)
    _m.conv_write_as_is(c)  # sans toucher à la date « maj » : épingler ne remonte pas la conversation
    return {"ok": True, "epingle": c["epingle"]}


PINS_MAX = 8  # messages épinglés au plus par conversation (ils prennent de la place à chaque réponse)


def pin_message(ident, index, epingle):
    """Marque un message comme important : il n'est jamais retiré du contexte du modèle (ni par la réduction du contexte, ni par le résumé), dans la limite d'un quart de la fenêtre."""
    if ident in _m.ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la."))
    c = _m.conv_read(ident)
    try:
        i = int(index)
    except (TypeError, ValueError):
        raise ValueError(_t("Message inconnu."))
    msgs = c["messages"]
    if (
        not 0 <= i < len(msgs)
        or msgs[i].get("role") not in ("user", "assistant")
        or not (msgs[i].get("content") or "").strip()
    ):
        raise ValueError(_t("Ce message ne peut pas être épinglé."))
    if epingle:
        if not msgs[i].get("epingle") and sum(1 for m in msgs if m.get("epingle")) >= PINS_MAX:
            raise ValueError(_t("{} messages épinglés au plus : désépingle-en un d'abord.").format(PINS_MAX))
        msgs[i]["epingle"] = True
    else:
        msgs[i].pop("epingle", None)
    _m.conv_write_as_is(c)  # sans toucher à la date « maj »
    return {"ok": True, "epingles": sum(1 for m in msgs if m.get("epingle"))}


def delete_media(ident, media_id):
    """Retire une image créée par un outil : de la conversation, de la copie gardée par Lutin si plus rien ne la cite, et du dossier de sortie de ComfyUI (jamais un fichier hors de ce dossier)."""
    from pathlib import Path
    from . import addons, images

    if ident in _m.ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la."))
    c = _m.conv_read(ident)
    trouve = next((m for m in c["messages"] if media_id in (m.get("medias") or [])), None)
    if trouve is None:
        raise ValueError(_t("Cette image n'est plus dans la conversation."))
    chemin = (trouve.get("medias_fichiers") or {}).get(media_id, "")
    trouve["medias"] = [x for x in trouve["medias"] if x != media_id]
    (trouve.get("medias_fichiers") or {}).pop(media_id, None)
    if not trouve["medias"]:
        trouve.pop("medias", None)
        trouve.pop("medias_fichiers", None)
    _m.conv_write_as_is(c)
    supprime = False
    dossier = addons.settings("comfyui").get("dossier") or ""
    if chemin and dossier:
        sortie = (Path(dossier) / "output").resolve()
        try:
            p = Path(chemin).resolve()
            if sortie in p.parents and p.is_file():
                p.unlink()
                supprime = True
        except OSError:
            pass
    if media_id not in images.referenced():
        try:
            images.path_of(media_id).unlink()
        except (OSError, ValueError):
            pass
    return {"ok": True, "fichier_supprime": supprime}


def search_conversations(q):
    """Recherche dans le titre et le contenu des conversations enregistrées."""
    q = " ".join(str(q or "").lower().split())
    if len(q) < 2:
        return {"resultats": []}
    trouves = []
    from . import store

    for c in store.every():
        if not _m.RE_CONV.match(c.get("id", "")):
            continue
        extrait = ""
        if q in c.get("titre", "").lower():
            extrait = c["titre"]
        else:
            for m in c.get("messages", []):
                texte = m.get("content") or ""
                if m.get("role") in ("user", "assistant") and q in texte.lower():
                    i = texte.lower().find(q)
                    extrait = "…" + " ".join(texte[max(0, i - 60) : i + 100].split()) + "…"
                    break
        if extrait:
            trouves.append(
                {
                    "id": c["id"],
                    "titre": c.get("titre", ""),
                    "extrait": extrait,
                    "maj": c.get("maj", ""),
                    "epingle": bool(c.get("epingle")),
                }
            )
    trouves.sort(key=lambda x: x["maj"], reverse=True)
    return {"resultats": trouves[:30]}


def _call_tool(nom, args, ctx):
    if not isinstance(args, dict):
        raise _m.ToolError("Arguments invalides.")
    if nom.startswith("mcp__"):
        from . import mcp

        return mcp.call(nom, args, ctx)
    if nom == "lister":
        return _m.list_tool(args.get("dossier", "."))
    if nom == "lire":
        return _m.read_tool(args.get("chemin"), args.get("debut"), args.get("fin"), ctx.get("plafond_lecture"))
    if nom == "chercher":
        return _m.search_tool(
            args.get("motif", ""), args.get("dossier", "."), args.get("contexte", 0), args.get("fichiers", "")
        )
    if nom == "trouver":
        from . import find_tools

        return find_tools.tool_find(args.get("motif", ""), args.get("dossier", "."))
    if nom == "calculer":
        from . import find_tools

        return find_tools.tool_calculate(args.get("expression", ""))
    if nom == "symboles":
        return _m.symbols_tool(args.get("nom", ""), args.get("dossier", "."))
    if nom == "lire_plusieurs":
        return _m.read_many_tool(args.get("fichiers"), ctx.get("plafond_lecture"))
    if nom == "rappeler":
        return _m.recall_tool(
            args.get("requete", ""), args.get("nombre"), (ctx.get("conv") or {}).get("id", ""), bool(args.get("ici"))
        )
    if nom == "modifier":
        return _m.edit_tool(args.get("chemin"), str(args.get("ancien", "")), str(args.get("nouveau", "")), ctx)
    if nom == "modifier_plusieurs":
        return _m.edit_many_tool(args.get("chemin"), args.get("remplacements"), ctx)
    if nom == "ecrire":
        return _m.write_tool(args.get("chemin"), str(args.get("contenu", "")), ctx)
    if nom == "executer":
        return _m.run_tool(args.get("commande", ""), ctx, args.get("shell", "cmd"))
    if nom == "memoriser":
        return _m.add_note(args.get("note", ""))
    if nom == "web_chercher":
        return _m.tool_web_search(
            args.get("requete", ""),
            args.get("nombre"),
            ctx,
            args.get("lire"),
            args.get("periode"),
            args.get("site"),
            bool(args.get("actualites")),
        )
    if nom == "web_lire":
        return _m.tool_web_read(args.get("url", ""), args.get("debut"), ctx, bool(args.get("liens")))
    if nom == "taches":
        return _m.tool_tasks(args.get("liste", []), ctx)
    if nom == "apercu_page":
        from . import page_preview

        return page_preview.tool_preview(args.get("chemin"), args.get("largeur"), args.get("hauteur"), ctx)
    if nom == "creer_document":
        return _m.document_tool(args.get("chemin"), str(args.get("contenu", "")), args.get("titre", ""), ctx)
    if nom in ("mission_terminer", "mission_bloquee"):
        from . import mission

        if not ctx.get("mission"):
            raise _m.ToolError("Cet outil n'existe que pendant une mission longue.")
        return mission.report(
            ctx["mission"],
            "terminee" if nom == "mission_terminer" else "bloquee",
            args.get("bilan") or args.get("question") or "",
        )
    if nom == "suivi":
        from . import progress_sheet

        conv = ctx.get("conv")
        if conv is None:
            raise _m.ToolError("Pas de conversation active.")
        return progress_sheet.modify(conv["id"], args.get("section", ""), args.get("texte", ""), args.get("mode", ""))
    if nom in ("comfy_modeles", "comfy_generer"):
        from . import addons, addons_comfyui

        if not addons.actif("comfyui"):
            raise _m.ToolError("L'addon ComfyUI n'est pas activé.")
        return addons_comfyui.text_models() if nom == "comfy_modeles" else addons_comfyui.generate_tool(args, ctx)
    if nom.startswith("voix_"):
        from . import addons_voicestudio

        return addons_voicestudio.voice_tool(nom, args, ctx)
    if nom == "musique_generer":
        from . import addons_acestep

        return addons_acestep.acestep_tool(nom, args, ctx)
    if nom == "etat_outil":
        return _m.state_tool()
    if nom == "installer_module":
        return _m.install_module_tool(args.get("module", ""), ctx)
    raise _m.ToolError("Outil inconnu : " + str(nom))


def call_tool(nom, args, ctx):
    """Exécute un outil ; les actions qui modifient quelque chose (fichiers, commandes, modules) sont inscrites au journal des actions."""
    if nom not in _m.LOGGED_TOOLS or not isinstance(args, dict):
        return _call_tool(nom, args, ctx)
    ctx.pop("dernier_accord", None)
    try:
        resultat = _call_tool(nom, args, ctx)
    except _m.ToolError as e:
        _m.record_action(ctx, nom, args, "erreur : " + str(e))
        raise
    except _m.TurnStopped:
        _m.record_action(ctx, nom, args, "arrêté")
        raise
    _m.record_action(ctx, nom, args, "refusé" if str(resultat).startswith("Refusé par l'utilisateur") else "ok")
    return resultat
