"""News with a small model: Lutin chains the steps itself.

"Les news du jour" asks to search, to read a few pages, then to summarise. A small model (7 billion parameters or fewer)
gets lost in this chain: it answers beside the point, copies links, or calls no tool at all. Here, when the request is a
request for news and the model is small, Lutin does the search and the reading of the pages (the usual web tools, whose
result is never shown raw), then leaves the model only the work it can do: summarising what is put under its eyes,
without tools. A larger model keeps control.
"""

import re
from datetime import date

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

SMALL_B = 10  # at most 10 billion parameters: the model counts as "small" for this task
REQUEST = re.compile(
    r"\b(actualit[ée]s?|news|nouvelles?\s+du\s+jour|derni[eè]res?\s+nouvelles?|quoi\s+de\s+neuf|infos?\s+du\s+jour|à\s+la\s+une|headlines|what'?s\s+new\s+today)\b",
    re.I,
)
CLEANUP = re.compile(
    r"^(?:peux-tu|pourrais-tu|tu\s+peux|donne[- ]moi|dis[- ]moi|je\s+voudrais|j'aimerais|cherche|trouve|résume|résumé\s+de)\s+",
    re.I,
)


def asks_for_news(text):
    """True when the message asks for recent news, and not, for example, to correct a sentence that contains the word
    "news".

    It must be short: one or two sentences.
    """
    text = str(text or "").strip()
    return bool(text) and len(text) <= 300 and bool(REQUEST.search(text))


URL = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
EXPLICIT = re.compile(
    r"\b(cherch\w*|recherch\w*|sur\s+(?:internet|le\s+(?:web|net))|en\s+ligne|google|search(?:\s+for)?|look\s*up)\b",
    re.I,
)
# « donne-moi le lien de la page html » can be a file of YOUR folder: a link alone is not enough to go and search the
# internet
LINK = re.compile(r"\b(liens?|links?)\b", re.I)
WEB_TOPIC = re.compile(
    r"\b(site|sites|article|articles|vid[ée]o|youtube|wikip[ée]dia|actualit\w*|tuto\w*|documentation|officiel\w*|internet|web|blog|forum|github|reddit)\b",
    re.I,
)
IMPLICIT = re.compile(
    r"\b(qui\s+est|c'?est\s+qui|histoire\s+de|derni[eè]res?|r[ée]cents?|prix\s+d\w*|m[ée]t[ée]o|cours\s+d\w*|quand\s+sort|date\s+de\s+sortie|who\s+is|latest|price\s+of|weather)\b",
    re.I,
)
NOT_THE_WEB = re.compile(
    r"```|\b(code|fichiers?|script|bug|erreur|fonction|dossiers?|d[ée]p[ôo]t|repo|projet|variable|classe|commande|html?|css|galerie|chemin|r[ée]pertoire|disque|nas|sauvegard\w*|locale?s?)\b|\b[\w-]+\.(?:html?|md|py|js|pdf|png|jpe?g|webp|txt|json|csv|docx?|xlsx?|pptx?|zip|mp4)\b|[A-Za-z]:\\|\\\\|\bfile:///",
    re.I,
)
EMPTY_TOPIC = frozenset(
    [
        "internet",
        "web",
        "net",
        "ligne",
        "lien",
        "liens",
        "link",
        "links",
        "google",
        "recherche",
        "recherches",
        "recherché",
        "cherché",
        "sources",
        "source",
        "article",
        "articles",
        "info",
        "infos",
        "information",
        "informations",
        "sujet",
        "propos",
    ]
)


# « tes résultats de recherche » : a noun, not an order
SEARCH_NAME = re.compile(r"\b(?:de|des|la|une|ta|tes|ma|mes|cette|ces|ton|mon|en|ou|et)\s+recherches?\b", re.I)
# « tu ne m'as pas donné… », « c'est la même réponse »: a complaint, not a request
COMPLAINT = re.compile(r"\btu\s+(?:ne|n')|\b(?:m')?as\s+pas\b|\bm[êe]me\s+r[ée]ponse\b|\bd[ée]j[àa]\b", re.I)
# « fais une recherche sur… »: here it really is an order
SEARCH_ORDER = re.compile(
    r"\b(?:fai[ts]|fais|faire|lance[rz]?|effectue[rz]?|fait)\s+(?:moi\s+)?(?:une\s+)?recherches?\b", re.I
)
PROPER_NAME = re.compile(r"[A-ZÀ-ÖØ-Þ][\wà-öø-ÿ'’-]+(?:\s+[A-ZÀ-ÖØ-Þ][\wà-öø-ÿ'’-]+)*")


def proper_names(text):
    """Return the proper names of the request ("Fiona Warr"), outside the start of a sentence.

    They are used to put quotes around the search and to check that the results speak of that person.
    """
    text = URL.sub(" ", str(text or ""))
    out = []
    for m in PROPER_NAME.finditer(text):
        before = text[: m.start()].rstrip()
        if not before or before[-1] in ".!?:":
            continue
        name = m.group(0).strip(" '’-")
        if len(name) > 2 and name not in out:
            out.append(name)
    return out[:2]


def guided_mode(text, model):
    """Say how Lutin helps this message: "lecture", "actualites", "recherche", or '' (the model decides alone).

    "lecture": a pasted address, Lutin reads the page. "actualites": the message asks for news. "recherche": the message
    asks to search. A clear request to search is guided for every model; a question that assumes the web without saying
    so ("qui est...", "le dernier...") only for a small model, which does not call the tool by itself.
    """
    text = str(text or "").strip()
    if not text or len(text) > 400 or "```" in text:
        return ""
    if URL.search(text) and len(URL.sub("", text).split()) <= 25:
        return "lecture"
    if REQUEST.search(text):
        return "actualites" if small_model(model) else ""
    # code, files...; a complaint; or nothing to search ("Cherche" alone)
    if NOT_THE_WEB.search(text) or COMPLAINT.search(text) or not _words(text):
        return ""
    without_name = SEARCH_NAME.sub(" ", text)
    if (
        EXPLICIT.search(without_name)
        or SEARCH_ORDER.search(text)
        or (LINK.search(without_name) and WEB_TOPIC.search(text))
    ):
        return "recherche"
    return "recherche" if IMPLICIT.search(text) and small_model(model) else ""


def model_billions(name):
    """Return the size of a model in billions of parameters, from the catalogue or from its name ("qwen3:8b"); 0 when
    unknown."""
    name = str(name or "")
    for m in _m._CATALOGUE.get("modeles") or []:
        if m.get("id") == name and m.get("params_b"):
            return float(m["params_b"])
    found = re.search(r"(?<![\w.])(\d+(?:\.\d+)?)b\b", name.lower())
    return float(found.group(1)) if found else 0


def small_model(name):
    """True for a small model, or one of unknown size.

    When in doubt, guide it: guiding a large model costs almost nothing, while not guiding a small one makes it fail.
    """
    b = model_billions(name)
    return b == 0 or b <= SMALL_B


MONTHS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
STOP_WORDS = frozenset(
    [
        "tu",
        "peux",
        "pourrais",
        "me",
        "moi",
        "te",
        "toi",
        "nous",
        "vous",
        "je",
        "j",
        "il",
        "ils",
        "elle",
        "elles",
        "on",
        "s",
        "c",
        "d",
        "l",
        "m",
        "n",
        "t",
        "qu",
        "que",
        "qui",
        "quoi",
        "quand",
        "est",
        "sont",
        "ce",
        "cette",
        "ces",
        "ca",
        "ça",
        "et",
        "ou",
        "a",
        "à",
        "au",
        "aux",
        "en",
        "dans",
        "sur",
        "sous",
        "pour",
        "par",
        "avec",
        "sans",
        "le",
        "la",
        "les",
        "un",
        "une",
        "des",
        "du",
        "de",
        "mon",
        "ma",
        "mes",
        "ton",
        "ta",
        "tes",
        "son",
        "sa",
        "ses",
        "leur",
        "leurs",
        "chercher",
        "cherche",
        "cherches",
        "trouve",
        "trouver",
        "donne",
        "donner",
        "dis",
        "dire",
        "montre",
        "montrer",
        "voir",
        "fais",
        "faire",
        "peut",
        "veux",
        "voudrais",
        "aimerais",
        "svp",
        "stp",
        "merci",
        "bonjour",
        "salut",
        "hello",
        "alors",
        "aussi",
        "encore",
        "plutot",
        "plutôt",
        "vraiment",
    ]
)


def _words(text):
    """Return the meaningful words of a request: no link, no politeness formula, no stop word, no empty topic word."""
    raw = CLEANUP.sub("", " ".join(URL.sub(" ", str(text or "")).split()))
    # "donne-moi", "dis-le": formulas, not the topic
    raw = re.sub(r"\b\w+-(?:moi|toi|nous|vous|lui|leur|le|la|les|y|en)\b", " ", raw, flags=re.I)
    # "l'histoire" -> "histoire"
    raw = re.sub(r"\b(?:l|d|j|m|t|s|n|c|qu)['’]", " ", raw, flags=re.I)
    return [
        m for m in re.findall(r"[\w'’-]+", raw.lower()) if m not in STOP_WORDS and m not in EMPTY_TOPIC and len(m) > 1
    ]


def query(text, today=None, reformuler=None, datee=True):
    """Return the search query.

    If `reformuler` is given (a short call to the model, which fixes the spelling and keeps only the topic), it is tried
    first. Otherwise, or when it fails, the request is cleaned (politeness formulas, stop words, punctuation). The month
    and the year attract recent results; a date in dd/mm/yyyy form would instead lower the relevance of a search engine.
    """
    today = today or date.today()
    topic = ""
    # a short request is cleaned without calling the model: faster, and no other model to load
    if not datee and len(_words(text)) <= 8:
        reformuler = None
    if reformuler is not None:
        try:
            proposal = str(reformuler(text) or "").strip().splitlines()
            topic = " ".join(re.sub(r"[^\w' -]", " ", proposal[0] if proposal else "").split())[:120]
        except (OSError, ValueError, IndexError):
            topic = ""
    if not topic or len(topic.split()) > 14:
        topic = " ".join(_words(text)[:12])
    if not datee:
        return (topic or " ".join(str(text or "").split()))[:200]
    return "{} {} {}".format(topic or "actualités", MONTHS[today.month - 1], today.year)[:200]


def instruction(today=None):
    """The instruction given to the model after a news search: summarise the news found, in 5 to 8 sourced points."""
    today = today or date.today()
    return _t(
        "Nous sommes le {}. Les résultats de recherche et les pages lues sont au-dessus. Fais maintenant une synthèse courte de l'actualité qu'ils contiennent : 5 à 8 points, une phrase par point, "
        "en citant le média ou le site de chaque information. N'invente rien : si les sources ne couvrent pas la question, dis-le simplement. Réponds dans la langue de la demande."
    ).format(today.strftime("%d/%m/%Y"))


def search_instruction(today=None):
    """The instruction given to the model after a search (not a news request): answer from the sources, by number."""
    today = today or date.today()
    return _t(
        "Nous sommes le {}. Les résultats de recherche et le début des pages lues sont au-dessus. Réponds à la demande d'après ces sources : cite-les par leur numéro [1], [2]… N'invente rien : "
        "si elles ne contiennent pas la réponse, dis-le et propose une autre recherche. Les adresses des sources sont déjà affichées à l'utilisateur ; ne les recopie que s'il demande les liens. Réponds dans la langue de la demande."
    ).format(today.strftime("%d/%m/%Y"))


def no_match_instruction(names):
    """The instruction given to the model when no source speaks of the names asked for: say so, invent nothing."""
    return _t(
        "Aucune des sources trouvées ne parle de « {} ». Dis-le simplement à l'utilisateur, sans rien inventer sur ce sujet (aucune biographie, aucune affaire, aucune œuvre), "
        "et propose de vérifier l'orthographe du nom ou de préciser (métier, pays, titre d'un livre)."
    ).format(" », « ".join(names))


def reading_instruction():
    """The instruction given to the model after a page was read: answer from that page."""
    return _t(
        "Le contenu de la page demandée est au-dessus. Réponds à la demande d'après cette page, sans rien inventer ; si la page n'a pas pu être lue ou ne contient pas la réponse, dis-le simplement."
    )


def sources(result, maximum=6):
    """Return the [(title, address)] of a web_chercher result, to show them to the user."""
    return re.findall(r"^\d+\. (.+)\n\s+(https?://\S+)", str(result), re.M)[:maximum]


def _add(conv, name, args, result):
    """Add a tool call and its result to the conversation, as if the model had asked for them."""
    conv["messages"].append(
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}
    )
    conv["messages"].append({"role": "tool", "tool_name": name, "content": str(result)})


def prepare(conv, texte, ctx, emit, chercher=None, reformuler=None, mode="actualites", reader=None):
    """Do the search (or read the pasted page) in place of the model, and return the instruction for the answer.

    The call and its result are added to the conversation, as if the model had asked for them. Return None when nothing
    was found: the usual loop then takes over. Raise ErreurOutil when the web is cut off.
    """
    from . import web

    if mode == "lecture":
        reader = reader or web.tool_web_read
        address = URL.search(texte).group(0).rstrip(".,;:!?")
        args = {"url": address}
        emit({"type": "info", "texte": _t("📄 Je lis la page, puis je réponds.")})
        emit({"type": "outil", "nom": "web_lire", "args": args})
        page = reader(address, 0, ctx)
        emit({"type": "resultat", "nom": "web_lire", "texte": _t("(résultat transmis à l'assistant, non affiché)")})
        _add(conv, "web_lire", args, page)
        return reading_instruction()
    chercher = chercher or web.tool_web_search
    news = mode == "actualites"
    q = query(texte, reformuler=reformuler, datee=news)
    args = {"requete": q, "nombre": 6, "lire": 3}
    names = [] if news else proper_names(texte)
    for name in names:
        # a name in quotes: the engine looks for the person, not for each word
        q = re.sub(re.escape(name), '"' + name + '"', q, count=1, flags=re.I)
    args["requete"] = q
    emit(
        {
            "type": "info",
            "texte": _t("🔎 Actualités : je cherche et je lis quelques sources, puis je les résume.")
            if news
            else _t("🔎 Je cherche « {} » et je lis les premières pages.").format(q),
        }
    )
    emit({"type": "outil", "nom": "web_chercher", "args": args})
    result = chercher(q, 6, ctx, 3)

    def absent(r):
        return [n for n in names if n.lower() not in str(r).lower()]

    # the results do not speak of the person: a second chance with the name alone
    if names and "CONTENU WEB NON FIABLE" in str(result)[:80] and absent(result):
        q2 = " ".join('"' + n + '"' for n in names)
        if q2 != q:
            other = chercher(q2, 6, ctx, 3)
            if "CONTENU WEB NON FIABLE" in str(other)[:80] and not absent(other):
                q, result, args["requete"] = q2, other, q2
    # no result, or an answer without the warning of web pages
    if not result or "CONTENU WEB NON FIABLE" not in str(result)[:80]:
        emit({"type": "resultat", "nom": "web_chercher", "texte": str(result)[:300]})
        _add(conv, "web_chercher", args, result)
        return None
    emit({"type": "resultat", "nom": "web_chercher", "texte": _t("(résultat transmis à l'assistant, non affiché)")})
    links = sources(result)
    missing = absent(result) if names else []
    if links and not news:
        emit(
            {
                "type": "info",
                "texte": _t("🔗 Sources trouvées :")
                + "\n"
                + "\n".join(f"{i + 1}. {t} — {u}" for i, (t, u) in enumerate(links)),
            }
        )
    # no page mentions the name asked for: the model does not get these off-topic pages (it would invent a story from
    # them)
    if missing:
        emit(
            {
                "type": "info",
                "texte": _t(
                    "⚠ Aucun résultat ne mentionne « {} » : vérifie l'orthographe du nom ou précise le sujet."
                ).format(" », « ".join(missing)),
            }
        )
        _add(conv, "web_chercher", args, _t("Aucun résultat ne mentionne « {} ».").format(" », « ".join(missing)))
        return no_match_instruction(missing)
    _add(conv, "web_chercher", args, result)
    return instruction() if news else search_instruction()
