"""Long missions: a big piece of work given to Lutin for hours ("build me a complete video game from this brief: code,
tests, repository"), without it coming back to you.

It is neither a scheduled task (a request at a fixed time, read-only) nor the batch processing of documents. It is a
real working conversation that Lutin carries on by itself, turn after turn, with ALL its tools (read, write, run
commands, tests, git), until the model declares the mission finished or a limit stops it. The brief is your request,
nothing more: the mission depends on what you write.

To last for hours without losing the thread: the tracking sheet is forced (goal, plan, current step, done), the scribe
keeps it up to date, the start of the conversation is archived and can be found again, and the loop detector watches.

Rules that keep it solid:
- you choose the autonomy at creation: "autonome" (writes and commands accepted without asking, in the chosen working
  folder and with the usual safeguards: backup of the files changed, bounded commands) or "à blanc" (dry run: nothing is
  written or run, the model shows what it would do);
- limits: maximum duration (8 h by default, the time it waits for you left out), number of turns, stop after errors in a row or three replies in a row with
  no action at all;
- the model can stop itself: `mission_terminer` (wrap-up) or `mission_bloquee` (a question for you: the mission waits
  for your answer);
- resumption: the state is written after each turn; if Lutin or the PC stops, the mission resumes where it was;
- you keep control: pause, resume, stop, an instruction added along the way; the conversation "🎯 name" is read and
  continued like the others;
- a mission starts a turn only if a reply seat is free (you can keep chatting) and in ITS working folder.
"""

import json
import re
import secrets
import threading
import time
from datetime import datetime

from . import budgets
from . import progress_sheet
from . import scheduler
from . import secret_detector
from . import storage
from . import tasks
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import turn_runner
from . import turn_secrets
from . import workspaces
from .i18n import t as _t
from . import app_context as _context

MAX_MISSIONS = 5
DURATION_DEFAULT_H = 8
DURATION_MAX_H = 72
MAX_TURNS = 400  # automatic turns at most per mission
MAX_CONSECUTIVE_ERRORS = 3
MAX_IDLE_TURNS = 3  # replies in a row with no tool call at all, before asking for help
PERIOD = 5
MAX_NOTEBOOK = 12000
# Why a mission that ended ended (ADR 0028, gap G-5): `etat` stays `terminee` for the page, `end_reason` says whether it
# is a success. The shared task state follows it (`tasks.state_of`): a spent budget is `failed`, never `completed`.
END_REASONS = ("done", "budget", "stopped", "error")
RE_ID = re.compile(r"^[a-f0-9]{8}$")
LOCK = threading.Lock()
# "fil": the thread; "stop": the event of the loop; "arrets": the stop event of each running turn.
ALIVE = {"fil": None, "stop": threading.Event(), "arrets": {}}


# --- Storage
def path():
    """The file of the missions, in the data folder."""
    return _m.DATA / "missions.json"


def read():
    """The missions, as stored: in the task table once M-3 is done (ADR 0025), in their file before. Entries that are
    not dictionaries or have a bad id are dropped."""
    missions = tasks.records("mission")
    if missions is None:
        missions = storage.read_json(path(), [])
    return (
        [m for m in missions if isinstance(m, dict) and RE_ID.match(str(m.get("id", "")))]
        if isinstance(missions, list)
        else []
    )


def _write(missions):
    """Writes the whole list of missions: the task table first (after M-3), then the file of 1.x (dual write)."""
    tasks.save("mission", missions)
    storage.write_atomic(path(), json.dumps(missions, ensure_ascii=False, indent=1))


def find(ident):
    """The mission with this id, or None."""
    return next((m for m in read() if m["id"] == ident), None)


def modify(ident, **fields):
    """Sets some stored fields of a mission (keyword arguments are the stored keys). Returns the mission. What a model
    wrote (report, question, note) is masked."""
    fields = turn_secrets.mask(fields)
    with LOCK:
        missions = read()
        for m in missions:
            if m["id"] == ident:
                before = m["etat"]
                m.update(fields)
                _count_the_wait(m, before)
                _write(missions)
                return m
    raise ValueError(_t("Cette mission n'existe plus."))


WAITING = ("pause", "bloquee")


def _count_the_wait(m, before):
    """The time a mission waits for its owner is not taken from its hours: a question asked at night and answered in the
    morning would end it. `arret` is when the wait began, `attente` the seconds waited so far."""
    if before == "en_cours" and m["etat"] in WAITING:
        m["arret"] = int(time.time())
    elif before in WAITING and m["etat"] == "en_cours":
        since = m.pop("arret", 0) or _last_turn(m)
        m["attente"] = int(m.get("attente") or 0) + max(0, int(time.time()) - max(since, m["debut"]))


def _last_turn(m):
    """When the last turn of a mission wrote its conversation: the wait of one paused by an older version, or brought
    back by a backup made while it ran, began there. Now when it is not known."""
    try:
        return int(datetime.fromisoformat(_m.conv_read(m["conv"])["maj"]).timestamp())
    except (OSError, ValueError, KeyError, TypeError):
        return int(time.time())


@scheduler.wakes("missions")
def create(nom, cahier, travail, duree_h=DURATION_DEFAULT_H, autonome=True, conv_id="", extra=None):
    """Creates a mission, in the working folder `travail` (an id), and returns it.

    `conv_id`: the conversation the mission is run in, if any (the mission then follows its options). `extra`: the
    fields a recipe adds (`recipes.start`): `recette` {name, version}, `controles` (the checks, each with `approved`),
    `criteres`, `outils` (the tools offered, empty for all), `tentatives` and `tentatives_max`.
    """
    nom, cahier = " ".join(str(nom or "").split())[:60], str(cahier or "").strip()
    if not nom or not cahier:
        raise ValueError(_t("Donne un nom et le cahier des charges."))
    if len(cahier) > MAX_NOTEBOOK:
        raise ValueError(
            _t(
                "Le cahier des charges est trop long ({} caractères au plus) : mets-le dans un fichier du dossier de travail et écris « lis ce fichier et réalise-le »."
            ).format(MAX_NOTEBOOK)
        )
    secret_detector.refuse(nom, cahier)
    try:
        duree_h = max(1, min(DURATION_MAX_H, int(duree_h)))
    except (TypeError, ValueError):
        duree_h = DURATION_DEFAULT_H
    t = workspaces.by_id(_m.read_config(), str(travail or ""))
    if t is None:
        raise ValueError(_t("Choisis un de tes dossiers de travail (écran Projets)."))
    with LOCK:
        missions = read()
        if (
            sum(1 for m in missions if m["etat"] in ("en_cours", "pause", "bloquee") and not m.get("equipe"))
            >= MAX_MISSIONS
        ):
            raise ValueError(_t("{} missions non terminées au plus : termine ou supprime-en une.").format(MAX_MISSIONS))
        m = {
            "id": secrets.token_hex(4),
            "nom": nom,
            "cahier": cahier,
            "travail": t["id"],
            "dossier": t["chemin"],
            "duree_h": duree_h,
            "autonome": bool(autonome),
            "etat": "en_cours",
            "conv": str(conv_id or ""),
            "lie": bool(conv_id),
            "tours": 0,
            "debut": int(time.time()),
            "fin": 0,
            "bilan": "",
            "question": "",
            "note": "",
            "message": "",
            "erreurs": 0,
            "sans_action": 0,
            "actions": 0,
        }
        m.update(extra or {})
        # A mission that writes keeps its folder as it was before its first turn (ADR 0026 point 6); a dry run writes
        # nothing, and a team's worker works in an ephemeral copy that protects the original already.
        m["instantane_a_prendre"] = bool(m["autonome"]) and not m.get("equipe")
        missions.append(m)
        _write(missions)
    return m


def _snapshot_before(m):
    """The snapshot of the mission's folder, taken before its first turn (ADR 0026 point 6, decided by the maintainer on
    2026-12-18). It is taken here, on the thread that runs the turns, not in the request that created the mission: a big
    folder does not hold that request, and no turn can write before the copy is done. A folder that cannot be kept (too
    big, gone, Lutin's own data) does not stop the mission: its journal and `instantane_note` say so, and the backups of
    each turn stay the way back."""
    from . import snapshots

    try:
        taken = snapshots.take(m["dossier"], label=m["nom"], reason="mission")
    except (snapshots.SnapshotError, OSError) as error:
        why = str(error) if isinstance(error, snapshots.SnapshotError) else _t("le dossier n'a pas pu être lu")
        line = _t(
            "Pas d'instantané du dossier avant la mission ({}) : elle continue, et seules les sauvegardes de chaque tour permettent de revenir en arrière."
        ).format(why)
        fields = {"instantane": "", "instantane_note": line}
    else:
        line = _t(
            "Instantané du dossier pris avant le premier tour ({} fichiers) : Missions peut le restaurer."
        ).format(taken["files"])
        fields = {"instantane": taken["id"], "instantane_note": ""}
    journal = [*list(m.get("journal") or []), line][-MAX_LOG:]
    tasks.note("mission", m["id"], "snapshot", {"taken": bool(fields["instantane"])})
    return modify(m["id"], instantane_a_prendre=False, journal=journal, **fields)


def find_for_conversation(conv_id):
    """The last mission run in this conversation, or None."""
    missions = [m for m in read() if m.get("lie") and m.get("conv") == conv_id]
    return missions[-1] if missions else None


def forget_conversation(conv_id):
    """The conversation is deleted: its mission too."""
    for m in read():
        if m.get("lie") and m.get("conv") == conv_id:
            if m["id"] in ALIVE["arrets"]:
                ALIVE["arrets"][m["id"]].set()
            with LOCK:
                _write([x for x in read() if x["id"] != m["id"]])


def notify(m, text):
    """The owner is told through Telegram (if the add-on is on): a night mission ends or blocks with nobody at the
    screen."""
    try:
        from . import addons

        if addons.actif("telegram"):
            from . import addons_telegram

            addons_telegram.notify_owners("🎯 " + m["nom"] + " — " + text)
    except Exception as error:  # noqa: BLE001 (a failed notification must never disturb the mission)
        _m.log_event("Mission « {} » : notification impossible ({!r}).".format(m.get("nom", "?"), error))


def end_reason(m):
    """Why the mission ended: one of END_REASONS, or "" while it has not ended. A record written before the field
    existed (or holding a value nobody knows) that ended reads as `done`."""
    if m.get("etat") != "terminee":
        return ""
    return m["end_reason"] if m.get("end_reason") in END_REASONS else "done"


def summary(m):
    """What the page sees (without the full brief)."""
    return {
        k: m.get(k)
        for k in (
            "id",
            "nom",
            "dossier",
            "duree_h",
            "autonome",
            "etat",
            "conv",
            "lie",
            "tours",
            "debut",
            "fin",
            "bilan",
            "question",
            "message",
            "actions",
            "end_reason",
            "journal",
            "recette",
            "tentatives",
            "tentatives_max",
            "verifier",
            "instantane",
            "instantane_note",
        )
    } | {
        "cahier": (m.get("cahier") or "")[:300],
        "controles": [{"name": c.get("name", ""), "command": c.get("command", "")} for c in m.get("controles") or []],
    }


def state():
    return {"liste": [summary(m) for m in read()]}


# --- The model's tools
def report(ident, new_state, text):
    """Called by the tools mission_terminer and mission_bloquee.

    A mission with checks (a recipe's, E-3) is not done when the model says so: its report is kept and Lutin runs
    the checks before its next turn (`_verify`)."""
    current = find(ident)
    if new_state == "terminee" and current and current.get("controles") and current.get("autonome"):
        modify(ident, verifier=True, bilan=str(text)[:4000], message="")
        return _t(
            "Noté. Lutin lance maintenant les contrôles de la mission ({}) : s'ils passent, elle est terminée ; sinon, tu en auras le résultat au tour suivant. Termine ce tour."
        ).format(", ".join(c["name"] for c in current["controles"]))
    if new_state == "terminee":
        m = modify(ident, etat="terminee", end_reason="done", bilan=str(text)[:4000], fin=int(time.time()), message="")
        notify(m, _t("terminée. {}").format(str(text)[:300]))
    else:
        m = modify(ident, etat="bloquee", question=str(text)[:2000], message="")
        notify(m, _t("a besoin de toi : {}").format(str(text)[:300]))
    return _t("Noté. La mission est « {} ».").format(
        _t("terminée") if new_state == "terminee" else _t("en attente de ta réponse")
    )


INSTRUCTION = (
    "# MISSION LONGUE\n"
    "Tu mènes une mission de plusieurs heures, seul : l'utilisateur ne répond pas pendant que tu travailles. Procède par étapes : écris d'abord un plan dans la fiche de suivi (outil suivi), puis exécute-le étape par étape "
    "avec tes outils (écrire les fichiers, lancer les tests et les commandes, versionner avec git si le dossier est un dépôt). Vérifie ce que tu fais (relance les tests, relis le résultat) avant de passer à la suite, "
    "et mets la fiche à jour à chaque étape (coche l'étape faite : suivi, section plan, mode cocher). Ne demande jamais de confirmation pour ce que ta mission couvre : fais-le. Reste dans le dossier de travail. "
    "Si une décision t'appartient à l'utilisateur et que tu ne peux vraiment pas la prendre à sa place, appelle mission_bloquee avec UNE question précise. "
    "Quand tout est fait ET vérifié, appelle mission_terminer avec un bilan (ce qui a été fait, comment le lancer, ce qui reste imparfait)."
)


def instruction_system():
    """The system paragraph of a mission turn."""
    return "\n\n" + _t(INSTRUCTION)


def turn_prompt(m):
    """The request of one turn: the brief at the first turn, "continue" after it, with the note of the user if there is
    one."""
    point = "\n\n" + _t(
        "Termine ce tour par un court point d'avancement dans ta réponse (1 à 3 phrases : ce qui est fait, ce qui reste) : l'utilisateur te suit dans cette conversation."
    )
    if m["tours"] == 0:
        return (
            _t(
                "MISSION « {} »\n\nCahier des charges :\n{}\n\nCommence par le plan dans la fiche de suivi, puis exécute la première étape."
            ).format(m["nom"], m["cahier"])
            + point
        )
    note = (
        ("\n\n" + _t("Message de l'utilisateur (réponse à ta question ou nouvelle consigne) : {}").format(m["note"]))
        if m.get("note")
        else ""
    )
    if m.get("controle_echoue"):
        # E-3: the next attempt knows which check failed and how its output ended (ADR 0025 point 5b)
        note += "\n\n" + m["controle_echoue"]
    return (
        _t(
            "Continue la mission : relis la fiche de suivi et exécute l'étape suivante avec tes outils. Si tout est fait et vérifié, appelle mission_terminer."
        )
        + note
        + point
    )


MAX_LOG = 8  # last actions kept for the page
# Seconds between two updates of the "the model is thinking..." message: the missions file is not
# rewritten at each token.
MESSAGE_TIMEOUT = 3.0


def follow_turn(ident, now=time.time):
    """The event function of a mission turn.

    It shows nothing on the page (nobody is logged in to it), but keeps the progress of the mission up to date: what
    the model does RIGHT NOW (thinking, writing, running such tool) and the last actions. The banner does not stay
    on "turn 1 in progress..." for minutes without anyone knowing whether something happens.
    """
    counts = {"pensee": 0, "texte": 0, "dernier": 0.0}
    figures = {"written": 0, "context": 0, "tools": {}}

    def note(line):
        try:
            current = find(ident)
            if current is None:
                return
            journal = [*list(current.get("journal") or []), line][-MAX_LOG:]
            modify(ident, message=line, journal=journal)
        except ValueError:
            pass

    def emit(e):
        kind = e.get("type")
        if kind == "accord_impossible":
            # an action nobody could approve: the turn ends blocked on it (L-8)
            emit.refused.append(" : ".join(x for x in (e.get("titre", ""), e.get("detail", "")) if x))
            return
        if kind == "pensee":
            counts["pensee"] += len(e.get("texte") or "")
        elif kind == "texte":
            counts["texte"] += len(e.get("texte") or "")
        elif kind == "vitesse":
            figures["written"] += int(e.get("jetons") or 0)
            return
        elif kind == "jetons":
            figures["context"] = int(e.get("utilise") or 0) or figures["context"]
            return
        elif kind == "outil":
            tool = str(e.get("nom") or "")
            figures["tools"][tool] = figures["tools"].get(tool, 0) + 1
            args = ", ".join(f"{k}={str(v)[:60]}" for k, v in list((e.get("args") or {}).items())[:2])
            note("⚙ {} {}".format(e.get("nom", ""), args).strip())
            counts["pensee"] = counts["texte"] = 0
            return
        elif kind == "resultat":
            note("↳ {} : {}".format(e.get("nom", ""), " ".join(str(e.get("texte") or "").split())[:90]))
            return
        elif kind in ("info", "erreur", "etat"):
            note(" ".join(str(e.get("texte") or "").split())[:160])
            return
        else:
            return
        t = now()
        if t - counts["dernier"] >= MESSAGE_TIMEOUT:
            counts["dernier"] = t
            try:
                modify(
                    ident,
                    message=(
                        _t("le modèle réfléchit… ({} caractères)").format(counts["pensee"])
                        if counts["pensee"] and not counts["texte"]
                        else _t("le modèle écrit sa réponse… ({} caractères)").format(counts["texte"])
                    ),
                )
            except ValueError:
                pass

    emit.refused, emit.figures = [], figures
    return emit


def figures(m):
    """What the mission used so far: `{seconds, tokens_written, context_tokens, tools}` (`m`: a mission or None)."""
    m = m or {}
    return {
        "seconds": round(float(m.get("secondes") or 0)),
        "tokens_written": int(m.get("jetons_ecrits") or 0),
        "context_tokens": int(m.get("contexte") or 0),
        "tools": dict(m.get("outils_appeles") or {}),
    }


def _used(current, figures, seconds):
    """The stored fields of `figures` once a turn more is counted."""
    tools = dict(current.get("outils_appeles") or {})
    for name, times in figures["tools"].items():
        tools[name] = tools.get(name, 0) + times
    return {
        "secondes": round(float(current.get("secondes") or 0) + seconds, 1),
        "jetons_ecrits": int(current.get("jetons_ecrits") or 0) + figures["written"],
        "contexte": figures["context"] or int(current.get("contexte") or 0),
        "outils_appeles": tools,
    }


def _seed_sheet(m, conversation):
    """The first turn of a mission starts from a sheet that already says the goal, the success criteria (a recipe's) and
    the budgets (RUNTIME-006): the model completes the plan, the constraints and the deliverables, and ticks them."""
    criteria = [x for x in str(m.get("criteres") or "").splitlines() if x.strip()]
    try:
        progress_sheet.seed(
            conversation,
            {
                "objectif": [m["nom"]],
                "criteres": criteria,
                "budgets": [
                    _t("durée maximale : {} h").format(m["duree_h"]),
                    _t("tours automatiques au plus : {}").format(MAX_TURNS),
                ],
            },
        )
    except (ValueError, OSError) as error:
        _m.log_event("Mission « {} » : fiche de suivi non préparée : {!r}".format(m["nom"], error))


# --- The thread
def _turn(m):
    """One turn of the mission.

    Returns False without doing anything if no seat is free or if the working folder is busy with another reply, True
    if a turn took place.
    """
    if turn_runner.full():
        return False
    conv = _m.conv_read(m["conv"]) if m.get("conv") and storage.conv_exists(m["conv"]) else None
    new = conv is None
    if new:
        conv = _m.conv_new()
        conv["titre"] = "🎯 " + m["nom"]
        conv["travail"] = m["travail"]
    # a team worker works in its ephemeral workspace, never in a registered folder (ADR 0028, G-3)
    where = {"ephemeral": m["espace"]} if m.get("espace") else {"work": m["travail"]}
    try:
        # A conversation where someone is typing waits (ADR 0015).
        seat = turn_runner.reserve(conv, also=lambda stop: ALIVE["arrets"].__setitem__(m["id"], stop), **where)
    except turn_runner.TurnRefused as refusal:
        if new:
            storage.conv_delete(conv["id"])
        if refusal.code == turn_runner.WORKSPACE_CONFLICT:
            modify(m["id"], message=refusal.message[:200])
        return False
    stop = seat.stop
    if m["tours"] == 0:
        _seed_sheet(m, conv["id"])
    autonome = bool(m["autonome"])
    base = _m.settings()
    if m.get("lie"):
        # A mission run in a conversation follows its options (autonome means "Fichiers auto" AND "Commandes auto"
        # ticked), read again at each turn.
        o = storage.options_read(m["conv"])
        autonome = bool(o.get("auto_ecriture") and o.get("auto_commandes"))
        base = storage.apply_options(base, m["conv"])
        if autonome != bool(m["autonome"]):
            modify(m["id"], autonome=autonome)
    worker = bool(m.get("equipe"))
    if worker:
        # a worker of a team (ADR 0028): its files are written without asking (they are in its own workspace), its
        # commands are never approved for it (an ask is refused and the worker waits, L-8), no web, no connector, and
        # a machine that stops answering is never replaced by this one
        autonome = False
    r = dict(
        base,
        mode="technique",
        memoire_longue="fichier",
        fiche_scribe=True,
        auto_ecriture=autonome or worker,
        auto_commandes=autonome,
        _mission=m["id"],
    )
    if worker:
        r.update(web=False, _sans_mcp=True, _equipe=True, machine=m.get("machine") or "")
        if m.get("modele"):
            r["modele"] = m["modele"]  # the one of its profile (`team_room`)
    if m.get("outils"):
        # a recipe's tools (E-3): the others are switched off for this turn, the mission's own tools always stay
        from . import recipes

        kept = set(m["outils"]) | recipes.ALWAYS_TOOLS
        r["outils_desactives"] = sorted(
            set(r.get("outils_desactives") or []) | {t["function"]["name"] for t in _m.TOOLS} - kept
        )
    before = sum(1 for x in conv["messages"] if x.get("role") == "tool")
    modify(m["id"], conv=conv["id"], message=_t("tour {} en cours…").format(m["tours"] + 1))
    failure, began = None, time.monotonic()
    follower = follow_turn(m["id"])
    try:
        seat.run(turn_prompt(m), follower, r, identity="mission", read_only=not (autonome or worker))
    except Exception as error:  # noqa: BLE001
        failure = error
        _m.log_event("Mission « {} » : tour en erreur : {!r}".format(m["nom"], error))
    finally:
        seat.release()
        ALIVE["arrets"].pop(m["id"], None)
    current = find(m["id"])
    if current is None:
        return True
    try:
        after = _m.conv_read(conv["id"])
        done = sum(1 for x in after["messages"] if x.get("role") == "tool") - before
    except (ValueError, OSError):
        done = 0
    fields = {"tours": current["tours"] + 1, "actions": current.get("actions", 0) + max(0, done), "message": ""}
    fields.update(_used(current, follower.figures, time.monotonic() - began))
    if current.get("note") == m.get("note"):
        # The instruction was given at this turn; one that arrived during the turn waits for the next.
        fields["note"] = ""
    if m.get("controle_echoue"):
        fields["controle_echoue"] = ""  # given at this turn
    if current["etat"] == "en_cours" and stop.is_set():
        # The user clicked Stop during this turn: the mission is paused (write "continue" or click Resume).
        fields.update(etat="pause", message=_t("Arrêtée par toi. Écris « continue » ou clique sur Reprendre."))
    elif current["etat"] == "en_cours" and failure is None and follower.refused:
        # SECURITY-014: nobody was there to approve; the mission does not go on as if nothing was asked
        actions = follower.refused[:3]
        fields.update(
            etat="bloquee",
            question=_t(
                "Lutin a besoin de ton accord pour : {}. Personne n'était là pour le donner : rien n'a été fait. Si tu es d'accord, coche l'accord automatique de la mission (ou une règle d'accord), sinon dis-lui comment faire autrement ; puis réponds pour qu'elle continue."
            ).format(" ; ".join(actions)),
        )
        tasks.note("mission", m["id"], "approval_needed", {"actions": actions})
        notify(current, _t("attend ton accord pour : {}").format(" ; ".join(actions)[:200]))
    elif current["etat"] == "en_cours":
        # The model did not conclude, and the user did not pause.
        if failure is not None:
            fields["erreurs"] = current.get("erreurs", 0) + 1
            fields["message"] = str(failure)[:200]
            spent = budgets.exceeded("mission", {"errors": fields["erreurs"]}, {"errors": MAX_CONSECUTIVE_ERRORS})
            if spent is not None:
                budgets.report("mission", m["id"], spent)
                fields.update(
                    etat="pause",
                    message=_t("En pause après {} erreurs de suite : {}").format(
                        MAX_CONSECUTIVE_ERRORS, str(failure)[:160]
                    ),
                )
                notify(current, _t("en pause après des erreurs : {}").format(str(failure)[:200]))
        else:
            fields["erreurs"] = 0
            fields["sans_action"] = 0 if done > 0 else current.get("sans_action", 0) + 1
            spent = budgets.exceeded("mission", {"idle_turns": fields["sans_action"]}, {"idle_turns": MAX_IDLE_TURNS})
            if spent is not None:
                budgets.report("mission", m["id"], spent)
                fields.update(
                    etat="bloquee",
                    question=_t(
                        "Je n'avance plus : {} réponses de suite sans aucune action. Que dois-je faire ?"
                    ).format(MAX_IDLE_TURNS),
                    sans_action=0,
                )
                notify(current, _t("n'avance plus et a besoin de toi."))
    modify(m["id"], **fields)
    return True


def _verify(m):
    """Runs the checks of a mission whose model said it is done (E-3, ADR 0025 point 5b).

    All pass: the mission is done. One fails: the next attempt is given its name and the end of its output, or, after
    the last attempt, the mission waits for its owner. A check that is refused, or that needs an approval it was not
    given, is not run and the mission waits for its owner (the model cannot change a rule). Each attempt is a `check`
    event of the task. Pausing or stopping the mission stops the check that runs; the checks run again on resume."""
    from . import recipes

    stop = threading.Event()
    ALIVE["arrets"][m["id"]] = stop
    modify(m["id"], message=_t("contrôles en cours…"))
    try:
        results = recipes.run_checks(m.get("controles") or [], m["dossier"], stop)
    finally:
        ALIVE["arrets"].pop(m["id"], None)
    current = find(m["id"])
    if current is None or current["etat"] != "en_cours" or any(r["reason"] == "stop" for r in results):
        return
    attempt, of = current.get("tentatives", 0) + 1, current.get("tentatives_max", recipes.ATTEMPTS_DEFAULT)
    failed = next((r for r in results if not r["ok"]), None)
    detail = {
        "attempt": attempt,
        "of": of,
        "passed": failed is None,
        "checks": [{k: r[k] for k in ("name", "ok", "exit", "seconds", "reason")} for r in results],
    }
    if failed is not None:
        detail.update(failed=failed["name"], tail=failed["tail"])
    tasks.note("mission", m["id"], "check", detail)
    fields = {"tentatives": attempt, "verifier": False, "message": ""}
    if failed is None:
        fields.update(
            etat="terminee",
            end_reason="done",
            fin=int(time.time()),
            bilan=(current.get("bilan") or "")
            + "\n\n"
            + _t("Contrôles passés : {}.").format(", ".join(r["name"] for r in results)),
        )
        finished = modify(m["id"], **fields)
        notify(finished, _t("terminée, contrôles passés. {}").format((current.get("bilan") or "")[:300]))
    elif failed["reason"] == "refused":
        fields.update(
            etat="bloquee",
            question=_t(
                "Le contrôle « {} » n'a pas été lancé : {}. Change la règle d'accord ou la recette, puis réponds pour que la mission continue."
            ).format(failed["name"], failed["tail"]),
        )
        notify(modify(m["id"], **fields), _t("un contrôle n'a pas pu être lancé."))
    elif attempt < of:
        fields.update(controle_echoue=recipes.feedback(failed, attempt, of))
        modify(m["id"], **fields)
    else:
        fields.update(
            etat="bloquee",
            question=_t(
                "Les contrôles échouent encore après {} tentative(s). Dernier échec : « {} » ({}). Fin de sa sortie :\n{}\n\nDonne-lui une piste (elle aura de nouveau {} tentative(s)), ou arrête la mission."
            ).format(of, failed["name"], recipes.how(failed), failed["tail"][-1200:] or _t("(rien)"), of),
        )
        notify(modify(m["id"], **fields), _t("ses contrôles échouent encore et elle a besoin de toi."))


STOPPED = "stopped"  # what `advance` answers when the mission's budget ended it


def advance(m):
    """One step of the running mission `m`: its budget (which ends it), its checks, or one turn. Returns True when a turn or
    the checks ran, STOPPED when a budget ended the mission, False when nothing could run (no seat, a busy folder). The
    missions loop and the team loop (ADR 0028: the workers carry `equipe`) both move a mission through here."""
    if m.get("instantane_a_prendre"):
        try:
            m = _snapshot_before(m)
        except ValueError:
            return False  # deleted while its folder was copied
    spent = budgets.exceeded(
        "mission",
        {"hours": (time.time() - m["debut"] - int(m.get("attente") or 0)) / 3600, "turns": m["tours"]},
        {"hours": m["duree_h"], "turns": min(MAX_TURNS, m.get("tours_max") or MAX_TURNS)},
    )
    if spent is not None:
        budgets.report("mission", m["id"], spent)
        report_text = m.get("bilan") or _t(
            "Arrêtée : la durée ou le nombre de tours maximal est atteint. Le travail déjà fait est dans le dossier ; relis la conversation « 🎯 » pour l'état exact."
        )
        if m.get("verifier"):
            report_text += "\n\n" + _t("Les contrôles n'ont pas été lancés : la limite est atteinte avant.")
        finished = modify(
            m["id"], etat="terminee", end_reason="budget", fin=int(time.time()), verifier=False, bilan=report_text
        )
        notify(finished, _t("arrêtée : la durée ou le nombre de tours maximal est atteint."))
        return STOPPED
    if m.get("verifier"):
        # the model said it is done: the checks run before anything else (after a restart too)
        _verify(m)
        return True
    if m.get("programme"):  # an agent whose profile names a program of another maker (F.3)
        from . import external_agents

        return external_agents.turn(m)
    return _turn(m)


def one_step():
    """Moves the first running mission forward by one turn. Returns True if a turn took place."""
    for m in read():
        if m["etat"] != "en_cours" or m.get("equipe"):
            continue  # (a team's worker is moved by the team loop, ADR 0028)
        moved = advance(m)
        if moved is True:
            return True
        if moved is False and turn_runner.full():
            return False  # nobody has a seat: the loop waits instead of spinning
    return False  # (a busy folder does not stop it from trying the next mission)


def recover():
    """At the start of the mission thread, after Lutin stopped (ADR 0025, RUNTIME-009): a running mission whose last
    turn left a tool call without its result does not know whether that action happened. It asks the person instead of
    going on (`bloquee`, with the action named); the call is never run again (its next turn reads it as interrupted,
    `storage.repair_conversation`). A running mission with no such call resumes from where it is: what it did is in its
    conversation and its progress sheet. Both are written in the task's history (`recovered`)."""
    from . import external_agents

    external_agents.recover(read())
    for m in read():
        if m["etat"] != "en_cours":
            continue
        if m.get("lance"):  # another maker's program was at work: what it did, and spent, is not known
            name = external_agents.PROGRAMS.get((m.get("programme") or {}).get("id"), {}).get("name", "?")
            blocked = modify(
                m["id"],
                etat="bloquee",
                message="",
                lance=False,
                question=_t(
                    "Lutin s'est arrêté pendant que {} travaillait, et l'argent de ce passage a pu être dépensé. Relis sa copie, puis réponds pour qu'il recommence."
                ).format(name),
            )
            tasks.note("mission", m["id"], "recovered", {"resumed": False, "uncertain": [name]})
            notify(blocked, _t("attend ta vérification après un arrêt de Lutin."))
            continue
        conv = _m.conv_read(m["conv"]) if m.get("conv") and storage.conv_exists(m["conv"]) else None
        uncertain = storage.unanswered_calls(conv) if conv else []
        if not uncertain:
            tasks.note("mission", m["id"], "recovered", {"resumed": True})
            continue
        names = [(c.get("function") or {}).get("name", "") or "?" for c in uncertain]
        blocked = modify(
            m["id"],
            etat="bloquee",
            message="",
            question=_t(
                "Lutin s'est arrêté pendant « {} » : on ne sait pas si c'est fait. Vérifie, puis réponds pour que la mission continue."
            ).format(", ".join(names)),
        )
        tasks.note("mission", m["id"], "recovered", {"resumed": False, "uncertain": names})
        notify(blocked, _t("attend ta vérification après un arrêt de Lutin."))


def start():
    """Starts the mission thread, unless it runs already; the missions that were running are recovered first."""
    if ALIVE["fil"] and ALIVE["fil"].is_alive():
        return
    recover()
    ALIVE["stop"].clear()
    ALIVE["fil"] = scheduler.join(
        "missions",
        lambda: one_step(),
        PERIOD,
        ALIVE["stop"],
        lambda error: _m.log_event(f"Missions : {error!r}"),
    )


def stop_mission():
    """Stops the loop and every running turn."""
    ALIVE["stop"].set()
    for event in list(ALIVE["arrets"].values()):
        event.set()


# --- The panel's actions
@scheduler.wakes("missions")
def action(nom, data):
    """Applies an action of the panel: creer, pause, reprendre, repondre, arreter, supprimer. Returns the state."""
    ident = str(data.get("id", ""))
    if nom == "creer":
        return summary(
            create(
                data.get("nom"),
                data.get("cahier"),
                data.get("travail"),
                data.get("duree_h", DURATION_DEFAULT_H),
                data.get("autonome", True),
            )
        )
    m = find(ident)
    if m is None:
        raise ValueError(_t("Cette mission n'existe plus."))
    if nom == "pause":
        modify(ident, etat="pause", message="")
        if ident in ALIVE["arrets"]:
            ALIVE["arrets"][ident].set()  # the turn in progress stops; the mission resumes when resumed
    elif nom == "reprendre":
        # a mission that waited for its owner after its checks gets its attempts again (E-3)
        again = {"tentatives": 0} if m.get("controles") and m["etat"] == "bloquee" else {}
        modify(ident, etat="en_cours", erreurs=0, sans_action=0, message="", **again)
    elif nom == "repondre":
        # An answer to a question, or an instruction added along the way.
        text = " ".join(str(data.get("texte", "")).split())[:2000]
        if not text:
            raise ValueError(_t("Écris ta réponse ou ta consigne."))
        again = {"tentatives": 0} if m.get("controles") and m["etat"] == "bloquee" else {}
        modify(
            ident,
            note=text,
            question="",
            **({"etat": "en_cours"} if m["etat"] in ("bloquee", "pause") else {}),
            **again,
        )
    elif nom == "arreter":
        modify(
            ident,
            etat="terminee",
            end_reason="stopped",
            fin=int(time.time()),
            bilan=m.get("bilan") or _t("Arrêtée par toi."),
        )
        if ident in ALIVE["arrets"]:
            ALIVE["arrets"][ident].set()
    elif nom == "supprimer":
        if ident in ALIVE["arrets"]:
            ALIVE["arrets"][ident].set()
        with LOCK:
            # The "🎯" conversation stays in the list: it is yours.
            _write([x for x in read() if x["id"] != ident])
    else:
        raise ValueError(_t("Action inconnue."))
    return state()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, ALIVE, initial=True, close=lambda: _context.stopping(stop_mission, ALIVE["fil"]))
