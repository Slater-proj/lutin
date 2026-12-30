"""The console itself: the welcome, the conversation, the commands. It talks to the server as the page does (`/api/v1`)."""

import getpass
import os
import queue
import re
import signal
import socket
import threading
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from .. import __version__
from ..client import ClientError
from ..i18n import t
from . import screen as sc
from .editor import Editor, choose
from .markdown import Answer
from .options import OptionsMixin

STARTS_S = 120  # a first start on a slow disk
TICK_S = 0.1
SPIN = "✶✸✹✺✹✷"
SHOWN_ROWS = 30  # of a change to agree to, before « see everything »
APPEARS_S = 5  # what was just asked shows among the downloads within that time
WATCH_S = 2  # how often the downloads are read while one runs

# The names the page gives to the tools of every day; the others keep theirs.
TOOLS = {
    "lister": "Lister un dossier",
    "lire": "Lire un fichier",
    "lire_plusieurs": "Lire plusieurs fichiers",
    "chercher": "Chercher dans les fichiers",
    "trouver": "Trouver des fichiers",
    "symboles": "Repérer les symboles du code",
    "calculer": "Calculer",
    "rappeler": "Rappeler un souvenir",
    "web_chercher": "Chercher sur le web",
    "web_lire": "Lire une page web",
    "memoriser": "Mémoriser",
    "taches": "Mettre à jour les tâches",
    "ecrire": "Écrire un fichier",
    "modifier": "Modifier un fichier",
    "modifier_plusieurs": "Modifier plusieurs fichiers",
    "creer_document": "Créer un document",
    "executer": "Lancer une commande",
    "commande_suivie": "Lancer une commande longue",
    "demander": "Poser des questions",
}
MODES = (
    ("general", "Général", "tout faire : écrire, chercher, travailler dans tes fichiers"),
    ("technical", "Technique", "le code, les commandes et l'administration"),
    ("scenario", "Écriture", "histoires, scénarios et textes longs"),
    ("research", "Recherche", "des réponses sourcées"),
    ("chat", "Discussion", "parler, sans aucun outil"),
)


@dataclass
class Command:
    name: str
    others: tuple
    takes: str  # what may follow it, shown in the menu
    help: str
    run: object


def size(count):
    """« 4,7 Go » for a number of bytes, in the language of Lutin."""
    from ..i18n import language

    unit, value = "Mo", count / 1e6
    if value >= 1000:
        unit, value = "Go", value / 1000
    text = f"{value:.1f}" if value < 10 else f"{value:.0f}"
    return (text.replace(".", ",") + " " + unit) if language() == "fr" else text + " " + unit.replace("o", "B")


class Console(OptionsMixin):
    def __init__(self, client, keys, screen=None, host=None, folder=None, opener=webbrowser.open):
        self.client, self.keys, self.host = client, keys, host
        self.screen = screen or sc.Screen()
        self.live = sc.Live(self.screen)
        self.folder = Path(folder or Path.cwd())
        self.opener = opener
        self.conversation, self.title = "", ""
        self.mode, self.sent_mode, self.thinking = "general", None, False
        self.attached, self.ahead, self.answered = [], "", ""
        self.options, self.online = {}, None  # chosen for this conversation (options.py)
        self.status, self.window = {}, (0, 0)
        self.downloads, self.speeds, self.watching = [], {}, threading.Event()
        self.commands = self._commands()
        self.editor = Editor(self.screen, self.live, keys, self.commands, self.footer)

    def _commands(self):
        def one(name, others, takes, text, run):
            return Command(name, others, takes, text, run)

        return [
            one(t("nouvelle"), ("nouvelle", "new"), "", t("commencer une nouvelle conversation"), self.do_new),
            one("conversations", ("liste", "list", "reprendre", "resume"), "", t("reprendre une conversation"), self.do_conversations),
            one(t("modele"), ("modele", "model"), "", t("choisir le modèle qui répond"), self.do_model),
            one(t("telecharger"), ("telecharger", "download"), "", t("télécharger un modèle adapté à cette machine"), self.do_download),
            one(t("dossier"), ("dossier", "folder", "projet", "project"), "", t("choisir le dossier où Lutin travaille"), self.do_folder),
            one(t("joindre"), ("joindre", "attach"), t("<fichier>"), t("joindre un fichier au prochain message"), self.do_attach),
            one(t("lieu"), ("lieu", "place", "where"), "", t("où répondre, pour cette conversation : ici ou en ligne"), self.do_place),
            one(t("reglages"), ("reglages", "settings"), t("<mots>"), t("voir et changer un réglage"), self.do_settings),
            one(t("fichiers"), ("fichiers", "files", "ouvrir", "open"), "", t("les fichiers de la dernière demande : ouvrir, remettre comme avant"), self.do_files),
            one("mode", (), "", t("général, technique, écriture, recherche, discussion"), self.do_mode),
            one(t("reflexion"), ("reflexion", "think"), "", t("laisser le modèle réfléchir avant de répondre, ou non"), self.do_thinking),
            one(t("etat"), ("etat", "state"), "", t("la machine, le moteur, les téléchargements"), self.do_state),
            one("page", ("page", "web"), "", t("ouvrir Lutin dans le navigateur"), self.do_page),
            one(t("aide"), ("aide", "help"), "", t("tout ce que la console sait faire"), self.do_help),
            one(t("quitter"), ("quitter", "quit", "exit", "q"), "", t("sortir"), lambda _text: False),
        ]  # fmt: skip

    # ---------------------------------------------------------------------------------------------------- small helpers
    def say(self, *lines):
        self.screen.say(*lines)

    def note(self, text, style="dim"):
        rows = sc.wrap([(sc.clean(text), style)], self.screen.columns(), [("  ", "")], [("  ", "")])
        self.say(*rows)

    def wrong(self, text):
        self.say(*sc.wrap([(sc.clean(text), "")], self.screen.columns(), [("✘ ", "bad")], [("  ", "")]), [])

    def pick(self, title, options, **how):
        return choose(self.screen, self.live, self.keys, title, options, **how)

    def refresh(self):
        self.status = self.client.get("/status")

    def model_shown(self):
        if self.online:
            return "☁ " + self.online["model"]
        if self.status.get("automatic") and self.status.get("installed_models"):
            return "Auto"
        return self.status.get("model") or t("aucun modèle")

    def folder_shown(self):
        path = str((self.status.get("workspace") or {}).get("path") or "")
        home = str(Path.home())
        return "~" + path[len(home) :] if path.startswith(home) else path

    def footer(self):
        """The line under the box: what comes down, else who answers and where."""
        running = [item for item in self.downloads if item.get("state") == "running"]
        if running:
            item = running[0]
            parts = [item.get("name", "")]
            if item.get("total"):
                parts.append(f"{100 * item['done'] // item['total']} %")
                parts.append(f"{size(item['done'])} / {size(item['total'])}")
                speed = self.speeds.get(item["id"], 0)
                if speed > 0:
                    parts.append(size(speed) + "/s")
            elif item.get("text"):
                parts.append(sc.clean(item["text"]))
            more = f"  +{len(running) - 1}" if len(running) > 1 else ""
            return [("↓ ", "accent"), (" · ".join(parts) + more, "")]
        named = next(name for word, name, _text in MODES if word == self.mode)
        parts = [t(named), self.model_shown(), self.folder_shown()]
        if self.window[1]:
            parts.append(t("conversation remplie à {} %").format(100 * self.window[0] // self.window[1]))
        spans = [(" · ".join(part for part in parts if part), "dim")]
        if self.attached:
            spans.append(("  + " + ", ".join(name for _ident, name in self.attached), "accent"))
        return spans

    def _watch(self):
        """Follows what downloads, for the line under the box."""
        before = {}
        while not self.watching.wait(
            WATCH_S if any(i.get("state") == "running" for i in self.downloads) else 3 * WATCH_S
        ):
            try:
                items = self.client.get("/activity")["items"]
            except (ClientError, KeyError, ValueError, OSError):
                continue
            now, seen = time.monotonic(), {}
            for item in items:
                if item.get("state") == "running" and item.get("total"):
                    seen[item["id"]] = (now, item["done"])
                    if item["id"] in before and now > before[item["id"]][0]:
                        then, done = before[item["id"]]
                        self.speeds[item["id"]] = max(0, (item["done"] - done) / (now - then))
            before, self.downloads = seen, items

    # --------------------------------------------------------------------------------------------------------- the start
    def wait_for_server(self):
        """The spinner while the server starts. False when it did not, with the end of what it wrote."""
        began = time.monotonic()
        while time.monotonic() - began < STARTS_S:
            if self.client.is_available():
                self.live.clear()
                return True
            if self.host and not self.host.alive():
                break
            turn = int((time.monotonic() - began) / TICK_S)
            self.live.update([[(SPIN[turn % len(SPIN)] + " ", "gold"), (t("Lutin se réveille…"), "")]])
            key = self.keys.read(TICK_S * 2)
            if key == ("key", "ctrl_c"):
                break
        self.live.clear()
        self.wrong(t("Lutin n'a pas démarré."))
        for line in self.host.last_lines() if self.host else []:
            self.note(line)
        return False

    def welcome(self):
        columns = min(self.screen.columns(), 84)
        hat = sc.hat(self.screen.level) if columns >= 60 else []
        known = [
            [("Lutin ", "title"), (self.status.get("version") or __version__, "dim")],
            [(t("Ton IA, sur ta machine."), "strong")],
            [],
            [
                (t("Modèle").ljust(9), "dim"),
                (self.model_shown(), ""),
                (" · " + (self.status.get("engine") or {}).get("name", ""), "dim"),
            ],
            [(t("Dossier").ljust(9), "dim"), (self.folder_shown(), "")],
            [("Page".ljust(9), "dim"), (self.client.address, "accent")],
        ]
        rows = [[*line, ("   ", ""), *text] for line, text in zip(hat, known, strict=False)] if hat else known
        self.say([], *self.screen.box([[], *rows, []], columns=columns))
        self.note(t("Écris ta demande. « / » montre les commandes, Échap arrête une réponse."))
        self.say([])
        new = self.status.get("new_version")
        if new:
            self.note(t("Lutin {} est disponible : lutin update.").format(new.get("version", "")), "gold")
        if not self.status.get("installed_models"):
            self.no_model()

    def no_model(self):
        self.say([(t("Aucun modèle n'est installé."), "strong")])
        self.note(t("Un modèle est le cerveau de Lutin : il se télécharge une fois, puis tout marche sans Internet."))
        self.do_download("")

    def run(self):
        """The conversation until the person leaves. Gives the exit code."""
        if not self.wait_for_server():
            return 1
        try:
            setup = self.client.get("/setup")
            if setup.get("adopt"):  # a machine that already has models starts with one of them
                self.client.send("/setup/adopt", {})
            self.refresh()
            self.answers_now()
        except ClientError as error:
            self.wrong(str(error))
            return 1
        threading.Thread(target=self._watch, daemon=True, name="console-suivi").start()
        try:
            self.welcome()
            if setup.get("needed"):
                self.first_settings()
            while True:
                start, self.ahead = self.ahead, ""
                text = self.editor.ask(start, t("Demande-moi quelque chose…"))
                if text is None:
                    if self.may_leave():
                        return 0
                    continue
                try:
                    if text.startswith("/") and self.is_command(text):
                        if self.command(text) is False and self.may_leave():
                            return 0
                    else:
                        self.send(text)
                except ClientError as error:
                    self.wrong(str(error))
        finally:
            self.watching.set()
            self.live.clear()

    def may_leave(self):
        """Leaving stops the server this console started: said when it would cut something."""
        running = [item for item in self.downloads if item.get("state") == "running"]
        if not self.host or not running:
            return True
        self.note(
            t("Un téléchargement est en cours ({}). Il reprendra où il en est la prochaine fois.").format(
                running[0].get("name", "")
            )
        )
        return self.pick(t("Sortir quand même ?"), [(t("Rester"), ""), (t("Sortir"), "")]) == 1

    # ------------------------------------------------------------------------------------------------------ the commands
    def is_command(self, text):
        """« /home/me/file is full » is a request, not a command: a command is one word."""
        return "/" not in text[1:].split(" ")[0]

    def command(self, text):
        word, _, rest = text[1:].partition(" ")
        word = word.casefold()
        found = next((one for one in self.commands if word == one.name or word in one.others), None)
        if found is None:
            self.wrong(t("Commande inconnue : /{}. « / » les montre toutes.").format(word))
            return None
        return found.run(rest.strip())

    def do_new(self, _text):
        self.conversation, self.title, self.sent_mode, self.window, self.attached = "", "", None, (0, 0), []
        self.options = {}
        self.answers_now()
        self.say([("─" * 24, "deep"), (" " + t("Nouvelle conversation"), "dim")], [])

    def do_conversations(self, text):
        path = "/conversations" + ("?q=" + urllib.parse.quote(text) if text else "")
        found = self.client.get(path)["conversations"][:100]
        if not found:
            self.note(t("Aucune conversation pour l'instant."))
            return
        shown = [
            (sc.cut(one.get("title") or t("(sans titre)"), 56), str(one.get("updated_at") or "")[:10]) for one in found
        ]
        at = self.pick(t("Reprendre quelle conversation ?"), shown, search=True)
        if at is None:
            return
        self.do_new("")
        self.conversation, self.title = found[at]["id"], found[at].get("title") or ""
        self.answers_now()
        messages = self.client.get("/conversations/" + self.conversation).get("messages") or []
        self.say([(self.title, "title")], [])
        spoken = [one for one in messages if one.get("role") in ("user", "assistant") and one.get("content")][-4:]
        for message in spoken:
            self.show_message(message)
        if messages:
            self.show_said(messages[-1])

    def show_message(self, message):
        if message["role"] == "user":
            self.say(
                *sc.wrap(
                    [(sc.clean(message["content"]), "strong")], self.screen.columns(), [("› ", "title")], [("  ", "")]
                ),
                [],
            )
            return
        answer = Answer(self.screen.columns())
        self.say(*answer.feed(str(message["content"])), *answer.end(), [])

    def do_model(self, text):
        known = self.client.get("/models")
        if text:
            self._use_model(text)
            return
        far = self.online_models()
        if not known["models"] and not far:
            self.no_model()
            return
        names = [one["name"] for one in known["models"]]
        options = [("Auto", t("Lutin choisit pour chaque question"))] if len(names) > 1 else []
        options += [(one["name"], size(one["size_bytes"]) if one.get("size_bytes") else "") for one in known["models"]]
        shift = len(options) - len(names)
        options += [(model, "☁ " + one["name"]) for one, model in far]
        start = (
            0
            if known.get("automatic") and shift
            else shift + (names.index(known["current"]) if known["current"] in names else 0)
        )
        if self.online:
            start = next(
                (shift + len(names) + at for at, (_one, model) in enumerate(far) if model == self.online["model"]),
                start,
            )
        at = self.pick(t("Quel modèle répond ?"), options, start=start, search=len(options) > 9)
        if at is None:
            return
        if at >= shift + len(names):
            self.use_online(*far[at - shift - len(names)])
            return
        if self.online:  # a model of this machine picked by hand: this conversation comes back here
            self.set_options(answer_place="" if self._place().get("everywhere") == "prefer_local" else "prefer_local")
        if at < shift:
            self.client.send("/settings", {"routing": True}, "PATCH")
            self.refresh()
            self.note(t("Lutin choisit le modèle à chaque question."))
        else:
            self._use_model(names[at - shift])

    def _use_model(self, name):
        self.client.send("/settings", {"model": name, "machine": ""}, "PATCH")
        self.refresh()
        self.note(t("Modèle : ") + self.model_shown())

    def do_download(self, text):
        engine = (self.status.get("engine") or {}).get("id", "")
        name, body = text, None
        if not text:
            self.live.update([[("  " + t("Lutin regarde ce que ta machine peut faire tourner…"), "dim")]])
            found = self._recommended(engine)
            self.live.clear()
            if not found:
                self.note(
                    t("Rien à proposer ici : la page Modèles montre tout le catalogue ({}).").format(
                        self.client.address
                    )
                )
                return
            options = [
                (
                    one["name"],
                    " · ".join(
                        filter(
                            None, (size(one["size_gb"] * 1e9) if one.get("size_gb") else "", one.get("summary") or "")
                        )
                    ),
                )
                for one in found
            ]
            at = self.pick(t("Quel modèle télécharger ?"), [*options, (t("Plus tard"), "")])
            if at is None or at == len(found):
                return
            chosen = found[at]
            name = chosen["name"]
            body = {"ref": chosen["id"], "revision": chosen.get("revision") or "", "confirm": True}
        if engine in ("ollama", "llamacpp") and "/" not in name:
            self.client.send("/models", {"name": name})
        elif body:
            self.client.send(f"/engines/{urllib.parse.quote(engine)}/models/downloads", body)
        else:
            self.note(t("Avec ce moteur, un modèle se choisit dans la page Modèles : {}").format(self.client.address))
            return
        self.follow_download(name)

    def _recommended(self, engine):
        for _try in range(20):  # the machine is still being measured during the first seconds
            answer = self.client.get(f"/engines/{urllib.parse.quote(engine)}/models/recommended")
            if not answer.get("detecting"):
                return [
                    one
                    for one in answer["models"]
                    if not one.get("installed") and (one.get("download") or {}).get("possible")
                ][:8]
            time.sleep(1)
        return []

    def follow_download(self, name):
        """The bar of a download, until it ends. Escape leaves it in the background: the line under the box goes on saying it."""
        began, first = time.monotonic(), None
        while True:
            items = self.client.get("/activity")["items"]
            item = next(
                (
                    one
                    for one in items
                    if name in (one.get("target", "").split("@")[0], one.get("target"))
                    and one["kind"] in ("model", "engine")
                ),
                None,
            )
            self.downloads = items
            if item is None and first is None and time.monotonic() - began < APPEARS_S:
                self.keys.read(TICK_S * 2)
                continue
            if item is None or item["state"] == "done":
                self.live.clear()
                self.say([("✔ ", "title"), (t("{} est installé.").format(name), "")], [])
                self._after_download(name)
                return
            if item["state"] == "failed":
                self.live.clear()
                self.wrong(item.get("text") or t("Le téléchargement a échoué."))
                return
            first = first if first is not None else item["done"]
            self.live.update(self.bar(item, item["done"] - first, time.monotonic() - began))
            for _step in range(5):
                key = self.keys.read(TICK_S * 2)
                if key and key[1] in ("escape", "ctrl_c"):
                    self.live.clear()
                    self.note(t("Le téléchargement continue, suis-le sous la zone de message."))
                    return

    def bar(self, item, moved, seconds):
        columns = min(self.screen.columns(), 84)
        done, total = item["done"], item["total"]
        speed = moved / seconds if seconds > 1 else 0
        texts = [size(done) + (" / " + size(total) if total else "")]
        if speed > 0:
            texts.append(size(speed) + "/s")
            left = (total - done) / speed / 60 if total else 0
            if left >= 1:
                texts.append(t("encore {} min").format(round(left)))
        wide = columns - 10
        part = done / total if total else 0
        full = int(wide * 8 * part)
        blocks = "█" * (full // 8) + ("" if full % 8 == 0 else " ▏▎▍▌▋▊▉"[full % 8])
        return [
            [("↓ ", "title"), (item["name"], "strong")],
            [
                ("  ", ""),
                (blocks, "accent"),
                ("░" * (wide - len(blocks)), "dim"),
                (f" {int(100 * part):3d} %", "strong"),
            ],
            [("  " + " · ".join(texts), "dim"), ("    " + t("Échap : continuer en arrière-plan"), "dim")],
        ]

    def _after_download(self, name):
        self.refresh()
        if self.status.get("model") not in (self.status.get("installed_models") or []):
            installed = self.status.get("installed_models") or []
            if installed:
                self._use_model(name if name in installed else installed[-1])

    def do_folder(self, text):
        known = self.client.get("/projects")
        projects = [one for one in known["projects"] if one.get("usable", True)]
        here = Path(text).expanduser() if text else self.folder
        listed = {self._same(one["path"]): one["id"] for one in projects}
        ident = listed.get(self._same(here))
        if not text:
            options = [(one["name"], one["path"]) for one in projects]
            add = ident is None
            if add:
                options.append((t("Ajouter le dossier où tu es"), str(here)))
            start = next((number for number, one in enumerate(projects) if one["id"] == known["current"]), 0)
            at = self.pick(t("Où Lutin travaille-t-il ?"), options, start=start)
            if at is None:
                return
            ident = projects[at]["id"] if at < len(projects) else None
        if ident is None:
            added = self.client.send("/projects", {"path": str(here.resolve())})
            ident = next((one["id"] for one in added["projects"] if self._same(one["path"]) == self._same(here)), None)
        if ident:
            self.client.send(f"/projects/{urllib.parse.quote(ident)}/select", {})
            if self.conversation:
                self.do_new("")  # a conversation keeps the folder it began in
        self.refresh()
        self.note(t("Dossier : ") + self.folder_shown())

    @staticmethod
    def _same(path):
        return os.path.normcase(os.path.realpath(str(path)))

    def do_attach(self, text):
        path = Path(text.strip("\"'")).expanduser()
        path = path if path.is_absolute() else self.folder / path
        if not text or not path.is_file():
            self.wrong(t("Indique un fichier : /joindre rapport.pdf"))
            return
        answer = self.client.upload("/attachments", path.read_bytes(), path.name)
        self.attached.append((answer["id"], answer.get("name") or path.name))
        self.note(t("{} partira avec ton prochain message.").format(path.name))

    def do_mode(self, text):
        words = [word for word, _name, _text in MODES]
        at = (
            words.index(text)
            if text in words
            else self.pick(
                t("Quel mode ?"), [(t(name), t(hint)) for _word, name, hint in MODES], start=words.index(self.mode)
            )
        )
        if at is not None:
            self.mode = words[at]
            self.note(t("Mode : ") + t(MODES[at][1]))

    def do_thinking(self, _text):
        self.thinking = not self.thinking
        self.note(t("Réflexion : ") + (t("activée") if self.thinking else t("coupée")))

    def do_page(self, _text):
        address = self.client.address
        if self.opener:
            self.opener(address)
            self.note(address)
            return
        # a server without a desktop: a text browser would open over the console
        port = urllib.parse.urlsplit(address).port
        self.note(t("Cette machine n'a pas d'écran. Depuis ton ordinateur, dans un terminal :"))
        self.say([(f"  ssh -L {port}:127.0.0.1:{port} {getpass.getuser()}@{socket.gethostname()}", "code")])
        self.note(t("puis ouvre {} dans ton navigateur.").format(address))

    def do_state(self, _text):
        self.refresh()
        machine = self.client.get("/machine")
        engine = self.status.get("engine") or {}
        rows = [
            [
                (t("Moteur").ljust(12), "dim"),
                (engine.get("name", ""), ""),
                (
                    " · " + (t("en marche") if engine.get("running") else t("arrêté")),
                    "accent" if engine.get("running") else "bad",
                ),
            ]
        ]
        rows.append([(t("Modèle").ljust(12), "dim"), (self.model_shown(), "")])
        if machine.get("detected"):
            free = machine.get("ram_free_gb")
            rows.append(
                [
                    (t("Mémoire").ljust(12), "dim"),
                    (self._gb(machine["ram_gb"]), ""),
                    (("  " + t("(libre : {})").format(self._gb(free))) if free else "", "dim"),
                ]
            )
            for card in machine.get("gpus") or []:
                memory = (
                    self._gb(card["memory_gb"])
                    if card.get("memory_gb") and not card.get("integrated")
                    else t("intégrée")
                )
                rows.append([(t("Carte").ljust(12), "dim"), (str(card.get("name", "")), ""), ("  " + memory, "dim")])
        rows.append([(t("Dossier").ljust(12), "dim"), (self.folder_shown(), "")])
        rows.append([("Page".ljust(12), "dim"), (self.client.address, "accent")])
        self.say(*self.screen.box(rows, columns=min(self.screen.columns(), 84)))
        for item in self.client.get("/activity")["items"]:
            if item["state"] == "running":
                self.say(*self.bar(item, 0, 0)[:2])
        self.say([])

    @staticmethod
    def _gb(value):
        return size(float(value) * 1e9)

    def do_help(self, _text):
        for one in self.commands:
            name = "/" + one.name + (" " + one.takes if one.takes else "")
            self.say([("  " + name.ljust(24), "accent"), (one.help, "")])
        self.say([])
        for keys, what in (
            (t("Entrée"), t("envoyer")),
            (t("Alt + Entrée"), t("aller à la ligne (ou finir la ligne par \\)")),
            ("↑ ↓", t("retrouver ce que tu as envoyé")),
            (t("Échap"), t("arrêter la réponse")),
            ("Ctrl + C", t("deux fois : sortir")),
        ):
            self.say([("  " + keys.ljust(24), "strong"), (what, "dim")])
        self.say([])
        self.note(
            t(
                "Tout le reste (agents, automatisations, mémoire, carte du projet) est dans la page : /page. Chaque commande de terminal : lutin --help."
            )
        )
        self.say([])

    # --------------------------------------------------------------------------------------------------------- an answer
    def send(self, text):
        """One message and its answer, then the questions it may end with."""
        body = {"message": text}
        while body:
            body = self._turn(body)

    def _turn(self, body):
        """One turn; the body of the next one when something is still to be done, else None."""
        if not self.conversation:
            self.conversation = self.client.send("/conversations", {})["id"]
            if self.options:
                self.client.send(f"/conversations/{self.conversation}/options", self.options, "PATCH")
        if self.sent_mode != (self.conversation, self.mode):
            self.client.send(f"/conversations/{self.conversation}/options", {"mode": self.mode}, "PATCH")
            self.sent_mode = (self.conversation, self.mode)
        body = {**body, "thinking": self.thinking}
        if self.online:
            body.update(engine=self.online["engine"], model=self.online["model"])
        if self.attached:
            body["attachments"] = [{"id": ident, "name": name} for ident, name in self.attached]
            self.attached = []
        self.say([])
        turn = Turn(self)
        turn.run(self.client.stream(f"/conversations/{self.conversation}/turns", body))
        form = self.client.get(f"/conversations/{self.conversation}/form").get("form")
        if form:
            answers = self.fill(form)
            return {"message": answers} if answers else None
        if turn.stopped:
            return None
        messages = self.client.get("/conversations/" + self.conversation).get("messages") or [{}]
        turn.unfinished = messages[-1].get("role") == "assistant" and messages[-1].get("unfinished") == "length"
        return self.after_turn(turn)

    def fill(self, form):
        """The questions of the model, one by one; the message that carries the answers, or "" when the person closes them."""
        self.say([(form.get("titre") or t("Quelques questions"), "title")])
        answers = {}
        for question in form["questions"]:
            given = self._question(question)
            if given is None:
                self.client.send(f"/conversations/{self.conversation}/form", {"id": form["id"], "dismiss": True})
                self.note(t("Questions fermées. Écris ce que tu veux."))
                return ""
            if given != "":
                answers[question["id"]] = given
        return self.client.send(f"/conversations/{self.conversation}/form", {"id": form["id"], "answers": answers})[
            "message"
        ]

    def _question(self, question):
        kind, text = question["type"], sc.clean(question["question"])
        if kind == "oui_non":
            at = self.pick(text, [(t("Oui"), ""), (t("Non"), "")])
            given = None if at is None else at == 0
            shown = "" if at is None else (t("Oui") if given else t("Non"))
        elif kind in ("choix", "choix_multiple"):
            options = [sc.clean(one) for one in question["options"]]
            several = kind == "choix_multiple"
            at = self.pick(
                text, [(one, "") for one in options] + ([] if several else [(t("Autre réponse…"), "")]), several=several
            )
            if at is None:
                return None
            if several:
                given = [options[one] for one in at]
                shown = ", ".join(given)
            elif at < len(options):
                given = shown = options[at]
            else:
                given = shown = self.editor.ask("", text)
                return given
        else:
            self.say([("? ", "gold"), (text, "strong")])
            return self.editor.ask("", t("Ta réponse"))
        if given is not None:
            self.say([("? ", "gold"), (text + "  ", "strong"), (shown, "accent")])
        return given


class Turn:
    """An answer being written: its text laid out as it comes, what the model does, what it asks for."""

    def __init__(self, console):
        self.console, self.live, self.keys = console, console.live, console.keys
        self.columns = console.screen.columns()
        self.answer, self.began = None, time.monotonic()
        self.what, self.speed, self.stopped = t("Lutin réfléchit"), "", False
        self.events = queue.Queue()
        self.offers, self.refusal, self.unfinished = [], None, False  # what is left to decide after it (options.py)
        self.spaced = True  # the last row printed is empty: one empty row between two things, never two

    def run(self, stream):
        # the answer is read apart, so that the keyboard and the clock are never kept waiting by the model
        threading.Thread(target=self._read, args=(stream,), daemon=True, name="console-reponse").start()
        while True:
            try:
                event = self.events.get(timeout=TICK_S)
            except queue.Empty:
                event = {}
            if event is None:
                break
            if isinstance(event, ClientError):
                self._finish_text()
                self.console.wrong(str(event))
                break
            self._handle(event)
            key = self.keys.read(0)
            if key:
                self._pressed(key)
            if self.events.empty():
                self.live.update(self._zone())
        self._finish_text()
        self.live.clear()
        seconds = time.monotonic() - self.began
        said = " · ".join(filter(None, (self.speed, f"{seconds:.0f} s" if seconds >= 1 else "")))
        self.console.say([], *([[("  " + said, "dim")], []] if said else []))

    def _read(self, stream):
        try:
            for event in stream:
                self.events.put(event)
        except ClientError as error:
            self.events.put(error)
        except (OSError, ValueError):
            self.events.put(
                ClientError(
                    t("La liaison avec Lutin a été coupée : la réponse est gardée, /conversations la retrouve.")
                )
            )
        self.events.put(None)

    def _pressed(self, key):
        kind, value = key
        if kind != "key":
            self.console.ahead += value  # typed ahead: it waits in the box for the next message
        elif value == "backspace":
            self.console.ahead = self.console.ahead[:-1]
        elif value in ("escape", "ctrl_c") and not self.stopped:
            self.stopped, self.what = True, t("Arrêt…")
            try:
                self.console.client.send(f"/conversations/{self.console.conversation}/stop", {})
            except ClientError:
                pass  # it had just ended

    def _zone(self):
        """What is redrawn: the end of the text, then who works and since when."""
        seconds = time.monotonic() - self.began
        rows = list(self.answer.live()) if self.answer else []
        turn = SPIN[int(seconds / TICK_S / 1.5) % len(SPIN)]
        line = [(turn + " ", "gold"), (self.what, ""), (f"  {seconds:.0f} s · " + t("Échap arrête"), "dim")]
        if self.console.ahead:
            line.append(("   › " + sc.cut(self.console.ahead, 30), "accent"))
        return [*rows, *([[]] if rows else []), sc.cut_spans(line, self.columns)]

    def _finish_text(self):
        if self.answer:
            self.live.commit([*self.answer.feed(""), *self.answer.end()])
            self.answer, self.spaced = None, False

    def _print(self, *lines):
        self._finish_text()
        lines = lines[1:] if lines and not lines[0] and self.spaced else lines
        self.live.commit(lines)
        self.spaced = bool(lines) and not lines[-1]

    def _handle(self, event):
        handler = getattr(self, "_on_" + str(event.get("type", "")), None)
        if handler:
            handler(event)

    def _on_text(self, event):
        if self.answer is None:
            if not str(event.get("text", "")).strip():
                return
            self._print([])
            self.answer = Answer(self.columns)
        self.what = t("Lutin écrit")
        rows = self.answer.feed(event.get("text", ""))
        if rows:
            self.live.commit(rows)

    def _on_thinking(self, _event):
        self.what = t("Lutin réfléchit")

    def _on_status(self, event):
        self.what = sc.cut(sc.clean(event.get("text", "")), 50) or self.what

    def _on_queued(self, event):
        self.what = t("En attente, {} avant").format(event.get("position", ""))

    def _on_tool_call(self, event):
        given = event.get("arguments")
        values = given.values() if isinstance(given, dict) else [given or ""]
        shown = ", ".join(str(value) for value in values if not isinstance(value, (list, dict)))  # those say too much
        name = str(event.get("name", ""))
        self.what = t(TOOLS.get(name, name))
        self._print(
            [],
            sc.cut_spans(
                [("● ", "title"), (self.what + "  ", "strong"), (sc.cut(sc.clean(shown), 200), "dim")], self.columns
            ),
        )

    def _on_tool_result(self, event):
        lines = [line for line in sc.clean(event.get("text", "")).splitlines() if line.strip()] or [t("fait")]
        more = "  " + t("(+ {} lignes)").format(len(lines) - 1) if len(lines) > 1 else ""
        room = self.columns - 4 - len(more)
        self._print([("  ⎿ ", "deep"), (sc.cut(lines[0], room), "dim"), (more, "dim")])
        self.what = t("Lutin réfléchit")

    def _on_notice(self, event):
        self.offers += event.get("advice") or []
        text = sc.clean(event.get("text", ""))
        start = next(
            (at for at, char in enumerate(text) if char.isalnum() or char in "«("), 0
        )  # the page's little pictures
        self._print(*sc.wrap([(text[start:], "dim")], self.columns, [("ⓘ ", "gold")], [("  ", "")]))

    def _on_error(self, event):
        error = event.get("error") or {}
        self.offers += error.get("advice") or []
        if error.get("code") == "outbound_refused":
            self.refusal = error.get("details") or {}
            if self.refusal.get("rule") == "policy":
                return  # not a failure: the question that follows says it
        text = str(error.get("message", ""))
        self._print([], *sc.wrap([(sc.clean(text), "")], self.columns, [("✘ ", "bad")], [("  ", "")]))

    def _on_dry_run(self, event):
        self._on_notice({"text": str(event.get("title", ""))})

    def _on_tasks(self, event):
        signs = {"done": ("☑ ", "accent"), "doing": ("▸ ", "gold"), "in_progress": ("▸ ", "gold")}
        rows = [
            [
                ("  ", ""),
                signs.get(str(one.get("state") or one.get("status")), ("☐ ", "dim")),
                (sc.cut(sc.clean(one.get("text") or one.get("title") or ""), self.columns - 6), ""),
            ]
            for one in event.get("tasks") or []
        ]
        if rows:
            self._print([], *rows)

    def _on_tokens(self, event):
        self.console.window = (int(event.get("used") or 0), int(event.get("total") or 0))

    def _on_speed(self, event):
        rate = float(event.get("write_tokens_per_s") or 0)
        self.speed = t("{} jetons/s").format(f"{rate:.0f}") if rate else ""

    def _on_end(self, event):
        ended = event.get("conversation") or {}
        self.console.conversation = ended.get("id") or self.console.conversation
        self.console.title = ended.get("title") or self.console.title

    def _on_plan_proposal(self, event):
        steps = [sc.clean(one) for one in event.get("steps") or []]
        self._print(
            [],
            [(t("Le plan proposé"), "title")],
            *(
                [(f"  {number}. ", "accent"), (sc.cut(step, self.columns - 6), "")]
                for number, step in enumerate(steps, 1)
            ),
        )

    def _on_approval_request(self, event):
        """What Lutin wants to do, shown before it does it: allowed once, for the conversation, or refused."""
        self._print([], [("◆ ", "gold"), (sc.cut(sc.clean(event.get("title", "")), self.columns - 2), "strong")])
        detail, diff = sc.clean(event.get("detail", "")).strip(), sc.clean(event.get("diff", ""))
        if event.get("reason"):
            self.console.note(event["reason"])
        rows = diff_rows(diff, self.columns) if diff else detail_rows(detail, self.columns)
        choices = [("yes", t("Autoriser"), ""), ("no", t("Refuser"), "")]
        if event.get("can_remember"):
            always = t("Autoriser pour toute la conversation"), t("cette commande ne sera plus demandée")
            choices.insert(1, ("chat", *always))
        if len(rows) > SHOWN_ROWS + 1:  # what is agreed to is never cut without a word
            choices.append(("all", t("Tout voir"), t("{} lignes de plus").format(len(rows) - SHOWN_ROWS)))
            self.live.commit([*rows[:SHOWN_ROWS], [("  ⋯", "dim")]])
        else:
            self.live.commit(rows)
        while self.keys.read(0):
            pass  # a key pressed before the question was on the screen does not answer it
        while True:
            at = self.console.pick(t("Tu es d'accord ?"), [choice[1:] for choice in choices])
            answer = "no" if at is None else choices[at][0]
            if answer != "all":
                break
            self.live.commit(rows[SHOWN_ROWS:])
            choices.pop()
        agreed = answer != "no"
        body = {"approved": agreed}
        if answer == "chat":
            body["remember"] = "chat"
        try:
            self.console.client.send("/approvals/" + str(event.get("id", "")), body)
        except ClientError as error:
            self.console.wrong(str(error))
        self.live.commit([[("  → ", "deep"), (t("accepté") if agreed else t("refusé"), "accent" if agreed else "bad")]])


def diff_rows(diff, columns):
    """The changes of a file, added in green and removed in red, without the marks written for programs."""
    rows = []
    for line in diff.splitlines():
        if re.match(r"^(---|\+\+\+) ", line):
            continue
        if line.startswith("@@"):
            if rows:
                rows.append([("  ⋯", "dim")])
            continue
        style = "added" if line.startswith("+") else "removed" if line.startswith("-") else "dim"
        rows += framed(line.replace("\t", sc.TABS), style, columns)
    return rows


def detail_rows(text, columns):
    """A command or a text to agree to, whole."""
    return [row for line in text.splitlines() for row in framed(line, "code", columns)]


def framed(line, style, columns):
    return sc.wrap([(line or " ", style)], columns, [("  │ ", "deep")], [("  │   ", "deep")])


def headline(screen=None):
    """The hat and the name, above the questions of the first installation."""
    screen = screen or sc.Screen()
    texts = [[], [], [("Lutin ", "title"), (__version__, "dim")], [(t("Ton IA, sur ta machine."), "strong")], [], []]
    screen.say(
        [],
        *([*line, ("  ", ""), *text] for line, text in zip(sc.hat(screen.level) or [[]] * 6, texts, strict=False)),
        [],
    )


def start(client, folders, own_server, browser=False):
    """`lutin` in a terminal: the server behind the screen when none runs yet, then the conversation."""
    from ..setup_wizard import has_a_screen
    from .host import Host
    from .keys import keyboard

    host = Host(folders, browser) if own_server else None

    def leave(_number, _frame):
        raise KeyboardInterrupt

    for name in ("SIGHUP", "SIGTERM"):  # the window closed: the server started from it does not stay behind
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), leave)
    try:
        if host:
            host.start()
        with keyboard() as keys:
            console = Console(client, keys, host=host, opener=webbrowser.open if has_a_screen() else None)
            code = console.run()
            if host and code == 0:
                console.note(t("Lutin s'arrête. À bientôt !"))
        return code
    except (KeyboardInterrupt, EOFError):
        return 130
    finally:
        if host:
            host.stop()
