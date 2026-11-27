"""What the other machines share, on request: the list of their conversations (run there, through the relay), their
skills and their memory (copied here without overwriting what this machine has)."""

import re
import threading
import time
import urllib.error

from ..i18n import t as _t
from . import client, probing
from .probing import _recent, _sync_done
from .registry import find, read
from .state import (
    CONVERSATIONS,
    LAST_STATE,
    LOCK,
    MachineError,
    MachineRefused,
    MachineUnreachable,
    UnknownMachine,
    _read,
    _write,
    folder,
    log_event,
)


MEMORY_LIMIT = 59000  # caractères : la limite de ecrire_memoire (60 000) moins une marge


def request_share(m, genre, **corps):
    """Lit chez l'autre machine ce qu'elle partage. ValueError avec la marche à suivre si son propriétaire ne l'a pas autorisé."""
    try:
        return client._json(m, "/api/noeud/partage", dict(corps, genre=genre), delai=20)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise MachineRefused(
                _t(
                    "La machine « {} » ne partage pas cela : sur elle, onglet Machines > « Partager avec les machines appairées », puis coche la case voulue."
                ).format(m.get("nom", "?"))
            ) from None
        raise MachineError(_t("Cette machine a répondu une erreur ({}).").format(e.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None


def _refresh_conversations():
    liste = []
    for m in read():
        try:
            if not probing.probe(m, "").get("agir", {}).get("piloter"):
                continue
            for c in request_share(m, "conversations").get("conversations", []):
                if isinstance(c, dict) and RE_CONV_ID.match(str(c.get("id", ""))):
                    liste.append(
                        {
                            "machine": m["id"],
                            "machine_nom": m["nom"],
                            "id": c["id"],
                            "titre": str(c.get("titre", ""))[:120],
                            "maj": str(c.get("maj", ""))[:30],
                            "messages": int(c.get("messages") or 0),
                        }
                    )
        except (ValueError, TypeError):
            continue
    with LOCK:
        CONVERSATIONS.update(t=time.monotonic(), v=liste, en_cours=False)
    _sync_done("conv", [m["id"] for m in read()])


RE_CONV_ID = re.compile(r"^[0-9a-f]{8}$")


def remote_conversations(attente=False):
    """Les conversations des machines appairées qui les partagent. Rendues tout de suite depuis la mémoire (la liste ne doit jamais attendre une machine éteinte) ; mise à jour en arrière-plan toutes les 30 s."""
    if not read():
        return []
    clean_imported_copies()
    probing.watch(attente)
    with LOCK:
        vieux = time.monotonic() - CONVERSATIONS["t"] > 30
        lancer = vieux and not CONVERSATIONS["en_cours"]
        if lancer:
            CONVERSATIONS["en_cours"] = True
    if lancer:
        if attente:
            _refresh_conversations()
        else:

            def travail():
                try:
                    _refresh_conversations()
                except Exception:  # noqa: BLE001
                    with LOCK:
                        CONVERSATIONS["en_cours"] = False

            threading.Thread(target=travail, daemon=True, name="machines-conversations").start()
    ids = {
        m["id"] for m in read() if LAST_STATE.get(m["id"]) in ("joignable", "operationnel") and _recent(m["id"])
    }  # une machine qui ne répond pas n'a plus de conversations proposées
    return [dict(c) for c in CONVERSATIONS["v"] if c["machine"] in ids]


def _import_registry(nom):
    return _read(nom, {})


CLEANED_COPIES = [False]


def clean_imported_copies():
    """Les anciennes copies locales de conversations d'autres machines (jamais continuées ici) sont supprimées : les conversations des autres machines se mènent maintenant SUR elles (voir relais).
    Une copie qui a continué ici reste, comme n'importe quelle conversation de cette machine."""
    if CLEANED_COPIES[0]:
        return 0
    CLEANED_COPIES[0] = True
    from .. import core as _m

    supprimees = 0
    for c in _m.conv_list():
        if not c.get("origine"):
            continue
        try:
            complete = _m.conv_read(c["id"])
            origine = complete.get("origine") or {}
            if len(complete.get("messages", [])) == int(origine.get("messages_importes") or -1):
                _m.conv_delete(c["id"])
                supprimees += 1
        except (ValueError, OSError, TypeError):
            continue
    try:
        (folder() / "conversations_importees.json").unlink()
    except OSError:
        pass
    if supprimees:
        log_event(f"{supprimees} ancienne(s) copie(s) de conversations supprimée(s)")
    return supprimees


def import_skills(ident):
    """Ajoute à CETTE machine les skills de l'autre qui n'y sont pas (les deux jeux se cumulent). Un skill qui existe déjà ici n'est jamais écrasé, sauf s'il vient de cette machine et n'a pas été modifié depuis.
    {ajoutes, mis_a_jour, deja_la}."""
    import hashlib
    from .. import core as _m

    m = find(ident)
    if m is None:
        raise UnknownMachine(_t("Machine inconnue."))
    origines = _import_registry("skills_origine.json")
    ajoutes = mis = deja = 0
    for s in request_share(m, "skills").get("skills", []):
        nom = str((s or {}).get("nom", ""))
        try:
            texte = str(request_share(m, "skill", nom=nom).get("texte", ""))
            empreinte = hashlib.sha256(texte.encode("utf-8")).hexdigest()
            existe = True
            try:
                local = _m.read_skill(nom)
            except OSError:
                existe, local = False, ""
            if not existe:
                _m.write_skill(nom, texte)
                origines[nom] = {"machine": m["nom"], "empreinte": empreinte}
                ajoutes += 1
            elif (
                (origines.get(nom) or {}).get("machine") == m["nom"]
                and hashlib.sha256(local.encode("utf-8")).hexdigest() == origines[nom].get("empreinte")
                and empreinte != origines[nom].get("empreinte")
            ):
                _m.write_skill(nom, texte)
                origines[nom]["empreinte"] = empreinte
                mis += 1
            else:
                deja += 1
        except (ValueError, OSError):
            deja += 1
    _write("skills_origine.json", origines)
    log_event("skills importés de {} : {} ajoutés, {} mis à jour, {} déjà là".format(m["nom"], ajoutes, mis, deja))
    return {"ajoutes": ajoutes, "mis_a_jour": mis, "deja_la": deja}


def import_memory(ident):
    """Ajoute à la mémoire de CETTE machine les notes de l'autre qu'elle n'a pas (sous un titre « Depuis <machine> »). Le profil (CONTEXTE.md) n'est copié que s'il est vide ici. {notes_ajoutees, profil_copie}."""
    from .. import core as _m

    m = find(ident)
    if m is None:
        raise UnknownMachine(_t("Machine inconnue."))
    distante = request_share(m, "memoire").get("memoire") or {}
    local = _m.read_memory("MEMOIRE.md")
    connues = {re.sub(r"\W+", " ", ligne).strip().lower() for ligne in local.splitlines()}
    neuves = []
    for ligne in str(distante.get("MEMOIRE.md", "")).splitlines():
        brut = ligne.strip()
        cle = re.sub(r"\W+", " ", brut).strip().lower()
        if brut and not brut.startswith("#") and cle and cle not in connues:
            neuves.append(brut)
            connues.add(cle)
    ignorees = 0
    if neuves:
        entete = "\n\n## {}\n".format(_t("Depuis {} ({})").format(m["nom"], time.strftime("%Y-%m-%d")))
        place = MEMORY_LIMIT - len(local.rstrip()) - len(entete) - 1
        gardees, taille = [], 0
        for ligne in neuves:
            if taille + len(ligne) + 1 > place:
                break
            gardees.append(ligne)
            taille += len(ligne) + 1
        ignorees = (
            len(neuves) - len(gardees)
        )  # ce qui ne tient pas n'est PAS écrit (et le début du fichier local, ses décisions, n'est jamais rogné) : on le dit
        if gardees:
            _m.write_memory("MEMOIRE.md", local.rstrip() + entete + "\n".join(gardees) + "\n")
        neuves = gardees
    profil, profil_coupe = False, False
    if str(distante.get("CONTEXTE.md", "")).strip() and not _m.read_memory("CONTEXTE.md").strip():
        contexte = str(distante["CONTEXTE.md"])
        profil_coupe = len(contexte) > MEMORY_LIMIT
        _m.write_memory("CONTEXTE.md", contexte[:MEMORY_LIMIT])
        profil = True
    log_event(
        "mémoire importée de {} : {} note(s), {} ignorée(s) faute de place{}".format(
            m["nom"], len(neuves), ignorees, ", profil coupé" if profil_coupe else ""
        )
    )
    return {
        "notes_ajoutees": len(neuves),
        "notes_ignorees": ignorees,
        "profil_copie": profil,
        "profil_coupe": profil_coupe,
    }
