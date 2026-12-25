"""Regenerate the README screenshots (assets/capture-*.png) with a demonstration environment: fake Ollama, fictitious
machine, sample project, no real data.

    python tools/captures.py [navigateur]
    python tools/captures.py --all FOLDER [navigateur]    every screen, dark and light, into FOLDER: to look at them

It starts a real Lutin server in a temporary folder, then Chrome (or Edge, Chromium) without a screen takes the
screenshots; the conversation of the first one is held for real, with its approvals. Nothing is written outside assets/
(or FOLDER) and the temporary folder. The interface must be built first (frontend/: npm run build).
"""

import base64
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

import capture_scenes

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
            title = next((t for t in DEMO.values() if t["demande"][:40] in body.decode("utf-8", "replace")), None)
            if request.get("stream") is False and title:  # the title of the conversation of the screenshots
                return self._json({"message": {"role": "assistant", "content": title["titre"]}, "done": True})
            if request.get("stream") is False:
                return self._json(
                    {"message": {"role": "assistant", "content": "Résumé de démonstration."}, "done": True}
                )
            if (scripted := demo_turn(request.get("messages") or [])) is not None:
                payload = (json.dumps(scripted) + "\n").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return None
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


def demo_turn(messages):
    """What the fake model does with the request of the screenshots: read the README, fix it, say so. None for any other."""
    asked = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    texts = next((t for t in DEMO.values() if asked >= 0 and t["demande"] in str(messages[asked].get("content"))), None)
    if texts is None:
        return None
    path = {"chemin": "README.md"}
    fault, fixed = texts["faute"]
    steps = (
        {"content": "", "tool_calls": [{"function": {"name": "lire", "arguments": path}}]},
        {
            "content": "",
            "tool_calls": [
                {"function": {"name": "modifier", "arguments": {**path, "ancien": fault, "nouveau": fixed}}}
            ],
        },
        {"content": texts["reponse"]},
    )
    done = sum(m.get("role") == "tool" for m in messages[asked:])
    message = {"role": "assistant", **steps[min(done, 2)]}
    return {
        "message": message,
        "done": True,
        "prompt_eval_count": 1840,
        "eval_count": 96,
        "eval_duration": 1_771_000_000,
    }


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
        "titre": "Relire le README",
        "suite": (
            "",
            "## Utilisation",
            "",
            "    python trier.py Photos",
            "",
            "Les photos sont copiées, jamais supprimées.",
        ),
        "projet": "Tri de photos",
        "carte": (
            (
                "Lire la date des photos",
                "exif",
                "L'appareil écrit la date dans l'EXIF ; sinon, prends celle du fichier.",
            ),
            ("Photos sans date", "exif", "Les captures d'écran n'ont pas d'EXIF : range-les à part."),
            ("Fuseau horaire des vacances", "exif", "Le décalage horaire se lit dans l'EXIF des téléphones récents."),
            ("Trouver les doublons", "doublons", "Compare d'abord la taille, puis l'empreinte du contenu."),
            (
                "Doublons retouchés",
                "doublons",
                "Une photo recadrée n'est pas un doublon exact : propose, ne supprime pas.",
            ),
            ("Dossiers par année", "dossiers", "Un dossier par année, un sous-dossier par mois."),
            ("Nommer les dossiers", "dossiers", "Mets le mois en chiffres devant : 07-juillet."),
            ("Dossiers en lecture seule", "dossiers", "Copie d'abord, vérifie, puis propose de libérer la place."),
            ("Une fenêtre simple", "interface", "Une seule fenêtre : choisir, voir l'aperçu, ranger."),
            ("Aperçu avant de ranger", "interface", "Montre où ira chaque photo avant de la déplacer."),
        ),
        "decisions": (
            "Ne jamais supprimer une photo : la déplacer dans un dossier à vérifier.",
            "Classer par année puis par mois.",
        ),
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
        "titre": "Proofread the README",
        "suite": ("", "## Usage", "", "    python sort.py Photos", "", "Photos are copied, never deleted."),
        "projet": "Photo sorter",
        "carte": (
            (
                "Read the date of the photos",
                "exif",
                "The camera writes the date in the EXIF; else take the date of the file.",
            ),
            ("Photos without a date", "exif", "Screenshots have no EXIF: put them aside."),
            ("Time zone of the holidays", "exif", "The time difference is in the EXIF of recent phones."),
            ("Find the duplicates", "duplicates", "Compare the size first, then the hash of the content."),
            ("Retouched duplicates", "duplicates", "A cropped photo is not an exact duplicate: suggest, never delete."),
            ("Folders by year", "folders", "One folder per year, one per month inside."),
            ("Name the folders", "folders", "Put the month as a number first: 07-July."),
            ("Read-only folders", "folders", "Copy first, check, then offer to free the space."),
            ("One simple window", "interface", "A single window: choose, preview, sort."),
            ("Preview before sorting", "interface", "Show where each photo goes before it is moved."),
        ),
        "decisions": ("Never delete a photo: move it to a folder to check.", "Sort by year, then by month."),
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


def seed_the_day(texts):
    """What happened these last hours, in the records Lutin keeps: the timeline of the Log."""
    from lutin import action_log, observatory, outbound_log, scheduled_tasks

    now = time.time()

    def date(seconds, form="%Y-%m-%dT%H:%M:%S"):
        return time.strftime(form, time.localtime(now - seconds))

    hour = 3600
    turns, actions = [], []
    for number, (hours, calls) in enumerate(
        ((21, 4), (20.2, 2), (17, 7), (9.5, 3), (8.8, 9), (6.1, 2), (4, 5), (1.7, 6), (0.4, 3))
    ):
        conversation = "d0c0%04x" % (number % len(texts["carte"]))
        for call in range(calls):
            end = hours * hour - call * 80
            turns.append(
                {
                    "type": "tour",
                    "conv": conversation,
                    "modele": "qwen3.6:27b",
                    "jetons": 420 + 60 * call,
                    "duree_s": 55,
                }
                | {"quand": date(end, "%Y-%m-%d %H:%M:%S")}
            )
            if call % 2:
                name = FILES[(number + call) % len(FILES)]
                actions.append(
                    {"ts": date(end), "conversation": conversation, "outil": "modifier", "cible": name, "issue": "ok"}
                )
    for path, lines in ((observatory._path(), turns), (action_log.log_path(), actions)):
        path.parent.mkdir(parents=True, exist_ok=True)
        lines.sort(key=lambda line: line.get("quand") or line["ts"])
        path.write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8")
    for hours, status in ((8.7, "done"), (4, "done"), (3.9, "failed"), (1.6, "done")):
        sent = {"kind": "model", "service": "Mistral", "place": "internet", "host": "api.mistral.ai", "cost": 0.0042}
        outbound_log._append(
            {"id": outbound_log._new_id(), "at": date(hours * hour), **sent, "status": status, "seconds": 9}
        )
    for name, at, minutes in ((texts["taches"][0], "07:30", 6), (texts["taches"][1], "12:00", 14)):
        task = scheduled_tasks.add(name, name, at, [0, 1, 2, 3, 4])
        runs = [
            {"date": date(h * hour), "etat": state, "duree_s": minutes * 60, "erreur": ""}
            for h, state in ((2.6, "ok"), (14, "ok" if minutes < 10 else "erreur"))
        ]
        last = {"derniere_exec": runs[0]["date"], "derniere_etat": runs[0]["etat"]}
        scheduled_tasks.modify(task["id"], historique=runs, actif=False, **last)


# what the conversations of the sample project changed: the files of its map
FILES = ["src/exif.py", "src/tri.py", "src/doublons.py", "tests/test_tri.py", "README.md", "config.toml", "src/cli.py"]


def seed(language):
    """The sample project, written by Lutin itself in the home folder of the environment: its conversations, the
    decisions taken and its map. Run as `captures.py --seed LANGUAGE`, before the server starts."""
    sys.path.insert(0, str(SRC))
    os.environ["LUTIN_CONFIG"] = str(Path(os.environ["LUTIN_HOME"]) / "config" / "config.json")  # as `lutin serve` does
    from lutin import core, map_jobs, memory_store, projects, store

    home = Path(os.environ["LUTIN_HOME"]).resolve()
    if home not in Path(core.DATA).resolve().parents:
        raise SystemExit("Refusé : les données d'exemple iraient hors du dossier de démonstration.")
    projects.sync(core.read_config())  # the projects first: a conversation is filed in one that exists
    texts = DEMO[language]
    word = "Mots-clés" if language == "fr" else "Keywords"
    by_text = {text: topic for _title, topic, text in texts["carte"]}
    for number, (title, _topic, text) in enumerate(texts["carte"]):
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 86400 * (2 + number * 3)))
        messages = [{"role": "user", "content": title + " ?"}, {"role": "assistant", "content": text}]
        conversation = {
            "id": "d0c0%04x" % number,
            "titre": title,
            "maj": when,
            "travail": "photos",
            "messages": messages,
        }
        changed = [FILES[number % len(FILES)], FILES[(number * 3 + 1) % len(FILES)]]
        conversation["annulables"] = [
            {"id": "demo-%d" % number, "fichiers": changed, "commandes": [], "date": int(time.time()) - 86400 * number}
        ]
        store.write(conversation)
    for text in texts["decisions"]:
        memory_store.add(text, author="user", scope="project", project="photos", kind="decision", source="page")

    def summarise(messages):
        content = messages[-1]["content"]
        found = [(t, topic) for t, topic in by_text.items() if t in content]
        topic = found[0][1] if found else next((t for t in by_text.values() if t in content), "exif")
        return "%s\n%s : %s" % (" ".join(t for t, _topic in found[:3]) or topic, word, topic)

    seed_the_day(texts)
    capture_scenes.seed(language)
    map_jobs.set_state("photos", map_jobs.ON)
    while map_jobs.run_one("photos", summarise) is not None:
        pass


@contextlib.contextmanager
def serveur_demo(variables=None, niveau="local", projet=False):
    """A real Lutin server in a temporary folder (fake Ollama, sample conversation); yields (port, temporary folder).

    `variables` completes the environment (e.g. LUTIN_LANGUE); `niveau` is "local" or "reseau" (the server then
    listens on every address of the machine); `projet` adds a sample project with its map.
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
        works = [{"id": "documents", "nom": "Documents", "chemin": str(tmp / "Documents")}]
        if projet:
            (tmp / "Photos").mkdir()
            works.append({"id": "photos", "nom": DEMO[language]["projet"], "chemin": str(tmp / "Photos")})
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
                        "travaux": works,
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
        if projet:
            done = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--seed", language], env=env)
            if done.returncode:
                raise SystemExit("Le projet de démonstration n'a pas pu être écrit.")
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


READY = (
    "!document.querySelector('.skeleton, .loading') && document.getAnimations().every(a => a.playState !== 'running'"
    " || a.effect.getComputedTiming().iterations === Infinity)"
)
# Every screen (frontend/src/lib/areas.ts, menu_groups.ts), for --all.
SCREENS = (
    "chat",
    "map/photos",
    "journal/timeline",
    "projects",
    *(
        "projects/%s/photos" % p
        for p in ("overview", "instructions", "decisions", "tools", "permissions", "git", "folder")
    ),
    *("memory/" + p for p in ("memories", "waiting", "context", "documents", "checkup", "learning")),
    *("agents/" + p for p in ("overview", "goals", "missions", "team", "jobs")),
    *("automations/" + p for p in ("automation", "tasks", "recipes", "notifications")),
    *("models/" + p for p in ("installed", "recommended", "search", "measures", "engines", "online")),
    *("machines/" + p for p in ("health", "limits", "paired", "lending", "devices", "api")),
    *("extensions/" + p for p in ("store", "skills", "connectors", "addons", "prompts")),
    *("journal/" + p for p in ("sends", "permissions", "budget")),
    *("settings/" + p for p in ("general", "knowledge", "tools", "safety", "data", "diagnostics", "advanced")),
)


class Studio:
    """A browser on a demonstration server, and the pictures it takes."""

    def __init__(self, chrome, port, tmp, folder, size="1440,900"):
        sys.path.insert(0, str(RACINE / "tests"))
        import cdp

        self.base, self.folder = "http://127.0.0.1:%d/app/" % port, Path(folder)
        self.page = cdp.Page(chrome, tmp / "profile", size)
        self.page.commande("Emulation.setScrollbarsHidden", hidden=True)
        self.opened = False
        width, height = (int(n) for n in size.split(","))
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False
        )

    def open(self, place, theme="dark"):
        if self.opened:
            self.page.evaluer("location.hash = %s" % json.dumps("#/" + place))
        else:
            self.page.aller(self.base + "#/" + place)
            self.opened = True
        self.page.evaluer("document.documentElement.dataset.theme = '%s'" % theme)
        self.page.attendre("!!document.querySelector('main')")
        time.sleep(1.2)
        self.page.attendre(READY)

    def take(self, name):
        data = self.page.commande("Page.captureScreenshot", format="png")["data"]
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / (name + ".png")).write_bytes(base64.b64decode(data))
        print("✔ " + name + ".png")

    def talk(self, language):
        """The request of the screenshots, answered for real: the file is read, changed once approved, and can be undone."""
        texts, page = DEMO[language], self.page
        page.evaluer(
            "(() => { const box = document.querySelector('#message'); box.value = %s;"
            " box.dispatchEvent(new Event('input', {bubbles: true})); })()" % json.dumps(texts["demande"])
        )
        page.attendre("!document.querySelector('.composer button[type=submit]').disabled")
        page.evaluer("document.querySelector('.composer button[type=submit]').click()")
        page.attendre("!!document.querySelector('.card .button.primary')")
        page.evaluer("document.querySelector('.card .button.primary').click()")
        page.attendre("!!document.querySelector('.changes')")
        return page.evaluer("location.hash").removeprefix("#/")

    def beside(self, place, inside, theme="dark"):
        """The creation of a conversation, opened beside it."""
        self.open(place, theme)
        self.page.attendre("!!document.querySelector('.creation-card')")
        self.page.evaluer("document.querySelector('.creation-card').click()")
        self.page.attendre("!!document.querySelector('.creation-panel %s')" % inside)
        time.sleep(1.5)
        self.page.evaluer("document.activeElement?.blur()")

    def compare(self, language):
        """The changed file opened, what it was beside what it is."""
        for words in {"fr": ("Les voir", "Comparer"), "en": ("See them", "Compare")}[language]:
            button = "[...document.querySelectorAll('.changes button')].find(b => b.innerText.startsWith('%s'))" % words
            self.page.attendre("!!" + button)
            self.page.evaluer(button + ".click()")
        self.page.attendre("!!document.querySelector('.compare-panel .row')")
        time.sleep(0.8)
        self.page.evaluer("document.activeElement?.blur()")


def everything(folder, chrome, language="fr"):
    """Every screen in both themes, wide and on a phone: a review by eye."""
    for size, suffix in (("1440,900", ""), ("390,844", "-phone")):
        with serveur_demo({"LUTIN_LANGUE": language}, projet=True) as (port, tmp):
            studio = Studio(chrome, port, tmp, folder, size)
            try:
                write_readme(tmp, language)
                studio.open("chat")
                conversation = studio.talk(language)
                for theme in ("dark", "light"):
                    for place in (conversation, *SCREENS):
                        studio.open(place, theme)
                        name = "conversation" if place == conversation else place.replace("/", "-")
                        studio.take("%s%s-%s" % (name, suffix, theme))
                print("errors of the page:", studio.page.erreurs)
            finally:
                studio.page.fermer()


def write_readme(tmp, language):
    lines = [line.split("\t", 1)[1] for line in DEMO[language]["lecture"].splitlines()]
    lines += DEMO[language]["suite"]
    (tmp / ("Project" if language == "en" else "Projet") / "README.md").write_text("\n".join(lines) + "\n", "utf-8")


def principal(choix=None):
    """The English screenshots are called capture-*.png (README.md), the French ones capture-*.fr.png (README.fr.md)."""
    chrome = navigateur(choix)
    for language, suffix in (("en", ""), ("fr", ".fr")):
        with serveur_demo({"LUTIN_LANGUE": language}, projet=True) as (port, tmp):
            studio = Studio(chrome, port, tmp, ASSETS)
            try:
                write_readme(tmp, language)
                studio.open("chat")
                conversation = studio.talk(language)
                studio.open(conversation)
                studio.take("capture-app-chat" + suffix)
                studio.beside("chat/" + capture_scenes.PAGE_CONVERSATION, "iframe")
                studio.take("capture-app-creation" + suffix)
                studio.beside("chat/" + capture_scenes.RESEARCH_CONVERSATION, ".markdown h3", "light")
                studio.take("capture-app-research" + suffix)
                studio.open("map/photos")
                studio.take("capture-app-map" + suffix)
                studio.open("models/recommended")
                studio.take("capture-app-models" + suffix)
                studio.open(conversation, "light")
                studio.compare(language)
                studio.take("capture-app-compare" + suffix)
            finally:
                studio.page.fermer()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    arguments = sys.argv[1:]
    if arguments[:1] == ["--seed"]:
        seed(arguments[1])
    elif arguments[:1] == ["--all"]:
        everything(arguments[1], navigateur(arguments[2] if len(arguments) > 2 else None))
    else:
        principal(arguments[0] if arguments else None)
