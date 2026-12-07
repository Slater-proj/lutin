"""The model suggests a connector, the person decides (lutin.connector_suggestion): the tool never installs, never reaches the network, only knows the
catalogue, says so to the model, is left out where the window is small, and its description lists the connectors of the catalogue (and only them)."""

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-suggestion-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "project"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ[key] = value
for folder in ("project", "donnees", "memoire"):
    (_TEMP / folder).mkdir()

from lutin import core as _m  # noqa: E402,F401  (before the others: otherwise a circular import)
from lutin import agent, connector_suggestion, mcp, mcp_catalog, modes, tool_table  # noqa: E402


def settings(**more):
    return dict(dict(_m.settings(), modele="m", mode="polyvalent"), **more)


def definition():
    return next(tool for tool in _m.TOOLS if tool["function"]["name"] == connector_suggestion.TOOL)


class Tool(unittest.TestCase):
    def test_the_description_lists_the_connectors_of_the_catalogue_and_only_them(self):
        listed = re.search(r"parmi : ([^.]+)\.", definition()["function"]["description"])
        self.assertTrue(listed, "the description says which ids are valid")
        self.assertEqual(
            listed.group(1).split(", "),
            connector_suggestion.ids(),
            "a connector added to the catalogue must be added to the tool (or the model never suggests it)",
        )

    def test_the_tool_reads_nothing_and_changes_nothing(self):
        entry = tool_table.TABLE[connector_suggestion.TOOL]
        self.assertEqual((entry.effect, entry.asks, entry.network), (tool_table.READ, False, False))
        self.assertEqual(definition()["function"]["parameters"]["required"], ["connecteur"])

    def test_it_is_sent_in_the_usual_modes_and_left_out_where_the_window_is_small_or_there_is_no_tool(self):
        def sent(**more):
            return connector_suggestion.TOOL in {
                tool["function"]["name"] for tool in agent.mode_tools(settings(**more))
            }

        self.assertTrue(sent())
        self.assertTrue(sent(num_ctx=32768))
        self.assertTrue(sent(mode="technique"))
        self.assertFalse(sent(num_ctx=8192), "a small window keeps its room for the conversation")
        self.assertFalse(sent(num_ctx=4096))
        self.assertFalse(sent(mode="discussion"), "no tool at all in a discussion")
        self.assertFalse(
            sent(outils_desactives=[connector_suggestion.TOOL]), "the person can switch it off in the Settings"
        )
        self.assertNotIn(
            connector_suggestion.TOOL,
            modes.READ_TOOLS,
            "the research mode only reads: its tools are the ones it always had",
        )
        self.assertFalse(sent(mode="recherche"))

    def test_its_definition_stays_small(self):
        """Sent with every request: a sentence and the ids, not a manual."""
        self.assertLess(len(str(definition())), 900)


class Suggest(unittest.TestCase):
    def setUp(self):
        self.ctx = {}

    def suggest(self, connector):
        return connector_suggestion.suggest(connector, self.ctx, _m.ToolError)

    def test_a_known_connector_is_suggested_and_the_model_is_told_nothing_was_installed(self):
        with mock.patch.object(mcp, "add", side_effect=AssertionError("a suggestion installs nothing")):
            answer = self.suggest("github")
        self.assertIn("GitHub", answer)
        self.assertIn("rien n'est installé", answer)
        self.assertIn("ne dis pas qu'il est branché", answer)

    def test_an_unknown_id_is_an_error_that_lists_the_valid_ones(self):
        for bad in ("", "nope", "../x", None, 12):
            with self.assertRaises(_m.ToolError, msg=repr(bad)) as caught:
                self.suggest(bad)
            self.assertIn("github", str(caught.exception))

    def test_a_connector_already_plugged_in_is_not_suggested_again(self):
        fake = [dict(entry, installe=entry["id"] == "github") for entry in mcp_catalog.entries()]
        with mock.patch.object(mcp_catalog, "entries", return_value=fake):
            answer = self.suggest("github")
        self.assertIn("déjà branché", answer)
        self.assertNotIn(connector_suggestion.KEY, self.ctx)

    def test_the_same_connector_is_suggested_once_per_turn(self):
        self.assertIn("rien n'est installé", self.suggest("github"))
        self.assertIn("déjà été proposé", self.suggest("github"))
        self.assertIn("rien n'est installé", self.suggest("notion"))


class Dispatch(unittest.TestCase):
    def test_a_call_goes_through_the_usual_dispatch_and_stays_out_of_the_action_log(self):
        from lutin import change_review

        self.assertNotIn(connector_suggestion.TOOL, _m.LOGGED_TOOLS)
        answer = change_review.call_tool(connector_suggestion.TOOL, {"connecteur": "github", "raison": "tickets"}, {})
        self.assertIn("GitHub", answer)
        with self.assertRaises(_m.ToolError):
            change_review.call_tool(connector_suggestion.TOOL, {"connecteur": "zzz"}, {})


if __name__ == "__main__":
    unittest.main()
