"""Team mode (V2 RUNTIME-016 and -018, ADR 0028): the plan, the run in ephemeral workspaces, the judge, the merge.

The workers' turns are scripted (a fake `mission.advance` writes what the scenario says in the worker's workspace and ends its
mission); the checks that decide are real processes (`python -B check_*.py`) run by `recipes.run_checks`. What is fixed here:
- a plan is data, validated by hand: write sets, dependencies, checks, commands; approval fields are dropped; an invalid
  answer gets one retry and then a plan of one worker; no check, no run;
- four workers merged without loss (S2-3), the original untouched until the person merges; what is outside a worker's write
  set, protected, or in conflict is held back; a failing check is never accepted and names the worker that broke it;
- a failed worker is tried once more from a fresh workspace, and then the team asks: no loop (S2-4); a mission stopped by its
  budget is not `done`; a spent budget blocks the team and never completes it; Stop keeps the workspaces and merges nothing;
- the roles' tool sets, the switch (off by default), one team at a time, restart in the middle of a merge."""

import hashlib
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-team-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import budgets, ephemeral, mission, task_tree, tasks, team, tool_table  # noqa: E402

CHECK_OK = "import sys\nsys.exit(0)\n"
CHECK_NOBAD = "import os, sys\nsys.exit(1 if os.path.exists('bad.txt') else 0)\n"
CHECKS = [
    {"name": "ok", "command": "python -B check_ok.py", "timeout": 60},
    {"name": "nobad", "command": "python -B check_nobad.py", "timeout": 60},
]


def worker(ident, write_set, depends_on=(), checks=("ok",), brief=None):
    return {
        "id": ident,
        "title": "Worker " + ident,
        "brief": brief or f"Write the files of {ident}.",
        "write_set": list(write_set),
        "read_first": [],
        "depends_on": list(depends_on),
        "checks": list(checks),
    }


def plan(*workers, **extra):
    return dict({"goal": "Add four modules", "workers": list(workers), "checks": CHECKS, "commands": []}, **extra)


FOUR = [worker(f"w{i}", [f"mod{i}"]) for i in (1, 2, 3, 4)]
SCRIPT = {}  # worker id -> {relative path: text} written at its first turn, or "budget" to end by the budget
REAL_ADVANCE = mission.advance


def scripted_advance(m):
    """The worker's turn, as the scenario wants it: write files into its workspace and say it is done; then the real
    machinery (the checks of the mission) runs."""
    if not m.get("equipe") or m.get("verifier") or m["tours"] > 0:
        return REAL_ADVANCE(m)
    wid = m["nom"].split()[-1]
    action = SCRIPT.get(wid, {})
    if action == "budget":
        mission.modify(m["id"], etat="terminee", end_reason="budget", tours=1, fin=1)
        return True
    for relative, text in action.items():
        target = Path(m["dossier"]) / relative
        if text is None:
            target.unlink()
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    mission.modify(m["id"], tours=1)
    mission.report(m["id"], "terminee", f"{wid} is done.")
    return True


class TeamCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = _TEMP / "travail"
        cls.real_config = _m.read_config
        _m.read_config = lambda: {"emplacements": {"travail": str(cls.folder)}}

    @classmethod
    def tearDownClass(cls):
        _m.read_config = cls.real_config

    def setUp(self):
        SCRIPT.clear()
        for kind in (*task_tree.NODE_KINDS, "mission"):
            tasks.save(kind, [])
        self.addCleanup(lambda: [tasks.save(kind, []) for kind in (*task_tree.NODE_KINDS, "mission")])
        self.folder.mkdir(exist_ok=True)
        for f in self.folder.rglob("*"):
            if f.is_file():
                f.unlink()
        for name, text in (("check_ok.py", CHECK_OK), ("check_nobad.py", CHECK_NOBAD), ("README.md", "readme\n")):
            (self.folder / name).write_bytes(text.encode("utf-8"))
        for name in ("mod1", "mod2", "mod3", "mod4"):
            (self.folder / name).mkdir(exist_ok=True)
            (self.folder / name / "old.py").write_bytes(b"old\n")
        for patch in (
            mock.patch.object(team, "enabled", lambda: True),
            mock.patch.object(team, "ensure_loop", lambda: None),
            mock.patch.object(mission, "advance", scripted_advance),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.clean_workspaces)

    def clean_workspaces(self):
        for meta in ephemeral.listing():
            try:
                ephemeral.destroy(meta["id"])
            except ephemeral.EphemeralError:
                pass

    def original(self):
        return {p.relative_to(self.folder).as_posix(): p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}

    def begin(self, the_plan=None, **kw):
        view = team.start("principal", "Add four modules", plan=the_plan, checks=kw.pop("checks", CHECKS), **kw)
        return view["id"]

    def approved(self, the_plan, **kw):
        ident = self.begin(the_plan, **kw)
        team.approve_plan(ident)
        return ident

    def run_all(self, ident, limit=60):
        for _ in range(limit):
            node = team._find(ident)
            if node["state"] != "running" or node["phase"] not in ("working", "judging", "planning"):
                break
            self.assertTrue(team.step(), team.view(ident)["reason"])
        return team.view(ident)

    def events(self, ident, kind):
        return [e["detail"] for e in tasks.events(ident) if e["type"] == kind]


class Plan(TeamCase):
    def test_a_valid_plan_is_normalised_and_unknown_or_approval_fields_are_dropped(self):
        raw = plan(*FOUR, approved=True, approve=True, secret="x")
        raw["workers"][0]["approved"] = True
        raw["workers"][0]["extra"] = 1
        raw["checks"] = [dict(c, approved=True) for c in CHECKS[:1]] and [
            {"name": "ok", "command": "python -B check_ok.py", "timeout": 60}
        ]
        good = team.normalise_plan(raw)
        self.assertEqual(sorted(good), ["check_files", "checks", "commands", "goal", "workers"])
        self.assertEqual(
            sorted(good["workers"][0]),
            sorted(["id", "profile", "title", "brief", "write_set", "read_first", "depends_on", "checks"]),
        )
        self.assertNotIn("approved", json.dumps(good))

    def test_a_check_that_claims_an_approval_is_refused_not_trusted(self):
        raw = plan(*FOUR)
        raw["checks"] = [dict(CHECKS[0], approved=True)]
        with self.assertRaises(team.TeamError) as raised:
            team.normalise_plan(raw)
        self.assertEqual(raised.exception.code, "invalid_plan")

    def test_what_makes_a_plan_invalid(self):
        many = [worker(f"w{i}", [f"m{i}"]) for i in range(5)]
        cases = {
            "five workers": plan(*many),
            "one worker for a planner": plan(worker("a", ["x"])),
            "no check": plan(*FOUR, checks=[]),
            "no write set": plan(worker("a", []), worker("b", ["y"])),
            "a path that leaves": plan(worker("a", ["../out"]), worker("b", ["y"])),
            "an absolute path": plan(worker("a", ["/etc"]), worker("b", ["y"])),
            "overlapping write sets, no chain": plan(worker("a", ["src"]), worker("b", ["src/sub"])),
            "the whole project and another": plan(worker("a", ["."]), worker("b", ["y"])),
            "an unknown dependency": plan(worker("a", ["x"], ["zz"]), worker("b", ["y"])),
            "a cycle": plan(worker("a", ["x"], ["b"]), worker("b", ["y"], ["a"])),
            "two workers with one id": plan(worker("a", ["x"]), worker("a", ["y"])),
            "a brief too long": plan(worker("a", ["x"], brief="x" * 4001), worker("b", ["y"])),
            "an unknown check name": plan(worker("a", ["x"], checks=("nope",)), worker("b", ["y"])),
            "a hardline check": plan(*FOUR, checks=[{"name": "bad", "command": "rm -rf /", "timeout": 5}]),
            "eleven commands": plan(*FOUR, commands=[f"echo {i}" for i in range(11)]),
            "not an object": [1, 2],
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(team.TeamError) as raised:
                team.normalise_plan(data)
            self.assertEqual(raised.exception.code, "invalid_plan", name)

    def test_overlapping_write_sets_are_allowed_along_a_chain_of_dependencies(self):
        chained = plan(worker("a", ["src"]), worker("b", ["src/sub"], ["a"]), worker("c", ["src"], ["b"]))
        self.assertEqual([w["id"] for w in team.normalise_plan(chained)["workers"]], ["a", "b", "c"])
        unordered = team.normalise_plan(plan(worker("b", ["y"], ["a"]), worker("a", ["x"])))
        order = [w["id"] for w in team._order(unordered["workers"])]
        self.assertEqual(order, ["a", "b"], "dependencies first")

    def test_the_plan_hash_is_the_hash_of_its_exact_text(self):
        good = team.normalise_plan(plan(*FOUR))
        self.assertEqual(team.plan_hash(good), hashlib.sha256(team.plan_text(good).encode("utf-8")).hexdigest())
        changed = json.loads(team.plan_text(good))
        changed["goal"] += "!"
        self.assertNotEqual(team.plan_hash(changed), team.plan_hash(good))


class Planner(TeamCase):
    def planner_says(self, *answers):
        asked = []

        def ask(node, prompt):
            asked.append(prompt)
            return answers[len(asked) - 1] if len(asked) <= len(answers) else answers[-1]

        patch = mock.patch.object(team, "ask_planner", ask)
        patch.start()
        self.addCleanup(patch.stop)
        return asked

    def test_an_invalid_answer_gets_one_retry_with_the_errors_then_the_plan_waits_for_the_person(self):
        asked = self.planner_says("not json at all", "Here: " + json.dumps(plan(*FOUR)))
        ident = self.begin()
        self.assertTrue(team.step())
        view = team.view(ident)
        self.assertEqual((view["phase"], view["state"]), ("waiting_plan", "waiting_approval"))
        self.assertEqual(len(asked), 2)
        self.assertIn("PAS VALIDE", asked[1], "the retry says what was wrong")
        self.assertEqual(len(view["plan"]["workers"]), 4)
        self.assertEqual(len(self.events(ident, "plan_invalid")), 1)
        self.assertEqual(team._find(ident).get("integration"), None, "nothing is opened before the approval")

    def test_two_invalid_answers_give_a_plan_of_one_worker_visibly(self):
        self.planner_says("nope")
        ident = self.begin()
        team.step()
        view = team.view(ident)
        self.assertEqual(view["phase"], "waiting_plan")
        self.assertEqual([w["id"] for w in view["plan"]["workers"]], ["w1"])
        self.assertEqual(len(self.events(ident, "plan_fallback")), 1)

    def test_a_field_of_the_wrong_type_is_an_invalid_plan_told_to_the_planner(self):
        for wrong in ({"depends_on": 1}, {"depends_on": "w2"}, {"checks": True}):
            with self.assertRaises(team.TeamError) as refused:
                team.normalise_plan(plan(dict(FOUR[0], **wrong), FOUR[1]))
            self.assertEqual(refused.exception.code, "invalid_plan", wrong)
        with self.assertRaises(team.TeamError):
            team.normalise_plan(plan(*FOUR, commands=3))
        asked = self.planner_says(json.dumps(plan(dict(FOUR[0], depends_on=1), FOUR[1])), json.dumps(plan(*FOUR)))
        ident = self.begin()
        team.step()
        self.assertEqual(team.view(ident)["phase"], "waiting_plan")
        self.assertIn("depends_on", asked[1], "the second try says what was wrong")

    def test_stop_while_it_plans_stops_the_planner_and_asks_nothing(self):
        ident, turns = self.begin(), []

        def turn(seat, *_args, **_options):
            presses = threading.Thread(target=team.stop, args=(ident,))
            presses.start()
            presses.join(20)
            turns.append(seat.stop.is_set())

        with mock.patch.object(team.turn_runner.Seat, "run", turn):
            team.step()
        view = team.view(ident)
        self.assertEqual(turns, [True], "the turn is told to stop, and no other one starts")
        self.assertEqual((view["state"], view["phase"]), ("cancelled", "planning"))
        self.assertEqual(self.events(ident, "plan_proposed"), [])
        self.assertEqual(team.ALIVE["planners"], {})

    def test_no_check_no_team_run(self):
        self.planner_says("nope")
        ident = self.begin(checks=[])
        team.step()
        view = team.view(ident)
        self.assertEqual(view["state"], "blocked")
        self.assertEqual(len(self.events(ident, "no_check")), 1)

    def test_the_planner_is_offered_tools_that_read_and_nothing_else(self):
        offered = set(team.PLANNER_TOOLS)
        effects = {tool_table.TABLE[n].effect for n in offered}
        self.assertLessEqual(effects, {tool_table.READ, tool_table.NOTES})
        self.assertEqual({n for n in offered if tool_table.TABLE[n].effect == tool_table.NOTES}, {"taches"})
        self.assertFalse(any(tool_table.TABLE[n].network for n in offered))
        for name in ("ecrire", "modifier", "executer", "commande_suivie", "memoriser", "mission_terminer", "web_lire"):
            self.assertNotIn(name, offered)


class Roles(TeamCase):
    def test_a_worker_cannot_delegate_plan_merge_approve_or_write_memory(self):
        tools = set(team.WORKER_TOOLS)
        for name in ("memoriser", "installer_module", "apercu_page", "voix_parler", "musique_generer", "web_chercher"):
            self.assertNotIn(name, tools)
        self.assertEqual(
            {tool_table.TABLE[n].effect for n in tools if n not in ("suivi", "taches")},
            {tool_table.READ, tool_table.FILES, tool_table.COMMAND, tool_table.CONTROL},
        )
        self.assertFalse(any(n.startswith(("team", "equipe")) for n in tools), "no team tool exists for a worker")

    def test_the_budgets_of_a_team_block_and_never_complete(self):
        names = {b.name: b.effect for b in budgets.BUDGETS if b.kind == "team"}
        self.assertEqual(names, {"hours": "block", "steps": "block", "machines": "block"})


class Run(TeamCase):
    def test_four_workers_merge_without_loss_and_the_original_waits_for_the_person(self):
        """S2-3."""
        for i in (1, 2, 3, 4):
            SCRIPT[f"w{i}"] = {f"mod{i}/new.py": f"new {i}\n", f"mod{i}/old.py": f"changed {i}\n"}
        before = self.original()
        ident = self.approved(plan(*FOUR))
        view = self.run_all(ident)
        self.assertEqual((view["phase"], view["state"]), ("waiting_merge", "waiting_approval"), view["reason"])
        self.assertEqual(self.original(), before, "the original is byte-identical until the person merges")
        self.assertEqual([log["worker"] for log in view["merge_log"]], ["w1", "w2", "w3", "w4"], "plan order")
        self.assertTrue(all(w["state"] == "completed" for w in view["workers"]))
        card = view["result"]["diff"]
        self.assertEqual(sorted(card["added"]), [f"mod{i}/new.py" for i in (1, 2, 3, 4)])
        self.assertEqual(sorted(card["changed"]), [f"mod{i}/old.py" for i in (1, 2, 3, 4)])
        self.assertEqual(card["conflicts"], [])
        self.assertTrue(all(c["ok"] for c in view["checks"]))
        answer = team.merge(ident)
        self.assertEqual(len(answer["merged"]["applied"]), 8)
        for i in (1, 2, 3, 4):
            self.assertEqual((self.folder / f"mod{i}" / "new.py").read_bytes(), f"new {i}\n".encode())
            self.assertEqual((self.folder / f"mod{i}" / "old.py").read_bytes(), f"changed {i}\n".encode())
        done = team.view(ident)
        self.assertEqual((done["phase"], done["state"]), ("done", "completed"))
        self.assertEqual(ephemeral.listing(), [], "every workspace is removed after the merge")
        self.assertEqual(self.original().keys() - before.keys(), {f"mod{i}/new.py" for i in (1, 2, 3, 4)})

    def test_approving_stores_the_exact_plan_and_its_hash_and_only_the_person_approves(self):
        ident = self.begin(plan(*FOUR))
        self.assertEqual(team.view(ident)["state"], "waiting_approval")
        self.assertEqual(team._find(ident).get("integration"), None)
        approved = team.approve_plan(ident)
        node = team._find(ident)
        self.assertEqual(approved["plan_hash"], team.plan_hash(node["plan"]))
        self.assertEqual(node["plan_text"], team.plan_text(node["plan"]))
        self.assertTrue(
            all(c["approved"] for c in node["plan"]["checks"]), "the approval covers these exact check texts"
        )
        self.assertEqual(self.events(ident, "plan_approved")[0]["hash"], approved["plan_hash"])
        with self.assertRaises(team.TeamError) as raised:
            team.approve_plan(ident)
        self.assertEqual(raised.exception.code, "wrong_phase")

    def test_a_plan_edited_by_the_person_is_what_runs_and_a_refused_command_refuses_it(self):
        ident = self.begin(plan(*FOUR))
        edited = plan(worker("only", ["mod1"]))
        refused = dict(edited, commands=["rm -rf /"])
        with self.assertRaises(team.TeamError):
            team.approve_plan(ident, refused)
        self.assertEqual(team._find(ident)["phase"], "waiting_plan", "a refused plan changes nothing")
        team.approve_plan(ident, edited)
        self.assertEqual([w["id"] for w in team.view(ident)["workers"]], ["only"])

    def test_what_is_out_of_scope_or_protected_is_held_and_never_merged(self):
        SCRIPT["w1"] = {
            "mod1/new.py": "fine\n",
            "mod2/stolen.py": "outside the write set\n",
            "AGENTS.md": "new rules\n",
            ".lutin/approvals.json": "{}",
            "check_nobad.py": "import sys\nsys.exit(0)\n",
        }
        SCRIPT["w2"] = {"mod2/new.py": "fine\n"}
        ident = self.approved(plan(*FOUR[:2]))
        view = self.run_all(ident)
        self.assertEqual(view["phase"], "waiting_merge", view["reason"])
        held = view["workers"][0]["held"]
        self.assertEqual(
            held,
            {
                "mod2/stolen.py": "out_of_scope",
                "AGENTS.md": "protected",
                ".lutin/approvals.json": "protected",
                "check_nobad.py": "protected",
            },
        )
        merged = sorted(view["result"]["diff"]["added"] + view["result"]["diff"]["changed"])
        self.assertEqual(merged, ["mod1/new.py", "mod2/new.py"])
        held_ws = view["workers"][0]["workspace"]
        report = team.merge(ident, files=["mod2/stolen.py"], worker="w1")["merged"]
        self.assertEqual(
            report["applied"], ["mod2/stolen.py"], "the person can take a held file into the integration workspace"
        )
        team.merge(ident)
        self.assertEqual((self.folder / "mod2" / "stolen.py").read_bytes(), b"outside the write set\n")
        self.assertFalse((self.folder / "AGENTS.md").exists())
        self.assertFalse((self.folder / ".lutin").exists())
        self.assertEqual((self.folder / "check_nobad.py").read_bytes(), CHECK_NOBAD.encode())
        self.assertEqual([m["id"] for m in ephemeral.listing()], [held_ws], "what is still held stays for the person")

    def test_a_failing_check_is_never_accepted_and_names_the_worker_that_broke_it(self):
        SCRIPT["w1"] = {"mod1/new.py": "fine\n"}
        SCRIPT["w2"] = {"bad.txt": "this breaks the project's own check\n"}
        two = plan(worker("w1", ["mod1"]), worker("w2", ["."], depends_on=["w1"]))
        before = self.original()
        ident = self.approved(two)
        view = self.run_all(ident)
        self.assertEqual(view["state"], "blocked")
        self.assertIn("nobad", view["reason"])
        self.assertIn("w2", view["reason"], "the worker whose merge broke the check is named")
        self.assertNotEqual(view["phase"], "waiting_merge")
        self.assertEqual(self.original(), before)
        with self.assertRaises(team.TeamError):
            team.merge(ident)
        self.assertEqual(self.events(ident, "check")[-1]["passed"], False)

    def test_a_worker_cannot_make_its_check_pass_by_editing_what_it_runs_or_by_renaming_the_rules(self):
        (self.folder / "tests").mkdir(exist_ok=True)
        (self.folder / "tests" / "test_a.py").write_bytes(b"old\n")
        (self.folder / "AGENTS.md").write_bytes(b"rules\n")
        SCRIPT["w1"] = {
            "mod1/new.py": "fine\n",
            "tests/test_a.py": "changed\n",
            "tests/test_new.py": "added\n",
            "AGENTS.md": None,
            "agents.md": "no rules\n",
        }
        checks = [{"name": "ok", "command": "python -B check_ok.py tests", "timeout": 60}]
        view = self.run_all(self.approved(plan(worker("w1", ["mod1", "tests"]), checks=checks)))
        self.assertEqual(view["phase"], "waiting_merge", view["reason"])
        held = view["workers"][0]["held"]
        self.assertEqual(
            held,
            {
                "AGENTS.md": "protected",
                "agents.md": "protected",
                "tests/test_a.py": "protected",
                "tests/test_new.py": "protected",
            },
        )
        self.assertEqual(sorted(view["result"]["diff"]["added"] + view["result"]["diff"]["changed"]), ["mod1/new.py"])

    def test_a_conflict_between_workers_is_retried_once_then_held_and_a_model_never_resolves_it(self):
        SCRIPT["w1"] = {"mod1/old.py": "first\n"}
        SCRIPT["w2"] = {"mod1/old.py": "second\n"}
        shared = plan(worker("w1", ["mod1"]), worker("w2", ["mod1"], depends_on=["w1"]))
        ident = self.approved(shared)
        # the second worker opens after the first merged: it starts from the first one's file, so its change is clean
        view = self.run_all(ident)
        self.assertEqual(view["phase"], "waiting_merge", view["reason"])
        self.assertEqual(view["result"]["diff"]["conflicts"], [])
        team.merge(ident)
        self.assertEqual((self.folder / "mod1" / "old.py").read_bytes(), b"second\n")

    def test_a_worker_that_changes_nothing_is_not_done(self):
        SCRIPT["w1"] = {}
        ident = self.approved(plan(worker("w1", ["mod1"]), worker("w2", ["mod2"])))
        view = self.run_all(ident)
        self.assertEqual(view["state"], "blocked")
        self.assertEqual(view["workers"][0]["state"], "failed")
        self.assertIn("aucun fichier", view["workers"][0]["error"])


class Protection(unittest.TestCase):
    """What a worker never changes without the person (ADR 0028): rules, instructions, and what the checks run."""

    def protected(self, path, *commands, check_files=()):
        the_plan = {
            "checks": [{"name": f"c{i}", "command": c, "timeout": 60} for i, c in enumerate(commands)],
            "check_files": list(check_files),
        }
        return team.is_protected(path, the_plan)

    def test_the_names_of_rules_and_instructions_are_protected_in_any_case_and_at_any_level(self):
        for path in (
            "AGENTS.md",
            "agents.md",
            "Claude.MD",
            "sub/AGENTS.md",
            "sub/deep/claude.md",
            ".LUTIN/approvals.json",
            ".Claude/skills/x.md",
            "pkg/.lutin/approvals.json",
            ".git/config",
            "vendor/.GIT/hooks/pre-commit",
            "AGENTS.md.",
            "AGENTS.md ",
        ):
            self.assertTrue(self.protected(path), path)
        for path in ("src/agents.py", "docs/claude.txt", "mod1/new.py", "README.md"):
            self.assertFalse(self.protected(path), path)

    def test_a_folder_a_check_names_is_protected_with_what_it_holds(self):
        for command in (
            "python -m unittest discover tests",
            "python -m unittest discover tests/",
            "python -m unittest discover ./tests",
            "python -m unittest discover -s Tests",
            "pytest tests/",
            "pytest -q .\\tests\\",
            "pytest --rootdir=tests",
            'pytest "tests"',
        ):
            for path in ("tests/test_a.py", "tests/sub/test_b.py", "TESTS/test_c.py", "./tests/test_d.py"):
                self.assertTrue(self.protected(path, command), (command, path))
            self.assertFalse(self.protected("tests_extra/x.py", command), command)
            self.assertFalse(self.protected("src/tests/x.py", command), "only that folder, not any folder of that name")

    def test_the_script_a_check_runs_and_the_files_it_names_are_protected(self):
        for command, path in (
            ("./run.sh", "run.sh"),
            ("run.sh", "RUN.sh"),
            ("sh run.sh", "run.sh"),
            ("python x.py", "x.py"),
            ("python -B ./scripts/check.py --fast", "scripts/check.py"),
            ("pytest tests/test_a.py::test_one", "tests/test_a.py"),
            ("pytest tests/test_a.py::test_one", "TESTS/test_a.py"),
        ):
            self.assertTrue(self.protected(path, command), (command, path))
        self.assertFalse(self.protected("mod1/new.py", "./run.sh", "python x.py"))
        self.assertFalse(
            self.protected("mod1/new.py", "python -m pytest ."), "the whole project is not a file to protect"
        )
        self.assertTrue(self.protected("Fixtures/data.json", check_files=["./fixtures"]))
        self.assertTrue(self.protected("fixtures/a/b.json", check_files=["fixtures/"]))
        self.assertFalse(self.protected("fixtures2/a.json", check_files=["fixtures"]))


class Failures(TeamCase):
    def test_a_worker_stopped_by_its_budget_is_tried_once_more_then_the_team_asks_no_loop(self):
        """S2-4."""
        SCRIPT["w1"] = "budget"
        ident = self.approved(plan(worker("w1", ["mod1"]), worker("w2", ["mod2"])))
        view = self.run_all(ident)
        self.assertEqual(view["state"], "blocked")
        self.assertEqual(view["workers"][0]["state"], "failed")
        self.assertEqual(view["workers"][0]["attempts"], team.MAX_ATTEMPTS, "two attempts, not more")
        self.assertEqual(len(self.events(ident, "worker_started")), 2)
        self.assertEqual(self.events(ident, "worker_failed")[0]["will_retry"], True)
        self.assertEqual(self.events(ident, "worker_failed")[1]["will_retry"], False)
        self.assertEqual(
            view["workers"][1]["state"], "pending", "the independent worker is not run past a blocked team"
        )
        self.assertFalse(team.step(), "a blocked team does not move")
        m = next(x for x in mission.read() if x["equipe"])
        self.assertEqual(mission.end_reason(m), "budget", "the team read why it ended: not a success")
        self.assertFalse(view["asks"], "no worker asks a question: the page offers no answer box")

    def test_a_partial_merge_is_said_so_throwing_the_rest_away_does_not_claim_the_project_is_untouched(self):
        SCRIPT["w1"] = {"mod1/new.py": "one\n"}
        SCRIPT["w2"] = {"mod2/new.py": "two\n"}
        ident = self.approved(plan(worker("w1", ["mod1"]), worker("w2", ["mod2"])))
        view = self.run_all(ident)
        self.assertEqual(view["phase"], "waiting_merge", view["reason"])
        self.assertFalse(view["project_changed"])
        view = team.merge(ident, files=["mod1/new.py"])["view"]
        self.assertEqual(view["phase"], "waiting_merge", "one file is left")
        self.assertTrue(view["project_changed"])

    def test_the_person_can_retry_a_failed_worker_with_a_hint_or_drop_it(self):
        SCRIPT["w1"] = "budget"
        ident = self.approved(plan(worker("w1", ["mod1"]), worker("w2", ["mod2"])))
        self.run_all(ident)
        SCRIPT["w1"] = {"mod1/new.py": "now fine\n"}
        view = team.retry(ident, "w1", "Use the old module.")
        self.assertEqual(view["state"], "running")
        view = self.run_all(ident)
        self.assertEqual(view["workers"][0]["state"], "completed", view["reason"])
        node = team._find(ident)
        self.assertIn("Use the old module.", mission.find(node["workers"]["w1"]["mission"])["cahier"])

    def test_a_spent_budget_blocks_the_team_and_never_completes_it(self):
        for i in (1, 2, 3, 4):
            SCRIPT[f"w{i}"] = {f"mod{i}/new.py": "x\n"}
        ident = self.approved(plan(*FOUR), steps=2)
        view = self.run_all(ident)
        self.assertEqual(view["state"], "blocked")
        self.assertIn("steps", view["reason"])
        self.assertNotEqual(view["state"], "completed")
        detail = self.events(ident, "budget")[0]
        self.assertEqual((detail["budget"], detail["effect"]), ("steps", "block"))
        raised = team.set_limits(ident, steps=50)
        self.assertEqual(raised["state"], "running")
        view = self.run_all(ident)
        self.assertEqual(view["phase"], "waiting_merge", view["reason"])

    def test_hours_are_a_budget_too(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1"]), worker("w2", ["mod2"])), hours=1)
        node = team._find(ident)
        team._patch(node, usage={"steps": 0, "started": 1.0})  # started long ago
        view = self.run_all(ident)
        self.assertEqual(view["state"], "blocked")
        self.assertIn("hours", view["reason"])
        self.assertFalse([w for w in view["workers"] if w.get("mission")], "a spent budget starts no new worker")

    def test_stop_stops_every_worker_merges_nothing_and_keeps_the_workspaces_until_discard(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        before = self.original()
        ident = self.approved(plan(worker("w1", ["mod1"]), worker("w2", ["mod2"])))
        team.step()  # w1's mission is created
        view = team.stop(ident)
        self.assertEqual(view["state"], "cancelled")
        self.assertTrue(all(mission.end_reason(m) == "stopped" for m in mission.read() if m["equipe"]))
        self.assertEqual(self.original(), before)
        self.assertNotEqual(ephemeral.listing(), [], "the workspaces stay for the person")
        with self.assertRaises(team.TeamError):
            team.merge(ident)
        team.discard(ident)
        self.assertEqual(ephemeral.listing(), [])
        self.assertEqual(self.original(), before)

    def test_a_mission_of_a_worker_does_not_count_for_the_person_and_the_missions_loop_skips_it(self):
        ident = self.approved(plan(worker("w1", ["mod1"]), worker("w2", ["mod2"])))
        team.step()
        (m,) = [x for x in mission.read() if x.get("equipe")]
        self.assertEqual((m["equipe"], m["parent"]), (team._find(ident)["id"], ident))
        self.assertEqual(Path(m["dossier"]), Path(ephemeral.read(m["espace"])["work"]))
        self.assertEqual(sorted(m["outils"]), sorted(team.WORKER_TOOLS))
        self.assertTrue(all(c["approved"] for c in m["controles"]))
        with mock.patch.object(mission, "advance", mock.Mock(side_effect=AssertionError("the loop must skip it"))):
            self.assertFalse(mission.one_step())
        self.assertEqual(tasks.find("mission-" + m["id"])["parent"], ident)


class Switch(TeamCase):
    def test_team_mode_is_off_by_default_and_everything_refuses_when_it_is_off(self):
        self.assertFalse(_m.settings().get("mode_equipe"))
        with mock.patch.object(team, "enabled", lambda: False):
            with self.assertRaises(team.TeamError) as raised:
                team.start("principal", "goal", plan=plan(*FOUR), checks=CHECKS)
            self.assertEqual(raised.exception.code, "team_mode_off")
            self.assertFalse(team.step())
            ident = self.begin(plan(*FOUR)) if False else None
            self.assertIsNone(ident)

    def test_one_team_at_a_time_and_a_project_must_be_one_of_the_persons(self):
        self.begin(plan(*FOUR))
        with self.assertRaises(team.TeamError) as raised:
            team.start("principal", "another", plan=plan(*FOUR), checks=CHECKS)
        self.assertEqual(raised.exception.code, "team_running")
        with self.assertRaises(team.TeamError) as raised:
            team.start("elsewhere", "x", checks=CHECKS)
        self.assertEqual(raised.exception.code, "unknown_project")

    def test_a_restart_in_the_middle_of_the_final_merge_offers_it_again_and_never_finishes_it_alone(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        SCRIPT["w2"] = {"mod2/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1"]), worker("w2", ["mod2"])))
        self.run_all(ident)
        node = team._find(ident)
        team._patch(node, phase="merging")
        self.assertEqual(team.recover(), 1)
        view = team.view(ident)
        self.assertEqual(view["phase"], "waiting_merge")
        self.assertFalse((self.folder / "mod1" / "new.py").exists(), "nothing was written by the recovery")
        team.merge(ident)
        self.assertTrue((self.folder / "mod1" / "new.py").exists())

    def until_a_worker_mission_ended(self, ident, wid="w1"):
        """Steps the team until the worker's mission ended and stops before the team has read it."""
        for _ in range(40):
            info = team._find(ident)["workers"][wid]
            m = mission.find(info["mission"]) if info["mission"] else None
            if m is not None and m["etat"] == "terminee":
                return
            self.assertTrue(team.step())
        self.fail("the mission did not end")

    def restart(self):
        """What a restart does to the team's data: the tree pauses what was running, then the team recovers."""
        task_tree.recover()
        team.recover()

    def test_a_restart_after_a_worker_mission_ended_finishes_that_worker_and_does_not_leave_it_paused(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1"])))
        self.until_a_worker_mission_ended(ident)
        row = team._find(ident)["workers"]["w1"]["node"]
        self.restart()
        self.assertEqual(task_tree.find(row)["state"], "running", "its mission ended: the node is not left paused")
        view = self.run_all(ident)
        self.assertEqual((view["phase"], view["state"]), ("waiting_merge", "waiting_approval"), view["reason"])
        self.assertEqual(view["workers"][0]["state"], "completed")
        self.assertEqual(view["result"]["diff"]["added"], ["mod1/new.py"])
        self.assertFalse((self.folder / "mod1" / "new.py").exists(), "the original waits for the person")

    def test_a_restart_after_the_worker_was_merged_but_before_it_was_marked_done_does_not_fail_it(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1"])))
        self.until_a_worker_mission_ended(ident)
        with (
            mock.patch.object(task_tree, "complete", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            team.step()  # the merge into the integration workspace happened, the worker's node is still running
        self.restart()
        view = self.run_all(ident)
        self.assertEqual((view["phase"], view["state"]), ("waiting_merge", "waiting_approval"), view["reason"])
        self.assertEqual(view["workers"][0]["state"], "completed")
        self.assertEqual(view["result"]["diff"]["added"], ["mod1/new.py"])

    def test_a_check_that_fails_at_the_final_judgement_is_not_a_dead_end(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1", "bad.txt"])))
        for _ in range(40):
            if team._find(ident)["phase"] == "judging":
                break
            self.assertTrue(team.step())
        integration = Path(ephemeral.read(team._find(ident)["integration"])["work"])
        (integration / "bad.txt").write_bytes(b"made the check fail\n")  # something the judgement finds
        team.step()
        view = team.view(ident)
        self.assertEqual((view["phase"], view["state"]), ("judging", "blocked"), view["reason"])
        SCRIPT["w1"] = {"bad.txt": None, "mod1/more.py": "y\n"}
        view = team.retry(ident, "w1", "Remove bad.txt.")
        self.assertEqual((view["phase"], view["state"]), ("working", "running"), view["reason"])
        self.assertEqual(view["workers"][0]["state"], "pending")
        view = self.run_all(ident)
        self.assertEqual((view["phase"], view["state"]), ("waiting_merge", "waiting_approval"), view["reason"])
        self.assertEqual(view["result"]["diff"]["added"], ["mod1/more.py", "mod1/new.py"])

    def test_two_threads_starting_a_team_at_once_make_only_one(self):
        barrier = threading.Barrier(2, timeout=20)
        real = team._checks

        def meeting(items):  # both calls have passed everything before this point when they leave it together
            barrier.wait()
            return real(items)

        outcomes = []

        def go():
            try:
                outcomes.append(team.start("principal", "a goal", plan=plan(worker("w1", ["mod1"])), checks=CHECKS))
            except team.TeamError as error:
                outcomes.append(error)

        with mock.patch.object(team, "_checks", meeting):
            threads = [threading.Thread(target=go) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(60)
        self.assertEqual(len(outcomes), 2)
        self.assertEqual(sorted(type(o).__name__ for o in outcomes), ["TeamError", "dict"], outcomes)
        self.assertEqual(len(team._teams()), 1)

    def test_what_the_person_changes_is_read_and_written_under_the_team_lock(self):
        ident = self.approved(plan(worker("w1", ["mod1"])))
        owned = []
        real = team._find

        def watching(value):
            owned.append(team.LOCK._is_owned())
            return real(value)

        calls = {
            "retry": lambda: team.retry(ident, "w1"),
            "drop": lambda: team.drop(ident, "w1"),
            "answer": lambda: team.answer(ident, "yes"),
            "set_limits": lambda: team.set_limits(ident, hours=2),
            "merge": lambda: team.merge(ident),
            "stop": lambda: team.stop(ident),
        }
        with mock.patch.object(team, "_find", watching):
            for name, call in calls.items():
                owned.clear()
                try:
                    call()
                except (team.TeamError, task_tree.TreeError):
                    pass
                self.assertTrue(owned and owned[0], f"{name} reads the record under the lock")

    def test_a_worker_whose_node_cannot_start_leaves_no_running_mission_behind(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1"])))
        with mock.patch.object(task_tree, "start", side_effect=task_tree.TreeError("invalid", "refused")):
            team.step()
        self.assertEqual([m for m in mission.read() if m.get("equipe") and m["etat"] == "en_cours"], [])
        self.assertEqual(team._find(ident)["workers"]["w1"]["mission"], "")

    def test_a_restart_with_a_worker_blocked_on_a_question_asks_the_person_and_does_not_stall(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1"])))
        team.step()
        info = team._find(ident)["workers"]["w1"]
        mission.modify(info["mission"], etat="bloquee", question="Which one?")
        self.restart()
        team.step()
        view = team.view(ident)
        self.assertEqual((view["state"], view["reason"]), ("blocked", "Which one?"))

    def test_a_worker_question_is_offered_to_the_person_and_the_answer_reaches_it(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1"])))
        self.assertFalse(team.view(ident)["asks"], "the plan question is not a worker's")
        team.step()
        info = team._find(ident)["workers"]["w1"]
        mission.modify(info["mission"], etat="bloquee", question="Which one?")
        self.restart()
        team.step()
        view = team.view(ident)
        self.assertEqual((view["state"], view["reason"], view["asks"]), ("blocked", "Which one?", True))
        self.assertEqual(team.answer(ident, "The first")["state"], "running")
        self.assertFalse(team.view(ident)["asks"])

    def test_a_restart_while_the_team_waits_for_the_person_starts_and_the_answer_makes_it_go_on(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1"])))
        team.step()
        mission.modify(team._find(ident)["workers"]["w1"]["mission"], etat="bloquee", question="Which one?")
        team.step()
        self.assertEqual(team.view(ident)["state"], "blocked")
        self.restart()  # raised, and Lutin could not start any more
        self.assertEqual((team.view(ident)["state"], team.view(ident)["asks"]), ("blocked", True))
        team.answer(ident, "The first")
        self.assertEqual(self.run_all(ident)["phase"], "waiting_merge")

    def test_one_damaged_team_never_keeps_lutin_from_starting(self):
        self.approved(plan(worker("w1", ["mod1"])))
        with mock.patch.object(team, "_recover_one", side_effect=KeyError("workers")):
            self.assertEqual(team.recover(), 0)

    def test_a_team_stopped_while_its_project_is_copied_leaves_no_copy(self):
        ident = self.approved(plan(worker("w1", ["mod1"])))
        before = {one["id"] for one in ephemeral.listing()}
        with mock.patch.object(team.task_tree, "start", side_effect=task_tree.TreeError("held", "stopped")):
            team.step()
        self.assertEqual({one["id"] for one in ephemeral.listing()}, before)
        self.assertEqual(team.view(ident)["state"], "blocked")

    def test_a_machine_that_stops_answering_is_an_event_and_a_notice_not_a_fallback(self):
        SCRIPT["w1"] = {"mod1/new.py": "x\n"}
        ident = self.approved(plan(worker("w1", ["mod1"]), worker("w2", ["mod2"])))
        team.step()
        mission_id = team._find(ident)["workers"]["w1"]["mission"]
        team.machine_lost_hook(mission_id)(machine="Big PC", model="m:8b", reason="unreachable")
        self.assertEqual(self.events(ident, "machine_lost")[0]["machine"], "Big PC")
        team.machine_lost_hook(mission_id)(machine="Big PC", model="m:8b", reason="unreachable")
        self.assertEqual(len(team.view(ident)["notices"]), 1, "said once")
        self.assertIn("Big PC", team.view(ident)["notices"][0])


if __name__ == "__main__":
    unittest.main()
