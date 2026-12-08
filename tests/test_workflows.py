"""Workflows as dependencies of the task tree (V2 RUNTIME-019, ADR 0025): no engine of its own.

What is fixed here:
- the patterns, all written as tree nodes: sequential (a step waits for the one before), parallel (independent steps run
  together), fan-out and fan-in (one copy per item, the step itself joins them), a condition (a step whose condition is false
  is skipped and what waits for it goes on), a checkpoint (nobody works on it, the person passes or refuses it);
- the workflow is the tree's: dependencies gate, a failed step blocks what follows, the root completes when every step does;
- a refused description writes nothing, and a node the tree refuses takes back what was written;
- workers reach the steps through the task board; a checkpoint is never handed to a worker, nor passed as a review."""

import unittest

import test_engine as T  # noqa: F401  # the fake engine and its temporary data folder (imported as a module: its tests do not run here)

from lutin import task_board, task_tree, tasks, workflows  # noqa: E402

Refused = workflows.WorkflowError
T0 = 1_000_000.0


def step(ident, **more):
    return dict({"id": ident, "title": ident.upper()}, **more)


def spec(*steps, mode="sequential"):
    return {"title": "Flow", "mode": mode, "steps": list(steps)}


class FlowCase(unittest.TestCase):
    def setUp(self):
        for kind in (*task_tree.NODE_KINDS, "mission"):
            tasks.save(kind, [])
        self.addCleanup(lambda: [tasks.save(kind, []) for kind in (*task_tree.NODE_KINDS, "mission")])

    def titles(self, nodes):
        return sorted(n["title"] for n in nodes)

    def runnable(self):
        workflows.advance()
        return self.titles(n for n in task_tree.runnable() if not n.get("workflow_root"))

    def row(self, flow, name):
        return next(s["id"] for s in flow["steps"] if s["step"] == name and not s["copy"])  # the join, for a fan-out

    def finish(self, flow, name, result="done"):
        row = self.row(flow, name)
        task_tree.start(row)
        task_tree.complete(row, result)
        workflows.advance()

    def view(self, flow):
        return workflows.view(flow["id"])

    def states(self, flow):
        return {s["title"]: s["state"] for s in self.view(flow)["steps"]}


class Patterns(FlowCase):
    def test_sequential_steps_wait_for_the_one_before_and_the_root_completes_with_the_last(self):
        flow = workflows.create(spec(step("a"), step("b"), step("c")))
        self.assertEqual(self.runnable(), ["A"])
        self.assertEqual(self.states(flow), {"A": "pending", "B": "waiting_dependency", "C": "waiting_dependency"})
        self.finish(flow, "a")
        self.assertEqual(self.runnable(), ["B"])
        self.finish(flow, "b")
        self.assertEqual((self.runnable(), self.view(flow)["state"]), (["C"], "pending"))
        self.finish(flow, "c")
        done = self.view(flow)
        self.assertEqual((done["state"], done["progress"]), ("completed", {"done": 3, "skipped": 0, "total": 3}))
        self.assertEqual(task_tree.find(flow["id"])["state"], "completed")

    def test_parallel_steps_are_independent_but_for_what_they_name(self):
        flow = workflows.create(spec(step("a"), step("b"), step("c", after=["a", "b"]), mode="parallel"))
        self.assertEqual(self.runnable(), ["A", "B"], "together")
        self.finish(flow, "a")
        self.assertEqual(self.runnable(), ["B"], "C still waits for B")
        self.finish(flow, "b")
        self.assertEqual(self.runnable(), ["C"])

    def test_a_fan_out_runs_one_copy_per_item_together_and_the_step_joins_them(self):
        flow = workflows.create(
            spec(
                step("prepare"),
                step("review", goal="Review {item}.", after=["prepare"], fan_out={"items": ["a.py", "b.py", "c.py"]}),
                step("report", after=["review"]),
            )
        )
        self.finish(flow, "prepare")
        self.assertEqual(self.runnable(), ["REVIEW [1]", "REVIEW [2]", "REVIEW [3]"], "the copies run together")
        copies = [s for s in self.view(flow)["steps"] if s["copy"]]
        self.assertEqual(
            [task_tree.find(c["id"])["goal"] for c in copies], ["Review a.py.", "Review b.py.", "Review c.py."]
        )
        join = self.row(flow, "review")
        self.assertEqual(sorted(task_tree.find(join)["depends"]), sorted(c["id"] for c in copies), "fan-in")
        for c in copies[:2]:
            task_tree.start(c["id"])
            task_tree.complete(c["id"], "ok")
        self.assertEqual(self.runnable(), ["REVIEW [3]"], "the join and the report wait for the last copy")
        task_tree.start(copies[2]["id"])
        task_tree.complete(copies[2]["id"], "ok")
        self.assertEqual(self.runnable(), ["REVIEW (regroupement)"])
        self.finish(flow, "review")
        self.assertEqual(self.runnable(), ["REPORT"])

    def test_a_failed_copy_blocks_the_join_and_what_follows(self):
        flow = workflows.create(
            spec(
                step("review", fan_out={"items": ["x", "y"]}, budget={"attempts": 1}), step("report", after=["review"])
            )
        )
        first, second = (s["id"] for s in self.view(flow)["steps"] if s["copy"])
        task_tree.start(first)
        task_tree.fail(first, "no")
        task_tree.start(second)
        task_tree.complete(second, "ok")
        shown = self.view(flow)
        self.assertEqual(shown["state"], "blocked")
        self.assertEqual(self.states(flow)["REVIEW (regroupement)"], "blocked", "the join: a copy failed")
        self.assertEqual(self.states(flow)["REPORT"], "waiting_dependency", "behind the blocked join")
        self.assertEqual(self.runnable(), [])
        self.assertNotEqual(task_tree.find(flow["id"])["state"], "completed")

    def test_a_condition_skips_a_step_whose_condition_is_false_and_what_waits_for_it_goes_on(self):
        flow = workflows.create(
            spec(
                step("check"),
                step("fix", when={"step": "check", "contains": "FAILED"}),
                step("ship", after=["fix"]),
            )
        )
        self.finish(flow, "check", "all green")
        fix = task_tree.find(self.row(flow, "fix"))
        self.assertEqual((fix["state"], fix["result"], fix["skipped"]), ("completed", "skipped", True))
        self.assertEqual(self.runnable(), ["SHIP"], "the skip frees the next step")
        self.finish(flow, "ship")
        self.assertEqual(self.view(flow)["progress"], {"done": 3, "skipped": 1, "total": 3})
        self.assertEqual(self.view(flow)["state"], "completed")

    def test_a_condition_that_holds_runs_the_step_and_equals_compares_the_whole_result(self):
        flow = workflows.create(
            spec(
                step("check"),
                step("fix", when={"step": "check", "contains": "FAILED"}),
                step("exact", when={"step": "check", "equals": "FAILED 2"}),
                mode="parallel",
            )
        )
        self.finish(flow, "check", "FAILED 2")
        self.assertEqual(self.runnable(), ["EXACT", "FIX"])
        other = workflows.create(spec(step("check"), step("exact", when={"step": "check", "equals": "FAILED"})))
        self.finish(other, "check", "FAILED 2")
        self.assertTrue(task_tree.find(self.row(other, "exact"))["skipped"], "equals is not contains")

    def test_a_skipped_condition_chains(self):
        flow = workflows.create(
            spec(
                step("a"),
                step("b", when={"step": "a", "contains": "yes"}),
                step("c", when={"step": "b", "contains": "yes"}),
                step("d"),
            )
        )
        self.finish(flow, "a", "no")
        shown = {s["step"]: (s["state"], s["skipped"]) for s in self.view(flow)["steps"]}
        self.assertEqual(shown["b"], ("completed", True))
        self.assertEqual(shown["c"], ("completed", True), "b's result is `skipped`: no `yes`")
        self.assertEqual(self.runnable(), ["D"])


class Checkpoints(FlowCase):
    def flow(self):
        flow = workflows.create(spec(step("build"), step("gate", checkpoint=True), step("deploy")))
        self.finish(flow, "build")
        return flow

    def test_a_checkpoint_waits_for_the_person_and_is_never_a_workers_card(self):
        flow = self.flow()
        gate = self.row(flow, "gate")
        self.assertEqual(task_tree.find(gate)["state"], "waiting_approval")
        self.assertEqual(self.view(flow)["state"], "waiting_checkpoint")
        self.assertEqual(self.runnable(), [], "nothing runs while the person has not decided")
        self.assertIsNone(task_board.claim("w1", now=T0))
        with self.assertRaises(task_board.BoardError):
            task_board.claim("w1", gate, now=T0)
        with self.assertRaises(task_board.BoardError) as refused:
            task_board.review(gate, "reviewer", True)
        self.assertEqual(refused.exception.code, "not_ready", "a review is not the person's decision")
        self.assertEqual(task_tree.find(gate)["state"], "waiting_approval")

    def test_the_person_passes_the_checkpoint_and_what_waits_goes_on(self):
        flow = self.flow()
        shown = workflows.approve(self.row(flow, "gate"), flow["id"])
        self.assertEqual(self.states(flow)["GATE"], "completed")
        self.assertEqual(shown["state"], "pending")
        self.assertEqual(self.runnable(), ["DEPLOY"])

    def test_the_person_refuses_the_checkpoint_and_what_waits_is_blocked_with_the_reason(self):
        flow = self.flow()
        shown = workflows.refuse(self.row(flow, "gate"), "not today", flow["id"])
        self.assertEqual(shown["state"], "blocked")
        deploy = next(s for s in shown["steps"] if s["step"] == "deploy")
        self.assertEqual(deploy["state"], "blocked")
        self.assertIn(self.row(flow, "gate"), deploy["reason"])
        self.assertEqual(self.runnable(), [])
        self.assertEqual(task_tree.find(self.row(flow, "gate"))["reason"], "not today")

    def test_a_checkpoint_of_another_workflow_or_not_waiting_is_refused(self):
        flow = self.flow()
        other = workflows.create(spec(step("x")))
        with self.assertRaises(Refused) as refused:
            workflows.approve(self.row(flow, "gate"), other["id"])
        self.assertEqual(refused.exception.code, "not_found")
        with self.assertRaises(Refused) as plain:
            workflows.approve(self.row(flow, "build"), flow["id"])
        self.assertEqual(plain.exception.code, "not_found", "not a checkpoint")
        workflows.approve(self.row(flow, "gate"), flow["id"])
        with self.assertRaises(Refused) as again:
            workflows.approve(self.row(flow, "gate"), flow["id"])
        self.assertEqual(again.exception.code, "not_ready")

    def test_a_restart_leaves_a_waiting_checkpoint_where_it_is(self):
        flow = self.flow()
        self.assertEqual(task_tree.recover(), 0)
        self.assertEqual(task_tree.find(self.row(flow, "gate"))["state"], "waiting_approval")


class Descriptions(FlowCase):
    def nodes(self):
        return len(task_tree.read())

    def test_a_refused_description_writes_nothing(self):
        bad = (
            ({"steps": [step("a")]}, "no title"),
            (spec(), "no step"),
            (spec(step("a"), step("a")), "the same id twice"),
            (spec(step("A")), "an id with a capital"),
            (spec(step("a", after=["b"]), step("b")), "waits for a later step"),
            (spec(step("a", after=["a"])), "waits for itself"),
            (spec(step("a"), step("b", when={"step": "c", "contains": "x"})), "a condition on an unknown step"),
            (spec(step("a"), step("b", when={"step": "a"})), "a condition without a test"),
            (spec(step("a"), step("b", when={"step": "a", "contains": "x", "equals": "y"})), "two tests"),
            (spec(step("a"), step("b", when={"step": "a", "contains": 3})), "a test that is not text"),
            (spec(step("a", checkpoint=True, when={"step": "a", "contains": "x"})), "a checkpoint with a condition"),
            (spec(step("a", fan_out={"items": []})), "an empty fan-out"),
            (spec(step("a", fan_out={"items": ["x"] * (workflows.MAX_ITEMS + 1)})), "too many items"),
            (spec(step("a", fan_out={"items": ["x"], "more": 1})), "a field the fan-out does not have"),
            (spec(step("a", color="red")), "an unknown field"),
            ({"title": "x", "mode": "random", "steps": [step("a")]}, "an unknown mode"),
            (spec(*[step("s%d" % i) for i in range(workflows.MAX_STEPS + 1)]), "too many steps"),
        )
        for description, why in bad:
            with self.subTest(why):
                before = self.nodes()
                with self.assertRaises(Refused) as refused:
                    workflows.create(description)
                self.assertEqual(refused.exception.code, "invalid_workflow")
                self.assertEqual(self.nodes(), before, "nothing written")

    def test_a_node_the_tree_refuses_takes_back_what_was_written(self):
        many = spec(*[step("s%d" % i, fan_out={"items": ["x"] * 20}) for i in range(3)], mode="parallel")
        before = self.nodes()
        with self.assertRaises(task_tree.TreeError):
            workflows.create(many)  # 60 copies under one root: more than a node may hold
        self.assertEqual(self.nodes(), before, "the root and the steps written so far are gone")

    def test_a_workflow_is_listed_and_its_root_is_not_a_card(self):
        flow = workflows.create(spec(step("a")))
        self.assertEqual([w["id"] for w in workflows.listing()], [flow["id"]])
        cards = [c["title"] for cs in task_board.columns(T0).values() for c in cs]
        self.assertEqual(cards, ["A"], "the steps are cards, the root only holds them")
        with self.assertRaises(Refused):
            workflows.view("task-00000000")


class WithWorkers(FlowCase):
    def test_workers_take_the_steps_through_the_board_and_the_workflow_completes(self):
        flow = workflows.create(
            spec(
                step("plan"),
                step("fix", when={"step": "plan", "contains": "needs fixes"}),
                step("review", fan_out={"items": ["one", "two"]}, after=["fix"]),
                step("approve", checkpoint=True),
                step("ship"),
            )
        )
        now = T0

        def work(result):
            taken = task_board.claim("w1", now=now)
            self.assertIsNotNone(taken)
            task_board.submit(taken["id"], taken["token"], result, review=False, now=now)
            return task_tree.find(taken["id"])["title"]

        self.assertEqual(work("fine as it is"), "PLAN")
        self.assertEqual(self.states(flow)["FIX"], "completed", "skipped by its condition")
        self.assertEqual(sorted(work("ok") for _ in range(2)), ["REVIEW [1]", "REVIEW [2]"])
        self.assertEqual(work("joined"), "REVIEW (regroupement)")
        self.assertIsNone(task_board.claim("w1", now=now), "the checkpoint waits for the person")
        self.assertEqual(self.view(flow)["state"], "waiting_checkpoint")
        workflows.approve(self.row(flow, "approve"), flow["id"])
        self.assertEqual(work("shipped"), "SHIP")
        done = self.view(flow)
        self.assertEqual((done["state"], done["progress"]["skipped"]), ("completed", 1))

    def test_a_step_completed_elsewhere_is_seen_when_a_worker_asks(self):
        flow = workflows.create(spec(step("a"), step("b", when={"step": "a", "contains": "go"}), step("c")))
        row = self.row(flow, "a")
        task_tree.start(row)  # the person completes it through the tree, not through the board
        task_tree.complete(row, "stop")
        taken = task_board.claim("w1", now=T0)
        self.assertEqual(task_tree.find(taken["id"])["title"], "C", "B was skipped before the worker looked")
        self.assertTrue(task_tree.find(self.row(flow, "b"))["skipped"])


if __name__ == "__main__":
    unittest.main()
