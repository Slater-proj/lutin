"""Memory, skills and conversations: reading, atomic writing, repair, safety backups."""

from pathlib import Path
from .i18n import counted
from .i18n import t as _t
from datetime import datetime
import copy
import json
import os
import re
import secrets
import threading
import time
import unicodedata
from . import answer_place, auxiliary_models, modes, online_advice, secret_detector
from . import app_context as _context
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy


# --------------------------------------------------------------------------- settings, memory, conversations
SETTINGS_LOCK = threading.Lock()
# read_json: a file being replaced (Windows) is read again every 10 ms, half a second at most
READ_ATTEMPTS = 50


def read_json(path, default):
    """The JSON of the file, or `default` when it is missing, damaged (power cut) or not of the expected type (object,
    list): a doubtful data file must never crash the application.

    On Windows, opening the file at the instant write_atomic replaces it raises PermissionError: that is not a missing
    file, so it is read again a little later (otherwise a list of missions or a registry reads empty for a moment:
    tests/test_storage_reads.py).
    """
    for attempt in range(READ_ATTEMPTS):
        try:
            value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            break
        except PermissionError:
            if attempt == READ_ATTEMPTS - 1:
                return default
            time.sleep(0.01)
        except (OSError, ValueError):
            return default
    if isinstance(default, (dict, list)) and not isinstance(value, type(default)):
        return default
    return value


def write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + secrets.token_hex(3) + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    replace_file(tmp, path)


def replace_file(source, target, attempts=40):
    """os.replace, retried for two seconds at most.

    On Windows, an antivirus, the indexer or a read in progress holds the file or the folder for a moment and the rename
    raises PermissionError (WinError 5); it is not a lasting refusal (tests/test_third_party_skills.py).
    """
    for _ in range(attempts):
        try:
            os.replace(str(source), str(target))
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(str(source), str(target))


def delete_file(path, attempts=40):
    """Path.unlink, retried for two seconds at most, for the same reason as `replace_file`: a file being read (by the list of the
    page, an antivirus, the indexer) cannot be deleted on Windows at that instant (WinError 32). A missing file raises FileNotFoundError."""
    for _ in range(attempts):
        try:
            Path(path).unlink()
            return
        except PermissionError:
            time.sleep(0.05)
    Path(path).unlink()


# What changes the window that suits a model here: which one it is, and the memory it may take.
WINDOW_DEPENDS_ON = {
    "modele",
    "moteur",
    "machine",
    "fenetre_auto",
    "budget_go",
    "usage_pc",
    "reserve_vram_go",
    "reserve_ram_go",
}


def save_settings(new_settings):
    from . import traces

    with SETTINGS_LOCK:  # two saves that cross do not overwrite each other
        try:
            saved = _save_settings(_for_this_model(new_settings))
        finally:
            traces.forget_level()
    return follow_model(saved) if WINDOW_DEPENDS_ON & set(new_settings) else saved


def _for_this_model(new_settings):
    """`new_settings` with what they say of the window of one model: a size given while the window follows the model is for the
    model in use alone, and giving the window back to Lutin forgets those sizes."""
    if new_settings.get("fenetre_auto") is not True:
        return new_settings
    now = _m.settings()
    if "num_ctx" in new_settings:
        chosen = dict(now, **new_settings)
        key = window_key(chosen["moteur"], chosen["modele"])
        window = max(4096, min(131072, int(new_settings["num_ctx"])))
        return {**new_settings, "fenetres_par_modele": {**now["fenetres_par_modele"], key: str(window)}}
    return new_settings if now["fenetre_auto"] is True else {**new_settings, "fenetres_par_modele": {}}


def window_key(engine, model):
    return f"{engine or 'ollama'}|{model}"


def follow_model(saved):
    """The settings `saved` with the window of the model in use, when the window is left to Lutin: the one of another model
    was too long for a big one, or too short for one that could hold more."""
    if saved.get("fenetre_auto") is not True or saved.get("machine"):
        return saved
    from . import fit_assistant

    try:
        window = fit_assistant.window_of(_m.current_engine(saved), saved["modele"])
    except Exception as error:  # noqa: BLE001  (an estimate must never prevent a choice)
        _m.log_event(f"Fenêtre du modèle : {error!r}")
        return saved
    if not window or window == saved["num_ctx"]:
        return saved
    with SETTINGS_LOCK:
        now = _m.settings()
        if [now[key] for key in ("modele", "moteur", "fenetre_auto")] != [
            saved[key] for key in ("modele", "moteur", "fenetre_auto")
        ]:
            return now  # changed since: that save looks for its own window
        return _save_settings({"num_ctx": window, "fenetre_auto": True})


# Every settings file written before 3.0 holds this number, chosen by nobody. As a number it reads as « left to Lutin »;
# the person's own 0.6 is written as text, which the older versions read too.
OLD_TEMPERATURE = 0.6


def read_temperature(value):
    """The temperature of the settings, None when it is left to Lutin (the one the maker of the model advises)."""
    if value in (None, "") or (value == OLD_TEMPERATURE and not isinstance(value, str)):
        return None
    try:
        return max(0.0, min(2.0, float(value)))
    except (TypeError, ValueError):
        return None


def _save_settings(new_settings):
    from . import tool_settings

    # a dangerous command or an unknown tool is refused with an explanation (the cleaning would only drop it in silence)
    tool_settings.check(new_settings)
    r = _m.settings()
    mode_before = r["mode"]
    engine_before, model_before = r.get("moteur") or "ollama", r["modele"]
    window_before = r["num_ctx"]
    for k in _m.DEFAULT_SETTINGS:
        if k in new_settings:
            r[k] = new_settings[k]
    from . import engines

    r["moteur"] = str(r.get("moteur") or engines.OLLAMA)
    if not engines.valid(r["moteur"]):
        raise ValueError(_t("Moteur inconnu."))
    engine_written = r["moteur"]
    # an old « openai » + « serveur » setting, read as that server (ADR 0020), is written back as it was until the
    # person changes the engine
    if r["moteur"] == engine_before:
        stored = str(read_json(_m.DATA / "reglages.json", {}).get("moteur") or "")
        if stored and engines.chosen_id(stored, _llamacpp().old_server()) == engine_before:
            engine_written = stored
    else:
        if r["moteur"] == engines.OPENAI:
            # chosen for itself: an address, no longer the server named in its old settings
            _llamacpp().forget_old_server()
        previous_engine = engines.ENGINES.get(engine_before)
        if (
            engine_before in engines.MANAGED_SERVERS
            and (r["moteur"] in engines.MANAGED_SERVERS or r["moteur"] == engines.OPENAI)
            and hasattr(previous_engine, "stop_managed")
        ):
            try:
                # one OpenAI-compatible server at a time, as the old select did: the one Lutin started gives its memory
                # back
                previous_engine.stop_managed()
            except ValueError as e:
                _m.log_event(f"Arrêt de {previous_engine.name} impossible : {e}")
    per_engine = dict(r.get("modeles_par_moteur") or {})
    # another engine has other models: find the one used there, or the first one it offers
    if r["moteur"] != engine_before:
        per_engine[engine_before] = model_before
        r["modele_annexe"] = ""
        # the names without an engine are the previous engine's models; an entry that names its engine stays valid
        r["modeles_annexes"] = {
            function: entry
            for function, entry in auxiliary_models.clean(r.get("modeles_annexes")).items()
            if auxiliary_models.split_entry(entry, engines.valid)[0]
        }
        if "modele" not in new_settings:
            try:
                installed = engines.by_id(r["moteur"]).models()["installes"]
            except Exception:  # noqa: BLE001  (an engine that does not answer must not prevent choosing it)
                installed = []
            wanted = per_engine.get(r["moteur"])
            r["modele"] = wanted if wanted in installed else (installed[0] if installed else (wanted or r["modele"]))
    r["modeles_par_moteur"] = {k: v for k, v in per_engine.items() if isinstance(k, str) and isinstance(v, str)}
    if r.get("mode") == "mission":
        # « mission longue » is chosen conversation by conversation, never as the mode of new conversations
        r["mode"] = mode_before
    if not modes.is_valid(r["mode"]):
        raise ValueError("Mode inconnu.")
    if not re.match(r"^[A-Za-z0-9_./:-]{1,100}$", str(r["modele"])):
        raise ValueError("Nom de modèle invalide.")
    from . import embeddings

    if embeddings.is_search_model(r["modele"]):
        raise ValueError(
            _t("« {} » est un modèle de recherche, pas de discussion : choisis un autre modèle.").format(r["modele"])
        )
    if r["temperature"] == OLD_TEMPERATURE:
        r["temperature"] = str(OLD_TEMPERATURE)
    r["num_ctx"] = max(4096, min(131072, int(r["num_ctx"])))
    windows = r.get("fenetres_par_modele")
    r["fenetres_par_modele"] = (
        {
            str(key)[:200]: str(max(4096, min(131072, int(size))))
            for key, size in list(windows.items())[-100:]
            if str(size).isdigit()
        }
        if isinstance(windows, dict)
        else {}
    )
    if "fenetre_auto" not in new_settings and r["num_ctx"] != window_before:
        r["fenetre_auto"] = False  # a window that was typed is kept for every model
    r["num_predict"] = max(0, min(32768, int(r.get("num_predict", 0))))
    r["tours_max"] = max(4, min(40, int(r.get("tours_max", 14))))
    r["web"] = bool(r.get("web", True))
    r["essai_a_blanc"] = bool(r.get("essai_a_blanc"))
    r["copie_conversations"] = bool(r.get("copie_conversations"))
    r["conseil_machine"] = bool(r.get("conseil_machine", True))
    r["routage"] = bool(r.get("routage"))
    if r.get("conseil_en_ligne") not in online_advice.PRESETS:
        r["conseil_en_ligne"] = online_advice.BALANCED
    if r.get("lieu_reponses") not in answer_place.MODES:
        raise ValueError(_t("Lieu des réponses inconnu ({}).").format(", ".join(answer_place.MODES)))
    r["modele_en_ligne"] = str(r.get("modele_en_ligne") or "")[:200]
    r["relecture_reponse"] = bool(r.get("relecture_reponse"))
    # None: automatic (tab visible when there are machines)
    r["cluster"] = None if r.get("cluster") is None else bool(r["cluster"])
    r["machine"] = str(r.get("machine") or "")
    if r["machine"]:
        from . import machines

        if machines.find(r["machine"]) is None:
            raise ValueError(_t("Machine inconnue."))
    r["modele_annexe"] = str(r.get("modele_annexe") or "").strip()
    if r["modele_annexe"] and not re.match(r"^[A-Za-z0-9_./:-]{1,100}$", r["modele_annexe"]):
        raise ValueError(_t("Nom de modèle invalide."))
    if r.get("reflexion_tours") not in ("toujours", "premier"):
        r["reflexion_tours"] = "toujours"
    if r.get("memoire_longue") not in ("resume", "fichier", "demander"):
        raise ValueError(_t("Mémoire des longues conversations inconnue (resume, fichier ou demander)."))
    # the old values are still accepted and mean the progress sheet (ADR 0019)
    r["memoire_longue"] = "fichier"
    _m.clean_sampling(r)
    _m.clean_resources(r)
    tool_settings.clean(r)
    write_atomic(
        _m.DATA / "reglages.json", json.dumps(dict(r, memoire_v=2, moteur=engine_written), ensure_ascii=False, indent=1)
    )
    return _m.settings()


def _llamacpp():
    from . import llamacpp_engine

    return llamacpp_engine


def read_memory(name):
    try:
        return read_memory_file(name)
    except OSError:
        return ""


def read_memory_file(name):
    """The text of a memory file, '' when there is none. A file that is there and cannot be read raises OSError: whoever
    writes it again from what was read (memory_store) must not take it for an empty one. Being replaced or held for a
    moment (Windows), it is read again a little later, like `read_json`."""
    attempt = 0
    while True:
        try:
            data = (_m.MEMORY / name).read_bytes()
        except FileNotFoundError:
            return ""
        except PermissionError:
            attempt += 1
            if attempt >= READ_ATTEMPTS:
                raise
            time.sleep(0.01)
            continue
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:  # saved by an editor that does not write UTF-8 (Notepad's « ANSI » or « Unicode »)
            text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1252", "replace")
        return text.replace("\r\n", "\n").replace("\r", "\n")


def _memory_in_store():
    """True once M-4 is done: the notes are memories of the store (memory_store), MEMOIRE.md is their export."""
    import sqlite3

    from . import schema_migrations

    try:
        return schema_migrations.has("M-4")
    except sqlite3.Error:
        return False


def write_memory(name, text):
    if name not in ("CONTEXTE.md", "MEMOIRE.md"):
        raise ValueError("Fichier de mémoire inconnu.")
    if len(text) > 60000:
        raise ValueError("Texte trop long (60 000 caractères au maximum).")
    if name == "MEMOIRE.md" and _memory_in_store():
        from . import memory_store

        memory_store.sync_from_text(text)
        return
    write_atomic(_m.MEMORY / name, text)


def add_note(note, author="model", source="", project=""):
    """A durable note: from the tool « noter » (author model) or the page (author user). After M-4 it is a memory of
    the store, versioned, and a text that holds a secret is refused."""
    note = " ".join(str(note).split())
    if not note:
        raise _m.ToolError("Note vide.")
    if len(note) > 600:  # never cut without a word
        raise _m.ToolError(
            _t("Note trop longue ({} caractères, {} au maximum) : résume-la, ou fais-en plusieurs.").format(
                len(note), 600
            )
        )
    if secret_detector.contains(note):
        # SECURITY-008, before M-4 too: MEMOIRE.md never receives a secret (the store refuses it the same way)
        raise _m.ToolError(
            _t(
                "Cette note contient ce qui ressemble à une clé ou à un mot de passe : elle n'est pas gardée. Garde le secret là où il sert (la clé d'un connecteur, d'un add-on ou de la recherche web) et note seulement son nom."
            )
        )
    if _memory_in_store():
        from . import memory_store, proposals

        target = {"scope": "project", "project": project} if project else {"scope": "user"}
        try:
            if author == "model" and proposals.ready():
                # what the model learns is a proposal the person validates (ADR 0024), unless they made it automatic
                done = proposals.propose(
                    "fact", target, {"text": note}, evidence={"conversation": source} if source else {}
                )
                if done["status"] == "proposed":
                    return _t("Proposé : la personne valide cette note dans Mémoire avant qu'elle soit retenue.")
            else:
                memory_store.add(note, author=author, source=source, scope=target["scope"], project=project)
        except ValueError as refused:
            raise _m.ToolError(str(refused)) from refused
        return _t("Noté dans memoire/MEMOIRE.md.")
    line = "- {} : {}\n".format(datetime.now().strftime("%Y-%m-%d"), note)
    f = _m.MEMORY / "MEMOIRE.md"
    existing = read_memory("MEMOIRE.md") or _t(
        "# Mémoire de l'assistant\n\nNotes durables (ajoutées par l'assistant ou à la main).\n\n"
    )
    head, heading, notes, after = split_notes(existing)
    if not heading:  # without the notes section, a note was neither listed nor read back: the section is created
        from . import i18n

        head, heading = head.rstrip("\n") + "\n", NOTES_MARKERS[1] if i18n.language() == "en" else NOTES_MARKER
    # the notes section does not grow forever: keep the last 40 lines
    write_atomic(f, join_notes(head, heading, [*notes, line.rstrip("\n")][-40:], after))
    return _t("Noté dans memoire/MEMOIRE.md.")


def list_notes():
    """The assistant's durable notes, the most recent last: after M-4 the active memories of the user scope, before it
    the « - date : texte » lines of the notes section of MEMOIRE.md."""
    if _memory_in_store():
        from . import memory_store

        memory_store.absorb()  # an edit of the file made outside Lutin is taken first
        return [
            {"ligne": memory_store.note_line(m), "date": m["created"][:10], "texte": m["text"], "id": m["id"]}
            for m in memory_store.listing("user")
        ]
    return parse_notes(read_memory("MEMOIRE.md"))


def parse_notes(memory):
    """The « - date : texte » lines of the notes section of a MEMOIRE.md text, in file order."""
    notes = []
    for line in split_notes(memory)[2]:
        date, sep, text = line[2:].partition(" : ")
        notes.append(
            {
                "ligne": line,
                "date": date if sep and re.match(r"^\d{4}-\d\d-\d\d$", date) else "",
                "texte": text if sep and re.match(r"^\d{4}-\d\d-\d\d$", date) else line[2:],
            }
        )
    return notes


def delete_note(line):
    """Remove the first notes line identical to `line` (the exact text received from list_notes: no index, which could
    point at another note if the file changed in the meantime)."""
    if _memory_in_store():
        from . import memory_store

        found = next((m for m in memory_store.listing("user") if memory_store.note_line(m) == line), None)
        if found is None:
            raise ValueError(_t("Note introuvable."))
        memory_store.forget(found["id"], author="user", source="page")
        return {"ok": True}
    memory = read_memory("MEMOIRE.md")
    i = notes_position(memory)
    if i < 0 or not line.startswith("- "):
        raise ValueError(_t("Note introuvable."))
    lines = memory[i:].split("\n")
    if line not in lines:
        raise ValueError(_t("Note introuvable."))
    lines.remove(line)
    write_atomic(_m.MEMORY / "MEMOIRE.md", memory[:i] + "\n".join(lines))
    return {"ok": True}


def list_skills(root=None):
    """The skill sheets (skills/*.md) of the folder at work, or of `root`: project content, built by the user.

    Only the titles are read here (the content is read on demand with the « lire » tool).
    """
    folder = Path(root or _context.root()) / "skills"
    try:
        files = sorted(folder.glob("*.md"), key=lambda p: p.name)
    except OSError:
        return []
    cards = []
    for f in files:
        title = f.stem
        try:
            for text_line in f.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
                if text_line.startswith("# "):
                    title = text_line[2:].strip()
                    break
        except OSError:
            pass
        cards.append((f.name, title))
    return cards


RE_SKILL_DESC = re.compile(r"^[ÀA] lire quand\s+(.+)$", re.M)


def skill_description(name):
    """« À lire quand… »: the sentence the sheet gives about itself, so that the model knows when to open it.

    Empty when the sheet has none (the content is never copied into the prompt).
    """
    try:
        head = (_context.root() / "skills" / name).read_text(encoding="utf-8-sig", errors="ignore")[:1500]
    except OSError:
        return ""
    m = RE_SKILL_DESC.search(head)
    return " ".join(m.group(1).split())[:170].rstrip(".") if m else ""


NOTES_MARKER = "\n## Notes de l'assistant"


# the English memory template (data/en/MEMOIRE.md) has its own heading
NOTES_MARKERS = (
    NOTES_MARKER,
    "\n## Assistant notes",
)


def notes_position(text):
    """Where the assistant's notes section starts (in either language), or -1."""
    found = [i for i in (text.find(m) for m in NOTES_MARKERS) if i >= 0]
    return min(found) if found else -1


# the heading an import from another machine wrote under the notes (machines.import_memory): its lines are notes too
IMPORT_HEADING = r"## (?:Depuis|From) .+ \(\d{4}-\d\d-\d\d\)[ \t]*(?:\n|$)"
NOTES_END = re.compile(r"\n(?=#{1,6} )(?!" + IMPORT_HEADING + ")")


def split_notes(text):
    """A MEMOIRE.md text in four: what is before the notes section, its heading ('' when there is none), its « - » lines,
    and what the person wrote after them. The section ends at the next heading; a free line inside it is the person's
    too, and goes with what follows."""
    start = notes_position(text)
    if start < 0:
        return text, "", [], ""
    end_of_heading = text.find("\n", start + 1)
    if end_of_heading < 0:
        return text[:start], text[start:], [], ""
    end = NOTES_END.search(text, end_of_heading)
    section = text[end_of_heading : end.start() if end else len(text)].split("\n")
    free = "\n".join(line for line in section if not line.startswith("- ") and not re.match(IMPORT_HEADING, line))
    after = [part.strip("\n") for part in (free, text[end.start() :] if end else "")]
    return (
        text[:start],
        text[start:end_of_heading],
        [line for line in section if line.startswith("- ")],
        "\n\n".join(part for part in after if part.strip()),
    )


def join_notes(head, heading, notes, after):
    """The text of `split_notes` in one piece."""
    return head + heading + "\n" + "".join(line + "\n" for line in notes) + ("\n" + after + "\n" if after else "")


def merge_edit(base, mine, now):
    """The text a person wrote (`mine`) over `base`, with what was added or removed in the file since (`now`): the notes
    one by one, and what is around them when only one side changed it. None when both changed the same text: only the
    person can choose."""
    if now in (base, mine):
        return mine
    if mine == base:
        return now
    was, wrote, there = split_notes(base), split_notes(mine), split_notes(now)
    if wrote[1] != was[1] and was[1]:
        return None  # the notes section itself was taken away or renamed by hand
    parts = []
    for before, person, file in zip(
        (was[0].rstrip("\n"), was[3]), (wrote[0].rstrip("\n"), wrote[3]), (there[0].rstrip("\n"), there[3]), strict=True
    ):
        if person != before and file not in (before, person):
            return None
        parts.append(person if person != before else file)
    gone = {line for line in was[2] if line not in there[2]}
    notes = [line for line in wrote[2] if line not in gone]
    notes += [line for line in there[2] if line not in was[2] and line not in notes]
    heading = wrote[1] or there[1]
    if not heading:
        return parts[0]
    return join_notes(parts[0] + "\n" * bool(parts[0]), heading, notes, parts[1])


CONTEXT_LIMIT = 14000  # characters of CONTEXTE.md read back in each conversation
# what the model does NOT read in full: name -> (real size, what is read back); the page and the conversation say so,
# nothing is cut in silence
CUTS = {}


def _report_cut(name, size, reread):
    """Keep (and log once) what is cut; clear the mention when the text fits again."""
    if size <= reread:
        CUTS.pop(name, None)
        return
    if CUTS.get(name) != (size, reread):
        CUTS[name] = (size, reread)
        _m.log_event(
            f"{name} : {size} caractères, {reread} relus par le modèle à chaque conversation (le reste est coupé)"
        )


def bound_context(text, limit=CONTEXT_LIMIT):
    """CONTEXTE.md as the model reads it: the first `limite` characters, and a marker saying what is missing (the model
    then knows something is missing, and says so)."""
    _report_cut("CONTEXTE.md", len(text), limit)
    if len(text) <= limit:
        return text
    return text[:limit] + _t(
        "\n[... CONTEXTE.md coupé : {} caractères non relus (limite : {}). Si une information du projet te manque, dis-le à l'utilisateur.]"
    ).format(len(text) - limit, limit)


def _keep_the_end(text, room):
    """The last characters that fit in `place` (marker included), preceded by a marker saying how many older characters
    are not read back."""
    if len(text) <= room:
        return text
    marker = _t("[... {} caractères plus anciens non relus]\n")
    useful = max(0, room - len(marker.format(len(text))))
    return marker.format(len(text) - useful) + (text[-useful:] if useful else "")


def memory_text(memory, budget=6000):
    """What is read back of MEMOIRE.md in each conversation: the fixed parts (user decisions, limits) always, and only
    the end of the « Notes de l'assistant » section (which grows).

    Without that section, the last characters of the file. What is not read back is said by a marker (never cut in
    silence).
    """
    i = notes_position(memory)
    if i < 0:
        _report_cut("MEMOIRE.md", len(memory), budget)
        return _keep_the_end(memory, budget)
    fixed = memory[:i][: budget - 1500]
    rest = memory[i:]
    _report_cut("MEMOIRE.md", len(memory), len(fixed) + min(len(rest), budget - len(fixed)))
    return fixed + _keep_the_end(rest, budget - len(fixed))


RE_SKILL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\- ]{0,98}\.md$")


def _skill_file(name):
    if not RE_SKILL.match(str(name)):
        raise ValueError("Nom de skill invalide (lettres, chiffres, tirets, espaces, et .md).")
    folder = _context.root() / "skills"
    folder.mkdir(exist_ok=True)
    return folder / name


def read_skill(name):
    return _skill_file(name).read_text(encoding="utf-8-sig")


def write_skill(name, text, source="page"):
    """The person writes a skill (the page, or a version put back): a version after M-6 (A-2)."""
    from . import skill_versions

    if len(text) > 60000:
        raise ValueError("Texte trop long (60 000 caractères au maximum).")
    if refusal := skill_versions.secret_refusal(text):
        raise ValueError(refusal)
    f = _skill_file(name)
    before = skill_versions.text_before(f)
    write_atomic(f, text)
    skill_versions.record(f, before, text, author="user", source=source)
    return {"ok": True}


def delete_skill(name):
    from . import skill_versions

    f = _skill_file(name)
    if not f.is_file():
        raise ValueError(_t("Skill introuvable : {}").format(name))
    before = skill_versions.text_before(f)
    delete_file(f)
    # its last text stays a version: the skill can come back
    skill_versions.record(f, before, "", author="user", source="page")
    return {"ok": True}


RE_CONV = re.compile(r"^[0-9a-f]{8,16}$")


def conv_path(ident):
    if not RE_CONV.match(ident or ""):
        raise ValueError("Conversation inconnue.")
    return _m.DATA / "conversations" / (ident + ".json")


# Temporary chats: conversations that are never kept. They live here, in the memory of the running process, and nowhere else:
# not in the store (so not listed, not searched, not in a backup, not seen by anything that scans the store), not in a file.
# `{id: {"conv": the conversation, "options": its options}}`. A restart empties it; closing a chat deletes its entry.
TEMPORARY = {}
TEMPORARY_LOCK = threading.Lock()
MAX_TEMPORARY = 20
# What the model is not offered in a temporary chat: the tools that keep something beyond the conversation.
TEMPORARY_WITHOUT_TOOLS = ("memoriser", "suivi", "taches")


def is_temporary(ident):
    """True for a temporary chat that this process holds."""
    return ident in TEMPORARY


def _keep_temporary(c):
    """Updates a temporary chat in memory. A write for one that is gone (closed while an answer was still being written)
    is dropped: it must never reach the store."""
    with TEMPORARY_LOCK:
        if c["id"] in TEMPORARY:
            TEMPORARY[c["id"]]["conv"] = copy.deepcopy(c)


def conv_read(ident):
    """The stored conversation (lutin.store, ADR 0017).

    ValueError when the identifier is malformed or no conversation has it. A temporary chat is a copy of the one in memory.
    """
    conv_path(ident)  # checks the identifier
    if ident in TEMPORARY:
        with TEMPORARY_LOCK:
            if ident in TEMPORARY:
                return copy.deepcopy(TEMPORARY[ident]["conv"])
    from . import store

    c = store.read(ident)
    if c is None:
        raise ValueError(_t("Conversation introuvable."))
    return c


def conv_exists(ident):
    from . import store

    return bool(RE_CONV.match(ident or "")) and (ident in TEMPORARY or store.exists(ident))


def conv_write_as_is(c):
    """Stores the conversation without touching its date « maj » (a review of changes, a cleanup: the list order must
    not move)."""
    from . import store

    conv_path(c["id"])
    if c.get("temporaire"):
        _keep_temporary(c)
        return
    store.write(c)


INTERRUPTED_RESULT = (
    "Interrompu (arrêt ou plantage avant la fin de cet outil) : on ne sait pas si l'action a eu lieu. "
    "Ne la relance pas à l'aveugle : vérifie d'abord l'état (fichier, résultat), puis décide."
)


def unanswered_calls(conv):
    """The tool calls of the conversation that have no result: what a hard stop leaves (the call is written before the
    tool runs). Read only: `repair_conversation` writes their « interrupted » result."""
    msgs, i, missing = conv.get("messages") or [], 0, []
    while i < len(msgs):
        m = msgs[i]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            j = i + 1
            while j < len(msgs) and msgs[j].get("role") == "tool":
                j += 1
            missing += m["tool_calls"][j - i - 1 :]
            i = j
        else:
            i += 1
    return missing


def repair_conversation(conv):
    """After a hard stop, a tool call may have been left without an answer: write one, so that the conversation stays
    coherent for the model. Lutin never runs the call again (V2 F-6, ADR 0027 item 5b): the result says the action may
    have happened, and the model checks before it asks for it again."""
    msgs, i, repaired = conv["messages"], 0, 0
    while i < len(msgs):
        m = msgs[i]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            j = i + 1
            while j < len(msgs) and msgs[j].get("role") == "tool":
                j += 1
            present = j - i - 1
            if present < len(m["tool_calls"]):
                missing = [
                    {
                        "role": "tool",
                        "tool_name": (c.get("function") or {}).get("name", ""),
                        "content": INTERRUPTED_RESULT,
                    }
                    for c in m["tool_calls"][present:]
                ]
                msgs[j:j] = missing
                repaired += len(missing)
                j += len(missing)
            i = j
        else:
            i += 1
    if repaired:
        _m.log_event(
            counted("Conversation {} réparée : {} réponse(s) d'outil manquante(s).").format(conv.get("id"), repaired)
        )
    return repaired


def conv_new(temporary=False):
    """A new conversation. `temporary=True`: kept in memory only (see TEMPORARY); ValueError when too many are open."""
    ident = secrets.token_hex(4)
    c = {
        "id": ident,
        "titre": "Nouvelle conversation",
        "date": datetime.now().isoformat(timespec="seconds"),
        "messages": [],
        "resume": "",
    }
    if temporary:
        c["temporaire"] = True
        with TEMPORARY_LOCK:
            if len(TEMPORARY) >= MAX_TEMPORARY:
                raise ValueError(
                    _t("Trop de conversations temporaires ouvertes ({} au plus) : ferme-en une.").format(MAX_TEMPORARY)
                )
            TEMPORARY[ident] = {"conv": copy.deepcopy(c), "options": {}}
        return c
    conv_write(c)
    return c


def conv_write(c):
    if getattr(getattr(_m.TURN_LOCAL, "stop", None), "abandonne", False):
        # this thread runs a turn abandoned after « Arrêter »: the conversation went on without it, it must overwrite
        # nothing
        return
    # to the millisecond: two conversations written in the same second stay in order
    c["maj"] = datetime.now().isoformat(timespec="milliseconds")
    conv_path(c["id"])
    if c.get("temporaire"):  # a temporary chat: in memory only, never the store, never the work folder
        _keep_temporary(c)
        return
    from . import projects, store

    projects.ensure(str(c.get("travail") or ""))
    store.write(c)  # one transaction: a reader never sees half of it (ADR 0017)
    try:
        copy_to_work_folder(c)
    except OSError as error:
        # a copy that cannot be made (read-only folder, missing network disk) must never prevent saving the conversation
        _m.log_event(
            "Copie de la conversation {} dans le dossier de travail impossible : {!r}".format(c.get("id"), error)
        )


COPIES_FOLDER = "conversations-lutin"


def conv_markdown(c):
    """The conversation as readable Markdown: your messages, the answers; tools on one line; images and attached files
    cited by name."""
    lines = [
        "# " + (c.get("titre") or _t("Conversation sans titre")),
        "",
        "*" + str(c.get("date", ""))[:16].replace("T", " ") + "*",
        "",
    ]
    if c.get("resume"):
        lines += ["> " + _t("Résumé du début de la conversation : ") + " ".join(str(c["resume"]).split())[:600], ""]
    for m in c.get("messages", []):
        role, text = m.get("role"), (m.get("content") or "").strip()
        if role == "user":
            lines += ["## " + _t("Moi"), "", text]
            if m.get("images"):
                lines += ["", "*" + _t("{} image(s) jointe(s)").format(len(m["images"])) + "*"]
            for attachment in m.get("pieces") or []:
                lines += ["", "*" + _t("Fichier joint : {}").format(attachment.get("nom", "")) + "*"]
            lines.append("")
        elif role == "assistant":
            for call in m.get("tool_calls") or []:
                f = call.get("function") or {}
                lines += [
                    "> "
                    + _t("outil")
                    + " `"
                    + str(f.get("name", ""))
                    + "` "
                    + json.dumps(f.get("arguments", {}), ensure_ascii=False)[:160],
                    "",
                ]
            if text:
                lines += ["## Lutin", "", text, ""]
        elif role == "tool":
            lines += ["> ↳ " + (m.get("tool_name") or _t("résultat")) + " : " + " ".join(text.split())[:200], ""]
    return "\n".join(lines).rstrip() + "\n"


def copy_name(c):
    """The name of the copy of a conversation: its date, its title (the start of the first message: a key pasted there
    must not end up in the name of a file) and its id."""
    title = secret_detector.redact(c.get("titre") or "conversation")
    title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    title = re.sub(r"[^a-z0-9]+", "-", title).strip("-")[:50] or "conversation"
    return "{}-{}-{}.md".format(str(c.get("date", ""))[:10] or "sans-date", title, c["id"])


def work_folder_of(c):
    """The working folder of this conversation (its own, otherwise the current folder)."""
    from . import workspaces

    t = workspaces.by_id(_m.read_config(), c["travail"]) if c.get("travail") else None
    return Path(t["chemin"]) if t else _context.root()


def copy_to_work_folder(c):
    """If the setting is ticked: a readable (Markdown) copy of the conversation in `conversations-lutin/` of the working
    folder. Written only if it changes. Returns the path or None."""
    if not _m.settings().get("copie_conversations") or not c.get("messages"):
        return None
    folder = work_folder_of(c) / COPIES_FOLDER
    if not folder.parent.is_dir():
        return None
    from . import turn_secrets

    text = conv_markdown(turn_secrets.mask(c))  # a secret seen in a turn is never written (ADR 0037)
    f = folder / copy_name(c)
    for old_copy in folder.glob("*-" + c["id"] + ".md") if folder.is_dir() else []:
        if old_copy != f:  # the title changed: the old name goes away, the conversation has only one copy
            old_copy.unlink(missing_ok=True)
    try:
        if f.is_file() and f.read_text(encoding="utf-8") == text:
            return f
    except OSError:
        pass
    folder.mkdir(exist_ok=True)
    write_atomic(f, text)
    return f


CACHE_CONV = {}  # kept for compatibility: the list is a query of lutin.store now (ADR 0017)


def conv_list():
    """Every conversation, pinned ones first, then the most recent: one query (lutin.store)."""
    from . import store

    return store.listing()


# --------------------------------------------------------------------------- the options of each conversation
# Mode, reflection, automatic writes and commands, dry run, web, length: each conversation has its own, in a small
# separate file (donnees/options/<id>.json) so that changing an option never crosses the writing of the conversation by
# an answer in progress. The automatic approvals are FALSE by default; the model stays a common setting.
OPTIONS_CONV = (
    "mode",
    "reflexion",
    "auto_ecriture",
    "auto_commandes",
    "essai_a_blanc",
    "web",
    "num_predict",
    "mission_duree_h",
    "plan_dabord",
    "style",
    # where this conversation is answered, and by which online model ("" for what was chosen for every conversation)
    "lieu_reponses",
    "modele_en_ligne",
)
LENGTHS = (0, 512, 1024, 2048, 4096, 8192, 16384, 32768)
MISSION_DURATIONS = (1, 2, 4, 8, 12, 24, 48, 72)
OPTIONS_LOCK = threading.Lock()
RE_IDENT = re.compile(r"^[0-9a-f]{8}$")


def options_path(ident):
    if not RE_IDENT.match(str(ident or "")):
        raise ValueError("Conversation inconnue.")
    return _m.DATA / "options" / (ident + ".json")


def clean_options(raw):
    """Keep only the known options, with valid values."""
    output = {}
    if not isinstance(raw, dict):
        return output
    for k in OPTIONS_CONV:
        if k not in raw:
            continue
        v = raw[k]
        if k == "mode":
            if modes.is_valid(v):
                output[k] = v
        elif k in ("num_predict", "mission_duree_h"):
            try:
                if int(v) in (LENGTHS if k == "num_predict" else MISSION_DURATIONS):
                    output[k] = int(v)
            except (TypeError, ValueError):
                pass
        elif k == "style":
            from . import answer_style

            output[k] = answer_style.cleaned(v)
        elif k == "lieu_reponses":
            if v == "" or v in answer_place.MODES:
                output[k] = v
        elif k == "modele_en_ligne":
            if isinstance(v, str) and len(v) <= 300 and (v == "" or "|" in v):
                output[k] = v
        else:
            output[k] = bool(v)
    return output


def options_read(ident):
    try:
        options_path(ident)
    except ValueError:
        return {}
    if ident in TEMPORARY:
        return clean_options(TEMPORARY[ident]["options"])
    from . import store

    return clean_options(store.options_read(ident))


def options_write(ident, new_options):
    """Merge these options into those of the conversation (the ones not mentioned do not change). Returns the options in
    force."""
    options_path(ident)
    if ident in TEMPORARY:
        with OPTIONS_LOCK:
            current = clean_options(TEMPORARY[ident]["options"])
            current.update(clean_options(new_options))
            TEMPORARY[ident]["options"] = current
        return current
    from . import store

    with OPTIONS_LOCK:
        current = clean_options(store.options_read(ident))
        current.update(clean_options(new_options))
        store.options_write(ident, current)
    return current


def apply_options(r, ident, project=None):
    """The settings of an answer: the machine's, then the options of this conversation.

    The automatic approvals come ONLY from the conversation (false without a choice on its part). `project`: the
    project of the conversation when the caller knows it better than the store does (the first turn of a conversation
    has just chosen its work folder, which the store only keeps once the turn writes the conversation).
    """
    from . import answer_style, projects

    r = dict(r)
    # the project's preset (model, mode, window) under the conversation's own options (P-1)
    r["_project"] = projects.of_conversation_id(ident) if project is None else project
    r["_conversation"] = ident
    projects.apply_preset(r, r["_project"])
    o = options_read(ident)
    r["auto_ecriture"] = bool(o.get("auto_ecriture", False))
    r["auto_commandes"] = bool(o.get("auto_commandes", False))
    for k in ("mode", "reflexion", "essai_a_blanc", "web", "num_predict", "plan_dabord"):
        if k in o:
            r[k] = o[k]
    answer_style.apply(r, o.get("style"))
    r = answer_place.with_own(r, o)
    if is_temporary(ident):
        # a temporary chat keeps nothing beyond itself: the model is not offered what would (memory notes, progress sheet, tasks)
        r["outils_desactives"] = sorted(set(r.get("outils_desactives") or []) | set(TEMPORARY_WITHOUT_TOOLS))
    return r


def refresh_approvals(ctx):
    """A box ticked or unticked DURING an answer counts from the next tool: read the conversation options again (only if
    it has any)."""
    if ctx.get("mission") or ctx.get("identite") in ("planifié", "goal", "heartbeat"):
        return
    try:
        conv_id = ctx["conv"]["id"]
        o = options_read(conv_id)
        if o:
            ctx["auto_ecriture"], ctx["auto_commandes"] = (
                bool(o.get("auto_ecriture", False)),
                bool(o.get("auto_commandes", False)),
            )
    except (KeyError, ValueError, OSError):
        pass


def options_clean_orphans(ids):
    from . import store

    n = 0
    for ident in store.options_ids():
        if ident not in ids:
            store.options_delete(ident)
            n += 1
    return n


def conv_delete(ident):
    conv_path(ident)
    _m.cancel_scribe(ident)  # the background scribe must not rebuild the sheet of a deleted conversation
    from .agent import long_reading, second_answer

    from . import creations, research

    research.forget_conversation(ident)  # first: the one under way stops, and writes no report after the line below
    creations.forget_conversation(ident)  # its documents, pages and diagrams, those of a temporary chat too
    second_answer.cancel(
        ident
    )  # another model still answering it, and its document still being read: both hold its text
    long_reading.cancel(ident)
    with TEMPORARY_LOCK:
        if TEMPORARY.pop(ident, None) is not None:
            return  # a temporary chat left nothing anywhere else
    from . import store

    store.delete(ident)  # its options with it
    from . import progress_sheet

    progress_sheet.delete(ident)  # the progress sheet goes with the conversation
    from . import archive, embeddings, recall_cache

    recall_cache.forget_conversation(ident)  # and its passages kept for the recall
    archive.remove(ident)  # and the beginning archived by the summary
    embeddings.remove(ident)  # and its meaning-search vectors
    from . import map_jobs

    map_jobs.forget_conversation(ident)  # and what the map of its project says of it
    from . import trajectory

    trajectory.delete_for_conversation(ident)  # and the files exported for evaluation (LEARNING-015)


def conv_rename(ident, title):
    c = conv_read(ident)
    c["titre"] = title.strip()[:120]
    if ident not in TEMPORARY:
        from . import produced_files

        produced_files.follow_title(c)
    conv_write(c)
    return c


def conv_move(ident, project):
    """The conversation goes to another project: its next answers work in that folder. What was accepted for the folder it leaves is not carried
    over: its automatic approvals are off again. The map of the project it leaves forgets it; its decisions already kept stay there."""
    from . import map_jobs, workspaces

    entry = workspaces.by_id(_m.read_config(), project)
    if entry is None:
        raise LookupError(_t("Projet inconnu."))
    reason = workspaces.diagnostic(Path(entry["chemin"]))
    if reason:
        raise ValueError(reason)
    c = conv_read(ident)
    if c.get("travail") == entry["id"]:
        return c
    options_write(ident, {"auto_ecriture": False, "auto_commandes": False})
    map_jobs.forget_conversation(ident)
    c["travail"] = entry["id"]
    conv_write(c)
    return c


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CUTS)
_context.register(__name__, TEMPORARY)
