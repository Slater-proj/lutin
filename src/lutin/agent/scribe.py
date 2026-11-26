"""The scribe: the side request that fills the progress sheet of a long conversation (ADR 0019), run during a turn or in the
background between turns."""

from .. import engine_capabilities as _aptitudes
from .. import progress_sheet as _suivi
from ..i18n import t as _t
import json
import threading
import urllib.request
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .engine import side_model


def long_memory(conv, r):
    """Comment cette conversation garde son fil : toujours « fichier », la fiche de suivi (ADR 0019, décision 1). Le résumé par le modèle et la
    question « fiche ou résumé ? » sont retirés ; les anciennes valeurs (« resume », « demander ») d'un réglage ou d'une conversation restent
    acceptées et valent la fiche. Une conversation qui a déjà un résumé le garde en tête de la requête (bloc_du_debut)."""
    return "fichier"


def answer_memory_choice(ident, choix, garder):
    """L'ancienne réponse de la page à la question « fiche ou résumé ? ». La question n'est plus posée (ADR 0019) : un choix connu reçoit « pas de
    question en attente » (False), un choix inconnu une erreur, comme avant."""
    if choix not in ("resume", "fichier"):
        raise ValueError(_t("Mémoire des longues conversations inconnue (resume ou fichier)."))
    return False


SCRIBE_MESSAGES = 6  # le scribe passe toutes les trois réponses environ (six messages)
SCRIBE_MAX_ADDITIONS = (
    4  # lignes ajoutées au plus par section et par passage : un modèle bavard ne peut pas inonder la fiche
)
# La forme de la réponse du scribe (ADR 0019, décision 4), envoyée comme « format » aux moteurs qui contraignent la sortie : chaque clé, une liste de
# phrases, pas plus que ce que _scribe_appliquer garde. Une réponse vide ou illisible ne change rien, comme avant.
SCHEMA_SCRIBE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["objectif", "plan", "etape", "decisions", "fait", "ouvert", "resolu"],
    "properties": {
        cle: {"type": "array", "items": {"type": "string"}, "maxItems": maximum}
        for cle, maximum in (
            ("objectif", 3),
            ("plan", 12),
            ("etape", 3),
            ("decisions", SCRIBE_MAX_ADDITIONS),
            ("fait", SCRIBE_MAX_ADDITIONS),
            ("ouvert", SCRIBE_MAX_ADDITIONS),
            ("resolu", SCRIBE_MAX_ADDITIONS),
        )
    },
}


SCRIBE_BATCH = 7000  # caractères d'échanges donnés au scribe en un appel
SCRIBE_MAX_BATCHES = 3  # appels au plus par passage (tour normal) ; un retrait demandé (/compact) en fait davantage : rien ne doit disparaître sans être passé dans la fiche
SCRIBE_MAX_BATCHES_FORCED = 8


def unread_messages(conv, fin=None):
    """Les messages (rang, message) que le scribe n'a pas encore lus, avant le rang « fin » : du texte seulement (ni outils, ni blocs système comme « [Résumé »)."""
    msgs = conv["messages"]
    deja = int(conv.get("scribe_a") or 0)
    if deja > len(msgs):
        deja = 0
    fin = len(msgs) if fin is None else min(fin, len(msgs))
    return [
        (i, m)
        for i, m in enumerate(msgs[:fin])
        if i >= deja
        and m.get("role") in ("user", "assistant")
        and (m.get("content") or "").strip()
        and not str(m["content"]).startswith("[")
    ]


def scribe(conv, r, emit=None, jusqua=None, forcer=False, travail=None):
    """Met la fiche à jour d'après les derniers échanges, par des appels courts et SÉPARÉS au modèle : la fiche ne dépend plus de la bonne volonté du modèle qui répond (il oublie souvent l'outil « suivi »).
    Les consignes sont contrôlées (clés connues, lignes courtes, pas de doublon, aucune décision retirée). Renvoie le nombre de lignes écrites ; 0 si rien à faire ou si l'appel a échoué.
    Les échanges sont lus par lots : rien n'est sauté quand il y en a beaucoup (le rang lu n'avance que de ce qui l'a vraiment été).
    jusqua : ne lit pas au-delà de ce rang ; forcer : même un seul message est lu (avant un retrait demandé, où tout ce qui sort doit être passé dans la fiche).
    travail : le scribe tourne hors du tour (lancer_scribe) ; chaque lot n'est gardé que s'il n'est pas annulé et que la conversation n'a pas changé
    entre-temps, et le rang lu est écrit dans la conversation enregistrée (_garder_lot)."""
    ident = conv.get("id")
    nouveaux = unread_messages(conv, jusqua)
    if len(nouveaux) < (1 if forcer else SCRIBE_MESSAGES):
        return 0
    if emit:
        emit({"type": "etat", "texte": _t("Mise à jour de la fiche de suivi…")})
    lots, courant, taille = [], [], 0
    for i, m in nouveaux:
        ligne = "[{}] {}".format("moi" if m["role"] == "user" else "assistant", " ".join(m["content"].split())[:900])
        if courant and taille + len(ligne) > SCRIBE_BATCH:
            lots.append(courant)
            courant, taille = [], 0
        courant.append((i, ligne))
        taille += len(ligne) + 1
    lots.append(courant)
    total, tous = 0, True
    for lot in lots[: SCRIBE_MAX_BATCHES_FORCED if forcer else SCRIBE_MAX_BATCHES]:
        ops = _scribe_call(r, ident, "\n".join(ligne for _, ligne in lot))
        if ops is None:
            tous = False
            break
        if travail is None:
            total += _scribe_apply(ident, ops)
            conv["scribe_a"] = lot[-1][0] + 1
        else:
            n = _keep_batch(conv, travail, ops, lot[-1][0] + 1)
            if n is None:
                return total  # annulé : ce qui n'est pas lu le sera au prochain passage
            total += n
    else:
        tous = len(lots) <= (SCRIBE_MAX_BATCHES_FORCED if forcer else SCRIBE_MAX_BATCHES)
    if tous:  # tout ce qui était à lire l'a été : les messages sans texte qui suivent (outils) n'ont rien à apporter
        rang = (
            len(conv["messages"])
            if jusqua is None
            else max(int(conv.get("scribe_a") or 0), min(jusqua, len(conv["messages"])))
        )
        if travail is None:
            conv["scribe_a"] = rang
        else:
            _keep_batch(conv, travail, None, rang)
    return total


SCRIBES = {}  # conversation -> {"annule": Event, "fil": Thread} : le scribe qui travaille hors du tour (ADR 0019, décision 3)
SCRIBE_LOCK = (
    threading.Lock()
)  # tenu pour garder un lot et pour annuler : une fois annuler_scribe revenu, ce scribe n'écrit plus rien


def _signature(conv, rang):
    return [(m.get("role"), m.get("content")) for m in (conv.get("messages") or [])[:rang]]


def _keep_batch(conv, travail, ops, rang):
    """Scribe hors du tour : sous VERROU_SCRIBE, garde ce qu'il a lu (les consignes `ops`, None pour avancer seulement) et écrit le rang lu dans la
    conversation ENREGISTRÉE, relue à ce moment, sans toucher au reste. Rien n'est gardé si une demande l'a annulé, si la conversation a disparu, ou si
    les messages lus ne sont plus les mêmes (un retrait, une modification) : renvoie alors None. Sinon le nombre de lignes écrites."""
    with SCRIBE_LOCK:
        if travail["annule"].is_set():
            return None
        try:
            enregistree = _m.conv_read(conv["id"])
        except ValueError:
            travail["annule"].set()
            return None
        if _signature(enregistree, rang) != _signature(conv, rang):
            travail["annule"].set()
            return None
        n = _scribe_apply(conv["id"], ops) if ops else 0
        enregistree["scribe_a"] = conv["scribe_a"] = rang
        _m.conv_write_as_is(enregistree)  # la liste des conversations ne bouge pas pour une fiche mise à jour
        return n


def cancel_scribe(ident):
    """Une nouvelle demande arrive (ou /compact, ou la conversation est supprimée) : le scribe de cette conversation n'écrira plus rien. Son appel au
    modèle finit dans son fil sans que personne l'attende, son résultat est jeté, et ce qu'il n'a pas lu le sera à son prochain passage."""
    with SCRIBE_LOCK:
        travail = SCRIBES.get(str(ident))
        if travail:
            travail["annule"].set()


def wait_scribe(ident, delai=30):
    """Attend la fin du scribe de cette conversation (les tests, qui lisent la fiche juste après une réponse). Vrai s'il ne tourne plus."""
    travail = SCRIBES.get(str(ident))
    if travail:
        travail["fil"].join(delai)
        return not travail["fil"].is_alive()
    return True


def start_scribe(ident, r):
    """Le scribe hors du tour (ADR 0019, décision 3) : la réponse est finie, la fiche se met à jour pendant que la personne la lit. Un seul par
    conversation : si le précédent (annulé) finit encore son appel, celui-ci attend le prochain passage. Renvoie le fil lancé, ou None."""
    ident = str(ident)
    with SCRIBE_LOCK:
        ancien = SCRIBES.get(ident)
        if ancien and ancien["fil"].is_alive():
            return None
        travail = {"annule": threading.Event()}
        travail["fil"] = threading.Thread(
            target=_background_scribe, args=(ident, dict(r), travail), name="scribe-" + ident, daemon=True
        )
        SCRIBES[ident] = travail
    travail["fil"].start()
    return travail["fil"]


def _background_scribe(ident, r, travail):
    try:
        if not travail["annule"].is_set():
            scribe(_m.conv_read(ident), r, travail=travail)
    except (OSError, ValueError) as erreur:
        _m.log_event(f"Scribe : fiche non mise à jour (conversation {ident}) : {erreur!r}")
    finally:
        with SCRIBE_LOCK:
            if SCRIBES.get(ident) is travail:
                SCRIBES.pop(ident, None)


def _scribe_call(r, ident, echange):
    """Un appel au modèle pour un lot d'échanges : ses consignes (un dictionnaire), ou None si l'appel a échoué (le lot sera relu au prochain passage)."""
    sections = _suivi.read(ident)
    consigne = (
        "Tu tiens la fiche de suivi d'une conversation. On te donne la fiche actuelle et les derniers échanges. Réponds en JSON avec ces clés (listes de phrases courtes, 150 caractères au plus) : "
        "objectif (seulement si le but a changé ou vient d'être dit), plan (seulement si un plan vient d'être décidé ou modifié), etape (l'étape en cours maintenant), decisions (NOUVELLES décisions prises), "
        "fait (ce qui vient d'être terminé), ouvert (NOUVELLES questions restées sans réponse), resolu (questions de la fiche qui ont maintenant une réponse, recopiées telles quelles). "
        "N'invente rien : ne note que ce qui est dit dans les échanges. Liste vide si rien à ajouter."
    )
    try:
        moteur = agent.current_engine(r)
        schema = (
            _aptitudes.of(moteur).grammar == _aptitudes.YES
        )  # Ollama et llama.cpp contraignent la sortie par un schéma (ADR 0019, décision 4)
        corps_scribe = {
            "model": side_model(r),
            "stream": False,
            "think": False,
            "format": SCHEMA_SCRIBE if schema else "json",
            "options": _m.model_options(r, 0.1),
            "messages": [
                {"role": "system", "content": consigne},
                {
                    "role": "user",
                    "content": "FICHE ACTUELLE :\n"
                    + _suivi.serialize(ident, sections)
                    + "\n\nDERNIERS ÉCHANGES :\n"
                    + echange,
                },
            ],
        }
        with _m.background_task(
            "fiche:" + str(ident), _t("Mise à jour de la fiche de suivi")
        ):  # montré dans la barre d'état de la page
            try:
                rep = moteur.chat(corps_scribe, 300)
            except urllib.error.HTTPError:
                if not schema:
                    raise
                rep = moteur.chat(
                    dict(corps_scribe, format="json"), 300
                )  # un moteur qui refuse le schéma (Ollama ancien, serveur compatible) : du JSON libre, comme avant
        ops = json.loads((rep.get("message", {}).get("content") or "{}").strip() or "{}")
    except (urllib.error.URLError, OSError, ValueError) as erreur:
        _m.log_event(f"Scribe : fiche non mise à jour (conversation {ident}) : {erreur!r}")
        return None
    return ops if isinstance(ops, dict) else {}


def _scribe_apply(ident, ops):
    """Les consignes du scribe appliquées à la fiche, contrôlées ; renvoie le nombre de lignes écrites."""
    sections = _suivi.read(ident)

    def lignes(cle):
        v = ops.get(cle)
        v = v if isinstance(v, list) else ([v] if v else [])
        return [x for x in (_suivi.clean_line(str(i)) for i in v if i) if x]

    n = 0
    try:
        for cle in ("objectif", "plan", "etape"):  # remplacés seulement si le modèle a quelque chose à dire
            nouveau = lignes(cle)[: REPLACED_LINES.get(cle, 3)]
            if nouveau and nouveau != sections[cle]:
                _suivi.modify(ident, cle, "\n".join(nouveau), "remplacer")
                n += len(nouveau)
        for cle in ("decisions", "fait", "ouvert"):  # ajoutés sans doublon
            existantes = {x.lower() for x in sections[cle]}
            neuves = [x for x in lignes(cle) if x.lower() not in existantes][:SCRIBE_MAX_ADDITIONS]
            if neuves:
                _suivi.modify(ident, cle, "\n".join(neuves), "ajouter")
                n += len(neuves)
        for question in lignes("resolu")[
            :SCRIBE_MAX_ADDITIONS
        ]:  # une question ouverte n'est retirée que si le modèle la recopie vraiment (jamais une décision)
            if len(question) >= 12 and any(question.lower() in x.lower() for x in sections["ouvert"]):
                _suivi.modify(ident, "ouvert", question, "retirer")
    except (ValueError, _m.ToolError) as erreur:
        _m.log_event(f"Scribe : consigne refusée (conversation {ident}) : {erreur!r}")
    return n


REPLACED_LINES = {"objectif": 3, "plan": 12, "etape": 3}
