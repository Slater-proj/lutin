"""The durable task board (V2 RUNTIME-020, ADR 0025): the cards are the task tree's, with columns and claims.

What is fixed here:
- every card is in exactly one column, derived from its state (triage, ready, running, blocked, review, completed, failed); a
  card an agent adds waits in triage until the person accepts it; a cancelled card leaves the board;
- a claim is atomic: of two workers asking for the same card at the same time, one gets it and the other is refused; a worker
  never gets a card that is not ready (triage, waiting for a dependency) and a held card is never handed out twice;
- a heartbeat keeps a claim alive; a claim that ran out is taken back (a failed attempt: the card is tried again, and it fails
  with its budget, never completes), and the old token is then worth nothing: no heartbeat, no result, no failure;
- a worker killed in the middle of a card (its own process, no heartbeat, no result): the claim is in the stored record, a
  restart does not pause the card, and once the claim ran out another worker takes the card, exactly once;
- a result waits for an independent review: not the worker who did it; approved it completes, refused it is ready again;
- the history says who claimed, what was reclaimed and who reviewed."""

import subprocess
import sys
import threading
import unittest
from pathlib import Path

import test_engine as T  # noqa: F401  # the fake engine and its temporary data folder (imported as a module: its tests do not run here)

from lutin import task_board, task_tree, tasks  # noqa: E402

Board = task_board.BoardError
CRASH = Path(__file__).resolve().parent / "fixtures" / "crash_claim.py"
T0 = 1_000_000.0


def card(title="Card", **more):
    return task_board.add(title, **more)


def ident(node):
    return node["id"]  # a card as the board shows it: the id is the row's


def state(node):
    return task_tree.find(ident(node))["state"]


class BoardCase(unittest.TestCase):
    def setUp(self):
        for kind in (*task_tree.NODE_KINDS, "mission"):
            tasks.save(kind, [])
        self.addCleanup(lambda: [tasks.save(kind, []) for kind in (*task_tree.NODE_KINDS, "mission")])

    def columns(self, now=T0):
        return {name: [c["title"] for c in cards] for name, cards in task_board.columns(now).items()}

    def events(self, node, kind):
        return [e["detail"] for e in tasks.events(ident(node)) if e["type"] == kind]


class Columns(BoardCase):
    def test_every_card_is_in_one_column_by_its_state(self):
        ready = card("ready")
        triage = card("triage", triage=True)
        waiting = card("waiting", depends=[ident(ready)])
        running = card("running")
        review = card("review")
        done = card("done")
        failed = card("failed", budget={"attempts": 1})
        gone = card("gone")
        task_tree.start(ident(running))
        task_tree.start(ident(review))
        task_tree.transition(ident(review), "waiting_approval", counted=False)
        task_tree.complete(ident(done))
        task_tree.start(ident(failed))
        task_tree.fail(ident(failed), "no")
        task_tree.cancel(ident(gone))
        shown = self.columns()
        self.assertEqual(
            shown,
            {
                "triage": ["triage"],
                "ready": ["ready"],
                "running": ["running"],
                "blocked": ["waiting"],
                "review": ["review"],
                "completed": ["done"],
                "failed": ["failed"],
            },
        )
        self.assertEqual(sorted(task_board.COLUMNS), sorted(shown))
        self.assertEqual(state(waiting), "waiting_dependency")
        self.assertEqual(state(triage), "pending")

    def test_a_card_an_agent_adds_waits_in_triage_until_the_person_accepts_it(self):
        card("mine")
        theirs = card("theirs", owner="agent")
        self.assertEqual(self.columns()["triage"], ["theirs"])
        self.assertEqual(self.columns()["ready"], ["mine"])
        with self.assertRaises(Board) as refused:
            task_board.claim("w2", ident(theirs), now=T0)
        self.assertEqual(refused.exception.code, "not_ready")
        task_board.accept(ident(theirs))
        self.assertEqual(self.columns()["ready"], ["mine", "theirs"])
        with self.assertRaises(Board) as again:
            task_board.accept(ident(theirs))
        self.assertEqual(again.exception.code, "not_ready")

    def test_the_board_does_not_show_what_is_not_a_task(self):
        task_tree.create("A goal", extra={"kind": "goal"})
        card("a card")
        self.assertEqual([c for cards in self.columns().values() for c in cards], ["a card"])


class TeamWorkers(BoardCase):
    """A team's worker nodes are the team's (ADR 0028): an outside worker never takes, submits or reviews one."""

    def make(self):
        team = task_tree.create("A team", extra={"kind": "team"})
        team_row = task_tree.row_id(team)
        worker = task_tree.create("worker", parent=team_row, extra={"worker": "a"}, owner="agent")
        below = task_tree.create("below", parent=task_tree.row_id(worker))
        return task_tree.row_id(worker), task_tree.row_id(below)

    def test_they_are_not_cards_and_cannot_be_claimed(self):
        worker, below = self.make()
        mine = card("mine")
        self.assertEqual([c for cards in self.columns().values() for c in cards], ["mine"])
        for row in (worker, below):
            with self.assertRaises(Board) as refused:
                task_board.claim("w1", row, now=T0)
            self.assertEqual(refused.exception.code, "not_found", row)
        taken = task_board.claim("w1", now=T0)
        self.assertEqual(taken["id"], ident(mine), "only the board's own card is handed out")
        self.assertIsNone(task_board.claim("w2", now=T0))
        self.assertEqual(state(mine), "running")
        self.assertEqual(task_tree.find(worker)["state"], "pending")

    def test_a_claim_on_one_is_worth_nothing_and_it_is_not_reviewed_or_accepted(self):
        worker, _ = self.make()
        task_tree.start(worker)
        task_tree.patch(worker, claim={"owner": "w1", "token": "tok", "expires": T0 + 100, "since": T0})
        for call in (
            lambda: task_board.heartbeat(worker, "tok", now=T0 + 1),
            lambda: task_board.submit(worker, "tok", "x", now=T0 + 1),
            lambda: task_board.fail(worker, "tok", "x", now=T0 + 1),
        ):
            with self.assertRaises(Board) as refused:
                call()
            self.assertEqual(refused.exception.code, "lost_claim")
        task_tree.transition(worker, "waiting_approval", "x", counted=False)
        for call in (lambda: task_board.review(worker, "other", True), lambda: task_board.accept(worker)):
            with self.assertRaises(Board) as refused:
                call()
            self.assertEqual(refused.exception.code, "not_found")
        self.assertEqual(task_tree.find(worker)["state"], "waiting_approval", "nothing moved")
        self.assertEqual(task_board.reclaim_expired(T0 + 1000), [], "an expired claim on it is not taken back either")
        self.assertEqual(task_tree.find(worker)["state"], "waiting_approval")


class Claims(BoardCase):
    def test_a_worker_takes_the_first_ready_card_and_nothing_when_none_is_ready(self):
        self.assertIsNone(task_board.claim("w1", now=T0), "an empty board")
        first, second = card("first"), card("second")
        taken = task_board.claim("w1", now=T0)
        self.assertEqual(
            (taken["id"], taken["owner"], taken["expires"]), (ident(first), "w1", T0 + task_board.CLAIM_TTL_S)
        )
        self.assertEqual(state(first), "running")
        self.assertEqual(task_board.claim("w2", now=T0)["id"], ident(second), "the next one, never the held one")
        self.assertIsNone(task_board.claim("w3", now=T0))
        self.assertEqual(self.events(first, "claimed")[0]["owner"], "w1")

    def test_a_held_card_is_refused_to_another_worker(self):
        one = card("one")
        task_board.claim("w1", ident(one), now=T0)
        with self.assertRaises(Board) as refused:
            task_board.claim("w2", ident(one), now=T0 + 1)
        self.assertEqual(refused.exception.code, "claimed")

    def test_a_card_that_waits_for_a_dependency_is_not_handed_out(self):
        base = card("base")
        after = card("after", depends=[ident(base)])
        with self.assertRaises(Board) as refused:
            task_board.claim("w1", ident(after), now=T0)
        self.assertEqual(refused.exception.code, "not_ready")
        first = task_board.claim("w1", now=T0)
        self.assertEqual(first["id"], ident(base))
        self.assertIsNone(task_board.claim("w2", now=T0), "the second still waits")
        task_board.submit(ident(base), first["token"], "done", review=False, now=T0 + 1)
        self.assertEqual(task_board.claim("w2", now=T0 + 2)["id"], ident(after))

    def test_two_workers_asking_at_the_same_time_never_get_the_same_card(self):
        cards = [card("c%d" % i) for i in range(6)]
        got, errors = [], []
        start = threading.Barrier(8)

        def work(name):
            start.wait()
            for _ in range(4):
                try:
                    taken = task_board.claim(name, now=T0)
                except Exception as error:  # noqa: BLE001 - a failure of a thread is the test's failure
                    errors.append(error)
                    return
                if taken:
                    got.append((name, taken["id"]))

        threads = [threading.Thread(target=work, args=("w%d" % i,)) for i in range(8)]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(sorted(i for _, i in got), sorted(ident(c) for c in cards), "each card once, none lost")
        self.assertEqual(len({i for _, i in got}), len(got))

    def test_two_workers_asking_for_the_same_card_at_the_same_time_one_wins(self):
        one = card("one")
        results = []
        start = threading.Barrier(2)

        def work(name):
            start.wait()
            try:
                results.append((name, task_board.claim(name, ident(one), now=T0)["owner"]))
            except Board as error:
                results.append((name, error.code))

        threads = [threading.Thread(target=work, args=("w%d" % i,)) for i in (1, 2)]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        self.assertEqual(sorted(code for _, code in results if code == "claimed"), ["claimed"])
        self.assertEqual(len([r for r in results if r[1] != "claimed"]), 1)
        self.assertEqual(self.events(one, "attempt")[0]["attempt"], 1, "one attempt, not two")
        self.assertEqual(task_tree.find(ident(one))["attempts"], 1)


class Leases(BoardCase):
    def test_a_heartbeat_keeps_the_claim_and_a_silent_worker_loses_it(self):
        one = card("one", budget={"attempts": 2})
        taken = task_board.claim("w1", ttl=60, now=T0)
        self.assertEqual(task_board.heartbeat(ident(one), taken["token"], ttl=60, now=T0 + 50), T0 + 110)
        self.assertEqual(task_board.reclaim_expired(T0 + 100), [], "alive: it beat at 50")
        self.assertEqual(task_board.reclaim_expired(T0 + 110), [ident(one)], "silent for 60 s")
        self.assertEqual(state(one), "retrying")
        self.assertEqual(self.columns(T0 + 110)["ready"], ["one"])
        self.assertEqual(self.events(one, "claim_reclaimed")[0]["owner"], "w1")
        self.assertIn("w1", task_tree.find(ident(one))["reason"])

    def test_a_worker_that_lost_its_claim_can_do_nothing_with_it(self):
        one = card("one", budget={"attempts": 3})
        old = task_board.claim("w1", ttl=60, now=T0)
        new = task_board.claim("w2", now=T0 + 61)
        self.assertEqual((new["id"], new["owner"]), (ident(one), "w2"), "reclaimed, then taken by another")
        self.assertEqual(task_tree.find(ident(one))["attempts"], 2)
        for call in (
            lambda: task_board.heartbeat(ident(one), old["token"], now=T0 + 62),
            lambda: task_board.submit(ident(one), old["token"], "late", now=T0 + 62),
            lambda: task_board.fail(ident(one), old["token"], "late", now=T0 + 62),
        ):
            with self.assertRaises(Board) as refused:
                call()
            self.assertEqual(refused.exception.code, "lost_claim")
        self.assertEqual(state(one), "running", "the new worker's card is untouched")
        self.assertEqual(task_tree.find(ident(one))["claim"]["owner"], "w2")
        task_board.heartbeat(ident(one), new["token"], now=T0 + 62)

    def test_a_claim_that_ran_out_is_not_an_alive_claim_even_before_it_is_taken_back(self):
        one = card("one")
        taken = task_board.claim("w1", ttl=30, now=T0)
        with self.assertRaises(Board) as refused:
            task_board.heartbeat(ident(one), taken["token"], now=T0 + 30)
        self.assertEqual(refused.exception.code, "lost_claim")
        shown = task_board.columns(T0 + 31)["running"][0]["claim"]
        self.assertEqual((shown["owner"], shown["expired"]), ("w1", True))

    def test_the_budget_ends_the_retries_and_the_card_fails_never_completes(self):
        one = card("one", budget={"attempts": 2})
        for round_ in range(2):
            task_board.claim("w1", ttl=10, now=T0 + 100 * round_)
        task_board.reclaim_expired(T0 + 1000)
        self.assertEqual(state(one), "failed")
        self.assertEqual(self.columns(T0 + 1000)["failed"], ["one"])
        self.assertIsNone(task_board.claim("w2", now=T0 + 1001), "a failed card is not handed out")
        self.assertNotEqual(state(one), "completed")

    def test_a_worker_that_fails_its_attempt_gives_the_card_back(self):
        one = card("one", budget={"attempts": 2})
        taken = task_board.claim("w1", now=T0)
        task_board.fail(ident(one), taken["token"], "the check failed", now=T0 + 1)
        self.assertEqual(state(one), "retrying")
        self.assertIsNone(task_tree.find(ident(one)).get("claim"))
        self.assertEqual(task_board.claim("w2", now=T0 + 2)["id"], ident(one))


class KilledWorker(BoardCase):
    def run_worker(self, name, ttl, card_id="-"):
        done = subprocess.run(
            [sys.executable, "-B", str(CRASH), name, str(ttl), card_id], capture_output=True, text=True, timeout=120
        )
        self.assertEqual(done.returncode, 9, done.stdout + done.stderr)
        return done.stdout.split()

    def test_a_worker_killed_on_a_card_loses_it_when_its_claim_runs_out_and_it_runs_once_more(self):
        one = card("one", budget={"attempts": 3})
        word, row, token = self.run_worker("doomed", 60)
        self.assertEqual((word, row), ("claimed", ident(one)))
        stored = task_tree.find(ident(one))
        self.assertEqual(
            (stored["state"], stored["claim"]["owner"], stored["claim"]["token"]), ("running", "doomed", token)
        )
        self.assertEqual(task_tree.recover(), 0, "a restart does not pause a card that a worker holds")
        self.assertEqual(state(one), "running")
        expires = stored["claim"]["expires"]
        with self.assertRaises(Board) as refused:
            task_board.claim("healthy", ident(one), now=expires - 1)
        self.assertEqual(refused.exception.code, "claimed", "not before the claim ran out")
        self.assertIsNone(task_board.claim("healthy", now=expires - 1), "nor by asking for any card")
        taken = task_board.claim("healthy", now=expires + 1)
        self.assertEqual((taken["id"], taken["owner"]), (ident(one), "healthy"))
        self.assertEqual(task_tree.find(ident(one))["attempts"], 2, "the dead attempt counted")
        self.assertEqual(len(self.events(one, "claim_reclaimed")), 1)
        self.assertEqual(len(self.events(one, "claimed")), 2)
        with self.assertRaises(Board):
            task_board.submit(ident(one), token, "from the dead", now=expires + 2)
        done = task_board.submit(ident(one), taken["token"], "ok", now=expires + 2)
        self.assertEqual(done["state"], "waiting_approval")

    def test_an_unclaimed_running_card_is_still_paused_by_a_restart(self):
        one = card("one")
        task_tree.start(ident(one))  # running without a claim: nobody holds it
        self.assertEqual(task_tree.recover(), 1)
        self.assertEqual(state(one), "paused")


class Review(BoardCase):
    def submitted(self, **more):
        one = card("one", **more)
        taken = task_board.claim("w1", now=T0)
        task_board.submit(ident(one), taken["token"], "the result", now=T0 + 1)
        return one

    def test_a_result_waits_in_review_and_the_worker_cannot_review_itself(self):
        one = self.submitted()
        self.assertEqual(self.columns(T0 + 2)["review"], ["one"])
        self.assertEqual(task_board.columns(T0 + 2)["review"][0]["submitted_by"], "w1")
        self.assertIsNone(task_tree.find(ident(one)).get("claim"), "the claim ends with the result")
        with self.assertRaises(Board) as refused:
            task_board.review(ident(one), "w1", True)
        self.assertEqual(refused.exception.code, "not_independent")
        with self.assertRaises(Board):
            task_board.review(ident(one), "", True)
        self.assertEqual(state(one), "waiting_approval", "nothing moved")

    def test_an_approved_result_completes_the_card(self):
        one = self.submitted()
        done = task_board.review(ident(one), "reviewer", True, "good")
        self.assertEqual((done["state"], done["result"]), ("completed", "the result"))
        self.assertEqual(self.events(one, "review")[0], {"reviewer": "reviewer", "approved": True, "note": "good"})

    def test_a_refused_result_is_ready_again_and_the_next_attempt_is_counted(self):
        one = self.submitted(budget={"attempts": 3})
        task_board.review(ident(one), "reviewer", False, "the test is missing")
        self.assertEqual((state(one), self.columns(T0 + 2)["ready"]), ("pending", ["one"]))
        self.assertEqual(task_tree.find(ident(one))["reason"], "the test is missing")
        again = task_board.claim("w2", now=T0 + 3)
        self.assertEqual(again["id"], ident(one))
        self.assertEqual(task_tree.find(ident(one))["attempts"], 2)

    def test_a_card_not_in_review_cannot_be_reviewed(self):
        one = card("one")
        with self.assertRaises(Board) as refused:
            task_board.review(ident(one), "reviewer", True)
        self.assertEqual(refused.exception.code, "not_ready")

    def test_a_result_can_skip_the_review_when_asked(self):
        one = card("one")
        taken = task_board.claim("w1", now=T0)
        done = task_board.submit(ident(one), taken["token"], "ok", review=False, now=T0 + 1)
        self.assertEqual(done["state"], "completed")


if __name__ == "__main__":
    unittest.main()
