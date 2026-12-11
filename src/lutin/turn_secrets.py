"""A secret seen in a turn: used by the model, never stored, reported to the person (ADR 0037, 2.2 step 1b).

When a tool's result or the person's message holds a secret, `note` holds its values for the turn
(`secret_detector.hold`) and gives the line that tells the person. The turn keeps the real value in the conversation it
holds in memory, so the model can use it in this turn. Every writer of a conversation's text (the store, the copy in
the work folder, the archive, the progress sheet) writes `mask(...)` of it: each secret, by its shape or as a bare copy
of a value held or found in the same object, becomes `[clé masquée : <kind>]`. The turn releases its values when it ends
(`agent/turn.turn`).
"""

from . import secret_detector
from .i18n import t as _t

# The field of a stored message that keeps the line shown to the person (`alerte_secret`, like the other French keys
# of the stored format).
FIELD = "alerte_secret"
# A string shorter than this cannot hold a secret the detector finds (its shortest shapes are longer).
_SHORTEST = 8


def label(kind):
    """The words the person reads for a kind of the detector."""
    labels = {
        "private key": _t("clé privée"),
        "anthropic key": _t("clé Anthropic"),
        "openai key": _t("clé OpenAI"),
        "github token": _t("jeton GitHub"),
        "gitlab token": _t("jeton GitLab"),
        "slack token": _t("jeton Slack"),
        "slack webhook": _t("webhook Slack"),
        "aws access key": _t("clé AWS"),
        "google key": _t("clé Google"),
        "stripe key": _t("clé Stripe"),
        "hugging face token": _t("jeton Hugging Face"),
        "npm token": _t("jeton npm"),
        "pypi token": _t("jeton PyPI"),
        "tavily key": _t("clé Tavily"),
        "perplexity key": _t("clé Perplexity"),
        "groq key": _t("clé Groq"),
        "telegram bot token": _t("jeton de bot Telegram"),
        "discord webhook": _t("webhook Discord"),
        "json web token": _t("jeton JWT"),
        "password in an address": _t("mot de passe dans une adresse"),
        "password": _t("mot de passe"),
        "authorization header": _t("en-tête d'autorisation"),
        "secret value": _t("valeur secrète"),
    }
    return labels.get(kind) or _t("donnée secrète")


def mark(kind):
    """What the saved text keeps in place of a secret: its kind, never its value."""
    return _t("[clé masquée : {}]").format(label(kind))


def instruction():
    """Told to the model, in the request only, after a message or a result of this turn that holds a secret."""
    return _t(
        "Lutin : ce qui ressemble à un secret ici sert seulement à l'action demandée dans ce tour. Ne l'écris jamais dans ta réponse, une note, un nom de fichier ou un résumé : désigne-le par son type."
    )


def _strings(value, out):
    if isinstance(value, str):
        if len(value) >= _SHORTEST:
            out.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            _strings(item, out)
    elif isinstance(value, list | tuple):
        for item in value:
            _strings(item, out)


def _mask_text(text, values):
    findings = secret_detector.find(text, extra=values)
    if not findings:
        return text
    parts, last = [], 0
    for finding in findings:
        parts += [text[last : finding.start], mark(finding.kind)]
        last = finding.end
    parts.append(text[last:])
    return "".join(parts)


def _masked(value, values):
    if isinstance(value, str):
        return _mask_text(value, values) if len(value) >= _SHORTEST else value
    if isinstance(value, dict):
        return {key: _masked(item, values) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_masked(item, values) for item in value]
    return value


def mask(value):
    """`value` (a conversation, a list of messages, a text) as it may be written: a new object, the given one unchanged.

    Two passes: the values of the secrets found anywhere in it are gathered first, so that a bare copy of one (an answer
    that repeats the key read by a tool) is masked with it, even when the turn no longer holds it."""
    texts = []
    _strings(value, texts)
    values = {}
    for text in texts:
        for finding in secret_detector.find(text):
            secret = text[finding.start : finding.end]
            if len(secret) >= secret_detector.HELD_MIN:
                values.setdefault(secret, finding.kind)
    return _masked(value, values)


def source_of(name, args):
    """Where the secret was read, for the person: the tool and its target (a path, a command, an address), redacted."""
    target = ""
    if isinstance(args, dict):
        for key in ("chemin", "commande", "url", "requete", "chemins", "id", "ids"):
            if args.get(key):
                target = args[key] if isinstance(args[key], str) else ", ".join(map(str, args[key]))
                break
    target = " ".join(mask(target).split())
    if len(target) > 80:
        target = target[:79] + "…"
    return name + (" · " + target if target else "")


def note(owner, text, source):
    """Hold the values of the secrets of `text` for the turn of `owner`; the line that tells the person, or ''."""
    secret_detector.hold(owner, text)
    kinds = []
    for finding in secret_detector.find(text):
        if finding.kind not in kinds:
            kinds.append(finding.kind)
    if not kinds:
        return ""
    return _t(
        "🔑 {} contient ce qui ressemble à : {}. Utilisé pour ce tour seulement, jamais enregistré (la conversation garde « [clé masquée] »)."
    ).format(source, ", ".join(label(kind) for kind in kinds))
