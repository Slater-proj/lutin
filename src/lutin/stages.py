"""The fixed stages of a turn (V2 OBS-005): a name for each place of the runtime an event comes from.

The runtime of a turn is a fixed sequence, not a chain of hooks anyone can add to (decision C-07): the request is taken,
the context is prepared, the model answers, what acts is decided, a tool runs, and the turn closes. Each event belongs to
one of these stages, by its type, and carries the name in its envelope (`events.Envelope.stage`). Two traces of the same
kind of turn can then be compared stage by stage, whatever the wording of their events.

The stage is a property of the event type, so it is not stored: reading a stored event gives it back the same way
(`of`). The stream the page reads does not carry it. This module imports nothing of Lutin: the events, the traces, the
replay and the metrics read it.

- `accept`: the request is taken (`debut`, `en_file`): validation, the queue.
- `prepare`: the context for the model and the model's loading (`contexte`, `etat`, `choix_memoire`): budget, memory.
- `model`: a call to the engine (`texte`, `pensee`, `reflexion`, `jetons`, `vitesse`, `fournisseur`): timeout, retry,
  fallback.
- `security`: what decides whether something may act (`essai`, `approbation`, `accord_*`): command safety, approval.
- `tool`: a tool runs (`outil`, `resultat`).
- `plan`: the task list and the plan the person approves (`taches`, `plan`).
- `notice`: something said to the person on the side (`info`).
- `failure`: an error ended or hurt the turn (`erreur`); its `category` says which kind.
- `close`: the turn ends (`fin`).
"""

ACCEPT, PREPARE, MODEL, SECURITY, TOOL, PLAN, NOTICE, FAILURE, CLOSE = (
    "accept",
    "prepare",
    "model",
    "security",
    "tool",
    "plan",
    "notice",
    "failure",
    "close",
)
# In the order a turn goes through them; a new stage is added at the end of its place, never renamed.
STAGES = (ACCEPT, PREPARE, MODEL, SECURITY, TOOL, PLAN, NOTICE, FAILURE, CLOSE)

BY_TYPE = {
    "debut": ACCEPT,
    "en_file": ACCEPT,
    "contexte": PREPARE,
    "etat": PREPARE,
    "choix_memoire": PREPARE,
    "texte": MODEL,
    "pensee": MODEL,
    "reflexion": MODEL,
    "jetons": MODEL,
    "vitesse": MODEL,
    "fournisseur": MODEL,
    "envoi": MODEL,  # the request leaves this machine (lutin.gate)
    "essai": SECURITY,
    "approbation": SECURITY,
    "accord_suspendu": SECURITY,
    "accord_retabli": SECURITY,
    "accord_impossible": SECURITY,
    "outil": TOOL,
    "resultat": TOOL,
    "taches": PLAN,
    "plan": PLAN,
    "formulaire": PLAN,  # the model put a form to the person (lutin.forms): the turn ends, like a proposed plan
    "info": NOTICE,
    "erreur": FAILURE,
    "fin": CLOSE,
}


def of(event_type):
    """The stage of an event type ("" for a type this version does not know: a client ignores it)."""
    return BY_TYPE.get(event_type, "")
