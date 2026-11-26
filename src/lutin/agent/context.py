"""The context window: how much room the request, the history and the progress sheet may take, the estimate of a
conversation's size, the gauge shown on the page, and the trimming of a request that would not fit."""

from .. import produced_files as _fichiers
from .. import progress_sheet as _suivi
from .. import prompt_layout as _disposition
from ..i18n import t as _t
import json
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .prompts import system_instructions
from .tool_calls import mode_tools, removed_result_line


REQUEST_SHARE = 0.68  # part de la fenêtre que la requête peut prendre (ajuster_contexte rogne au-delà) : le reste est la place de la réponse
ADDED = "consigne_ajoutee"  # marque d'un message que Lutin ajoute à une étape (« Tu as assez d'informations… ») : jamais pris pour la question à garder ; retirée avant l'envoi
MAX_SHARE = 0.85  # jusqu'où la requête peut aller quand le système et les outils ne laissent pas à l'historique son plancher (un quart de la fenêtre)


def history_room(conv, r, outils=None):
    """Ce que la requête laisse aux messages de la conversation, en jetons : la part de la fenêtre que garde ajuster_contexte, moins les outils
    réellement envoyés et le message système (ADR 0018). Les seuils du retrait et du rappel se règlent sur ce chiffre : sur une fenêtre de
    8 192 jetons, les schémas des outils en prennent près de la moitié, et la requête était rognée bien avant que le début sorte (le début de
    la requête changeait à chaque réponse, le cache du moteur ne servait plus). Jamais moins du quart de la fenêtre : en dessous, chaque réponse
    demanderait un retrait."""
    outils = mode_tools(r) if outils is None else outils
    prise = (
        len(json.dumps(outils, ensure_ascii=False)) + len(system_instructions(r) + _fichiers.instruction_folder(conv))
    ) // 3
    return max(int(r["num_ctx"] * REQUEST_SHARE) - prise, r["num_ctx"] // 4)


SHEET_START_SHARE = (
    0.5  # la fiche de suivi démarre quand l'historique atteint cette part du seuil du retrait (ADR 0019)
)
# The threshold of summaries.prune, kept here because active_sheet reads it too (and summaries imports this module).
PRUNE_THRESHOLD = 0.45  # part de la fenêtre que les messages peuvent prendre avant le retrait (ou ce que la requête leur laisse une fois la fiche comptée, si c'est moins)


def active_sheet(conv, r, place=None):
    """Vrai quand la fiche de suivi tient le fil de cette conversation (ADR 0019) : une mission, une fiche déjà remplie (par le scribe, le modèle ou la
    personne), un début déjà retiré ou résumé, ou un historique à mi-chemin du seuil du retrait. En deçà, la conversation est courte : le modèle a tout
    sous les yeux, la fiche ne ferait que répéter les dernières demandes, son outil prendrait 240 jetons, et le scribe coûterait un appel au modèle
    tous les trois échanges pour rien. À mi-chemin, le scribe a le temps de lire le début avant que le retrait ait besoin de lui.
    place : place_de_l_historique, si elle est déjà calculée."""
    if r.get("_mission") or conv.get("depart") or conv.get("resume"):
        return True
    try:
        if conv.get("id") and any(_suivi.read(conv["id"]).values()):
            return True
    except ValueError:
        pass
    msgs = conv.get("messages") or []
    if not msgs:
        return False
    place = history_room(conv, r) if place is None else place
    return estimate(msgs) >= int(min(int(r["num_ctx"] * PRUNE_THRESHOLD), place) * SHEET_START_SHARE)


def estimate(messages):
    return (
        sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
        + 2400 * sum(len(m.get("images") or ()) for m in messages)
    ) // 3  # une image coûte environ 800 jetons


def compute_speed(e):
    """Vitesses tirées des chiffres que donne Ollama à la fin d'une réponse : jetons/s écrits, jetons/s lus, temps de chargement du modèle.
    None si la réponse est trop courte pour que la mesure ait un sens."""
    ecrits, lus = int(e.get("eval_count") or 0), int(e.get("prompt_eval_count") or 0)
    d_ecrit, d_lu = (e.get("eval_duration") or 0) / 1e9, (e.get("prompt_eval_duration") or 0) / 1e9
    if ecrits < 5 or d_ecrit <= 0:
        return None
    return {
        "ecriture": round(ecrits / d_ecrit, 1),
        "lecture": round(lus / d_lu) if d_lu > 0 and lus >= 50 else None,
        "chargement": round((e.get("load_duration") or 0) / 1e9, 1),
        "total": round((e.get("total_duration") or 0) / 1e9, 1),
        "jetons": ecrits,
    }


def context_gauge(conv, r=None):
    """Place prise dans la fenêtre de contexte : le chiffre réel d'Ollama s'il existe (dernière réponse), sinon une estimation."""
    r = r or _m.settings()
    if conv.get("jetons"):
        return {"utilise": int(conv["jetons"]["utilise"]), "total": r["num_ctx"], "reel": True}
    msgs = [
        {"role": "system", "content": system_instructions(r) + _fichiers.instruction_folder(conv) + _m.text_tasks(conv)}
    ]
    if conv.get("resume"):
        msgs.append({"role": "user", "content": conv["resume"]})
    msgs += conv.get("messages", [])
    if conv.get("id"):
        try:
            msgs.append(
                {"role": "user", "content": _suivi.text_for_model(conv["id"], r["num_ctx"])}
            )  # la place de la fiche compte dans la jauge
        except ValueError:
            pass
    outils = mode_tools(dict(r, fiche_active=agent.active_sheet(conv, r)))
    return {
        "utilise": estimate(msgs) + len(json.dumps(outils, ensure_ascii=False)) // 3,
        "total": r["num_ctx"],
        "reel": False,
    }  # les outils réellement envoyés, pas toute la liste


CUTS_TOLD = (
    set()
)  # (conversation, fichier, taille) : l'avertissement « fichier de mémoire trop long » n'est donné qu'une fois


TOLD = {
    "reduction": {},
    "rappel": {},
}  # id de conversation -> ce qui a déjà été annoncé (une information répétée à chaque réponse n'informe plus : elle prend de la place pour rien)
NO_NEW_NOTICE = 6  # une réduction du contexte n'est redite que si elle a grossi d'au moins ça (résultats raccourcis + messages retirés)


def announce_reduction(rapport, emit, ctx, num_ctx):
    """Dit à l'utilisateur, avec des chiffres, ce qui a été raccourci ou retiré pour tenir dans la fenêtre de contexte (au lieu de le faire sans rien dire). Une seule fois par conversation tant que
    la situation ne change pas : un nouvel avis seulement si la réduction a nettement grossi (le contexte est plein en continu dans une longue conversation, le dire à chaque réponse est du bruit)."""
    total = sum(rapport.values()) if rapport else 0
    ident = (ctx.get("conv") or {}).get("id") or ctx.get("conversation") or "?"
    deja = TOLD["reduction"].get(ident, 0)
    if not total or total <= ctx.get("reduction_dite", 0) or (deja and total < deja + NO_NEW_NOTICE):
        return
    ctx["reduction_dite"] = total
    TOLD["reduction"][ident] = total
    parties = []
    if rapport["raccourcis"] or rapport["tronques"]:
        parties.append(
            _t("{} ancien(s) résultat(s) d'outil raccourci(s)").format(rapport["raccourcis"] + rapport["tronques"])
        )
    if rapport["retires"]:
        parties.append(_t("{} échange(s) d'outils retiré(s)").format(rapport["retires"]))
    if rapport["tours"]:
        parties.append(_t("{} ancien(s) message(s) retiré(s)").format(rapport["tours"]))
    emit(
        {
            "type": "info",
            "texte": _t(
                "↧ Pour tenir dans la fenêtre de contexte ({} jetons) : {}. Ce qui a été raccourci peut se relire (outil « lire »). Une fenêtre plus grande (Réglages > Conversation) évite cela."
            ).format(num_ctx, ", ".join(parties)),
        }
    )


def adjust_context(msgs, num_ctx, facteur=1.0, outils=None, rapport=None):
    """Garde la requête de l'utilisateur et le plus récent ; rétrécit les anciens résultats d'outils, puis retire les anciens échanges d'outils,
    pour que le total tienne dans num_ctx (avec de la place pour la réponse). outils : les outils réellement envoyés (leur place est déduite).
    rapport (un dictionnaire) : reçoit ce qui a été raccourci ou retiré (« raccourcis », « retires », « tronques », « tours »), pour le dire à l'utilisateur."""
    rapport = rapport if rapport is not None else {}
    rapport.update(raccourcis=0, retires=0, tronques=0, tours=0)
    poids_outils = len(json.dumps(_m.TOOLS if outils is None else outils, ensure_ascii=False)) // 3
    budget = int(num_ctx * REQUEST_SHARE * facteur) - poids_outils
    # Le plancher de place_de_l_historique (un quart de la fenêtre au-delà du message système) vaut aussi ici : sans lui, sur une petite fenêtre, le
    # système et les outils prenaient toute la part de la requête et même le dernier échange était retiré (ADR 0018, suite d'évaluation). La réponse
    # garde toujours au moins 1 - PART_MAX de la fenêtre ; une nouvelle tentative (facteur < 1) réduit l'un et l'autre.
    systeme = estimate(msgs[:1]) if msgs and msgs[0].get("role") == "system" else 0
    budget = max(budget, min(systeme + int(num_ctx // 4 * facteur), int(num_ctx * MAX_SHARE * facteur) - poids_outils))
    msgs = [dict(m) for m in msgs]
    # la question de l'utilisateur, pas un message ajouté par Lutin à cette étape : à la dernière étape forcée, « Tu as assez d'informations… » était pris
    # pour elle, et sur une petite fenêtre la vraie question partait avant les résultats d'outils (revue de l'étape 7)
    dernier_user = max((i for i, m in enumerate(msgs) if m["role"] == "user" and not m.get(ADDED)), default=-1)
    # les messages épinglés ne sont jamais retirés, dans la limite d'un quart du budget (les plus récents d'abord : au-delà, les plus anciens redeviennent retirables)
    protege, total = set(), 0
    for i in reversed(range(len(msgs))):
        if msgs[i].get("epingle"):
            total += len(json.dumps(msgs[i], ensure_ascii=False)) // 3
            if total <= budget // 4:
                protege.add(id(msgs[i]))

    # la demande de départ (le premier message de l'utilisateur encore là, avant la question actuelle) n'est jamais retirée : sans elle, une longue
    # conversation perd son objectif et le modèle le redemande. Trop longue, elle est raccourcie (un sixième du budget au plus).
    depart = next(
        (
            i
            for i in range(1, max(dernier_user, 0))
            if msgs[i]["role"] == "user"
            and not str(msgs[i].get("content", "")).startswith(("[Résumé", "[Fiche de suivi", "[Extraits"))
        ),
        None,
    )
    if any(str(m.get("content", "")).startswith("[Résumé") for m in msgs[1:]):
        depart = None  # le résumé porte la demande de départ (bloc_du_debut) : le plus ancien message restant n'est qu'un vieux message, il ne vaut pas le dernier échange
    if depart is not None:
        plafond = max(300, (budget // 6) * 3)
        if len(str(msgs[depart].get("content", ""))) > plafond:
            msgs[depart]["content"] = str(msgs[depart]["content"])[:plafond] + "\n[... demande de départ raccourcie]"
        protege.add(id(msgs[depart]))

    def taille():
        return estimate(msgs)

    # 1) résultats d'outils anciens raccourcis (on garde les deux plus récents entiers)
    outils = [i for i, m in enumerate(msgs) if m["role"] == "tool"]
    for i in outils[:-2]:
        if taille() <= budget:
            break
        if len(msgs[i].get("content", "")) > 500:
            msgs[i]["content"] = (
                msgs[i]["content"][:400]
                + "\n[... résultat ancien raccourci pour économiser le contexte ; relis le fichier si besoin]"
            )
            rapport["raccourcis"] += 1
    # 2) puis les échanges d'outils les plus anciens sont retirés (jamais la question de l'utilisateur ni ce qui la précède immédiatement)
    i = 1
    while taille() > budget and i < len(msgs) - 2:
        if (
            i != dernier_user
            and msgs[i]["role"] in ("assistant", "tool")
            and i > 0
            and (dernier_user < 0 or i > dernier_user)
        ):
            del msgs[i]
            rapport["retires"] += 1
            continue
        i += 1
    # 3) en dernier recours, les derniers résultats sont tronqués
    for i in reversed(range(len(msgs))):
        if taille() <= budget:
            break
        if msgs[i]["role"] == "tool" and len(msgs[i].get("content", "")) > 1500:
            msgs[i]["content"] = msgs[i]["content"][:1500] + "\n[... tronqué]"
            rapport["tronques"] += 1
    # 4) les anciens tours de conversation (avant la question actuelle) sont retirés s'il le faut, en gardant le système, le résumé et la question
    while taille() > budget and dernier_user > 2:
        for i in range(1, dernier_user):
            if (
                msgs[i]["role"] in ("user", "assistant", "tool")
                and id(msgs[i]) not in protege
                and not msgs[i].get(_disposition.KEPT)
                and not msgs[i]
                .get("content", "")
                .startswith(("[Résumé", "[Fiche de suivi", "[Extraits", "Compris, je m'appuie"))
            ):
                del msgs[i]
                rapport["tours"] += 1
                dernier_user -= 1
                break
        else:
            break
    for m in msgs:
        m.pop("epingle", None)  # le marquage est à nous : Ollama ne le reçoit pas
        m.pop("ts", None)  # l'horodatage aussi : il sert à la page, pas au modèle
        m.pop("reflexion", None)  # et la réflexion enregistrée pour l'affichage
        m.pop("medias", None)
        m.pop("medias_fichiers", None)
        m.pop("fichiers_joints", None)
        m.pop(ADDED, None)
        _disposition.merge_tail(
            m
        )  # ce qui s'écrit à la fin d'un message (la liste de tâches) s'écrit ici, la place une fois faite : un résultat coupé ne l'emporte pas
    return msgs


def overflows(conv, r, place=None):
    """Vrai quand l'historique ne tient plus dans la place que la requête lui laisse : des échanges anciens vont être retirés de ce qui part au
    modèle. Le rappel du fil s'allume alors, sans attendre un résumé ou une fiche (avant, les plus anciens messages disparaissaient sans retour)."""
    place = history_room(conv, r) if place is None else place
    return estimate(conv.get("messages") or []) > place


def start_block(conv):
    """Ce qui tient lieu du début retiré de la conversation, en tête de l'historique (ADR 0018, décision 2) : le résumé avec la demande de départ mot
    pour mot, ou, en mode fiche, la demande de départ seule (la fiche ne la garde pas forcément : le scribe ne note un objectif que s'il est dit). Le
    même dans la requête et dans ce que le rappel croit envoyé. [] tant que rien n'a été retiré : la demande de départ est alors encore dans l'historique."""
    depart = conv.get("depart") or ""
    if conv.get("resume"):
        texte = (
            "[Résumé de la conversation jusqu'ici]\n"
            + (("Demande de départ : " + depart + "\n\n") if depart else "")
            + conv["resume"]
        )
    elif depart:
        texte = "[Demande de départ]\n" + depart
    else:
        return []
    return [{"role": "user", "content": texte}, {"role": "assistant", "content": "Compris, je continue."}]


REMINDERS_MARGIN = 120  # jetons : les en-têtes des blocs du tour et l'accusé de réception qui les suit


def reminders_room(conv, r, outils, fiche=""):
    """Les caractères que les passages rappelés (fil et documents) peuvent prendre sans pousser la requête au-delà de PART_MAX : ce qui reste une fois
    comptés le système, les outils, le bloc du début, la fiche et la question.
    Avant, leur part était fixe (un dixième de la fenêtre) : sur 4 096 jetons en mode fiche, la requête montait à 95 % de la fenêtre, la réponse
    n'avait presque plus de place et un moteur pouvait refuser la requête (ADR 0018, décision 10)."""
    recents = estimate(
        (conv.get("messages") or [])[-1:]
    )  # la question ; le dernier échange, lui, cède sa place si besoin (le rappel le remet : ADR 0018, décision 7)
    pris = (
        len(json.dumps(outils, ensure_ascii=False))
        + len(system_instructions(r) + _fichiers.instruction_folder(conv))
        + len(fiche)
    ) // 3
    reste = int(r["num_ctx"] * MAX_SHARE) - pris - estimate(start_block(conv)) - recents - REMINDERS_MARGIN
    return max(0, reste) * _disposition.CHARS_PER_TOKEN


def what_the_model_sees(conv, r, outils, fiche="", masquer=False):
    """Les messages de la conversation que la requête enverra vraiment, une fois ajustée à la fenêtre (ADR 0018) : le rappel du fil ne remet pas ce
    que le modèle a sous les yeux, et cherche d'abord dans ce que l'ajustement retire. La requête est reconstruite comme dans _messages_de_l_etape
    (système, résumé, fiche), avec la place des extraits réservée ; le système n'est pas rendu."""
    msgs = [{"role": "system", "content": system_instructions(r) + _fichiers.instruction_folder(conv)}] + start_block(
        conv
    )
    reserve = "·" * _disposition.thread_budget(r["num_ctx"])  # les extraits eux-mêmes prendront cette place
    historique = list(conv.get("messages") or [])
    if masquer:
        historique = _disposition.mask_old_results(historique, removed_result_line)
    msgs += _disposition.before_last_question(historique, _disposition.turn_block(fiche, reserve, ""))
    return adjust_context(msgs, r["num_ctx"], 1.0, outils)[1:]
