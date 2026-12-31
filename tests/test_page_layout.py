"""The width of the panels kept for each device (`lutin.page_layout`, 3.0 C.4): what is kept, for whom, its bounds, and
the routes."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_engine as T

from lutin import core as _m
from lutin import page_layout, security


class Layout(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-layout-"))
        patch = mock.patch.object(_m, "DATA", self.data)
        patch.start()
        self.addCleanup(patch.stop)

    def test_each_device_has_its_own_and_null_gives_the_usual_one_back(self):
        page_layout.change("here", {"list": 320, "side": 900})
        page_layout.change("phone", {"list": 250})
        self.assertEqual(page_layout.of_device("here"), {"list": 320, "side": 900})
        self.assertEqual(page_layout.of_device("phone"), {"list": 250})
        self.assertEqual(page_layout.change("here", {"list": None}), {"side": 900})
        self.assertEqual(page_layout.of_device("other"), {})

    def test_a_width_is_kept_even_when_the_file_is_being_read_at_that_moment(self):
        """Windows refuses to replace a file someone reads: the width was lost, without a word."""
        replace, refused = os.replace, []

        def held_twice(source, target):
            if len(refused) < 2:
                refused.append(target)
                raise PermissionError(5, "held")
            replace(source, target)

        with mock.patch.object(os, "replace", held_twice):
            page_layout.change("here", {"list": 320})
        self.assertEqual((len(refused), page_layout.of_device("here")), (2, {"list": 320}))

    def test_a_width_out_of_bounds_or_an_unknown_panel_changes_nothing(self):
        page_layout.change("here", {"list": 320})
        for wrong in (
            {"list": 5},
            {"list": 5000},
            {"list": True},
            {"list": "320"},
            {"other": 300},
            {"side": 500, "map": 1},
        ):
            with self.subTest(wrong), self.assertRaises(ValueError):
                page_layout.change("here", wrong)
        self.assertEqual(page_layout.of_device("here"), {"list": 320})

    def test_a_file_that_cannot_be_read_gives_the_usual_widths(self):
        for text in ("{", "[]", '{"here": 3}', '{"here": {"list": 9999, "gone": 300}}'):
            (self.data / page_layout.FILE).write_text(text, encoding="utf-8")
            with self.subTest(text):
                self.assertEqual(page_layout.of_device("here"), {})
        self.assertEqual(page_layout.change("here", {"list": 300}), {"list": 300})

    def test_the_file_does_not_grow_for_ever(self):
        for number in range(page_layout.DEVICES_MAX + 5):
            page_layout.change(f"d{number}", {"list": 300})
        self.assertEqual(len(page_layout._read()), page_layout.DEVICES_MAX)
        self.assertEqual(page_layout.of_device("d0"), {})
        self.assertEqual(page_layout.of_device(f"d{page_layout.DEVICES_MAX + 4}"), {"list": 300})

    def test_the_session_of_a_device_is_never_written(self):
        session = "s" * 40
        handler = SimpleNamespace(
            _on_this_machine=lambda: False,
            headers={"Cookie": f"{security.NAME_COOKIE}={session}"},
            client_address=("10.0.0.2", 1),
        )
        device = page_layout.device_of(handler)
        self.assertNotIn(session, device)
        self.assertNotEqual(device, page_layout.HERE)
        self.assertEqual(device, page_layout.device_of(handler))

    def test_the_routes_read_and_keep_them_for_this_computer(self):
        self.assertEqual(T.appel("GET", "/layout")["widths"], {})
        self.assertEqual(T.appel("PATCH", "/layout", {"list": 333})["widths"], {"list": 333})
        self.assertEqual(T.appel("GET", "/layout")["bounds"]["list"], [200, 480])
        T.appel("PATCH", "/layout", {"list": 9}, attendu=400)
        self.assertEqual(page_layout.of_device(page_layout.HERE), {"list": 333})


if __name__ == "__main__":
    unittest.main()
