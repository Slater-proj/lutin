"""The model router: pick the right model for the request, hiding nothing.

Off by default (the "Automatic model choice" setting). When active, before each request Lutin files the request under a
profile, from OBJECTIVE SIGNALS (no model is called, so there is no delay):
  - images:    an image is attached -> the existing mechanism of the "Images" models handles it;
  - code:      code, a file extension, a programming word -> an installed "code" model;
  - reasoning: a question asking to analyse, compare, prove, or a very long request -> the biggest model that can think
               and fits the machine (or a paired machine);
  - fast:      a short question without a file or tool -> a small, quicker model.
It changes the model only for THIS request (the model setting is never modified), says which one it took and why, and
never acts on an autonomous mission. It only offers installed models (or those of a paired machine that answers), never
a model rated "too big" for the machine, and only switches when the gain is clear (a model at least 1.3 times bigger to
think, 2 times smaller to go fast).
`biggest` also serves the retry: when the model fails (empty answer, text going in circles), Lutin tries once with a
bigger model.
"""

import re

from .i18n import t as _t

RE_CODE = re.compile(
    r"```|\b(?:def|class|function|import|return|const|SELECT|CREATE TABLE|docker-compose|Dockerfile)\b|\.(?:py|js|ts|tsx|jsx|cpp|java|rs|go|sh|ps1|sql|html|css|ya?ml)\b"
    r"|\b(?:code|script|fonction|bug|programme|compil\w*|regex|sql|api|debug\w*|d[ée]bogu\w*|refactor\w*|python|javascript|typescript|powershell|bash|git|algorithme)\b",
    re.I,
)
RE_REASONING = re.compile(
    r"\b(?:pourquoi|compar\w+|analys\w+|d[ée]montr\w+|prouv\w+|calcul\w*|r[ée]sou\w+|strat[ée]gi\w+|optimis\w+|[ée]tape par [ée]tape|raisonn\w+|synth[èe]se|avantages et inconv[ée]nients|plan d[ée]taill[ée]|en d[ée]tail"
    r"|why|compare|analy[sz]e|prove|step by step|trade-?offs?)\b",
    re.I,
)
RE_ACTION = re.compile(
    r"\b(?:fichiers?|dossiers?|lis|[ée]cris|cr[ée]e|cherche|recherche|web|internet|installe|lance|ex[ée]cute|supprime|modifie|ouvre|t[ée]l[ée]charge)\b",
    re.I,
)
RE_PARAMETERS = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)b\b", re.I)
# A model at least 1.3 times bigger to be worth a change.
REASONING_GAIN = 1.3
# A model at least 2 times smaller to be worth a change.
FAST_GAIN = 2.0
# Characters: a request this long calls for thinking.
LONG_REQUEST = 700
SHORT_REQUEST = 140


def classify(demande, images=False):
    """(profile, reason) from the request. Profile: images, code, raisonnement, rapide or defaut (nothing to change)."""
    text = str(demande or "").strip()
    if images:
        return "images", _t("une image est jointe")
    if RE_CODE.search(text):
        return "code", _t("du code ou une tâche de programmation")
    if RE_REASONING.search(text) or len(text) >= LONG_REQUEST:
        return "raisonnement", _t("une demande qui demande de réfléchir (analyser, comparer, une longue explication)")
    if 0 < len(text) <= SHORT_REQUEST and not RE_ACTION.search(text):
        return "rapide", _t("une question courte, sans fichier ni outil")
    return "defaut", ""


def size_gb(modele, catalogue):
    """Approximate room of the model (GB): the catalogue's, otherwise from the parameter count in its name.

    In 4 bits, about 0.6 GB per billion. None if unknown.
    """
    for m in catalogue:
        if m.get("id") == modele:
            return float(m.get("go") or 0) or None
    p = RE_PARAMETERS.search(str(modele))
    return round(float(p.group(1)) * 0.6, 1) if p else None


def _info(model, catalogue):
    return next((m for m in catalogue if m.get("id") == model), None)


def _can_reason(model, catalogue):
    m = _info(model, catalogue)
    return bool(m) and "reflexion" in (m.get("capacites") or ())


def _knows_tools(model, catalogue):
    m = _info(model, catalogue)
    return bool(m) and "outils" in (m.get("capacites") or ())


def _usable_remote(remotes):
    """[(model, machine_id, machine_name)] of the paired machines that answer."""
    usable = []
    for remote in remotes or []:
        if remote.get("etat") == "operationnel":
            usable += [(n, remote["id"], remote.get("nom", "")) for n in remote.get("modeles", [])]
    return usable


def biggest(courant, installes, catalogue, trop_gros=(), distants=None, exiger_reflexion=True):
    """The biggest usable model, at least REASONING_GAIN times bigger than `courant`, or None.

    Returns {modele, machine, machine_nom}. Catalogue models that can think are preferred; a model of a paired machine
    is kept only if it is also known as capable (by its catalogue entry or its size).
    """
    current = size_gb(courant, catalogue)
    candidates = []
    for name in installes:
        if (
            name == courant
            or name in trop_gros
            or (exiger_reflexion and not _can_reason(name, catalogue))
            or not _knows_tools(name, catalogue)
        ):
            continue
        size = size_gb(name, catalogue)
        if size:
            candidates.append((size, name, "", ""))
    for name, machine_id, machine_name in _usable_remote(distants):
        size = size_gb(name, catalogue)
        if size:
            candidates.append((size, name, machine_id, machine_name))
    candidates = [c for c in candidates if c[0] and (current is None or c[0] >= current * REASONING_GAIN)]
    if not candidates:
        return None
    _, name, machine_id, machine_name = max(candidates)
    return {"modele": name, "machine": machine_id, "machine_nom": machine_name}


def choose(demande, installes, courant, catalogue, images=False, trop_gros=(), distants=None):
    """The model to use for THIS request, or None to keep the current one.

    Returns {modele, machine, machine_nom, profil, raison}.
    """
    profile, reason = classify(demande, images)
    if profile in ("defaut", "images") or (len(installes) < 2 and not distants):
        return None
    current = size_gb(courant, catalogue)
    if profile == "code":
        coders = [
            (size_gb(n, catalogue) or 0, n)
            for n in installes
            if n != courant
            and n not in trop_gros
            and (_info(n, catalogue) or {}).get("role") == "code"
            and _knows_tools(n, catalogue)
        ]
        if not coders or (_info(courant, catalogue) or {}).get("role") == "code":
            return None
        return {"modele": max(coders)[1], "machine": "", "machine_nom": "", "profil": profile, "raison": reason}
    if profile == "raisonnement":
        choice = biggest(courant, installes, catalogue, trop_gros, distants)
        return dict(choice, profil=profile, raison=reason) if choice else None
    if profile == "rapide":
        if current is None:
            return None  # model unknown to the catalogue: do not "downgrade" it blindly
        small = [
            (size_gb(n, catalogue) or 99, n)
            for n in installes
            if n != courant
            and n not in trop_gros
            and (_info(n, catalogue) or {}).get("role") == "rapide"
            and _knows_tools(n, catalogue)
        ]
        small = [s for s in small if s[0] * FAST_GAIN <= current]
        if not small:
            return None
        return {"modele": min(small)[1], "machine": "", "machine_nom": "", "profil": profile, "raison": reason}
    return None
