"""The models of the engine: the registry of the models Lutin installed, their download (with progress) and their removal."""

from .. import model_info as _infos
from .. import engines as _moteurs
from .. import offline as _hl
from ..i18n import t as _t
import json
import re
import threading
import urllib.request
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .ollama import CAPABILITIES, ollama_state


PULLS = {}


RE_MODEL_NAME = re.compile(r"^[A-Za-z0-9_./:-]{1,100}$")


def read_model_registry():
    """donnees/modeles.json : les modèles ajoutés par l'utilisateur (« perso ») et ceux du catalogue qu'il a retirés de la liste (« masques »)."""
    d = _m.read_json(_m.DATA / "modeles.json", {})
    d = d if isinstance(d, dict) else {}

    def propre(liste):
        return [x for x in (liste if isinstance(liste, list) else []) if isinstance(x, str) and RE_MODEL_NAME.match(x)]

    return {"perso": propre(d.get("perso")), "masques": propre(d.get("masques"))}


def write_model_registry(registre):
    _m.write_atomic(_m.DATA / "modeles.json", json.dumps(registre, ensure_ascii=False, indent=1))


def known_models(installes, tailles=None):
    """La liste affichée dans l'onglet Modèles : le catalogue (sauf ce que l'utilisateur a retiré), les modèles qu'il a ajoutés, et ceux qui sont installés dans Ollama
    sans figurer ici (installés à la main) : tous ont les mêmes boutons (utiliser, supprimer...). Un modèle retiré mais installé reste affiché : on ne perd jamais l'option de le désinstaller."""
    tailles = tailles or {}
    reg = read_model_registry()
    catalogue = {m["id"] for m in _m.MODELS}
    avance = bool(_m.settings().get("avance"))
    liste = [
        dict(m, origine="catalogue")
        for m in _m.MODELS
        if (m["id"] not in reg["masques"] and (avance or not m["avance"])) or m["id"] in installes
    ]
    vus = set(catalogue)
    a_lire = []
    for entree in liste:  # la précision installée (4 bits, 8 bits…) de chaque modèle du catalogue qui est installé
        if entree["id"] in installes:
            infos = _infos.already_known(entree["id"], _m.DATA)
            if infos is None:
                a_lire.append(entree["id"])
            elif infos.get("quantification"):
                entree["quantification"] = infos["quantification"]
    for nom in reg["perso"] + [n for n in installes if n not in reg["perso"]]:
        if nom in vus:
            continue
        vus.add(nom)
        entree = {
            "id": nom,
            "nom": nom,
            "go": round(tailles.get(nom, 0) / 1e9, 1),
            "role": "perso",
            "origine": "perso" if nom in reg["perso"] else "installe",
        }
        if nom in installes:
            infos = _infos.already_known(nom, _m.DATA)
            if infos is None:
                a_lire.append(nom)
            elif infos:
                entree.update(
                    {
                        k: infos[k]
                        for k in ("params_b", "actifs_b", "ctx_max", "kv_mo_1k", "quantification")
                        if k in infos
                    }
                )  # les vrais chiffres d'Ollama au lieu d'une estimation
                if "capacites" in infos:
                    entree["capacites"] = infos["capacites"]
                if infos.get("embedding"):
                    entree["embedding"] = (
                        True  # la page ne propose ni « Utiliser » ni banc d'essai pour un modèle de recherche
                    )
                entree["phrase"] = _infos.sentence(infos)
        liste.append(entree)
    if a_lire:
        _infos.ask(
            a_lire, _m.DATA, lambda n: agent.ollama_json("/api/show", {"model": n}, 8)
        )  # en arrière-plan : la liste s'améliore au rafraîchissement suivant
    return liste


def forget_model(modele):
    """Retire un modèle de la liste (le fichier n'est pas touché). Seulement s'il n'est PAS installé : sinon on perdrait le bouton de désinstallation."""
    modele = str(modele)
    if not RE_MODEL_NAME.match(modele):
        raise ValueError("Nom de modèle invalide.")
    o = ollama_state()
    if not o["actif"]:
        raise ValueError(
            "Ollama ne répond pas : je ne peux pas vérifier que ce modèle n'est pas installé. Démarre Ollama d'abord."
        )
    if modele in o["installes"]:
        raise ValueError(
            "Ce modèle est installé : désinstalle-le d'abord (sinon tu perdrais le bouton de nettoyage). Tu pourras ensuite le retirer de la liste."
        )
    if _m.settings()["modele"] == modele:
        raise ValueError("C'est le modèle actif : choisis-en un autre avant de le retirer.")
    if PULLS.get(modele, {}).get("statut") == "en cours":
        raise ValueError("Un téléchargement de ce modèle est en cours.")
    reg = read_model_registry()
    if modele in [m["id"] for m in _m.MODELS]:
        if modele not in reg["masques"]:
            reg["masques"].append(modele)
    elif modele in reg["perso"]:
        reg["perso"].remove(modele)
    else:
        raise ValueError("Ce modèle n'est pas dans la liste.")
    write_model_registry(reg)
    PULLS.pop(modele, None)
    CAPABILITIES.pop(modele, None)
    _m.log_event("Modèle retiré de la liste : " + modele)
    return {"ok": True, "modele": modele}


def restore_models():
    """Remet dans la liste les modèles du catalogue qui avaient été retirés."""
    reg = read_model_registry()
    reg["masques"] = []
    write_model_registry(reg)
    return {"ok": True}


def install_model(modele):
    _hl.require_online("télécharger un modèle")
    if agent.current_engine().id != _moteurs.OLLAMA and not hasattr(agent.current_engine(), "telecharger_ollama"):
        raise ValueError(_t("Ce moteur gère ses modèles lui-même : installe-les depuis le moteur."))
    if modele not in [m["id"] for m in _m.MODELS] and not RE_MODEL_NAME.match(modele):
        raise ValueError("Nom de modèle invalide.")
    catalogue_m = next((m for m in _m._CATALOGUE["modeles"] if m["id"] == modele), None)
    if catalogue_m is not None:  # un modèle du catalogue que ce moteur ne sait pas faire tourner n'est jamais installé
        from .. import model_compat

        verdict = model_compat.evaluate(catalogue_m, agent.current_engine(), agent.engine_state()["installes"])
        if not verdict["compatible"]:
            raise ValueError(" ".join(verdict["raisons"]))
    if PULLS.get(modele, {}).get("statut") == "en cours":
        return PULLS[modele]
    reg = read_model_registry()  # le modèle entre dans la liste dès le début du téléchargement (et y reste, pour pouvoir le suivre, le supprimer ou le retirer)
    if modele in [m["id"] for m in _m.MODELS]:
        if modele in reg["masques"]:
            reg["masques"].remove(modele)
            write_model_registry(reg)
    elif modele not in reg["perso"]:
        reg["perso"].append(modele)
        write_model_registry(reg)
    PULLS[modele] = {"statut": "en cours", "fait": 0, "total": 0, "texte": "démarrage..."}

    def travail():
        try:
            if (
                agent.current_engine().id != _moteurs.OLLAMA
            ):  # un autre moteur : le même modèle, téléchargé depuis la bibliothèque d'Ollama sans Ollama

                def progression(texte="", fait=0, total=0):
                    PULLS[modele].update({"texte": _t("téléchargement"), "fait": fait, "total": total})

                agent.current_engine().telecharger_ollama(modele, progression)
                PULLS[modele]["statut"] = "termine"
                return
            req = urllib.request.Request(
                _m.OLLAMA + "/api/pull",
                data=json.dumps({"model": modele, "stream": True}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=3600) as r:
                for brut in r:
                    try:
                        e = json.loads(brut.decode("utf-8"))
                    except ValueError:
                        continue
                    if e.get("error"):
                        raise RuntimeError(e["error"])
                    PULLS[modele].update(
                        {
                            "texte": e.get("status", ""),
                            "fait": e.get("completed", PULLS[modele]["fait"]),
                            "total": e.get("total", PULLS[modele]["total"]),
                        }
                    )
            PULLS[modele]["statut"] = "termine"
        except Exception as erreur:  # noqa: BLE001
            texte = str(erreur)[:300]
            if "id_ed25519" in texte:
                # Ollama signe ses demandes au registre avec une clé gardée dans son dossier « .ollama » (à côté de son historique, PAS dans le dossier des modèles). Si ce dossier a été supprimé ou
                # déplacé pendant qu'Ollama tournait, il ne la retrouve plus : il la recrée à son démarrage.
                PULLS[modele].update(
                    {
                        "statut": "erreur",
                        "aide": "redemarrer",
                        "texte": _t(
                            "Ollama ne retrouve plus son fichier d'identité (id_ed25519, dans son dossier .ollama : il a été supprimé ou déplacé). Il le recrée à son démarrage : redémarre Ollama, puis réessaie."
                        ),
                    }
                )
            elif "does not exist" in texte.lower() or "requires mlx" in texte.lower() or "mlx runtime" in texte.lower():
                if "mlx" in texte.lower():
                    message = _t(
                        "« {} » est fait pour les Mac (MLX, la puce Apple) : il ne tourne pas sur cette machine. Choisis un autre modèle, ou une autre taille sans « mlx » dans son nom. Il est retiré de ta liste."
                    ).format(modele)
                else:
                    message = _t(
                        "Ce modèle (ou cette taille) n'existe pas dans la bibliothèque d'Ollama : « {} ». Vérifie son nom exact sur sa page ollama.com. Il est retiré de ta liste."
                    ).format(modele)
                try:  # retiré de la liste AVANT d'annoncer l'échec : la page (et les tests) qui voient « erreur » trouvent déjà la liste à jour
                    reg2 = read_model_registry()
                    if modele in reg2["perso"]:
                        reg2["perso"].remove(modele)
                        write_model_registry(reg2)
                except (OSError, KeyError, ValueError):
                    pass
                PULLS[modele].update({"statut": "erreur", "texte": message})
            else:
                PULLS[modele].update({"statut": "erreur", "texte": texte})

    threading.Thread(target=travail, daemon=True).start()
    return PULLS[modele]


def delete_model(modele):
    if modele not in [m["id"] for m in _m.MODELS] and not re.match(r"^[A-Za-z0-9_./:-]{1,100}$", modele):
        raise ValueError("Nom de modèle invalide.")
    if agent.current_engine().id != _moteurs.OLLAMA:
        mo = agent.current_engine()
        actif = _m.settings()["modele"] == modele
        try:
            mo.supprimer_modele(modele)
        except Exception as erreur:  # noqa: BLE001  (le message du moteur est montré tel quel)
            raise ValueError(str(erreur))
        nouveau = ""
        if actif:
            restants = [n for n in mo.modeles().get("installes", []) if n != modele]
            if restants:
                nouveau = restants[0]
                _m.save_settings({"modele": nouveau})
        return {"ok": True, "modele": modele, "nouveau_actif": nouveau}
    suppression_active = (
        _m.settings()["modele"] == modele
    )  # permis : sinon impossible de supprimer son seul modèle (pour déplacer le dossier, par exemple) ; on bascule sur un autre s'il y en a un
    req = urllib.request.Request(
        _m.OLLAMA + "/api/delete",
        data=json.dumps({"model": modele}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="DELETE",
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            r.read()
    except urllib.error.HTTPError as e:
        corps = e.read().decode("utf-8", "ignore")
        if "not found" in corps.lower() or "n'existe pas" in corps.lower():
            raise ValueError("Ce modèle n'est pas installé.")
        raise ValueError(_t("Ollama a refusé la suppression : {}").format(corps[:200]))
    CAPABILITIES.pop(modele, None)
    nouveau = ""
    if suppression_active:
        from .. import embeddings

        restants = [n for n in ollama_state().get("installes", []) if n != modele and not embeddings.is_search_model(n)]
        if restants:
            nouveau = restants[0]
            _m.save_settings({"modele": nouveau})
    return {"ok": True, "modele": modele, "nouveau_actif": nouveau}
