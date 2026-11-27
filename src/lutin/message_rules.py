"""Sorting rules for incoming messages (email, X...): "if the message is like this, do that".

One rule per line; the first rule that matches wins:

    de:*@banque.fr -> ignorer
    sujet:*facture* -> brouillon: Réponds que je regarde et que je reviens sous 48 h.
    ton:agressif -> ignorer
    texte:*rendez-vous* -> brouillon: Propose de me rappeler cette semaine.
    * -> brouillon

- criteria: `de:pattern`, `sujet:pattern`, `texte:pattern` (wildcards * and ?, case ignored),
  `ton:agressif|passif|neutre|amical` (the tone is judged by the model, and only when a rule asks for it), `*`
  (anything). Several criteria on one line are combined with "and", written "+": `de:*@mairie.fr + sujet:*urgent* ->
  brouillon`.
- actions: `ignorer` (nothing), `brouillon` (the model drafts a reply that the user approves), `auto` (the model replies
  alone). After ":", the instruction given to the model for this rule.
- when no rule matches, the message is ignored: nothing is ever done by default.

The text of a message is never executed or interpreted: it is only compared with the patterns and replied to.
"""

import re

from .i18n import t as _t

ACTIONS = ("ignorer", "brouillon", "auto")
TONES = ("agressif", "passif", "neutre", "amical")
CRITERIA = ("de", "sujet", "texte", "ton")
RE_LINE = re.compile(r"^(?P<criteres>.+?)\s*->\s*(?P<action>[a-zé]+)\s*(?::\s*(?P<consigne>.*))?$")


class RuleError(ValueError):
    """A rule line that is badly written or names an unknown criterion or action."""


def parse(texte):
    """Turn the text of the rules into a list of {criteres: [(name, pattern)], action, consigne, ligne}.

    Raises RuleError, with the line number, when a line is badly written. Blank lines and lines starting with "#" are
    skipped.
    """
    rules = []
    for number, raw in enumerate(str(texte or "").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = RE_LINE.match(line)
        if not match:
            raise RuleError(_t("ligne {} : « {} » (attendu : critère -> action)").format(number, line[:60]))
        action = match.group("action")
        if action not in ACTIONS:
            raise RuleError(_t("ligne {} : action « {} » inconnue (ignorer, brouillon ou auto)").format(number, action))
        criteria = []
        for piece in match.group("criteres").split("+"):
            piece = piece.strip()
            if piece == "*":
                continue
            name, _, pattern = piece.partition(":")
            name, pattern = name.strip().lower(), pattern.strip()
            if name not in CRITERIA or not pattern:
                raise RuleError(
                    _t("ligne {} : critère « {} » inconnu (de, sujet, texte, ton ou *)").format(number, piece[:40])
                )
            if name == "ton" and pattern.lower() not in TONES:
                raise RuleError(_t("ligne {} : ton « {} » inconnu ({})").format(number, pattern, ", ".join(TONES)))
            criteria.append((name, pattern.lower()))
        rules.append(
            {
                "criteres": criteria,
                "action": action,
                "consigne": (match.group("consigne") or "").strip(),
                "ligne": number,
            }
        )
    return rules


def pattern_to_regex(pattern):
    """Turn a pattern with wildcards (* = anything, ? = one character) into a regex that matches anywhere in the field.

    So "*@banque.fr" matches "Banque <contact@banque.fr>". Everything else is escaped.
    """
    return "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)


def needs_tone(rules):
    """True when at least one rule asks for the tone, so the model has to judge it."""
    return any(name == "ton" for rule in rules for name, _ in rule["criteres"])


def choose(rules, message, juger_ton=None):
    """Return the first rule that matches the message {de, sujet, texte}, or None.

    juger_ton(text) returns one of TONES. It is called at most once, and only when a rule asks for the tone. A failing
    judgement must not block the sorting: the tone is then "neutre".
    """
    tone = []

    def read_tone():
        if not tone:
            try:
                tone.append(juger_ton(message.get("texte", "")) if juger_ton else "neutre")
            except Exception:  # noqa: BLE001  (a failed judgement must not block the sorting: the tone stays "neutre")
                tone.append("neutre")
        return tone[0]

    for rule in rules:
        ok = True
        for name, pattern in rule["criteres"]:
            if name == "ton":
                ok = read_tone() == pattern
            else:
                ok = bool(re.search(pattern_to_regex(pattern), str(message.get(name, "")).lower()))
            if not ok:
                break
        if ok:
            return rule
    return None
