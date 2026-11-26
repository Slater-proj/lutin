"""Conversation summaries and short side requests: the removal of old messages once the sheet holds them (prune, /compact),
the handover document, the proposed title and the rephrased web search."""

from .. import archive as _archive
from .. import progress_sheet as _suivi
from ..i18n import t as _t
import re
import urllib.request
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .engine import side_model
from .context import PRUNE_THRESHOLD, context_gauge, estimate, history_room
from .scribe import cancel_scribe, scribe, unread_messages


def rephrase_search(texte, r):
    """La demande de l'utilisateur transformée en requête de recherche web (3 à 8 mots-clés, fautes corrigées) par un appel court au modèle des petites tâches. '' si le modèle ne répond pas : l'appelant nettoie alors la demande lui-même."""
    try:
        rep = agent.current_engine(r).chat(
            {
                "model": side_model(r),
                "stream": False,
                "think": False,
                "options": _m.model_options(r, 0.1),
                "messages": [
                    {
                        "role": "system",
                        "content": "Tu transformes une demande en requête pour un moteur de recherche web. Réponds par la requête seulement : 3 à 8 mots-clés, sans phrase, sans ponctuation, sans date, fautes corrigées, dans la langue de la demande. Garde le sujet précis demandé.",
                    },
                    {"role": "user", "content": str(texte)[:300]},
                ],
            },
            30,
        )
        return (rep.get("message", {}).get("content") or "").strip()
    except (urllib.error.URLError, OSError, ValueError):
        return ""


def handover_document(conv, r):
    """Un document de reprise en Markdown (objectif, ce qui est fait, état, suite, contraintes, fichiers, notes), écrit par le modèle, pour continuer la
    conversation avec un autre modèle d'IA. Par le moteur en cours (l'ancienne page ne passait que par Ollama). ValueError si le modèle ne répond rien."""
    morceaux = []
    if conv.get("depart"):
        morceaux.append(_t("[DEMANDE DE DÉPART]\n") + conv["depart"])
    if conv.get("resume"):
        morceaux.append(_t("[RÉSUMÉ ANTÉRIEUR]\n") + conv["resume"])
    for m in conv.get("messages", []):
        contenu = (m.get("content") or "").strip()
        if not contenu:
            continue
        if m.get("role") == "tool":
            morceaux.append("[OUTIL " + (m.get("tool_name") or "?") + "]\n" + contenu[:800])
        else:
            morceaux.append(("[UTILISATEUR] " if m.get("role") == "user" else "[ASSISTANT] ") + contenu[:2000])
    texte = "\n\n".join(morceaux)
    if len(texte) > 40000:
        texte = texte[:40000] + "\n[…tronqué…]"
    consigne = (
        _t(
            "Tu vas produire un document de reprise pour un AUTRE modèle d'IA qui doit continuer le travail.\n"
            "Le document doit contenir, dans cet ordre, en markdown :\n"
            "1. ## Objectif — ce que l'utilisateur voulait faire (1-3 phrases)\n"
            "2. ## Ce qui a été fait — liste des tâches terminées, fichiers modifiés, décisions prises\n"
            "3. ## État actuel — où en est-on, ce qui marche, ce qui est en attente\n"
            "4. ## À faire ensuite — les prochaines étapes concrètes, dans l'ordre\n"
            "5. ## Contraintes et règles — préférences utilisateur, règles du projet, limites connues\n"
            "6. ## Fichiers clés — chemins des fichiers importants et leur rôle\n"
            "7. ## Notes techniques — détails utiles (versions, réglages, bugs connus)\n"
            "Sois précis, concis, sans répétition. Pas de blabla. Le document doit être directement collable comme contexte system/user message.\n"
            "Réponds UNIQUEMENT avec le document markdown, sans préambule.\n\n"
            "CONVERSATION :\n"
        )
        + texte
    )
    rep = agent.current_engine(r).chat(
        {
            "model": r["modele"],
            "stream": False,
            "messages": [{"role": "user", "content": consigne}],
            "options": _m.model_options(r, 0.3),
        },
        300,
    )
    sortie = (rep.get("message", {}).get("content") or "").strip()
    if not sortie:
        raise ValueError(_t("Le modèle n'a pas répondu."))
    return sortie


def proposed_title(conv, r):
    """Un titre court (3 à 6 mots) écrit par le modèle des petites tâches, par le moteur en cours (l'ancienne page, `server._titre_ia`, ne passait que par
    Ollama). '' pour une conversation de mission, qui garde le nom de sa mission. ValueError si le modèle ne répond rien."""
    if str(conv.get("titre", "")).startswith("🎯"):
        return ""
    morceaux = []
    for m in conv.get("messages", [])[:20]:
        contenu = (m.get("content") or "").strip()
        if contenu and m.get("role") in ("user", "assistant"):
            morceaux.append(("[U] " if m.get("role") == "user" else "[A] ") + contenu[:500])
    consigne = (
        _t(
            "Donne un TITRE de 3 à 6 mots (en français) qui résume l'objet principal de cette conversation. "
            "Pas de ponctuation finale, pas de guillemets, pas de préambule. Réponds UNIQUEMENT avec le titre.\n\n"
            "CONVERSATION :\n"
        )
        + "\n".join(morceaux)[:6000]
    )
    rep = agent.current_engine(r).chat(
        {
            "model": side_model(r),
            "stream": False,
            "think": False,
            "messages": [{"role": "user", "content": consigne}],
            "options": _m.model_options(r, 0.4),
        },
        120,
    )
    sortie = re.sub(
        r"(?s)<think>.*?</think>", "", rep.get("message", {}).get("content") or ""
    )  # un modèle qui réfléchit à voix haute malgré think=false
    titre = " ".join(sortie.strip().strip('"«»').strip().split())[:60]
    if not titre:
        raise ValueError(_t("Le modèle n'a pas répondu."))
    return titre


MAX_START = 800  # caractères de la demande de départ gardés mot pour mot en tête de la requête (bloc_du_debut)


def keep_start(conv, ancien):
    """Garde la demande de départ de la personne, mot pour mot, quand le début de la conversation sort de l'historique (résumé ou fiche)."""
    if not conv.get("depart"):
        premiere = next((m for m in ancien if m.get("role") == "user" and (m.get("content") or "").strip()), None)
        if premiere:
            conv["depart"] = premiere["content"].strip()[:MAX_START]


def _shift_scribe(conv, coupe, gardes):
    """Le scribe retient un RANG dans la liste des messages : quand le début est retiré, ce rang doit suivre, sinon il saute des messages ou croit en avoir lu qu'il n'a pas lus."""
    if conv.get("scribe_a"):
        conv["scribe_a"] = max(0, int(conv["scribe_a"]) - coupe) + gardes


FULL_THRESHOLD = 0.6  # au-delà (ou bien au-delà de ce que la requête laisse aux messages : MARGE_PLEIN), le retrait n'attend plus le scribe : mieux vaut une fiche en retard (le début reste retrouvable avec « rappeler ») qu'une conversation qui n'a plus de place pour répondre
REAL_FULL_THRESHOLD = 0.8  # idem d'après le chiffre réel d'Ollama
KEPT_SHARE = (
    0.25  # /compact en mode fiche : les messages récents gardés tels quels tiennent dans ce quart de la fenêtre
)
SHARE_AFTER_REMOVAL = (
    0.4  # après un retrait, les messages gardés tiennent dans cette part du seuil (ADR 0019, décision 2)
)


FULL_MARGIN = (
    0.1  # au-delà de ce que la requête leur laisse, de cette part de la fenêtre : le retrait n'attend plus le scribe
)


def _sheet_size(conv, r):
    """La place de la fiche de suivi dans la requête, en jetons (0 sans fiche)."""
    try:
        return len(_suivi.text_for_model(conv["id"], r["num_ctx"])) // 3 if conv.get("id") else 0
    except ValueError:
        return 0


def prune(conv, r, emit, forcer=False, place=None):
    """Mode « fiche de suivi » : la fiche garde le fil, donc le début de la conversation est retiré EN BLOC (la moitié, ou tout sauf le dernier échange si forcer), sans appeler le modèle, et mis à l'archive (« rappeler »).
    Sans ce retrait, la conversation grossissait sans fin et ajuster_contexte rognait le début à CHAQUE réponse : le début de la requête changeait à chaque fois, Ollama ne pouvait plus réutiliser son cache
    (tout relu à chaque réponse : des minutes sur processeur) et la jauge restait pleine. Là, le début ne change qu'à chaque retrait. Renvoie True si quelque chose a été retiré."""
    msgs = conv["messages"]
    if forcer:
        derniere = max((i for i, m in enumerate(msgs) if m["role"] == "user"), default=0)
        coupe = max(2, len(msgs) // 2)  # au moins la moitié sort…
        while coupe < derniere and msgs[coupe]["role"] != "user":
            coupe += 1
        while (
            coupe < derniere and estimate(msgs[coupe:]) > int(r["num_ctx"] * KEPT_SHARE)
        ):  # …et plus encore jusqu'à ce que le reste tienne dans le quart de la fenêtre : les VRAIS messages récents restent, la fiche garde le fil
            coupe += 1
            while coupe < derniere and msgs[coupe]["role"] != "user":
                coupe += 1
        coupe = min(coupe, derniere)
    else:
        reel = int(
            (conv.get("jetons") or {}).get("utilise") or 0
        )  # le chiffre d'Ollama après la dernière réponse : l'estimation (caractères / 3) peut se tromper
        if len(msgs) < 8:
            return False
        place = (history_room(conv, r) if place is None else place) - agent._sheet_size(conv, r)
        taille = estimate(msgs)
        plein = taille >= min(
            int(r["num_ctx"] * FULL_THRESHOLD), place + int(r["num_ctx"] * FULL_MARGIN)
        ) or reel >= int(r["num_ctx"] * REAL_FULL_THRESHOLD)
        if taille < min(int(r["num_ctx"] * PRUNE_THRESHOLD), place) and reel < int(r["num_ctx"] * REAL_FULL_THRESHOLD):
            return False
        coupe = max(2, len(msgs) // 2)
        while coupe < len(msgs) and msgs[coupe]["role"] != "user":  # on coupe avant un message de l'utilisateur
            coupe += 1
        # ADR 0019, décision 2 : le reste descend bien sous le seuil (PART_APRES_RETRAIT), pour que plusieurs échanges tiennent avant le retrait
        # suivant ; avant, la moitié sortait et l'historique revenait au seuil un ou deux échanges plus tard (9 retraits en 22 tours, chacun change
        # le début de la requête et le moteur relit tout). Le dernier échange reste toujours tel quel.
        moitie = coupe
        cible = int(min(int(r["num_ctx"] * PRUNE_THRESHOLD), place) * SHARE_AFTER_REMOVAL)
        users = [i for i, m in enumerate(msgs) if m["role"] == "user"]
        garde = (
            users[-2] if len(users) >= 2 else coupe
        )  # le dernier échange : la demande précédente, sa réponse et la question
        while coupe < garde and estimate(msgs[coupe:]) > cible:
            coupe += 1
            while coupe < garde and msgs[coupe]["role"] != "user":
                coupe += 1
        lu = int(conv.get("scribe_a") or 0)
        if (
            r.get("fiche_scribe", True) and lu < coupe
        ):  # jamais de message que le scribe n'a pas encore lu : il ne serait plus dans la fiche
            limite = lu
            while limite > 0 and limite < len(msgs) and msgs[limite]["role"] != "user":
                limite -= 1
            # fenêtre presque pleine : mieux vaut une fiche en retard (le début reste retrouvable avec « rappeler »), mais pas plus de la moitié de ce
            # qu'il n'a pas lu, comme avant la cible : sinon presque tout sortait sans être passé dans la fiche
            coupe = max(limite, min(coupe, moitie)) if plein else limite
    if coupe < 2 or coupe >= len(msgs):
        return False
    if forcer and r.get("fiche_scribe", True):
        scribe(
            conv, r, jusqua=coupe, forcer=True
        )  # la fiche se met à jour avant que le début disparaisse : tout ce qui sort doit y être passé
        if unread_messages(conv, coupe):
            raise ValueError(
                _t(
                    "La fiche de suivi n'a pas pu être mise à jour (le modèle ne répond pas ?) : rien n'est retiré, pour ne rien perdre. Réessaie dans un moment."
                )
            )
    ancien = msgs[:coupe]
    _archive.add(conv["id"], ancien)
    keep_start(conv, ancien)  # la fiche ne la garde pas forcément : elle passe en tête de la requête (bloc_du_debut)
    conv["messages"] = [m for m in ancien if m.get("epingle")] + msgs[coupe:]
    _shift_scribe(conv, coupe, len([m for m in ancien if m.get("epingle")]))
    conv.pop("jetons", None)  # le chiffre de contexte d'avant le retrait n'est plus vrai
    emit(
        {
            "type": "info",
            "texte": _t(
                "Conversation longue : les {} plus anciens messages sortent du contexte (la fiche de suivi garde le fil, et tu peux les retrouver avec « rappeler »)."
            ).format(len(ancien)),
        }
    )
    return True


def compact_conversation(ident):
    """Commande /compact : le début de la conversation sort maintenant du contexte, la fiche de suivi mise à jour d'abord (le modèle est sollicité
    par le scribe, comptez quelques secondes). « fiche » reste dans la réponse pour les anciennes pages : toujours vrai (ADR 0019)."""
    if ident in _m.ACTIVE_TURNS:
        raise ValueError("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la.")
    cancel_scribe(ident)  # le retrait relit ce qui sort lui-même, avec la conversation à jour
    conv = _m.conv_read(ident)
    avant = len(conv["messages"])
    info = []
    r = _m.settings()
    if not prune(conv, r, info.append, forcer=True):
        raise ValueError(_t("Rien à retirer : la conversation est encore courte."))
    _m.conv_write(conv)
    return {"ok": True, "avant": avant, "apres": len(conv["messages"]), "jauge": context_gauge(conv), "fiche": True}
