"""The agent loop: the model answers, calls tools, gets their results, until its final answer."""

from .. import false_claims as _affirmations
from .. import loop_detection as _boucles
from .. import observatory as _observatoire
from .. import news as _actualites
from .. import produced_files as _fichiers
from .. import images as _images
from .. import attachments as _pieces
from .. import progress_sheet as _suivi
from .. import turn_state as _etat_tour
from .. import prompt_layout as _disposition
from ..i18n import t as _t
import types
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .prompts import flatten_without_tools, known_templates, system_instructions, text_tools_block
from .engine import route_request, vision_model
from .tool_calls import _run_calls, extract_text_calls, mode_tools, removed_result_line
from .context import (
    ADDED,
    CUTS_TOLD,
    TOLD,
    adjust_context,
    announce_reduction,
    reminders_room,
    start_block,
    what_the_model_sees,
)
from .summaries import rephrase_search
from .turn import timestamp
from .model_call import _call_model


def _prepare_loop(conv, r, emit, ctx):
    """Contexte du tour, lu UNE fois : les outils du mode, la fiche de suivi, les extraits du fil, les rappels tirés des documents, la consigne d'exécution, la recherche guidée.
    Rien de ce qui est lu ici ne change d'une étape à l'autre du tour : le début de la requête reste identique, et le moteur le garde en cache.
    Les passages rappelés (fil et documents) se partagent une part de la fenêtre, le fil servi d'abord (prompt_layout, ADR 0013)."""
    tours_max = max(4, int(r.get("tours_max", _m.MAX_TURNS)))
    outils = mode_tools(r)  # seulement les outils utiles dans ce mode : moins de jetons, moins de confusion
    ctx["outils_autorises"] = {t["function"]["name"] for t in outils}
    ctx["plafond_resultat"] = _disposition.result_budget(
        r["num_ctx"], _m.READ_MAX + 2000
    )  # un résultat d'outil prend au plus un dixième de la fenêtre (ADR 0019)
    ctx["plafond_lecture"] = (
        ctx["plafond_resultat"] - 200
    )  # « lire » s'arrête avant, et dit où reprendre : son en-tête et sa dernière ligne tiennent dans le plafond
    masquer = agent.active_sheet(
        conv, r
    )  # conversation longue : les résultats des demandes finies ne sont plus qu'une ligne (ADR 0019)
    fiche, consigne = "", ""
    forcer_fin = (
        False  # le modèle tourne en rond : un dernier tour SANS outil pour qu'il conclue, au lieu de couper net
    )
    try:
        fiche = _suivi.text_for_model(
            conv["id"], r["num_ctx"]
        )  # lue UNE fois pour tout le tour : le début de la requête reste identique, Ollama le garde en cache
    except ValueError:
        fiche = ""
    extraits = ""
    place = reminders_room(conv, r, outils, fiche)
    derniere_demande = next((m.get("content") or "" for m in reversed(conv["messages"]) if m.get("role") == "user"), "")
    if fiche and _suivi.is_state_question(derniere_demande):
        place = 0  # « où en est-on ? » : la fiche répond (ADR 0019, décision 6) ; un passage qui partage « où » ou « reste » ne ferait que brouiller
    if (
        r.get("rappel_ici") and min(_disposition.thread_budget(r["num_ctx"]), place) >= _disposition.RECALL_MIN
    ):  # le début de la conversation n'est plus sous les yeux du modèle : on lui remet ce qui touche à la demande
        try:
            etape = " ".join(_suivi.read(conv["id"])["etape"] + _suivi.read(conv["id"])["objectif"])
            vus = what_the_model_sees(conv, r, outils, fiche, masquer)
            extraits, nb_extraits = _m.thread_recall(
                conv, etape, min(_disposition.thread_budget(r["num_ctx"]), place), vus
            )
            if (
                nb_extraits and TOLD["rappel"].get(conv["id"]) != nb_extraits
            ):  # dit une fois, et quand le nombre change : pas à chaque réponse
                TOLD["rappel"][conv["id"]] = nb_extraits
                emit(
                    {
                        "type": "info",
                        "texte": _t("📎 {} passage(s) retrouvé(s) plus tôt dans cette conversation.").format(
                            nb_extraits
                        ),
                    }
                )
        except Exception as erreur:  # noqa: BLE001  (la recherche ne doit jamais empêcher de répondre)
            _m.log_event(f"Rappel du fil impossible : {erreur!r}")
    rappels_texte, rappels_sources = "", []
    place_documents = min(
        _disposition.documents_budget(r["num_ctx"], extraits), place - len(extraits)
    )  # ce que le fil a laissé de la part des rappels
    place_documents = place_documents if place_documents >= _disposition.RECALL_MIN else 0
    if place_documents:
        try:
            rappels_texte, rappels_sources = _m.automatic_recalls(conv, r, place_documents)
        except Exception as erreur:  # noqa: BLE001
            _m.log_event(f"Rappels automatiques impossibles : {erreur!r}")
    if rappels_sources:
        emit(
            {
                "type": "info",
                "texte": _t("📎 Rappels ajoutés d'après tes documents : {}").format(" ; ".join(rappels_sources[:4])),
            }
        )
    try:
        consigne = _suivi.execution_directive(conv, derniere_demande, conv["id"])
    except ValueError:
        consigne = ""
    if consigne:
        emit({"type": "info", "texte": _t("▶ Validation reçue : j'exécute l'étape en cours sans replanifier.")})
    elif conv.get("boucle"):  # la dernière réponse répétait la précédente : cette fois on ordonne d'agir
        consigne = _boucles.instruction()
    garde = _boucles.Guard()
    guide = ""
    if (
        not consigne
        and not r.get("_mission")
        and "web_chercher" in ctx["outils_autorises"]
        and conv["messages"]
        and conv["messages"][-1].get("role") == "user"
    ):
        guide = _actualites.guided_mode(derniere_demande, r["modele"])
    if guide:
        try:  # actualités, recherche demandée, adresse collée : Lutin cherche et lit lui-même, le modèle ne fait que répondre d'après ce qu'on lui montre
            consigne = (
                _actualites.prepare(
                    conv, derniere_demande, ctx, emit, reformuler=lambda t: rephrase_search(t, r), mode=guide
                )
                or ""
            )
            forcer_fin = bool(consigne)
        except (_m.ToolError, OSError) as erreur:
            _m.log_event(f"Actualités guidées impossibles : {erreur!r}")
            emit(
                {
                    "type": "info",
                    "texte": _t("La recherche d'actualités n'a pas pu se faire ({}) : je continue normalement.").format(
                        erreur
                    ),
                }
            )
    return types.SimpleNamespace(
        tours_max=tours_max,
        outils=outils,
        rappels_texte=rappels_texte,
        fiche=fiche,
        extraits=extraits,
        consigne=consigne,
        derniere_demande=derniere_demande,
        garde=garde,
        forcer_fin=forcer_fin,
        masquer=masquer,
    )


def _step_messages(conv, r, emit, p, idx_tour, dernier_tour, faux_accompli):
    """Les messages d'UNE étape : consignes, résumé, historique (la consigne, la fiche, les extraits et les rappels passent juste avant la dernière question), puis ce qui ne vaut que pour
    cette étape (l'ordre de conclure au dernier tour, la remarque faite à un modèle qui dit avoir agi sans l'avoir fait), et tout à la fin la liste de tâches, qui change en plein tour.
    Le message système ne contient rien qui suive la demande : le moteur garde ce qu'il a déjà lu (prompt_layout, ADR 0013). `p` est ce que `_preparer_boucle` a lu."""
    rappels_texte, consigne, fiche, extraits = p.rappels_texte, p.consigne, p.fiche, p.extraits
    msgs = [{"role": "system", "content": system_instructions(r) + _fichiers.instruction_folder(conv)}]
    if idx_tour == 0:
        for nom_coupe, (taille_coupe, relu_coupe) in sorted(
            _m.CUTS.items()
        ):  # un fichier de mémoire plus long que ce que le modèle relit : tu le sais, au lieu de le découvrir plus tard
            if (
                conv.get("id"),
                nom_coupe,
                taille_coupe,
            ) in CUTS_TOLD:  # une fois par conversation et par taille, pas à chaque message
                continue
            CUTS_TOLD.add((conv.get("id"), nom_coupe, taille_coupe))
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "⚠ {} fait {} caractères et l'assistant n'en relit que {} à chaque conversation : le reste est ignoré. Raccourcis-le (onglet Mémoire) si des informations manquent."
                    ).format(nom_coupe, taille_coupe, relu_coupe),
                }
            )
    msgs += start_block(conv)
    dernier_user = max((i for i, m in enumerate(conv["messages"]) if m.get("role") == "user"), default=-1)
    historique = _pieces.for_model(
        conv["messages"], _pieces.character_budget(r["num_ctx"]), depuis=dernier_user if dernier_user >= 0 else None
    )  # le texte des fichiers joints s'ajoute ici, jamais dans la conversation enregistrée
    if getattr(p, "masquer", False):
        historique = _disposition.mask_old_results(
            historique, removed_result_line
        )  # en un lot, au début de la demande : la requête ne change qu'une fois
    if dernier_user >= 0:
        historique = list(historique)
        historique[dernier_user] = dict(
            historique[dernier_user], **{_images.CURRENT: True}
        )  # ses images restent envoyées pendant toute la demande, quel que soit le nombre d'outils
    if consigne and dernier_user >= 0:
        historique = list(historique)
        historique[dernier_user] = dict(
            historique[dernier_user], content=(historique[dernier_user].get("content") or "") + "\n\n[" + consigne + "]"
        )
    msgs += _disposition.before_last_question(
        list(historique), _disposition.turn_block(fiche, extraits, rappels_texte)
    )  # juste AVANT la dernière question : tout ce qui précède est identique d'une réponse à l'autre (cache du moteur)
    if dernier_tour:  # plus d'outils : le modèle doit répondre avec ce qu'il a trouvé
        msgs.append(
            {
                "role": "user",
                "content": "Tu as assez d'informations. Réponds maintenant à ma demande avec ce que tu as vu, sans appeler d'outil. Si quelque chose manque, dis-le.",
                ADDED: True,
            }
        )
    if faux_accompli:
        msgs += [
            {"role": "assistant", "content": faux_accompli[0], ADDED: True},
            {"role": "user", "content": faux_accompli[1], ADDED: True},
        ]
    return _disposition.attach_tail(
        msgs, _m.text_tasks(conv)
    )  # la liste de tâches à la fin du dernier message : quand elle change, rien de ce qui précède ne change


def _prepare_request(conv, r, emit, ctx, msgs, outils, idx_tour, dernier_tour, derniere_demande):
    """La requête d'une étape : options, ce que le modèle sait faire (réflexion, images, outils), modèle choisi par le routeur, contexte ajusté à la fenêtre.
    Peut changer `r["modele"]` (un modèle qui voit, le choix du routeur). Renvoie (corps, caps, plat) : la requête, les capacités du modèle, et si son gabarit refuse les outils."""
    options = _m.model_options(r, r["temperature"])
    if r.get("num_predict", 0) > 0:
        options["num_predict"] = r["num_predict"]
    caps = agent.current_engine(r).capacites(r["modele"])
    reflechit = bool(r["reflexion"]) and not (
        r.get("reflexion_tours") == "premier" and idx_tour > 0
    )  # option : la réflexion seulement avant la première réponse, pas à chaque retour d'outil
    if reflechit and caps is not None and "thinking" not in caps:
        reflechit = False
        if idx_tour == 0:
            emit({"type": "info", "texte": "Ce modèle n'a pas de mode réflexion : je le désactive pour cette demande."})
    options.update(_m.sampling_options(r, reflechit))
    if idx_tour == 0 and any(m.get("images") for m in conv["messages"][-_images.RECENT :]):
        voit = caps is None or "vision" in caps
        if not voit:
            autre = vision_model(r["modele"])
            if autre:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Ce modèle ne voit pas les images : je passe sur « {} » pour cette demande."
                        ).format(autre),
                    }
                )
                r["modele"] = autre
                caps = agent.current_engine(r).capacites(autre)
            else:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Ce modèle ne voit pas les images et aucun modèle « Images » n'est installé : elles sont ignorées. Onglet Modèles pour en installer un."
                        ),
                    }
                )
    if idx_tour == 0 and route_request(
        r, derniere_demande, any(m.get("images") for m in conv["messages"][-_images.RECENT :]), emit, conv["id"]
    ):
        caps = agent.current_engine(r).capacites(r["modele"])
        reflechit = reflechit and (caps is None or "thinking" in caps)
    # un modèle dont /api/show n'annonce pas les outils : ils sont décrits dans sa consigne et il les appelle en texte (proposition 8, mesurée : voir
    # text_tools_block). Avant, il répondait en texte seul, sans rien pouvoir lire. La requête est aplatie (pas de rôle « tool » pour son gabarit).
    texte_outils = bool(not dernier_tour and outils and caps is not None and "tools" not in caps)
    ctx["outils_texte"] = texte_outils
    if texte_outils and msgs and msgs[0].get("role") == "system":
        msgs[0] = dict(
            msgs[0], content=(msgs[0].get("content") or "") + "\n\n" + text_tools_block(outils)
        )  # dans la liste de l'étape : les nouveaux essais la gardent
    rapport_contexte = {}
    corps = {
        "model": r["modele"],
        "messages": adjust_context(msgs, r["num_ctx"], 1.0, outils, rapport_contexte),
        "stream": True,
        "options": options,
        "think": reflechit,
    }
    if not dernier_tour and outils:  # mode « discussion » : aucun outil, donc rien à envoyer ni à signaler
        if texte_outils:
            if idx_tour == 0:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Ce modèle n'annonce pas d'appel d'outils : je lui décris les outils dans la consigne et il les appelle en texte. C'est moins sûr qu'un modèle prévu pour cela (Qwen 3.8 ou Gemma 4)."
                        ),
                    }
                )
        else:
            corps["tools"] = outils
    announce_reduction(rapport_contexte, emit, ctx, r["num_ctx"])
    plat = r["modele"] in known_templates()
    if plat or texte_outils:
        corps = flatten_without_tools(corps)
        if plat and idx_tour == 0 and outils:
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "Le gabarit de ce modèle refuse les outils : il répond sans lire ni modifier de fichiers. Pour cela, choisis un autre modèle (Qwen ou Gemma)."
                    ),
                }
            )
    if agent.current_engine(r).en_memoire(r["modele"]) is None:
        emit(
            {
                "type": "etat",
                "texte": "Chargement du modèle en mémoire (30 s à 2 min la première fois, ou si ComfyUI lui a pris la carte).",
            }
        )
    return corps, caps, plat or texte_outils  # « plat » : chaque nouvel essai de l'étape est aplati aussi


def agent_loop(conv, r, emit, ctx, stop):
    """La boucle de l'agent : le modèle répond, appelle des outils, on lui rend les résultats, jusqu'à la réponse finale.
    Ses parties : `_preparer_boucle` (le contexte du tour), puis à chaque étape `_messages_de_l_etape`, `_preparer_requete`, `_appeler_modele` et `_executer_appels` ;
    ce qui reste ici est la décision : continuer, relancer, conclure, garder la réponse."""
    p = _prepare_loop(conv, r, emit, ctx)
    tours_max, outils, derniere_demande, garde, forcer_fin = (
        p.tours_max,
        p.outils,
        p.derniere_demande,
        p.garde,
        p.forcer_fin,
    )
    faux_accompli = None  # texte d'un modèle qui prétend avoir écrit un fichier sans l'avoir fait (corrigé une seule fois par demande)
    corrige_affirmation = False
    for idx_tour in range(tours_max):
        _etat_tour.phase(conv["id"], _etat_tour.CONTEXT, step=idx_tour)
        dernier_tour = idx_tour == tours_max - 1 or forcer_fin
        msgs = _step_messages(conv, r, emit, p, idx_tour, dernier_tour, faux_accompli)
        faux_accompli = None
        corps, caps, plat = _prepare_request(conv, r, emit, ctx, msgs, outils, idx_tour, dernier_tour, derniere_demande)
        _etat_tour.phase(conv["id"], _etat_tour.MODEL, r["modele"])
        fini, repli_demande, contenu, pensee, appels = _call_model(
            conv, r, emit, ctx, stop, corps, msgs, outils, caps, plat
        )
        if repli_demande:
            continue  # on refait ce tour avec le modèle de repli (capacités, échantillonnage et contexte recalculés)
        if not fini:
            if contenu.strip():  # le texte déjà écrit est gardé dans la conversation
                conv["messages"].append({"role": "assistant", "content": contenu, "ts": timestamp()})
            emit(
                {
                    "type": "info",
                    "texte": "Ta demande est gardée dans la conversation. Écris « continue » pour que je reprenne là où ça s'est arrêté.",
                }
            )
            break
        if not appels and contenu and ("tools" in corps or ctx.get("outils_texte")):
            recu = []  # ce que le modèle a lu depuis la dernière demande de l'utilisateur : résultats d'outils (fichiers, pages web)
            for x in reversed(conv["messages"]):
                if x.get("role") == "user":
                    break
                if x.get("role") == "tool":
                    recu.append(str(x.get("content") or ""))
            appels, contenu_net = extract_text_calls(contenu, ctx["outils_autorises"], " ".join(recu))
            if appels:
                contenu = contenu_net
                if not ctx.get(
                    "outils_texte"
                ):  # un modèle sans outils annoncés appelle en texte : c'est la règle pour lui, pas un écart à signaler
                    emit(
                        {
                            "type": "info",
                            "texte": "Le modèle a écrit son appel d'outil en texte au lieu d'utiliser le mécanisme prévu : je l'exécute quand même.",
                        }
                    )
        if (
            forcer_fin and appels
        ):  # le dernier tour est sans outil : un appel quand même demandé n'est pas exécuté (ce serait recommencer la boucle)
            appels = []
            if not contenu.strip():
                emit(
                    {
                        "type": "info",
                        "texte": _t("Le modèle n'a pas conclu. Écris « continue », ou reformule ta demande."),
                    }
                )
        message = {"role": "assistant", "content": contenu}
        if pensee.strip():
            message["reflexion"] = pensee.strip()[
                :20000
            ]  # gardée pour l'affichage de la conversation (bloc repliable) ; le modèle ne la reçoit jamais
        if appels:
            message["tool_calls"] = appels
        rappel_faux = (
            ""
            if appels or corrige_affirmation or dernier_tour
            else (
                _affirmations.claims_without_acting(contenu, conv["messages"], ctx["outils_autorises"])
                or _affirmations.announces_without_acting(contenu, appels, ctx["outils_autorises"])
                or (
                    ""
                    if r.get("_mission") or r.get("essai_a_blanc")
                    else _affirmations.forgot_to_write(derniere_demande, conv["messages"], ctx["outils_autorises"])
                )
                or (
                    ""
                    if r.get("essai_a_blanc")
                    else _affirmations.wrongful_refusal(
                        derniere_demande, contenu, conv["messages"], ctx["outils_autorises"]
                    )
                )
            )
        )
        if rappel_faux:
            corrige_affirmation, faux_accompli = True, (contenu, rappel_faux)
            _m.log_event(
                "Le modèle {} affirme avoir agi sans appeler d'outil : je le lui fais remarquer.".format(r["modele"])
            )
            _observatoire.record("relance", conv["id"], motif="affirme sans agir", modele=r["modele"])
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "Le modèle dit avoir agi (fichier, commande, recherche…) sans appeler d'outil : je lui demande de le faire pour de vrai."
                    ),
                }
            )
            continue
        message.setdefault("ts", timestamp())
        conv["messages"].append(message)
        if not appels:
            break
        _run_calls(conv, r, emit, ctx, stop, appels, outils, garde)
        if garde.abandon:
            if forcer_fin:
                break
            forcer_fin = True
            if garde.raison == "errors":
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "↻ Le modèle échoue encore et encore avec le même outil ({} fois de suite) : je lui demande de conclure avec ce qu'il a déjà obtenu."
                        ).format(_boucles.ERRORS_GIVE_UP),
                    }
                )
            else:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "↻ Le modèle tourne en rond (le même appel {} fois) : je lui demande de conclure avec ce qu'il a déjà obtenu."
                        ).format(_boucles.GIVE_UP_THRESHOLD),
                    }
                )
            continue
    else:
        emit(
            {
                "type": "info",
                "texte": "Beaucoup d'étapes d'outils dans ce tour : écris « continue » pour que je poursuive.",
            }
        )
