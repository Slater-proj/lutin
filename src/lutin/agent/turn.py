"""One conversation turn: the user's message, the agent loop, then the saving of the conversation and the background scribe."""

from .. import loop_detection as _boucles
from .. import progress_sheet as _suivi
from .. import turn_state as _etat_tour
from ..i18n import t as _t
from datetime import datetime
import secrets
import threading
import time
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .engine import _estimate_before_load
from .context import history_room, overflows
from .scribe import SCRIBE_MESSAGES, _signature, cancel_scribe, long_memory, scribe, start_scribe, unread_messages
from .summaries import prune


def timestamp():
    """La date et l'heure (locales, à la seconde) d'un message : la page les montre sous chaque bulle."""
    return datetime.now().isoformat(timespec="seconds")


def turn(
    conv, texte, emit, r=None, stop=None, remplacer_depuis=None, identite="", lecture_seule=False, images=(), pieces=()
):
    """Un tour de conversation : message de l'utilisateur, puis la boucle de l'agent (réponse, outils, réponse...). emit(evenement) envoie à la page.
    stop (threading.Event) : déclenché par le bouton Arrêter ; le tour s'arrête alors pour de bon (modèle, outils, accords). Fermer la page ne l'arrête pas.
    remplacer_depuis : indice d'un message de l'utilisateur à remplacer (modifier un message / régénérer) ; ce message et tout ce qui le suit sont retirés d'abord.
    images : identifiants d'images jointes à ce message (voir images.py). pieces : documents et fichiers texte joints, [{id, nom}] (voir attachments.py).
    lecture_seule : tâches planifiées, où personne ne peut accepter : lecture et recherche seulement, tout le reste est simulé comme dans l'essai à blanc."""
    r = dict(r or _m.settings())
    if lecture_seule:
        r["essai_a_blanc"] = True
    stop = stop if stop is not None else threading.Event()
    etat = _etat_tour.begin(
        conv["id"], stop
    )  # le tour dit lui-même où il en est (turn_state.py), quel que soit celui qui le lance : page, tâche planifiée, mission, addon
    cancel_scribe(conv.get("id"))  # une nouvelle demande : le scribe de fond n'écrit plus rien
    _scribe_rank(conv)
    try:
        _run_turn(conv, texte, emit, r, stop, remplacer_depuis, identite, lecture_seule, images, pieces)
    finally:
        _etat_tour.end(etat)


def _scribe_rank(conv):
    """Le rang lu par le scribe de fond est dans la conversation enregistrée ; celle qu'a lue l'appelant peut dater d'avant. Repris s'il s'agit des
    mêmes messages (sinon on garde le sien : au pire, le scribe relit un lot, et la fiche n'accepte pas de doublon)."""
    try:
        enregistree = _m.conv_read(conv["id"])
    except (KeyError, ValueError):
        return
    if enregistree.get("scribe_a") and _signature(enregistree, len(enregistree.get("messages") or [])) == _signature(
        conv, len(conv.get("messages") or [])
    ):
        conv["scribe_a"] = enregistree["scribe_a"]


def _run_turn(conv, texte, emit, r, stop, remplacer_depuis, identite, lecture_seule, images, pieces):
    """Le corps de `tour` : `r` est déjà une copie des réglages et `stop` existe."""
    sortie_page, parle = emit, {"texte": False}

    def emit(evenement):  # noqa: F811  (même nom : tout le tour passe par ici, pour savoir si la page a reçu une réponse)
        if evenement.get("type") in ("texte", "erreur"):
            parle["texte"] = True
        _etat_tour.touch(
            conv["id"]
        )  # un signe de vie : un tour qui n'en donne plus est dit « sans signe de vie », pas « en cours »
        sortie_page(evenement)

    _m.refresh_plan()
    if remplacer_depuis is not None:
        i = int(remplacer_depuis)
        if not (0 <= i < len(conv["messages"]) and conv["messages"][i].get("role") == "user"):
            raise ValueError("Ce message n'existe plus dans la conversation (recharge-la).")
        del conv["messages"][i:]
        conv["taches"] = []  # la liste de tâches venait de la suite supprimée
        conv.pop("jetons", None)  # le chiffre de contexte de l'ancienne suite n'est plus vrai
    if conv.get("taches") and all(t.get("etat") == "fait" for t in conv["taches"]):
        conv["taches"] = []  # la liste de la demande précédente est entièrement faite : on repart d'une page blanche
        emit({"type": "taches", "liste": []})

    def accord(titre, detail, diff, auto=False):
        if stop.is_set():
            raise _m.TurnStopped()
        if ctx.get("essai"):
            # Essai à blanc : on montre ce qui aurait été fait, rien n'est écrit ni lancé, personne n'a à répondre.
            emit({"type": "essai", "titre": titre, "detail": detail, "diff": diff})
            ctx["dernier_accord"] = "essai"
            ctx["essai_titre"] = str(titre)[
                :120
            ]  # le modèle le relit dans le résultat : de QUOI il s'agit, et que cela n'existe pas
            return False
        sujet = (
            ctx.get("sujet_accord") or {}
        )  # posé par l'outil qui demande (une commande) : ce qui peut être retenu, et pourquoi on demande
        raison = (
            ""
            if auto
            else (
                sujet.get("raison")
                or _t("La case d'accord automatique correspondante n'est pas cochée pour cette conversation.")
            )
        )  # pourquoi on te demande : jamais un mystère
        if auto and ctx.get("web_lu") and not ctx.get("web_confiance"):
            # Garde-fou : du texte venu d'internet a été lu pendant ce tour, il pourrait contenir une consigne piégée. Plus d'accord automatique jusqu'à la fin du tour.
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "Du contenu web a été lu : l'accord automatique est suspendu pour la suite de cette demande (il revient tout seul à la demande suivante), ta confirmation est demandée."
                    ),
                }
            )
            auto = False
            raison = _t(
                "Accord automatique suspendu : du contenu web a été lu pendant cette demande, il pourrait contenir une consigne piégée."
            )
            if not ctx.get("suspension_signalee"):
                ctx["suspension_signalee"] = True
                emit(
                    {"type": "accord_suspendu", "raison": raison}
                )  # la page marque les cases : cochées, mais suspendues jusqu'à la fin de CETTE demande seulement
        if auto:
            emit({"type": "info", "texte": "Accord automatique : " + titre})
            ctx["dernier_accord"] = "auto"
            return True
        if ctx.get("mission"):
            # Mission longue : personne ne peut accepter. Ce qui n'est pas accordé d'office (contenu web lu pendant le tour, accord non coché) est refusé, et le modèle le sait.
            emit({"type": "info", "texte": _t("Refusé (mission sans surveillance) : {}").format(titre)})
            ctx["dernier_accord"] = "refuse"
            return False
        a = _m.PendingApproval(titre, detail, diff, conv["id"])
        suspendu = bool(ctx.get("suspension_signalee"))
        a.carte = {
            "type": "approbation",
            "id": a.id,
            "titre": titre,
            "detail": detail,
            "diff": diff,
            "raison": raison,
            "suspendu": suspendu,
            "retenir": bool(sujet.get("retenir")),
        }
        with _etat_tour.waiting(
            conv["id"], titre
        ):  # dit AVANT la carte : quand la page la reçoit, le tour est déjà « en attente d'un accord »
            emit(
                {"type": "approbation", **a.carte}
            )  # le type écrit ici aussi : les lectures de la source (inventaire du contrat, tests/test_api_v1_turns.py) le voient
            ok = a.attendre(stop=stop)
        if stop.is_set():
            raise _m.TurnStopped()
        if ok and a.retenir != "once" and sujet.get("retenir") and sujet.get("commande"):
            from .. import approval_rules

            try:
                if approval_rules.remember(sujet["commande"], a.retenir, conv["id"]):
                    emit(
                        {
                            "type": "info",
                            "texte": _t("Retenu : cette commande ne sera plus demandée ({}).").format(
                                _t("dans cette conversation")
                                if a.retenir == "chat"
                                else _t("règle enregistrée, à retirer dans Réglages")
                            ),
                        }
                    )
            except ValueError as refus_regle:
                emit({"type": "info", "texte": str(refus_regle)})
        if ok and a.reactiver and suspendu:
            ctx["web_confiance"] = (
                True  # choisi sur la carte : l'accord automatique reprend pour la suite de CETTE demande
            )
            emit({"type": "accord_retabli"})
        emit({"type": "info", "texte": (_t("Accepté : {}") if ok else _t("Refusé : {}")).format(titre)})
        ctx["dernier_accord"] = "manuel"
        return ok

    ctx = {
        "essai": bool(r.get("essai_a_blanc")),
        "identite": identite,
        "accord": accord,
        "auto_ecriture": bool(r.get("auto_ecriture")),
        "auto_commandes": bool(r.get("auto_commandes")),
        "mission": r.get("_mission", ""),
        "stop": stop,
        "conv": conv,
        "emit": emit,
        "web": bool(r.get("web", True)),
        "limite_ram": int(r.get("limite_ram_commande_go", 0) * _m.GB),
        "tour": {
            "id": datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2),
            "conversation": conv["id"],
            "fichiers": {},
        },
    }
    dernier = conv["messages"][-1] if conv["messages"] else None
    if dernier and dernier.get("role") == "user" and dernier.get("content") == texte:
        emit(
            {
                "type": "info",
                "texte": "Cette demande est déjà dans la conversation sans réponse : je la reprends sans la dupliquer.",
            }
        )
    else:
        conv["messages"].append(
            dict(
                {"role": "user", "content": texte, "ts": timestamp()},
                **({"images": list(images)} if images else {}),
                **({"pieces": list(pieces)} if pieces else {}),
            )
        )
    if images and not any(m.get("images") for m in conv["messages"][-1:]):
        conv["messages"][-1]["images"] = list(images)  # demande reprise sans doublon : on lui rend ses images
    if pieces and not conv["messages"][-1].get("pieces"):
        conv["messages"][-1]["pieces"] = list(pieces)
    if conv["titre"] == "Nouvelle conversation":
        conv["titre"] = " ".join(texte.split())[:60]
    _m.repair_conversation(conv)
    if not _m.check_before_request(r, emit, conv["id"], stop):
        _m.conv_write(conv)  # la demande est gardée : « continue » la relancera quand le problème sera réglé
        emit({"type": "fin", "conversation": {"id": conv["id"], "titre": conv["titre"]}})
        return
    _estimate_before_load(r, emit)
    r["memoire_longue"] = long_memory(conv, r)  # la fiche de suivi, pour toute conversation (ADR 0019)
    try:
        place = history_room(
            conv, r
        )  # une fois pour le tour : les outils et le système ne changent pas d'ici la réponse
        r["fiche_active"] = agent.active_sheet(conv, r, place)
        if r["fiche_active"]:
            place = history_room(conv, r)  # avec l'outil de la fiche
        prune(
            conv, r, emit, place=place
        )  # tâches planifiées et réponses automatiques comprises : elles prenaient le résumé, leur conversation ne doit pas grossir sans fin
        # le rappel du fil (et sa consigne dans le système) seulement quand le modèle ne voit plus tout : un début retiré (la demande de départ est
        # alors retenue), un ancien résumé, ou un historique qui déborde. Avant ADR 0019, le mode fiche l'allumait dès le premier message.
        r["rappel_ici"] = bool(conv.get("depart") or conv.get("resume")) or overflows(conv, r, place)
        agent.agent_loop(conv, r, emit, ctx, stop)
    except _m.TurnStopped:
        _m.log_event("Tour arrêté par l'utilisateur (conversation {}).".format(conv["id"]))
        emit(
            {
                "type": "info",
                "texte": "Arrêté. Ce qui était déjà fait est gardé dans la conversation ; écris « continue » pour reprendre.",
            }
        )
    except Exception as erreur:  # noqa: BLE001
        _m.log_event("Erreur inattendue dans le tour (conversation {}) : {!r}".format(conv["id"], erreur))
        emit(
            {
                "type": "erreur",
                "texte": _t("Erreur inattendue : {} (détail dans donnees/lutin.log). Ta demande est gardée.").format(
                    str(erreur)[:300]
                ),
            }
        )
    scribe_ensuite = False
    try:
        if r.get("fiche_active") or agent.active_sheet(
            conv, r
        ):  # la réponse a pu faire passer la conversation à mi-chemin du retrait
            reponse = next(
                (
                    m.get("content") or ""
                    for m in reversed(conv["messages"])
                    if m.get("role") == "assistant" and m.get("content")
                ),
                "",
            )
            _suivi.after_turn(conv["id"], texte, reponse, sorted(ctx["tour"]["fichiers"]))
            if r.get("fiche_scribe", True) and not stop.is_set():
                if r.get("_mission"):
                    scribe(
                        conv, r, emit
                    )  # une mission enchaîne ses tours sans attendre personne : un scribe de fond serait annulé à chaque fois
                else:
                    scribe_ensuite = len(unread_messages(conv)) >= SCRIBE_MESSAGES
    except (OSError, ValueError) as erreur:
        _m.log_event("Fiche de suivi non mise à jour (conversation {}) : {!r}".format(conv.get("id"), erreur))
    try:
        if _boucles.repeats_last_answer(conv):
            conv["boucle"] = int(conv.get("boucle") or 0) + 1
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "↻ Cette réponse ressemble presque mot pour mot à la précédente : à ta prochaine demande, j'ordonnerai au modèle d'agir au lieu de répéter."
                    ),
                }
            )
        else:
            conv.pop("boucle", None)
    except Exception as erreur:  # noqa: BLE001
        _m.log_event(f"Détection de boucle impossible : {erreur!r}")
    if conv.get("taches") and not ctx.get("taches_maj") and not lecture_seule:
        conv["taches_age"] = int(conv.get("taches_age") or 0) + 1
        if (
            conv["taches_age"] >= _m.MAX_TASK_AGE
        ):  # le modèle est parti sur autre chose : la liste n'est plus vraie, elle ne doit pas rester là pour toujours
            conv["taches"], conv["taches_age"] = [], 0
            emit({"type": "taches", "liste": []})
            emit(
                {
                    "type": "info",
                    "texte": _t("La liste de tâches n'était plus mise à jour depuis {} réponses : je la ferme.").format(
                        _m.MAX_TASK_AGE
                    ),
                }
            )
    if not parle["texte"] and not stop.is_set() and not lecture_seule and not r.get("_mission"):
        _m.log_event(
            "Demande terminée sans aucune réponse écrite (conversation {}, modèle {}).".format(conv["id"], r["modele"])
        )
        emit(
            {
                "type": "erreur",
                "texte": _t(
                    "Aucune réponse n'a été écrite. Causes fréquentes : la fenêtre de contexte est pleine (jauge en haut de la page : écris /compact ou ouvre une nouvelle conversation), ou le modèle manque de mémoire (ComfyUI occupe la carte graphique). Ta demande est gardée : écris « continue » pour réessayer."
                ),
            }
        )
    if ctx["tour"]["fichiers"]:  # cette demande a touché des fichiers : le bouton « Annuler » les rétablira
        conv["annulable"] = {"id": ctx["tour"]["id"], "fichiers": sorted(ctx["tour"]["fichiers"])}
    _m.conv_write(conv)
    if scribe_ensuite:
        start_scribe(
            conv["id"], r
        )  # hors du tour (ADR 0019, décision 3) : la fin de la réponse n'attend plus le modèle
    if time.time() - _m.PURGE["derniere"] > 1800:  # au plus une fois toutes les 30 minutes
        try:
            _m.purge_data()
        except OSError as erreur:
            _m.log_event(f"Purge impossible : {erreur!r}")
    emit({"type": "fin", "conversation": {"id": conv["id"], "titre": conv["titre"]}})
