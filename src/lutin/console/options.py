"""What the console does besides talking: where this conversation is answered, the settings, the files it changed, and what a
problem proposes. The same words and the same routes as the page: a server without a screen lacks nothing of them."""

import urllib.parse

from .. import i18n, lutin_guide
from ..i18n import t
from . import screen as sc

# The four places of the page, in its words (lutin.answer_place).
PLACES = (
    ("local_only", "Seulement cette machine", "rien ne part en ligne"),
    ("prefer_local", "Cette machine d'abord", "ton modèle local répond"),
    ("prefer_online", "En ligne d'abord", "sinon, ton modèle local prend le relais"),
    ("online_only", "Seulement en ligne", "aucun modèle n'est chargé ici"),
)
ESSENTIALS = ("web", "auto_approve_writes", "keep_alive_min")  # asked at the first start
SAID = {"created": "créé", "modified": "modifié", "deleted": "supprimé"}


def value_shown(name, value):
    """A setting as a person reads it."""
    entry = lutin_guide.settings().get(name) or {}
    if value is None or value == "":
        return t("automatique")
    if isinstance(value, bool):
        return t("oui") if value else t("non")
    if isinstance(value, (int, float)):
        if name == "num_predict" and not value:
            return t("sans limite")
        return f"{value:g}" if isinstance(value, float) else f"{value:,}".replace(",", " ")
    if isinstance(value, list):
        return ", ".join(map(str, value)) or t("aucun")
    return str((entry.get("labels") or {}).get(_language(), {}).get(value, value))


def _language():
    return "en" if i18n.language() == "en" else "fr"


def typed_value(entry, text):
    """What was typed, as the setting takes it. ValueError with what is expected."""
    text = text.strip()
    if entry["kind"] == "strings":
        return [part.strip() for part in text.split(",") if part.strip()]
    if entry["kind"] == "text":
        return text
    if not text and entry.get("nullable"):
        return None
    try:
        number = float(text.replace(",", ".").replace(" ", ""))
    except ValueError:
        raise ValueError(t("Écris un nombre.")) from None
    if not entry.get("min", number) <= number <= entry.get("max", number):
        raise ValueError(t("Entre {} et {}.").format(entry.get("min"), entry.get("max")))
    return int(number) if entry["kind"] == "integer" else number


class OptionsMixin:
    """The part of `Console` for all of this. `self.options` holds what was chosen before the conversation is made."""

    # ------------------------------------------------------------------------------------------------- where it answers
    def _place(self):
        """Who answers now (GET /online/place)."""
        if self.conversation:
            return self.client.get("/online/place?conversation=" + self.conversation)
        asked = {"place": self.options.get("answer_place"), "model": self.options.get("online_model")}
        query = urllib.parse.urlencode({key: value for key, value in asked.items() if value})
        return self.client.get("/online/place" + ("?" + query if query else ""))

    def set_options(self, **changed):
        """Options of this conversation, or of the next one when it is not made yet."""
        self.options.update(changed)
        if self.conversation:
            self.client.send(f"/conversations/{self.conversation}/options", changed, "PATCH")
        self.answers_now()

    def answers_now(self):
        """Read again which online model answers, for the line under the box and the next message."""
        found = self._place()
        self.online = found.get("online") if found.get("first") == "online" else None
        return found

    def do_place(self, _text):
        now = self._place()
        everywhere = now.get("everywhere") or "prefer_local"
        if everywhere == "local_only":
            self.note(
                t("Lutin est réglé sur « Seulement cette machine » pour tout : aucune conversation ne va en ligne.")
            )
            return
        names = {word: t(name) for word, name, _hint in PLACES}
        choices = [("", t("Comme partout ({})").format(names[everywhere]), "")]
        choices += [(word, t(name), t(hint)) for word, name, hint in PLACES if word != everywhere]
        start = next((at for at, one in enumerate(choices) if now.get("own") and one[0] == now.get("mode")), 0)
        at = self.pick(t("Où répondre, dans cette conversation ?"), [one[1:] for one in choices], start=start)
        if at is None:
            return
        self.set_options(answer_place=choices[at][0])
        if self.online:
            self.note(t("Prochaine réponse : {}, chez {}.").format(self.online["model"], self.online["name"]))
        else:
            self.note(t("Prochaine réponse : ton modèle local."))

    def online_models(self):
        """[(provider, model)] of those that answer and were chosen for the menus."""
        providers = self.client.get("/online/providers").get("providers") or []
        return [(one, model) for one in providers if one.get("ready") for model in one.get("chosen") or []]

    def use_online(self, provider, model):
        now = self._place()
        everywhere = now.get("everywhere")
        if everywhere == "local_only":
            return self.do_place("")
        place = {} if now.get("mode") == "online_only" else {"answer_place": "prefer_online"}
        if everywhere == "prefer_online" and place:
            place = {"answer_place": ""}
        self.set_options(online_model=f"{provider['id']}|{model}", **place)
        self.note(t("Prochaine réponse : {}, chez {}.").format(model, provider["name"]))
        return None

    # ------------------------------------------------------------------------------------------------------ the settings
    def first_settings(self):
        """The first start: the few choices that change the most, as the page asks them. Escape keeps the advised ones."""
        title = t("Lutin à ta façon")
        own = [(t("Garder les réglages conseillés"), t("tout se change plus tard avec /reglages")), (t("Choisir"), "")]
        if self.pick(title, own) == 1:
            values = self.client.get("/settings")
            rows = [(t(name), t(hint)) for _word, name, hint in PLACES]
            words = [word for word, _name, _hint in PLACES]
            now = values.get("answer_place")
            at = self.pick(t("Où répondre ?"), rows, start=words.index(now) if now in words else 1)
            if at is not None and words[at] != now:
                self.client.send("/settings/tool-safety", {"answer_place": words[at]}, "PATCH")
            guide = lutin_guide.settings()
            for name in ESSENTIALS:
                self.say([(guide[name][_language()][0], "strong")])
                self.note(guide[name][_language()][1])
                value = self._ask_value(name, guide[name], values.get(name))
                if value is not self._KEEP:
                    self.change_setting(name, value)
        self.client.send("/setup/complete", {})
        self.answers_now()

    def do_settings(self, text):
        guide, language = lutin_guide.settings(), _language()
        values = self.client.get("/settings")
        names = [name for name, _points in lutin_guide.search(text)] if text else sorted(
            guide, key=lambda name: (guide[name]["place"], guide[name][language][0].casefold())
        )  # fmt: skip
        if not names:
            self.note(t("Aucun réglage trouvé pour ces mots."))
            return
        rows = [(guide[name][language][0], value_shown(name, values.get(name))) for name in names]
        at = self.pick(t("Quel réglage ?"), rows, search=len(rows) > 9)
        if at is None:
            return
        name = names[at]
        entry = guide[name]
        self.say([(entry[language][0], "title"), ("  " + value_shown(name, values.get(name)), "accent")])
        self.note(entry[language][1])
        value = self._ask_value(name, entry, values.get(name))
        if value is self._KEEP:
            return
        self.change_setting(name, value)
        self.note("✓ " + entry[language][0] + " : " + value_shown(name, value), "accent")

    _KEEP = object()

    def _ask_value(self, name, entry, now):
        if entry["kind"] in ("boolean", "select"):
            options = [True, False] if entry["kind"] == "boolean" else entry["options"]
            start = options.index(now) if now in options else 0
            at = self.pick(t("Nouvelle valeur"), [(value_shown(name, one), "") for one in options], start=start)
            return self._KEEP if at is None or options[at] == now else options[at]
        start = "" if now is None else ", ".join(now) if isinstance(now, list) else str(now)
        given = self.editor.ask(start, t("Vide : automatique") if entry.get("nullable") else t("Nouvelle valeur"))
        if given is None:
            return self._KEEP
        try:
            return typed_value(entry, given)
        except ValueError as error:
            self.wrong(str(error))
            return self._KEEP

    def change_setting(self, name, value, for_model=False):
        from ..api_v1.configuration import TOOL_SAFETY

        path = "/settings/tool-safety" if name in TOOL_SAFETY else "/settings"
        self.client.send(path, {name: value, **({"num_ctx_auto": True} if for_model else {})}, "PATCH")
        self.refresh()

    # ------------------------------------------------------------------------------------------------- the changed files
    def do_files(self, _text):
        """The files of the last request: open one, or put them all back."""
        changes = self.client.get(f"/conversations/{self.conversation}/changes") if self.conversation else {}
        files = changes.get("files") or []
        if not files:
            self.note(t("Aucun fichier changé par cette conversation."))
            return
        rows = [
            (one["path"], f"{t(SAID.get(one['state'], one['state']))}  +{one['added']} −{one['removed']}")
            for one in files
        ]
        if changes.get("undoable"):
            rows.append((t("Remettre comme avant ta demande"), ""))
        at = self.pick(t("Quel fichier ouvrir ?"), rows, search=len(rows) > 9)
        if at is None:
            return
        if at < len(files):
            self.open_file(files[at]["path"])
            return
        if self.pick(t("Remettre chaque fichier comme il était ?"), [(t("Non"), ""), (t("Oui"), "")]) == 1:
            done = self.client.send(f"/conversations/{self.conversation}/changes/undo", {})
            self.note(t("Fichiers remis : {}").format(", ".join(done.get("restored") or []) or t("aucun")))

    def open_file(self, path):
        """With this computer when it has a screen; else its address, to open in a browser."""
        if self.status.get("can_open_files"):
            self.client.send(f"/conversations/{self.conversation}/open-named", {"path": path})
            self.note(t("Ouvert : ") + path)
            return
        self.say([("  " + self.client.address + f"/open/{self.conversation}?path=" + urllib.parse.quote(path), "code")])
        self.note(t("À ouvrir dans ton navigateur ; « /page » dit comment y arriver depuis un autre ordinateur."))

    # ------------------------------------------------------------------------------------------------ what a problem says
    def after_turn(self, turn):
        """What the answer leaves to decide. Gives the body of the next turn, or None."""
        if turn.refusal:
            return self.ask_to_send(turn.refusal)
        for offer in turn.offers:
            if self.accept(offer):
                if offer.get("then") == "again":
                    return self._again()
                if offer.get("then") == "continue":
                    return {"continue": True} if turn.unfinished else {"message": t("Continue là où tu t'es arrêté.")}
                return None
        if (
            turn.unfinished
            and self.pick(t("La réponse n'est pas finie."), [(t("Continuer"), ""), (t("Laisser"), "")]) == 0
        ):
            return {"continue": True}
        return None

    def accept(self, offer):
        """One change proposed: before, after, why, and yes or no."""
        name = offer.get("setting", "")
        self.say(
            [
                ("  " + sc.clean(offer.get("name", name)) + "  ", "strong"),
                (value_shown(name, offer.get("before")) + " → ", "dim"),
                (value_shown(name, offer.get("value")), "accent"),
            ]
        )
        self.note(offer.get("why", ""))
        yes = {"continue": t("Appliquer et continuer"), "again": t("Appliquer et réessayer")}.get(offer.get("then"))
        if self.pick(t("Changer ce réglage ?"), [(yes or t("Appliquer"), ""), (t("Laisser comme ça"), "")]) != 0:
            return False
        if offer.get("scope") == "conversation":
            self.set_options(**{name: offer.get("value")})
        else:
            self.change_setting(name, offer.get("value"), for_model=offer.get("scope") == "model")
        self.note("✓ " + t("C'est fait."), "accent")
        return True

    def ask_to_send(self, refusal):
        """A request the gate held back: what would leave, then the person decides."""
        if refusal.get("rule") != "policy" or not refusal.get("preview"):
            return None
        path = "/outbound/previews/" + urllib.parse.quote(str(refusal["preview"]))
        choices = [
            ("once", t("Envoyer cette fois"), t("Lutin redemandera au prochain message")),
            ("conversation", t("Pour toute cette conversation"), t("jusqu'au redémarrage de Lutin")),
            ("here", t("Répondre sur cette machine"), t("rien ne part")),
            ("read", t("Lire ce qui partirait"), ""),
        ]
        while True:
            at = self.pick(t("Ta demande n'est pas partie. Que veux-tu faire ?"), [one[1:] for one in choices])
            answer = "" if at is None else choices[at][0]
            if answer != "read":
                break
            text = self.client.get(path).get("text") or ""
            self.say(*[[("  " + sc.clean(line), "code")] for line in text.splitlines()], [])
            choices.pop()
        if not answer:
            return None
        if answer == "here":
            self.set_options(answer_place="" if self._place().get("everywhere") == "prefer_local" else "prefer_local")
        else:
            self.client.send(path + "/allow", {"for": answer})
        return self._again()

    def _again(self):
        """The last request of the conversation, sent again in its own place."""
        messages = self.client.get("/conversations/" + self.conversation).get("messages") or []
        last = next((at for at in range(len(messages) - 1, -1, -1) if messages[at].get("role") == "user"), None)
        if last is None:
            return None
        asked = messages[last]
        body = {"message": asked.get("content") or "", "replace_from": last}
        if asked.get("pieces"):
            body["attachments"] = [{"id": one["id"], "name": one["nom"]} for one in asked["pieces"]]
        if asked.get("images"):
            body["images"] = asked["images"]
        return body

    def show_said(self, message):
        """What Lutin said of a problem, when the conversation is read again."""
        for one in message.get(lutin_guide.SAID) or []:
            sign = ("ⓘ ", "gold") if one.get("kind") == "notice" else ("✘ ", "bad")
            self.say(*sc.wrap([(sc.clean(one.get("text", "")), "")], self.screen.columns(), [sign], [("  ", "")]), [])
