"""What keeps a page the assistant wrote from working, said while the model can still correct it.

Two looks. The first reads the text, at each write: a library used without being loaded (`THREE is not defined`), a file
the page asks for and that is not there, what a browser refuses to a page opened by a double-click. The second is taken
before the answer « it works »: the pages of the turn are read again, and played in a browser without a window
(`page_player`), so that what happened goes back to the model. `agent/closing_rounds.py` decides what the model does of it.

Playing a page needs no approval: it runs in the browser's own sandbox, with a profile thrown away after, and reaches no
address but the public libraries, not even this machine. That is far less than the double-click that follows. Where the
browser has no sandbox (the administrator of a container), the person must let commands run without asking. Who does not want
it turns the tool `apercu_page` off.
"""

import re
import urllib.parse

from .. import app_context as _context
from .. import offline
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .backups import back_up, before_turn, ours, record_after
from .syntax_check import TEMPLATE

# In the turn's context:
PAGES = "pages_written"  # the pages written or touched, since the last look
CREATION = "creation"  # what the person asked to make (`creation_brief.kind`): "game", "thing" or ""
LOOK = "page_look"  # what was seen of the last page played: {"page", "facts", "picture"}
GOOD = "page_good"  # the files of the last version that worked: {path: bytes}
PLAYED = "pages_to_play"  # those a script or the page itself changed: a colour changed in a style is not played again
MAX_PAGES = 3
MAX_LINES = 8
MAX_READ = 1_500_000

# the global name of a library -> what the address of its script holds
LIBRARIES = {
    "THREE": "three",
    "Ammo": "ammo",
    "CANNON": "cannon",
    "RAPIER": "rapier",
    "BABYLON": "babylon",
    "PIXI": "pixi",
    "Phaser": "phaser",
    "Matter": "matter",
    "planck": "planck",
    "p5": "p5",
    "Chart": "chart",
    "d3": "d3",
    "echarts": "echarts",
    "Plotly": "plotly",
    "jQuery": "jquery",
    "React": "react",
    "ReactDOM": "react-dom",
    "Vue": "vue",
    "gsap": "gsap",
    "anime": "anime",
    "Howl": "howler",
    "Tone": "tone",
    "mermaid": "mermaid",
    "marked": "marked",
    "hljs": "highlight",
    "katex": "katex",
}
SCRIPT = re.compile(r"<script\b(?P<attrs>[^>]*)>(?P<code>.*?)</script\s*>", re.S | re.I)
SOURCE = re.compile(r"""\bsrc\s*=\s*["']?([^"'\s>]+)""", re.I)
LINKED = re.compile(r"""<(?:link\b[^>]*?\bhref|(?:img|audio|video|source)\b[^>]*?\bsrc)\s*=\s*["']([^"']+)["']""", re.I)
COMMENT = re.compile(r"/\*.*?\*/|(?<![:\"'])//[^\n]*", re.S)
STRING = re.compile(r'"(?:\\.|[^"\\\n])*"' + r"|'(?:\\.|[^'\\\n])*'")
_FROM_AWAY = re.compile(r"""<script\b[^>]*\bsrc\s*=\s*["']?(?:https?:)?//|["'](?:https?:)?//[^"'\s]+\.m?js\b""", re.I)
IMPORTED = re.compile(r"""(?:\bfrom|\bimport)\s*\(?\s*["']([^"']+)["']""")
BY_ID = re.compile(r"""\bgetElementById\(\s*["']([\w-]+)["']\s*\)\.""")
# What a model leaves when it does not finish: a note to itself, or a function with nothing inside. Looked for only in what
# the person asked to make: their own project may hold such notes for good reasons.
LEFT = re.compile(
    r"\b(?:TODO|FIXME)\b(?!\s*(?:s\b|list|item|app))|\b(?:à|a) (?:implémenter|implementer|compléter|completer|faire plus tard)\b|"
    r"\b(?:to be implemented|not implemented|implement (?:this|here|later)|your code here|placeholder(?! (?:text|attribute|colou?r))|(?:rest|reste) (?:of the|du) code|"
    r"simplifi(?:é|ed) (?:pour|for)|en vrai,? il faudrait|would go here|goes here)\b",
    re.I,
)
EMPTY = re.compile(r"\bfunction\s+([\w$]+)\s*\([^)]*\)\s*\{\s*\}")
FETCHED = re.compile(r"""\b(?:fetch|\.load|\.open\(\s*["']GET["']\s*,)\s*\(?\s*["'`]([^"'`$]+?)["'`]""")


# A page these make or send is not opened by a double-click: it has its modules, its addresses and its data from them.
_MAKERS = re.compile(
    r'"(?:vite|webpack|parcel|rollup|esbuild|next|nuxt|astro|gatsby|react-scripts|express|fastify|koa|serve|http-server|live-server|'
    r'browser-sync|electron|@angular/[\w-]+|@sveltejs/[\w-]+|@tauri-apps/[\w-]+)"\s*:'
)
_SERVERS = re.compile(
    r"\b(?:flask|django|fastapi|starlette|bottle|tornado|aiohttp|http\.server|streamlit|jinja2)\b", re.I
)


# These fill {{ name }} in the browser itself, on a page opened by a double-click.
_IN_BROWSER = re.compile(r"<script\b[^>]*\bsrc\s*=[^>]*(?:vue|angular|alpine|handlebars|mustache)", re.I)
_FROM_THE_ROOT = re.compile(
    r"""<(?:script|link)\b[^>]*?\b(?:src|href)\s*=\s*["']/(?!/)[^"']+\.(?:[mc]?[jt]sx?|css)\b""", re.I
)


def served(page, text=None, own=False):
    """True for a page a program makes or sends (a template, the page of a Vite or Flask project): what is true of a page
    opened by a double-click is not true of it, and it is tried by running that program.

    `own`: a page the person asked for on its own; what lies beside it in the folder says nothing about it."""
    text = _read(page) if text is None else text
    if page.parent.name in ("templates", "views", "layouts", "_includes"):
        return True
    if TEMPLATE.search(text) and not _IN_BROWSER.search(text):
        return True
    if own:
        return False
    if _FROM_THE_ROOT.search(text):
        return True
    folder, root = page.parent, _context.root()
    while _inside(folder):
        if _MAKERS.search(_read(folder / "package.json")) or any(
            (folder / n).is_file() for n in ("manage.py", "artisan")
        ):
            return True
        named = [_read(folder / n) for n in ("requirements.txt", "pyproject.toml", "app.py", "server.py", "main.py")]
        if any(_SERVERS.search(one) for one in named):
            return True
        if folder == root:
            break
        folder = folder.parent
    return False


def played_with(path, ctx):
    """True for a script that is tried with the page that loads it, and not by a command."""
    return any(not served(page, own=_own(ctx)) for page in pages_of(path))


def _own(ctx):
    return ctx.get(CREATION) in ("game", "thing")


def _local(address):
    """The path of a file of the project an address names, or "" (a site, a data: address, an anchor)."""
    address = address.strip()
    if not address or address.startswith(("#", "//")) or re.match(r"^[a-z][a-z0-9+.-]*:", address, re.I):
        return ""
    return urllib.parse.unquote(re.split(r"[?#]", address)[0])


def _inside(path):
    root = _context.root()
    return path == root or root in path.parents


def _read(path):
    try:
        if path.is_file() and path.stat().st_size <= MAX_READ:
            return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return ""


def _uses(name, code):
    """True when `code` calls or reads the library `name` without making it: `new THREE.Scene()`, `$(…)` excepted."""
    if not re.search(r"(?<![\w$.])" + re.escape(name) + r"\s*[.(]", code):
        return False
    made = (
        r"(?:\b(?:var|let|const|function|class)\s+|\bimport\s+(?:\*\s+as\s+)?|window\.|globalThis\.|self\.)"
        + re.escape(name)
        + r"\b(?!\s*\.)"
        + r"|(?<![\w$])"
        + re.escape(name)
        + r"\s*=(?!=)"
        + r"|\bfunction\b[^(]*\([^)]*\b"
        + re.escape(name)
        + r"\b"
        + r"|\b"
        + re.escape(name)
        + r"\s*\)?\s*=>"
    )
    destructured = r"(?:\bimport\s*|\b(?:var|let|const)\s*)\{[^}]*\b" + re.escape(name) + r"\b[^}]*\}"
    # `typeof THREE === "undefined"` or a name given to a function: the code deals with its absence itself
    return not re.search(made + "|" + destructured + r"|\btypeof\s+" + re.escape(name) + r"\b", code)


def _unfinished(codes):
    """What the model left undone in the code of a creation: its notes to itself and its empty functions."""
    left = []
    for code in codes:
        notes = [" ".join(note.strip("/* \n").split()) for note in COMMENT.findall(code) if LEFT.search(note)]
        left += [f"« {note[:90]} »" for note in notes]
        left += [name + "() { }" for name in EMPTY.findall(COMMENT.sub(" ", code)) if name.lower() != "noop"]
    return list(dict.fromkeys(left))


def problems(page, text=None, finished=False):
    """What keeps this page from working when it is opened by a double-click, one sentence each; [] when nothing is
    seen. `finished`: what is not written yet counts too."""
    text = _read(page) if text is None else text
    if served(page, text, finished):
        return []
    found, sources, codes, modules, mapped = [], [], [], [], False
    without_comments = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    for script in SCRIPT.finditer(without_comments):
        attrs = script.group("attrs")
        source = SOURCE.search(attrs)
        if source:
            sources.append(source.group(1))
            if re.search(r"""\btype\s*=\s*["']?module""", attrs, re.I) and _local(source.group(1)):
                modules.append(source.group(1))
        elif "json" not in attrs.lower() and "importmap" not in attrs.lower():
            codes.append(script.group("code"))
        else:
            sources.append(script.group("code"))  # an import map names the libraries
            mapped = mapped or "importmap" in attrs.lower()
    missing, bundled = [], []
    for address in sources + LINKED.findall(without_comments):
        local = _local(address) if "\n" not in address and "{" not in address else ""
        if not local:
            continue
        target = (page.parent / local).resolve()
        if not _inside(target):
            continue
        if not target.exists():
            if address not in missing:
                missing.append(address)
        elif target.suffix.lower() in (".js", ".mjs") and address in sources:
            code = _read(target)
            codes.append(code)
            if ".min." in target.name or len(code) > 500 * (code.count("\n") + 1):
                bundled.append(code)  # a library: its empty functions are not the model's
    undone = _unfinished([code for code in codes if code not in bundled]) if finished else []
    if undone:
        found.append(
            _t("le code n'est pas fini, écris vraiment ces parties : {}").format(", ".join(undone[:MAX_LINES]))
        )
    if missing:
        found.append(
            _t("la page demande {} : ce fichier n'existe pas dans le dossier.").format(
                ", ".join("« " + m + " »" for m in missing[:4])
            )
        )
    code = "\n".join(STRING.sub('""', COMMENT.sub(" ", c)) for c in codes)
    whole = "\n".join(codes)
    imported = IMPORTED.findall("\n".join(COMMENT.sub(" ", c) for c in codes))
    loaded = "\n".join(sources + imported)
    for name, mark in LIBRARIES.items():
        if mark not in loaded.lower() and _uses(name, code):
            found.append(
                _t(
                    "le code utilise {0} mais la page ne charge aucun script qui l'apporte : le navigateur dira « {0} is not defined » et rien ne s'affichera. Charge la bibliothèque avant ton script (sans module si ton script n'en est pas un), ou écris le code sans elle."
                ).format(name)
            )
    bare = [i for i in imported if not mapped and not re.match(r"^(?:[./]|[a-z][a-z0-9+.-]*:)", i, re.I)]
    if bare:
        found.append(
            _t(
                "le code importe « {} » par son nom seul : un navigateur ne sait pas où le trouver. Donne l'adresse complète du fichier, ou une « importmap »."
            ).format(bare[0])
        )
    modules += [i for i in imported if i.startswith((".", "/"))]
    if modules:
        found.append(
            _t(
                '« {} » est chargé comme module (type="module") : ouverte par un double-clic, la page est refusée par le navigateur (CORS). Utilise un script ordinaire, ou mets le code dans la page.'
            ).format(modules[0])
        )
    fetched = [a for a in (_local(m) for m in FETCHED.findall(whole)) if a]
    if fetched:
        found.append(
            _t(
                "le code lit « {} » avec fetch : ouverte par un double-clic, la page n'a pas le droit de lire un fichier voisin. Mets ces données dans un script .js chargé par la page, ou dans la page elle-même."
            ).format(fetched[0])
        )
    for ident in dict.fromkeys(BY_ID.findall(whole)):
        written = (
            r"""\bid\s*=\s*["'`]?""" + re.escape(ident) + r"""(?![\w-])|["']id["']\s*,\s*["']""" + re.escape(ident)
        )
        if not re.search(written, without_comments + "\n" + whole):
            found.append(
                _t(
                    "le code cherche l'élément « {} » (getElementById) et aucun élément de la page ne porte cet identifiant."
                ).format(ident)
            )
    return found


def pages_of(path):
    """The pages a written file concerns: itself, or those beside it (and one folder above) that load it."""
    suffix = path.suffix.lower()
    if suffix in (".html", ".htm"):
        return [path]
    if suffix not in (".js", ".mjs", ".css", ".json"):
        return []
    pages = []
    for folder in (path.parent, path.parent.parent):
        if not _inside(folder):
            continue
        try:
            beside = sorted(folder.glob("*.htm*"))[:20]
        except OSError:
            continue
        pages += [p for p in beside if path.name in _read(p)]
    return pages[:MAX_PAGES]


def noted(path, text, ctx):
    """After a write: the lines to add to its result, "" when nothing is seen. The pages are kept for `last_look`."""
    pages = pages_of(path)
    if ctx is not None:
        kept = ctx.setdefault(PAGES, [])
        kept += [p for p in pages if p not in kept]
        play = ctx.setdefault(PLAYED, set())
        if path.suffix.lower() != ".css" or ctx.get(CREATION):
            play.update(pages)
    lines = []
    for page in pages:
        seen = problems(page, text if page == path else None, _own(ctx or {}))
        if seen:
            name = page.relative_to(_context.root()).as_posix()
            lines.append(_t("⚠ {} ne marchera pas telle quelle :").format(name))
            lines += ["- " + s for s in seen[:MAX_LINES]]
    return "\n" + "\n".join(lines) if lines else ""


def _files(page):
    """The page and the scripts and styles of the project it loads: what makes one version of it."""
    text = _read(page)
    named = [m.group(1) for s in SCRIPT.finditer(text) if (m := SOURCE.search(s.group("attrs")))] + LINKED.findall(text)
    beside = [(page.parent / local).resolve() for local in map(_local, named) if local]
    kept = [page, *(f for f in beside if f.suffix.lower() in (".js", ".mjs", ".css") and _inside(f) and f.is_file())]
    return {f: f.read_bytes() for f in dict.fromkeys(kept)}


def _played(page, ctx, known):
    """What the browser says of this page once it is opened, started and its keys pressed; [] when it cannot be."""
    from .. import images, page_player

    code = "\n".join(_read(f) for f in _files(page) if f != page)
    try:
        seen = page_player.play(page.as_uri(), code, stop=ctx.get("stop"))
    except (page_player.PlayerError, OSError):
        if ctx.get("stop") is not None and ctx["stop"].is_set():
            raise _m.TurnStopped() from None
        return []
    seen.missing = [name for name in seen.missing if name not in known]
    look = {"page": page.relative_to(_context.root()).as_posix(), "facts": page_player.facts(seen)}
    try:
        look["picture"] = images.save(seen.shot)
    except (ValueError, OSError):  # no picture: the words are enough
        look["picture"] = ""
    ctx[LOOK] = look
    return page_player.problems(seen, ctx.get(CREATION) == "game")


def last_look(ctx):
    """[(page, what is wrong)] for the pages written since the last look, before the model says that it is done."""
    pages = [p for p in ctx.pop(PAGES, []) if p.is_file()][:MAX_PAGES]
    play = ctx.pop(PLAYED, pages)
    if ctx.get("essai"):
        return []
    from .. import page_player

    plays = "apercu_page" in (ctx.get("outils_autorises") or ()) and (
        page_player.sandboxed() or bool(ctx.get("auto_commandes"))
    )
    found = []
    for page in pages:
        seen = problems(page, finished=_own(ctx))
        before = None if _own(ctx) else before_turn(ctx, page)
        if before is not None:  # a page of the person's: what was already so is theirs
            already = problems(page, before)
            seen = [one for one in seen if one not in already]
        # A page of the person's that loads its libraries from the Internet cannot be judged in strict offline mode.
        away = before is not None and offline.is_active() and _FROM_AWAY.search(_read(page))
        if plays and page in play and not away and not served(page, own=_own(ctx)):
            try:
                seen += _played(page, ctx, "\n".join(seen))
            except _m.TurnStopped:
                ctx[PAGES], ctx[PLAYED] = pages, play  # not looked at: `ClosingRounds.interrupted` does
                raise
        if seen:
            found.append((page.relative_to(_context.root()).as_posix(), seen[:MAX_LINES]))
        elif plays and LOOK in ctx:
            ctx[GOOD] = _files(page)
    return found


def were_there(found, ctx):
    """True when all these pages were in the project before this turn."""
    return all(before_turn(ctx, _context.root() / name) is not None for name, _problems in found)


def put_back(ctx):
    """Write again the version that worked, when the page is broken since: True when something was put back."""
    from .writing import write_patiently

    changed = [(f, content) for f, content in (ctx.pop(GOOD, None) or {}).items() if not _same(f, content)]
    if not all(ours(ctx, f) for f, _content in changed):
        return False  # the person has changed it since: their work is not written over
    for file, content in changed:
        back_up(file, ctx)
        write_patiently(file, content)
        record_after(ctx, file)
    return bool(changed)


def _same(file, content):
    try:
        return file.read_bytes() == content
    except OSError:
        return False


def _seen_by_lutin(look):
    return (
        "\nCe que Lutin a vu en ouvrant et en essayant la page : {}.".format(look["facts"]) if look.get("facts") else ""
    )


def improvement(look):
    """What is said to the model about a creation that works: what was seen, and what is left to do before the answer."""
    return (
        "Lutin a ouvert et essayé « {} » : aucune erreur, elle marche.".format(look["page"])
        + _seen_by_lutin(look)
        + "\nMaintenant, relis ta liste de départ et la demande comme une personne exigeante. Qu'est-ce qui manque, "
        "qu'est-ce qui est pauvre à l'œil, qu'est-ce qui serait pénible en jouant ou en l'utilisant ? Ajoute ce qui manque et "
        "améliore les deux ou trois points les plus visibles, avec tes outils, sans casser ce qui marche. Si tout y est déjà "
        "et que c'est beau, ne touche à rien. Puis donne ta réponse finale, courte, à la personne : ce que fait la page et "
        "comment s'en servir."
    )


def reminder(found, look=None):
    """What is said to the model: the pages that do not work, and what to do before it answers."""
    return (
        "Avant de répondre, Lutin a vérifié la page que tu viens d'écrire : elle ne marche pas encore.\n"
        + "\n".join("{} :\n{}".format(name, "\n".join("- " + s for s in seen)) for name, seen in found)
        + _seen_by_lutin(look or {})
        + "\nCorrige-la maintenant avec tes outils, puis réponds. Si tu ne peux pas la corriger, dis-le clairement : ne dis pas que c'est corrigé."
    )
