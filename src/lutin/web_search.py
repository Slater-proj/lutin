"""Full web search: providers to choose from (SearXNG at home, Brave, Tavily, Exa or Perplexity with their key, then
DuckDuckGo and Bing with nothing to configure), search options (period, site, news, language), cleaned results
(addresses without tracking, duplicates removed, variety of sites), and a configuration kept apart, with the key never
sent back to the page.

The home-made providers (SearXNG) sit at an address the user chooses, often on the local network: this is the only
exception to the ban on local addresses of the web access, and it holds only for THIS address and only for the search
(not for reading pages). It is set only from the machine itself.
"""

import datetime
import ipaddress
import json
import os
import re
import threading
import urllib.parse

from . import app_context
from . import secret_files, storage
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t

BRAVE_URL = app_context.current().settings.search_brave_url  # read once from the environment (ADR 0014), bound below
PERIODS = {
    "jour": ("day", "pd", "d"),
    "semaine": ("week", "pw", "w"),
    "mois": ("month", "pm", "m"),
    "an": ("year", "py", "y"),
}  # SearXNG, Brave, DuckDuckGo
RE_KEY_BRAVE = re.compile(r"^[A-Za-z0-9_\-]{10,200}$")
RE_KEY = re.compile(r"^[A-Za-z0-9_\-.]{10,300}$")
# The providers "with a key", besides Brave: only RESULTS (title, address, extract) are taken, never an answer already
# written by another model. The results therefore go through Lutin's model, which reads, compares and cites. Each
# request goes to that service (it is said in the settings); offline mode cuts them off.
TAVILY_URL = app_context.current().settings.search_tavily_url
EXA_URL = app_context.current().settings.search_exa_url
PERPLEXITY_URL = app_context.current().settings.search_perplexity_url
app_context.bind(
    __name__,
    {
        "BRAVE_URL": "search_brave_url",
        "TAVILY_URL": "search_tavily_url",
        "EXA_URL": "search_exa_url",
        "PERPLEXITY_URL": "search_perplexity_url",
    },
)
KEYED_PROVIDERS = ("tavily", "exa", "perplexity")
RE_DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
PARAMETERS_TRACKING = (
    "utm_",
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "igshid",
    "yclid",
    "_hsenc",
    "_hsmi",
    "ref_src",
    "ref_url",
)
# at most two results from the same site: variety is worth more than ten pages from one place (unless a site was asked)
PER_SITE_MAX = 2
LOCK = threading.Lock()
# the options of the search in progress (the providers only have « requête » as parameter)
CURRENT = threading.local()


# --------------------------------------------------------------------------- configuration
# (recherche.json, kept apart from reglages.json: it holds a secret)
def _path():
    """The file holding the search configuration: recherche.json in the data folder."""
    return _m.DATA / "recherche.json"


def config():
    """The stored search configuration, with every key as a string (secrets included: internal use only)."""
    conf = secret_files.opened(secret_files.WEB_SEARCH, storage.read_json(_path(), {}), _path().parent)
    out = {"searxng": str(conf.get("searxng") or ""), "brave_cle": str(conf.get("brave_cle") or "")}
    for name in KEYED_PROVIDERS:
        out[name + "_cle"] = str(conf.get(name + "_cle") or "")
    return out


def normalize_address(adresse):
    """http(s)://host[:port][/path] without credentials or query; « » to remove it. Raises ValueError otherwise."""
    text = str(adresse or "").strip()
    if not text:
        return ""
    # ftp://, file://...: never
    if re.match(r"^[a-z][a-z0-9+.\-]*://", text, re.I) and not re.match(r"^https?://", text, re.I):
        raise ValueError(t("Adresse de SearXNG invalide (exemple : http://127.0.0.1:8080)."))
    if not re.match(r"^https?://", text, re.I):
        text = "http://" + text
    parts = urllib.parse.urlparse(text)
    if (
        re.search(r"\s", text)
        or parts.scheme not in ("http", "https")
        or not parts.hostname
        or not re.match(r"^[A-Za-z0-9.\-_:\[\]]+$", parts.hostname)
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError(t("Adresse de SearXNG invalide (exemple : http://127.0.0.1:8080)."))
    try:
        port = parts.port
    except ValueError:
        raise ValueError(t("Adresse de SearXNG invalide (exemple : http://127.0.0.1:8080).")) from None
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return "{}://{}{}{}".format(parts.scheme, host, ":%d" % port if port else "", parts.path.rstrip("/"))


def save(searxng=None, brave_cle=None, tavily_cle=None, exa_cle=None, perplexity_cle=None):
    """Change the SearXNG address and/or a provider key (None = leave alone; « » = remove).

    Returns the view, without secrets.
    """
    with LOCK:
        conf = config()
        if searxng is not None:
            conf["searxng"] = normalize_address(searxng)
        if brave_cle is not None:
            key = str(brave_cle).strip()
            if key and not RE_KEY_BRAVE.match(key):
                raise ValueError(t("Clé Brave invalide (des lettres, des chiffres, - et _ seulement)."))
            conf["brave_cle"] = key
        for name, value in (("tavily", tavily_cle), ("exa", exa_cle), ("perplexity", perplexity_cle)):
            if value is not None:
                key = str(value).strip()
                if key and not RE_KEY.match(key):
                    raise ValueError(
                        t("Clé {} invalide (des lettres, des chiffres, - _ et . seulement).").format(name.capitalize())
                    )
                conf[name + "_cle"] = key
        path = _path()
        conf = secret_files.sealed(secret_files.WEB_SEARCH, conf, path.parent)  # the file keeps names only (ADR 0061)
        storage.write_atomic(path, json.dumps(conf, ensure_ascii=False, indent=1))
        try:
            # the key is readable by its owner only (where the system allows it)
            os.chmod(path, 0o600)
        except OSError:
            pass
    return view()


def view():
    """What the page may show: whether each key is set, and its last 4 characters, never the key itself."""
    conf = config()
    out = {
        "searxng": conf["searxng"],
        "brave": bool(conf["brave_cle"]),
        "brave_fin": conf["brave_cle"][-4:] if conf["brave_cle"] else "",
    }
    for name in KEYED_PROVIDERS:
        key = conf[name + "_cle"]
        out[name] = bool(key)
        out[name + "_fin"] = key[-4:] if key else ""
    return out


def is_at_home(nom):
    """Is this provider at home?

    Only a SearXNG instance at an address of the local network or of this machine is: everything else sends the
    request over the internet.
    """
    if nom != "searxng":
        return False

    host = allowed_host()
    if not host:
        return False
    if host == "localhost" or "." not in host or host.endswith((".local", ".lan", ".home", ".internal")):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


def allowed_host():
    """The host of SearXNG, the only local host the search is allowed to reach."""
    address = config()["searxng"]
    return (urllib.parse.urlparse(address).hostname or "").lower() if address else ""


# --------------------------------------------------------------------------- options of the search in progress
def options():
    """A copy of the options of the search in progress (empty when none was set on this thread)."""
    return dict(getattr(CURRENT, "v", None) or {})


PERIOD_SYNONYMS = {
    "année": "an",
    "annee": "an",
    "ans": "an",
    "year": "an",
    "années": "an",
    "annees": "an",
    "annuel": "an",
    "day": "jour",
    "jours": "jour",
    "journée": "jour",
    "aujourd'hui": "jour",
    "today": "jour",
    "24h": "jour",
    "week": "semaine",
    "semaines": "semaine",
    "hebdomadaire": "semaine",
    "month": "mois",
    "mensuel": "mois",
}


def set_options(periode=None, site=None, actualites=False, langue=None):
    """Validate and set the options of the search in progress (this thread only). Returns the options set."""
    periode = str(periode or "").strip().lower() or None
    # « année », « year »...: the model writes what comes to it, we understand it
    periode = PERIOD_SYNONYMS.get(periode, periode)
    if periode and periode not in PERIODS:
        raise ValueError(t("Période inconnue : {} (jour, semaine, mois ou an).").format(periode[:20]))
    site = re.sub(r"^https?://", "", str(site or "").strip().lower()).split("/")[0].removeprefix("www.") or None
    if site and not RE_DOMAIN.match(site):
        raise ValueError(t("Site invalide : {} (un nom de domaine, par exemple docs.python.org).").format(site[:60]))
    langue = (str(langue or "").strip().lower() or "fr")[:2]
    CURRENT.v = {
        "periode": periode,
        "site": site,
        "actualites": bool(actualites),
        "langue": langue if langue in ("fr", "en") else "fr",
    }
    return options()


def request_with_site(requete, o=None):
    """The query, restricted to the site of the options when one is set."""
    o = o or options()
    return "site:{} {}".format(o["site"], requete) if o.get("site") else requete


# --------------------------------------------------------------------------- cleaning the results
def clean_address(url):
    """The address without advertising tracking (utm_..., fbclid...) or anchor; '' if it is not an http(s) address."""
    try:
        parts = urllib.parse.urlsplit(str(url or "").strip())
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    kept = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith(PARAMETERS_TRACKING)
    ]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urllib.parse.urlencode(kept), ""))


def key_of_duplicate(url):
    """What makes two results the same page: host without www, path without trailing slash, query."""
    parts = urllib.parse.urlsplit(url)
    return ((parts.hostname or "").lower().removeprefix("www."), parts.path.rstrip("/").lower(), parts.query)


def clean(resultats, nombre, par_site=PER_SITE_MAX):
    """Results without tracking and duplicates, at most `par_site` per site, with clean titles and extracts.

    The order of the provider is kept.
    """
    seen, per_host, out = set(), {}, []
    for x in resultats:
        url = clean_address(x.get("url"))
        if not url:
            continue
        key = key_of_duplicate(url)
        host = key[0]
        if key in seen or (par_site and per_host.get(host, 0) >= par_site):
            continue
        seen.add(key)
        per_host[host] = per_host.get(host, 0) + 1
        out.append(
            dict(
                x,
                url=url,
                titre=" ".join(str(x.get("titre") or "").split())[:200] or url,
                extrait=" ".join(str(x.get("extrait") or "").split())[:300],
                date=" ".join(str(x.get("date") or "").split())[:40],
            )
        )
        if len(out) >= nombre:
            break
    return out


def domain(url):
    """The host of an address, in lower case, without www."""
    return (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")


# --------------------------------------------------------------------------- providers
def results_searxng(requete):
    """SearXNG (https://docs.searxng.org): the JSON API of an instance of your own, which queries engines itself.

    The JSON format must be enabled there (see docs/WEB_SEARCH.md).
    """
    # `web` imports this module at load: a module-level import here would be a cycle.
    from . import web

    base = config()["searxng"]
    if not base:
        raise _m.ToolError(t("SearXNG n'est pas configuré."))
    opts = options()
    params = {
        "q": request_with_site(requete, opts),
        "format": "json",
        "language": opts.get("langue", "fr"),
        "safesearch": "1",
        "pageno": "1",
    }
    if opts.get("periode"):
        params["time_range"] = PERIODS[opts["periode"]][0]
    if opts.get("actualites"):
        params["categories"] = "news"
    _, _, text = web.web_download(
        base + "/search?" + urllib.parse.urlencode(params), None, hote_autorise=allowed_host()
    )
    try:
        data = json.loads(text)
    except ValueError:
        raise _m.ToolError(
            t("SearXNG n'a pas répondu en JSON : le format « json » est-il activé dans son settings.yml ?")
        ) from None
    return [
        {
            "titre": x.get("title") or "",
            "url": x.get("url"),
            "extrait": x.get("content") or "",
            "date": str(x.get("publishedDate") or "")[:10],
        }
        for x in data.get("results") or []
        if isinstance(x, dict) and x.get("url")
    ]


def results_brave(requete):
    """Brave Search (https://brave.com/search/api/): an API with a personal key (limited free plan).

    Its own index, and no HTML to pick apart.
    """
    # `web` imports this module at load: a module-level import here would be a cycle.
    from . import web

    key = config()["brave_cle"]
    if not key:
        raise _m.ToolError(t("La clé Brave n'est pas configurée."))
    opts = options()
    params = {
        "q": request_with_site(requete, opts),
        "count": "20",
        "search_lang": opts.get("langue", "fr"),
        "safesearch": "moderate",
    }
    if opts.get("periode"):
        params["freshness"] = PERIODS[opts["periode"]][1]
    endpoint = "news/search" if opts.get("actualites") else "web/search"
    address = BRAVE_URL.rstrip("/") + "/" + endpoint + "?" + urllib.parse.urlencode(params)
    # an address forced by a variable (tests) may be local; the real one is public
    allowed = (urllib.parse.urlparse(address).hostname or "").lower() if os.environ.get("LUTIN_BRAVE_URL") else None
    _, _, text = web.web_download(
        address, None, hote_autorise=allowed, headers={"X-Subscription-Token": key, "Accept": "application/json"}
    )
    try:
        data = json.loads(text)
    except ValueError:
        raise _m.ToolError(t("Brave n'a pas répondu en JSON.")) from None
    raw = data.get("results") if opts.get("actualites") else (data.get("web") or {}).get("results")
    return [
        {
            "titre": x.get("title") or "",
            "url": x.get("url"),
            "extrait": re.sub(r"<[^>]+>", "", x.get("description") or ""),
            "date": str(x.get("age") or x.get("page_age") or "")[:10],
        }
        for x in raw or []
        if isinstance(x, dict) and x.get("url")
    ]


def _post(name, base, path, body, headers):
    """POST JSON to a provider with a key; returns the JSON of the answer.

    An address forced by a variable (tests) may be local; the real one is public.
    """
    # `web` imports this module at load: a module-level import here would be a cycle.
    from . import web

    address = base.rstrip("/") + "/" + path
    allowed = (
        (urllib.parse.urlparse(address).hostname or "").lower()
        if os.environ.get("LUTIN_" + name.upper() + "_URL")
        else None
    )
    _, _, text = web.web_download(
        address,
        json.dumps(body).encode("utf-8"),
        hote_autorise=allowed,
        headers=dict(headers, **{"Content-Type": "application/json", "Accept": "application/json"}),
    )
    try:
        data = json.loads(text)
    except ValueError:
        raise _m.ToolError(t("{} n'a pas répondu en JSON.").format(name.capitalize())) from None
    return data if isinstance(data, dict) else {}


def _key(name):
    """The key of a provider; raises ToolError when it is not configured."""
    key = config()[name + "_cle"]
    if not key:
        raise _m.ToolError(t("La clé {} n'est pas configurée.").format(name.capitalize()))
    return key


def results_tavily(requete):
    """Tavily (https://tavily.com): a search made for agents, with clean extracts. Personal key (limited free plan).

    Only the results are taken: the « answer », if any, is ignored.
    """
    opts = options()
    body = {
        "query": request_with_site(requete, opts),
        "max_results": 15,
        "search_depth": "basic",
        "include_answer": False,
        "topic": "news" if opts.get("actualites") else "general",
    }
    if opts.get("periode"):
        body["time_range"] = PERIODS[opts["periode"]][0]
    data = _post("tavily", TAVILY_URL, "search", body, {"Authorization": "Bearer " + _key("tavily")})
    return [
        {
            "titre": x.get("title") or "",
            "url": x.get("url"),
            "extrait": x.get("content") or "",
            "date": str(x.get("published_date") or "")[:10],
        }
        for x in data.get("results") or []
        if isinstance(x, dict) and x.get("url")
    ]


def results_exa(requete):
    """Exa (https://exa.ai): a search « by meaning » on its own index, good for precise research questions.

    Personal key. Only the extracts of the results are taken.
    """

    opts = options()
    body = {
        "query": request_with_site(requete, opts),
        "numResults": 15,
        "type": "auto",
        "contents": {"text": {"maxCharacters": 600}},
    }
    if opts.get("actualites"):
        body["category"] = "news"
    days = {"jour": 1, "semaine": 7, "mois": 31, "an": 366}.get(opts.get("periode") or "")
    if days:
        body["startPublishedDate"] = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=days)).strftime(
            "%Y-%m-%dT%H:%M:%S.000Z"
        )
    data = _post("exa", EXA_URL, "search", body, {"x-api-key": _key("exa")})
    return [
        {
            "titre": x.get("title") or "",
            "url": x.get("url"),
            "extrait": re.sub(r"\s+", " ", x.get("text") or " ".join(x.get("highlights") or [])).strip(),
            "date": str(x.get("publishedDate") or "")[:10],
        }
        for x in data.get("results") or []
        if isinstance(x, dict) and x.get("url")
    ]


def results_perplexity(requete):
    """Perplexity, SEARCH API (https://docs.perplexity.ai): ranked results with extracts, not a written answer.

    Lutin's model reads them and answers itself. Personal key (paid per use).
    """
    opts = options()
    body = {"query": request_with_site(requete, opts), "max_results": 15}
    if opts.get("periode"):
        body["search_recency_filter"] = PERIODS[opts["periode"]][0]
    data = _post("perplexity", PERPLEXITY_URL, "search", body, {"Authorization": "Bearer " + _key("perplexity")})
    return [
        {
            "titre": x.get("title") or "",
            "url": x.get("url"),
            "extrait": re.sub(r"\s+", " ", x.get("snippet") or "").strip(),
            "date": str(x.get("date") or x.get("last_updated") or "")[:10],
        }
        for x in data.get("results") or []
        if isinstance(x, dict) and x.get("url")
    ]


def configured_providers():
    """[(name, function)] of the providers the user has set up, in the order they are tried.

    They are tried before DuckDuckGo and Bing.
    """
    conf = config()
    out = []
    if conf["searxng"]:
        out.append(("searxng", results_searxng))
    if conf["brave_cle"]:
        out.append(("brave", results_brave))
    for name, function in (("tavily", results_tavily), ("exa", results_exa), ("perplexity", results_perplexity)):
        if conf[name + "_cle"]:
            out.append((name, function))
    return out
