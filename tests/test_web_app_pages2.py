"""The second batch of pages of the new interface, in a real Chrome, against a real server (the harness of tests/test_web_app_chat.py):
the structured plan card of a conversation (RUNTIME-006), the goals page (RUNTIME-014), the task tree of the task centre (RUNTIME-007), the
heartbeats panel of a conversation (RUNTIME-021), and the skills and learning and automation centres (UI-003, UI-007).

Each test reads live data from the routes and checks what is drawn, what the server kept, and axe-core on the page. Skipped without a build
of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

T, js = W.T, W.js
AXE = W.AXE

from lutin import progress_sheet  # noqa: E402


class Pages2(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    eventually = W.Chat.eventually
    press = W.Chat.press
    axe_violations = W.Chat.axe_violations
    axe = W.Chat.axe

    def conversation(self):
        """A stored conversation with two messages (an empty one is not opened by the page)."""
        c = T.A.conv_new()
        c["titre"] = "Rapport"
        c["messages"] = [
            {"role": "user", "content": "Prépare le rapport."},
            {"role": "assistant", "content": "D'accord, je commence."},
        ]
        T.A.conv_write(c)
        self.addCleanup(lambda: (progress_sheet.delete(c["id"]), T.A.conv_delete(c["id"])))
        return c["id"]

    def visit(self, address, ready):
        p = self.page
        p.aller(T.BASE + "/app/" + address)
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && (%s)" % ready, 10)

    def test_1_the_structured_plan_of_a_conversation_is_read_ticked_and_edited(self):
        """RUNTIME-006: the plan of the progress sheet is drawn in the conversation, a step is ticked from the page and the sheet keeps it,
        the parts are edited, and nothing is drawn for a conversation without a plan."""
        p = self.page
        identifier = self.conversation()
        self.visit("#/chat/" + identifier, "!!document.querySelector('#message')")
        self.assertFalse(p.evaluer("!!document.querySelector('.splan')"), "a conversation without a plan draws no card")
        progress_sheet.set_structure(
            identifier,
            {
                "goal": ["Ship the report"],
                "constraints": ["No network"],
                "budgets": ["2 hours"],
                "steps": ["Read the data", "Write the report"],
                "criteria": ["The totals match"],
                "deliverables": ["report.md"],
            },
        )
        self.visit("#/chat/" + identifier, "!!document.querySelector('.dock .progress')")
        self.press("document.querySelector('.tools-button')")
        self.press("document.querySelector('#tools-tab-follow')")
        p.attendre("!!document.querySelector('.splan')")
        said = p.evaluer("document.querySelector('.splan').innerText")
        for text in (
            "Ship the report",
            "No network",
            "2 hours",
            "Read the data",
            "The totals match",
            "report.md",
            "0/2 étapes faites",
        ):
            self.assertIn(text, said)
        if W.AXE.is_file():
            self.axe("on the structured plan")
        box = "[...document.querySelectorAll('.splan .items li')].find(l => l.innerText.includes('Read the data')).querySelector('input')"
        self.press(box)
        self.eventually(
            lambda: progress_sheet.structure(progress_sheet.read(identifier))["steps"][0]["state"] == "done",
            "the step is ticked in the sheet",
        )
        p.attendre("document.querySelector('.splan .head').innerText.includes('1/2 étapes faites')")
        self.assertIn(
            "fait", p.evaluer("document.querySelector('.splan .items li').innerText"), "the state is said in words"
        )
        # drop a step, then edit the parts
        drop = "[...document.querySelectorAll('.splan .items li')].find(l => l.innerText.includes('Write the report')).querySelector('button')"
        self.press(drop)
        self.eventually(
            lambda: progress_sheet.structure(progress_sheet.read(identifier))["steps"][1]["state"] == "dropped",
            "the step is dropped in the sheet",
        )
        self.press("[...document.querySelectorAll('.splan button')].find(b => b.innerText === 'Modifier le plan')")
        p.attendre("!!document.querySelector('.splan textarea')")
        p.evaluer(
            "(() => { const box = document.querySelectorAll('.splan textarea')[1]; box.value = 'No network\\nNo new tool';"
            " box.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        if W.AXE.is_file():
            self.axe("on the form of the structured plan")
        self.press("[...document.querySelectorAll('.splan button')].find(b => b.innerText === 'Enregistrer le plan')")
        p.attendre("document.querySelector('.splan')?.innerText.includes('No new tool')")
        self.assertEqual(
            progress_sheet.structure(progress_sheet.read(identifier))["constraints"], ["No network", "No new tool"]
        )
        self.assertEqual(
            progress_sheet.structure(progress_sheet.read(identifier))["steps"][0]["state"],
            "done",
            "an unchanged part keeps its marks",
        )
        self.assertEqual(p.erreurs, [])
        self.assertEqual(p.evaluer("window.__violations"), [])
        p.evaluer("location.hash = '#/chat'")

    def project_id(self):
        """The id of a usable working folder: a temporary configuration names the folder of the test server as the current one."""
        configuration = Path(tempfile.mkdtemp(prefix="lutin-pages2-config-"))
        self.addCleanup(shutil.rmtree, configuration, True)
        (configuration / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(T.A.ROOT)}}), encoding="utf-8"
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(configuration / "config.json")})
        environment.start()
        self.addCleanup(environment.stop)
        listed = T.appel("GET", "/projects")
        return next(entry["id"] for entry in listed["projects"] if entry["usable"])

    def fill(self, selector, value):
        self.page.evaluer(
            "(() => { const box = document.querySelector(%s); box.value = %s; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % (js(selector), js(value))
        )

    def click_text(self, scope, text, tag="button"):
        """Click the control of `scope` whose text starts with `text` once it is enabled."""
        self.press(
            "[...document.querySelectorAll(%s)].find(b => b.innerText.startsWith(%s))"
            % (js(scope + " " + tag), js(text))
        )

    def test_2_the_goals_page_creates_a_goal_and_steers_it(self):
        """RUNTIME-014: goals are listed with state, criteria, journal, evidence and budget; a goal is created from the page (criteria
        required), paused, continued with more budget, accepted or cancelled after a second click, and the server keeps each step."""
        from lutin import goals, task_tree, tasks

        p = self.page
        for kind in ("task", "goal"):
            tasks.save(kind, [])
            self.addCleanup(tasks.save, kind, [])
        project = self.project_id()
        self.visit("#/agents/goals", "!!document.querySelector('.goals')")
        p.attendre("!!document.querySelector('.goals .goals-empty')")
        if W.AXE.is_file():
            self.axe("on the goals page, empty")
        # create from the page: nothing is sent without a criterion
        p.evaluer("document.querySelector('.goals .guide .button.primary').click()")
        p.attendre("document.querySelector('.goals details.newform').open")
        p.attendre("!!document.querySelector('#goal-goal')")
        self.fill("#goal-goal", "Summarise the notes")
        self.assertTrue(
            p.evaluer("document.querySelector('.goals form.add button[type=submit]').disabled"), "no criterion, no goal"
        )
        self.fill("#goal-criteria", "1. A summary exists\n2. It is under a page")
        self.fill("#goal-title", "Notes")
        p.evaluer(
            "(() => { const s = document.querySelector('#goal-project'); s.value = %s; s.dispatchEvent(new Event('change', {bubbles: true})); })()"
            % js(project)
        )
        self.click_text(".goals form.add", "Lancer l'objectif")
        p.attendre("document.querySelectorAll('.goals .cards .card').length === 1")
        (goal,) = T.appel("GET", "/goals")["goals"]
        self.assertEqual(
            (
                goal["title"],
                goal["criteria"],
                goal["autonomous"],
                goal["state"],
                goal["budget"],
                goal["workspace"],
            ),
            (
                "Notes",
                ["A summary exists", "It is under a page"],
                False,
                "pending",
                {"hours": 8, "cycles": 30},
                project,
            ),
        )
        said = p.evaluer("document.querySelector('.goals .card').innerText")
        for text in (
            "Notes",
            "en attente de départ",
            "lecture seule",
            "A summary exists",
            "0 cycle sur 30",
            "Preuves gardées : 0",
        ):
            self.assertIn(text, said)
        # a verdict journal and a question, read from the stored goal
        task_tree.patch(
            goal["id"],
            journal=[
                {"cycle": 1, "verdict": "CONTINUE", "reason": "No summary yet", "time": "2026-12-05T10:00:00"},
                {
                    "cycle": 2,
                    "verdict": "NEEDS_REVIEW",
                    "reason": "The judge could not read the file",
                    "time": "2026-12-05T11:00:00",
                    "claimed": "DONE",
                },
            ],
            verdict="NEEDS_REVIEW",
            cycles=2,
            evidence=[{"id": 1}],
        )
        p.attendre("document.querySelector('.goals .card').innerText.includes('à revoir par toi')", 20)
        p.evaluer("document.querySelector('.goals .card summary').click()")
        said = p.evaluer("document.querySelector('.goals .card').innerText")
        for text in (
            "Cycle 2",
            "The judge could not read the file",
            "Le modèle disait que c'était fini",
            "Cycle 1",
            "No summary yet",
            "Preuves gardées : 1",
        ):
            self.assertIn(text, said)
        if W.AXE.is_file():
            self.axe("on the goals page with a goal and its journal")
        # pause, then continue with more budget
        self.click_text(".goals .card", "Mettre en pause")
        self.eventually(lambda: T.appel("GET", "/goals")["goals"][0]["state"] == "paused", "the goal is paused")
        p.attendre("document.querySelector('.goals .card').innerText.includes('en pause')", 20)
        self.click_text(".goals .card", "Continuer")
        p.attendre("!!document.querySelector('.goals .ask textarea')")
        self.fill(".goals .ask textarea", "Use the short notes")
        p.evaluer(
            "(() => { const [h, c] = document.querySelectorAll('.goals .ask input[type=number]'); h.value = '2'; h.dispatchEvent(new Event('input', {bubbles: true})); c.value = '10'; c.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        if W.AXE.is_file():
            self.axe("on the form to continue a goal")
        self.click_text(".goals .ask", "Continuer")
        self.eventually(
            lambda: T.appel("GET", "/goals")["goals"][0]["budget"] == {"hours": 10, "cycles": 40}, "the budget grew"
        )
        self.assertEqual(goals.find(goal["id"])["note"], "Use the short notes")
        # cancel needs a second click
        self.click_text(".goals .card", "Annuler l'objectif")
        p.attendre("!!document.querySelector('.goals .ask .danger')")
        self.assertNotEqual(
            T.appel("GET", "/goals")["goals"][0]["state"], "cancelled", "one click asks, it does not cancel"
        )
        self.click_text(".goals .ask", "Oui, l'annuler")
        self.eventually(lambda: T.appel("GET", "/goals")["goals"][0]["state"] == "cancelled", "the goal is cancelled")
        p.attendre("document.querySelector('.goals .card').innerText.includes('annulé')", 20)
        self.assertFalse(
            p.evaluer(
                "!![...document.querySelectorAll('.goals .card button')].find(b => b.innerText.startsWith('Annuler'))"
            ),
            "nothing to do on a finished goal",
        )
        self.assertEqual(p.erreurs, [])
        self.assertEqual(p.evaluer("window.__violations"), [])
        p.evaluer("location.hash = '#/chat'")

    def test_3_the_task_tree_of_the_task_centre_shows_nodes_dependencies_attempts_and_history(self):
        """RUNTIME-007: the nodes of the tree are nested under their parent in the task centre, each with its state in words, its attempts
        against its budget, what it waits for, and its history read when it is opened."""
        from lutin import tasks

        p = self.page
        for kind in ("task", "goal"):
            tasks.save(kind, [])
            self.addCleanup(tasks.save, kind, [])
        self.visit("#/agents/overview", "!!document.querySelector('.centre .start')")
        p.attendre("document.querySelector('.centre .empty')?.innerText === 'Rien ne tourne en ce moment.'")
        self.assertFalse(p.evaluer("!!document.querySelector('.ttree')"), "an empty tree takes no place")
        root = T.appel("POST", "/task-tree", {"title": "Release"}, attendu=201)
        build = T.appel(
            "POST", "/task-tree", {"title": "Build", "parent": root["id"], "budget": {"attempts": 3}}, attendu=201
        )
        T.appel("POST", "/task-tree", {"title": "Test", "parent": root["id"], "depends": [build["id"]]}, attendu=201)
        T.appel("POST", "/task-tree/%s/state" % build["id"], {"state": "running"})
        T.appel("POST", "/task-tree/%s/fail" % build["id"], {"error": "compile error"})
        p.attendre("document.querySelectorAll('.ttree .node').length === 3", 20)
        nodes = "[...document.querySelectorAll('.ttree .node')]"
        said = p.evaluer("document.querySelector('.ttree').innerText")
        for text in (
            "3 dans l'arbre, 1 au travail",
            "nouvel essai",
            "Essais : 1 sur 3",
            "attend une autre tâche",
            "Attend : Build",
        ):
            self.assertIn(text, said)
        self.assertEqual(
            p.evaluer("document.querySelector('.ttree .root > .node > .tree').children.length"),
            2,
            "the two tasks are under Release",
        )
        self.assertEqual(
            p.evaluer("document.querySelector('.ttree .root').children.length"), 1, "one root: the others are nested"
        )
        if W.AXE.is_file():
            self.axe("on the task tree")
        p.evaluer(
            "%s.find(n => n.querySelector('strong').innerText === 'Build').querySelector('summary').click()" % nodes
        )
        p.attendre(
            "!!%s.find(n => n.querySelector('strong').innerText === 'Build').querySelector('.events li')" % nodes
        )
        history = p.evaluer(
            "%s.find(n => n.querySelector('strong').innerText === 'Build').querySelector('.events').innerText" % nodes
        )
        for text in (
            "créé",
            "essai 1 sur 3 commencé",
            "essai 1 sur 3 échoué : compile error",
            "au travail → nouvel essai",
        ):
            self.assertIn(text, history)
        if W.AXE.is_file():
            self.axe("on the task tree with a history open")
        self.assertEqual(p.erreurs, [])
        self.assertEqual(p.evaluer("window.__violations"), [])
        p.evaluer("location.hash = '#/chat'")

    def test_4_the_heartbeat_panel_creates_it_off_turns_it_on_and_shows_the_missed_ticks(self):
        """RUNTIME-021: in the tools of a conversation, a heartbeat is created turned off, turned on and changed by a session with the right,
        and its history says how many missed ticks each line stands for. Nothing runs here: the beats are written by the test."""
        from lutin import heartbeats, tasks

        p = self.page
        tasks.save("heartbeat", [])
        self.addCleanup(tasks.save, "heartbeat", [])
        identifier = self.conversation()
        self.visit("#/chat/" + identifier, "!!document.querySelector('.tools-button')")
        p.evaluer("document.querySelector('.tools-button').click()")
        self.press("document.querySelector('#tools-tab-follow')")
        p.attendre("!!document.querySelector('.heartbeat')")
        p.attendre("document.querySelector('.heartbeat').innerText.includes('pas de vérification périodique')")
        self.assertIn("Désactivée par défaut", p.evaluer("document.querySelector('.heartbeat').innerText"))
        if W.AXE.is_file():
            self.axe("on the heartbeat panel, without a heartbeat")
        self.assertTrue(
            p.evaluer(
                "!document.querySelector('#hb-every').disabled && document.querySelector('#hb-every').value === '30'"
            ),
            "the period starts at 30 minutes",
        )
        self.fill("#hb-checklist", "Check the open request")
        self.click_text(".heartbeat form", "Le créer, désactivé")
        p.attendre("document.querySelector('.heartbeat .tag')?.innerText === 'Désactivé'")
        (made,) = T.appel("GET", "/heartbeats")["heartbeats"]
        self.assertEqual(
            (
                made["conversation"],
                made["enabled"],
                made["state"],
                made["every_minutes"],
                made["idle_minutes"],
                made["checklist"],
            ),
            (identifier, False, "paused", 30, 10, "Check the open request"),
            "created off",
        )
        self.assertIn("Jamais vérifié", p.evaluer("document.querySelector('.heartbeat').innerText"))
        # the history of a heartbeat that ticked: one line folds two missed ticks
        record = heartbeats.find(made["id"])
        record["history"] = [
            {"time": "2026-12-05T10:00:00", "outcome": "ok", "missed": 0},
            {"time": "2026-12-05T11:30:00", "outcome": "attention", "missed": 2, "text": "The invoice is due tomorrow"},
        ]
        record["last_run"], record["last_outcome"], record["runs"] = 1796000000, "attention", 2
        items = heartbeats.read()
        items[0] = record
        heartbeats._write(items)
        # turn on, from the page
        self.click_text(".heartbeat", "Activer")
        self.eventually(
            lambda: T.appel("GET", "/heartbeats")["heartbeats"][0]["enabled"] is True, "the heartbeat is on"
        )
        p.attendre("document.querySelector('.heartbeat .tag')?.innerText.startsWith('Activé')")
        p.evaluer("document.querySelector('.heartbeat summary').click()")
        said = p.evaluer("document.querySelector('.heartbeat').innerText")
        for text in (
            "Prochaine vérification",
            "demande ton attention",
            "2 manqués, regroupés dans celle-ci",
            "The invoice is due tomorrow",
            "rien à signaler",
        ):
            self.assertIn(text, said)
        if W.AXE.is_file():
            self.axe("on the heartbeat panel, on, with its history")
        # change the period, then delete after a second step
        self.click_text(".heartbeat", "Modifier")
        p.attendre("!!document.querySelector('#hb-every')")
        self.fill("#hb-every", "45")
        if W.AXE.is_file():
            self.axe("on the form of the heartbeat")
        self.click_text(".heartbeat form", "Enregistrer")
        self.eventually(
            lambda: T.appel("GET", "/heartbeats")["heartbeats"][0]["every_minutes"] == 45, "the period is kept"
        )
        p.attendre("document.querySelector('.heartbeat').innerText.includes('Toutes les 45 min')")
        self.click_text(".heartbeat", "Supprimer la vérification")
        p.attendre("!!document.querySelector('.heartbeat .danger:not(.quiet)')")
        self.assertEqual(len(T.appel("GET", "/heartbeats")["heartbeats"]), 1, "one click asks, it does not delete")
        self.click_text(".heartbeat", "Oui, le supprimer")
        self.eventually(lambda: T.appel("GET", "/heartbeats")["heartbeats"] == [], "the heartbeat is deleted")
        p.attendre("document.querySelector('.heartbeat').innerText.includes('pas de vérification périodique')")
        self.assertEqual(p.erreurs, [])
        self.assertEqual(p.evaluer("window.__violations"), [])
        p.evaluer("location.hash = '#/chat'")

    def test_5_the_skills_and_learning_centre_gathers_the_figures_and_leads_to_their_place(self):
        """UI-003: in Memory > Learning, live figures of the skills, the proposals about skills (new, merge, archive), the archive,
        the skills from others and the evaluation exports; each one leads to the place that handles it. Nothing is decided there."""
        from lutin import proposals

        p = self.page
        for name in ("alpha.md", "beta.md"):
            T.appel("POST", "/skills", {"name": name, "text": "# " + name}, attendu=201)
            self.addCleanup(lambda name=name: T.appel("DELETE", "/skills/" + name))
        T.appel("POST", "/skills/alpha.md/lock", {"locked": True})
        made = [
            proposals.propose("skill_new", {"skill": "skills/draft.md"}, {"skill_text": "# Draft"}),
            proposals.propose("skill_archive", {"skill": "skills/beta.md"}, {}),
        ]
        self.addCleanup(lambda: [T.appel("POST", "/proposals/%s/refuse" % item["id"], {}) for item in made])
        self.visit("#/memory/learning", "!!document.querySelector('.centre .figures')")
        skills = T.appel("GET", "/skills")["skills"]
        kinds = "skill_new,skill_merge,skill_archive"
        waiting = T.appel("GET", "/proposals?kind=" + kinds)["proposals"]
        self.assertGreaterEqual(len(waiting), 2)
        figures = p.evaluer("[...document.querySelectorAll('.centre .figures li')].map(li => li.innerText)")
        self.assertEqual(len(figures), 5)
        self.assertTrue(figures[0].startswith(str(len(skills))), figures[0])
        self.assertIn("1 verrouillée", figures[0])
        self.assertTrue(figures[1].startswith(str(len(waiting))), figures[1])
        self.assertIn("1 nouvelle, 0 à fusionner, 1 à ranger", figures[1])
        self.assertIn("0 à valider avant usage", figures[3])
        if W.AXE.is_file():
            self.axe("on the skills and learning centre")
        self.assertTrue(
            p.evaluer("!!document.querySelector('.exports')"), "the exports are on the page of their figure"
        )
        for place, heading in (
            ("list", "skills-title"),
            ("waiting", "proposals-skills-title"),
            ("archive", "learning-title"),
            ("others", "tps-title"),
        ):
            self.visit("#/memory/learning", "!!document.querySelector('.centre .figures')")
            p.evaluer("document.querySelector('.centre a[href$=\"/skills/%s\"]').click()" % place)
            p.attendre("document.activeElement.id === '%s'" % heading)
        self.assertEqual(p.erreurs, [])
        self.assertEqual(p.evaluer("window.__violations"), [])
        p.evaluer("location.hash = '#/chat'")

    def test_6_the_automation_centre_summarises_and_makes_a_task_repeat_by_interval_cron_or_recipe(self):
        """UI-007: scheduled tasks, goals and heartbeats in one place with links; a form makes a task run every N minutes, by a cron rule or
        through a recipe, and the checks of a recipe are shown and approved before anything is created."""
        from lutin import tasks

        p = self.page
        for kind in ("task", "goal", "heartbeat"):
            tasks.save(kind, [])
            self.addCleanup(tasks.save, kind, [])
        project = self.project_id()
        recipe = {
            "name": "fix-tests",
            "title": "Réparer les tests",
            "goal": "Fais passer les tests du module {{module}}.",
            "instructions": "Lis les tests qui échouent, corrige le code.",
            "criteria": "Tous les tests passent.",
            "parameters": [{"name": "module", "type": "string", "description": "Le module"}],
            "checks": [{"name": "tests", "command": "python -m unittest", "timeout": 600}],
            "attempts": 3,
        }
        T.appel("POST", "/recipes", recipe, attendu=201)
        self.addCleanup(lambda: T.appel("DELETE", "/recipes/fix-tests"))
        self.addCleanup(
            lambda: [
                T.appel("DELETE", "/scheduled-tasks/" + task["id"])
                for task in T.appel("GET", "/scheduled-tasks")["tasks"]
            ]
        )
        goal = T.appel(
            "POST",
            "/goals",
            {"title": "Notes", "goal": "Read", "criteria": ["Read"], "project": project, "hours": 4, "cycles": 12},
            attendu=201,
        )
        conversation = self.conversation()
        T.appel("POST", "/heartbeats", {"conversation": conversation, "enabled": True}, attendu=201)
        self.visit("#/automations/automation", "!!document.querySelector('.automation .summary')")
        p.attendre(
            "document.querySelector('.automation .summary').innerText.startsWith('0 tâche planifiée active, 0 objectif au travail, 1 vérification périodique activée')"
        )
        said = p.evaluer("document.querySelector('.automation').innerText")
        for text in (
            "Notes",
            "en attente de départ",
            "0 h travaillée sur 4, 0 cycle sur 12",
            "Voir sa conversation",
        ):
            self.assertIn(text, said)
        hrefs = p.evaluer("[...document.querySelectorAll('.automation a')].map(a => a.getAttribute('href'))")
        for href in ("#/automations/tasks", "#/agents/goals", "#/chat/" + conversation):
            self.assertIn(href, hrefs)
        titles = p.evaluer("[...document.querySelectorAll('.automation .block h3')].map(h => h.innerText)")
        self.assertEqual(titles, ["Objectifs", "Vérifications périodiques"], "what is empty takes no place")
        self.assertEqual(goal["state"], "pending")
        if W.AXE.is_file():
            self.axe("on the automation centre")
        # every N minutes
        p.evaluer("document.querySelector('.automation details.new > summary').click()")
        p.attendre("!!document.querySelector('#auto-name')")
        self.fill("#auto-name", "Digest")
        self.fill("#auto-request", "Summarise the news")
        self.fill("#auto-interval", "15")
        if W.AXE.is_file():
            self.axe("on the form of a repeated task")
        self.click_text(".automation form", "Créer la tâche")
        self.eventually(lambda: len(T.appel("GET", "/scheduled-tasks")["tasks"]) == 1, "the task is created")
        (digest,) = T.appel("GET", "/scheduled-tasks")["tasks"]
        self.assertEqual(
            (digest["trigger"], digest["interval_minutes"], digest["days"], digest["missed"], digest["recipe"]),
            ("interval", 15, [], "skip", None),
        )
        p.attendre("document.querySelector('.automation .items')?.innerText.includes('Toutes les 15 minutes')", 20)
        # by cron, through a recipe: a rule with fewer than five fields keeps the button off
        p.evaluer("document.querySelector('.automation details.new').open = true")
        p.attendre("!!document.querySelector('#auto-name')")
        self.fill("#auto-name", "Nightly fix")
        self.click_text(".automation form", "Une recette", "label")
        p.attendre("!!document.querySelector('#auto-recipe')")
        self.click_text(".automation form", "Par une règle cron", "label")
        p.attendre("!!document.querySelector('#auto-cron')")
        self.fill("#auto-cron", "1 2 3")
        self.assertTrue(
            p.evaluer("document.querySelector('.automation form button[type=submit]').disabled"),
            "three fields are not a cron rule",
        )
        self.fill("#auto-cron", "30 2 * * 1-5")
        self.fill("#auto-p-module", "api")
        self.press("document.querySelector('.automation form input[aria-describedby=auto-auto-help]')")
        self.click_text(".automation form", "Plus d'options", "summary")
        p.attendre("!!document.querySelector('#auto-retries')")
        self.fill("#auto-retries", "2")
        p.evaluer(
            "(() => { const s = document.querySelector('#auto-missed'); s.value = 'once'; s.dispatchEvent(new Event('change', {bubbles: true})); })()"
        )
        self.click_text(".automation form", "Créer la tâche")
        p.attendre("!!document.querySelector('.automation .approval')")
        self.assertIn("python -m unittest", p.evaluer("document.querySelector('.automation .approval').innerText"))
        self.assertEqual(
            len(T.appel("GET", "/scheduled-tasks")["tasks"]), 1, "the checks are read before anything is created"
        )
        if W.AXE.is_file():
            self.axe("on the approval of the checks of a recipe")
        self.click_text(".automation .approval", "Approuver ces contrôles et créer la tâche")
        self.eventually(
            lambda: len(T.appel("GET", "/scheduled-tasks")["tasks"]) == 2, "the recipe task is created once approved"
        )
        nightly = next(task for task in T.appel("GET", "/scheduled-tasks")["tasks"] if task["name"] == "Nightly fix")
        self.assertEqual(
            (
                nightly["trigger"],
                nightly["cron"],
                nightly["missed"],
                nightly["retries"],
                nightly["recipe"]["name"],
                nightly["recipe"]["autonomous"],
                nightly["project"],
            ),
            ("cron", "30 2 * * 1-5", "once", 2, "fix-tests", True, project),
        )
        p.attendre("document.querySelector('.automation .items')?.innerText.includes('Règle cron : 30 2 * * 1-5')", 20)
        self.assertEqual(p.erreurs, [])
        self.assertEqual(p.evaluer("window.__violations"), [])
        p.evaluer("location.hash = '#/chat'")

    def test_7_the_tasks_tab_edits_the_timing_of_a_cron_or_interval_task(self):
        """LEARNING-010: a cron or interval task is changed from the tasks tab (its rule, its interval, the missed runs, the retries); a rule the
        server refuses is told and writes nothing, and a weekly task has no timing form."""
        from lutin import tasks

        p = self.page
        tasks.save("task", [])
        self.addCleanup(tasks.save, "task", [])
        self.addCleanup(
            lambda: [
                T.appel("DELETE", "/scheduled-tasks/" + task["id"])
                for task in T.appel("GET", "/scheduled-tasks")["tasks"]
            ]
        )
        made = T.appel(
            "POST",
            "/scheduled-tasks",
            {"name": "Rule", "request": "Look", "trigger": "cron", "cron": "30 8 * * 1-5"},
            attendu=201,
        )
        T.appel(
            "POST", "/scheduled-tasks", {"name": "Weekly", "request": "Look", "time": "08:00", "days": [1]}, attendu=201
        )
        self.visit("#/automations/tasks", "document.querySelectorAll('.tasks li').length === 2")
        said = p.evaluer("[...document.querySelectorAll('.tasks li')].map(li => li.innerText)")
        weekly = next(text for text in said if "Weekly" in text)
        self.assertNotIn("Modifier le rythme", weekly)
        self.press(
            "[...document.querySelectorAll('.tasks li')].find(li => li.innerText.includes('Rule'))"
            ".querySelector('button[aria-expanded]')"
        )
        p.attendre("!!document.querySelector('.timing')")
        self.assertEqual(p.evaluer("document.querySelector('#timing-%s-cron').value" % made["id"]), "30 8 * * 1-5")
        if W.AXE.is_file():
            self.axe("on the timing form of a cron task")
        self.fill("#timing-%s-cron" % made["id"], "1 2")
        self.assertTrue(p.evaluer("document.querySelector('.timing button[type=submit]').disabled"), "two fields")
        self.fill("#timing-%s-cron" % made["id"], "*/2 * * * *")
        self.press("document.querySelector('.timing button[type=submit]')")
        p.attendre("!!document.querySelector('.timing [role=alert]')")
        self.assertEqual(T.appel("GET", "/scheduled-tasks")["tasks"][0]["cron"], "30 8 * * 1-5", "nothing was written")
        self.fill("#timing-%s-cron" % made["id"], "0 9 * * *")
        self.fill("#timing-%s-retries" % made["id"], "2")
        p.evaluer(
            "(() => { const s = document.querySelector('#timing-%s-missed'); s.value = 'once'; "
            "s.dispatchEvent(new Event('change', {bubbles: true})); })()" % made["id"]
        )
        self.press("document.querySelector('.timing button[type=submit]')")
        self.eventually(
            lambda: (
                next(t for t in T.appel("GET", "/scheduled-tasks")["tasks"] if t["id"] == made["id"])["cron"]
                == "0 9 * * *"
            ),
            "the rule is changed",
        )
        edited = next(t for t in T.appel("GET", "/scheduled-tasks")["tasks"] if t["id"] == made["id"])
        self.assertEqual((edited["missed"], edited["retries"], edited["trigger"]), ("once", 2, "cron"))
        p.attendre("!document.querySelector('.timing')")
        p.attendre("document.querySelector('.tasks').innerText.includes('0 9 * * *')", 20)
        self.assertEqual(p.erreurs, [])
        self.assertEqual(p.evaluer("window.__violations"), [])
        p.evaluer("location.hash = '#/chat'")

    # --- The boxes that ask before something that cannot be undone: room to read, text on a few lines, the buttons below on one row. ---
    # Measured in lines (height / line height) and in rem, never in pixels of a font: CI runs on Linux and on Windows, with other fonts.

    LINES = "(el => { const r = el.getBoundingClientRect(); return Math.round(r.height / parseFloat(getComputedStyle(el).lineHeight) * 10) / 10; })"

    def viewport(self, width, height):
        """Fix the size of the page for the rest of the test (put back when it ends)."""
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=width < 600
        )
        self.addCleanup(self.page.commande, "Emulation.clearDeviceMetricsOverride")

    def conversation_with_files(self, title, names):
        """A stored conversation that created `names` (from its turn checkpoints), as in the deletion test of test_web_app_chat."""
        import hashlib

        folder = T.PROJET / "ui-derives"
        folder.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, folder, True)
        c = T.A.conv_new()
        c["titre"] = title
        c["messages"] = [{"role": "user", "content": "Write some files."}]
        T.A.conv_write(c)
        self.addCleanup(lambda: T.A.conv_delete(c["id"]) if (T.A.DATA / "conversations").exists() else None)
        files = {}
        for name in names:
            (folder / name).write_text("written", encoding="utf-8")
            files["ui-derives/" + name] = {
                "avant": False,
                "apres": hashlib.sha1((folder / name).read_bytes()).hexdigest(),
            }
        turn = "20260102-000001-dddd"
        folder_turn = T.A.DATA / "sauvegardes" / turn
        folder_turn.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, folder_turn, True)
        (folder_turn / "_tour.json").write_bytes(
            json.dumps(
                {"id": turn, "conversation": c["id"], "dossier": str(T.PROJET), "fichiers": files, "annule": False}
            ).encode("utf-8")
        )
        return c["id"]

    def open_deletion(self, title):
        p = self.page
        p.evaluer("location.hash = '#/chat'; window.__old = true; location.reload()")
        p.attendre(
            "!window.__old && [...document.querySelectorAll('.list .entry')].some(e => e.innerText.includes(%s))"
            % js(title)
        )
        W.choose_in_list(p, title, "Supprimer…")
        p.attendre("!!document.querySelector('.delete-conversation')")

    def test_9a_the_deletion_box_of_a_conversation_has_room_few_lines_and_its_buttons_on_one_row(self):
        """The box that asks before a conversation goes: wide enough (20 rem at least), its sentences on three lines at most, a long title
        on one line (cut, not wrapped), the two buttons on one row under the text, and nothing past the edge of a phone."""
        p = self.page
        title = "Rapport trimestriel sur les ventes de la région nord et ses suites à donner avant l'été"
        self.conversation_with_files(title, ["made.txt"])
        for width, height in ((1280, 800), (390, 844)):
            self.viewport(width, height)
            self.open_deletion(title)
            p.attendre("document.querySelectorAll('.delete-conversation .derived li').length === 1")
            box = "document.querySelector('.delete-conversation')"
            rem = p.evaluer("parseFloat(getComputedStyle(document.documentElement).fontSize)")
            where = "at %d px" % width
            self.assertGreaterEqual(
                p.evaluer(box + ".getBoundingClientRect().width"), 20 * rem, "the box has room " + where
            )
            for selector, most in (("h2", 3), ("#delete-text", 3), (".name", 1.2)):
                lines = p.evaluer(self.LINES + "(%s.querySelector(%s))" % (box, js(selector)))
                self.assertLessEqual(lines, most, "%s takes few lines %s" % (selector, where))
            buttons = p.evaluer(
                "[...%s.querySelectorAll('.actions .button')].map(b => Math.round(b.getBoundingClientRect().top))" % box
            )
            self.assertEqual(len(buttons), 2)
            self.assertEqual(len(set(buttons)), 1, "the buttons are on one row " + where)
            self.assertGreater(
                buttons[0],
                p.evaluer(box + ".querySelector('#delete-text').getBoundingClientRect().bottom"),
                "the buttons are below the text " + where,
            )
            edges = p.evaluer(
                "(() => { const r = %s.getBoundingClientRect(); return [r.left, r.right, innerWidth, document.documentElement.scrollWidth]; })()"
                % box
            )
            self.assertGreaterEqual(edges[0], 0, "nothing past the left edge " + where)
            self.assertLessEqual(edges[1], edges[2], "nothing past the right edge " + where)
            self.assertLessEqual(edges[3], edges[2], "the page does not scroll sideways " + where)
            p.evaluer("document.querySelector('.delete-conversation .button').click()")
            p.attendre("!document.querySelector('.delete-conversation')")
        self.assertEqual(p.erreurs, [])

    def test_9b_a_file_of_the_deletion_box_is_one_row_with_its_box_to_tick(self):
        """A file the conversation created: the tick box, the path and the size on one row, even when the path is long, never the tick box
        alone on a line with its path under it."""
        p = self.page
        long_name = "un-nom-de-fichier-assez-long-pour-voir-le-retour-a-la-ligne-dans-la-boite.md"
        self.conversation_with_files("Atelier trois", ["made.txt", long_name])
        for width, height in ((1280, 800), (390, 844)):
            self.viewport(width, height)
            self.open_deletion("Atelier trois")
            p.attendre("document.querySelectorAll('.delete-conversation input[type=checkbox]').length === 2")
            for row in range(2):
                gap = p.evaluer(
                    "(() => { const label = document.querySelectorAll('.delete-conversation li label')[%d];"
                    " const box = label.querySelector('input').getBoundingClientRect(), path = label.querySelector('code').getBoundingClientRect();"
                    " return path.top - box.top; })()" % row
                )
                self.assertLess(gap, 12, "the tick box is on the row of its path (row %d at %d px)" % (row, width))
            p.evaluer("document.querySelector('.delete-conversation .button').click()")
            p.attendre("!document.querySelector('.delete-conversation')")

    def test_9c_the_inline_question_before_deleting_is_a_box_with_its_buttons_under_the_text(self):
        """The shared « are you sure » box (frontend/src/styles/base.css, .confirm), seen on the scheduled tasks: tinted as a box, the question
        first and on three lines at most, the buttons under it on one row, and inside the screen on a phone. Both themes (contrast checked)."""
        from lutin import scheduled_tasks

        p = self.page
        self.addCleanup(lambda: [scheduled_tasks.remove(task["id"]) for task in scheduled_tasks.read()])
        scheduled_tasks.add("Morning notes", "Summarise the night", "07:45", [0, 1, 2, 3, 4])
        for width, height in ((1280, 800), (390, 844)):
            self.viewport(width, height)
            self.visit("#/automations/tasks", "!!document.querySelector('.automations .tasks .card')")
            self.press(
                "[...document.querySelectorAll('.automations .tasks .card .button')].find(b => b.innerText === 'Supprimer')"
            )
            p.attendre("!!document.querySelector('.automations .tasks .confirm')")
            box = "document.querySelector('.automations .tasks .confirm')"
            where = "at %d px" % width
            rem = p.evaluer("parseFloat(getComputedStyle(document.documentElement).fontSize)")
            self.assertGreaterEqual(p.evaluer(box + ".getBoundingClientRect().width"), 18 * rem, "room " + where)
            self.assertLessEqual(
                p.evaluer(box + ".getBoundingClientRect().width"), 40 * rem + 1, "not stretched over the row " + where
            )
            self.assertNotIn(
                p.evaluer("getComputedStyle(%s).backgroundColor" % box),
                ("rgba(0, 0, 0, 0)", "transparent"),
                "the question stands out as a box " + where,
            )
            question = p.evaluer(self.LINES + "(%s.firstElementChild)" % box)
            self.assertLessEqual(question, 3, "the question takes few lines " + where)
            buttons = p.evaluer(
                "[...%s.querySelectorAll('.button')].map(b => Math.round(b.getBoundingClientRect().top))" % box
            )
            self.assertEqual(len(set(buttons)), 1, "the buttons are on one row " + where)
            self.assertGreaterEqual(
                buttons[0],
                p.evaluer("Math.round(%s.firstElementChild.getBoundingClientRect().bottom)" % box),
                "the buttons are under the question " + where,
            )
            edges = p.evaluer(
                "(() => { const r = %s.getBoundingClientRect(); return [r.left, r.right, innerWidth, document.documentElement.scrollWidth]; })()"
                % box
            )
            self.assertGreaterEqual(edges[0], 0)
            self.assertLessEqual(edges[1], edges[2], "inside the screen " + where)
            self.assertLessEqual(edges[3], edges[2], "no sideways scroll " + where)
            if AXE.is_file():
                for theme in ("light", "dark"):
                    p.evaluer("document.documentElement.setAttribute('data-theme', %s)" % js(theme))
                    self.axe("on the confirmation box of a task (%s, %s)" % (theme, where))
                p.evaluer("document.documentElement.removeAttribute('data-theme')")
        self.assertEqual(p.erreurs, [])
        p.evaluer("location.hash = '#/chat'")


if __name__ == "__main__":
    unittest.main()
