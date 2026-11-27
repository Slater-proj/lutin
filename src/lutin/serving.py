"""Serving Lutin: open the port, also listen on 127.0.0.1, write the console file, the sign-in page, and `main`, which
starts the background work and then serves.

Re-exported by `core` under the same names. Every shared name (port, security, folders, handler…) is read from `core`
at call time: the launcher and the tests set or patch them there.
"""

import json
import os
import socket
import sys
import threading
import time
from http.server import ThreadingHTTPServer

from . import core as _m
from . import security as _sec
from .i18n import t as _t


def local_ip():
    """Adresse IP du réseau local (pour ouvrir l'assistant depuis un téléphone/tablette)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))  # aucune donnée envoyée : juste pour connaître l'interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


LOCAL_ADDRESSES = ("127.0.0.1", "localhost", "::1")


class LutinServer(ThreadingHTTPServer):
    """Le serveur de Lutin. Sous Windows, l'option « réutiliser l'adresse » (activée par défaut par Python) autorise DEUX serveurs sur le même port : un second Lutin démarrait sans erreur et les connexions
    allaient à l'un ou à l'autre. Elle n'y sert à rien (Windows ne bloque pas un port à cause des connexions fermées) : on la coupe. Ailleurs, on la garde pour pouvoir redémarrer tout de suite."""

    allow_reuse_address = os.name != "nt"


def bind_port(hote, essais=6, pause=0.5, dormir=time.sleep):
    """Ouvre le port ; quelques essais rapprochés absorbent un redémarrage (l'ancien Lutin finit de s'arrêter). OSError si le port reste pris : c'est qu'un autre Lutin tourne."""
    for rang in range(essais):
        try:
            return LutinServer((hote, _m.PORT), _m.Handler)
        except OSError:
            if rang == essais - 1:
                raise
            dormir(pause)


def also_listen_locally(hote):
    """Au niveau réseau (ou proxy distant) le serveur se lie à l'adresse du réseau local seulement : 127.0.0.1 ne répondrait plus, donc ni l'icône de la zone de notification ni
    `lutin pin` / `lutin chat` ne pourraient joindre le serveur de leur propre machine. On ouvre alors aussi 127.0.0.1 (même port, même protection). Renvoie ce second serveur, ou None."""
    if hote in LOCAL_ADDRESSES or hote in ("0.0.0.0", "", "::"):
        return None
    try:
        local = LutinServer(("127.0.0.1", _m.PORT), _m.Handler)
    except OSError as erreur:
        _m.log_event(f"Impossible d'écouter aussi sur 127.0.0.1:{_m.PORT} : {erreur!r}")
        return None
    threading.Thread(target=local.serve_forever, daemon=True, name="ecoute-locale").start()
    return local


def write_console_file(hote):
    """Adresse et jeton de la console locale (lutin chat) : un fichier que seul l'utilisateur de cette machine peut lire."""
    f = _m.DATA / "console.json"
    _m.write_atomic(
        f,
        json.dumps(
            {
                "adresse": "http://{}:{}".format("127.0.0.1" if hote in ("0.0.0.0", "") else hote, _m.PORT),
                "jeton": _m.CONSOLE_TOKEN,
                "pid": os.getpid(),
            }
        ),
    )
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass


LOGIN_PAGE_TEXTS = (
    "Lutin : connexion",
    "Entre le code à 6 chiffres affiché sur l'ordinateur qui fait tourner Lutin (commande <code>lutin pin</code> pour en obtenir un nouveau).",
    "Nom de cet appareil (facultatif)",
    "Se connecter",
    "Erreur ",
)
LOGIN_PAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Lutin : connexion</title>
<style>body{font-family:system-ui,sans-serif;background:#0b0f14;color:#e6edf3;display:grid;place-items:center;min-height:100vh;margin:0}main{max-width:340px;padding:24px}
input,button{font:inherit;padding:10px 12px;border-radius:8px;border:1px solid #30363d;background:#161b22;color:inherit;width:100%;box-sizing:border-box;margin-top:10px}
button{background:#238636;border-color:#238636;cursor:pointer}#m{color:#f85149;min-height:1.4em;margin-top:8px}</style></head><body><main>
<img src="/logo.svg" alt="" width="72" height="72" style="display:block;margin:0 auto 6px"><h1 style="text-align:center">Lutin</h1><p>Entre le code à 6 chiffres affiché sur l'ordinateur qui fait tourner Lutin (commande <code>lutin pin</code> pour en obtenir un nouveau).</p>
<form id="f"><input id="pin" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="000000" autofocus><input id="nom" placeholder="Nom de cet appareil (facultatif)"><button>Se connecter</button></form><div id="m"></div>
<script>document.getElementById('f').addEventListener('submit',async e=>{e.preventDefault();const r=await fetch('/api/appairer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pin:document.getElementById('pin').value,nom:document.getElementById('nom').value})});
const d=await r.json().catch(()=>({}));if(r.ok)location.reload();else document.getElementById('m').textContent=d.erreur||'Erreur '+r.status;});
const q=(location.hash.match(/pin=([0-9]{6})/)||[])[1];if(q){document.getElementById('pin').value=q;document.getElementById('nom').value=document.getElementById('nom').value;history.replaceState(null,'',location.pathname);document.querySelector('#f button').click();}</script></main></body></html>"""


def main():
    for d in (_m.DATA, _m.MEMORY):
        d.mkdir(parents=True, exist_ok=True)
    sys.excepthook = lambda genre, valeur, trace: (
        _m.log_event(f"Exception non gérée : {valeur!r}"),
        sys.__excepthook__(genre, valeur, trace),
    )
    threading.excepthook = lambda a: _m.log_event(
        "Exception dans un thread ({}) : {!r}".format(a.thread.name if a.thread else "?", a.exc_value)
    )
    # Le port est pris AVANT de lancer la surveillance, les missions, les tâches planifiées et les addons : un second Lutin (la tâche de démarrage ET un lancement à la main, par exemple) s'arrête ici,
    # au lieu de faire tourner un deuxième jeu de travaux de fond et un deuxième serveur de modèle.
    problemes = _m.SECURITY.valider()
    if problemes:
        raise SystemExit(_t("Configuration de sécurité invalide : {}").format(" ; ".join(problemes)))
    _m.IP_LAN = local_ip() if _m.SECURITY.niveau != _sec.LOCAL else ""
    hote = _sec.address_listening(_m.SECURITY, _m.IP_LAN)
    try:
        serveur = bind_port(hote)
    except OSError as erreur:
        _m.log_event(f"Impossible d'écouter sur {hote}:{_m.PORT} : {erreur!r}")
        raise SystemExit(
            _t(
                "Le port {} est déjà pris, sans doute par un autre Lutin déjà lancé sur cette machine : celui-ci s'arrête. ({})"
            ).format(_m.PORT, erreur)
        )
    _m.purge_backups()
    try:
        _m.purge_data()
    except OSError as erreur:
        _m.log_event(f"Purge impossible : {erreur!r}")
    _m.refresh_plan(force=True)
    threading.Thread(target=_m.watch_loop, daemon=True).start()
    from . import scheduled_tasks

    scheduled_tasks.start()
    from . import (
        background_jobs as fond,
        mission,
    )  # le traitement de documents et les missions longues : toujours là, ils ne font rien tant qu'il n'y a rien à traiter

    fond.start()
    mission.start()
    from . import addons

    addons.start_active()
    _m.log_event(f"Démarrage de Lutin (version {_m.VERSION}, dossier de travail {_m.ROOT}).")
    boucle_locale = also_listen_locally(hote)
    en_local = boucle_locale is not None or hote in LOCAL_ADDRESSES
    write_console_file(
        "127.0.0.1" if en_local else hote
    )  # la console de cette machine (lutin pin, lutin chat, l'icône) passe toujours par 127.0.0.1
    adresse = "http://{}:{}".format("127.0.0.1" if en_local or hote in ("0.0.0.0", "") else hote, _m.PORT)
    print(_t("Lutin        : {}   (niveau de sécurité : {})").format(adresse, _m.SECURITY.niveau))
    pin = ""
    if _m.SECURITY.niveau == _sec.RESEAU:
        pin = _m.DEVICES.nouveau_pin()
        print(
            _t("Code PIN     : {}   (valable {} min ; pour appairer un appareil)").format(
                pin, _sec.DURATION_PIN_S // 60
            )
        )
    if _m.SECURITY.niveau == _sec.PROXY:
        print(
            _t("Adresse publique : {}   (proxy de confiance : {})").format(
                _m.SECURITY.url_publique, ", ".join(_m.SECURITY.proxy_ips)
            )
        )
    print(_t("Journal      : {}").format(_m.DATA / "lutin.log"))
    try:
        from . import store as _store

        _store.connection()  # ouverte ici : une base illisible est mise de côté et dite au démarrage, pas à la première demande
        for _niveau, texte in _store.notices():
            print("⚠ " + texte)
            _m.log_event(texte)
    except Exception as erreur:  # noqa: BLE001  (un avertissement de plus : jamais un démarrage empêché)
        _m.log_event(f"Base des conversations : vérification au démarrage impossible ({erreur!r}).")
    print(_t("(dossier de travail : {})").format(_m.ROOT))
    if "--no-browser" not in sys.argv and not os.environ.get("LUTIN_SANS_NAVIGATEUR"):
        try:
            import webbrowser

            threading.Timer(
                1.0, lambda: webbrowser.open(adresse + ("/#pin=" + pin if pin else ""))
            ).start()  # au niveau réseau, le navigateur de cette machine s'appaire tout seul avec ce code
        except Exception:  # noqa: BLE001
            pass
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
