"""A model that tells instead of doing.

Small models readily write "I created the file", "I ran the command", "I searched the internet"... without having called
a single tool. The user believes the work is done, then the model relies on its own false answer and starts again.
Here these claims are spotted when no matching tool has been called since the last request of the user: Lutin points
it out to the model (once), which can then really act.

The check is deliberately careful: a past-tense verb in the first person, a tool that is really available in this
mode, quoted code (``` ... ```) ignored.

The patterns and the reminders are French on purpose: they match what French-speaking models write and are sent to
the model as they are."""

import re

_PAST = r"\b(?:j'ai|ai|viens de|je l'ai)\s+"
_PASSIVE = r"\s+(?:a|ont)\s+[ée]t[ée]\s+"
_WRITTEN = r"(?:cr[ée]{1,2}|[ée]crit|g[ée]n[ée]r[ée]|enregistr[ée]|modifi[ée]|corrig[ée]|ajout[ée]|sauvegard[ée])\b"
_WRITTEN_PASSIVE = r"(?:cr[ée]{1,2}|[ée]crit|g[ée]n[ée]r[ée]|enregistr[ée]|modifi[ée]|corrig[ée]|sauvegard[ée])e?s?\b"
_FILE_NAMES = r"(?:fichiers?|dossiers?|scripts?|documents?|pdf|word|rapports?|compose|configs?|configuration|pages?|\.[a-z]{2,5})\b"
# "j'ai créé le fichier ...": a file-like object in the sentence, otherwise "j'ai ajouté une précision" would trigger.
_OBJECT = r"[^.\n]{0,80}\b" + _FILE_NAMES
_OBJECT_BEFORE = r"\b" + _FILE_NAMES + r"[^.\n]{0,80}"

# (name, pattern, tools of which at least one must have been called, reminder given to the model)
CATEGORIES = (
    (
        "ecriture",
        re.compile(_PAST + _WRITTEN + _OBJECT + "|" + _OBJECT_BEFORE + _PASSIVE + _WRITTEN_PASSIVE, re.I),
        {
            "ecrire",
            "modifier",
            "modifier_plusieurs",
            "creer_document",
            "creation",
            "executer",
            "comfy_generer",
            "installer_module",
        },
        "Tu viens de dire que tu as créé ou modifié un fichier, mais tu n'as appelé AUCUN outil d'écriture : rien n'existe sur le disque. Fais-le maintenant en appelant l'outil « ecrire » (chemin et contenu complet), ou « modifier » pour une correction, puis seulement dis ce que tu as fait.",
    ),
    (
        "commande",
        re.compile(
            _PAST
            + r"(?:lanc[ée]|ex[ée]cut[ée]|install[ée]|d[ée]marr[ée]|red[ée]marr[ée]|supprim[ée]|d[ée]ploy[ée]|arr[êe]t[ée])\b|"
            + _PASSIVE
            + r"(?:lanc[ée]|ex[ée]cut[ée]|install[ée]|d[ée]marr[ée]|red[ée]marr[ée]|supprim[ée]|d[ée]ploy[ée]|arr[êe]t[ée])e?s?\b",
            re.I,
        ),
        {"executer", "installer_module"},
        "Tu viens de dire que tu as lancé, installé ou supprimé quelque chose, mais tu n'as appelé AUCUN outil « executer » : rien n'a été fait. Appelle l'outil maintenant avec la commande exacte, lis son résultat, puis rends compte de ce qui s'est vraiment passé.",
    ),
    (
        "web",
        re.compile(
            _PAST
            + r"(?:cherch[ée]|recherch[ée]|consult[ée]|v[ée]rifi[ée])\b[^.\n]{0,50}\b(?:web|internet|en ligne|sur le net|sur le site)\b",
            re.I,
        ),
        {"web_chercher", "web_lire"},
        "Tu viens de dire que tu as cherché sur internet, mais tu n'as appelé ni « web_chercher » ni « web_lire » : tu n'as rien lu. Appelle l'outil maintenant, lis ce qu'il rend, puis réponds d'après ces sources.",
    ),
    (
        "image",
        re.compile(_PAST + r"g[ée]n[ée]r[ée]\b[^.\n]{0,30}\b(?:image|photo|vid[ée]o|illustration)", re.I),
        {"comfy_generer"},
        "Tu viens de dire que tu as généré une image, mais tu n'as pas appelé « comfy_generer » : aucune image n'existe. Appelle l'outil maintenant.",
    ),
    (
        "memoire",
        re.compile(_PAST + r"m[ée]moris[ée]\b|\bnot[ée]\s+dans\s+(?:ma|la|mes)\s+m[ée]moire", re.I),
        {"memoriser"},
        "Tu viens de dire que tu as mémorisé quelque chose, mais tu n'as pas appelé « memoriser » : rien n'est gardé. Appelle l'outil maintenant avec une note courte.",
    ),
)
WRITE_REQUEST = re.compile(
    r"\b(?:cr[ée]{1,2}r?|[ée]cris|[ée]crire|g[ée]n[èe]re|g[ée]n[ée]rer|pr[ée]pare|r[ée]dige|fais(?:-moi)?|monte|produis)\b[^.\n]{0,80}\b(?:docker-compose|compose|dockerfile|fichier|script|config|configuration|yaml|yml|readme|document|\.[a-z]{2,5})\b",
    re.I,
)
BUILD_REQUEST = re.compile(
    r"\b(?:fais(?:-moi)?|faire|cr[ée]{1,2}r?|code|coder|programme|programmer|d[ée]veloppe|d[ée]velopper|r[ée]alise|r[ée]aliser|construis|construire|[ée]cris|[ée]crire|g[ée]n[èe]re|g[ée]n[ée]rer)\b[^.\n]{0,60}\b(?:jeux?|d[ée]mineur|morpion|snake|tetris|page|site|application|appli|programme|outil|calculatrice|interface|formulaire|html|css|javascript|python|bash|batch|powershell|api|serveur|bot|extension)\b",
    re.I,
)
REFUSAL = re.compile(
    r"(?:\bne\s+(?:peux|puis|sais|suis|dispose|poss[èe]de)\s+pas\b|\bimpossible\s+de\b|\bpas\s+(?:la\s+)?possibilit[ée]\b|\bpas\s+(?:en\s+)?mesure\b|\bincapable\b|\bn'ai\s+pas\s+(?:acc[èe]s|la\s+capacit[ée])\b|\bcan(?:'|no)t\s+(?:directly\s+)?(?:create|write|save)\b|\bunable\s+to\s+(?:create|write|save)\b)[^.\n]{0,90}(?:cr[ée]er|[ée]crire|g[ée]n[ée]rer|enregistrer|sauvegarder|fichiers?|disque|syst[èe]me|directement|files?|disk)",
    re.I,
)
REFUSAL_REMINDER = "Tu viens de dire que tu ne peux pas créer de fichier : c'est FAUX, tu as l'outil « ecrire » (et « executer »). Ne t'excuse pas, ne décris pas le contenu et ne demande pas la permission : appelle maintenant l'outil « ecrire » avec le chemin du fichier et son contenu complet, puis dis en une phrase ce qui a été créé."
WRITE_TOOLS = {"ecrire", "modifier", "modifier_plusieurs", "creer_document", "creation", "executer"}
FORGOT_REMINDER = "L'utilisateur t'a demandé de CRÉER un fichier et tu ne l'as pas fait : rien n'existe sur le disque. Ne décris pas le contenu et ne demande pas la permission : crée-le maintenant, avec l'outil « ecrire » ou en clair dans ta réponse dans un bloc ```langage fichier=chemin, contenu complet (mets des valeurs d'exemple claires si une information manque), puis dis où se trouve le fichier."
CODE_BLOCKS = re.compile(r"```.*?(?:```|$)", re.S)


# "Je vais vérifier..." and then nothing: the model announces an action, does not carry it out and hands back control
# without answering the question.
ANNOUNCEMENT = re.compile(
    r"\b(?:je\s+vais|je\s+m'en\s+occupe|laisse-moi|laissez-moi|un\s+instant|je\s+regarde|je\s+v[ée]rifie\s+(?:cela|ça|tout de suite))\b[^.!?\n]{0,80}",
    re.I,
)
# The same at the end of a longer answer: a plan, a list of files to come, then « Je commence par écrire flipper.html. »
LAST_WORDS = re.compile(
    r"^(?:(?:ok|bien|d'accord|parfait|maintenant)[\s,:!.]*)?(?:je\s+(?:commence|m'y\s+mets|vais\s+(?:maintenant\s+)?(?:commencer|[ée]crire|cr[ée]er"
    r"|coder|g[ée]n[ée]rer|lancer|lire|modifier|faire|ex[ée]cuter|chercher|v[ée]rifier)|(?:cr[ée]e|[ée]cris|lis|lance|g[ée]n[èe]re)\s+(?:maintenant|tout de suite)))\b"
    r"[^?]*$",
    re.I,
)
ANNOUNCEMENT_REMINDER = (
    "Tu viens d'annoncer que tu allais agir (vérifier, chercher, regarder…) mais tu n'as appelé AUCUN outil et tu n'as pas répondu à la question. "
    "Ne dis plus « je vais » : appelle MAINTENANT l'outil adapté (par exemple celui qui liste ou lit ce que l'utilisateur demande), puis réponds clairement et directement à sa question (oui, non, ou ce que tu as trouvé)."
)


def announces_without_acting(contenu, appels, autorises):
    """The reminder to give if the answer is only an announcement ("Je vais vérifier si le profil est disponible.")
    with no tool call although tools exist.

    A longer answer is one too when its last sentence starts the work (`LAST_WORDS`); any other is left alone."""
    if appels or not autorises:
        return ""
    text = CODE_BLOCKS.sub(" ", contenu or "").strip()
    last = re.split(r"(?<=[.!?…:])\s+|\n+", text)[-1].strip(" *_`#-") if text else ""
    if len(last) <= 200 and LAST_WORDS.match(last):
        return ANNOUNCEMENT_REMINDER
    if not 8 <= len(text) <= 260 or not ANNOUNCEMENT.search(text):
        return ""
    rest = ANNOUNCEMENT.sub(" ", text)
    return ANNOUNCEMENT_REMINDER if len(re.sub(r"[\W_]+", " ", rest).split()) <= 14 else ""


def tools_called(messages):
    """The names of the tools called since the last request of the user."""
    seen = set()
    for message in reversed(messages):
        if message.get("role") == "user":
            break
        if message.get("role") == "tool":
            seen.add(message.get("tool_name"))
    return seen


def forgot_to_write(demande, messages, autorises):
    """The reminder to give if the user asked to create a file and the model finishes without calling a writing tool.

    It searched and then stopped, or only showed the content."""
    request = str(demande or "")[:400]
    if not (WRITE_TOOLS & autorises) or not (WRITE_REQUEST.search(request) or BUILD_REQUEST.search(request)):
        return ""
    return "" if WRITE_TOOLS & tools_called(messages) else FORGOT_REMINDER


def wrongful_refusal(demande, contenu, messages, autorises):
    """The reminder to give if the user asked to create something (a file, a page, a small program) and the model
    answers that it CANNOT create a file although the writing tool exists.

    Some models, especially through llama.cpp, refuse like this instead of calling the tool. Only once per request
    (the caller makes sure of it)."""
    if not ({"ecrire", "creer_document"} & autorises) or WRITE_TOOLS & tools_called(messages):
        return ""
    text = CODE_BLOCKS.sub(" ", contenu or "")
    if not REFUSAL.search(text):
        return ""
    request = str(demande or "")[:400]
    return REFUSAL_REMINDER if (WRITE_REQUEST.search(request) or BUILD_REQUEST.search(request)) else ""


def claims_without_acting(contenu, messages, autorises):
    """The reminder to give the model if it claims to have acted without doing so; '' otherwise.

    `autorises`: the available tools (no point demanding a tool that is absent)."""
    text = CODE_BLOCKS.sub(" ", contenu or "")
    if len(text) < 12:
        return ""
    called = None
    for _, pattern, tools, reminder in CATEGORIES:
        if not (tools & autorises) or not pattern.search(text):
            continue
        if called is None:
            called = tools_called(messages)
        if not (tools & called):
            return reminder
    return ""
