"""The two pages drawn without the interface: the sign-in page, and the page an installed Lutin shows while its server is stopped.

Neither can load a style sheet of the build: the first is shown to who has no session yet, the second when nothing answers. They share one style,
whose colours are those of `frontend/src/styles/tokens.css` (tests/test_standalone_pages.py compares them), and Lutin's logo.

The second page is all the service worker holds (ADR 0052). It keeps nothing else: the files of the build are already kept by the browser under names
that never change meaning, and the page of the interface carries a token, so it is never stored.
"""

import base64
import hashlib
import html
import json

from .i18n import language as _language
from .i18n import t as _t

BACKGROUND = {"light": "#f5f6f3", "dark": "#101214"}  # --color-bg
STYLE = (
    ":root{color-scheme:light dark;--bg:light-dark(#f5f6f3,#101214);--surface:light-dark(#ffffff,#171a1d);"
    "--border:light-dark(#7d848c,#7b8491);--text:light-dark(#171a1d,#eceef0);--muted:light-dark(#555c66,#a4acb8);"
    "--accent:light-dark(#126a57,#5fd4b1);--on-accent:light-dark(#ffffff,#06201a);--danger:light-dark(#a3271f,#ff9a8f)}"
    "*{box-sizing:border-box}"
    "body{margin:0;min-height:100vh;display:grid;place-items:center;font:16px/1.5 Inter,system-ui,sans-serif;background:var(--bg);color:var(--text)}"
    "main{width:min(100%,24rem);padding:24px;text-align:center}"
    "svg,img{display:block;width:88px;height:88px;margin:0 auto 16px}"
    "h1{margin:0 0 8px;font-size:1.5rem;letter-spacing:-.02em}p{margin:0 0 16px;color:var(--muted)}"
    "code{font-family:ui-monospace,Consolas,monospace;color:var(--text)}"
    "form{text-align:left}label{display:block;margin-top:12px;font-weight:600;font-size:.875rem}"
    "input,button{width:100%;min-height:44px;margin-top:4px;padding:10px 12px;font:inherit;color:inherit;border:1px solid var(--border);border-radius:10px;background:var(--surface)}"
    "#pin{font-size:1.5rem;letter-spacing:.3em;text-align:center}"
    "button{margin-top:16px;border-color:var(--accent);background:var(--accent);color:var(--on-accent);font-weight:600;cursor:pointer}"
    ":focus-visible{outline:2px solid var(--accent);outline-offset:2px}"
    "#m{min-height:1.5em;margin-top:12px;color:var(--danger)}"
)
HEAD = '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'

LOGIN_PAGE_TEXTS = (
    "Lutin : connexion",
    "Cet appareil n'est pas associé à Lutin, ou ne l'est plus. Entre le code à 6 chiffres affiché par la commande <code>lutin pin --write</code>, sur l'ordinateur où tourne Lutin (avec Docker : <code>docker exec lutin lutin pin --write</code>). Sans <code>--write</code>, l'appareil ne fera que lire.",
    "Code à 6 chiffres",
    "Nom de cet appareil (facultatif)",
    "Se connecter",
    "Erreur ",
)
LOGIN_PAGE = (
    '<!doctype html><html lang="fr"><head>'
    + HEAD
    + "<title>Lutin : connexion</title><style>"
    + STYLE
    + """</style></head><body><main>
<img src="/logo.svg" alt=""><h1>Lutin</h1><p>Cet appareil n'est pas associé à Lutin, ou ne l'est plus. Entre le code à 6 chiffres affiché par la commande <code>lutin pin --write</code>, sur l'ordinateur où tourne Lutin (avec Docker : <code>docker exec lutin lutin pin --write</code>). Sans <code>--write</code>, l'appareil ne fera que lire.</p>
<form id="f"><label for="pin">Code à 6 chiffres</label><input id="pin" inputmode="numeric" autocomplete="one-time-code" maxlength="6" autofocus><label for="nom">Nom de cet appareil (facultatif)</label><input id="nom" autocomplete="off"><button>Se connecter</button></form><div id="m" role="alert"></div>
<script>document.getElementById('f').addEventListener('submit',async e=>{e.preventDefault();const r=await fetch('/api/appairer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pin:document.getElementById('pin').value,nom:document.getElementById('nom').value})});
const d=await r.json().catch(()=>({}));if(r.ok)location.replace('/'+(location.pathname==='/connexion'?'':location.hash));else document.getElementById('m').textContent=d.erreur||'Erreur '+r.status;});
const q=(location.hash.match(/pin=([0-9]{6})/)||[])[1];if(q){document.getElementById('pin').value=q;history.replaceState(null,'',location.pathname);document.querySelector('#f button').click();}</script></main></body></html>"""
)


def message_page(text):
    """A page that says one thing: what the browser asked for cannot be shown."""
    return (
        f'<!doctype html><html lang="{_language()}"><head>{HEAD}<title>Lutin</title><style>{STYLE}</style></head><body><main>'
        f'<img src="/logo.svg" alt=""><h1>Lutin</h1><p>{html.escape(text)}</p></main></body></html>'
    )


def login_page():
    """The sign-in page, in the language of Lutin."""
    page = LOGIN_PAGE
    if _language() != "fr":
        for sentence in LOGIN_PAGE_TEXTS:
            page = page.replace(sentence, _t(sentence))
        page = page.replace('<html lang="fr">', f'<html lang="{_language()}">')
    return page


# Lutin asleep: the logo, its eyes closed. Drawn in the page itself, since nothing can be fetched when it is shown.
ASLEEP = (
    '<svg viewBox="7 3.5 54 56" aria-hidden="true"><path d="M16.5 43H47.5C47.5 52.5 40.5 58.5 32 58.5S16.5 52.5 16.5 43Z" fill="#0f1b24"/>'
    '<path d="M14 43C15.5 30 22 18.5 33.5 14C40.5 11.4 46.5 12.2 50.5 15.6C44.8 16.4 41.6 21 42 28.4C42.3 34.4 44.4 39.2 48.6 43Z" fill="#2fc08f"/>'
    '<path d="M15.3 35.6C24 38.4 36 38.4 43.7 35.6C44.4 37.3 45.2 38.8 46.2 40.4C37.5 43.2 24.5 43.2 14.4 40.4Z" fill="#0b1720" opacity=".5"/>'
    '<path d="M12.8 40.5H51.2A3.3 3.3 0 0 1 51.2 47.1H12.8A3.3 3.3 0 0 1 12.8 40.5Z" fill="#1c9478"/>'
    '<path d="M22.8 51.5Q26.5 54.5 30.2 51.5M33.8 51.5Q37.5 54.5 41.2 51.5" fill="none" stroke="#f4fff9" stroke-width="1.6" stroke-linecap="round"/></svg>'
)
# Asks a small public file until the server answers, then opens the page again where it was (the address is kept, with its « # »).
RETRY = (
    "const again=async()=>{try{if((await fetch('/manifest.webmanifest',{cache:'no-store'})).ok)return location.reload()}catch{}setTimeout(again,3000)};"
    "setTimeout(again,3000);document.querySelector('button').addEventListener('click',()=>location.reload())"
)


def stopped_page():
    """(page, policy): what an installed Lutin shows while its server does not answer. The policy names the hash of its only script."""
    title = _t("Lutin est arrêté")
    page = (
        f'<!doctype html><html lang="{_language()}"><head>{HEAD}<title>Lutin</title><style>{STYLE}</style></head><body><main>'
        f"{ASLEEP}<h1>{title}</h1><p>"
        + _t("Lance Lutin sur l'ordinateur où il est installé : cette page se rouvre toute seule dès qu'il répond.")
        + f'</p><button type="button">{_t("Réessayer")}</button></main><script>{RETRY}</script></body></html>'
    )
    digest = base64.b64encode(hashlib.sha256(RETRY.encode("utf-8")).digest()).decode("ascii")
    policy = (
        f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    return page, policy


# Only the two addresses of the interface are watched, and only when they are opened: every other request goes to the network untouched.
WORKER = """// Lutin's service worker (src/lutin/standalone_pages.py): says that Lutin is stopped, keeps nothing.
const PAGE = %s;
const POLICY = %s;
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate" || !["/", "/app/"].includes(new URL(event.request.url).pathname)) return;
  const stopped = () => new Response(PAGE, { status: 503, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "Content-Security-Policy": POLICY } });
  event.respondWith(fetch(event.request).then((answer) => ([502, 503, 504].includes(answer.status) ? stopped() : answer), stopped));
});
"""


def service_worker():
    return WORKER % tuple(json.dumps(part) for part in stopped_page())


def web_manifest():
    """What a browser needs to install Lutin as an application, in the language of Lutin."""
    icon = {"type": "image/png", "purpose": "any"}
    return {
        "id": "/",
        "name": "Lutin",
        "short_name": "Lutin",
        "lang": _language(),
        "description": _t("Assistant IA local"),
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": BACKGROUND["dark"],
        "theme_color": BACKGROUND["dark"],
        "categories": ["productivity", "utilities"],
        "icons": [{"src": f"/icone-{size}.png", "sizes": f"{size}x{size}", **icon} for size in (192, 512)],
        "shortcuts": [
            {"name": name, "url": url, "icons": [{"src": "/icone-192.png", "sizes": "192x192", **icon}]}
            for name, url in (
                (_t("Carte du projet"), "/#/map"),
                (_t("Automatisations"), "/#/automations"),
                (_t("Modèles"), "/#/models"),
            )
        ],
    }
