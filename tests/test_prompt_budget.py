"""What a project adds to the request is sized to the window, and stays the same between turns (ADR 0013, ADR 0018).

Before: the skill list, the project instructions, AGENTS.md, the Claude project lists and the connectors' tools had a
fixed size whatever the window. A project with forty skills, a long AGENTS.md and twenty-five connector tools took 298 %
of a 4,096-token window and 173 % of an 8,192-token one (tools/measure_prompt_budget.py). The project map also changed
with every edit of a file, so the engine read the whole conversation again at the next turn.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-prompt-budget-"))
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

from lutin import core as _core  # noqa: E402  (core first: agent is one of its parts)
from lutin import agent, claude_project, mcp, project_map, projects, prompt_layout  # noqa: E402

PROJECT = _TEMP / "project"


def settings(num_ctx, **extra):
    return dict(dict(_core.settings(), num_ctx=num_ctx, modele="m", mode="polyvalent"), **extra)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def skills_part(system):
    """The skill list of a system message, header excluded."""
    return system.split("# SKILLS", 1)[1].split("\n\n# ", 1)[0] if "# SKILLS" in system else ""


class ShareBudget(unittest.TestCase):
    def test_a_share_of_the_window_between_two_bounds(self):
        self.assertEqual(prompt_layout.share_budget(4096, 0.06, 500, 9000), 737)
        self.assertEqual(prompt_layout.share_budget(1024, 0.06, 500, 9000), 500, "never under the floor")
        self.assertEqual(prompt_layout.share_budget(131072, 0.06, 500, 9000), 9000, "never over the ceiling")

    def test_an_unknown_window_gives_the_ceiling(self):
        for unknown in (None, 0, "", "x"):
            self.assertEqual(prompt_layout.share_budget(unknown, 0.06, 500, 9000), 9000, repr(unknown))


class Skills(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for i in range(40):
            described = i % 2 == 0
            write(
                PROJECT / "skills" / f"fiche_{i:02d}.md",
                f"# Fiche {i} sur un sujet précis du projet\n\n"
                + (f"À lire quand on parle du sujet {i} et de ses cas particuliers\n\n" if described else "")
                + "corps\n",
            )

    @classmethod
    def tearDownClass(cls):
        for f in (PROJECT / "skills").glob("*.md"):
            f.unlink()

    def test_a_large_window_lists_every_skill(self):
        part = skills_part(agent.system_instructions(settings(131072)))
        self.assertEqual(part.count("- skills/"), 40)
        self.assertNotIn("notes en tout", part)
        self.assertNotIn("fiches en tout", part)

    def test_a_small_window_lists_what_fits_and_says_how_many_exist(self):
        for num_ctx in (4096, 8192):
            part = skills_part(agent.system_instructions(settings(num_ctx)))
            shown = part.count("- skills/")
            room = prompt_layout.share_budget(num_ctx, prompt_layout.SKILLS_SHARE, 500, 9000)
            self.assertLess(0, shown, "at least one skill is listed")
            self.assertLess(shown, 40, num_ctx)
            lines = [line for line in part.splitlines() if line.startswith("- skills/")]
            self.assertLessEqual(sum(len(line) + 1 for line in lines), room, "the lines keep to their share")
            self.assertIn("40", part, "the index says how many skills exist")
            self.assertIn("« rappeler »", part, "and how to reach the others")

    def test_the_skills_that_say_when_to_read_them_come_first(self):
        part = skills_part(agent.system_instructions(settings(4096)))
        for line in (line for line in part.splitlines() if line.startswith("- skills/")):
            self.assertIn("à lire quand", line, "a skill without its sentence only fills what is left")

    def test_the_same_window_gives_the_same_list_every_time(self):
        first = agent.system_instructions(settings(8192))
        self.assertEqual(first, agent.system_instructions(settings(8192)), "a prefix that stays (ADR 0013)")

    def test_a_long_title_is_shortened(self):
        write(PROJECT / "skills" / "zz_long.md", "# " + "T" * 600 + "\n\nÀ lire quand tout\n")
        try:
            part = skills_part(agent.system_instructions(settings(131072)))
            line = next(line for line in part.splitlines() if "zz_long" in line)
            self.assertLess(len(line), 300)
        finally:
            (PROJECT / "skills" / "zz_long.md").unlink()


class ProjectFiles(unittest.TestCase):
    def tearDown(self):
        (PROJECT / "AGENTS.md").unlink(missing_ok=True)

    def test_agents_md_keeps_its_share_of_a_small_window(self):
        write(PROJECT / "AGENTS.md", ("Règle de travail du dépôt, suivie à la lettre : " + "x" * 40 + "\n") * 80)
        small = projects.instructions_block("", PROJECT, 4096)
        large = projects.instructions_block("", PROJECT, 131072)
        self.assertLess(len(small), len(large) // 3)
        self.assertIn("non relus", small, "what is not read is said, never cut in silence")
        self.assertNotIn("non relus", large)
        self.assertEqual(projects.instructions_block("", PROJECT), large, "no window given: the whole file, as before")

    def test_a_short_file_is_whole_on_any_window(self):
        write(PROJECT / "AGENTS.md", "Toujours lancer les tests.\n")
        self.assertIn("Toujours lancer les tests.", projects.instructions_block("", PROJECT, 4096))
        self.assertNotIn("non relus", projects.instructions_block("", PROJECT, 4096))

    def test_the_system_message_passes_the_window_on(self):
        write(PROJECT / "AGENTS.md", ("Règle de travail du dépôt : " + "y" * 60 + "\n") * 110)
        small = agent.system_instructions(settings(4096))
        large = agent.system_instructions(settings(131072))
        self.assertLess(len(small), len(large) - 4000)


class ClaudeLists(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for i in range(60):
            write(
                PROJECT / ".claude" / "commands" / f"commande_{i:02d}.md",
                f"---\ndescription: Une commande du projet numéro {i}, qui fait un travail précis\n---\ncorps\n",
            )

    @classmethod
    def tearDownClass(cls):
        for f in (PROJECT / ".claude" / "commands").glob("*.md"):
            f.unlink()

    def test_the_lists_share_one_room_whatever_their_number(self):
        agents = PROJECT / ".claude" / "agents"
        for i in range(60):
            write(
                agents / f"agent_{i:02d}.md",
                f"---\ndescription: Un agent du projet numéro {i}, spécialisé dans un travail précis\n---\ncorps\n",
            )
        try:
            small = claude_project.prompt_block(PROJECT, num_ctx=4096)
        finally:
            for f in agents.glob("*.md"):
                f.unlink()
        room = prompt_layout.share_budget(4096, prompt_layout.CLAUDE_LISTS_SHARE, claude_project.LISTS_MIN, 12000)
        lists = small.split("## Commandes", 1)[1]
        self.assertLessEqual(len(lists), room + 400, "commands and agents together keep to one share (plus titles)")
        self.assertNotIn(".claude/agents/agent_", small, "the commands took the room: the agents come after, in turn")

    def test_the_lists_keep_to_their_share_and_say_what_is_left(self):
        small = claude_project.prompt_block(PROJECT, num_ctx=4096)
        large = claude_project.prompt_block(PROJECT, num_ctx=131072)
        self.assertEqual(large.count(".claude/commands/commande_"), 60)
        self.assertLess(small.count(".claude/commands/commande_"), 60)
        self.assertLess(len(small), len(large) // 2)
        self.assertIn("60", small, "the number of commands is said")
        self.assertEqual(claude_project.prompt_block(PROJECT), large, "no window given: every entry, as before")


def connector_config(count, schema_size=500):
    tools = {
        f"outil_{i:02d}": {
            "description": "Ce que fait cet outil de connecteur, expliqué en détail. " * 3,
            "schema": {
                "type": "object",
                "properties": {"requete": {"type": "string", "description": "x" * schema_size}},
                "required": ["requete"],
            },
            "lecture": True,
            "autorise": True,
        }
        for i in range(count)
    }
    return {
        "serveurs": {
            "depot": {
                "nom": "Dépôt",
                "type": "stdio",
                "commande": ["x"],
                "actif": True,
                "lecture_seule": True,
                "outils": tools,
            }
        }
    }


class ConnectorTools(unittest.TestCase):
    def setUp(self):
        self.before = mcp.read()
        mcp.write(connector_config(25))

    def tearDown(self):
        mcp.write(self.before)

    @staticmethod
    def weight(tools):
        return len(json.dumps(tools, ensure_ascii=False))

    def test_a_budget_keeps_the_first_tools_that_fit(self):
        everything = mcp.exposed_tools()
        budget = self.weight(everything[:5]) + 10
        kept = mcp.exposed_tools(budget=budget)
        self.assertEqual(kept, everything[:5], "the same tools, in the same order, as long as they fit")
        self.assertLessEqual(self.weight(kept), budget)
        self.assertEqual(mcp.left_out_for_budget(budget=budget), len(everything) - 5)

    def test_no_budget_is_the_list_as_before(self):
        self.assertEqual(mcp.exposed_tools(budget=None), mcp.exposed_tools())
        self.assertEqual(mcp.left_out_for_budget(budget=None), 0)

    def test_a_tool_too_big_for_the_budget_is_skipped_not_the_following_ones(self):
        write_config = connector_config(3)
        write_config["serveurs"]["depot"]["outils"]["outil_00"]["schema"]["properties"]["requete"]["description"] = (
            "x" * 3000
        )
        mcp.write(write_config)
        kept = [t["function"]["name"] for t in mcp.exposed_tools(budget=2500)]
        self.assertEqual(len(kept), 2)
        self.assertFalse(any(name.endswith("outil_00") for name in kept))

    def test_the_tools_sent_follow_the_window(self):
        sizes = {}
        for num_ctx in (4096, 8192, 24576, 131072):
            tools = agent.mode_tools(settings(num_ctx))
            connectors = [t for t in tools if mcp.is_tool(t["function"]["name"])]
            sizes[num_ctx] = len(connectors)
            room = prompt_layout.share_budget(num_ctx, prompt_layout.CONNECTOR_SHARE, 1500, 10**9)
            self.assertLessEqual(self.weight(connectors), room, num_ctx)
        self.assertLess(sizes[4096], sizes[8192])
        self.assertLess(sizes[8192], sizes[24576])
        self.assertLess(0, sizes[4096], "a tiny window still gets some connector tools")
        self.assertEqual(sizes[131072], 25, "a large window gets them all")

    def test_the_same_window_gives_the_same_tools(self):
        self.assertEqual(agent.mode_tools(settings(8192)), agent.mode_tools(settings(8192)))

    def test_what_was_left_out_is_told_once(self):
        events = []
        conv = {"id": "budget-told", "messages": [{"role": "user", "content": "bonjour"}]}
        r = settings(4096)
        for _ in range(2):
            agent.announce_connector_tools(r, events.append, conv["id"])
        self.assertEqual(len(events), 1)
        self.assertIn("connecteur", events[0]["texte"])
        events.clear()
        agent.announce_connector_tools(settings(131072), events.append, "budget-told-large")
        self.assertEqual(events, [], "nothing left out: nothing said")


class StableProjectMap(unittest.TestCase):
    """The map in the system message changes when files appear or disappear, not when a file is edited (an edit moves a
    line count: the engine would read the conversation again)."""

    @classmethod
    def setUpClass(cls):
        cls.folder = PROJECT / "src"

    def setUp(self):
        # every test starts from the same files and the same memory of maps
        for f in self.folder.glob("*.py"):
            f.unlink()
        for i in range(6):
            write(self.folder / f"mod{i}.py", f"def f{i}():\n    return {i}\n" * 4)
        project_map.STICKY.clear()

    @classmethod
    def tearDownClass(cls):
        for f in cls.folder.glob("*.py"):
            f.unlink()

    def build(self):
        project_map.PLAN["sections"] = project_map.build_plan()
        project_map.PLAN["valide"] = True

    def system(self, conversation="map-1"):
        self.build()
        # a turn starts from the settings read at that moment: nothing carried over from the one before
        return agent.system_instructions(settings(24576, _conversation=conversation))

    def test_an_edit_does_not_change_the_system_message(self):
        first = self.system()
        self.assertIn("mod3.py (9 l. : f3)", first)
        write(self.folder / "mod3.py", "def f3():\n    return 3\n" * 4 + "def extra():\n    pass\n")
        self.assertEqual(self.system(), first, "the edited file keeps its line in the conversation's map")

    def test_a_new_file_changes_it(self):
        first = self.system()
        write(self.folder / "nouveau.py", "def nouveau():\n    return 1\n")
        try:
            second = self.system()
            self.assertIn("nouveau.py", second)
            self.assertNotEqual(second, first)
            write(self.folder / "mod3.py", "def f3():\n    return 3\n" * 9)
            self.assertEqual(self.system(), second, "and the map is stable again until the next appearance")
        finally:
            (self.folder / "nouveau.py").unlink()
            write(self.folder / "mod3.py", "def f3():\n    return 3\n" * 4)

    def test_another_conversation_reads_the_current_map(self):
        self.system("map-A")
        write(self.folder / "mod3.py", "def f3():\n    return 3\n" * 9)
        try:
            self.assertIn("mod3.py (19 l.", self.system("map-B"))
            self.assertIn("mod3.py (9 l.", self.system("map-A"), "each conversation keeps the map it started with")
        finally:
            write(self.folder / "mod3.py", "def f3():\n    return 3\n" * 4)

    def test_the_settings_of_a_conversation_carry_its_identifier(self):
        """The turn reads its settings through `apply_options`: that is where the map learns which conversation asks."""
        self.assertEqual(_core.apply_options(_core.settings(), "conv-ident")["_conversation"], "conv-ident")

    def test_without_a_conversation_the_live_map_is_read(self):
        self.build()
        first = agent.system_instructions(settings(24576))
        write(self.folder / "mod3.py", "def f3():\n    return 3\n" * 9)
        try:
            self.build()
            self.assertIn("mod3.py (19 l.", agent.system_instructions(settings(24576)))
            self.assertNotEqual(agent.system_instructions(settings(24576)), first)
        finally:
            write(self.folder / "mod3.py", "def f3():\n    return 3\n" * 4)

    def test_the_memory_of_maps_is_bounded(self):
        for i in range(project_map.STICKY_MAX + 20):
            self.system(f"bound-{i}")
        self.assertLessEqual(len(project_map.STICKY), project_map.STICKY_MAX)


class SmallCalls(unittest.TestCase):
    """The small tasks (title, search query, sheet update, hand-over) end by themselves: a model that goes round in
    circles on a one-line answer would otherwise run until the timeout, with the card taken."""

    class Recorder:
        """An engine that records the request and answers with a fixed text."""

        id, name = "recorder", "Recorder"

        def __init__(self, answer):
            self.answer, self.bodies = answer, []

        def chat(self, body, timeout=60):
            self.bodies.append(body)
            return {"message": {"role": "assistant", "content": self.answer}, "done": True}

    def run_side(self, function, answer):
        """Run `function(r)` with every side call answered by a recorder; returns the requests it sent."""
        from unittest import mock

        from lutin.agent import summaries

        engine = self.Recorder(answer)
        conv = {
            "id": "c",
            "messages": [{"role": "user", "content": "bonjour"}, {"role": "assistant", "content": "salut"}],
        }
        with mock.patch.object(agent, "current_engine", lambda r: engine):
            function(summaries, conv, settings(8192))
        return engine.bodies

    def test_the_search_query_is_short(self):
        bodies = self.run_side(lambda m, conv, r: m.rephrase_search("les nouveautés de python", r), "python nouveautés")
        self.assertEqual(len(bodies), 1)
        self.assertLessEqual(bodies[0]["options"]["num_predict"], 100)

    def test_the_title_is_short(self):
        bodies = self.run_side(lambda m, conv, r: m.proposed_title(conv, r), "Un titre")
        self.assertEqual(len(bodies), 1)
        self.assertLessEqual(bodies[0]["options"]["num_predict"], 300)

    def test_the_handover_document_has_a_ceiling_too(self):
        bodies = self.run_side(lambda m, conv, r: m.handover_document(conv, r), "# Objectif")
        self.assertEqual(len(bodies), 1)
        self.assertLessEqual(bodies[0]["options"]["num_predict"], 4096)

    def test_the_sheet_update_has_a_ceiling_and_keeps_the_window_of_the_conversation(self):
        import importlib

        from lutin.agent.engine import SideChoice

        scribe = importlib.import_module("lutin.agent.scribe")  # `agent.scribe` is the function of the same name
        engine = self.Recorder("{}")
        choice = SideChoice("compression", engine, "recorder", "m", "main", [])
        r = settings(8192)
        scribe._scribe_attempt(
            r,
            "c",
            "consigne",
            {k: [] for k in ("objectif", "plan", "etape", "decisions", "fait", "ouvert", "resolu")},
            "échanges",
            choice,
        )
        options = engine.bodies[0]["options"]
        self.assertLessEqual(options["num_predict"], 2000)
        self.assertEqual(options["num_ctx"], 8192, "the same window as the conversation: the model is not loaded again")


class EngineLine(unittest.TestCase):
    """The line that says which model answers follows the model the router really chose for the turn, and nothing else of
    the system message moves (the start of the request stays the same: without the router the line never changes)."""

    @staticmethod
    def step_system(conv, r, p):
        from lutin.agent import loop

        return loop._step_messages(conv, r, lambda event: None, p, 1, False, None)[0]["content"]

    def prepared(self, r):
        from lutin.agent import loop

        conv = _core.conv_new()
        conv["messages"] = [{"role": "user", "content": "bonjour"}]
        return conv, loop._prepare_loop(conv, r, lambda event: None, {})

    def test_the_turn_remembers_the_line_it_compiled(self):
        r = settings(24576, modele="petit-modele")
        _, p = self.prepared(r)
        self.assertIn("petit-modele", p.engine_line)
        self.assertIn(p.engine_line, p.system)

    def test_without_a_change_of_model_the_system_message_is_the_compiled_one(self):
        r = settings(24576, modele="petit-modele")
        conv, p = self.prepared(r)
        self.assertEqual(self.step_system(conv, r, p), p.system)

    def test_a_model_chosen_after_the_system_message_was_compiled_is_the_one_named(self):
        r = settings(24576, modele="petit-modele")
        conv, p = self.prepared(r)
        r["modele"] = "gros-modele"  # what the router (or the vision fallback) does at the first step
        system = self.step_system(conv, r, p)
        self.assertIn("gros-modele", system)
        self.assertNotIn("petit-modele", system)
        self.assertEqual(
            system.replace("gros-modele", "petit-modele"), p.system, "only that line changed: the rest is identical"
        )

    def test_the_engine_line_is_the_last_of_the_stable_part(self):
        """The model name sits after everything else of the system message that follows the project."""
        system = agent.system_instructions(settings(24576, modele="petit-modele"))
        self.assertTrue(system.rstrip().endswith("ne le déduis pas du code ni des processus de la machine."))


if __name__ == "__main__":
    unittest.main()
