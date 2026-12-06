"""One task model (V2 L-1, ADR 0025, migration M-3): missions, scheduled tasks and background jobs in one table.

What is fixed here:
- the transition table: each allowed transition passes, each other one is refused, `cancelled` is final;
- the states of 1.x map to the shared states;
- M-3 saves the three JSON files with the database, imports them, pauses what was running (never resumed alone), and
  leaves the database as it was when it is interrupted;
- after M-3 the modules read the table, and every write goes to the table then to the JSON file (dual write), so that
  going back to 1.x shows the same missions, tasks and jobs;
- before M-3 nothing changes: the JSON files only, as in 1.x;
- each change of state is an event of the task, and the flows of the modules only make allowed transitions.
The data are built by the modules' own write paths before the migration (the 1.x behaviour), never taken from a folder
of a person.
"""

import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine and its temporary folders (imported as a module: its tests do not run here)

from lutin import background_jobs, budgets, mission, scheduled_tasks, schema_migrations, store, tasks  # noqa: E402

A = T.A


def a_mission(ident, etat, **fields):
    """A mission as mission.create writes it."""
    record = {
        "id": ident,
        "nom": "Mission " + ident,
        "cahier": "Range les notes",
        "travail": "w1",
        "dossier": "C:/projet",
        "duree_h": 4,
        "autonome": True,
        "etat": etat,
        "conv": "c" + ident[1:],
        "lie": False,
        "tours": 3,
        "debut": 1_760_000_000,
        "fin": 0,
        "bilan": "",
        "question": "",
        "note": "",
        "message": "",
        "erreurs": 0,
        "sans_action": 0,
        "actions": 2,
    }
    record.update(fields)
    return record


def a_scheduled(ident, **fields):
    """A scheduled task as scheduled_tasks.add writes it."""
    record = {
        "id": ident,
        "nom": "Veille " + ident,
        "prompt": "Résume les nouvelles",
        "heure": "08:00",
        "jours": [0, 1, 2, 3, 4],
        "actif": True,
        "travail": "",
        "notifier": "",
        "date": "",
        "derniere_exec": 0,
        "derniere_etat": "",
        "derniere_conv": "",
        "historique": [],
    }
    record.update(fields)
    return record


def a_job(ident, **fields):
    """A background job as background_jobs.create writes it."""
    record = {
        "id": ident,
        "nom": "Résumés " + ident,
        "dossier": "C:/docs",
        "motifs": ["*.md"],
        "consigne": "Résume",
        "regulier": False,
        "intervalle_h": 24,
        "pause": False,
        "valide": True,
        "cree": 1_760_000_000,
    }
    record.update(fields)
    return record


class TransitionTable(unittest.TestCase):
    def test_each_allowed_transition_passes_and_each_other_is_refused(self):
        self.assertEqual(len(tasks.STATES), 11)
        for before in tasks.STATES:
            for after in tasks.STATES:
                expected = after in tasks.TRANSITIONS[before]
                self.assertEqual(tasks.allowed(before, after), expected, f"{before} -> {after}")
        self.assertEqual(tasks.TRANSITIONS["cancelled"], frozenset(), "cancelled is final")
        self.assertFalse(tasks.allowed("completed", "running"), "a finished task is started again from pending")
        self.assertFalse(tasks.allowed("running", "running"), "no transition to itself")
        self.assertFalse(tasks.allowed("running", "nowhere"))
        self.assertTrue(set().union(*tasks.TRANSITIONS.values()) <= set(tasks.STATES))

    def test_the_states_of_1x_map_to_the_shared_states(self):
        for etat, state in (
            ("en_cours", "running"),
            ("pause", "paused"),
            ("bloquee", "blocked"),
            ("terminee", "completed"),
        ):
            self.assertEqual(tasks.state_of("mission", a_mission("0000000a", etat)), state)
        for etat, state in (
            ("attente", "pending"),
            ("en_cours", "running"),
            ("a_valider", "waiting_approval"),
            ("termine", "completed"),
            ("erreur", "failed"),
        ):
            self.assertEqual(tasks.state_of("job", a_job("000000f1"), etat), state)
        self.assertEqual(tasks.state_of("job", a_job("000000f1", pause=True), "attente"), "paused")
        self.assertEqual(tasks.state_of("job", a_job("000000f1", pause=True), "termine"), "completed")
        self.assertEqual(tasks.state_of("scheduled", a_scheduled("s1")), "pending")
        self.assertEqual(tasks.state_of("scheduled", a_scheduled("s1", actif=False)), "paused")
        self.assertEqual(tasks.state_of("scheduled", a_scheduled("s1", derniere_etat="en_cours")), "running")
        self.assertEqual(
            tasks.state_of("mission", a_mission("0000000a", "inconnu")), "paused", "unknown: never running"
        )


class BudgetTable(unittest.TestCase):
    def test_the_first_spent_budget_in_the_declared_order_wins(self):
        spent = budgets.exceeded("mission", {"hours": 9, "turns": 500}, {"hours": 8, "turns": 400})
        self.assertEqual((spent.budget.name, spent.used, spent.limit, spent.budget.effect), ("hours", 9, 8, "stop"))
        self.assertEqual(spent.detail(), {"budget": "hours", "used": 9, "limit": 8, "effect": "stop"})
        self.assertIsNone(budgets.exceeded("mission", {"hours": 1, "turns": 3}, {"hours": 8, "turns": 400}))
        self.assertIsNone(budgets.exceeded("mission", {"hours": 9}, {"hours": 0}), "0 means no limit")
        self.assertIsNone(budgets.exceeded("mission", {"hours": 9}, {}), "no limit given")
        later = budgets.exceeded("mission", {"errors": 3, "hours": 1}, {"errors": 3, "hours": 8})
        self.assertEqual((later.budget.name, later.budget.effect), ("errors", "pause"))
        self.assertIsNone(budgets.exceeded("job", {"hours": 99}, {"hours": 1}), "a job has no budget of hours")
        self.assertEqual(budgets.exceeded("job", {"errors": 5}, {"errors": 5}).budget.effect, "pause")
        self.assertTrue(
            all(b.effect in ("stop", "pause", "block", "fail") for b in budgets.BUDGETS)
        )  # `fail`: the task tree
        self.assertTrue(all(b.kind in tasks.KINDS for b in budgets.BUDGETS))


class Data(unittest.TestCase):
    """A data folder of its own, with a database that 1.x left (user_version 1) unless `new` is asked."""

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-tasks-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        patch = mock.patch.object(A, "DATA", self.data)
        patch.start()
        self.addCleanup(patch.stop)
        store.close()
        self.addCleanup(store.close)
        # A database as 1.x leaves it: the store builds it, then it goes back to the 1.x version.
        with mock.patch.object(schema_migrations, "new_database"):
            store.connection()
        store.close()

    def build_with_1x(self, missions=(), scheduled=(), jobs=(), job_states=None):
        """Writes the three files through the modules, before M-3: the 1.x path."""
        self.assertFalse(tasks.available(), "1.x database")
        mission._write(list(missions))
        scheduled_tasks._write(list(scheduled))
        background_jobs._write_works(list(jobs))
        for ident, state in (job_states or {}).items():
            background_jobs.write_state(ident, {"etat": state, "faits": {}, "erreurs": {}})

    def json_file(self, name):
        return json.loads((self.data / name).read_text(encoding="utf-8"))

    def rows(self):
        return {
            row["id"]: dict(row)
            for row in store.connection().execute("SELECT * FROM tasks ORDER BY kind, position").fetchall()
        }

    def events_of(self, task_id):
        return tasks.events(task_id)


class Migration(Data):
    def test_before_m3_nothing_changes_the_files_only(self):
        self.build_with_1x(missions=[a_mission("0000000a", "pause")])
        self.assertIsNone(tasks.records("mission"))
        self.assertEqual([m["id"] for m in mission.read()], ["0000000a"])
        mission.modify("0000000a", etat="en_cours")
        self.assertEqual(self.json_file("missions.json")[0]["etat"], "en_cours")
        tables = {r[0] for r in store.connection().execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertNotIn("tasks", tables, "nothing written in silence")
        self.assertIn("M-3", [m.name for m in schema_migrations.pending()])

    def test_m3_saves_the_files_imports_them_and_pauses_what_was_running(self):
        self.build_with_1x(
            missions=[
                a_mission("0000000a", "en_cours", autonome=True),
                a_mission("0000000b", "terminee", bilan="Fini."),
                a_mission("0000000c", "bloquee", question="Quel dossier ?"),
            ],
            scheduled=[
                a_scheduled(
                    "s1",
                    historique=[
                        {"debut": 1_760_000_000, "etat": "ok", "conv": "c1"},
                        {"debut": 1_760_086_400, "etat": "erreur", "conv": "c2", "erreur": "moteur absent"},
                    ],
                ),
                a_scheduled("s2", actif=False),
            ],
            jobs=[a_job("000000f1"), a_job("000000f2"), a_job("000000f3")],
            job_states={"000000f1": "en_cours", "000000f2": "a_valider", "000000f3": "termine"},
        )
        done = schema_migrations.run("page")
        self.assertIn("M-3", done["done"])
        self.assertTrue(tasks.available())
        with zipfile.ZipFile(done["backup"]) as archive:
            names = archive.namelist()
            self.assertIn("missions.json", names)
            self.assertIn("planifie.json", names)
            self.assertIn("fond/travaux.json", names)
            self.assertEqual(json.loads(archive.read("missions.json"))[0]["etat"], "en_cours", "the state before")
        rows = self.rows()
        self.assertEqual(
            {i: (r["kind"], r["state"]) for i, r in rows.items()},
            {
                "mission-0000000a": ("mission", "paused"),
                "mission-0000000b": ("mission", "completed"),
                "mission-0000000c": ("mission", "blocked"),
                "scheduled-s1": ("scheduled", "pending"),
                "scheduled-s2": ("scheduled", "paused"),
                "job-000000f1": ("job", "paused"),
                "job-000000f2": ("job", "waiting_approval"),
                "job-000000f3": ("job", "completed"),
            },
        )
        running = rows["mission-0000000a"]
        self.assertTrue(running["reason"], "the person reads why it is paused")
        self.assertEqual(
            json.loads(running["rights"]), {"autonome": True, "auto_ecriture": False, "auto_commandes": False}
        )
        self.assertEqual(rows["mission-0000000b"]["result"], "Fini.")
        self.assertEqual(json.loads(rows["scheduled-s1"]["rights"]), {"read_only": True})
        # never resumed alone: the mission's own state says so, in the table and in its file
        self.assertEqual(mission.find("0000000a")["etat"], "pause")
        self.assertEqual(self.json_file("missions.json")[0]["etat"], "pause")
        self.assertTrue(background_jobs.find("000000f1")["pause"])
        self.assertTrue(self.json_file("fond/travaux.json")[0]["pause"])
        # the history becomes events
        kinds = [e["type"] for e in self.events_of("scheduled-s1")]
        self.assertEqual(kinds, ["imported", "run", "run"])
        self.assertEqual(self.events_of("scheduled-s1")[2]["detail"]["error"], "moteur absent")
        first = self.events_of("mission-0000000a")
        self.assertEqual((first[0]["type"], first[0]["from_state"], first[0]["to_state"]), ("imported", "", "paused"))
        self.assertEqual(schema_migrations.run("page")["done"], [], "once")

    def test_an_interrupted_m3_leaves_everything_as_before_then_runs_again(self):
        self.build_with_1x(missions=[a_mission("0000000a", "en_cours")])
        real = schema_migrations._APPLY["M-3"]

        def half(connection):
            real(connection)
            raise KeyboardInterrupt

        with mock.patch.dict(schema_migrations._APPLY, {"M-3": half}), self.assertRaises(KeyboardInterrupt):
            schema_migrations.run("page")
        self.assertFalse(tasks.available())
        self.assertEqual(self.json_file("missions.json")[0]["etat"], "en_cours", "the file is untouched")
        self.assertEqual(mission.read()[0]["etat"], "en_cours")
        schema_migrations.run("page")
        self.assertEqual(mission.read()[0]["etat"], "pause")

    def test_a_new_database_has_the_tables_and_the_modules_use_them(self):
        store.close()
        (self.data / "lutin.db").unlink()
        for leftover in self.data.glob("lutin.db-*"):
            leftover.unlink()
        store.connection()
        self.assertTrue(tasks.available())
        self.assertEqual(mission.read(), [])
        self.assertEqual(self.rows(), {})


class AfterMigration(Data):
    def setUp(self):
        super().setUp()
        self.build_with_1x(
            missions=[a_mission("0000000a", "pause"), a_mission("0000000b", "terminee")],
            scheduled=[a_scheduled("s1")],
            jobs=[a_job("000000f1")],
            job_states={"000000f1": "attente"},
        )
        schema_migrations.run("page")

    def test_the_table_is_read_and_each_write_goes_to_both(self):
        (self.data / "missions.json").unlink()
        self.assertEqual([m["id"] for m in mission.read()], ["0000000a", "0000000b"], "the table, not the file")
        mission.modify("0000000a", etat="en_cours", note="Continue")
        self.assertEqual(self.json_file("missions.json"), mission.read(), "the file follows: 1.x reads the same")
        self.assertEqual(self.rows()["mission-0000000a"]["state"], "running")
        scheduled_tasks.modify("s1", actif=False)
        self.assertEqual(self.json_file("planifie.json"), scheduled_tasks.read())
        self.assertEqual(self.rows()["scheduled-s1"]["state"], "paused")
        background_jobs.action("000000f1", "pause")
        self.assertEqual(self.json_file("fond/travaux.json"), background_jobs.read_works())
        self.assertEqual(self.rows()["job-000000f1"]["state"], "paused")

    def test_a_change_of_state_is_an_event_and_a_removal_takes_the_task_away(self):
        mission.modify("0000000a", etat="en_cours")
        mission.modify("0000000a", etat="bloquee", question="Quel dossier ?")
        mission.modify("0000000a", note="sans changement d'état")
        states = [(e["from_state"], e["to_state"]) for e in self.events_of("mission-0000000a") if e["type"] == "state"]
        self.assertEqual(states, [("paused", "running"), ("running", "blocked")])
        mission.action("supprimer", {"id": "0000000a"})
        self.assertNotIn("mission-0000000a", self.rows())
        self.assertEqual(self.events_of("mission-0000000a"), [], "its history goes with it")
        self.assertEqual([m["id"] for m in self.json_file("missions.json")], ["0000000b"])

    def test_the_flows_of_the_modules_only_make_allowed_transitions(self):
        for name in ("reprendre", "pause", "reprendre", "arreter"):
            mission.action(name, {"id": "0000000a"})
        for operation in ("pause", "reprendre", "valider", "relancer"):
            background_jobs.action("000000f1", operation)
        for state in ("en_cours", "a_valider", "attente", "en_cours", "termine", "attente", "en_cours", "erreur"):
            background_jobs.write_state("000000f1", {"etat": state})
        for fields in ({"derniere_etat": "en_cours"}, {"derniere_etat": "ok"}, {"actif": False}, {"actif": True}):
            scheduled_tasks.modify("s1", **fields)
        unexpected = [
            (t, e["from_state"], e["to_state"])
            for t in self.rows()
            for e in self.events_of(t)
            if e["type"] == "state_unexpected"
        ]
        self.assertEqual(unexpected, [])
        # stopped by the person: cancelled, not completed (ADR 0028, G-5: how a mission ended is part of its state)
        self.assertEqual(self.rows()["mission-0000000a"]["state"], "cancelled")
        self.assertEqual(self.rows()["job-000000f1"]["state"], "failed")

    def test_a_transition_out_of_the_table_is_applied_and_recorded_as_unexpected(self):
        mission.modify("0000000b", etat="en_cours")  # 1.x never does it: completed -> running
        self.assertEqual(mission.find("0000000b")["etat"], "en_cours", "the person's work is never refused")
        (last,) = [e for e in self.events_of("mission-0000000b") if e["type"] != "imported"]
        self.assertEqual(
            (last["type"], last["from_state"], last["to_state"]), ("state_unexpected", "completed", "running")
        )

    def test_the_listing_gathers_the_three_kinds(self):
        listing = tasks.listing()
        self.assertEqual(
            [(t["id"], t["kind"], t["state"]) for t in listing],
            [
                ("job-000000f1", "job", "paused"),  # waiting when migrated: paused, resumed by the person
                ("mission-0000000a", "mission", "paused"),
                ("mission-0000000b", "mission", "completed"),
                ("scheduled-s1", "scheduled", "pending"),
            ],
        )
        self.assertEqual(listing[1]["title"], "Mission 0000000a")
        self.assertNotIn("record", listing[1], "the stored record stays inside")


class Routes(Data):
    def test_the_task_routes_say_when_the_migration_waits_then_list(self):
        self.build_with_1x(missions=[a_mission("0000000a", "pause")])
        waiting = T.appel("GET", "/tasks")
        self.assertEqual((waiting["available"], waiting["tasks"]), (False, []))
        self.assertTrue(waiting["notice"])
        schema_migrations.run("page")
        listed = T.appel("GET", "/tasks")
        self.assertEqual([t["id"] for t in listed["tasks"]], ["mission-0000000a"])
        events = T.appel("GET", "/tasks/mission-0000000a/events")["events"]
        self.assertEqual(events[0]["type"], "imported")
        self.assertEqual(T.appel("GET", "/tasks/mission-ffffffff/events", attendu=404)["code"], "not_found")


if __name__ == "__main__":
    unittest.main()
