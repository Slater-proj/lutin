"""The GitHub account (optional): lift the request limit of GitHub's API for EVERYTHING Lutin reads from GitHub.

Without an account, GitHub only allows an anonymous program 60 requests per hour and per address; with a personal token,
5,000. Lutin reads GitHub for: the versions of its engines (Ollama, llama.cpp, Colibri, ExLlamaV3), its own update, and
the search of third-party skills. The token:
- gives Lutin NO special right: a token without any permission is enough (it only identifies), and it is only sent to
  api.github.com, never anywhere else;
- is kept in the encrypted store (ADR 0061), never sent back to the page (only its last 4 characters
  are), and forbidden to the assistant (Lutin's data folder);
- can also come from the GITHUB_TOKEN environment variable (CI, Docker): it then takes precedence.
"""

import json
import os
import re
import urllib.parse
from datetime import datetime

from . import secret_files
from .i18n import t as _t

API_HOST = "api.github.com"
RE_TOKEN = re.compile(r"^(?:ghp_|github_pat_|gho_|ghu_|ghs_|ghr_)?[A-Za-z0-9_]{20,255}$")
# this request does not count against the limit
LIMIT_URL = "https://api.github.com/rate_limit"


def _path():
    """The file holding the token in the settings."""
    from . import core as _m

    return _m.DATA / "github.json"


def _read():
    """Return the token stored in the settings file, or '' when there is none."""
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        return ""
    return str(secret_files.opened(secret_files.GITHUB, data, _path().parent).get("jeton") or "")


def github_token():
    """Return the token to use: the environment variable first, otherwise the one in the settings, or ''."""
    return (os.environ.get("GITHUB_TOKEN") or "").strip() or _read()


def save(value):
    """Store the token in the settings (an empty value removes it). Return the view, without the token."""
    value = str(value or "").strip()
    if value and not RE_TOKEN.match(value):
        raise ValueError(
            _t(
                "Ce jeton GitHub n'a pas la bonne forme (des lettres, des chiffres et _ ; il commence souvent par ghp_ ou github_pat_)."
            )
        )
    # imported here: github.py is read very early (update), before the engine is ready
    from . import core as _m
    from . import storage  # after core, which loads it

    path = _path()
    if value:
        kept = secret_files.sealed(secret_files.GITHUB, {"jeton": value}, path.parent)
        _m.write_atomic(path, json.dumps(kept))
        try:
            # readable by its owner only, where the system allows it
            os.chmod(path, 0o600)
        except OSError:
            pass
    else:
        try:
            storage.delete_file(path)
        except FileNotFoundError:
            pass  # any other failure is said: a token that is still on the disk is not « disconnected »
        secret_files.forget(secret_files.GITHUB, path.parent)
    return view()


def view():
    """Return what the page may show of the token: whether one is set, its last 4 characters, and its source."""
    token = github_token()
    return {
        "configure": bool(token),
        "fin": token[-4:] if token else "",
        "source": "environnement" if (os.environ.get("GITHUB_TOKEN") or "").strip() else ("reglages" if token else ""),
    }


def headers_for(url):
    """Return the identification header, only for GitHub's API: the token never goes to another site."""
    token = github_token()
    try:
        host = urllib.parse.urlparse(url).hostname
    except ValueError:
        return {}
    return {"Authorization": "Bearer " + token} if token and host == API_HOST else {}


def limit_reached(status, headers):
    """Does the answer say "too many requests" (and not "not found" or "forbidden")?"""
    headers = headers or {}
    return status in (403, 429) and (str(headers.get("x-ratelimit-remaining", "")) == "0" or "retry-after" in headers)


def _time_of(headers):
    """Return the hour (HH:MM) when the limit lifts, or '' when GitHub did not say."""
    try:
        return datetime.fromtimestamp(int((headers or {}).get("x-ratelimit-reset", ""))).strftime("%H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def advice():
    """Return the sentence that says what to do when the limit is reached: add an account, or wait if one is already
    set."""
    if github_token():
        return _t("Même avec ton compte GitHub la limite est atteinte : patiente un peu.")
    return _t(
        "Pour ne plus être limité, ajoute ton compte GitHub (Réglages › Général › Compte GitHub) : c'est gratuit et ça lève la limite pour toute l'application."
    )


def error_followup(cause):
    """Return the end of a GitHub read error message.

    If the cause is "too many requests" (HTTP 403 or 429), this is the advice about the account. Otherwise, wait.
    """
    if "403" in str(cause) or "429" in str(cause):
        return _t("GitHub limite les requêtes (60 par heure sans compte). {}").format(advice())
    return _t("Réessaie dans quelques minutes.")


def limit_error(headers=None):
    """Return the error to show when GitHub says "too many requests": what happens, when it resumes, what to do."""
    hour = _time_of(headers)
    base = _t("GitHub limite le nombre de requêtes (60 par heure sans compte, 5 000 avec).")
    if hour:
        base += " " + _t("Il en accepte de nouveau vers {}.").format(hour)
    return ValueError(base + " " + advice())


def test_token(http):
    """Return what GitHub answers to this token: {limite, restantes, retour, identifie, compte}.

    `http(url, headers) -> (status, headers, body)` is the function that makes the request.
    """
    status, _, body = http(LIMIT_URL, {"Accept": "application/vnd.github+json"})
    if status == 401:
        raise ValueError(_t("GitHub refuse ce jeton (expiré ou mal copié). Crée-en un autre ou retire celui-ci."))
    if status != 200:
        raise ValueError(_t("GitHub a répondu une erreur (HTTP {}). Réessaie dans quelques minutes.").format(status))
    try:
        limits = json.loads(body.decode("utf-8")).get("resources", {}).get("core", {})
    except ValueError as error:
        raise ValueError(_t("Réponse illisible de GitHub.")) from error
    account = ""
    if github_token():
        try:
            status2, _, body2 = http("https://api.github.com/user", {"Accept": "application/vnd.github+json"})
            if status2 == 200:
                account = str(json.loads(body2.decode("utf-8")).get("login") or "")
        except (ValueError, OSError):
            account = ""
    back = ""
    try:
        back = datetime.fromtimestamp(int(limits.get("reset"))).strftime("%H:%M")
    except (TypeError, ValueError, OSError):
        pass
    return {
        "limite": int(limits.get("limit") or 0),
        "restantes": int(limits.get("remaining") or 0),
        "retour": back,
        "identifie": bool(github_token()),
        "compte": account,
    }
