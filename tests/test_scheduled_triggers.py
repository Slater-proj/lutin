"""Triggers of scheduled tasks (LEARNING-010): a cron rule and an interval besides the weekly time, what happens to the
runs that fell while Lutin was off (a policy per task, default skip and report), retries with a bounded backoff, and
the explicit end states. The model is replaced by a fake turn, the clock is passed in."""

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-triggers-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import notifications, scheduled_tasks as tasks  # noqa: E402
from lutin import tasks as task_table  # noqa: E402

MONDAY = datetime(2026, 11, 9, 8, 30)  # a Monday


def answers(text="Done.", seen=None):
    def fake(conv, request, emit, r=None, stop=None, replace=None, identity="", read_only=False, **k):
        assert read_only and identity == "planifié", "a scheduled task is always read-only"
        if seen is not None:
            seen.append(request)
        conv["messages"] += [{"role": "user", "content": request}, {"role": "assistant", "content": text}]
        _m.conv_write(conv)

    return fake


def says_nothing(conv, request, emit, r=None, stop=None, replace=None, identity="", read_only=False, **k):
    conv["messages"] += [{"role": "user", "content": request}]
    _m.conv_write(conv)


class Base(unittest.TestCase):
    def setUp(self):
        tasks._write([])
        tasks.RUNNING.clear()
        self.sent = []
        self.now = MONDAY  # the clock of the scheduler, moved by the tests
        patches = (
            mock.patch.object(tasks, "_now", lambda: self.now),
            mock.patch.object(notifications, "find", lambda ident: {"id": ident} if ident == "c1" else None),
            mock.patch.object(
                notifications, "send", lambda channel, title, text: self.sent.append((channel, title, text))
            ),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def cron_task(self, rule="30 8 * * *", **extra):
        fields = {"nom": "Cron", "prompt": "Summarise.", "heure": "", "jours": [], "trigger": "cron", "cron_text": rule}
        fields.update(extra)
        return tasks.add(**fields)

    def run_with(self, turn, ident):
        with mock.patch.object(_m, "turn", turn):
            return tasks.execute(ident)

    def created_before(self, ident, delta=timedelta(days=3)):
        tasks.modify(ident, cree=(MONDAY - delta).isoformat())

    def stored(self, ident):
        return next(t for t in tasks.read() if t["id"] == ident)


class Validation(Base):
    def test_a_cron_task_keeps_its_rule_normalised_and_no_weekly_time(self):
        t = self.cron_task("  30   8 * * mon-fri ")
        self.assertEqual(
            (t["declencheur"], t["cron"], t["heure"], t["jours"], t["date"]), ("cron", "30 8 * * mon-fri", "", [], "")
        )

    def test_a_bad_or_too_frequent_rule_is_refused_and_nothing_is_stored(self):
        for rule in ("", "* * * *", "61 * * * *", "* * * * *", "*/4 * * * *", "0,3 * * * *"):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                self.cron_task(rule)
        self.assertEqual(tasks.read(), [])
        self.assertTrue(self.cron_task("*/5 * * * *"))

    def test_an_interval_task_between_five_minutes_and_a_month(self):
        t = tasks.add("Every", "Do it.", "", [], trigger="intervalle", interval=90)
        self.assertEqual((t["declencheur"], t["intervalle"], t["heure"], t["jours"]), ("intervalle", 90, "", []))
        for bad in (0, 4, -5, 44641, "x", None, True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                tasks.add("Every", "Do it.", "", [], trigger="intervalle", interval=bad)

    def test_an_unknown_trigger_policy_or_retry_count_is_refused(self):
        with self.assertRaises(ValueError):
            tasks.add("A", "B", "08:00", [1], trigger="webhook")
        with self.assertRaises(ValueError):
            self.cron_task(missed="catch_up")
        for bad in (-1, 6, "x", True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.cron_task(retries=bad)

    def test_the_default_is_skip_and_report_with_no_retry(self):
        t = self.cron_task()
        self.assertEqual((t["manquee"], t["essais_max"]), ("ignorer", 0))
        w = tasks.add("W", "Do it.", "08:00", [0])
        self.assertEqual(w["manquee"], "ignorer", "also for the weekly trigger")

    def test_a_task_is_changed_from_weekly_to_cron_and_starts_again_from_now(self):
        w = tasks.add("W", "Do it.", "08:00", [0])
        tasks.modify(w["id"], actif=False)
        changed = tasks.change(w["id"], "W", "Do it.", "", [], trigger="cron", cron_text="0 9 * * *")
        self.assertEqual((changed["declencheur"], changed["cron"], changed["actif"]), ("cron", "0 9 * * *", True))
        self.assertEqual(changed["manquee"], "ignorer", "what is not given stays")
        again = tasks.change(w["id"], "W", "Do it.", "", [], retries=3)
        self.assertEqual((again["cron"], again["essais_max"]), ("0 9 * * *", 3), "the rule stays when not given")


class Moments(Base):
    def test_cron_is_due_at_its_last_planned_moment_once(self):
        t = self.cron_task("30 8 * * *")
        self.created_before(t["id"])
        task = self.stored(t["id"])
        self.assertEqual(tasks.due(task, MONDAY), MONDAY.replace(minute=30), "08:30 is due at 08:30")
        self.assertEqual(tasks.due(task, MONDAY + timedelta(hours=3)), MONDAY, "still due later the same day")
        self.assertEqual(
            tasks.due(task, MONDAY - timedelta(minutes=1)), MONDAY - timedelta(days=1), "yesterday's, if not done"
        )
        done = dict(task, derniere_exec=MONDAY.isoformat())
        self.assertIsNone(tasks.due(done, MONDAY + timedelta(hours=3)), "done")
        self.assertIsNone(tasks.due(dict(task, actif=False), MONDAY), "paused")
        self.assertIsNone(
            tasks.due(dict(task, cree=MONDAY.isoformat()), MONDAY), "created at the minute: waits for the next one"
        )

    def test_the_next_moment_of_a_cron_task(self):
        t = self.cron_task("30 8 * * 1-5")
        friday = datetime(2026, 11, 13, 9, 0)
        task = dict(self.stored(t["id"]), derniere_exec=friday.replace(hour=8, minute=30).isoformat())
        self.assertEqual(tasks.next_one(task, friday), "2026-11-16T08:30", "Friday goes to Monday")
        self.assertEqual(tasks.next_one(dict(task, actif=False), MONDAY), "")

    def test_interval_runs_from_the_last_start_and_from_creation_at_first(self):
        t = tasks.add("Every", "Do it.", "", [], trigger="intervalle", interval=60)
        tasks.modify(t["id"], cree=MONDAY.isoformat())
        task = self.stored(t["id"])
        self.assertIsNone(tasks.due(task, MONDAY + timedelta(minutes=59)))
        self.assertEqual(tasks.due(task, MONDAY + timedelta(minutes=61)), MONDAY + timedelta(minutes=60))
        ran = dict(task, derniere_exec=(MONDAY + timedelta(minutes=70)).isoformat())
        self.assertIsNone(tasks.due(ran, MONDAY + timedelta(minutes=120)))
        self.assertEqual(tasks.due(ran, MONDAY + timedelta(minutes=131)), MONDAY + timedelta(minutes=130))
        self.assertEqual(
            tasks.next_one(ran, MONDAY + timedelta(minutes=80)),
            (MONDAY + timedelta(minutes=130)).isoformat(timespec="minutes"),
        )

    def test_a_run_of_a_cron_task_goes_through_the_loop_and_is_noted(self):
        t = self.cron_task("30 8 * * *")
        self.created_before(t["id"])
        with mock.patch.object(_m, "turn", answers()):
            self.assertEqual(tasks.run_first_due(MONDAY), t["id"])
            self.assertIsNone(tasks.run_first_due(MONDAY + timedelta(minutes=1)), "once per planned moment")
        self.assertEqual(self.stored(t["id"])["derniere_etat"], "ok")


class MissedWhileOff(Base):
    """What Lutin does at start for the runs that fell while it was off."""

    def planned_three_times(self, **extra):
        t = self.cron_task("0 * * * *", **extra)  # every hour
        tasks.modify(
            t["id"],
            cree=(MONDAY - timedelta(hours=10)).isoformat(),
            derniere_exec=(MONDAY - timedelta(hours=4)).isoformat(),
        )
        return t

    def test_by_default_the_missed_runs_are_skipped_and_reported_not_run(self):
        t = self.planned_three_times(notifier="c1")
        now = MONDAY.replace(minute=10)  # off since 04:00: the runs of 05, 06, 07, 08 are missed
        with mock.patch.object(_m, "turn", mock.Mock(side_effect=AssertionError("a missed run is not run"))):
            skipped = tasks.reconcile_missed(now)
            self.assertEqual(skipped, [t["id"]])
            self.assertIsNone(tasks.run_first_due(now), "nothing is due any more")
        task = self.stored(t["id"])
        self.assertEqual(task["derniere_etat"], "manquee")
        self.assertIn("4", task["derniere_erreur"], "it says how many runs were missed")
        self.assertEqual((task["historique"][0]["etat"], len(task["historique"])), ("manquee", 1))
        self.assertEqual(self.sent[-1][0], "c1", "reported to its channel")
        self.assertIn("4", self.sent[-1][2])
        self.assertEqual(task["derniere_exec"], (MONDAY - timedelta(hours=4)).isoformat(), "the last real run is kept")
        missed = [e for e in task_table.events("scheduled-" + t["id"]) if e["type"] == "missed"]
        self.assertEqual(missed[0]["detail"]["count"], 4)
        # the next planned moment is normal
        self.assertEqual(tasks.next_one(self.stored(t["id"]), now), "2026-11-09T09:00")
        later = MONDAY.replace(hour=9, minute=0)
        with mock.patch.object(_m, "turn", answers()):
            self.assertEqual(tasks.run_first_due(later), t["id"], "the 09:00 run happens")

    def test_with_the_once_policy_one_run_catches_up_and_says_how_many_were_missed(self):
        t = self.planned_three_times(missed="une_fois")
        now = MONDAY.replace(minute=10)
        self.assertEqual(tasks.reconcile_missed(now), [], "nothing skipped")
        seen = []
        with mock.patch.object(_m, "turn", answers(seen=seen)):
            self.assertEqual(tasks.run_first_due(now), t["id"])
            self.assertIsNone(tasks.run_first_due(now + timedelta(minutes=1)), "one run, not four")
        self.assertIn("4", seen[0], "the request says how many runs it stands for")
        self.assertEqual(self.stored(t["id"])["derniere_etat"], "ok")

    def test_a_task_from_before_the_policy_existed_keeps_its_catch_up(self):
        t = self.planned_three_times()
        raw = [
            {k: v for k, v in task.items() if k != "manquee"} if task["id"] == t["id"] else task
            for task in tasks.read()
        ]
        tasks._write(raw)
        self.assertEqual(tasks.reconcile_missed(MONDAY.replace(minute=10)), [])
        with mock.patch.object(_m, "turn", answers()):
            self.assertEqual(tasks.run_first_due(MONDAY.replace(minute=10)), t["id"])

    def test_nothing_is_missed_when_nothing_was_due(self):
        self.planned_three_times()
        self.assertEqual(tasks.reconcile_missed(MONDAY.replace(minute=0) - timedelta(hours=4, minutes=-30)), [])

    def test_a_weekly_task_missed_on_a_former_day_is_reported(self):
        """Off from Friday to Monday: the run of Saturday was missed, and nothing said so."""
        t = tasks.add("W", "Do it.", "08:00", [3, 5], notifier="c1")  # Thursday and Saturday
        tasks.modify(t["id"], cree=(MONDAY - timedelta(days=30)).isoformat(), derniere_exec="2026-11-04T09:00:00")
        self.assertEqual(tasks.reconcile_missed(MONDAY), [t["id"]])
        task = self.stored(t["id"])
        self.assertEqual((task["derniere_etat"], task["actif"]), ("manquee", True))
        self.assertIn("2", task["derniere_erreur"])
        self.assertEqual(self.sent[-1][0], "c1")
        self.assertEqual(tasks.reconcile_missed(MONDAY + timedelta(minutes=5)), [], "reported once")
        self.assertEqual(tasks.next_one(task, MONDAY), "2026-11-12T08:00")

    def test_a_one_time_task_missed_on_a_former_day_is_reported_then_paused(self):
        self.now = MONDAY - timedelta(days=5)
        t = tasks.add("Once", "Do it.", "08:00", [], date="2026-11-07")
        self.assertEqual(tasks.reconcile_missed(MONDAY), [t["id"]])
        task = self.stored(t["id"])
        self.assertEqual((task["derniere_etat"], task["actif"]), ("manquee", False))

    def test_the_once_policy_catches_up_a_former_day_and_an_older_task_reports_it(self):
        t = tasks.add("W", "Do it.", "08:00", [5], missed="une_fois")
        old = tasks.add("Old", "Do it.", "08:00", [5])
        for task in (t, old):
            tasks.modify(task["id"], cree=(MONDAY - timedelta(days=16)).isoformat())
        tasks.modify(old["id"], manquee="")
        self.assertEqual(tasks.reconcile_missed(MONDAY), [old["id"]])
        self.assertEqual(tasks.next_one(self.stored(t["id"]), MONDAY), "2026-11-07T08:00")
        seen = []
        with mock.patch.object(_m, "turn", answers(seen=seen)):
            self.assertEqual(tasks.run_first_due(MONDAY), t["id"])
            self.now = MONDAY + timedelta(minutes=1)
            self.assertIsNone(tasks.run_first_due(self.now), "one run")
        self.assertIn("2", seen[0].split("Do it.")[0].split("Rattrapage")[1], "the two Saturdays")

    def test_an_old_one_time_task_never_runs_out_of_the_blue(self):
        self.now = MONDAY - timedelta(days=90)
        old = tasks.add(
            "Spring", "Do it.", "08:00", [], date=(MONDAY - timedelta(days=60)).date().isoformat(), missed="une_fois"
        )
        late = tasks.add(
            "Late", "Do it.", "08:00", [], date=(MONDAY - timedelta(days=2)).date().isoformat(), missed="une_fois"
        )
        self.assertEqual(tasks.reconcile_missed(MONDAY), [old["id"]])
        task = self.stored(old["id"])
        self.assertEqual((task["derniere_etat"], task["actif"]), ("manquee", False))
        self.assertIsNotNone(tasks.due(self.stored(late["id"]), MONDAY), "two days late: caught up")

    def test_a_task_turned_on_again_starts_from_now(self):
        t = self.planned_three_times(retries=2)
        tasks.modify(t["id"], essai_a=MONDAY.isoformat(), essais_faits=1, derniere_etat="nouvel_essai")
        tasks.switch(t["id"], False)
        self.now = MONDAY + timedelta(days=20)
        task = tasks.switch(t["id"], True)
        self.assertIsNone(tasks.due(task, self.now), "nothing of the twenty days is caught up")
        self.assertFalse(tasks.retry_due(task, self.now))
        self.assertEqual((task["derniere_etat"], task["essais_faits"]), ("erreur", 0))
        self.assertIsNotNone(tasks.due(task, self.now + timedelta(hours=1)))
        self.assertEqual(tasks.switch(t["id"], True)["repere"], task["repere"], "already on: nothing changes")

    def test_a_paused_or_running_task_is_left_alone(self):
        t = self.planned_three_times()
        tasks.modify(t["id"], actif=False)
        self.assertEqual(tasks.reconcile_missed(MONDAY.replace(minute=10)), [])
        tasks.modify(t["id"], actif=True)
        tasks.RUNNING[t["id"]] = mock.Mock()
        self.assertEqual(tasks.reconcile_missed(MONDAY.replace(minute=10)), [])

    def test_a_weekly_and_an_interval_task_follow_the_same_policy(self):
        w = tasks.add("W", "Do it.", "08:00", [0])
        self.created_before(w["id"])
        i = tasks.add("I", "Do it.", "", [], trigger="intervalle", interval=60)
        tasks.modify(i["id"], cree=(MONDAY - timedelta(hours=5)).isoformat())
        self.assertEqual(sorted(tasks.reconcile_missed(MONDAY)), sorted([w["id"], i["id"]]))
        self.assertEqual(self.stored(i["id"])["derniere_etat"], "manquee")
        self.assertIn("5", self.stored(i["id"])["derniere_erreur"], "five hours of an hourly task")
        self.assertEqual(
            tasks.next_one(self.stored(i["id"]), MONDAY), (MONDAY + timedelta(minutes=60)).isoformat(timespec="minutes")
        )

    def test_starting_lutin_looks_for_the_missed_runs_before_the_loop_runs_anything(self):
        t = self.planned_three_times()
        self.now = MONDAY.replace(minute=10)
        with mock.patch.object(tasks, "_look", lambda: False):
            tasks.start()
        self.assertEqual(self.stored(t["id"])["derniere_etat"], "manquee")

    def test_a_far_off_period_is_counted_with_a_bound(self):
        t = self.cron_task("*/5 * * * *")
        tasks.modify(t["id"], cree=(MONDAY - timedelta(days=60)).isoformat())
        tasks.reconcile_missed(MONDAY)
        self.assertIn(str(tasks.MISSED_COUNT_LIMIT), self.stored(t["id"])["derniere_erreur"])
        self.assertIn("+", self.stored(t["id"])["derniere_erreur"], "at least that many")


class Retries(Base):
    def failing_task(self, retries=2, **extra):
        t = self.cron_task("0 * * * *", retries=retries, **extra)
        tasks.modify(t["id"], cree=(MONDAY - timedelta(hours=3)).isoformat())
        return t

    def test_the_backoff_doubles_and_is_bounded(self):
        self.assertEqual([tasks.backoff(n) for n in range(7)], [60, 120, 240, 480, 960, 1800, 1800])

    def test_a_failed_run_is_retried_after_the_backoff_then_ends_in_error(self):
        t = self.failing_task(retries=2, notifier="c1")
        with mock.patch.object(_m, "turn", says_nothing):
            self.assertEqual(tasks.run_first_due(MONDAY), t["id"])
            first = self.stored(t["id"])
            self.assertEqual((first["derniere_etat"], first["essais_faits"]), ("nouvel_essai", 0))
            at = datetime.fromisoformat(first["essai_a"])
            self.assertEqual(at, MONDAY + timedelta(seconds=60))
            self.assertEqual(self.sent, [], "no notification for an attempt that will be retried")
            self.assertIsNone(tasks.run_first_due(at - timedelta(seconds=5)), "not before the backoff")
            self.now = at + timedelta(seconds=1)
            self.assertEqual(tasks.run_first_due(self.now), t["id"], "the retry")
            second = self.stored(t["id"])
            self.assertEqual((second["derniere_etat"], second["essais_faits"]), ("nouvel_essai", 1))
            at2 = datetime.fromisoformat(second["essai_a"])
            self.assertEqual(at2, self.now + timedelta(seconds=120))
            self.now = at2 + timedelta(seconds=1)
            self.assertEqual(tasks.run_first_due(self.now), t["id"], "the last retry")
            last = self.stored(t["id"])
            self.assertEqual((last["derniere_etat"], last["essai_a"], last["essais_faits"]), ("erreur", "", 2))
            self.assertIsNone(tasks.run_first_due(self.now + timedelta(minutes=20)), "retries exhausted: nothing more")
        self.assertEqual(
            [h["etat"] for h in last["historique"]], ["erreur", "erreur", "erreur"], "every attempt is in the history"
        )
        self.assertEqual(len(self.sent), 1, "one notification, for the end")
        self.assertIn("problème", self.sent[0][1])

    def test_a_retry_that_works_ends_ok_and_clears_the_retry(self):
        t = self.failing_task(retries=2)
        with mock.patch.object(_m, "turn", says_nothing):
            tasks.run_first_due(MONDAY)
        at = datetime.fromisoformat(self.stored(t["id"])["essai_a"])
        self.now = at + timedelta(seconds=1)
        with mock.patch.object(_m, "turn", answers()):
            self.assertEqual(tasks.run_first_due(self.now), t["id"])
        done = self.stored(t["id"])
        self.assertEqual((done["derniere_etat"], done["essai_a"], done["essais_faits"]), ("ok", "", 1))
        self.assertEqual([h["etat"] for h in done["historique"]], ["ok", "erreur"])

    def test_without_retries_a_failure_is_final_at_once(self):
        t = self.failing_task(retries=0)
        with mock.patch.object(_m, "turn", says_nothing):
            tasks.run_first_due(MONDAY)
        self.assertEqual((self.stored(t["id"])["derniere_etat"], self.stored(t["id"])["essai_a"]), ("erreur", ""))

    def test_a_stopped_run_is_not_retried(self):
        t = self.failing_task(retries=3)

        def stopped(conv, request, emit, r=None, stop=None, replace=None, **k):
            tasks.stop_task(t["id"])

        self.run_with(stopped, t["id"])
        self.assertEqual((self.stored(t["id"])["derniere_etat"], self.stored(t["id"])["essai_a"]), ("arretee", ""))

    def test_a_task_that_cannot_start_is_not_retried(self):
        t = self.failing_task(retries=3)
        with mock.patch.object(_m, "activate_work", mock.Mock(side_effect=ValueError("The folder is gone."))):
            tasks.execute(t["id"])
        self.assertEqual((self.stored(t["id"])["derniere_etat"], self.stored(t["id"])["essai_a"]), ("erreur", ""))

    def test_a_new_planned_moment_starts_a_fresh_series(self):
        t = self.failing_task(retries=1)
        with mock.patch.object(_m, "turn", says_nothing):
            tasks.run_first_due(MONDAY)
            self.assertTrue(self.stored(t["id"])["essai_a"])
            self.now = MONDAY + timedelta(hours=1)
            tasks.run_first_due(self.now)  # the next planned moment comes before the retry
        fresh = self.stored(t["id"])
        self.assertEqual(fresh["essais_faits"], 0, "counted again from zero")
        self.assertTrue(fresh["essai_a"])

    def test_the_retry_waiting_survives_a_restart_and_a_paused_task_does_not_retry(self):
        t = self.failing_task(retries=2)
        with mock.patch.object(_m, "turn", says_nothing):
            tasks.run_first_due(MONDAY)
        at = datetime.fromisoformat(self.stored(t["id"])["essai_a"])
        self.assertEqual(self.stored(t["id"])["derniere_etat"], "nouvel_essai")
        with mock.patch.object(tasks, "_look", lambda: False):
            tasks.start()
        self.assertEqual(self.stored(t["id"])["essai_a"], at.isoformat(timespec="seconds"), "kept")
        tasks.modify(t["id"], actif=False)
        self.now = at + timedelta(minutes=5)
        with mock.patch.object(_m, "turn", mock.Mock(side_effect=AssertionError("paused"))):
            self.assertIsNone(tasks.run_first_due(self.now))

    def test_the_shared_task_table_follows_the_cycle_without_an_unexpected_change(self):
        t = self.failing_task(retries=1)
        with mock.patch.object(_m, "turn", says_nothing):
            tasks.run_first_due(MONDAY)
        at = datetime.fromisoformat(self.stored(t["id"])["essai_a"])
        self.assertEqual(task_table.state_of("scheduled", self.stored(t["id"])), "retrying")
        self.now = at + timedelta(seconds=1)
        with mock.patch.object(_m, "turn", answers()):
            tasks.run_first_due(self.now)
        kinds = [e["type"] for e in task_table.events("scheduled-" + t["id"])]
        self.assertNotIn("state_unexpected", kinds)


class EndStates(Base):
    def test_every_state_a_run_leaves_is_listed_and_is_terminal_or_not(self):
        self.assertEqual(set(tasks.TERMINAL_STATES), {"ok", "erreur", "arretee", "manquee", "interrompue"})
        self.assertEqual(set(tasks.OPEN_STATES), {"en_cours", "nouvel_essai"})
        self.assertFalse(set(tasks.TERMINAL_STATES) & set(tasks.OPEN_STATES))

    def test_the_state_shown_after_each_kind_of_run(self):
        t = self.cron_task("0 * * * *")
        self.created_before(t["id"])
        self.run_with(answers(), t["id"])
        self.assertIn(self.stored(t["id"])["derniere_etat"], tasks.TERMINAL_STATES)
        self.run_with(says_nothing, t["id"])
        self.assertIn(self.stored(t["id"])["derniere_etat"], tasks.TERMINAL_STATES)


if __name__ == "__main__":
    unittest.main()
