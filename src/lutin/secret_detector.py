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

Pure and without state: `find` gives the places, `redact` replaces them, `contains` answers yes or no.
"""

import re
from dataclasses import dataclass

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
_KEY_PATTERNS = [(kind, re.compile(pattern)) for kind, pattern in _KEYS]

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


def find(text):
    """Every secret in `text`, in order, without overlaps (the first and longest wins)."""
    if not text:
        return []
    found = []
    for kind, pattern in _KEY_PATTERNS:
        found += [Finding(kind, m.start(), m.end()) for m in pattern.finditer(text)]
    for m in _URL_PASSWORD.finditer(text):
        if not _PLACEHOLDER.match(m.group(1)):
            found.append(Finding("password in an address", m.start(1), m.end(1)))
    for m in _CONN_PASSWORD.finditer(text):
        if _plausible(m.group(1)):
            found.append(Finding("password", m.start(1), m.end(1)))
    for pattern in (_AUTH_HEADER, _BEARER):
        found += [Finding("authorization header", m.start(1), m.end(1)) for m in pattern.finditer(text)]
    for m in _ASSIGNMENT.finditer(text):
        if _plausible(m.group(2)):
            start, end = m.start(2), m.end(2)
            if text[start] in "'\"":
                start, end = start + 1, end - 1
            found.append(Finding("secret value", start, end))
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
