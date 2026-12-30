"""tools/blocking_lists.py: what an ad blocker would cut on a page of Lutin.

Fixed here: the rules that cut the banner of the downloads and the local figures (3.0.0rc5) are read as the blockers read them, those made for other
sites are not, and nothing the page asks for or shows today falls under them. No network: the few rules are written here."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import blocking_lists as B  # noqa: E402

REAL = (  # as EasyPrivacy holds them (2026-12-30)
    "/api/v1/activity|$~third-party,xmlhttprequest",
    "/api/v1/metrics",
)


class Rules(unittest.TestCase):
    def cut(self, line, path):
        pattern = B.rule(line)
        return bool(pattern and pattern.search(B.HOST + path))

    def test_the_rules_that_cut_the_page_are_seen(self):
        self.assertTrue(self.cut(REAL[0], "/api/v1/activity"))
        self.assertFalse(self.cut(REAL[0], "/api/v1/activity/more"), "« | » is the end of the address")
        self.assertTrue(self.cut(REAL[1], "/api/v1/metrics?since=2026-01-01"))
        self.assertTrue(self.cut("/pixel^", "/api/v1/pixel?x=1"))
        self.assertFalse(self.cut("/pixel^", "/api/v1/pixels"))

    def test_what_is_made_for_other_sites_is_left_out(self):
        for line in (
            "! a comment",
            "[Adblock Plus 2.0]",
            "@@/api/v1/activity",
            "||example.com/api/v1/activity",
            "/api/v1/activity$third-party",
            "/api/v1/activity$domain=example.com",
            "example.com##.activity",
        ):
            self.assertIsNone(B.rule(line), line)
        self.assertEqual(B.hidden("##.activity"), ".activity")
        self.assertIsNone(B.hidden("example.com##.activity"))

    def test_nothing_the_page_uses_is_cut(self):
        asked = B.addresses()
        self.assertIn(B.HOST + "/api/v1/in-progress", asked)
        self.assertGreater(len(asked), 150, "the addresses of the page are found in its sources")
        self.assertIn(".activity", B.names())
        self.assertEqual(B.found(REAL, asked, B.names()), [])


if __name__ == "__main__":
    unittest.main()
