"""The task tree (V2 RUNTIME-007, ADR 0025): one hierarchy of tasks in the one `tasks` table.

What is fixed here:
- a node has a parent, dependencies, a budget, attempts, a result and a history, all in the shared table (the same rows as
  the missions, scheduled tasks and jobs: a dependency may name a mission);
- dependency gating: a node waits until its dependencies are completed, cannot start before, is freed when they are, and is
  blocked (with the reason) when one failed or was cancelled; loops, ancestors and unknown ids are refused;
- a parent is completed only when its children are; cancelling a parent cancels what is left below;
- attempts: a failed attempt retries while the budget allows it, the last one fails the node, a spent budget never completes
  it; every attempt, error, change and recovery is in the history;
- restart: the tree is read back from the database, and a node that was running is paused with the reason, not run again;
- before the data migration nothing is written.
"""

import unittest
from unittest import mock

import test_engine as T  # noqa: F401  # the fake engine and its temporary data folder (imported as a module: its tests do not run here)

from lutin import budgets, store, task_tree, tasks  # noqa: E402

TreeError = task_tree.TreeError


def a_mission_row(ident, state):
    """A mission record as the table keeps it (what `mission.create` writes), for a dependency across kinds."""
    return {
        "id": ident,
        "nom": "Mission " + ident,
        "cahier": "Work",
        "travail": "w1",
        "dossier": "C:/project",
        "duree_h": 4,
        "autonome": False,
        "etat": state,
        "conv": "",
    }


class Tree(unittest.TestCase):
    def setUp(self):
        for kind in (*task_tree.NODE_KINDS, "mission"):
            tasks.save(kind, [])
        self.addCleanup(lambda: [tasks.save(kind, []) for kind in (*task_tree.NODE_KINDS, "mission")])

    def node(self, title="Step", **kw):
        return task_tree.create(title, **kw)

    def state(self, node):
        return task_tree.find(task_tree.row_id(node))["state"]

    def test_a_node_has_its_fields_in_the_shared_table(self):
        root = self.node("Release", goal="Ship 2.0", criteria="Tests pass", budget={"attempts": 2, "hours": 3})
        a, b = (self.node(name, parent=task_tree.row_id(root), depends=[]) for name in ("Build", "Test"))
        b = task_tree.update(task_tree.row_id(b), depends=[task_tree.row_id(a)])
        row = tasks.find(task_tree.row_id(b))
        self.assertEqual((row["kind"], row["title"], row["parent"]), ("task", "Test", task_tree.row_id(root)))
        self.assertEqual(row["depends"], [task_tree.row_id(a)])
        root_row = tasks.find(task_tree.row_id(root))
        self.assertEqual(
            (root_row["goal"], root_row["criteria"], root_row["budget"], root_row["attempts"], root_row["state"]),
            ("Ship 2.0", "Tests pass", {"attempts": 2, "hours": 3}, 0, "pending"),
        )
        self.assertIn(row["id"], [t["id"] for t in tasks.listing()], "the rows of the tree are in the one list")
        shown = task_tree.tree()
        self.assertEqual([n["title"] for n in shown], ["Release"])
        self.assertEqual([c["title"] for c in shown[0]["children"]], ["Build", "Test"])
        self.assertEqual(shown[0]["progress"], {"done": 0, "total": 2})

    def test_a_node_waits_for_its_dependencies_and_is_freed_when_they_are_completed(self):
        build = self.node("Build")
        test = self.node("Test", depends=[task_tree.row_id(build)])
        test_id = task_tree.row_id(test)
        self.assertEqual(
            (test["state"], test["reason"]), ("waiting_dependency", "En attente de : %s." % task_tree.row_id(build))
        )
        self.assertEqual([n["title"] for n in task_tree.runnable()], ["Build"], "only what can start")
        with self.assertRaises(TreeError) as refused:
            task_tree.start(test_id)
        self.assertEqual(refused.exception.code, "dependency_not_met")
        with self.assertRaises(TreeError) as direct:
            task_tree.transition(test_id, "pending")
            task_tree.transition(test_id, "running")
        self.assertEqual(direct.exception.code, "dependency_not_met")
        task_tree.start(task_tree.row_id(build))
        self.assertEqual(self.state(test), "waiting_dependency", "a dependency that runs is not completed")
        task_tree.complete(task_tree.row_id(build), "built")
        self.assertEqual(self.state(test), "pending", "freed when the dependency is completed")
        self.assertEqual([n["title"] for n in task_tree.runnable()], ["Test"])
        self.assertEqual(task_tree.start(test_id)["state"], "running")

    def test_a_dependency_that_failed_or_was_cancelled_blocks_what_waits_for_it(self):
        build = self.node("Build", budget={"attempts": 1})
        test = self.node("Test", depends=[task_tree.row_id(build)])
        deploy = self.node("Deploy", depends=[task_tree.row_id(test)])
        task_tree.start(task_tree.row_id(build))
        task_tree.fail(task_tree.row_id(build), "compile error")
        self.assertEqual(self.state(build), "failed")
        blocked = task_tree.find(task_tree.row_id(test))
        self.assertEqual(blocked["state"], "blocked")
        self.assertIn(task_tree.row_id(build), blocked["reason"], "the reason names the dependency")
        self.assertEqual(self.state(deploy), "waiting_dependency", "the chain waits for a node that is only blocked")
        task_tree.cancel(task_tree.row_id(test))
        self.assertEqual(self.state(deploy), "blocked", "a cancelled dependency blocks too")
        self.assertEqual(task_tree.runnable(), [])

    def test_a_node_can_wait_for_a_mission_or_another_kind_of_task(self):
        tasks.save("mission", [a_mission_row("0000000a", "en_cours")])
        waiting = self.node("After the mission", depends=["mission-0000000a"])
        self.assertEqual(waiting["state"], "waiting_dependency")
        self.assertEqual(task_tree.runnable(), [])
        tasks.save("mission", [a_mission_row("0000000a", "terminee")])
        self.assertEqual(task_tree.refresh(), 1, "a mission that ended frees the node")
        self.assertEqual(self.state(waiting), "pending")
        tasks.save("mission", [a_mission_row("0000000a", "pause")])
        again = self.node("Second", depends=["mission-0000000a"])
        self.assertEqual(again["state"], "waiting_dependency", "a paused mission is not completed")
        with self.assertRaises(TreeError) as unknown:
            self.node("Third", depends=["mission-ffffffff"])
        self.assertEqual(unknown.exception.code, "not_found")

    def test_loops_ancestors_and_unknown_links_are_refused(self):
        root = self.node("Root")
        child = self.node("Child", parent=task_tree.row_id(root))
        other = self.node("Other")
        rid, cid, oid = (task_tree.row_id(n) for n in (root, child, other))
        task_tree.update(oid, depends=[cid])
        for ident, fields, code in (
            (cid, {"depends": [cid]}, "conflict"),  # itself
            (cid, {"depends": [rid]}, "conflict"),  # its parent
            (rid, {"depends": [cid]}, "conflict"),  # what it contains
            (cid, {"depends": [oid]}, "conflict"),  # a loop: other waits for child
            (rid, {"parent": cid}, "conflict"),  # under itself
            (cid, {"parent": "task-ffffffff"}, "not_found"),
            (cid, {"depends": ["task-ffffffff"]}, "not_found"),
            (cid, {"depends": [1]}, "invalid"),
            (cid, {"unknown": 1}, "invalid"),
        ):
            with self.assertRaises(TreeError, msg=fields) as refused:
                task_tree.update(ident, **fields)
            self.assertEqual(refused.exception.code, code, fields)
        with self.assertRaises(TreeError):
            self.node("New", parent=rid, depends=[rid])
        self.assertEqual(task_tree.find(oid)["depends"], [cid], "nothing changed by the refusals")

    def test_the_depth_and_the_breadth_are_bounded(self):
        parent = ""
        for level in range(task_tree.MAX_DEPTH):
            parent = task_tree.row_id(self.node("Level %d" % level, parent=parent))
        with self.assertRaises(TreeError) as deep:
            self.node("Too deep", parent=parent)
        self.assertEqual(deep.exception.code, "invalid")
        root = self.node("Wide")
        with mock.patch.object(task_tree, "MAX_CHILDREN", 2):
            self.node("a", parent=task_tree.row_id(root))
            self.node("b", parent=task_tree.row_id(root))
            with self.assertRaises(TreeError):
                self.node("c", parent=task_tree.row_id(root))

    def test_a_parent_is_completed_only_when_its_children_are_and_cancelling_it_cancels_the_rest(self):
        root = self.node("Root")
        rid = task_tree.row_id(root)
        done = self.node("Done", parent=rid)
        left = self.node("Left", parent=rid)
        nested = self.node("Nested", parent=task_tree.row_id(left))
        task_tree.start(task_tree.row_id(done))
        task_tree.complete(task_tree.row_id(done))
        task_tree.start(rid)
        with self.assertRaises(TreeError) as refused:
            task_tree.complete(rid)
        self.assertEqual(refused.exception.code, "children_unfinished")
        self.assertEqual(task_tree.tree(rid)[0]["progress"], {"done": 1, "total": 2})
        task_tree.cancel(rid, "dropped")
        self.assertEqual(self.state(root), "cancelled")
        self.assertEqual((self.state(left), self.state(nested), self.state(done)), ("cancelled",) * 2 + ("completed",))
        with self.assertRaises(TreeError) as final:
            task_tree.cancel(task_tree.row_id(nested))  # cancelled is final
        self.assertEqual(final.exception.code, "transition_refused")

    def test_a_held_parent_holds_its_children_back(self):
        root = self.node("Root")
        child = self.node("Child", parent=task_tree.row_id(root))
        task_tree.start(task_tree.row_id(root))
        task_tree.pause(task_tree.row_id(root), "later")
        self.assertEqual([n["title"] for n in task_tree.runnable()], [], "nothing below a paused node runs")
        with self.assertRaises(TreeError) as refused:
            task_tree.start(task_tree.row_id(child))
        self.assertEqual(refused.exception.code, "dependency_not_met")
        task_tree.resume(task_tree.row_id(root))
        self.assertEqual([n["title"] for n in task_tree.runnable()], ["Root", "Child"])

    def test_the_transition_table_is_enforced_with_every_state(self):
        node = self.node("N")
        ident = task_tree.row_id(node)
        task_tree.transition(ident, "planning")
        task_tree.transition(ident, "waiting_approval", "ask")
        self.assertEqual(self.state(node), "waiting_approval")
        task_tree.transition(ident, "paused")
        task_tree.transition(ident, "pending")
        task_tree.cancel(ident)
        for state in ("pending", "running", "completed"):
            with self.assertRaises(TreeError) as refused:
                task_tree.transition(ident, state)
            self.assertEqual(refused.exception.code, "transition_refused", state)
        with self.assertRaises(TreeError):
            task_tree.update(ident, title="renamed")
        with self.assertRaises(TreeError) as unknown:
            task_tree.transition(ident, "finished")
        self.assertEqual(unknown.exception.code, "invalid")
        events = [e for e in tasks.events(ident) if e["type"].startswith("state")]
        self.assertTrue(all(e["type"] == "state" for e in events), "no change outside the table: %r" % events)

    def test_attempts_retry_until_the_budget_then_fail_and_never_complete(self):
        node = self.node("Flaky", budget={"attempts": 2})
        ident = task_tree.row_id(node)
        self.assertEqual(task_tree.start(ident)["attempts"], 1)
        retry = task_tree.fail(ident, "first error")
        self.assertEqual((retry["state"], retry["reason"]), ("retrying", "first error"))
        self.assertEqual(task_tree.start(ident)["attempts"], 2)
        last = task_tree.fail(ident, "second error")
        self.assertEqual(last["state"], "failed")
        with self.assertRaises(TreeError) as spent:
            task_tree.start(ident)
        self.assertEqual(spent.exception.code, "transition_refused")
        self.assertEqual(task_tree.find(ident)["state"], "failed", "a spent budget never completes a task")
        attempts = [e["detail"] for e in tasks.events(ident) if e["type"] == "attempt"]
        self.assertEqual(
            [(a["event"], a["attempt"], a.get("error", "")) for a in attempts],
            [
                ("started", 1, ""),
                ("failed", 1, "first error"),
                ("started", 2, ""),
                ("failed", 2, "second error"),
            ],
        )

    def test_a_task_past_its_hours_fails_with_a_budget_event(self):
        node = self.node("Slow", budget={"attempts": 5, "hours": 1})
        ident = task_tree.row_id(node)
        task_tree.start(ident)
        task_tree.fail(ident, "slow")
        records = tasks.records("task")
        records[0]["first_start"] -= 3 * 3600  # started three hours ago
        tasks.save("task", records)
        with self.assertRaises(TreeError):
            task_tree.start(ident)
        self.assertEqual(task_tree.find(ident)["state"], "failed")
        spent = [e["detail"] for e in tasks.events(ident) if e["type"] == "budget"]
        self.assertEqual([(s["budget"], s["effect"]) for s in spent], [("hours", "fail")])

    def test_the_result_and_the_history_say_what_happened(self):
        node = self.node("Report", goal="Write it")
        ident = task_tree.row_id(node)
        task_tree.update(ident, title="Report v2", criteria="It is read")
        task_tree.start(ident)
        done = task_tree.complete(ident, "written, 3 pages")
        self.assertEqual((done["state"], done["result"]), ("completed", "written, 3 pages"))
        self.assertEqual(tasks.find(ident)["result"], "written, 3 pages")
        kinds = [(e["type"], e["to_state"]) for e in task_tree.history(ident)]
        self.assertEqual(
            kinds,
            [("created", "pending"), ("edited", ""), ("state", "running"), ("attempt", ""), ("state", "completed")],
        )
        self.assertEqual(
            [e["detail"].get("fields") for e in task_tree.history(ident) if e["type"] == "edited"],
            [["criteria", "title"]],
        )

    def test_the_tree_survives_a_restart_and_a_running_node_is_paused_not_run_again(self):
        root = self.node("Root", goal="G")
        rid = task_tree.row_id(root)
        a = self.node("A", parent=rid)
        b = self.node("B", parent=rid, depends=[task_tree.row_id(a)])
        task_tree.start(task_tree.row_id(a))
        before = [dict(n) for n in task_tree.listing()]
        store.close()  # a restart: the connection is opened again on the same file
        after = task_tree.listing()
        self.assertEqual([n["id"] for n in after], [n["id"] for n in before])
        self.assertEqual(
            [(n["parent"], n["depends"], n["state"], n["attempts"]) for n in after],
            [(n["parent"], n["depends"], n["state"], n["attempts"]) for n in before],
        )
        self.assertEqual(task_tree.recover(), 1)
        paused = task_tree.find(task_tree.row_id(a))
        self.assertEqual((paused["state"], paused["attempts"]), ("paused", 1))
        self.assertIn("reprends-la", paused["reason"])
        self.assertEqual(self.state(b), "waiting_dependency", "what waits for it still waits")
        self.assertEqual(
            [e["detail"] for e in tasks.events(task_tree.row_id(a)) if e["type"] == "recovered"], [{"resumed": False}]
        )
        self.assertEqual(task_tree.recover(), 0, "once")
        task_tree.resume(task_tree.row_id(a))
        self.assertEqual(task_tree.start(task_tree.row_id(a))["attempts"], 2, "the attempts made are kept")

    def test_removing_a_node_removes_what_is_below_and_is_refused_while_something_waits_for_it(self):
        root = self.node("Root")
        child = self.node("Child", parent=task_tree.row_id(root))
        waiting = self.node("Waits", depends=[task_tree.row_id(child)])
        with self.assertRaises(TreeError) as refused:
            task_tree.remove(task_tree.row_id(root))
        self.assertEqual(refused.exception.code, "conflict")
        task_tree.remove(task_tree.row_id(waiting))
        gone = task_tree.remove(task_tree.row_id(root))
        self.assertEqual(gone, sorted([task_tree.row_id(root), task_tree.row_id(child)]))
        self.assertEqual(task_tree.listing(), [])
        with self.assertRaises(TreeError) as unknown:
            task_tree.history(task_tree.row_id(root))
        self.assertEqual(unknown.exception.code, "not_found")

    def test_the_fields_are_checked(self):
        for kwargs in (
            {"title": ""},
            {"title": "x" * 121},
            {"title": "t", "goal": 5},
            {"title": "t", "budget": {"attempts": 0}},
            {"title": "t", "budget": {"attempts": True}},
            {"title": "t", "budget": {"hours": 100}},
            {"title": "t", "budget": {"minutes": 5}},
            {"title": "t", "depends": "task-1"},
        ):
            with self.assertRaises(TreeError, msg=kwargs) as refused:
                task_tree.create(**kwargs)
            self.assertIn(refused.exception.code, ("invalid",), kwargs)
        self.assertEqual(task_tree.listing(), [])

    def test_before_the_data_migration_nothing_is_written(self):
        with mock.patch.object(tasks, "available", return_value=False):
            for call in (
                lambda: task_tree.create("x"),
                lambda: task_tree.read(),
                lambda: task_tree.update("task-1", title="y"),
                lambda: task_tree.start("task-1"),
            ):
                with self.assertRaises(TreeError) as refused:
                    call()
                self.assertEqual(refused.exception.code, "tasks_not_migrated")
            self.assertEqual(task_tree.recover(), 0)
        self.assertEqual(task_tree.listing(), [])

    # --- ADR 0028 gap G-6: a team is a node of the tree, its workers are nodes below it
    def test_a_team_is_a_node_of_the_tree_and_its_workers_wait_for_each_other(self):
        self.assertIn("team", tasks.KINDS)
        self.assertIn("team", task_tree.NODE_KINDS)
        team = task_tree.create("Team run", goal="Add three modules", extra={"kind": "team", "phase": "planning"})
        team_id = task_tree.row_id(team)
        self.assertTrue(team_id.startswith("team-"))
        first = self.node("Worker 1", parent=team_id)
        second = self.node("Worker 2", parent=team_id, depends=[task_tree.row_id(first)])
        row = tasks.find(team_id)
        self.assertEqual(
            (row["kind"], row["state"], row["title"], row["goal"]), ("team", "pending", "Team run", "Add three modules")
        )
        self.assertEqual(tasks.find(task_tree.row_id(second))["parent"], team_id)
        self.assertEqual(self.state(second), "waiting_dependency", "dependency gating holds for the workers of a team")
        self.assertEqual(task_tree.find(team_id)["phase"], "planning", "the team's own record keeps its fields")
        task_tree.start(team_id)
        task_tree.start(task_tree.row_id(first))
        task_tree.complete(task_tree.row_id(first))
        self.assertEqual(self.state(second), "pending")
        task_tree.start(task_tree.row_id(second))
        with self.assertRaises(TreeError) as refused:
            task_tree.complete(team_id)
        self.assertEqual(refused.exception.code, "children_unfinished", "a team is done only when its workers are")
        task_tree.complete(task_tree.row_id(second))
        task_tree.complete(team_id, "merged")
        self.assertEqual(task_tree.find(team_id)["state"], "completed")

    def test_cancelling_a_team_cancels_its_workers_and_a_failed_worker_blocks_the_ones_after_it(self):
        team = task_tree.create("Team run", extra={"kind": "team"})
        team_id = task_tree.row_id(team)
        first = self.node("Worker 1", parent=team_id)
        second = self.node("Worker 2", parent=team_id, depends=[task_tree.row_id(first)])
        task_tree.start(task_tree.row_id(first))
        task_tree.transition(task_tree.row_id(first), "failed", "crashed")
        self.assertEqual(self.state(second), "blocked")
        task_tree.cancel(team_id, "stopped")
        self.assertEqual((self.state(first), self.state(second)), ("failed", "cancelled"))
        self.assertEqual(task_tree.find(team_id)["state"], "cancelled")

    def test_a_mission_below_a_team_shows_its_parent_in_the_table(self):
        team = task_tree.create("Team run", extra={"kind": "team"})
        record = dict(a_mission_row("0000000c", "en_cours"), parent=task_tree.row_id(team))
        tasks.save("mission", [record])
        self.assertEqual(tasks.find("mission-0000000c")["parent"], task_tree.row_id(team))

    def test_the_start_of_the_server_recovers_the_tree(self):
        from pathlib import Path

        source = (Path(task_tree.__file__).parent / "serving.py").read_bytes().decode("utf-8")
        self.assertIn("task_tree.recover()", source, "a running task is paused at start-up, never left running")

    def test_every_budget_the_tree_declares_is_a_known_kind(self):
        self.assertTrue(all(b.kind in tasks.KINDS for b in budgets.BUDGETS))


if __name__ == "__main__":
    unittest.main()
