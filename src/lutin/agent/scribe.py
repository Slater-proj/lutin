"""The scribe: the side request that fills the progress sheet of a long conversation (ADR 0019), run during a turn or
in the background between turns."""

from .. import engine_capabilities
from .. import gate
from .. import progress_sheet
from ..i18n import t as _t
import json
import threading
import urllib.request
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import auxiliary_models
from .engine import side_choices
from .. import app_context as _context


def answer_memory_choice(ident, choice):
    """The page's old answer to the "sheet or summary?" question.

    The question is no longer asked (ADR 0019): a known choice gets "no question pending" (False), an unknown one an
    error, as before.
    """
    if choice not in ("resume", "fichier"):
        raise ValueError(_t("Mémoire des longues conversations inconnue (resume ou fichier)."))
    return False


# The scribe runs about every third answer (six messages).
SCRIBE_MESSAGES = 6
# Lines added at most per section and per pass: a talkative model cannot flood the sheet.
SCRIBE_MAX_ADDITIONS = 4
# The shape of the scribe's answer (ADR 0019, decision 4), sent as "format" to the engines that constrain the output:
# each key, a list of sentences, no more than what _scribe_apply keeps. An empty or unreadable answer changes nothing,
# as before.
SCHEMA_SCRIBE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["objectif", "plan", "etape", "decisions", "fait", "ouvert", "resolu"],
    "properties": {
        key: {"type": "array", "items": {"type": "string"}, "maxItems": maximum}
        for key, maximum in (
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


# Tokens the scribe writes at most in one call: seven short lists (the schema bounds their length, not their sentences);
# a model that goes round in circles inside a string would otherwise run to the 300 s timeout. A cut answer is not JSON:
# the batch is read again at the next pass.
SCRIBE_TOKENS = 1500
# Characters of exchanges given to the scribe in one call.
SCRIBE_BATCH = 7000
# Calls at most per pass (normal turn); a requested pruning (/compact) makes more: nothing must disappear without
# having gone through the sheet.
SCRIBE_MAX_BATCHES = 3
SCRIBE_MAX_BATCHES_FORCED = 8


def unread_messages(conv, end=None):
    """The messages (rank, message) the scribe has not read yet, before rank `end`.

    Text only (no tools, no system blocks such as "[Résumé").
    """
    msgs = conv["messages"]
    already = int(conv.get("scribe_a") or 0)
    if already > len(msgs):
        already = 0
    end = len(msgs) if end is None else min(end, len(msgs))
    return [
        (i, m)
        for i, m in enumerate(msgs[:end])
        if i >= already
        and m.get("role") in ("user", "assistant")
        and (m.get("content") or "").strip()
        and not str(m["content"]).startswith("[")
    ]


def scribe(conv, r, emit=None, up_to=None, force=False, job=None):
    """Update the sheet from the latest exchanges, through short and SEPARATE calls to the model.

    The sheet no longer depends on the goodwill of the answering model (it often forgets the "suivi" tool).
    The instructions are checked (known keys, short lines, no duplicate, no decision removed). Returns the number of
    lines written; 0 if nothing to do or if the call failed.
    The exchanges are read in batches: nothing is skipped when there are many (the rank read only advances by what
    was really read).
    up_to: do not read beyond this rank; force: even a single message is read (before a requested pruning, where
    everything that goes out must have gone through the sheet).
    job: the scribe runs outside the turn (start_scribe); each batch is kept only if it is not cancelled and the
    conversation did not change meanwhile, and the rank read is written into the saved conversation (_keep_batch).
    """
    ident = conv.get("id")
    new_messages = unread_messages(conv, up_to)
    if len(new_messages) < (1 if force else SCRIBE_MESSAGES):
        return 0
    if emit:
        emit({"type": "etat", "texte": _t("Mise à jour de la fiche de suivi…")})
    batches, current, size = [], [], 0
    for i, m in new_messages:
        line = "[{}] {}".format("moi" if m["role"] == "user" else "assistant", " ".join(m["content"].split())[:900])
        if current and size + len(line) > SCRIBE_BATCH:
            batches.append(current)
            current, size = [], 0
        current.append((i, line))
        size += len(line) + 1
    batches.append(current)
    total, all_read = 0, True
    for batch in batches[: SCRIBE_MAX_BATCHES_FORCED if force else SCRIBE_MAX_BATCHES]:
        ops = _scribe_call(r, ident, "\n".join(line for _, line in batch))
        if ops is None:
            all_read = False
            break
        if job is None:
            total += _scribe_apply(ident, ops)
            conv["scribe_a"] = batch[-1][0] + 1
        else:
            n = _keep_batch(conv, job, ops, batch[-1][0] + 1)
            if n is None:
                # Cancelled: what is not read will be at the next pass.
                return total
            total += n
    else:
        all_read = len(batches) <= (SCRIBE_MAX_BATCHES_FORCED if force else SCRIBE_MAX_BATCHES)
    # Everything to read was read: the messages without text that follow (tools) have nothing to contribute.
    if all_read:
        rank = (
            len(conv["messages"])
            if up_to is None
            else max(int(conv.get("scribe_a") or 0), min(up_to, len(conv["messages"])))
        )
        if job is None:
            conv["scribe_a"] = rank
        else:
            _keep_batch(conv, job, None, rank)
    return total


# Conversation -> {"annule": Event, "fil": Thread}: the scribe working outside the turn (ADR 0019, decision 3).
SCRIBES = {}
# Held to keep a batch and to cancel: once cancel_scribe has returned, that scribe writes nothing more.
SCRIBE_LOCK = threading.Lock()


def _signature(conv, rank):
    return [(m.get("role"), m.get("content")) for m in (conv.get("messages") or [])[:rank]]


def _keep_batch(conv, job, ops, rank):
    """Scribe outside the turn: under SCRIBE_LOCK, keep what it read and write the rank read into the SAVED conversation.

    `ops` are the instructions (None to only advance). The saved conversation is re-read at that moment and the rest
    is left untouched. Nothing is kept if a request cancelled it, if the conversation is gone, or if the messages read
    are no longer the same (a pruning, an edit): None is returned then. Otherwise the number of lines written.
    """
    with SCRIBE_LOCK:
        if job["annule"].is_set():
            return None
        try:
            saved = _m.conv_read(conv["id"])
        except ValueError:
            job["annule"].set()
            return None
        if _signature(saved, rank) != _signature(conv, rank):
            job["annule"].set()
            return None
        n = _scribe_apply(conv["id"], ops) if ops else 0
        saved["scribe_a"] = conv["scribe_a"] = rank
        # The conversation list does not move for an updated sheet.
        _m.conv_write_as_is(saved)
        return n


def cancel_scribe(ident):
    """A new request arrives (or /compact, or the conversation is deleted): this conversation's scribe writes nothing
    more.

    Its model call ends in its thread with nobody waiting for it, its result is thrown away, and what it did not read
    will be at its next pass.
    """
    with SCRIBE_LOCK:
        job = SCRIBES.get(str(ident))
        if job:
            job["annule"].set()


def wait_scribe(ident, timeout=30):
    """Wait for this conversation's scribe to finish (tests, which read the sheet right after an answer).

    True if it is no longer running.
    """
    job = SCRIBES.get(str(ident))
    if job:
        job["fil"].join(timeout)
        return not job["fil"].is_alive()
    return True


def start_scribe(ident, r):
    """The scribe outside the turn (ADR 0019, decision 3): the answer is over, the sheet updates while the person reads.

    Only one per conversation: if the previous one (cancelled) is still finishing its call, this one waits for the
    next pass. Returns the thread started, or None.
    """
    ident = str(ident)
    with SCRIBE_LOCK:
        previous = SCRIBES.get(ident)
        if previous and previous["fil"].is_alive():
            return None
        job = {"annule": threading.Event()}
        job["fil"] = threading.Thread(
            target=_background_scribe, args=(ident, dict(r), job), name="scribe-" + ident, daemon=True
        )
        SCRIBES[ident] = job
    job["fil"].start()
    return job["fil"]


def _background_scribe(ident, r, job):
    try:
        if not job["annule"].is_set():
            scribe(_m.conv_read(ident), r, job=job)
    except (OSError, ValueError) as error:
        _m.log_event(f"Scribe : fiche non mise à jour (conversation {ident}) : {error!r}")
    finally:
        with SCRIBE_LOCK:
            if SCRIBES.get(ident) is job:
                SCRIBES.pop(ident, None)


def _scribe_call(r, ident, exchange):
    """One call to the model for a batch of exchanges: its instructions (a dictionary), or None if the call failed
    (the batch will be re-read at the next pass)."""
    sections = progress_sheet.read(ident)
    instruction = (
        "Tu tiens la fiche de suivi d'une conversation. On te donne la fiche actuelle et les derniers échanges. Réponds en JSON avec ces clés (listes de phrases courtes, 150 caractères au plus) : "
        "objectif (seulement si le but a changé ou vient d'être dit), plan (seulement si un plan vient d'être décidé ou modifié), etape (l'étape en cours maintenant), decisions (NOUVELLES décisions prises), "
        "fait (ce qui vient d'être terminé), ouvert (NOUVELLES questions restées sans réponse), resolu (questions de la fiche qui ont maintenant une réponse, recopiées telles quelles). "
        "N'invente rien : ne note que ce qui est dit dans les échanges. Liste vide si rien à ajouter."
    )
    # The auxiliary model of the compression function first, the main model when it cannot answer (PROVIDER-003).
    choices = side_choices(r, auxiliary_models.COMPRESSION)
    for index, choice in enumerate(choices):
        try:
            ops = _scribe_attempt(r, ident, instruction, sections, exchange, choice)
        except (urllib.error.URLError, OSError, ValueError) as error:
            if index == len(choices) - 1:
                _m.log_event(f"Scribe : fiche non mise à jour (conversation {ident}) : {error!r}")
                return None
            _m.log_event(
                f"Scribe : le modèle annexe « {choice.model} » ne répond pas ({error!r}), le principal le remplace."
            )
        else:
            break
    return ops if isinstance(ops, dict) else {}


def _scribe_attempt(r, ident, instruction, sections, exchange, choice):
    """One try with one candidate (engine and model): the instructions it answered, as a value read from its JSON."""
    engine = choice.engine
    origin = gate.of_settings(dict(r, _conversation=str(ident)), auxiliary_models.COMPRESSION)
    # Ollama and llama.cpp constrain the output with a schema (ADR 0019, decision 4).
    schema = engine_capabilities.of(engine).grammar == engine_capabilities.YES
    scribe_body = {
        "model": choice.model,
        "stream": False,
        "think": False,
        "format": SCHEMA_SCRIBE if schema else "json",
        "options": _m.model_options(r, 0.1, num_predict=SCRIBE_TOKENS),
        "messages": [
            {"role": "system", "content": instruction},
            {
                "role": "user",
                "content": "FICHE ACTUELLE :\n"
                + progress_sheet.serialize(ident, sections)
                + "\n\nDERNIERS ÉCHANGES :\n"
                + exchange,
            },
        ],
    }
    # Shown in the page's status bar.
    with _m.background_task("fiche:" + str(ident), _t("Mise à jour de la fiche de suivi")):
        try:
            reply = gate.chat(engine, scribe_body, 300, origin)
        except urllib.error.HTTPError:
            if not schema:
                raise
            # An engine that refuses the schema (old Ollama, compatible server): free JSON, as before.
            reply = gate.chat(engine, dict(scribe_body, format="json"), 300, origin)
    return json.loads((reply.get("message", {}).get("content") or "{}").strip() or "{}")


def _scribe_apply(ident, ops):
    """The scribe's instructions applied to the sheet, checked; returns the number of lines written."""
    sections = progress_sheet.read(ident)

    def lines(key):
        v = ops.get(key)
        v = v if isinstance(v, list) else ([v] if v else [])
        return [x for x in (progress_sheet.clean_line(str(i)) for i in v if i) if x]

    n = 0
    try:
        # Replaced only if the model has something to say.
        for key in ("objectif", "plan", "etape"):
            new = lines(key)[: REPLACED_LINES.get(key, 3)]
            if new and new != sections[key]:
                progress_sheet.modify(ident, key, "\n".join(new), "remplacer")
                n += len(new)
        # Added without duplicates.
        for key in ("decisions", "fait", "ouvert"):
            existing = {x.lower() for x in sections[key]}
            fresh = [x for x in lines(key) if x.lower() not in existing][:SCRIBE_MAX_ADDITIONS]
            if fresh:
                progress_sheet.modify(ident, key, "\n".join(fresh), "ajouter")
                n += len(fresh)
        # An open question is removed only if the model really copies it (never a decision).
        for question in lines("resolu")[:SCRIBE_MAX_ADDITIONS]:
            if len(question) >= 12 and any(question.lower() in x.lower() for x in sections["ouvert"]):
                progress_sheet.modify(ident, "ouvert", question, "retirer")
    except (ValueError, _m.ToolError) as error:
        _m.log_event(f"Scribe : consigne refusée (conversation {ident}) : {error!r}")
    return n


REPLACED_LINES = {"objectif": 3, "plan": 12, "etape": 3}

# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, SCRIBES)
