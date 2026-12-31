"""Notifications: tell the user on their phone or messaging app when a scheduled task has finished.

Services: Gotify, ntfy, Telegram, or any webhook (Discord, Slack, Mattermost, Home Assistant...).

A "channel" is a service and its identifiers, recorded on this machine (notifications.json). The secrets (token, webhook
address) are never sent back to the page: it only knows that they are set. Lutin only sends what you asked for: the
result of a scheduled task to which you attached a channel, or the test message. No redirection is followed; every
sending has a short timeout. Gotify and ntfy often run at home: their local addresses are therefore allowed (it is the
user of this machine who types them). Telegram has a fixed address. WhatsApp has no free official API: go through a
webhook to a bridge that you host (channel type "Webhook JSON").
"""

import json
import re
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request

from . import outbound_log, secret_detector, secret_files, storage
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

MAX_CHANNELS = 10
TIMEOUT_S = 10
MAX_MESSAGE = 3500
LOCK = threading.Lock()

# type -> (label, public fields, secret fields). A field is (key, label, required).
TYPES = {
    "gotify": (
        "Gotify",
        [
            ("url", "Adresse du serveur (http://192.168.1.10:8080)", True),
            ("priorite", "Priorité (0 à 10, 5 par défaut)", False),
        ],
        [("jeton", "Jeton de l'application", True)],
    ),
    "ntfy": (
        "ntfy",
        [
            ("url", "Adresse du serveur (https://ntfy.sh par défaut)", False),
            ("sujet", "Sujet (le nom de ta « boîte »)", True),
        ],
        [("jeton", "Jeton d'accès (facultatif)", False)],
    ),
    "telegram": (
        "Telegram",
        [("chat_id", "Identifiant du chat (nombre)", True)],
        [("jeton", "Jeton du bot (donné par @BotFather)", True)],
    ),
    "webhook": (
        "Webhook",
        [("format", "Format : discord, slack ou json", False)],
        [("url", "Adresse du webhook", True)],
    ),
}
WEBHOOK_FORMATS = ("discord", "slack", "json")
RE_CHAT = re.compile(r"^-?\d{1,20}$")
RE_TELEGRAM_TOKEN = re.compile(r"^\d{3,15}:[A-Za-z0-9_\-]{20,80}$")


def path_of():
    """The file holding the channels, with their secrets."""
    return _m.DATA / "notifications.json"


def _read():
    """Return the valid channels stored in the file."""
    raw = secret_files.opened(secret_files.NOTIFICATIONS, storage.read_json(path_of(), {}), path_of().parent)
    channels = raw.get("canaux")
    return [c for c in (channels or []) if isinstance(c, dict) and c.get("id") and c.get("type") in TYPES]


def _write(channels):
    """Store the channels in their file, atomically."""
    kept = secret_files.sealed(secret_files.NOTIFICATIONS, {"canaux": channels}, path_of().parent)
    storage.write_atomic(path_of(), json.dumps(kept, ensure_ascii=False, indent=1))


def channel_types():
    """For the page: the services offered and their fields."""
    return [
        {
            "id": k,
            "nom": v[0],
            "champs": [{"cle": c, "libelle": _t(lib), "obligatoire": ob, "secret": False} for c, lib, ob in v[1]]
            + [{"cle": c, "libelle": _t(lib), "obligatoire": ob, "secret": True} for c, lib, ob in v[2]],
        }
        for k, v in TYPES.items()
    ]


def list_channels():
    """The channels WITHOUT their secrets."""
    out = []
    for c in _read():
        public = {k: str(c.get("params", {}).get(k, "")) for k, _, _ in TYPES[c["type"]][1]}
        out.append(
            {
                "id": c["id"],
                "nom": c["nom"],
                "type": c["type"],
                "type_nom": TYPES[c["type"]][0],
                "params": public,
                "secrets_definis": [k for k, _, _ in TYPES[c["type"]][2] if c.get("params", {}).get(k)],
            }
        )
    return out


def find(ident):
    """Return the channel with this identifier, or None."""
    return next((c for c in _read() if c["id"] == ident), None)


def _address(text, default=""):
    """Return a clean http(s) address. Raise ValueError when it is not one (credentials and blanks are refused)."""
    text = str(text or default).strip().rstrip("/")
    p = urllib.parse.urlparse(text)
    if (
        p.scheme not in ("http", "https")
        or not p.hostname
        or p.username
        or p.password
        or len(text) > 300
        or re.search(r"\s", text)
    ):
        raise ValueError(_t("Adresse invalide (exemple : http://192.168.1.10:8080)."))
    return text


def _check(kind, params):
    """Return the cleaned parameters of a channel, or raise ValueError with what must be corrected."""
    _label, public_fields, secret_fields = TYPES[kind]
    out = {}
    for key, label, required in public_fields + secret_fields:
        v = str(params.get(key) or "").strip()
        if required and not v:
            raise ValueError(_t("Il manque : {}.").format(_t(label)))
        out[key] = v
    if kind == "gotify":
        out["url"] = _address(out["url"])
        try:
            out["priorite"] = str(max(0, min(10, int(out["priorite"] or 5))))
        except ValueError:
            raise ValueError(_t("La priorité est un nombre de 0 à 10.")) from None
    elif kind == "ntfy":
        out["url"] = _address(out["url"], "https://ntfy.sh")
        if not re.match(r"^[A-Za-z0-9_\-]{1,64}$", out["sujet"]):
            raise ValueError(_t("Le sujet ntfy ne contient que des lettres, chiffres, - et _."))
    elif kind == "telegram":
        if not RE_CHAT.match(out["chat_id"]):
            raise ValueError(_t("L'identifiant du chat Telegram est un nombre (négatif pour un groupe)."))
        if not RE_TELEGRAM_TOKEN.match(out["jeton"]):
            raise ValueError(_t("Le jeton du bot Telegram a la forme 123456:ABC… (donné par @BotFather)."))
    elif kind == "webhook":
        out["url"] = _address(out["url"])
        out["format"] = (out["format"] or "json").lower()
        if out["format"] not in WEBHOOK_FORMATS:
            raise ValueError(_t("Format de webhook inconnu : discord, slack ou json."))
    return out


def add(name, kind, params):
    """Add a channel and return the channels (without secrets). Raise ValueError when it cannot be added."""
    name = " ".join(str(name or "").split())[:40]
    if kind not in TYPES:
        raise ValueError(_t("Ce service n'est pas pris en charge."))
    if not name:
        raise ValueError(_t("Donne un nom à ce canal (par exemple « Mon téléphone »)."))
    cleaned = _check(kind, params if isinstance(params, dict) else {})
    with LOCK:
        channels = _read()
        if len(channels) >= MAX_CHANNELS:
            raise ValueError(_t("Déjà {} canaux : supprime-en un d'abord.").format(MAX_CHANNELS))
        if any(c["nom"].lower() == name.lower() for c in channels):
            raise ValueError(_t("Un canal porte déjà ce nom."))
        channel = {"id": secrets.token_hex(4), "nom": name, "type": kind, "params": cleaned}
        channels.append(channel)
        _write(channels)
    _m.log_event(f"Notification : canal « {name} » ({TYPES[kind][0]}) ajouté.")
    return list_channels()


def remove(ident):
    """Delete a channel and return the channels left. Raise ValueError when it does not exist."""
    with LOCK:
        channels = _read()
        left = [c for c in channels if c["id"] != ident]
        if len(left) == len(channels):
            raise ValueError(_t("Ce canal n'existe plus."))
        _write(left)
    return list_channels()


class _NoRedirection(urllib.request.HTTPRedirectHandler):
    """An HTTP handler that refuses every redirect: the address the user gave is the only one contacted."""

    def redirect_request(self, *a, **k):
        return None


def _post(address, body, headers=None, open_url=None):
    """Send one JSON POST and read the start of the answer. Return True when it went through."""
    req = urllib.request.Request(
        address,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers=dict({"Content-Type": "application/json; charset=utf-8", "User-Agent": "Lutin"}, **(headers or {})),
    )
    open_url = open_url or urllib.request.build_opener(_NoRedirection).open
    with open_url(req, timeout=TIMEOUT_S) as r:
        r.read(4096)
    return True


def _request(channel, title, message):
    """Return (address, JSON body, headers) for this service."""
    p, kind = channel.get("params", {}), channel["type"]
    title, message = str(title or "Lutin")[:120], str(message or "")[:MAX_MESSAGE]
    if kind == "gotify":
        return (
            p["url"] + "/message",
            {"title": title, "message": message or "—", "priority": int(p.get("priorite") or 5)},
            {"X-Gotify-Key": p["jeton"]},
        )
    if kind == "ntfy":
        return (
            p["url"],
            {"topic": p["sujet"], "title": title, "message": message or "—"},
            ({"Authorization": "Bearer " + p["jeton"]} if p.get("jeton") else {}),
        )
    if kind == "telegram":
        return (
            "https://api.telegram.org/bot{}/sendMessage".format(p["jeton"]),
            {"chat_id": p["chat_id"], "text": (title + "\n\n" + message)[:4000]},
            {},
        )
    text = (title + "\n" + message)[:1900]
    body = (
        {"content": text}
        if p.get("format") == "discord"
        else ({"text": text} if p.get("format") == "slack" else {"title": title, "message": message})
    )
    return p["url"], body, {}


def send(ident, title, message, open_url=None):
    """Send a notification through this channel. Raise ValueError if it fails, never showing the secret."""
    channel = find(ident)
    if channel is None:
        raise ValueError(_t("Ce canal n'existe plus."))
    title, message = secret_detector.redact(title), secret_detector.redact(message)  # it leaves this machine
    address, body, headers = _request(channel, title, message)
    sent = False
    try:
        _post(address, body, headers, open_url)
        sent = True
    except urllib.error.HTTPError as e:
        e.close()
        raise ValueError(
            _t("« {} » a refusé le message (erreur {}) : vérifie l'adresse et le jeton.").format(channel["nom"], e.code)
        ) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        reason = getattr(e, "reason", e)
        raise ValueError(_t("« {} » n'a pas répondu : {}").format(channel["nom"], str(reason)[:120])) from None
    finally:
        outbound_log.note(
            outbound_log.NOTIFICATION, service=channel["nom"], address=address, detail=f"{title} — {message}", ok=sent
        )
    return True


def test_channel(ident, open_url=None):
    """Send the test message through a channel, to check that it works."""
    send(ident, "Lutin", _t("Ceci est un message de test : les notifications fonctionnent."), open_url)
    return {"ok": True}
