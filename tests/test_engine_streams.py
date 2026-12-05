"""The interruptible stream: Stop cuts the opening as well as the reading; engine errors reach the caller."""

import threading
import time
import unittest

import context  # noqa: F401
from lutin import engines

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


class Flux:
    def __init__(self, evenements=(), bloque=False, erreur=None):
        self.evenements, self.bloque, self.erreur = list(evenements), bloque, erreur
        self.coupe = threading.Event()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        yield from self.evenements
        if self.erreur:
            raise self.erreur
        if self.bloque:
            self.coupe.wait(30)


class FluxInterruptible(unittest.TestCase):
    def test_events_pass_in_order(self):
        with engines.InterruptibleStream(lambda: Flux([{"a": 1}, {"a": 2}]), threading.Event()) as flux:
            self.assertEqual(list(flux), [{"a": 1}, {"a": 2}])

    def test_stop_cuts_a_stream_that_gives_nothing_any_more(self):
        stop = threading.Event()
        threading.Timer(0.3, stop.set).start()
        start = time.time()
        with engines.InterruptibleStream(lambda: Flux([{"a": 1}], bloque=True), stop) as flux:
            seen = list(flux)
        self.assertEqual(seen, [{"a": 1}, {"__stop__": True}])
        self.assertLess(time.time() - start, 3)

    def test_stop_also_cuts_the_connection_opening(self):
        stop = threading.Event()
        threading.Timer(0.3, stop.set).start()

        def ouvrir():
            time.sleep(10)  # a model that loads: the answer does not come
            return Flux()

        start = time.time()
        with engines.InterruptibleStream(ouvrir, stop) as flux:
            seen = list(flux)
        self.assertEqual(seen, [{"__stop__": True}])
        self.assertLess(time.time() - start, 3)

    def test_an_engine_error_is_raised_to_the_caller(self):
        with (
            self.assertRaises(OSError),
            engines.InterruptibleStream(lambda: Flux([{"a": 1}], erreur=OSError("coupé")), threading.Event()) as flux,
        ):
            list(flux)
        with self.assertRaises(ValueError):

            def ouvrir():
                raise ValueError("refusé")

            with engines.InterruptibleStream(ouvrir, threading.Event()) as flux:
                list(flux)


if __name__ == "__main__":
    unittest.main()
