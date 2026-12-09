"""Learning never changes the runtime or the policy (V2 SECURITY-013); unattended jobs never gain rights (SECURITY-014).

SECURITY-013: no file tool of the model writes to Lutin's running code (`src/lutin`), its configuration file, its data
folder (settings, approval rules) or a project's own approval rules (`.lutin/approvals.json`), whatever the approval;
refused before anything is asked, and nothing is written (the approval given in these tests says no, so a missing guard
could never write into the code under test). A proposal never targets them either, and a skill archive proposal only a
sheet of `skills/`.

SECURITY-014: an unattended turn (a mission with nobody present) that meets a sensitive action gets an explicit refusal
at once, never a card waiting forever nor an automatic approval it should not have: after web or MCP content, after an
injection found in a skill or the memory, for an action the automatic approval does not cover. A scheduled task runs read
only: an action is simulated, never done.
"""

import ast
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import test_agent_turn as AT  # its temporary folders and the fake loop (imported as a module: its tests do not run here)

import lutin
from lutin import app_context, change_review, curator, proposals  # noqa: E402

_m = AT._m
PACKAGE = Path(lutin.__file__).resolve().parent


class Writes(unittest.TestCase):
    def ctx(self):
        self.asked = []
        return {
            "accord": lambda title, detail, diff, auto=False: (self.asked.append(title), False)[1],
            "essai": False,
            "auto_ecriture": True,
            "stop": None,
            "tour": {"id": "t", "conversation": "abcdef01", "fichiers": {}},
            "conv": {"id": "abcdef01"},
        }

    def refused(self, root, relative, document=True):
        context = app_context.turn_root(root)
        context.__enter__()
        try:
            for name, args in (
                ("ecrire", {"chemin": relative, "contenu": "x = 1\n"}),
                ("creer_document", {"chemin": relative + ".md", "contenu": "# x"}),
            )[: 2 if document else 1]:
                ctx = self.ctx()
                with self.assertRaises(_m.ToolError, msg=(name, relative)):
                    change_review.call_tool(name, args, ctx)
                self.assertEqual(self.asked, [], f"{name} {relative}: refused before anything is asked")
        finally:
            context.__exit__(None, None, None)

    def test_the_running_code_is_never_written(self):
        before = sorted(p.name for p in PACKAGE.iterdir())
        self.refused(PACKAGE.parent, PACKAGE.name + "/injected_by_the_model.py")
        self.refused(PACKAGE.parent, PACKAGE.name + "/agent/turn_override.py")
        self.assertEqual(sorted(p.name for p in PACKAGE.iterdir()), before)

    def test_reading_the_code_stays_possible(self):
        context = app_context.turn_root(PACKAGE.parent)
        context.__enter__()
        try:
            text = change_review.call_tool("lire", {"chemin": PACKAGE.name + "/__init__.py"}, self.ctx())
        finally:
            context.__exit__(None, None, None)
        self.assertTrue(text)

    def test_the_policy_stores_are_never_written(self):
        # Lutin's data folder: settings and approval rules
        self.refused(_m.DATA.parent, _m.DATA.name + "/approval_rules.json")
        self.refused(_m.DATA.parent, _m.DATA.name + "/reglages.json")
        # a project's own rules, and the configuration file
        project = Path(tempfile.mkdtemp(prefix="lutin-policy-"))
        self.addCleanup(shutil.rmtree, project, ignore_errors=True)
        self.refused(project, ".lutin/approvals.json")
        self.refused(project, ".LUTIN/approvals.json")
        self.assertFalse((project / ".lutin").exists())
        config = project / "lutin-config.json"
        config.write_bytes(b"{}")
        previous = os.environ.get("LUTIN_CONFIG")
        os.environ["LUTIN_CONFIG"] = str(config)
        try:
            # the file itself (a document next to it, `lutin-config.json.md`, is another file)
            self.refused(project, "lutin-config.json", document=False)
        finally:
            if previous is None:
                os.environ.pop("LUTIN_CONFIG", None)
            else:
                os.environ["LUTIN_CONFIG"] = previous
        self.assertEqual(config.read_bytes(), b"{}")
        # an ordinary file of the project is written as usual (with an approval)
        context = app_context.turn_root(project)
        context.__enter__()
        try:
            ctx = self.ctx()
            ctx["accord"] = lambda *a, **k: True
            change_review.call_tool("ecrire", {"chemin": "notes.txt", "contenu": "ok"}, ctx)
        finally:
            context.__exit__(None, None, None)
        self.assertTrue((project / "notes.txt").is_file())


class Proposals(unittest.TestCase):
    def test_a_proposal_never_targets_the_code_or_the_policy(self):
        for kind, target in (
            ("policy", {"path": "approval_rules.json"}),
            ("fact", {"scope": "user", "path": "src/lutin/core.py"}),
            ("fact", {"scope": "user", "path": "donnees/reglages.json"}),
            (proposals.SKILL_ARCHIVE, {"skill": "skills/../src/lutin/core.py"}),
            (proposals.SKILL_ARCHIVE, {"skill": "skills/.."}),
            (proposals.SKILL_ARCHIVE, {"skill": "skills/sub/x.md"}),
            (proposals.SKILL_ARCHIVE, {"skill": "src/lutin/core.py"}),
        ):
            with self.assertRaises(ValueError, msg=(kind, target)):
                proposals._check(kind, target, {"text": "x"}, "inferred")
        proposals._check(proposals.SKILL_ARCHIVE, {"skill": "skills/old.md"}, {}, "inferred")
        with self.assertRaises(ValueError):
            curator._paths("skills/../src/lutin/core.py")


class Unattended(AT.Run):
    """A mission: nobody can answer a card, so what is not granted outright is refused at once, and said."""

    def ask(self, ctx_update=None, auto=True, **settings):
        outcome = {}

        def loop(conv, r, emit, ctx, stop):
            ctx.update(ctx_update or {})
            outcome["answer"] = ctx["accord"]("Lancer une commande", "rm -rf build", "", auto)
            emit({"type": "texte", "texte": "ok"})

        self.run_turn("Mission", loop, settings=dict({"_mission": "m1"}, **settings))
        return outcome

    def assert_blocked(self, outcome):
        self.assertIs(outcome["answer"], False)
        self.assertEqual(self.of_type("approbation"), [], "no card waiting for nobody")
        blocked = self.of_type("accord_impossible")
        self.assertEqual(len(blocked), 1, "an explicit blocked result the mission reports")
        self.assertIn("Lancer une commande", blocked[0]["titre"])
        self.assertIn("Refusé (mission sans surveillance) : Lancer une commande", self.texts())
        self.assertEqual(self.ctx["dernier_accord"], "refuse")

    def test_an_action_the_automatic_approval_does_not_cover(self):
        self.assert_blocked(self.ask(auto=False))

    def test_after_web_content(self):
        self.assert_blocked(self.ask({"web_lu": True}))

    def test_after_an_injection_in_a_skill_or_the_memory(self):
        self.assert_blocked(self.ask({"injection_lue": "une skill"}))

    def test_after_an_injection_in_the_prompt_memory(self):
        outcome = {}

        def loop(conv, r, emit, ctx, stop):
            r["_injection_lue"] = "la mémoire"
            outcome["answer"] = ctx["accord"]("Lancer une commande", "rm -rf build", "", True)

        self.run_turn("Mission", loop, settings={"_mission": "m1"})
        self.assert_blocked(outcome)

    def test_an_autonomous_mission_keeps_what_it_was_given_and_nothing_more(self):
        self.assertIs(self.ask()["answer"], True, "the person chose an autonomous mission: its automatic approval")
        self.assertEqual(self.of_type("accord_impossible"), [])


class ScheduledTask(AT.Run):
    def test_a_read_only_turn_simulates_every_action(self):
        """`turn(read_only=True)`, as a scheduled task starts it: every action is a dry run, said, never done."""
        outcome = {}

        def loop(conv, r, emit, ctx, stop):
            self.ctx = ctx
            outcome["answer"] = ctx["accord"]("Écrire a.txt", "d", "+x", True)

        with mock.patch.object(AT.agent, "agent_loop", loop):
            AT.turn_module.turn(
                self.conv, "Tâche planifiée", self.events.append, dict(_m.settings()), threading.Event(), read_only=True
            )
        self.assertIs(outcome["answer"], False, "even an automatic approval is not given")
        self.assertEqual(self.of_type("approbation"), [])
        self.assertEqual([e["titre"] for e in self.of_type("essai")], ["Écrire a.txt"], "simulated, and said")


class NoFormWhereNobodyAnswers(AT.Run):
    def test_a_read_only_turn_neither_offers_nor_reads_a_form(self):
        """A scheduled task, an automatic reply, a team seat: nobody is there to fill a form in (lutin.forms)."""
        from lutin import forms
        from lutin.agent import prompts, tool_calls

        seen = {}

        def loop(conv, r, emit, ctx, stop):
            seen["tools"] = [t["function"]["name"] for t in tool_calls.mode_tools(dict(r, _sans_mcp=True))]
            seen["block"] = prompts.questions_block(r)
            conv["messages"].append({"role": "assistant", "content": "Bilan.\n\n1. On continue ?\n2. On arrête ?"})

        with mock.patch.object(AT.agent, "agent_loop", loop):
            AT.turn_module.turn(
                self.conv, "Tâche planifiée", self.events.append, dict(_m.settings()), threading.Event(), read_only=True
            )
        self.assertNotIn(forms.TOOL, seen["tools"])
        self.assertEqual(seen["block"], "")
        self.assertNotIn(forms.KEY, self.conv, "the questions stay in the text of the report")
        self.assertEqual(self.of_type("formulaire"), [])


class EveryUnattendedTrigger(unittest.TestCase):
    """A new way to start a turn with nobody present cannot be added without saying how it is held back: every turn
    started with an `identity` (a mission, a scheduled task, Telegram, an e-mail or a channel reply) states
    `read_only` (but the page's own interactive message), and only the mission and the goal may leave it open, and then only when the person chose an autonomous one."""

    def test_every_turn_started_with_an_identity_states_read_only(self):
        found = {}
        for path in sorted(PACKAGE.rglob("*.py")):
            tree = ast.parse(path.read_bytes().decode("utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                keywords = {k.arg: k.value for k in node.keywords}
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if "identity" not in keywords or name not in ("run", "run_turn"):
                    continue
                if path.name == "chat_stream.py":  # the page's own message: a person is there to answer
                    found[path.name] = "interactive"
                    continue
                self.assertIn("read_only", keywords, f"{path.name}:{node.lineno} starts a turn without `read_only`")
                found[path.name] = ast.unparse(keywords["read_only"])
        self.assertEqual(
            found,
            {
                "addons_telegram.py": "True",
                "auto_reply.py": "True",
                "chat_stream.py": "interactive",
                "heartbeats.py": "True",  # RUNTIME-021: a periodic look in an idle session, never allowed to write or run
                "goals.py": "not autonomous",  # RUNTIME-014: read-only unless the person made the goal autonomous, as a mission
                # a team's worker (ADR 0028) writes without asking, but only in its own ephemeral workspace; its commands are never
                # approved for it (an ask is refused and the worker waits), and the original is written by the person alone
                "mission.py": "not (autonome or worker)",
                "scheduled_tasks.py": "True",
                "skill_draft.py": "True",  # `/learn` drafts in a turn without tools; the draft is only a proposal
                "team.py": "True",  # RUNTIME-016: the planner reads the project and answers a plan; it never edits
            },
            "a new unattended trigger: hold it read-only (or justify it in SECURITY-014) and list it here",
        )


if __name__ == "__main__":
    unittest.main()
