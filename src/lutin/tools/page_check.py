"""What keeps a page the assistant wrote from working, said while the model can still correct it.

Two looks. The first reads the text, at each write: a library used without being loaded (`THREE is not defined`), a file
the page asks for and that is not there, what a browser refuses to a page opened by a double-click. The second is taken
before the answer « it works »: the pages of the turn are read again, and opened in the browser without a window when the
person lets commands run without asking (`page_preview`), so that the errors of the console go back to the model.
"""

import re
import urllib.parse

from .. import app_context as _context
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t

PAGES = "pages_written"  # in the turn's context: the pages written or touched, since the last look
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
IMPORTED = re.compile(r"""(?:\bfrom|\bimport)\s*\(?\s*["']([^"']+)["']""")
BY_ID = re.compile(r"""\bgetElementById\(\s*["']([\w-]+)["']\s*\)\.""")
FETCHED = re.compile(r"""\b(?:fetch|\.load|\.open\(\s*["']GET["']\s*,)\s*\(?\s*["'`]([^"'`$]+?)["'`]""")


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


def problems(page, text=None):
    """What keeps this page from working when it is opened by a double-click, one sentence each; [] when nothing is
    seen."""
    text = _read(page) if text is None else text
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
    missing = []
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
            codes.append(_read(target))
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
    lines = []
    for page in pages:
        seen = problems(page, text if page == path else None)
        if seen:
            name = page.relative_to(_context.root()).as_posix()
            lines.append(_t("⚠ {} ne marchera pas telle quelle :").format(name))
            lines += ["- " + s for s in seen[:MAX_LINES]]
    return "\n" + "\n".join(lines) if lines else ""


def _in_browser(page):
    """The errors of the console when the page is opened in the browser without a window; [] when it cannot be."""
    from .. import page_preview

    if not page_preview.browser():
        return []
    try:
        return page_preview.errors_of(page.as_uri())
    except _m.ToolError:
        return []


def last_look(ctx):
    """[(page, what is wrong)] for the pages written since the last look, before the model says that it is done."""
    pages = [p for p in ctx.pop(PAGES, []) if p.is_file()][:MAX_PAGES]
    if ctx.get("essai"):
        return []
    found = []
    for page in pages:
        seen = problems(page)
        # Opening a page runs the code the model wrote: only for a person who lets commands run without asking.
        if not seen and ctx.get("auto_commandes") and "apercu_page" in (ctx.get("outils_autorises") or ()):
            seen = _in_browser(page)
        if seen:
            found.append((page.relative_to(_context.root()).as_posix(), seen[:MAX_LINES]))
    return found


def reminder(found):
    """What is said to the model: the pages that do not work, and what to do before it answers."""
    return (
        "Avant de répondre, Lutin a vérifié la page que tu viens d'écrire : elle ne marche pas encore.\n"
        + "\n".join("{} :\n{}".format(name, "\n".join("- " + s for s in seen)) for name, seen in found)
        + "\nCorrige-la maintenant avec tes outils, puis réponds. Si tu ne peux pas la corriger, dis-le clairement : ne dis pas que c'est corrigé."
    )
