"""What leaves the machine: query cleaning and the log of searches sent to an outside service.

A search on Tavily, Exa, Perplexity, Brave, DuckDuckGo or Bing leaves the machine with the text of the query.
Two protections, with no call to a model (so no latency):
  - `clean_query` removes from a query what should never leave: e-mail addresses, phone numbers, bank card numbers
    (validated with the Luhn check), IBANs, keys and tokens, local network IP addresses, paths that contain a user name.
    What was removed is reported (the category, never the value);
  - `record` writes each send to `sorties.jsonl` (time, service, query as it left, removed categories, success); the
    Health page shows it and lets the user empty it.
A SearXNG instance at home is not "outside": nothing is cleaned or logged for it. The file keeps at most 300 sends."""

import json
import re
import threading
import time

from . import secret_detector
from . import storage as _storage
from .i18n import t as _t

MAX_ENTRIES = 300
LOCK = threading.Lock()

_KEYS = re.compile(r"\b(?:sk|pk|rk|ghp|gho|ghs|xox[abp]|AKIA|AIza|tvly|pplx|exa|BSA)[-_A-Za-z0-9]{12,}\b")
_TOKEN = re.compile(r"\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{32,}\b")
# An address is looked for from the start of a word, or where the address before it ended: tried from every letter, a word of
# 20,000 characters (a minified file, a long token) took seconds, and four times as many when twice as long.
_EMAIL = re.compile(r"(?:(?<![\w.+\-])[\w.+\-]+|(?<=[\w\-])[.+][\w.+\-]{0,255})@[\w\-]+(?:\.[\w\-]+)+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,3})?\b")
_CARD = re.compile(r"(?<![\d.])(?:\d[ \-]?){13,19}(?![\d.])")
_PHONE = re.compile(
    r"(?<![\w.])(?:\+\d{1,3}[ .\-]?\(?0?\)?|0)\d(?:[ .\-]?\d{2}){4}(?![\w.])|(?<![\w.])\+\d[\d .\-]{8,14}\d(?![\w.])"
)
_PRIVATE_IP = re.compile(r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b")
_PATH = re.compile(r"(?i)\b[A-Z]:\\Users\\[^\\\s]+(?:\\[^\s]*)?|(?<![\w.])/(?:home|Users)/[^/\s]+(?:/[^\s]*)?")


def _luhn(digits):
    total, double = 0, False
    for c in reversed(digits):
        n = int(c)
        if double:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        total += n
        double = not double
    return total % 10 == 0


def clean_query(requete):
    """Return (clean query, removed categories).

    Careful: a date, a version number or a year is left alone; a card number is only removed if it passes the Luhn
    check.
    """
    text = str(requete or "")
    removed = []

    def strip(pattern, name, guard=None):
        nonlocal text

        def replace(match):
            if guard is not None and not guard(match.group(0)):
                return match.group(0)
            if name not in removed:
                removed.append(name)
            return " "

        text = pattern.sub(replace, text)

    # the shared detector first (V2 F-8): an address with a password holds an @ the e-mail rule would cut in two
    if secret_detector.contains(text):
        text = secret_detector.redact(text, " ")
        removed.append(_t("clé ou jeton secret"))
    strip(_EMAIL, _t("adresse e-mail"))
    strip(_KEYS, _t("clé ou jeton secret"))
    strip(_PATH, _t("chemin contenant un nom d'utilisateur"))
    strip(
        _CARD,
        _t("numéro de carte bancaire"),
        lambda s: _luhn(re.sub(r"\D", "", s)) and 13 <= len(re.sub(r"\D", "", s)) <= 19,
    )
    strip(_IBAN, "IBAN", lambda s: len(s.replace(" ", "")) >= 15)
    strip(_PHONE, _t("numéro de téléphone"))
    strip(_PRIVATE_IP, _t("adresse du réseau local"))
    strip(_TOKEN, _t("clé ou jeton secret"))
    return re.sub(r"\s+", " ", text).strip(), removed


def _path():
    from . import core as _m

    return _m.DATA / "sorties.jsonl"


def record(service, requete, retire=(), ok=True):
    """Append one line to the log. Never raises: a failing log must not prevent a search."""
    try:
        line = json.dumps(
            {
                "quand": time.strftime("%Y-%m-%d %H:%M:%S"),
                "service": str(service),
                "requete": str(requete)[:300],
                "retire": list(retire),
                "ok": bool(ok),
            },
            ensure_ascii=False,
        )
        with LOCK:
            log_file = _path()
            log_file.parent.mkdir(parents=True, exist_ok=True)
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            # Trim from time to time, without rereading the file at every send.
            if log_file.stat().st_size > MAX_ENTRIES * 700:
                lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-MAX_ENTRIES:]
                _storage.write_atomic(log_file, "\n".join(lines) + "\n")
    except (OSError, ValueError):
        pass


def read(n=60):
    """The latest sends, most recent first."""
    try:
        lines = _path().read_text(encoding="utf-8", errors="replace").splitlines()[-max(1, min(int(n), MAX_ENTRIES)) :]
    except OSError:
        return []
    entries = []
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def clear():
    """Delete the log."""
    try:
        _path().unlink(missing_ok=True)
    except OSError:
        pass
