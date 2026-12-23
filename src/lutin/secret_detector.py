"""One secrets detector shared by everything that keeps text (V2 F-8, SECURITY-008, SECURITY-010, ADR 0023, ADR 0027).

Traces with content (F-6) redact what it finds, durable memory (P-2) and proposals (phase 4) refuse it at write time,
the skill scanner reports it. It finds secrets by their shape, never by guessing at randomness alone: a commit hash, a
UUID or a long word is ordinary text. What it recognises:

- access keys whose prefix names their provider (OpenAI, Anthropic, GitHub, GitLab, Slack, AWS, Google, Stripe,
  Hugging Face, npm, PyPI, Tavily and others);
- private keys in PEM or OpenSSH form;
- JSON Web Tokens;
- addresses that carry a password (`postgres://user:pass@host`) and connection strings with `Password=`;
- `Authorization: Bearer ...` and `Basic ...` headers;
- an assignment of a value to a name that says it is secret (`password = ...`, `"api_key": "..."`, `TOKEN=...`),
  when the value is not a placeholder (`<your key>`, `${TOKEN}`, `xxxx`, `changeme`).

`find` gives the places, `redact` replaces them, `contains` answers yes or no.

One piece of state (ADR 0037): the values of the secrets a turn in progress has seen (`hold`, `release`). While a turn
holds them, `find` also finds their bare copies (« the key is Zq8v… »), whose shape is gone: every writer that redacts
or refuses through this detector then also catches a value the model copied. They live in memory only.
"""

import re
import threading
from dataclasses import dataclass

from . import app_context as _context

# The text that replaces a secret: it says what was there, never what it was.
MARK = "[secret removed: {}]"


@dataclass(frozen=True)
class Finding:
    kind: str
    start: int
    end: int


_KEYS = [
    ("private key", r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|\Z)"),
    ("anthropic key", r"\bsk-ant-[A-Za-z0-9_\-]{20,}"),
    ("openai key", r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}"),
    ("github token", r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"),
    ("gitlab token", r"\bglpat-[A-Za-z0-9_\-]{20,}"),
    ("slack token", r"\bxox[abposr]-[A-Za-z0-9\-]{10,}"),
    ("slack webhook", r"https://hooks\.slack\.com/services/[A-Za-z0-9/]{20,}"),
    ("aws access key", r"\b(?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}\b"),
    ("google key", r"\bAIza[A-Za-z0-9_\-]{35}"),
    ("stripe key", r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}"),
    ("hugging face token", r"\bhf_[A-Za-z0-9]{30,}"),
    ("npm token", r"\bnpm_[A-Za-z0-9]{36}\b"),
    ("pypi token", r"\bpypi-AgE[A-Za-z0-9_\-]{50,}"),
    ("tavily key", r"\btvly-[A-Za-z0-9_\-]{20,}"),
    ("perplexity key", r"\bpplx-[A-Za-z0-9]{32,}"),
    ("groq key", r"\bgsk_[A-Za-z0-9]{40,}"),
    ("telegram bot token", r"\b\d{8,10}:AA[A-Za-z0-9_\-]{33}\b"),
    ("discord webhook", r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_\-]{30,}"),
    ("json web token", r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
]  # fmt: skip
# A literal that every match of a kind holds: its pattern runs only on a text that holds one, so a page of ordinary text
# is not scanned once per kind (ADR 0037: the conversation is masked at every save). A kind missing here always runs.
_MARKERS = {
    "private key": ("PRIVATE KEY",),
    "anthropic key": ("sk-ant-",),
    "openai key": ("sk-",),
    "github token": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"),
    "gitlab token": ("glpat-",),
    "slack token": ("xox",),
    "slack webhook": ("hooks.slack.com",),
    "aws access key": ("AKIA", "ASIA", "ABIA", "ACCA"),
    "google key": ("AIza",),
    "stripe key": ("_live_", "_test_"),
    "hugging face token": ("hf_",),
    "npm token": ("npm_",),
    "pypi token": ("pypi-AgE",),
    "tavily key": ("tvly-",),
    "perplexity key": ("pplx-",),
    "groq key": ("gsk_",),
    "telegram bot token": (":AA",),
    "discord webhook": ("discord",),
    "json web token": ("eyJ",),
}
_KEY_PATTERNS = [(kind, re.compile(pattern), _MARKERS.get(kind, ())) for kind, pattern in _KEYS]
# The same for the patterns that ignore case, looked for in the case-folded text (`casefold` folds what `re.I` folds:
# « ſ » and « s », the Kelvin sign and « k »).
_CONN_MARKERS = ("password", "pwd")
_NAME_MARKERS = ("pass", "secret", "token", "api", "access", "private", "credential")

# scheme://user:password@host — the password part only is the secret, but the whole credential is removed.
_URL_PASSWORD = re.compile(r"\b[a-z][a-z0-9+.\-]{1,20}://[^\s:/@'\"<>]{0,128}:([^\s@/'\"<>]{1,256})@[^\s/'\"<>]+", re.I)
# ADO / ODBC connection strings: Password=...; Pwd=...
_CONN_PASSWORD = re.compile(
    r"(?i);\s*(?:password|pwd)\s*=\s*(?!['\"]?\s*[;'\"]|\s*$)([^;'\"\s]{1,256}|'[^']{1,256}'|\"[^\"]{1,256}\")"
)
_AUTH_HEADER = re.compile(r"(?i)\bauthorization\s*[:=]\s*['\"]?(?:bearer|basic|token)\s+([A-Za-z0-9._~+/=\-]{12,})")
_BEARER = re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/\-]{24,}={0,2})")

# name = value, name: value, "name": "value", NAME=value — where the name says the value is secret.
_SECRET_NAME = (
    r"(?:[A-Za-z0-9]*[_\-.])?(?:password|passwd|passphrase|secret|token|api[_\-]?key|apikey|access[_\-]?key|"
    r"private[_\-]?key|client[_\-]?secret|auth[_\-]?token|credentials?)(?:[_\-.][A-Za-z0-9]*)?"
)
_ASSIGNMENT = re.compile(
    r"(?i)(?<![A-Za-z0-9])['\"]?(" + _SECRET_NAME + r")['\"]?\s*(?::=|=|:)\s*"
    r"(\"[^\"\n]{6,512}\"|'[^'\n]{6,512}'|[^\s'\",;}{)(\]]{6,512})"
)

_PLACEHOLDER = re.compile(
    r"(?ix)^(?:"
    r"<[^>]*>|\$\{[^}]*\}|\$[A-Z_][A-Z0-9_]*|%[A-Z_][A-Z0-9_]*%|\{\{[^}]*\}\}|"
    r"x{4,}|\*{3,}|\.{3,}|-+|"
    r"(?:your|my|the|an?)[_\-\s]?\w*|changeme|change[_\-]me|placeholder|example\w*|dummy|redacted|none|null|"
    r"true|false|undefined|required|optional|secret|password|token|string|str|os\.environ.*|getenv.*|env\..*|"
    r"\[secret[^\]]*\]"
    r")$"
)


def _value(text):
    return text[1:-1] if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"" else text


def _plausible(value):
    """A value worth calling a secret: not a placeholder, not a word of the sentence, not a call or a variable read."""
    value = _value(value).strip()
    if len(value) < 6 or _PLACEHOLDER.match(value):
        return False
    if re.search(r"\s", value):
        # words with spaces between them: a sentence or a hint, not a key
        return False
    if re.fullmatch(r"[a-z]+", value) and len(value) < 16:
        # a lowercase word: « the password is required », « token: budget »
        return False
    # a call or a variable read: `config.get("api_key")`, `os.environ["TOKEN"]`
    return not (re.search(r"[()\[\]]", value) or value.startswith(("self.", "config.", "settings.", "args.", "os.")))


# The values held by the turns in progress: owner (a conversation) -> {value: kind}. A value shorter than this is never
# held: its bare copies would be ordinary words.
HELD_MIN = 6
_HELD = {}
_HELD_LOCK = threading.Lock()
_HELD_TOTAL = [0]


def _shapes(text):
    """The secrets of `text` found by their shape alone."""
    found = []
    for kind, pattern, markers in _KEY_PATTERNS:
        if markers and not any(marker in text for marker in markers):
            continue
        found += [Finding(kind, m.start(), m.end()) for m in pattern.finditer(text)]
    folded = text.casefold()
    for m in _URL_PASSWORD.finditer(text) if "://" in text else ():
        if not _PLACEHOLDER.match(m.group(1)):
            found.append(Finding("password in an address", m.start(1), m.end(1)))
    for m in _CONN_PASSWORD.finditer(text) if any(marker in folded for marker in _CONN_MARKERS) else ():
        if _plausible(m.group(1)):
            found.append(Finding("password", m.start(1), m.end(1)))
    for marker, pattern in (("authorization", _AUTH_HEADER), ("bearer", _BEARER)):
        if marker in folded:
            found += [Finding("authorization header", m.start(1), m.end(1)) for m in pattern.finditer(text)]
    for m in _ASSIGNMENT.finditer(text) if any(marker in folded for marker in _NAME_MARKERS) else ():
        if _plausible(m.group(2)):
            start, end = m.start(2), m.end(2)
            if text[start] in "'\"":
                start, end = start + 1, end - 1
            found.append(Finding("secret value", start, end))
    return found


def hold(owner, text):
    """Keep the values of the secrets of `text` for `owner` until `release(owner)`, and return their findings."""
    if not text:
        return []
    found = _shapes(text)
    with _HELD_LOCK:
        values = _HELD.setdefault(owner, {})
        for finding in found:
            value = text[finding.start : finding.end]
            if len(value) >= HELD_MIN and value not in values:
                values[value] = finding.kind
                _HELD_TOTAL[0] += 1
        if not values:
            del _HELD[owner]
    return found


def release(owner):
    """Forget the values `owner` held (the end of its turn)."""
    with _HELD_LOCK:
        _HELD.pop(owner, None)


def held(owner=None):
    """The values held, {value: kind}: those of `owner`, or of every owner."""
    with _HELD_LOCK:
        if owner is not None:
            return dict(_HELD.get(owner, {}))
        merged = {}
        for values in _HELD.values():
            merged.update(values)
        return merged


def held_total():
    """How many values were ever held since the process started: a count that only grows."""
    with _HELD_LOCK:
        return _HELD_TOTAL[0]


def find(text, extra=None):
    """Every secret in `text`, in order, without overlaps (the first and longest wins): by shape, and the bare copies of
    the values held and of `extra` ({value: kind})."""
    if not text:
        return []
    found = _shapes(text)
    values = held()
    for value, kind in (extra or {}).items():
        values.setdefault(value, kind)
    for value, kind in values.items():
        start = text.find(value)
        while start >= 0:
            found.append(Finding(kind, start, start + len(value)))
            start = text.find(value, start + len(value))
    found.sort(key=lambda f: (f.start, -(f.end - f.start)))
    kept = []
    for finding in found:
        if kept and finding.start < kept[-1].end:
            if finding.end > kept[-1].end:
                kept[-1] = Finding(kept[-1].kind, kept[-1].start, finding.end)
            continue
        kept.append(finding)
    return kept


def contains(text):
    """True when `text` holds at least one secret."""
    return bool(find(text))


def redact(text, mark=MARK):
    """`text` with each secret replaced by `mark`, formatted with the secret's kind (a plain string stays as is)."""
    findings = find(text)
    if not findings:
        return text
    parts, last = [], 0
    for finding in findings:
        parts += [text[last : finding.start], mark.format(finding.kind)]
        last = finding.end
    parts.append(text[last:])
    return "".join(parts)


def kinds(text):
    """The kinds found, once each, in order (for a refusal message that does not repeat the secret)."""
    seen = []
    for finding in find(text):
        if finding.kind not in seen:
            seen.append(finding.kind)
    return seen


# The state this module keeps, declared for a new context and its conformance test (ADR 0014): the values held start
# empty; the count starts from zero again, and a llama.cpp server started before then keeps no cache (it differs).
_context.register(__name__, _HELD)
_context.register(__name__, _HELD_TOTAL, initial=True)


def refuse(*texts, error=ValueError):
    """Raise `error` when a text someone asks to keep holds a secret: it would be read again by a model, a backup or an
    export. The message says where a secret goes, never what was found."""
    if any(contains(str(text)) for text in texts if text):
        from .i18n import t as _t

        raise error(
            _t(
                "Ce texte contient ce qui ressemble à une clé ou à un mot de passe : il n'est pas gardé. Range la valeur dans le coffre (Réglages › Sécurité) et n'écris ici que son nom."
            )
        )
