"""Tests by area and the traceability of the scenarios (QUALITY-003, docs/v2/TEST_TRACEABILITY.md).

What is fixed here: every test file is tagged by area in `docs/v2/test_traceability.json`; every file, class and method the
mapping names exists (a renamed test breaks the table, not silently); every numbered scenario of the sources
(`MASTER_REQUIREMENTS.md`, `TEST_AND_SECURITY_PLAN.md`) is mapped, with tests or with the reason it has none; the page is what
`tools/test_traceability.py` writes. The checks themselves are tried on small invented mappings, so that a check that stopped
checking would be seen.
"""

import copy
import importlib.util
import json
import unittest
from pathlib import Path

import context  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("test_traceability_tool", ROOT / "tools" / "test_traceability.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


def real():
    return json.loads(tool.MAPPING.read_bytes().decode("utf-8"))


class TheMapping(unittest.TestCase):
    def test_the_mapping_agrees_with_the_tests_and_the_sources(self):
        self.assertEqual(tool.problems(), [], "the mapping and the tests disagree: fix docs/v2/test_traceability.json")

    def test_the_page_is_what_the_tool_writes(self):
        self.assertEqual(
            tool.PAGE.read_bytes().decode("utf-8"),
            tool.render(),
            "run: python tools/test_traceability.py --write",
        )

    def test_every_area_is_used_and_every_scenario_of_the_sources_is_there(self):
        mapping = real()
        used = {a for areas in mapping["files"].values() for a in areas}
        self.assertEqual(used, set(tool.AREAS), "an area no test file carries")
        ids = [s["id"] for s in mapping["scenarios"]]
        self.assertEqual(sorted(ids), sorted(tool.expected_ids()))
        self.assertGreaterEqual(len([i for i in ids if i.startswith("S")]), 55)

    def test_a_scenario_that_says_it_is_covered_names_tests_and_one_without_says_why(self):
        for scenario in real()["scenarios"]:
            self.assertTrue(scenario["tests"] or scenario["gap"], scenario["id"])
            self.assertTrue(scenario["short"], scenario["id"])


class TheChecksCheck(unittest.TestCase):
    """Each check, tried on the real mapping altered in one place."""

    def altered(self, change):
        mapping = copy.deepcopy(real())
        change(mapping)
        return tool.problems(mapping)

    def test_an_untagged_test_file_is_named(self):
        found = self.altered(lambda m: m["files"].pop("test_traceability"))
        self.assertEqual(len(found), 1)
        self.assertIn("test_traceability.py is not tagged", found[0])

    def test_a_tag_whose_file_is_gone_is_named(self):
        found = self.altered(lambda m: m["files"].update(test_gone_long_ago=["unit"]))
        self.assertEqual(len(found), 1)
        self.assertIn("test_gone_long_ago", found[0])

    def test_an_unknown_or_repeated_or_missing_area_is_named(self):
        for areas in (["fast"], ["unit", "unit"], []):
            found = self.altered(lambda m, a=areas: m["files"].update(test_traceability=a))
            self.assertEqual(len(found), 1, areas)

    def test_a_renamed_file_class_or_method_is_named(self):
        for ref, expected in (
            ("test_mission_renamed", "no test file"),
            ("test_mission::NoSuchClass::test_a_mission_is_resumed_after_a_restart", "no class"),
            ("test_mission::Mission::test_renamed_since", "no test"),
            ("test_mission::test_renamed_since", "no test"),
            ("test_mission::Mission::test_a_mission_is_resumed_after_a_restart::extra", "no test file"),
        ):
            found = self.altered(lambda m, r=ref: m["scenarios"][0]["tests"].append(r))
            self.assertEqual(len(found), 1, ref)
            self.assertIn(expected, found[0], ref)

    def test_a_method_by_name_alone_and_a_whole_file_are_found(self):
        found = self.altered(
            lambda m: m["scenarios"][0]["tests"].extend(
                ["test_mission::test_a_mission_is_resumed_after_a_restart", "test_mission"]
            )
        )
        self.assertEqual(found, [])

    def test_a_scenario_of_the_sources_that_is_not_mapped_is_named(self):
        found = self.altered(lambda m: m["scenarios"].pop(0))
        self.assertEqual(len(found), 1)
        self.assertIn("S2-1 is in the sources but not in the mapping", found[0])

    def test_a_scenario_the_sources_do_not_have_and_a_duplicate_are_named(self):
        extra = {"id": "S9-1", "short": "x", "tests": ["test_mission"], "gap": ""}
        self.assertIn("S9-1 is mapped but", self.altered(lambda m: m["scenarios"].append(extra))[0])
        again = self.altered(lambda m: m["scenarios"].append(copy.deepcopy(m["scenarios"][0])))
        self.assertEqual(again, ["S2-1 is mapped twice"])

    def test_a_scenario_with_no_test_and_no_reason_is_named(self):
        def change(m):
            m["scenarios"][0].update(tests=[], gap="")

        found = self.altered(change)
        self.assertEqual(len(found), 1)
        self.assertIn("no test and no reason", found[0])

    def test_the_status_follows_the_tests_and_the_gap(self):
        self.assertEqual(tool.status({"tests": [], "gap": "why"}), "not covered")
        self.assertEqual(tool.status({"tests": ["test_mission"], "gap": "what is left"}), "partial")
        self.assertEqual(tool.status({"tests": ["test_mission"], "gap": ""}), "covered")


if __name__ == "__main__":
    unittest.main()
