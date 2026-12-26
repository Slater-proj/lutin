"""Scheduled tasks, the whole mechanism: validation, deadlines (a week or once only), change, real deletion (with or without a conversation,
even in the middle of work), stop, runs noted, a task that cannot start (never restarted in a loop), a task interrupted by Lutin stopping,
notification. The model is replaced by a fake "turn"."""

import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-plan-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import storage as storage  # noqa: E402
from lutin import notifications, scheduled_tasks as tasks  # noqa: E402
from lutin import tasks as task_table  # noqa: E402

LUNDI_8H = datetime(2026, 11, 9, 8, 30)  # un lundi


def turn_that_answers(text="Voici le résumé."):
    def fake(conv, demande, emit, r=None, stop=None, remplacer=None, identity="", read_only=False, **k):
        assert read_only and identity == "planifié", "une tâche planifiée tourne toujours en lecture seule"
        conv["messages"] += [{"role": "user", "content": demande}, {"role": "assistant", "content": text}]
        _m.conv_write(conv)

    return fake


class Base(unittest.TestCase):
    def setUp(self):
        tasks._write([])
        tasks.RUNNING.clear()
        tasks.TO_REMOVE.clear()
        self.sent = []
        self.channel = mock.patch.object(notifications, "find", lambda ident: {"id": ident} if ident == "c1" else None)
        self.send_patch = mock.patch.object(
            notifications, "send", lambda channel, title, text: self.sent.append((channel, title, text))
        )
        self.channel.start()
        self.send_patch.start()
        self.addCleanup(self.channel.stop)
        self.addCleanup(self.send_patch.stop)

    def make_task(self, **extra):
        d = {
            "nom": "Résumé",
            "prompt": "Résume le dépôt.",
            "heure": "08:00",
            "jours": [0, 1, 2, 3, 4],
            "travail": "",
            "notifier": "",
        }
        d.update(extra)
        return tasks.add(**d)

    def run_task(self, ident, tour):
        with mock.patch.object(_m, "turn", tour):
            return tasks.execute(ident)


class Validation(Base):
    def test_fields_are_checked(self):
        for bad in (
            {"nom": ""},
            {"prompt": "  "},
            {"prompt": "x" * 4001},
            {"heure": "8h"},
            {"heure": "25:00"},
            {"jours": []},
            {"jours": [7]},
            {"jours": ["a"]},
            {"notifier": "inconnu"},
        ):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.make_task(**bad)
        self.assertEqual(tasks.read(), [], "rien n'est enregistré à moitié")

    def test_a_task_created_with_its_fields_and_a_clean_name(self):
        t = self.make_task(nom="  Résumé   du  matin ", jours=[4, 0, 0], notifier="c1")
        self.assertEqual(
            (t["nom"], t["jours"], t["notifier"], t["actif"], t["historique"], t["date"]),
            ("Résumé du matin", [0, 4], "c1", True, [], ""),
        )
        self.assertEqual(tasks.read()[0]["id"], t["id"])

    def test_twenty_tasks_at_most(self):
        for i in range(tasks.MAX_TASKS):
            self.make_task(nom="t%d" % i)
        with self.assertRaises(ValueError):
            self.make_task(nom="de trop")

    def test_a_past_or_badly_written_date_is_refused_and_the_date_fixes_the_day(self):
        tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        for bad in (yesterday, "demain", "2026-13-40"):
            with self.assertRaises(ValueError, msg=bad):
                self.make_task(date=bad, jours=[])
        t = self.make_task(date=tomorrow, jours=[])
        self.assertEqual(t["jours"], [(datetime.now() + timedelta(days=1)).weekday()])


class Deadlines(Base):
    def test_every_week_on_the_chosen_days_once_a_day(self):
        t = self.make_task(jours=[0])
        t["cree"] = (LUNDI_8H - timedelta(days=3)).isoformat()
        self.assertIsNone(tasks.due(dict(t, heure="09:00"), LUNDI_8H), "pas encore l'heure")
        self.assertEqual(tasks.due(t, LUNDI_8H), LUNDI_8H.replace(hour=8, minute=0))
        self.assertIsNone(tasks.due(t, LUNDI_8H + timedelta(days=1)), "pas le bon jour")
        self.assertIsNone(
            tasks.due(dict(t, derniere_exec=LUNDI_8H.isoformat()), LUNDI_8H + timedelta(hours=2)),
            "déjà faite aujourd'hui",
        )
        self.assertIsNone(tasks.due(dict(t, actif=False), LUNDI_8H), "en pause")
        self.assertIsNone(
            tasks.due(dict(t, cree=LUNDI_8H.isoformat()), LUNDI_8H),
            "créée après l'heure du jour : elle attend le lendemain",
        )

    def test_once_on_the_stated_date_and_not_another_day(self):
        t = {
            "actif": True,
            "heure": "08:00",
            "jours": [0],
            "date": "2026-11-09",
            "cree": "2026-11-01T10:00:00",
            "derniere_exec": "",
        }
        self.assertIsNotNone(tasks.due(t, LUNDI_8H))
        self.assertIsNone(tasks.due(t, LUNDI_8H + timedelta(days=7)), "le lundi suivant n'est pas la date")
        self.assertIsNone(tasks.due(t, LUNDI_8H - timedelta(days=1)))
        self.assertEqual(tasks.next_one(dict(t, heure="09:00"), LUNDI_8H), "2026-11-09T09:00")
        self.assertEqual(
            tasks.next_one(dict(t, derniere_exec="2026-11-09T08:00:00"), LUNDI_8H + timedelta(hours=1)),
            "",
            "faite : plus de prochaine fois",
        )

    def test_the_next_time_jumps_to_the_next_planned_day(self):
        t = {
            "actif": True,
            "heure": "08:00",
            "jours": [0, 2],
            "date": "",
            "cree": "2026-11-01T10:00:00",
            "derniere_exec": LUNDI_8H.isoformat(),
        }
        self.assertEqual(tasks.next_one(t, LUNDI_8H + timedelta(hours=1)), "2026-11-11T08:00")
        self.assertEqual(tasks.next_one(dict(t, actif=False), LUNDI_8H), "")


class Changes(Base):
    def test_everything_is_changed_and_a_past_time_is_not_caught_up(self):
        t = self.make_task(jours=[0, 1, 2, 3, 4, 5, 6])
        before = tasks.read()[0]["cree"]
        time.sleep(1.1)
        n = tasks.change(t["id"], "Autre nom", "Autre demande", "09:15", [1, 3], "", "c1", "")
        self.assertEqual(
            (n["nom"], n["prompt"], n["heure"], n["jours"], n["notifier"]),
            ("Autre nom", "Autre demande", "09:15", [1, 3], "c1"),
        )
        self.assertGreater(tasks.read()[0]["cree"], before, "le moment a changé : la tâche repart de maintenant")
        guard = tasks.read()[0]["cree"]
        time.sleep(1.1)
        tasks.change(t["id"], "Encore", "Demande", "09:15", [1, 3], "", "", "")
        self.assertEqual(tasks.read()[0]["cree"], guard, "seul le nom a changé : le moment ne bouge pas")

    def test_changing_a_paused_task_whose_time_changes_reactivates_it(self):
        t = self.make_task()
        tasks.modify(t["id"], actif=False)
        tasks.change(t["id"], "Résumé", "Résume.", "10:00", [0], "", "", "")
        self.assertTrue(tasks.read()[0]["actif"])
        tasks.modify(t["id"], actif=False)
        tasks.change(t["id"], "Résumé bis", "Résume.", "10:00", [0], "", "", "")
        self.assertFalse(tasks.read()[0]["actif"], "le moment n'a pas changé : la pause reste")

    def test_changing_an_unknown_task_or_with_wrong_fields_is_refused(self):
        with self.assertRaises(ValueError):
            tasks.change("inconnue", "n", "p", "08:00", [0], "", "", "")
        t = self.make_task()
        with self.assertRaises(ValueError):
            tasks.change(t["id"], "n", "p", "bientôt", [0], "", "", "")
        self.assertEqual(tasks.read()[0]["heure"], "08:00")


class Execution(Base):
    def test_a_successful_run_is_noted_and_notified_in_the_same_conversation(self):
        t = self.make_task(notifier="c1")
        c1 = self.run_task(t["id"], turn_that_answers("Premier résumé."))
        c2 = self.run_task(t["id"], turn_that_answers("Deuxième résumé."))
        self.assertEqual(c1, c2, "une seule conversation « ⏰ nom » par tâche")
        n = tasks.read()[0]
        self.assertEqual((n["derniere_etat"], n["derniere_erreur"], n["derniere_conv"]), ("ok", "", c1))
        self.assertEqual([h["etat"] for h in n["historique"]], ["ok", "ok"])
        self.assertTrue(all(h["date"] and h["duree_s"] >= 0 for h in n["historique"]))
        self.assertEqual(_m.conv_read(c1)["titre"], "⏰ Résumé")
        self.assertEqual([e[2] for e in self.sent], ["Premier résumé.", "Deuxième résumé."])
        self.assertEqual(tasks.RUNNING, {}, "rien ne reste « en cours »")

    def test_the_history_keeps_the_last_ten(self):
        t = self.make_task()
        for _ in range(tasks.MAX_HISTORY + 3):
            self.run_task(t["id"], turn_that_answers())
        self.assertEqual(len(tasks.read()[0]["historique"]), tasks.MAX_HISTORY)

    def test_a_silent_or_failing_model_is_said_in_the_conversation_and_the_notification(self):
        t = self.make_task(notifier="c1")

        def silent(conv, demande, emit, *a, **k):
            _m.conv_write(dict(conv, messages=conv["messages"] + [{"role": "user", "content": demande}]))

        c = self.run_task(t["id"], silent)
        n = tasks.read()[0]
        self.assertEqual(n["derniere_etat"], "erreur")
        self.assertIn("Aucune réponse", n["derniere_erreur"])
        dernier = _m.conv_read(c)["messages"][-1]
        self.assertTrue(
            dernier["content"].startswith("⚠") and dernier["ts"], "l'explication est écrite dans la conversation, datée"
        )
        self.assertIn("problème", self.sent[-1][1])

        def broken(conv, demande, emit, *a, **k):
            emit({"type": "erreur", "texte": "Ollama ne répond pas"})

        self.run_task(t["id"], broken)
        self.assertIn("Ollama ne répond pas", tasks.read()[0]["derniere_erreur"])
        self.assertEqual([h["etat"] for h in tasks.read()[0]["historique"]], ["erreur", "erreur"])

        def raises(conv, demande, emit, *a, **k):
            raise RuntimeError("boum")

        self.run_task(t["id"], raises)
        self.assertEqual(tasks.read()[0]["derniere_etat"], "erreur")

    def test_a_fixed_date_task_pauses_after_its_run(self):
        tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
        t = self.make_task(date=tomorrow, jours=[])
        self.run_task(t["id"], turn_that_answers())
        n = tasks.read()[0]
        self.assertFalse(n["actif"])
        self.assertEqual(n["derniere_etat"], "ok")
        self.assertEqual(tasks.next_one(n, datetime.now()), "")

    def test_a_task_that_cannot_start_writes_it_and_is_not_restarted_in_a_loop(self):
        t = self.make_task(notifier="c1")
        tasks.modify(t["id"], cree=(LUNDI_8H - timedelta(days=3)).isoformat())
        with (
            mock.patch.object(
                _m,
                "activate_work",
                mock.Mock(side_effect=ValueError("Le dossier de travail « x » n'est plus dans la liste.")),
            ),
            mock.patch.object(_m, "turn", mock.Mock(side_effect=AssertionError("ne démarre pas"))),
        ):
            self.assertEqual(tasks.run_first_due(LUNDI_8H), t["id"])
            n = tasks.read()[0]
            self.assertEqual((n["derniere_etat"], len(n["historique"])), ("erreur", 1))
            self.assertIn("n'est plus dans la liste", n["derniere_erreur"])
            self.assertIn("n'est plus dans la liste", self.sent[-1][2])
            self.assertIsNone(
                tasks.run_first_due(LUNDI_8H + timedelta(minutes=1)), "pas de nouvelle tentative toutes les 30 secondes"
            )
            self.assertEqual(len(tasks.read()[0]["historique"]), 1)

    def test_machine_busy_the_task_waits_without_noting_anything(self):
        t = self.make_task()
        tasks.modify(t["id"], cree=(LUNDI_8H - timedelta(days=3)).isoformat())
        with (
            mock.patch.dict(_m.ACTIVE_TURNS, {"autre": threading.Event()}),
            mock.patch.object(_m, "CONCURRENT_TURNS", 1),
            mock.patch.object(_m, "turn", mock.Mock(side_effect=AssertionError("ne démarre pas"))),
        ):
            self.assertIsNone(tasks.run_first_due(LUNDI_8H))
            with self.assertRaises(ValueError):
                tasks.execute(t["id"])
        self.assertEqual((tasks.read()[0]["derniere_exec"], tasks.read()[0]["historique"]), ("", []))
        with mock.patch.object(_m, "turn", turn_that_answers()):
            self.assertEqual(tasks.run_first_due(LUNDI_8H), t["id"], "la machine est libre : elle part")

    def test_a_task_does_not_start_twice_at_the_same_time(self):
        t = self.make_task()
        libre, demarree = threading.Event(), threading.Event()

        def slow(conv, demande, emit, r=None, stop=None, *a, **k):
            demarree.set()
            libre.wait(10)
            conv["messages"] += [{"role": "assistant", "content": "ok"}]
            _m.conv_write(conv)

        fil = threading.Thread(target=lambda: self.run_task(t["id"], slow))
        fil.start()
        self.assertTrue(demarree.wait(10))
        self.assertTrue(tasks.state()["taches"][0]["en_cours"])
        with mock.patch.object(_m, "turn", turn_that_answers()), self.assertRaises(ValueError) as e:
            tasks.execute(t["id"])
        self.assertIn("déjà", str(e.exception))
        libre.set()
        fil.join(10)
        self.assertFalse(tasks.state()["taches"][0]["en_cours"])


class StopAndDelete(Base):
    def in_the_middle_of_work(self, t):
        demarree = threading.Event()

        def waits_for_stop(conv, demande, emit, r=None, stop=None, *a, **k):
            demarree.set()
            stop.wait(10)
            conv["messages"] += [{"role": "assistant", "content": "réponse partielle"}]
            _m.conv_write(conv)

        fil = threading.Thread(target=lambda: self.run_task(t["id"], waits_for_stop))
        fil.start()
        self.assertTrue(demarree.wait(10))
        return fil

    def test_stopping_a_running_task_keeps_it_scheduled_and_notifies_nobody(self):
        t = self.make_task(notifier="c1")
        fil = self.in_the_middle_of_work(t)
        tasks.stop_task(t["id"])
        fil.join(10)
        n = tasks.read()[0]
        self.assertEqual((n["derniere_etat"], n["actif"], self.sent), ("arretee", True, []))
        self.assertEqual(n["historique"][0]["etat"], "arretee")
        with self.assertRaises(ValueError):
            tasks.stop_task(t["id"])

    def test_deleting_a_running_task_really_stops_it(self):
        t = self.make_task(notifier="c1")
        fil = self.in_the_middle_of_work(t)
        tasks.remove(t["id"])
        fil.join(10)
        self.assertFalse(fil.is_alive(), "le tour a été arrêté")
        self.assertEqual(
            (tasks.read(), self.sent, tasks.RUNNING),
            ([], [], {}),
            "supprimée : plus rien ne s'écrit, personne n'est prévenu",
        )
        self.assertIsNone(tasks.run_first_due(LUNDI_8H + timedelta(days=30)))

    def test_the_conversation_is_kept_by_default_and_erased_on_request(self):
        t = self.make_task()
        conv = self.run_task(t["id"], turn_that_answers())
        tasks.remove(t["id"])
        self.assertTrue(storage.conv_exists(conv), "la conversation reste : elle contient les résultats")
        t2 = self.make_task(nom="Autre")
        conv2 = self.run_task(t2["id"], turn_that_answers())
        tasks.remove(t2["id"], conversation=True)
        self.assertFalse(storage.conv_exists(conv2))

    def test_deleting_with_its_conversation_in_the_middle_of_work_leaves_no_trace(self):
        t = self.make_task()
        fil = self.in_the_middle_of_work(t)
        conv = tasks.read()[0]["derniere_conv"]
        tasks.remove(t["id"], conversation=True)
        fil.join(10)
        self.assertFalse(storage.conv_exists(conv), "la fin du tour n'a pas réécrit la conversation")
        self.assertEqual(tasks.TO_REMOVE, set())

    def test_deleting_an_unknown_task_is_said(self):
        with self.assertRaises(ValueError):
            tasks.remove("inconnue")

    def test_a_task_interrupted_by_lutin_stopping_is_said_interrupted(self):
        t = self.make_task()
        tasks.modify(t["id"], derniere_etat="en_cours", derniere_conv="abc")
        self.assertEqual(tasks.state()["taches"][0]["derniere_etat"], "interrompue", "affiché tout de suite")
        with mock.patch.object(tasks, "_look", lambda: False):
            tasks.start()
        n = tasks.read()[0]
        self.assertEqual(n["derniere_etat"], "interrompue")
        self.assertIn("arrêté", n["derniere_erreur"])
        recovered = [e["detail"] for e in task_table.events("scheduled-" + t["id"]) if e["type"] == "recovered"]
        self.assertEqual(recovered, [{"resumed": False, "run": "interrompue"}], "the task's history says it too")


class Notification(Base):
    def test_a_channel_removed_meanwhile_is_said_without_breaking_the_task(self):
        t = self.make_task(notifier="c1")

        def broken_send(channel, title, text):
            raise ValueError("Ce canal n'existe plus.")

        with mock.patch.object(notifications, "send", broken_send):
            self.run_task(t["id"], turn_that_answers())
        n = tasks.read()[0]
        self.assertEqual(n["derniere_etat"], "ok")
        self.assertIn("n'existe plus", n["derniere_notif"])


if __name__ == "__main__":
    unittest.main()
