"""The clock of the work Lutin does by itself (`lutin.scheduler`, ADR 0051): one step of a client at a time, no client waits
for another, failures wait longer each time, `wake` is immediate, nothing of a turn stays on a thread that is used again."""

import threading
import time
import unittest
from unittest import mock

import context  # noqa: F401

from lutin import app_context, scheduler


def until(check, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


class Clock(unittest.TestCase):
    def setUp(self):
        self.errors, self.stops = [], []
        self.addCleanup(app_context.close_parts, 5.0)

    def join(self, name, step, period=60.0, **more):
        stop = threading.Event()
        self.stops.append(stop)
        self.addCleanup(stop.set)
        return scheduler.join(name, step, period, stop, self.errors.append, **more)

    def test_work_goes_on_at_once_and_rest_waits_the_period(self):
        left, seen = [3], []

        def step():
            seen.append(time.monotonic())
            left[0] -= 1
            return left[0] > 0

        self.join("a", step)
        self.assertTrue(until(lambda: len(seen) == 3))
        time.sleep(0.15)
        self.assertEqual(len(seen), 3, "nothing to do: the next look waits")
        self.assertLess(seen[-1] - seen[0], 1.0)

    def test_a_long_step_delays_no_other_client_and_never_runs_twice_at_once(self):
        gate, inside, most, quick = threading.Event(), [0], [0], []
        self.addCleanup(gate.set)

        def slow():
            inside[0] += 1
            most[0] = max(most[0], inside[0])
            gate.wait(5)
            inside[0] -= 1
            return False

        self.join("slow", slow, period=0.01)
        self.join("quick", lambda: quick.append(1), period=0.02)
        self.assertTrue(until(lambda: len(quick) > 5), "the other one looked on time")
        scheduler.wake("slow")
        time.sleep(0.05)
        self.assertEqual(most[0], 1)

    def test_a_step_that_fails_is_said_and_waits_longer_each_time(self):
        def broken():
            raise ValueError("no")

        client = self.join("broken", broken, period=0.02)
        other = []
        self.join("other", lambda: other.append(1), period=0.02)
        self.assertTrue(until(lambda: len(self.errors) >= 3))
        with client.changed:
            self.assertGreater(client.next - time.monotonic(), 0.02, "more than its period after three failures")
        self.assertTrue(until(lambda: len(other) > 3), "the others go on")
        client.failures = 40
        with mock.patch.object(scheduler, "LATEST_S", 0.5):
            client.look()
        self.assertLessEqual(client.next - time.monotonic(), 0.5, "never longer than the longest wait")

    def test_wake_looks_now_even_in_the_middle_of_a_step(self):
        seen, gate = [], threading.Event()
        self.addCleanup(gate.set)

        def step():
            seen.append(1)
            if len(seen) == 2:
                gate.wait(5)
            return False

        self.join("a", step)
        self.assertTrue(until(lambda: len(seen) == 1))
        time.sleep(0.05)
        scheduler.wake("a")
        self.assertTrue(until(lambda: len(seen) == 2, 1), "it did not wait its minute")
        scheduler.wake("a")
        gate.set()
        self.assertTrue(until(lambda: len(seen) == 3, 1), "asked during a step: it looks again after it")
        scheduler.wake("nobody")

    def test_what_a_step_leaves_on_its_thread_reaches_no_other_step(self):
        found = []

        def leaves():
            app_context._THREAD.root = "the folder of another project"

        self.join("leaves", leaves, period=0.01)
        self.join("reads", lambda: found.append(getattr(app_context._THREAD, "root", None)), period=0.01)
        self.assertTrue(until(lambda: len(found) > 5))
        self.assertEqual(set(found), {None})

    def test_at_rest_one_clock_and_one_thread(self):
        for n in range(7):
            self.join(f"c{n}", lambda: False, period=0.05)
        time.sleep(0.4)
        active = scheduler.ACTIVE["scheduler"]
        with active.changed:
            self.assertLessEqual(active.idle, 1)
        self.assertTrue(until(lambda: len(active.lent) <= 1), f"{len(active.lent)} threads look")

    def test_a_client_stops_by_its_event_and_join_waits_for_its_step(self):
        gate, began = threading.Event(), threading.Event()
        self.addCleanup(gate.set)

        def step():
            began.set()
            gate.wait(5)

        client = self.join("a", step)
        self.assertTrue(began.wait(2))
        self.stops[-1].set()
        client.join(0.05)
        self.assertTrue(client.is_alive(), "in the middle of a step")
        gate.set()
        client.join(2)
        self.assertFalse(client.is_alive())
        again = self.join("a", lambda: False)
        self.assertTrue(again.is_alive())
        self.assertFalse(client.is_alive(), "the first one does not come back")

    def test_closed_then_started_again(self):
        first = self.join("a", lambda: False, period=0.01)
        self.assertEqual(app_context.close_parts(5.0), [])
        self.assertFalse(first.is_alive())
        seen = []
        self.join("a", lambda: seen.append(1), period=0.01)
        self.assertTrue(until(lambda: len(seen) > 2))


if __name__ == "__main__":
    unittest.main()
