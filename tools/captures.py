"""Regenerate the README screenshots (assets/capture-*.png) with a demonstration environment: fake Ollama, sample
conversation, no real data.

    python tools/captures.py [navigateur]

It starts a real Lutin server in a temporary folder, then Chrome (or Edge, Chromium) without a screen takes the
screenshots. Nothing is written outside assets/ and the temporary folder.
"""

import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SRC = RACINE / "src"
ASSETS = RACINE / "assets"
MODELES = {"qwen3:8b": "d1", "qwen2.5-coder:7b": "d2", "gemma4:12b": "d3"}


class FauxOllama(BaseHTTPRequestHandler):
    """A fake Ollama server: the few routes Lutin calls, with canned answers."""

    def log_message(self, *a):
        pass

    def _json(self, o):
        data = json.dumps(o).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/ps":  # one model loaded in video memory (Health page)
            return self._json(
                {
                    "models": [
                        {
                            "name": "qwen3:8b",
                            "size": 5_200_000_000,
                            "size_vram": 5_200_000_000,
                            "expires_at": "2099-01-01T12:34:00Z",
                        }
                    ]
                }
            )
        if self.path == "/api/tags":
            return self._json({"models": [{"name": n, "digest": d, "size": 5_000_000_000} for n, d in MODELES.items()]})
        self._json({"version": "0.12.0", "models": []})
        return None

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        # A real answer (for the journeys that send a message): streamed, or in one block for the summaries.
        if self.path == "/api/chat":
            request = json.loads(body.decode("utf-8") or "{}")
            if request.get("format") == "json":
                return self._json(
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {"objectif": ["Tester la question"], "decisions": ["Le code est 4711"]}
                            ),
                        },
                        "done": True,
                    }
                )
            if request.get("stream") is False:
                return self._json(
                    {"message": {"role": "assistant", "content": "Résumé de démonstration."}, "done": True}
                )
            # A very long answer: the test has time to scroll up the thread, even on a slow runner.
            if b"[tres-lent]" in body:
                time.sleep(9)
            # An answer that takes its time: the test can see "work in progress" and the queue.
            elif b"[lent]" in body:
                time.sleep(2.5)
            lines = [
                {"message": {"role": "assistant", "content": "Réponse de démonstration."}, "done": False},
                {
                    "message": {"role": "assistant", "content": ""},
                    "done": True,
                    "prompt_eval_count": 100,
                    "eval_count": 5,
                },
            ]
            payload = (chr(10).join(json.dumps(x) for x in lines) + chr(10)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return None
        self._json({"capabilities": ["completion", "tools"]})
        return None


def navigateur(choix=None):
    """The browser to take the screenshots with: the argument, then CHROME, then a usual install location."""
    for candidate in (
        choix,
        os.environ.get("CHROME"),
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("Aucun navigateur trouvé : indique-le en argument ou avec la variable CHROME.")


# The demo content (conversations, tasks, proposal) exists in both languages: the README screenshots follow the
# interface language.
DEMO = {
    "fr": {
        "titres": ("Corriger les fautes du README", "Idée de nom pour le projet", "Expliquer une erreur de pip"),
        "taches": ("Relire le README", "Corriger les fautes", "Lancer les tests"),
        "demande": "Relis le README du projet et corrige les fautes d'orthographe, sans toucher au reste.",
        "lecture": "1\t# Mon projet\n2\tUn petit outil pour classer ses photos par date.\n3\tIl a été écrit en Python et ne demande aucune dépendence.",
        "faute": ("dépendence", "dépendance"),
        "ecriture": "Modifié : README.md. Ancienne version sauvegardée.\nVérification : syntaxe correcte.",
        "reponse": "C'est fait : j'ai corrigé **une faute** dans `README.md`.\n\n- « dépendence » est devenu « dépendance » (ligne 3)\n- le reste du fichier est resté identique\n\nLa version précédente est gardée : le bouton **↩ Annuler** la remet en place. Veux-tu que je lance aussi les tests ?",
        "machine": "démonstration",
        "phrase": "Écrit et corrige du code de façon fiable ; pour 12 à 16 Go de mémoire vidéo.",
        "raison": "Mieux noté pour ce rôle (8 contre 7).",
    },
    "en": {
        "titres": ("Fix the README typos", "Name ideas for the project", "Explain a pip error"),
        "taches": ("Read the README", "Fix the typos", "Run the tests"),
        "demande": "Read the project's README and fix the spelling mistakes, without touching anything else.",
        "lecture": "1\t# My project\n2\tA small tool to sort your photos by date.\n3\tIt was written in Python and needs no dependancy.",
        "faute": ("dependancy", "dependency"),
        "ecriture": "Modified: README.md. Old version saved.\nCheck: syntax is correct.",
        "reponse": "Done: I fixed **one typo** in `README.md`.\n\n- « dependancy » became « dependency » (line 3)\n- the rest of the file is unchanged\n\nThe previous version is kept: the **↩ Undo** button puts it back. Shall I run the tests too?",
        "machine": "demo",
        "phrase": "Writes and fixes code reliably; for 12 to 16 GB of video memory.",
        "raison": "Better rated for this role (8 against 7).",
    },
}


def conversation_demo(ident, titre, minutes, langue="fr"):
    """A demo conversation that is `minutes` old, in the language `langue`, in the format of stored conversations."""
    texts = DEMO[langue]
    now = time.strftime("%Y-%m-%dT%H:%M:%S.000", time.localtime(time.time() - minutes * 60))
    return {
        "id": ident,
        "titre": titre,
        "date": now,
        "maj": now,
        "resume": "",
        "travail": "principal",
        "epingle": ident == "a1b2c3d4",
        "taches": [
            {"texte": texts["taches"][0], "etat": "fait"},
            {"texte": texts["taches"][1], "etat": "en_cours"},
            {"texte": texts["taches"][2], "etat": "a_faire"},
        ],
        "messages": [
            {"role": "user", "content": texts["demande"]},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"function": {"name": "lire", "arguments": {"chemin": "README.md"}}}],
            },
            {"role": "tool", "tool_name": "lire", "content": texts["lecture"]},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "function": {
                            "name": "modifier",
                            "arguments": {
                                "chemin": "README.md",
                                "ancien": texts["faute"][0],
                                "nouveau": texts["faute"][1],
                            },
                        }
                    }
                ],
            },
            {"role": "tool", "tool_name": "modifier", "content": texts["ecriture"]},
            {"role": "assistant", "content": texts["reponse"]},
        ],
    }


@contextlib.contextmanager
def serveur_demo(variables=None, niveau="local"):
    """A real Lutin server in a temporary folder (fake Ollama, sample conversation); yields (port, temporary folder).

    `variables` completes the environment (e.g. LUTIN_LANGUE); `niveau` is "local" or "reseau" (the server then
    listens on every address of the machine).
    """
    # A path without a user name: it shows at the bottom of the screenshot.
    base = Path(os.environ.get("PUBLIC") or tempfile.gettempdir())
    tmp = Path(tempfile.mkdtemp(prefix="demo-", dir=str(base)))
    server = None
    try:
        ollama = ThreadingHTTPServer(("127.0.0.1", 0), FauxOllama)
        threading.Thread(target=ollama.serve_forever, daemon=True).start()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        home = tmp / "home"
        language = (variables or {}).get("LUTIN_LANGUE", "fr")
        # The server runs from the source tree, which would show "0.0.0+source" in the sidebar: a fake installation record (metadata only, in the
        # temporary folder) gives it the version being prepared, from tools/release_channel.json. Nothing in the product is overridden.
        target = json.loads((RACINE / "tools" / "release_channel.json").read_text(encoding="utf-8")).get("target", "")
        if target:
            record = tmp / "metadata" / ("lutin-%s.dist-info" % target)
            record.mkdir(parents=True)
            (record / "METADATA").write_text(
                "Metadata-Version: 2.1\nName: lutin\nVersion: %s\n" % target, encoding="utf-8"
            )
        env = dict(
            os.environ,
            LUTIN_HOME=str(home),
            OLLAMA_URL="http://127.0.0.1:%d" % ollama.server_address[1],
            PYTHONPATH=os.pathsep.join([str(SRC), str(tmp / "metadata")]),
            LUTIN_SANS_GARDE="1",
            LUTIN_DEMO="1",
            PYTHONIOENCODING="utf-8",
            **(variables or {}),
        )
        for folder in ("config", "donnees/conversations", "memoire", "cache"):
            (home / folder).mkdir(parents=True)
        # The machine taking the screenshots may be short of memory and disk: the thresholds are low on purpose.
        (home / "donnees" / "reglages.json").write_text(
            json.dumps({"seuil_ram_go": 0.5, "seuil_disque_go": 1.0, "plafond_donnees_go": 50.0}), encoding="utf-8"
        )
        (tmp / ("Project" if language == "en" else "Projet")).mkdir()
        (tmp / "Documents").mkdir()
        (home / "config" / "config.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "installe": True,
                    "verifier_maj": False,
                    "securite": {
                        "niveau": niveau,
                        "port": port,
                        "url_publique": "",
                        "proxy_ips": [],
                        "ecoute": "0.0.0.0" if niveau == "reseau" else "",
                    },
                    "emplacements": {
                        "modeles": "",
                        "travail": str(tmp / ("Project" if language == "en" else "Projet")),
                        "travaux": [{"id": "documents", "nom": "Documents", "chemin": str(tmp / "Documents")}],
                        "travail_actif": "",
                    },
                    "modeles": {"choisis": {"polyvalent": "qwen3:8b", "code": "qwen2.5-coder:7b"}, "ignores": []},
                }
            ),
            encoding="utf-8",
        )
        for (ident, minutes), title in zip(
            (("a1b2c3d4", 2), ("b2c3d4e5", 95), ("c3d4e5f6", 1500)), DEMO[language]["titres"], strict=False
        ):
            (home / "donnees" / "conversations" / (ident + ".json")).write_text(
                json.dumps(conversation_demo(ident, title, minutes, language), ensure_ascii=False), encoding="utf-8"
            )
        (home / "cache" / "bench.json").write_text(
            json.dumps(
                {
                    "qwen3:8b": {
                        "modele": "qwen3:8b",
                        "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "machine": DEMO[language]["machine"],
                        "complet": True,
                        "notes": {},
                        "resultats": {
                            "vitesse": {"tok_s": 54.2, "charge_s": 2.1},
                            "outils": {"points": 3, "sur": 3},
                            "code": {"points": 4, "sur": 4},
                            "francais": {"points": 2, "sur": 2},
                            "consignes": {"points": 1, "sur": 1},
                        },
                    }
                }
            ),
            encoding="utf-8",
        )
        (home / "cache" / "propositions.json").write_text(
            json.dumps(
                {
                    "date": time.time(),
                    "erreurs": [],
                    "catalogue": "absent",
                    "propositions": [
                        {
                            "cle": "nouveau:code:qwen2.5-coder:14b",
                            "type": "nouveau",
                            "role": "code",
                            "modele": "qwen2.5-coder:14b",
                            "ancien": "qwen2.5-coder:7b",
                            "go": 9,
                            "phrase": DEMO[language]["phrase"],
                            "raison": DEMO[language]["raison"],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        server = subprocess.Popen(
            [sys.executable, "-B", "-m", "lutin", "serve", "--sans-navigateur", "--sans-superviseur"],
            cwd=tempfile.gettempdir(),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        console = home / "donnees" / "console.json"
        start = time.time()
        while time.time() - start < 60 and not console.is_file():
            time.sleep(0.3)
        if not console.is_file():
            raise SystemExit("Le serveur de démonstration n'a pas démarré.")
        time.sleep(1.5)
        yield port, tmp
    finally:
        if server:
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()
        shutil.rmtree(tmp, ignore_errors=True)


def principal(choix=None):
    """The English screenshots are called capture-*.png (README.md), the French ones capture-*.fr.png (README.fr.md)."""
    chrome = navigateur(choix)
    ASSETS.mkdir(exist_ok=True)
    # The new interface (/app/, frontend/: it must be built first, npm run build).
    pages = (
        ("capture-app-chat", "app/#/chat/a1b2c3d4", "1440,900"),
        ("capture-app-models", "app/#/models", "1440,900"),
        ("capture-app-settings", "app/#/settings/general", "1440,900"),
        ("capture-app-agents", "app/#/automations/tasks", "1440,900"),
    )
    for language, suffix in (("en", ""), ("fr", ".fr")):
        with serveur_demo({"LUTIN_LANGUE": language}) as (port, tmp):
            for base, anchor, size in pages:
                name = base + suffix + ".png"
                profile = tmp / ("profil-" + name)
                subprocess.run(
                    [
                        chrome,
                        "--headless=new",
                        "--disable-gpu",
                        "--no-sandbox",
                        "--hide-scrollbars",
                        "--force-device-scale-factor=1",
                        "--user-data-dir=" + str(profile),
                        "--window-size=" + size,
                        "--virtual-time-budget=8000",
                        "--screenshot=" + str(ASSETS / name),
                        "http://127.0.0.1:%d/%s" % (port, anchor),
                    ],
                    capture_output=True,
                    timeout=120,
                )
                print("✔ assets/" + name if (ASSETS / name).is_file() else "✘ " + name)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    principal(sys.argv[1] if len(sys.argv) > 1 else None)
