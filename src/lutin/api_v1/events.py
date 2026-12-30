"""The answer stream under its v1 names (API_V1.md, rule 6): the agent emits French events, renamed here, at the
boundary, field by field."""

from __future__ import annotations


# The answer stream (API_V1.md, rule 6): application/x-ndjson, one event per line, an empty line as a heartbeat. The
# agent emits French events; they are renamed here, at the boundary, field by field. A type or a field that is not in
# this table goes through unchanged: tests/test_api_v1_turns.py reads the source and fails when the agent emits one that
# the table does not know.
TASK_STATES = {"a_faire": "todo", "en_cours": "in_progress", "fait": "done"}
EVENTS = {
    "debut": ("start", {"conversation": "conversation_id"}),
    "en_file": ("queued", {"position": "position"}),
    "texte": ("text", {"texte": "text"}),
    "pensee": ("thinking", {"texte": "text"}),
    "outil": ("tool_call", {"nom": "name", "args": "arguments", "action": "action_id"}),
    "resultat": (
        "tool_result",
        {
            "nom": "name",
            "texte": "text",
            "medias": "media",
            "medias_fichiers": "media_files",
            "fichiers_joints": "attached_files",
            "category": "category",
            "action": "action_id",
            "deja_fait": "repeat_of",
        },
    ),
    "approbation": (
        "approval_request",
        {
            "id": "id",
            "titre": "title",
            "detail": "detail",
            "diff": "diff",
            "raison": "reason",
            "suspendu": "auto_approval_suspended",
            "retenir": "can_remember",
        },
    ),
    "accord_suspendu": ("auto_approval_suspended", {"raison": "reason"}),
    "accord_retabli": ("auto_approval_restored", {}),
    "choix_memoire": (
        "memory_choice",
        {"conversation": "conversation_id"},
    ),  # no longer emitted (ADR 0019); kept for a paired machine that still runs an older Lutin
    "taches": ("tasks", {"liste": "tasks"}),
    "plan": ("plan_proposal", {"etapes": "steps"}),
    "formulaire": ("form_request", {"id": "id", "titre": "title", "questions": "questions"}),
    "accord_impossible": ("approval_unavailable", {"titre": "title", "detail": "detail"}),
    "etat": ("status", {"texte": "text"}),
    # with "quiet", a "status" is sent instead (see `event`): this field never leaves under its own name
    # `advice`: the changes the person can accept with one press (lutin.lutin_guide)
    "info": ("notice", {"texte": "text", "category": "category", "quiet": "quiet", "advice": "advice"}),
    "essai": ("dry_run", {"titre": "title", "detail": "detail", "diff": "diff"}),
    "erreur": (
        "error",
        {"texte": "message", "category": "category", "refus": "details", "moteur": "details", "advice": "advice"},
    ),
    "jetons": ("tokens", {"utilise": "used", "total": "total", "reel": "measured"}),
    "vitesse": (
        "speed",
        {
            "ecriture": "write_tokens_per_s",
            "lecture": "read_tokens_per_s",
            "chargement": "load_s",
            "total": "total_s",
            "jetons": "tokens",
            "repris": "cached_tokens",
        },
    ),
    "contexte": ("context", {"id": "id", "modele": "model", "num_ctx": "window"}),
    # another engine of the person's fallback chain answers this request (RUNTIME-012)
    "fournisseur": ("provider", {"moteur": "engine", "modele": "model", "nom": "name"}),
    # the request leaves this machine (lutin.gate): its line in the outbound log, where it goes
    "envoi": ("sent", {name: name for name in ("id", "place", "service", "model", "host")}),
    "fin": ("end", {"conversation": "conversation"}),
}


def event(stored):
    """One event of the answer stream under its v1 names. Tool names and their arguments are what the model wrote: they
    are not translated (ADR 0007)."""
    known = EVENTS.get(stored.get("type")) if isinstance(stored, dict) else None
    if known is None:
        return stored
    if "quiet" in stored:
        # What the loop put right by itself: the person sees a short word on what goes on, the log has the detail.
        known_fields = {"text": stored["quiet"], "detail": stored.get("texte", "")}
        return {"type": "status", **known_fields, **({"seq": stored["seq"]} if "seq" in stored else {})}
    name, fields = known
    if name == "error":  # the shape of every v1 error, with the event's seq (V2 F-6) so that `since` counts it too
        error = {"type": name, "error": {"code": "turn_failed", "message": stored.get("texte", "")}}
        if "refus" in stored:  # the outbound gate refused: which rule, where to, which project can allow it
            error["error"].update(code="outbound_refused", details=stored["refus"])
        elif "moteur" in stored:  # the engine could not start the model: why, and what the page can offer
            error["error"].update(code="engine_start_failed", details=stored["moteur"])
        if stored.get("advice"):
            error["advice"] = stored["advice"]
        if "seq" in stored:
            error["seq"] = stored["seq"]
        return error
    translated = {"type": name}
    translated.update((fields.get(key, key), value) for key, value in stored.items() if key != "type")
    if name == "end" and isinstance(stored.get("conversation"), dict):
        translated["conversation"] = {
            "id": stored["conversation"].get("id", ""),
            "title": stored["conversation"].get("titre", ""),
        }
    if name == "tasks":
        translated["tasks"] = [
            {"text": task.get("texte", ""), "state": TASK_STATES.get(task.get("etat"), "todo")}
            for task in stored.get("liste") or []
            if isinstance(task, dict)
        ]
    return translated
