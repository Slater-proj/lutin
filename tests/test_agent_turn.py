"""Characterisation of `agent.turn._run_turn`: the body of one conversation turn.

The agent loop is replaced by a small fake that does what a loop does to the turn (writes messages, emits events, asks
for approvals), so the tests pin what `_run_turn` itself does around it: the request, the approval gate, the saving, the
progress sheet, the scribe, the closing events. Everything runs in a temporary `LUTIN_DONNEES`, with no model."""

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-agent-turn-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "project"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ[key] = value
for folder in ("project", "donnees", "memoire"):
    (_TEMP / folder).mkdir()

from lutin import core as _m  # noqa: E402  (core first: agent is one of its parts)
from lutin import agent, approval_rules, loop_detection, model_trust, progress_sheet  # noqa: E402
from lutin.tools import approvals  # noqa: E402

# `lutin.agent` re-exports functions named like their module (`turn`, `scribe`): take the modules from sys.modules.
turn_module = sys.modules["lutin.agent.turn"]
scribe_module = sys.modules["lutin.agent.scribe"]


class Run(unittest.TestCase):
    """Runs `_run_turn` with a fake agent loop and keeps what happened."""

    def setUp(self):
        self.events, self.ctx, self.loop_calls, self.on_event = [], None, 0, None
        self.conv = _m.conv_new()
        self.addCleanup(approval_rules.forget_conversation, self.conv["id"])

    def run_turn(self, text="Hello", loop=None, conv=None, settings=None, stop=None, **options):
        """Run the turn; `loop(conv, r, emit, ctx, stop)` is the fake agent loop. Returns the conversation."""
        conv = conv if conv is not None else self.conv
        r = dict(_m.settings(), **(settings or {}))
        stop = stop if stop is not None else threading.Event()
        parameters = {"replace_from": None, "identity": "", "read_only": False, "images": (), "attachments": ()}
        parameters.update(options)

        def fake_loop(conv, r, emit, ctx, stop):
            self.ctx, self.loop_calls = ctx, self.loop_calls + 1
            if loop:
                loop(conv, r, emit, ctx, stop)

        def emit(event):
            self.events.append(event)
            if self.on_event:
                self.on_event(event)

        with mock.patch.object(agent, "agent_loop", fake_loop):
            turn_module._run_turn(conv, text, emit, r, stop, **parameters)
        self.r = r
        return conv

    @staticmethod
    def answering(text="Done."):
        def loop(conv, r, emit, ctx, stop):
            emit({"type": "texte", "texte": text})
            conv["messages"].append({"role": "assistant", "content": text})

        return loop

    def of_type(self, kind):
        return [e for e in self.events if e.get("type") == kind]

    def texts(self, kind="info"):
        return [e.get("texte") for e in self.events if e.get("type") == kind]


class Request(Run):
    def test_the_request_is_stored_with_its_answer_and_the_turn_ends_with_fin(self):
        self.run_turn("What time is it?", self.answering("Noon."))
        stored = _m.conv_read(self.conv["id"])
        self.assertEqual(
            [(m["role"], m["content"]) for m in stored["messages"]],
            [("user", "What time is it?"), ("assistant", "Noon.")],
        )
        self.assertIn("ts", stored["messages"][0])
        self.assertEqual(
            self.events[-1], {"type": "fin", "conversation": {"id": self.conv["id"], "titre": "What time is it?"}}
        )
        self.assertEqual(self.of_type("erreur"), [])

    def test_the_request_is_stored_before_the_model_answers(self):
        """Lutin stopped in the middle of an answer, or the page read again, showed a conversation without its question."""
        seen = []
        self.run_turn("What time is it?", lambda conv, *_: seen.append(_m.conv_read(conv["id"])))
        self.assertEqual([m["content"] for m in seen[0]["messages"]], ["What time is it?"])
        self.assertEqual(seen[0]["titre"], "What time is it?")

    def test_a_new_conversation_takes_the_start_of_the_request_as_its_title(self):
        self.run_turn("  one   two\nthree " + "x" * 100, self.answering())
        self.assertEqual(self.conv["titre"], ("one two three " + "x" * 100)[:60])

    def test_a_conversation_that_has_a_title_keeps_it(self):
        self.conv["titre"] = "Mine"
        self.run_turn("Hello", self.answering())
        self.assertEqual(self.conv["titre"], "Mine")

    def test_images_and_documents_are_attached_to_the_request(self):
        self.run_turn("Look", self.answering(), images=("img1",), attachments=({"id": "p1", "nom": "a.txt"},))
        first = self.conv["messages"][0]
        self.assertEqual((first["images"], first["pieces"]), (["img1"], [{"id": "p1", "nom": "a.txt"}]))

    def test_a_request_without_images_has_no_image_key(self):
        self.run_turn("Look", self.answering())
        self.assertNotIn("images", self.conv["messages"][0])
        self.assertNotIn("pieces", self.conv["messages"][0])

    def test_a_request_already_waiting_is_resumed_without_a_duplicate_and_gets_its_images_back(self):
        self.conv["messages"].append({"role": "user", "content": "Again", "ts": "t"})
        self.run_turn("Again", self.answering(), images=("img1",), attachments=({"id": "p", "nom": "n"},))
        self.assertEqual([m["role"] for m in self.conv["messages"]], ["user", "assistant"])
        self.assertEqual(self.conv["messages"][0]["images"], ["img1"])
        self.assertEqual(self.conv["messages"][0]["pieces"], [{"id": "p", "nom": "n"}])
        self.assertIn(
            "Cette demande est déjà dans la conversation sans réponse : je la reprends sans la dupliquer.",
            self.texts(),
        )

    def test_replacing_a_message_removes_it_and_everything_after(self):
        self.conv["messages"] += [
            {"role": "user", "content": "one"},
            {"role": "assistant", "content": "A"},
            {"role": "user", "content": "two"},
            {"role": "assistant", "content": "B"},
        ]
        self.conv.update(taches=[{"etat": "a_faire", "texte": "x"}], jetons={"utilise": 5, "total": 10})
        self.run_turn("two bis", self.answering(), replace_from=2)
        self.assertEqual([m["content"] for m in self.conv["messages"][:3]], ["one", "A", "two bis"])
        self.assertNotIn("jetons", self.conv)
        self.assertEqual(self.conv["taches"], [])

    def test_replacing_a_message_that_is_not_a_user_message_is_refused(self):
        self.conv["messages"] += [{"role": "user", "content": "one"}, {"role": "assistant", "content": "A"}]
        with self.assertRaises(ValueError) as caught:
            self.run_turn("x", self.answering(), replace_from=1)
        self.assertEqual(str(caught.exception), "Ce message n'existe plus dans la conversation (recharge-la).")
        self.assertEqual(len(self.conv["messages"]), 2, "nothing was removed")
        with self.assertRaises(ValueError):
            self.run_turn("x", self.answering(), replace_from=9)

    def test_a_finished_task_list_is_cleared_before_the_new_request(self):
        self.conv["taches"] = [{"etat": "fait", "texte": "x"}]
        self.run_turn("Next", self.answering())
        self.assertEqual(self.of_type("taches"), [{"type": "taches", "liste": []}])
        self.assertEqual(self.conv["taches"], [])

    def test_an_unfinished_task_list_is_kept(self):
        self.conv["taches"] = [{"etat": "fait"}, {"etat": "a_faire"}]
        self.run_turn("Next", self.answering(), read_only=True)
        self.assertEqual(len(self.conv["taches"]), 2)
        self.assertEqual(self.of_type("taches"), [])

    def test_a_refused_request_is_kept_and_the_loop_never_runs(self):
        with mock.patch.object(_m, "check_before_request", lambda r, emit, ident, stop: False):
            self.run_turn("Big", self.answering())
        self.assertEqual(self.loop_calls, 0)
        self.assertEqual(_m.conv_read(self.conv["id"])["messages"][0]["content"], "Big")
        self.assertEqual([e["type"] for e in self.events], ["fin"])


class Context(Run):
    def test_the_context_given_to_the_loop(self):
        stop = threading.Event()
        self.run_turn(
            "Hi",
            settings={"essai_a_blanc": True, "auto_ecriture": 1, "web": False, "_mission": "m1"},
            stop=stop,
            identity="telegram",
        )
        ctx = self.ctx
        self.assertIs(ctx["essai"], True)
        self.assertEqual((ctx["identite"], ctx["mission"], ctx["web"]), ("telegram", "m1", False))
        self.assertIs(ctx["auto_ecriture"], True)
        self.assertIs(ctx["stop"], stop)
        self.assertIs(ctx["conv"], self.conv)
        self.assertEqual(ctx["tour"]["conversation"], self.conv["id"])
        self.assertEqual(ctx["tour"]["fichiers"], {})
        self.assertRegex(ctx["tour"]["id"], r"^\d{8}-\d{6}-[0-9a-f]{4}$")
        self.assertTrue(callable(ctx["accord"]))

    def test_the_loop_receives_the_progress_and_reminder_flags(self):
        seen = {}
        self.run_turn("Hi", lambda conv, r, emit, ctx, stop: seen.update(r))
        self.assertEqual(seen["memoire_longue"], "fichier")
        self.assertIs(seen["fiche_active"], False, "a short conversation has no sheet")
        self.assertIs(seen["rappel_ici"], False)

    def test_a_removed_start_activates_the_sheet_and_the_thread_reminder(self):
        seen = {}
        self.conv["depart"] = "the start"
        self.run_turn("Hi", lambda conv, r, emit, ctx, stop: seen.update(r))
        self.assertIs(seen["fiche_active"], True)
        self.assertIs(seen["rappel_ici"], True)

    def test_what_the_loop_emits_reaches_the_page(self):
        self.run_turn("Hi", lambda conv, r, emit, ctx, stop: emit({"type": "outil", "nom": "read"}))
        self.assertIn({"type": "outil", "nom": "read"}, self.events)


class Endings(Run):
    def test_a_stop_says_what_is_kept_and_adds_no_complaint(self):
        stop = threading.Event()

        def loop(conv, r, emit, ctx, stop):
            stop.set()
            raise _m.TurnStopped()

        self.run_turn("Hi", loop, stop=stop)
        self.assertEqual(
            self.texts(),
            ["Arrêté. Ce qui était déjà fait est gardé dans la conversation ; écris « continue » pour reprendre."],
        )
        self.assertEqual(self.of_type("erreur"), [])
        self.assertEqual(
            [e.get("category") for e in self.of_type("info")], ["cancel"], "a cancel for the envelope (RUNTIME-011)"
        )
        self.assertEqual(self.events[-1]["type"], "fin")
        self.assertEqual(_m.conv_read(self.conv["id"])["messages"][0]["content"], "Hi")

    def test_an_unexpected_error_is_reported_and_the_request_is_kept(self):
        def loop(conv, r, emit, ctx, stop):
            raise KeyError("boom")

        self.run_turn("Hi", loop)
        self.assertEqual(
            self.texts("erreur")[0],
            "Erreur inattendue : 'boom' (détail dans donnees/lutin.log). Ta demande est gardée.",
        )
        self.assertEqual(len(self.texts("erreur")), 1, "an error counts as a word to the page: no second complaint")
        self.assertEqual(self.of_type("erreur")[0]["category"], "internal", "a KeyError is a fault of Lutin")
        self.assertEqual(self.events[-1]["type"], "fin")
        self.assertEqual(_m.conv_read(self.conv["id"])["messages"][0]["content"], "Hi")

    def test_a_long_error_text_is_cut(self):
        def loop(conv, r, emit, ctx, stop):
            raise RuntimeError("e" * 500)

        self.run_turn("Hi", loop)
        self.assertEqual(self.texts("erreur")[0].count("e" * 300), 1)
        self.assertNotIn("e" * 301, self.texts("erreur")[0])

    def test_a_turn_without_any_written_answer_says_so(self):
        self.run_turn("Hi")
        errors = self.texts("erreur")
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("Aucune réponse n'a été écrite."))
        self.assertEqual(self.events[-2]["type"], "erreur")

    def test_an_info_alone_is_not_an_answer(self):
        self.run_turn("Hi", lambda conv, r, emit, ctx, stop: emit({"type": "info", "texte": "x"}))
        self.assertEqual(len(self.texts("erreur")), 1)

    def test_an_error_from_the_loop_counts_as_having_spoken(self):
        self.run_turn("Hi", lambda conv, r, emit, ctx, stop: emit({"type": "erreur", "texte": "engine down"}))
        self.assertEqual(self.texts("erreur"), ["engine down"])

    def test_silence_is_not_reported_for_a_stopped_turn_a_read_only_turn_or_a_mission(self):
        stop = threading.Event()
        stop.set()
        self.run_turn("Hi", stop=stop)
        self.assertEqual(self.of_type("erreur"), [])
        self.run_turn("Hi again", read_only=True)
        self.assertEqual(self.of_type("erreur"), [])
        self.run_turn("Hi once more", settings={"_mission": "m"})
        self.assertEqual(self.of_type("erreur"), [])

    def test_files_touched_make_the_request_cancellable(self):
        def loop(conv, r, emit, ctx, stop):
            ctx["tour"]["fichiers"].update({"b.txt": "x", "a.txt": "y"})
            emit({"type": "texte", "texte": "ok"})

        self.run_turn("Edit", loop)
        stored = _m.conv_read(self.conv["id"])
        self.assertEqual(stored["annulable"], {"id": self.ctx["tour"]["id"], "fichiers": ["a.txt", "b.txt"]})

    def test_a_request_that_touched_nothing_is_not_cancellable(self):
        self.run_turn("Hi", self.answering())
        self.assertNotIn("annulable", self.conv)

    def test_an_answer_repeating_the_previous_one_is_counted_and_announced(self):
        with mock.patch.object(loop_detection, "repeats_last_answer", lambda conv: True):
            self.run_turn("Hi", self.answering())
            self.run_turn("Hi 2", self.answering())
        self.assertEqual(self.conv["boucle"], 2)
        self.assertEqual(len([i for i in self.texts() if i.startswith("↻ Cette réponse ressemble")]), 2)

    def test_a_new_answer_resets_the_repetition_count(self):
        self.conv["boucle"] = 4
        with mock.patch.object(loop_detection, "repeats_last_answer", lambda conv: False):
            self.run_turn("Hi", self.answering())
        self.assertNotIn("boucle", self.conv)

    def test_a_failing_repetition_check_is_only_logged(self):
        def broken(conv):
            raise TypeError("odd")

        with mock.patch.object(loop_detection, "repeats_last_answer", broken):
            self.run_turn("Hi", self.answering())
        self.assertEqual(self.events[-1]["type"], "fin")

    def test_old_data_is_purged_at_most_every_half_hour(self):
        purged = []
        with (
            mock.patch.object(_m, "purge_data", lambda: purged.append(1)),
            mock.patch.dict(_m.PURGE, {"derniere": 0}),
        ):
            self.run_turn("Hi", self.answering())
            self.assertEqual(purged, [1])
        with (
            mock.patch.object(_m, "purge_data", lambda: purged.append(2)),
            mock.patch.dict(_m.PURGE, {"derniere": __import__("time").time()}),
        ):
            self.run_turn("Hi again", self.answering())
        self.assertEqual(purged, [1])

    def test_a_purge_that_fails_does_not_stop_the_turn(self):
        def failing():
            raise OSError("disk")

        with mock.patch.object(_m, "purge_data", failing), mock.patch.dict(_m.PURGE, {"derniere": 0}):
            self.run_turn("Hi", self.answering())
        self.assertEqual(self.events[-1]["type"], "fin")


class TaskAge(Run):
    def test_a_list_not_updated_for_three_answers_is_closed(self):
        self.conv["taches"] = [{"etat": "a_faire", "texte": "x"}]
        for expected in (1, 2):
            self.run_turn("again %d" % expected, self.answering())
            self.assertEqual(self.conv["taches_age"], expected)
            self.assertEqual(len(self.conv["taches"]), 1)
        self.run_turn("again 3", self.answering())
        self.assertEqual((self.conv["taches"], self.conv["taches_age"]), ([], 0))
        self.assertEqual(self.of_type("taches"), [{"type": "taches", "liste": []}])
        self.assertIn("La liste de tâches n'était plus mise à jour depuis 3 réponses : je la ferme.", self.texts())

    def test_an_updated_list_does_not_age(self):
        self.conv["taches"] = [{"etat": "a_faire", "texte": "x"}]

        def loop(conv, r, emit, ctx, stop):
            ctx["taches_maj"] = True
            emit({"type": "texte", "texte": "ok"})

        self.run_turn("Hi", loop)
        self.assertNotIn("taches_age", self.conv)

    def test_a_read_only_turn_does_not_age_the_list(self):
        self.conv["taches"] = [{"etat": "a_faire", "texte": "x"}]
        self.run_turn("Hi", self.answering(), read_only=True)
        self.assertNotIn("taches_age", self.conv)


class Approvals(Run):
    """The `ctx["accord"]` function the tools call to ask for a go-ahead."""

    def ask(
        self,
        title="Write a.txt",
        detail="d",
        diff="+x",
        auto=False,
        ctx_update=None,
        on_card=None,
        stop=None,
        **settings,
    ):
        """Run a turn whose fake loop asks once; returns (answer, error raised)."""
        outcome = {}

        def loop(conv, r, emit, ctx, stop_):
            ctx.update(ctx_update or {})
            try:
                outcome["answer"] = ctx["accord"](title, detail, diff, auto)
            except _m.TurnStopped as error:
                outcome["stopped"] = error
            emit({"type": "texte", "texte": "ok"})

        self.on_event = lambda event: on_card(event) if on_card and event.get("type") == "approbation" else None
        self.run_turn("Hi", loop, settings=settings, stop=stop)
        return outcome

    @staticmethod
    def answer(ok, **extra):
        return lambda card: approvals.answer_pending(card["id"], ok, **extra)

    def test_a_dry_run_shows_what_would_be_done_and_refuses(self):
        outcome = self.ask(essai_a_blanc=True)
        self.assertIs(outcome["answer"], False)
        self.assertEqual(
            self.of_type("essai"), [{"type": "essai", "titre": "Write a.txt", "detail": "d", "diff": "+x"}]
        )
        self.assertEqual(self.ctx["dernier_accord"], "essai")
        self.assertEqual(self.ctx["essai_titre"], "Write a.txt")
        self.assertEqual(self.of_type("approbation"), [])

    def test_an_automatic_approval_is_announced_and_granted(self):
        outcome = self.ask(auto=True)
        self.assertIs(outcome["answer"], True)
        self.assertIn("Accord automatique : Write a.txt", self.texts())
        self.assertEqual(self.ctx["dernier_accord"], "auto")
        self.assertEqual(self.of_type("approbation"), [])

    def test_an_approval_by_the_project_is_announced_as_such(self):
        # ADR 0044: the tool marks it (`accord_par`), the person sees who granted it and the action log keeps it
        outcome = self.ask(auto=True, ctx_update={"accord_par": "projet"})
        self.assertIs(outcome["answer"], True)
        self.assertIn("Autorisé par le projet : Write a.txt", self.texts())
        self.assertNotIn("Accord automatique : Write a.txt", self.texts())
        self.assertEqual(self.ctx["dernier_accord"], "projet")
        self.assertEqual(self.of_type("approbation"), [])

    def test_web_content_read_suspends_an_approval_by_the_project_too(self):
        outcome = self.ask(auto=True, ctx_update={"accord_par": "projet", "web_lu": True}, on_card=self.answer(True))
        self.assertIs(outcome["answer"], True)
        self.assertIs(self.of_type("approbation")[0]["suspendu"], True)
        self.assertEqual(self.ctx["dernier_accord"], "manuel")
        self.assertNotIn("Autorisé par le projet : Write a.txt", self.texts())

    def test_web_content_read_suspends_the_automatic_approval_and_asks_the_person(self):
        outcome = self.ask(auto=True, ctx_update={"web_lu": True}, on_card=self.answer(True))
        self.assertIs(outcome["answer"], True)
        card = self.of_type("approbation")[0]
        self.assertIs(card["suspendu"], True)
        self.assertEqual(card["raison"][:25], "Accord automatique suspen")
        self.assertEqual(len(self.of_type("accord_suspendu")), 1)
        self.assertTrue(self.ctx["suspension_signalee"])
        self.assertEqual(self.ctx["dernier_accord"], "manuel")
        self.assertNotIn("Accord automatique : Write a.txt", self.texts())

    def test_trusted_web_content_keeps_the_automatic_approval(self):
        outcome = self.ask(auto=True, ctx_update={"web_lu": True, "web_confiance": True})
        self.assertIs(outcome["answer"], True)
        self.assertEqual(self.ctx["dernier_accord"], "auto")

    def test_a_model_that_is_not_trusted_asks_whatever_was_granted(self):
        name = "someone/model-abliterated:8b"
        for granted in ({}, {"accord_par": "projet"}, {"web_lu": True, "web_confiance": True}):
            self.events.clear()
            granted = {**granted, "sujet_accord": {"commande": "ls", "retenir": True}}
            outcome = self.ask(auto=True, ctx_update=granted, on_card=self.answer(False), modele=name)
            self.assertIs(outcome["answer"], False, granted)
            card = self.of_type("approbation")[0]
            self.assertIn(name, card["raison"])
            self.assertIs(card["retenir"], False, "no rule is kept for it")
        model_trust.put(name, True)
        self.addCleanup(lambda: (_m.DATA / model_trust.FILE).unlink(missing_ok=True))
        self.assertIs(self.ask(auto=True, modele=name)["answer"], True, "trusted by the person: the usual rules")

    def test_a_mission_with_a_model_that_is_not_trusted_waits_for_the_person(self):
        self.assertIs(self.ask(auto=True, _mission="m1", modele="x-uncensored:7b")["answer"], False)
        self.assertEqual(len(self.of_type("accord_impossible")), 1)

    def test_a_mission_refuses_what_is_not_granted_outright(self):
        outcome = self.ask(_mission="m1")
        self.assertIs(outcome["answer"], False)
        self.assertIn("Refusé (mission sans surveillance) : Write a.txt", self.texts())
        self.assertEqual(self.ctx["dernier_accord"], "refuse")
        self.assertEqual(self.of_type("approbation"), [])

    def test_a_card_is_sent_and_an_accepted_answer_goes_back_to_the_tool(self):
        outcome = self.ask(on_card=self.answer(True))
        self.assertIs(outcome["answer"], True)
        card = self.of_type("approbation")[0]
        self.assertEqual(
            {k: v for k, v in card.items() if k != "id"},
            {
                "type": "approbation",
                "titre": "Write a.txt",
                "detail": "d",
                "diff": "+x",
                "raison": "La case d'accord automatique correspondante n'est pas cochée pour cette conversation.",
                "suspendu": False,
                "retenir": False,
            },
        )
        self.assertIn("Accepté : Write a.txt", self.texts())
        self.assertEqual(self.ctx["dernier_accord"], "manuel")
        self.assertNotIn(card["id"], approvals.PendingApproval.PENDING, "a card is forgotten once answered")

    def test_a_refused_answer_goes_back_to_the_tool(self):
        outcome = self.ask(on_card=self.answer(False))
        self.assertIs(outcome["answer"], False)
        self.assertIn("Refusé : Write a.txt", self.texts())

    def test_the_reason_given_by_the_tool_is_on_the_card(self):
        self.ask(
            ctx_update={"sujet_accord": {"raison": "It deletes files", "retenir": True}}, on_card=self.answer(True)
        )
        card = self.of_type("approbation")[0]
        self.assertEqual((card["raison"], card["retenir"]), ("It deletes files", True))

    def test_a_stop_before_the_question_raises(self):
        stop = threading.Event()
        stop.set()
        outcome = self.ask(stop=stop)
        self.assertIsInstance(outcome["stopped"], _m.TurnStopped)
        self.assertEqual(self.of_type("approbation"), [])

    def test_a_stop_while_waiting_raises(self):
        stop = threading.Event()
        outcome = self.ask(on_card=lambda card: stop.set(), stop=stop)
        self.assertIsInstance(outcome["stopped"], _m.TurnStopped)

    def test_a_command_can_be_remembered_for_the_conversation(self):
        subject = {"commande": "git status", "retenir": True}
        outcome = self.ask(ctx_update={"sujet_accord": subject}, on_card=self.answer(True, remember="chat"))
        self.assertIs(outcome["answer"], True)
        self.assertIn("Retenu : cette commande ne sera plus demandée (dans cette conversation).", self.texts())

    def test_a_command_remembered_as_a_rule_says_where_to_remove_it(self):
        subject = {"commande": "git status", "retenir": True}
        with mock.patch.object(approval_rules, "remember", lambda command, scope, ident: True):
            self.ask(ctx_update={"sujet_accord": subject}, on_card=self.answer(True, remember="always"))
        self.assertIn(
            "Retenu : cette commande ne sera plus demandée (règle enregistrée, à retirer dans Réglages).", self.texts()
        )

    def test_a_refused_memory_is_explained_to_the_person(self):
        subject = {"commande": "rm -rf /", "retenir": True}

        def refuse(command, scope, ident):
            raise ValueError("Too dangerous to remember.")

        with mock.patch.object(approval_rules, "remember", refuse):
            self.ask(ctx_update={"sujet_accord": subject}, on_card=self.answer(True, remember="chat"))
        self.assertIn("Too dangerous to remember.", self.texts())

    def test_nothing_is_remembered_for_a_one_off_yes(self):
        subject = {"commande": "git status", "retenir": True}
        self.ask(ctx_update={"sujet_accord": subject}, on_card=self.answer(True))
        self.assertFalse([i for i in self.texts() if i.startswith("Retenu")])

    def test_accepting_with_the_reactivation_box_restores_the_automatic_approval(self):
        outcome = self.ask(
            auto=True,
            ctx_update={"web_lu": True},
            on_card=self.answer(True, reenable=True),
        )
        self.assertIs(outcome["answer"], True)
        self.assertTrue(self.ctx["web_confiance"])
        self.assertEqual(self.of_type("accord_retabli"), [{"type": "accord_retabli"}])


class Sheet(Run):
    """The progress sheet and the background scribe at the end of the turn (ADR 0019)."""

    def active(self):
        self.conv["depart"] = "the start"

    def test_a_short_conversation_gets_no_sheet(self):
        self.run_turn("Hi", self.answering("Done."))
        self.assertEqual(progress_sheet.read(self.conv["id"]), progress_sheet.empty())

    def test_the_request_and_the_files_touched_join_the_sheet(self):
        self.active()

        def loop(conv, r, emit, ctx, stop):
            ctx["tour"]["fichiers"]["z.txt"] = "x"
            ctx["tour"]["fichiers"]["a.txt"] = "x"
            self.answering("All fine.")(conv, r, emit, ctx, stop)

        with mock.patch.object(scribe_module, "_background_scribe", lambda *a: None):
            self.run_turn("Fix the bug", loop)
        sheet = progress_sheet.read(self.conv["id"])
        self.assertEqual(sheet["demandes"], ["Fix the bug → All fine."])
        self.assertEqual(sheet["fichiers"], ["a.txt", "z.txt"])

    def test_the_last_non_empty_answer_is_the_one_kept(self):
        self.active()

        def loop(conv, r, emit, ctx, stop):
            conv["messages"] += [
                {"role": "assistant", "content": "First."},
                {"role": "tool", "content": "t"},
                {"role": "assistant", "content": ""},
            ]
            emit({"type": "texte", "texte": "x"})

        with mock.patch.object(scribe_module, "_background_scribe", lambda *a: None):
            self.run_turn("Q", loop)
        self.assertEqual(progress_sheet.read(self.conv["id"])["demandes"], ["Q → First."])

    def test_a_sheet_that_cannot_be_written_is_logged_and_the_turn_goes_on(self):
        self.active()

        def failing(*args):
            raise OSError("read-only")

        with mock.patch.object(progress_sheet, "after_turn", failing):
            self.run_turn("Hi", self.answering())
        self.assertEqual(self.events[-1]["type"], "fin")
        self.assertEqual(_m.conv_read(self.conv["id"])["messages"][-1]["content"], "Done.")

    def test_the_scribe_starts_after_the_turn_once_enough_messages_are_unread(self):
        self.active()
        started = []
        self.conv["messages"] += [
            {"role": "user" if i % 2 == 0 else "assistant", "content": "m%d" % i} for i in range(6)
        ]
        with mock.patch.object(scribe_module, "_background_scribe", lambda ident, r, job: started.append(ident)):
            self.run_turn("Hi", self.answering())
            for job in list(scribe_module.SCRIBES.values()):
                job["fil"].join(5)
        self.assertEqual(started, [self.conv["id"]])

    def test_the_scribe_does_not_start_with_few_unread_messages(self):
        self.active()
        started = []
        with mock.patch.object(scribe_module, "_background_scribe", lambda ident, r, job: started.append(ident)):
            self.run_turn("Hi", self.answering())
        self.assertEqual(started, [])

    def test_the_scribe_does_not_start_when_the_setting_is_off_or_the_turn_was_stopped(self):
        self.active()
        self.conv["messages"] += [{"role": "user", "content": "m%d" % i} for i in range(8)]
        started = []
        with mock.patch.object(scribe_module, "_background_scribe", lambda ident, r, job: started.append(ident)):
            self.run_turn("Hi", self.answering(), settings={"fiche_scribe": False})
            stop = threading.Event()
            stop.set()
            self.run_turn("Hi 2", self.answering(), stop=stop)
        self.assertEqual(started, [])

    def test_a_mission_runs_the_scribe_inside_the_turn(self):
        self.active()
        calls = []
        with (
            mock.patch.object(turn_module, "scribe", lambda conv, r, emit: calls.append((conv["id"], r["_mission"]))),
            mock.patch.object(scribe_module, "_background_scribe", lambda *a: calls.append("background")),
        ):
            self.run_turn("Hi", self.answering(), settings={"_mission": "m1"})
        self.assertEqual(calls, [(self.conv["id"], "m1")])


class EngineWindow(Run):
    """The turn fits itself to the window the engine says it gives (agent.turn._fit_window)."""

    def test_the_loop_gets_the_window_of_the_engine_when_it_is_smaller_than_the_setting(self):
        import types

        seen = []
        engine = types.SimpleNamespace(window_limit=lambda model: 8192)

        def loop(conv, r, emit, ctx, stop):
            seen.append(r["num_ctx"])
            emit({"type": "texte", "texte": "Done."})
            conv["messages"].append({"role": "assistant", "content": "Done."})

        with mock.patch.object(agent, "current_engine", lambda r=None: engine):
            self.run_turn("Hi", loop, settings={"num_ctx": 24576})
        self.assertEqual(seen, [8192])
        self.assertTrue(any("8192" in (text or "") and "24576" in text for text in self.texts()))


if __name__ == "__main__":
    unittest.main()
