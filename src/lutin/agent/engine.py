"""Which engine answers: the registration of the engines, the engine chosen in the settings (and the one of this machine),
its state, the side, vision and fallback models, the video memory warnings, and the routing of a request to another model."""

from .. import observatory as _observatoire
from .. import model_router as _routeur
from .. import llamacpp_engine as _llamacpp
from .. import engines as _moteurs
from .. import offline as _hl
from ..i18n import t as _t
import os
import re
import time
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .ollama import OllamaEngine


def side_model(r):
    """Le modèle des petites tâches qui ne demandent pas de réfléchir (mise à jour de la fiche, résumés, titres) : celui choisi dans Réglages s'il est installé, sinon le modèle de la conversation.
    Un petit modèle y est plus rapide, mais deux modèles chargés demandent de la mémoire (et Ollama en recharge un à chaque changement si OLLAMA_MAX_LOADED_MODELS vaut 1) : c'est un choix, jamais un défaut."""
    choisi = str(r.get("modele_annexe") or "").strip()
    if choisi and choisi != r["modele"]:
        try:
            if choisi in agent.engine_state()["installes"]:
                return choisi
        except (KeyError, OSError, ValueError):
            pass
    return r["modele"]


CARD_WARNED = {}  # modèle -> instant du dernier avertissement « il ne tient pas sur la carte graphique »
CARD_WARNING_DELAY = 1800  # secondes : une fois par modèle et par demi-heure, pas à chaque réponse


def has_graphics_card():
    """Faux sur une machine sans carte graphique utilisable : tout tourne sur le processeur, c'est connu, inutile de le répéter à chaque réponse. Vrai si on ne sait pas encore."""
    from .. import model_fit

    profil = model_fit.ready_profile()
    return profil is None or not profil.sans_gpu()


def _estimate_before_load(r, emit):
    """Avant de charger le modèle : s'il ne tient pas (ou à peine), le dire et proposer quoi faire, une fois par modèle et par demi-heure. Ne bloque rien (le garde-fou des ressources s'en charge)."""
    try:
        from .. import model_fit, memory_estimate

        m = next((x for x in _m._CATALOGUE["modeles"] if x["id"] == r["modele"]), None)
        profil = model_fit.ready_profile()
        if m is None or profil is None or agent.current_engine(r).en_memoire(r["modele"]):
            return
        e = memory_estimate.estimate(m, int(r["num_ctx"]), profil)
        if e["niveau"] in ("trop_gros", "sature") and _warn_once("estimation:" + r["modele"]):
            emit(
                {"type": "info", "texte": "⚠ " + e["texte"] + (" " + " ".join(e["conseils"]) if e["conseils"] else "")}
            )
    except Exception:  # noqa: BLE001  (une estimation ratée ne doit jamais empêcher de répondre)
        pass


def short_of_video_memory(detail):
    """Le moteur dit-il que le modèle ne tient pas dans la carte graphique ? Pas quand la suite du message donne une autre cause (un fichier tronqué, un journal
    mal encodé) : on dirait alors à tort de prendre un modèle plus léger."""
    return bool(RE_VIDEO_MEMORY.search(detail)) and not RE_OTHER_LOAD_CAUSE.search(detail)


def _warn_once(modele, maintenant=time.time):
    t = maintenant()
    if t - CARD_WARNED.get(modele, 0) < CARD_WARNING_DELAY:
        return False
    CARD_WARNED[modele] = t
    return True


def vision_model(courant):
    """Un modèle déjà installé qui comprend les images (rôle « vision » du catalogue d'abord), ou None."""
    installes = agent.engine_state()["installes"]
    candidats = [m["id"] for m in _m.MODELS if m["id"] in installes and "vision" in (m.get("capacites") or [])]
    candidats.sort(key=lambda i: next((0 for m in _m.MODELS if m["id"] == i and m["role"] == "vision"), 1))
    return next((i for i in candidats if i != courant), None)


def fallback_model(courant, genre):
    """Un autre modèle déjà installé, pour dépanner quand le modèle courant échoue : un modèle rapide pour les appels d'outils ratés, un plus léger pour les plantages."""
    installes = agent.engine_state()["installes"]
    ordre = ("rapide", "leger") if genre == "outil" else ("leger", "rapide")
    for role in ordre:
        for m in _m.MODELS:
            if m["role"] == role and m["id"] != courant and m["id"] in installes:
                return m["id"]
    return None


_moteurs.save(OllamaEngine())
_moteurs.CONTEXT.update(
    donnees=lambda: _m.DATA,
    en_docker=lambda: bool(os.environ.get("LUTIN_DOCKER")),
    hors_ligne=lambda: _hl.is_active(),
    profil=lambda: __import__("lutin.model_fit", fromlist=["x"]).ready_profile(),
    profil_attendu=lambda: __import__("lutin.model_fit", fromlist=["x"]).awaited_profile(),
    dossier_ollama=lambda: (
        None if os.environ.get("LUTIN_DOCKER") else __import__("lutin.locations", fromlist=["x"]).models_folder()
    ),
)
_moteurs.save(_llamacpp.LlamaCppEngine())
for _gere in (
    _llamacpp.ExLlamaV3Engine,
    _llamacpp.LMStudioEngine,
    _llamacpp.ColibriEngine,
):  # one engine per program (ADR 0020), in the order of the cards
    _moteurs.save(_gere())
_moteurs.save(_llamacpp.ExternalEngine())


def capabilities(modele):
    """Ce que le modèle sait faire d'après le moteur choisi."""
    return agent.current_engine().capacites(modele)


def model_ps(nom):
    """Le modèle est-il chargé (et sa taille), d'après le moteur choisi ?"""
    return agent.current_engine().en_memoire(nom)


def engine_state():
    """{actif, installes, tailles} du moteur choisi : ses modèles, et s'il est prêt."""
    return agent.current_engine().modeles()


def local_engine(r=None):
    """Le moteur de CETTE machine (celui des réglages), jamais une machine prêtée : c'est lui qu'on mesure, qu'on décharge, dont on lit la mémoire."""
    r = r if r is not None else _m.settings()
    return _moteurs.by_id(r.get("moteur") or _moteurs.OLLAMA)


def bench_client(r=None):
    """Ce que le banc d'essai interroge : Ollama directement, ou le moteur choisi (llama.cpp, serveur compatible OpenAI) derrière l'adaptateur du banc."""
    from .. import bench

    local = agent.local_engine(r)
    return _m._Ollama(_m.OLLAMA) if local.id == _moteurs.OLLAMA else bench.EngineAdapter(local)


def current_engine(r=None):
    """Le moteur choisi dans les réglages (Ollama par défaut, et si le réglage est inconnu)."""
    r = r if r is not None else _m.settings()
    local = _moteurs.by_id(r.get("moteur") or _moteurs.OLLAMA)
    if r.get(
        "machine"
    ):  # une machine est choisie : ses demandes de conversation partent chez elle quand elle est opérationnelle, sinon ce moteur répond (en silence)
        from .. import machines

        return machines.route(local, r)
    return local


# Un modèle qui n'a pas pu se charger pour une raison qui n'est PAS la mémoire : « failed to load » est commun aux deux, la suite dit laquelle.
RE_OTHER_LOAD_CAUSE = re.compile(
    r"codec\s+can't\s+(?:en|de)code|unicode(?:en|de)codeerror|extends\s+past\s+end\s+of\s+file|no\s+such\s+file|headertoolarge|incomplete\s+metadata",
    re.I,
)
RE_VIDEO_MEMORY = re.compile(
    r"insufficient\s+vram|out\s+of\s+memory|cuda\s+out\s+of\s+memory|failed\s+to\s+load|not\s+enough\s+(?:gpu\s+)?memory|oom\b",
    re.I,
)


def engine_name(r):
    """Le nom que l'utilisateur reconnaît pour le moteur de cette réponse (Ollama, llama.cpp, ExLlamaV3, Colibri, LM Studio…) : une erreur d'ExLlamaV3 ne doit pas commencer par « Ollama »."""
    try:
        from .. import engine_metrics

        return engine_metrics.display_name(agent.current_engine(r))
    except Exception:  # noqa: BLE001  (un nom de plus : jamais une réponse perdue)
        return "Ollama"


def routing_context():
    """(modèles installés pour discuter, ceux qui sont trop gros pour la machine, modèles des machines appairées) : ce dont le routeur a besoin. Jamais d'attente réseau (les machines sont lues en cache)."""
    from .. import embeddings, machines

    installes = [n for n in agent.engine_state().get("installes", []) if not embeddings.is_search_model(n)]
    try:
        vram, ram = _m.video_memory(), _m.system_memory()
        budget = (vram["total"] / 1024**3) if vram else ((ram["total"] / 1024**3) * 0.6 if ram else 0)
    except Exception:  # noqa: BLE001  (une mesure qui échoue ne doit pas empêcher de répondre)
        budget = 0
    trop_gros = {n for n in installes if budget and (_routeur.size_gb(n, _m.MODELS) or 0) > budget * 0.95}
    try:
        distants = machines.remote_models()
    except Exception:  # noqa: BLE001
        distants = []
    return installes, trop_gros, distants


def apply_choice(r, choix, emit, conv_id, motif_court):
    """Prend le modèle choisi pour CETTE demande (jamais le réglage), le dit et le note dans l'observatoire."""
    r["modele"], r["machine"] = choix["modele"], choix.get("machine", "")
    chez = _t(" (sur la machine « {} »)").format(choix["machine_nom"]) if choix.get("machine") else ""
    emit(
        {
            "type": "info",
            "texte": "🧭 "
            + _t("Modèle choisi pour cette demande : {}{} — {}.").format(choix["modele"], chez, motif_court),
        }
    )
    _observatoire.record(
        "routage",
        conv_id,
        profil=choix.get("profil", "reprise"),
        modele=choix["modele"],
        machine=choix.get("machine", ""),
        raison=motif_court,
    )


def route_request(r, demande, images, emit, conv_id):
    """Choix automatique du modèle (réglage « routage »), une fois par demande, jamais pendant une mission. Ne lève jamais : au pire, le modèle choisi reste le même."""
    try:
        if not r.get("routage") or r.get("_mission") or r.get("essai_a_blanc"):
            return False
        installes, trop_gros, distants = agent.routing_context()
        choix = _routeur.choose(demande, installes, r["modele"], _m.MODELS, images, trop_gros, distants)
        if choix:
            apply_choice(r, choix, emit, conv_id, choix["raison"])
            return True
    except Exception as erreur:  # noqa: BLE001
        _m.log_event(f"Routeur de modèles : {erreur!r}")
    return False


def step_up(r, corps, emit, conv_id, motif):
    """Reprise : le modèle vient d'échouer (réponse vide, texte qui tourne en rond). Avec le routeur actif, UN essai avec un modèle plus gros. True si on a changé de modèle."""
    try:
        if not r.get("routage") or r.get("_mission") or r.get("_monte"):
            return False
        installes, trop_gros, distants = agent.routing_context()
        choix = _routeur.biggest(r["modele"], installes, _m.MODELS, trop_gros, distants, exiger_reflexion=False)
        if not choix:
            return False
        r["_monte"] = True
        apply_choice(r, dict(choix, profil="reprise"), emit, conv_id, motif)
        corps["model"] = r["modele"]
        return True
    except Exception as erreur:  # noqa: BLE001
        _m.log_event(f"Routeur de modèles (reprise) : {erreur!r}")
        return False
