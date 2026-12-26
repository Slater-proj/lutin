"""The models of the engine: the registry of the models Lutin installed, their download (with progress) and their
removal."""

from .. import model_info
from .. import disk_room, engines
from .. import ollama_client
from .. import offline
from ..i18n import t as _t
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .ollama import CAPABILITIES, ollama_state
from .. import app_context as _context


PULLS = {}


RE_MODEL_NAME = re.compile(r"^[A-Za-z0-9_./:-]{1,100}$")


def read_model_registry():
    """donnees/modeles.json: the models the user added ("perso") and the catalogue ones they removed from the list
    ("masques")."""
    data = _m.read_json(_m.DATA / "modeles.json", {})
    data = data if isinstance(data, dict) else {}

    def clean(names):
        return [x for x in (names if isinstance(names, list) else []) if isinstance(x, str) and RE_MODEL_NAME.match(x)]

    return {"perso": clean(data.get("perso")), "masques": clean(data.get("masques"))}


def write_model_registry(registry):
    """Write the model registry (see read_model_registry) to donnees/modeles.json."""
    _m.write_atomic(_m.DATA / "modeles.json", json.dumps(registry, ensure_ascii=False, indent=1))


def known_models(installed, sizes=None):
    """The list shown in the Models tab.

    The catalogue (except what the user removed), the models they added, and those installed in Ollama without being
    listed here (installed by hand): all have the same buttons (use, delete...). A removed but installed model stays
    shown: the option to uninstall it is never lost.
    """
    sizes = sizes or {}
    registry = read_model_registry()
    catalog_ids = {m["id"] for m in _m.MODELS}
    advanced = bool(_m.settings().get("avance"))
    entries = [
        dict(m, origine="catalogue")
        for m in _m.MODELS
        if (m["id"] not in registry["masques"] and (advanced or not m["avance"])) or m["id"] in installed
    ]
    seen = set(catalog_ids)
    to_read = []
    # The installed precision (4 bits, 8 bits...) of each installed catalogue model.
    for entry in entries:
        if entry["id"] in installed:
            info = model_info.already_known(entry["id"], _m.DATA)
            if info is None:
                to_read.append(entry["id"])
            elif info.get("quantification"):
                entry["quantification"] = info["quantification"]
    for name in registry["perso"] + [n for n in installed if n not in registry["perso"]]:
        if name in seen:
            continue
        seen.add(name)
        entry = {
            "id": name,
            "nom": name,
            "go": round(sizes.get(name, 0) / 1e9, 1),
            "role": "perso",
            "origine": "perso" if name in registry["perso"] else "installe",
        }
        if name in installed:
            info = model_info.already_known(name, _m.DATA)
            if info is None:
                to_read.append(name)
            elif info:
                # Ollama's real figures instead of an estimate.
                entry.update(
                    {k: info[k] for k in ("params_b", "actifs_b", "ctx_max", "kv_mo_1k", "quantification") if k in info}
                )
                if "capacites" in info:
                    entry["capacites"] = info["capacites"]
                if info.get("embedding"):
                    # The page offers neither "Use" nor the benchmark for a search model.
                    entry["embedding"] = True
                entry["phrase"] = model_info.sentence(info)
        entries.append(entry)
    if to_read:
        # In the background: the list improves at the next refresh.
        model_info.ask(to_read, _m.DATA, lambda n: agent.ollama_json("/api/show", {"model": n}, 8))
    return entries


def forget_model(model):
    """Remove a model from the list (the file is not touched).

    Only if it is NOT installed: otherwise the uninstall button would be lost.
    """
    model = str(model)
    if not RE_MODEL_NAME.match(model):
        raise ValueError("Nom de modèle invalide.")
    state = ollama_state()
    if not state["actif"]:
        raise ValueError(
            "Ollama ne répond pas : je ne peux pas vérifier que ce modèle n'est pas installé. Démarre Ollama d'abord."
        )
    if model in state["installes"]:
        raise ValueError(
            "Ce modèle est installé : désinstalle-le d'abord (sinon tu perdrais le bouton de nettoyage). Tu pourras ensuite le retirer de la liste."
        )
    if _m.settings()["modele"] == model:
        raise ValueError("C'est le modèle actif : choisis-en un autre avant de le retirer.")
    if PULLS.get(model, {}).get("statut") == "en cours":
        raise ValueError("Un téléchargement de ce modèle est en cours.")
    registry = read_model_registry()
    if model in [m["id"] for m in _m.MODELS]:
        if model not in registry["masques"]:
            registry["masques"].append(model)
    elif model in registry["perso"]:
        registry["perso"].remove(model)
    else:
        raise ValueError("Ce modèle n'est pas dans la liste.")
    write_model_registry(registry)
    PULLS.pop(model, None)
    CAPABILITIES.pop(model, None)
    _m.log_event("Modèle retiré de la liste : " + model)
    return {"ok": True, "modele": model}


def restore_models():
    """Put back in the list the catalogue models that had been removed."""
    registry = read_model_registry()
    registry["masques"] = []
    write_model_registry(registry)
    return {"ok": True}


class _Stopped(Exception):
    """A download the person stopped (`stop_or_forget_download`)."""


def stop_or_forget_download(model):
    """A download running is asked to stop (its thread ends it at the next line of progress: the entry then says
    « arrêté »); one that ended (done, failed, stopped) leaves the list. Returns the entry, or None when it left.
    Raises KeyError for a model with no download."""
    entry = PULLS[model]
    if entry.get("statut") == "en cours":
        entry.update({"arret": True, "texte": _t("arrêt demandé…")})
        return entry
    PULLS.pop(model, None)
    return None


def _pull_folder():
    """The folder where the Ollama of this machine writes its models; None when it is on another one, or in Docker."""
    try:
        host = urllib.parse.urlsplit(_m.OLLAMA).hostname or ""
        if engines.CONTEXT["en_docker"]() or host not in ("127.0.0.1", "localhost", "::1"):
            return None
        return engines.CONTEXT["dossier_ollama"]()
    except (OSError, ValueError):
        return None


# Ollama gives up a piece after a few cuts of its own: asking again resumes where it stopped.
RE_CUT = re.compile(
    r"max retries exceeded|unexpected eof|\beof\b|connection (?:reset|refused|aborted)|timeout|timed out", re.I
)
PAUSES_PULL = (5, 15, 60, 120)


def _pull(model, sleeper=time.sleep):
    """Have Ollama download `model`, asking again after a cut of the network as long as something comes in between."""
    seen, tries = {"bytes": {}, "checked": set()}, 0
    folder = _pull_folder()
    while True:
        before = sum(seen["bytes"].values())
        try:
            return _pull_once(model, folder, seen)
        except (RuntimeError, OSError) as error:
            if isinstance(error, (disk_room.NoRoom, urllib.error.HTTPError)) or not RE_CUT.search(str(error)):
                raise
            received = sum(seen["bytes"].values())
            if not received:
                raise  # nothing ever came: Ollama is off, or the library does not answer
            tries = 0 if received > before else tries
            if tries >= len(PAUSES_PULL):
                raise
            PULLS[model]["texte"] = _t("connexion coupée : je reprends dans {} s").format(PAUSES_PULL[tries])
            for _second in range(PAUSES_PULL[tries]):
                if PULLS[model].get("arret"):
                    raise _Stopped() from None
                sleeper(1)
            tries += 1


def _pull_once(model, folder, seen):
    req = urllib.request.Request(
        _m.OLLAMA + "/api/pull",
        data=json.dumps({"model": model, "stream": True}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=3600) as r:
        for raw in r:
            try:
                event = json.loads(raw.decode("utf-8"))
            except ValueError:
                continue
            if event.get("error"):
                raise RuntimeError(event["error"])
            piece, done, total = event.get("digest"), int(event.get("completed") or 0), int(event.get("total") or 0)
            if piece and total:
                seen["bytes"][piece] = max(done, seen["bytes"].get(piece, 0))
                if piece not in seen["checked"]:
                    seen["checked"].add(piece)
                    disk_room.require(folder, total - done)
            if PULLS[model].get("arret"):
                raise _Stopped()  # leaving the stream closes it: Ollama stops the pull and keeps what it has
            PULLS[model].update(
                {
                    "texte": event.get("status", ""),
                    "fait": event.get("completed", PULLS[model]["fait"]),
                    "total": event.get("total", PULLS[model]["total"]),
                }
            )


def install_model(model):
    """Start downloading a model in the background and return its progress entry (PULLS[model])."""
    offline.require_online("télécharger un modèle")
    if agent.current_engine().id != engines.OLLAMA and not hasattr(agent.current_engine(), "download_from_ollama"):
        raise ValueError(_t("Ce moteur gère ses modèles lui-même : installe-les depuis le moteur."))
    if model not in [m["id"] for m in _m.MODELS] and not RE_MODEL_NAME.match(model):
        raise ValueError("Nom de modèle invalide.")
    catalog_model = next((m for m in _m._CATALOGUE["modeles"] if m["id"] == model), None)
    # A catalogue model this engine cannot run is never installed.
    if catalog_model is not None:
        from .. import model_compat

        verdict = model_compat.evaluate(catalog_model, agent.current_engine(), agent.engine_state()["installes"])
        if not verdict["compatible"]:
            raise ValueError(" ".join(verdict["raisons"]))
    if PULLS.get(model, {}).get("statut") == "en cours":
        return PULLS[model]
    # The model enters the list as soon as the download starts (and stays there, so it can be followed, deleted or
    # removed).
    registry = read_model_registry()
    if model in [m["id"] for m in _m.MODELS]:
        if model in registry["masques"]:
            registry["masques"].remove(model)
            write_model_registry(registry)
    elif model not in registry["perso"]:
        registry["perso"].append(model)
        write_model_registry(registry)
    PULLS[model] = {"statut": "en cours", "fait": 0, "total": 0, "texte": "démarrage..."}

    def work():
        try:
            # Another engine: the same model, downloaded from Ollama's library without Ollama.
            if agent.current_engine().id != engines.OLLAMA:

                def progress(text="", done=0, total=0):
                    if PULLS[model].get("arret"):
                        raise _Stopped()
                    PULLS[model].update({"texte": _t("téléchargement"), "fait": done, "total": total})

                agent.current_engine().download_from_ollama(model, progress)
                PULLS[model].update({"statut": "termine", "fin": time.time()})
                return
            _pull(model)
            PULLS[model].update({"statut": "termine", "fin": time.time()})
        except _Stopped:
            PULLS[model].update({"statut": "arrete", "texte": _t("Téléchargement arrêté.")})
        except Exception as error:  # noqa: BLE001
            text = str(error)[:300]
            if "id_ed25519" in text:
                # Ollama signs its requests to the registry with a key kept in its ".ollama" folder (next to its
                # history, NOT in the models folder). If that folder was deleted or moved while Ollama was running,
                # it no longer finds it: it recreates it at its start.
                PULLS[model].update(
                    {
                        "statut": "erreur",
                        "aide": "redemarrer",
                        "texte": _t(
                            "Ollama ne retrouve plus son fichier d'identité (id_ed25519, dans son dossier .ollama : il a été supprimé ou déplacé). Il le recrée à son démarrage : redémarre Ollama, puis réessaie."
                        ),
                    }
                )
            elif disk_room.is_full(error):
                PULLS[model].update(
                    {
                        "statut": "erreur",
                        "texte": _t(
                            "Le disque des modèles est plein : le téléchargement s'est arrêté. Libère de la place, puis relance-le : il reprend où il s'est arrêté."
                        ),
                    }
                )
            elif ollama_client.needs_newer(text):
                PULLS[model].update(
                    {"statut": "erreur", "aide": "mettre_a_jour", "texte": ollama_client.newer_needed(model)}
                )
            elif "does not exist" in text.lower() or "requires mlx" in text.lower() or "mlx runtime" in text.lower():
                if "mlx" in text.lower():
                    message = _t(
                        "« {} » est fait pour les Mac (MLX, la puce Apple) : il ne tourne pas sur cette machine. Choisis un autre modèle, ou une autre taille sans « mlx » dans son nom. Il est retiré de ta liste."
                    ).format(model)
                else:
                    message = _t(
                        "Ce modèle (ou cette taille) n'existe pas dans la bibliothèque d'Ollama : « {} ». Vérifie son nom exact sur sa page ollama.com. Il est retiré de ta liste."
                    ).format(model)
                # Removed from the list BEFORE announcing the failure: the page (and the tests) that see "erreur"
                # already find the list up to date.
                try:
                    registry_after = read_model_registry()
                    if model in registry_after["perso"]:
                        registry_after["perso"].remove(model)
                        write_model_registry(registry_after)
                except (OSError, KeyError, ValueError):
                    pass
                PULLS[model].update({"statut": "erreur", "texte": message})
            else:
                PULLS[model].update({"statut": "erreur", "texte": text})

    threading.Thread(target=work, daemon=True).start()
    return PULLS[model]


def delete_model(model):
    """Delete an installed model through the chosen engine and return {ok, modele, nouveau_actif}.

    When the deleted model was the active one, another installed model becomes active.
    """
    if model not in [m["id"] for m in _m.MODELS] and not re.match(r"^[A-Za-z0-9_./:-]{1,100}$", model):
        raise ValueError("Nom de modèle invalide.")
    if agent.current_engine().id != engines.OLLAMA:
        engine = agent.current_engine()
        was_active = _m.settings()["modele"] == model
        try:
            engine.delete_model(model)
        except Exception as error:  # noqa: BLE001  (the engine's message is shown as is)
            raise ValueError(str(error)) from error
        new_active = ""
        if was_active:
            remaining = [n for n in engine.models().get("installes", []) if n != model]
            if remaining:
                new_active = remaining[0]
                _m.save_settings({"modele": new_active})
        return {"ok": True, "modele": model, "nouveau_actif": new_active}
    # Allowed: otherwise one could not delete their only model (to move the folder, for example); we switch to another
    # one if there is one.
    deleting_active = _m.settings()["modele"] == model
    req = urllib.request.Request(
        _m.OLLAMA + "/api/delete",
        data=json.dumps({"model": model}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="DELETE",
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            r.read()
    except urllib.error.HTTPError as error:
        try:
            body = error.read().decode("utf-8", "ignore")
        finally:
            error.close()
        if "not found" in body.lower() or "n'existe pas" in body.lower():
            raise ValueError(_t("Ce modèle n'est pas installé.")) from error
        raise ValueError(_t("Ollama a refusé la suppression : {}").format(body[:200])) from error
    CAPABILITIES.pop(model, None)
    new_active = ""
    if deleting_active:
        from .. import embeddings

        remaining = [n for n in ollama_state().get("installes", []) if n != model and not embeddings.is_search_model(n)]
        if remaining:
            new_active = remaining[0]
            _m.save_settings({"modele": new_active})
    return {"ok": True, "modele": model, "nouveau_actif": new_active}


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, PULLS)
