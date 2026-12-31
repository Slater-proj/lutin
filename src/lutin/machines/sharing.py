"""What the other machines share, on request.

The list of their conversations (run there, through the relay), their skills and their memory (copied here without
overwriting what this machine has).
"""

import re
import threading
import time
import urllib.error

from ..i18n import counted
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
from .. import app_context as _context


# Characters: the limit of the memory-writing tool (60,000) minus a margin.
MEMORY_LIMIT = 59000


def request_share(m, kind, **corps):
    """Read from the other machine what it shares.

    Raises a ValueError with the steps to follow if its owner did not allow it.
    """
    try:
        return client._json(m, "/api/noeud/partage", dict(corps, genre=kind), timeout=20)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 403:
            raise MachineRefused(
                _t(
                    "La machine « {} » ne partage pas cela : sur elle, Machines › Prêter cette machine › « Ce que les machines appairées peuvent faire en plus », puis coche la case voulue."
                ).format(m.get("nom", "?"))
            ) from None
        raise MachineError(_t("Cette machine a répondu une erreur ({}).").format(error.code)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise MachineUnreachable(
            _t("Impossible de joindre cette machine : vérifie l'adresse et qu'elle est allumée.")
        ) from None


def _refresh_conversations():
    """Read again the conversations that the paired machines share and rebuild the list."""
    entries = []
    for m in read():
        try:
            if not probing.probe(m, "").get("agir", {}).get("piloter"):
                continue
            entries.extend(
                {
                    "machine": m["id"],
                    "machine_nom": m["nom"],
                    "id": conversation["id"],
                    "titre": str(conversation.get("titre", ""))[:120],
                    "maj": str(conversation.get("maj", ""))[:30],
                    "messages": int(conversation.get("messages") or 0),
                }
                for conversation in request_share(m, "conversations").get("conversations", [])
                if isinstance(conversation, dict) and RE_CONV_ID.match(str(conversation.get("id", "")))
            )
        except (ValueError, TypeError):
            continue
    with LOCK:
        CONVERSATIONS.update(t=time.monotonic(), v=entries, en_cours=False)
    _sync_done("conv", [m["id"] for m in read()])


RE_CONV_ID = re.compile(r"^[0-9a-f]{8}$")


def remote_conversations(wait=False):
    """Return the conversations of the paired machines that share them.

    Returned at once from memory (the list must never wait for a machine that is off); updated in the background every
    30 s.
    """
    if not read():
        return []
    clean_imported_copies()
    probing.watch(wait)
    with LOCK:
        stale = time.monotonic() - CONVERSATIONS["t"] > 30
        start = stale and not CONVERSATIONS["en_cours"]
        if start:
            CONVERSATIONS["en_cours"] = True
    if start:
        if wait:
            _refresh_conversations()
        else:

            def work():
                try:
                    _refresh_conversations()
                except Exception:  # noqa: BLE001
                    with LOCK:
                        CONVERSATIONS["en_cours"] = False

            threading.Thread(target=work, daemon=True, name="machines-conversations").start()
    # A machine that does not answer no longer has conversations offered.
    ids = {m["id"] for m in read() if LAST_STATE.get(m["id"]) in ("joignable", "operationnel") and _recent(m["id"])}
    return [dict(conversation) for conversation in CONVERSATIONS["v"] if conversation["machine"] in ids]


def _import_registry(name):
    return _read(name, {})


CLEANED_COPIES = [False]


def clean_imported_copies():
    """Delete the old local copies of other machines' conversations (never continued here).

    The conversations of other machines are now held ON them (see the relay). A copy that was continued here stays, like
    any conversation of this machine. Returns the number of copies deleted.
    """
    if CLEANED_COPIES[0]:
        return 0
    CLEANED_COPIES[0] = True
    from .. import core as _m

    deleted = 0
    for conversation in _m.conv_list():
        if not conversation.get("origine"):
            continue
        try:
            full = _m.conv_read(conversation["id"])
            origin = full.get("origine") or {}
            if len(full.get("messages", [])) == int(origin.get("messages_importes") or -1):
                _m.conv_delete(conversation["id"])
                deleted += 1
        except (ValueError, OSError, TypeError):
            continue
    try:
        (folder() / "conversations_importees.json").unlink()
    except OSError:
        pass
    if deleted:
        log_event(counted("{} ancienne(s) copie(s) de conversations supprimée(s)").format(deleted))
    return deleted


def import_skills(ident):
    """Add to THIS machine the skills of the other that are not here (the two sets add up).

    A skill that already exists here is never overwritten, unless it came from that machine and was not modified since.
    Returns {ajoutes, mis_a_jour, deja_la}.
    """
    import hashlib
    from .. import core as _m

    machine = find(ident)
    if machine is None:
        raise UnknownMachine(_t("Machine inconnue."))
    origins = _import_registry("skills_origine.json")
    added = updated = already = 0
    for skill in request_share(machine, "skills").get("skills", []):
        name = str((skill or {}).get("nom", ""))
        try:
            text = str(request_share(machine, "skill", nom=name).get("texte", ""))
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            exists = True
            try:
                local = _m.read_skill(name)
            except OSError:
                exists, local = False, ""
            if not exists:
                _m.write_skill(name, text)
                origins[name] = {"machine": machine["nom"], "empreinte": digest}
                added += 1
            elif (
                (origins.get(name) or {}).get("machine") == machine["nom"]
                and hashlib.sha256(local.encode("utf-8")).hexdigest() == origins[name].get("empreinte")
                and digest != origins[name].get("empreinte")
            ):
                _m.write_skill(name, text)
                origins[name]["empreinte"] = digest
                updated += 1
            else:
                already += 1
        except (ValueError, OSError):
            already += 1
    _write("skills_origine.json", origins)
    log_event(
        "skills importés de {} : {} ajoutés, {} mis à jour, {} déjà là".format(machine["nom"], added, updated, already)
    )
    return {"ajoutes": added, "mis_a_jour": updated, "deja_la": already}


def import_memory(ident):
    """Add to the memory of THIS machine the notes of the other that it does not have (under a "From <machine>" title).

    The profile (CONTEXTE.md) is copied only if it is empty here. Returns {notes_ajoutees, notes_ignorees, profil_copie,
    profil_coupe}.
    """
    from .. import core as _m

    machine = find(ident)
    if machine is None:
        raise UnknownMachine(_t("Machine inconnue."))
    remote = request_share(machine, "memoire").get("memoire") or {}
    local = _m.read_memory("MEMOIRE.md")
    known = {re.sub(r"\W+", " ", line).strip().lower() for line in local.splitlines()}
    new_lines = []
    for line in str(remote.get("MEMOIRE.md", "")).splitlines():
        raw = line.strip()
        key = re.sub(r"\W+", " ", raw).strip().lower()
        if raw and not raw.startswith("#") and key and key not in known:
            new_lines.append(raw)
            known.add(key)
    skipped = 0
    if new_lines:
        heading = "\n\n## {}\n".format(_t("Depuis {} ({})").format(machine["nom"], time.strftime("%Y-%m-%d")))
        room = MEMORY_LIMIT - len(local.rstrip()) - len(heading) - 1
        kept, size = [], 0
        for line in new_lines:
            if size + len(line) + 1 > room:
                break
            kept.append(line)
            size += len(line) + 1
        # What does not fit is NOT written (and the start of the local file, its decisions, is never trimmed): say so.
        skipped = len(new_lines) - len(kept)
        from .. import memory_store, storage

        if kept and storage._memory_in_store():
            # after M-4 each note is a memory of the store, its origin recorded (a key is refused, then counted)
            for line in list(kept):
                text = re.sub(r"^-\s*(\d{4}-\d\d-\d\d\s*:\s*)?", "", line)
                try:
                    memory_store.add(text, author="import", source="machine:" + str(machine["nom"]))
                except ValueError:
                    kept.remove(line)
                    skipped += 1
        elif kept:
            _m.write_memory("MEMOIRE.md", local.rstrip() + heading + "\n".join(kept) + "\n")
        new_lines = kept
    profile_copied, profile_cut = False, False
    if str(remote.get("CONTEXTE.md", "")).strip() and not _m.read_memory("CONTEXTE.md").strip():
        context = str(remote["CONTEXTE.md"])
        profile_cut = len(context) > MEMORY_LIMIT
        _m.write_memory("CONTEXTE.md", context[:MEMORY_LIMIT])
        profile_copied = True
    log_event(
        counted("mémoire importée de {} : {} note(s), {} ignorée(s) faute de place{}").format(
            machine["nom"], len(new_lines), skipped, ", profil coupé" if profile_cut else ""
        )
    )
    return {
        "notes_ajoutees": len(new_lines),
        "notes_ignorees": skipped,
        "profil_copie": profile_copied,
        "profil_coupe": profile_cut,
    }


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CLEANED_COPIES, initial=True)
