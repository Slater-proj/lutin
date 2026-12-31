"""The console of Lutin (`lutin` in a terminal): what a person sees and does, on a terminal that only exists in memory, and the real
keyboard on Linux through a pseudo-terminal. No server: a client that answers what the server would."""

import os
import sys
import time
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

import context  # noqa: F401
from fake_terminal import Keys, Terminal

from lutin.client import ClientError
from lutin.console import app, editor, keys, markdown, options, screen


class Client:
    """What the server answers, and what the console sent."""

    address = "http://127.0.0.1:8765"

    def __init__(self, events=(), **answers):
        self.events, self.sent, self.up = list(events), [], True
        self.answers = {
            "/status": {
                "version": "3.0.0",
                "model": "small:4b",
                "installed_models": ["small:4b"],
                "engine": {"id": "ollama", "name": "Ollama", "running": True},
                "workspace": {"path": "/srv/site"},
                "new_version": None,
            },
            "/activity": {"items": []},
            "/setup": {},
        }
        self.answers.update(answers)

    def is_available(self):
        return self.up

    def get(self, path):
        answer = self.answers.get(path, {})
        return answer.pop(0) if isinstance(answer, list) else answer

    def send(self, path, body, method="POST"):
        self.sent.append((path, body))
        return self.answers.get("POST " + path, {"id": "c1"})

    def upload(self, path, data, name):
        self.sent.append((path, (data, name)))
        return {"id": "f1", "name": name}

    def stream(self, path, body):
        self.sent.append((path, body))
        for event in self.events:
            if callable(event):
                event()
            elif isinstance(event, Exception):
                raise event
            else:
                yield event


LEAVE = "<ctrl_c><ctrl_c>"


class InATerminal(unittest.TestCase):
    def setUp(self):
        self.terminal = Terminal()

    def play(self, client, *typed, **how):
        """The console with these keys, until the person leaves; what the terminal shows at the end."""
        console = app.Console(
            client, Keys(*typed), screen.Screen(self.terminal.write, self.terminal.size(), how.pop("level", 24)), **how
        )
        self.console = console
        self.assertEqual(console.run(), 0)
        return self.terminal.text()


class Conversation(InATerminal):
    def test_the_welcome_says_who_answers_and_where(self):
        text = self.play(Client(), LEAVE)
        for word in ("Lutin 3.0.0", "small:4b · Ollama", "/srv/site", "http://127.0.0.1:8765", "Écris ta demande"):
            self.assertIn(word, text)
        self.assertTrue(self.terminal.shown, "the cursor is given back")

    def test_a_question_is_answered_with_its_layout(self):
        client = Client(
            [
                {"type": "text", "text": "Voici **deux"},
                {
                    "type": "text",
                    "text": " choses** :\n\n- une `page`\n- un titre\n\n| Jour | Heure |\n|--|--|\n| Lundi | 18 h |\n",
                },
                {"type": "text", "text": "```python\nprint(1)\n```\nFin."},
                {"type": "speed", "write_tokens_per_s": 41.6},
                {"type": "tokens", "used": 500, "total": 1000},
                {"type": "end", "conversation": {"id": "c1", "title": "T"}},
            ]
        )
        text = self.play(client, "Bonjour", "<enter>", LEAVE)
        self.assertIn("› Bonjour", text)
        self.assertIn(
            "Voici deux choses :\n\n• une page\n• un titre\n\nJour  │ Heure\n──────┼──────\nLundi │ 18 h", text
        )
        self.assertIn("╭─ python\n│ print(1)\n╰─\nFin.", text)
        self.assertIn("42 jetons/s", text)
        self.assertIn("conversation remplie à 50 %", "".join(self.terminal.raw))
        self.assertIn(("/conversations/c1/turns", {"message": "Bonjour", "thinking": False}), client.sent)
        self.assertNotIn("\n\n\n", text.split("› Bonjour")[1], "never two empty rows")

    def test_a_long_answer_is_written_once_in_a_small_window(self):
        """The rows that left the window cannot be redrawn: they are printed for good before, and nothing is lost nor said twice."""
        self.terminal = Terminal(40, 12)
        words = [f"mot{number}" for number in range(300)]
        client = Client([{"type": "text", "text": word + " "} for word in words])
        text = self.play(client, "Va", "<enter>", LEAVE)
        self.assertEqual([word for word in text.split() if word.startswith("mot")], words)

    def test_what_a_model_writes_cannot_drive_the_terminal(self):
        """A file or a page read by the model could hold codes that change the title of the window, hide a line or fake an approval."""
        bad = "avant\x1b[2J\x1b]0;titre\x07\x9b1A après"
        client = Client(
            [
                {"type": "tool_call", "name": "lire", "arguments": {"chemin": bad}},
                {"type": "tool_result", "name": "lire", "text": bad},
                {"type": "notice", "text": bad},
                {"type": "text", "text": bad},
                {"type": "error", "error": {"message": bad}},
            ]
        )
        self.play(
            client, "Va", "<enter>", LEAVE
        )  # the terminal of the test refuses any other code than those of `screen`
        self.assertNotIn("\x9b", "".join(self.terminal.raw))
        self.assertNotIn("\x07", "".join(self.terminal.raw))

    def test_an_action_is_shown_then_allowed_or_refused(self):
        ask = {
            "type": "approval_request",
            "id": "a1",
            "title": "Écrire page.html",
            "detail": "",
            "diff": "--- a/page.html\n+++ b/page.html\n@@ -1 +1 @@\n-vieux\n+neuf",
        }
        client = Client([ask])
        text = self.play(client, "Va", "<enter>", "<enter>", LEAVE)
        self.assertIn("◆ Écrire page.html\n  │ -vieux\n  │ +neuf\n  → accepté", text)
        self.assertIn(("/approvals/a1", {"approved": True}), client.sent)
        for refusal in ("<down><enter>", "<escape>", "<ctrl_c>"):
            with self.subTest(refusal):
                self.terminal, client = Terminal(), Client([ask])
                self.assertIn("→ refusé", self.play(client, "Va", "<enter>", refusal, LEAVE))
                self.assertIn(("/approvals/a1", {"approved": False}), client.sent)

    def test_a_command_may_be_allowed_for_the_conversation(self):
        ask = {"type": "approval_request", "id": "a1", "title": "Lancer", "detail": "npm test", "can_remember": True}
        client = Client([ask])
        self.assertIn("│ npm test", self.play(client, "Va", "<enter>", "2", LEAVE))
        self.assertIn(("/approvals/a1", {"approved": True, "remember": "chat"}), client.sent)

    def test_a_long_command_is_never_agreed_to_unseen(self):
        """What does not fit is announced and can be read; a long line is folded, not cut."""
        detail = "\n".join([*(f"echo {number}" for number in range(40)), "x " * 80 + "rm -rf secret"])
        client = Client([{"type": "approval_request", "id": "a1", "title": "Lancer", "detail": detail}])
        seen = []
        text = self.play(client, "Va", "<enter>", lambda: seen.append(self.terminal.text()), "3", "<enter>", LEAVE)
        self.assertNotIn("rm -rf secret", seen[0])
        self.assertIn("Tout voir", seen[0])
        self.assertIn("rm -rf secret", text)
        self.assertIn(("/approvals/a1", {"approved": True}), client.sent)

    def test_escape_stops_the_answer_and_what_is_typed_meanwhile_waits(self):
        client = Client([{"type": "text", "text": "Un"}, lambda: time.sleep(0.4), {"type": "text", "text": " deux"}])
        typed = Keys("Va", "<enter>", LEAVE)
        during = [("text", "suite"), ("key", "escape")]
        real = typed.read
        typed.read = lambda timeout=None: during.pop(0) if timeout == 0 and during else real(timeout)
        console = app.Console(client, typed, screen.Screen(self.terminal.write, self.terminal.size(), 24))
        typed.keys.append(("key", "ctrl_c"))  # the first Ctrl+C empties the box, where « suite » waited
        self.assertEqual(console.run(), 0)
        self.assertIn(("/conversations/c1/stop", {}), client.sent)
        self.assertIn("suite", "".join(self.terminal.raw))

    def test_a_lost_server_is_said_and_the_console_stays(self):
        client = Client([{"type": "text", "text": "Un"}, ClientError("Lutin ne répond pas")])
        text = self.play(client, "Va", "<enter>", LEAVE)
        self.assertIn("Un\n✘ Lutin ne répond pas", text)

    def test_the_questions_of_the_model_are_answered_with_the_arrows(self):
        form = {
            "id": "f",
            "titre": "Ton site",
            "questions": [
                {"id": "q1", "question": "Couleur ?", "type": "choix", "options": ["Bleu", "Vert"]},
                {"id": "q2", "question": "Pages ?", "type": "choix_multiple", "options": ["Accueil", "Contact"]},
                {"id": "q3", "question": "En ligne ?", "type": "oui_non"},
                {"id": "q4", "question": "Nom ?", "type": "texte"},
            ],
        }
        client = Client([{"type": "text", "text": "D'accord."}])
        client.answers["/conversations/c1/form"] = [{"form": form}, {"form": None}]
        client.answers["POST /conversations/c1/form"] = {"message": "Réponses"}
        self.play(
            client,
            "Va",
            "<enter>",
            "<down><enter>",
            " ",
            "<down>",
            " ",
            "<enter>",
            "<down><enter>",
            "Léa",
            "<enter>",
            LEAVE,
        )
        answers = {"q1": "Vert", "q2": ["Accueil", "Contact"], "q3": False, "q4": "Léa"}
        self.assertIn(("/conversations/c1/form", {"id": "f", "answers": answers}), client.sent)
        self.assertEqual(client.sent[-1], ("/conversations/c1/turns", {"message": "Réponses", "thinking": False}))


class Commands(InATerminal):
    def test_the_menu_opens_on_a_slash_and_the_arrows_choose(self):
        text = []
        self.play(Client(), "/", lambda: text.append(self.terminal.text()), "mode", "<enter>", "<down><enter>", LEAVE)
        self.assertIn("❯ /nouvelle", text[0])
        self.assertIn("/telecharger", text[0])
        self.assertEqual(self.console.mode, "technical")

    def test_the_commands_have_their_english_names_too(self):
        text = []
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            self.play(
                Client(), "/", lambda: text.append(self.terminal.text()), "<escape>", "/nouvelle", "<enter>", LEAVE
            )
        self.assertIn("❯ /new", text[0])
        self.assertIn("New conversation", self.terminal.text(), "the French name still works")

    def test_the_page_from_a_server_without_a_screen(self):
        opened = []
        self.play(Client(), "/page", "<enter>", LEAVE, opener=opened.append)
        self.assertEqual(opened, ["http://127.0.0.1:8765"])
        text = self.play(Client(), "/page", "<enter>", LEAVE, opener=None)
        self.assertIn("ssh -L 8765:127.0.0.1:8765 ", text)

    def test_a_path_is_a_request_not_a_command(self):
        client = Client([{"type": "text", "text": "Oui"}])
        self.play(client, "/home/lea/notes.txt est vide", "<enter>", LEAVE)
        self.assertIn("/home/lea/notes.txt est vide", client.sent[-1][1]["message"])

    def test_another_model_is_chosen_in_the_list(self):
        models = [{"name": "small:4b", "size_bytes": 2.5e9}, {"name": "big:8b", "size_bytes": 5e9}]
        client = Client(**{"/models": {"models": models, "current": "small:4b", "automatic": False}})
        text = self.play(client, "/modele", "<enter>", "<down><enter>", "<up>", LEAVE)
        self.assertIn(("/settings", {"model": "big:8b", "machine": ""}), client.sent)
        self.assertIn("Modèle : ", text)
        self.assertNotIn("› /modele", text, "the arrow goes back over the messages, not over the commands")
        client.sent.clear()
        self.play(client, "/modele", "<enter>", "1", LEAVE)
        self.assertIn(("/settings", {"routing": True}), client.sent, "the first line lets Lutin choose")

    def test_a_first_start_without_a_model_proposes_one_and_follows_its_download(self):
        def item(done, state="running"):
            total = 4_000_000_000
            return {"items": [{"id": "model:big:8b", "kind": "model", "name": "big:8b", "target": "big:8b", "state": state, "done": done, "total": total, "text": ""}]}  # fmt: skip

        client = Client()
        client.answers["/status"] = dict(client.answers["/status"], model="absent:1b", installed_models=[])
        offered = {"id": "big:8b", "name": "big:8b", "size_gb": 4.0, "installed": False, "download": {"possible": True}, "summary": "à tout faire"}  # fmt: skip
        client.answers["/engines/ollama/models/recommended"] = {"models": [offered]}
        steps = [item(1_000_000_000), item(2_000_000_000), item(0, "done")]

        def activity(path, get=client.get):
            if path == "/activity" and ("/models", {"name": "big:8b"}) in client.sent and steps:
                if len(steps) == 1:
                    client.answers["/status"] = dict(client.answers["/status"], installed_models=["big:8b"])
                return steps.pop(0)
            return get(path)

        client.get = activity
        with mock.patch.object(app, "WATCH_S", 1000):  # one reader of the steps only
            text = self.play(client, "<enter>", *[lambda: None] * 2, *[("key", "unknown")] * 10, LEAVE)
        self.assertIn("25 %", "".join(self.terminal.raw))
        self.assertIn("✔ big:8b est installé.", text)
        self.assertIn(("/settings", {"model": "big:8b", "machine": ""}), client.sent, "and it answers at once")

    def test_a_machine_that_already_has_models_starts_with_one_of_them(self):
        client = Client(**{"/setup": {"adopt": "small:4b"}})
        self.play(client, LEAVE)
        self.assertEqual(client.sent, [("/setup/adopt", {})])

    def test_the_folder_where_the_person_is_can_be_added(self):
        here = Path(__file__).resolve().parent
        known = {"projects": [{"id": "p1", "name": "Site", "path": "/srv/site"}], "current": "p1"}
        client = Client(**{"/projects": known})
        client.answers["POST /projects"] = {
            "projects": [*known["projects"], {"id": "p2", "name": "tests", "path": str(here)}]
        }
        self.play(client, "/dossier", "<enter>", "<down><enter>", LEAVE, folder=here)
        self.assertIn(("/projects", {"path": str(here)}), client.sent)
        self.assertIn(("/projects/p2/select", {}), client.sent)

    def test_a_file_goes_with_the_next_message(self):
        client = Client([{"type": "text", "text": "Lu"}])
        self.play(
            client, "/joindre test_console.py", "<enter>", "Résume", "<enter>", LEAVE, folder=Path(__file__).parent
        )
        self.assertEqual(client.sent[-1][1]["attachments"], [{"id": "f1", "name": "test_console.py"}])

    def test_a_past_conversation_is_found_and_shown(self):
        client = Client(
            **{
                "/conversations": {"conversations": [{"id": "a", "title": "Courses"}, {"id": "b", "title": "Jardin"}]},
                "/conversations/b": {"messages": [{"role": "user", "content": "Quand semer ?"}, {"role": "assistant", "content": "En **mars**."}]},
            }
        )  # fmt: skip
        text = self.play(client, "/conversations", "<enter>", "jard", "<enter>", LEAVE)
        self.assertIn("Jardin\n\n› Quand semer ?\n\nEn mars.", text)
        self.assertEqual(self.console.conversation, "b")

    def test_leaving_during_a_download_asks_when_the_server_is_ours(self):
        host = mock.Mock()
        client = Client()
        running = {"id": "x", "kind": "model", "name": "big:8b", "state": "running", "done": 1, "total": 2}
        with mock.patch.object(app, "WATCH_S", 1000):
            typed = Keys(LEAVE, "<enter>", LEAVE, "<down><enter>")
            console = app.Console(
                client, typed, screen.Screen(self.terminal.write, self.terminal.size(), 24), host=host
            )
            console.downloads = [running]
            self.assertEqual(console.run(), 0)
        self.assertIn("Il reprendra où il en est", self.terminal.text())


class Options(InATerminal):
    """What the page offers around an answer, without a page: where it is answered, the settings, the files, the ways out."""

    CLOUD: ClassVar[dict] = {"engine": "anthropic", "name": "Claude", "model": "big"}

    def client(self, *events, **answers):
        place = {"mode": "prefer_local", "everywhere": "prefer_local", "own": False, "first": "here", "online": None}
        return Client(
            events,
            **{
                "/online/place": place,
                "/online/place?conversation=c1": place,
                "/settings": {"num_ctx": 16384, "web": True, "repeat_penalty": 1.0, "keep_alive_min": None},
                "/conversations/c1": {"messages": [{"role": "user", "content": "Bonjour"}]},
                **answers,
            },
        )

    def test_a_conversation_goes_online_and_the_message_too(self):
        online = {"mode": "prefer_online", "everywhere": "prefer_local", "own": True, "first": "online", "online": self.CLOUD}  # fmt: skip
        client = self.client({"type": "text", "text": "Ici."})
        client.answers["/online/place?place=prefer_online"] = online
        text = self.play(client, "/lieu", "<enter>", "<down><down><enter>", "Bonjour", "<enter>", LEAVE)
        self.assertIn("Prochaine réponse : big, chez Claude.", text)
        self.assertIn(("/conversations/c1/options", {"answer_place": "prefer_online"}), client.sent)
        [turn] = [body for path, body in client.sent if path == "/conversations/c1/turns"]
        self.assertEqual((turn["engine"], turn["model"]), ("anthropic", "big"))

    def test_only_this_machine_for_everything_leaves_no_choice(self):
        client = self.client()
        client.answers["/online/place"] = {"mode": "local_only", "everywhere": "local_only", "first": "here"}
        self.assertIn("aucune conversation ne va en ligne", self.play(client, "/lieu", "<enter>", LEAVE))

    def test_a_setting_is_found_explained_and_changed(self):
        client = self.client()
        text = self.play(
            client, "/reglages taille du contexte", "<enter>", "<enter>", "<erase_word>32768<enter>", LEAVE
        )
        self.assertIn(("/settings", {"num_ctx": 32768}), client.sent)
        self.assertIn("Taille du contexte (jetons) : 32 768", text)
        self.assertEqual(options.value_shown("num_predict", 0), "sans limite")
        with self.assertRaises(ValueError):
            options.typed_value({"kind": "integer", "min": 1, "max": 5}, "9")
        self.assertIsNone(options.typed_value({"kind": "integer", "nullable": True}, " "))

    def test_what_guards_the_person_goes_by_its_own_door(self):
        client = self.client()
        client.answers["/settings"]["auto_approve_writes"] = False
        self.play(client, "/reglages écrire des fichiers sans demander", "<enter>", "<enter>", "<up><enter>", LEAVE)
        self.assertIn(("/settings/tool-safety", {"auto_approve_writes": True}), client.sent)

    OFFER: ClassVar[dict] = {"setting": "num_ctx", "value": 32768, "before": 16384, "name": "Taille du contexte", "why": "Plus de place.", "scope": "everywhere", "then": "continue"}  # fmt: skip

    def test_a_problem_proposes_its_way_out_and_goes_on_only_after_a_yes(self):
        problem = {"type": "error", "error": {"message": "Action trop longue.", "advice": [self.OFFER]}}
        for typed, changed in (("<enter>", True), ("<down><enter>", False), ("<escape>", False)):
            with self.subTest(typed):
                self.terminal, client = Terminal(), self.client(problem)
                stream = client.stream

                def once(path, body, client=client, stream=stream):
                    yield from stream(path, body)
                    client.events = [{"type": "text", "text": "Voilà la suite."}]

                client.stream = once
                text = self.play(client, "Bonjour", "<enter>", typed, LEAVE)
                self.assertEqual(("/settings", {"num_ctx": 32768}) in client.sent, changed)
                self.assertEqual("Voilà la suite." in text, changed)

    def test_a_request_held_back_is_asked_about_and_never_an_error(self):
        held = {
            "code": "outbound_refused",
            "message": "Tout reste ici.",
            "details": {"rule": "policy", "preview": "p1"},
        }
        refused = {"type": "error", "error": held}
        client = self.client(refused)
        client.answers["/outbound/previews/p1"] = {"text": "CE QUI PART"}
        client.stream = mock.Mock(side_effect=[iter([refused]), iter([{"type": "text", "text": "De loin."}])])
        text = self.play(client, "Bonjour", "<enter>", "<up><enter>", "<down><enter>", LEAVE)
        self.assertIn("CE QUI PART", text)
        self.assertIn(("/outbound/previews/p1/allow", {"for": "conversation"}), client.sent)
        self.assertIn("De loin.", text)
        self.assertNotIn("✘", text)
        self.assertEqual(client.stream.call_args.args[1]["replace_from"], 0, "the same request, in its place")

    def test_the_files_of_a_conversation_get_their_address_on_a_server(self):
        client = self.client({"type": "text", "text": "Fait."})
        client.answers["/conversations/c1/changes"] = {
            "undoable": True,
            "files": [{"path": "jeu/a b.html", "state": "created", "added": 9, "removed": 0}],
        }
        text = self.play(client, "Un jeu", "<enter>", "/fichiers", "<enter>", "<enter>", LEAVE)
        self.assertIn("http://127.0.0.1:8765/open/c1?path=jeu/a%20b.html", text)
        client.answers["/status"]["can_open_files"] = True
        self.play(client, "Un jeu", "<enter>", "/fichiers", "<enter>", "<enter>", LEAVE)
        self.assertIn(("/conversations/c1/open-named", {"path": "jeu/a b.html"}), client.sent)
        self.play(client, "Un jeu", "<enter>", "/fichiers", "<enter>", "<down><enter>", "<down><enter>", LEAVE)
        self.assertIn(("/conversations/c1/changes/undo", {}), client.sent)

    def test_what_was_said_of_a_problem_is_read_again(self):
        kept = {"role": "user", "content": "Bonjour", "said_by_lutin": [{"kind": "error", "text": "Plus de mémoire."}]}
        client = self.client(
            **{
                "/conversations": {"conversations": [{"id": "b", "title": "Jardin"}]},
                "/conversations/b": {"messages": [kept]},
            }
        )
        self.assertIn("Plus de mémoire.", self.play(client, "/conversations", "<enter>", "<enter>", LEAVE))

    def test_the_first_start_asks_the_few_choices_that_matter(self):
        client = self.client(**{"/setup": {"needed": True}})
        text = self.play(client, "<enter>", LEAVE)
        self.assertIn("Lutin à ta façon", "".join(self.terminal.raw))
        self.assertIn(("/setup/complete", {}), client.sent)
        self.assertNotIn(("/settings", mock.ANY), client.sent, text)


class Drawing(unittest.TestCase):
    def test_lines_are_cut_by_the_width_characters_take(self):
        self.assertEqual(screen.width_of("日本é"), 5)
        self.assertEqual(screen.cut("日本語の文", 6), "日本…")
        rows = screen.wrap([("un deux trois " + "z" * 25, "")], 10)
        self.assertTrue(all(screen.spans_width(row) <= 10 for row in rows), rows)
        self.assertEqual(
            "".join(text for row in rows for text, _ in row).count("z"), 25, "a long word is cut, never lost"
        )

    def test_no_colour_when_the_person_asks_for_none(self):
        self.assertEqual(screen.colours({"NO_COLOR": "1"}), 0)
        self.assertEqual(screen.colours({"TERM": "xterm-256color"}, "posix"), 256)
        self.assertEqual(screen.colours({"COLORTERM": "truecolor"}, "posix"), 24)
        self.assertNotIn("\x1b", screen.Screen(level=0).paint([("mot", "title")]))
        self.assertEqual(screen.hat(0), [])
        self.assertEqual({screen.spans_width(row) for row in screen.hat(24)}, {16})

    def test_marks_of_bold_are_shown_only_when_they_are_not_marks(self):
        self.assertEqual(
            markdown.inline("2 ** 3 et **gras** fin"),
            [("2 ", ""), ("**", ""), (" 3 et ", ""), ("gras", "strong"), (" fin", "")],
        )
        self.assertEqual(markdown.inline("un_nom_de_fichier __init__.py")[0][0][:17], "un_nom_de_fichier")

    def test_a_link_says_where_it_goes(self):
        spans = markdown.inline("[ta banque](https://example.org/x)")
        self.assertEqual("".join(text for text, _ in spans), "ta banque (https://example.org/x)")


class Writing(unittest.TestCase):
    def test_the_keys_of_edition(self):
        box = editor.Buffer("un deux")
        box.press("erase_word")
        self.assertEqual(box.text, "un ")
        box.insert("é\x1b[A")
        self.assertEqual(box.text, "un é[A", "a pasted code is only letters")
        box.press("home")
        box.press("delete")
        self.assertEqual(box.text, "n é[A")
        self.assertFalse(box.press("up"), "one line: the arrow is for the history")

    def test_the_cursor_moves_between_the_lines(self):
        box = editor.Buffer("abc\nde\nfghi")
        self.assertTrue(box.press("up"))
        self.assertEqual(box.at, 6)
        box.press("up")
        self.assertEqual(box.at, 2)
        self.assertEqual(editor.Buffer("abcdef").rows(3), (["abc", "def", ""], (2, 0)))


class WindowsKeyboard(unittest.TestCase):
    def read(self, *events):
        """The keys read from these events of the system: a text (its letters, code 0), or (code, character, keys held)."""
        waiting = [
            event for one in events for event in ([(0, char, 0) for char in one] if isinstance(one, str) else [one])
        ]
        reader, seen = keys.WindowsKeys(lambda _timeout: waiting.pop(0) if waiting else None), []
        while (key := reader.read(0)) is not None:
            seen.append(key)
        return seen

    def test_arrows_letters_and_pastes(self):
        enter = (0x0D, "\r", 0)
        self.assertEqual(self.read((0x26, "", 0x100), (0x25, "", 0x108)), [("key", "up"), ("key", "word_left")])
        self.assertEqual(self.read("à"), [("text", "à")], "the letter the C library gave for an arrow")
        self.assertEqual(
            self.read((0x10, "", 0x10), (0x09, "\t", 0x10)), [("key", "back_tab")], "Shift alone is nothing"
        )
        self.assertEqual(self.read(enter, (0x0D, "\r", 0x10)), [("key", "enter"), ("key", "newline")])
        self.assertEqual(self.read((0x43, "\x03", 8)), [("key", "ctrl_c")])
        self.assertEqual(self.read((0x08, "\x08", 0), (0x08, "\x7f", 8)), [("key", "backspace"), ("key", "erase_word")])
        self.assertEqual(self.read((0x30, "@", 9)), [("text", "@")], "AltGr is Ctrl and Alt: here it writes")
        self.assertEqual(
            self.read("un", enter, "deux"), [("paste", "un\ndeux")], "a paste does not send its first line"
        )
        self.assertEqual(self.read("oui", enter), [("paste", "oui"), ("key", "enter")])
        self.assertEqual(self.read("oui", (0x26, "", 0)), [("paste", "oui"), ("key", "up")])
        self.assertEqual(self.read("\ud83d\ude00"), [("text", "😀")])


@unittest.skipIf(os.name == "nt", "a pseudo-terminal needs Linux or macOS")
class PosixKeyboard(unittest.TestCase):
    def test_what_a_real_terminal_sends(self):
        import pty

        ours, theirs = pty.openpty()
        self.addCleanup(os.close, ours)
        self.addCleanup(os.close, theirs)
        with mock.patch.object(sys, "stdout", mock.Mock()), keys.PosixKeys(theirs) as reader:
            for sent, expected in (
                ("é".encode(), ("text", "é")),
                (b"\x1b[A", ("key", "up")),
                (b"\x1bOB", ("key", "down")),
                (b"\r", ("key", "enter")),
                (b"\x1b\r", ("key", "newline")),
                (b"\x03", ("key", "ctrl_c")),
                (b"\x1b", ("key", "escape")),
                (b"\x1b[200~un\rdeux\x1b[201~", ("paste", "un\ndeux")),
                (b"\x1b[1;5D", ("key", "word_left")),
            ):
                os.write(ours, sent)
                self.assertEqual(reader.read(5), expected, sent)
            self.assertIsNone(reader.read(0))


class Opening(unittest.TestCase):
    def test_without_a_terminal_lutin_serves_as_before(self):
        from lutin.cli import serve

        with (
            mock.patch.object(keys, "is_terminal", return_value=False),
            mock.patch.object(serve, "command_serve", return_value=7) as served,
        ):
            self.assertEqual(serve.command_open(mock.sentinel.args), 7)
        served.assert_called_once_with(mock.sentinel.args)

    def test_a_lutin_that_runs_is_joined_and_never_stopped(self):
        with (
            mock.patch("lutin.console.host.Host") as host,
            mock.patch.object(keys, "keyboard"),
            mock.patch.object(app.Console, "run", return_value=0),
            mock.patch.object(app.signal, "signal"),
        ):
            self.assertEqual(app.start(Client(), {}, own_server=False), 0)
            host.assert_not_called()
            with mock.patch.object(app.sc.Screen, "_write"):
                self.assertEqual(app.start(Client(), {}, own_server=True), 0)
            host.return_value.stop.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
