"""The team page of the new interface (V2 UI-004, ADR 0028), in a real Chrome, against a real server and the fake engine of tests/test_engine.py.

End to end: the tab is in the Agents screen, says that team mode is off and offers the switch to the machine itself, a plan given to the
server is shown with what the rules say of its checks, approving it starts the workers, Stop and Throw away each ask a second click, and the
page loads under its content security policy without a violation. The loop that moves a run is not started: the run stays where the test put it.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import base64
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine and a server at the " this machine " level (imported as a module: its tests do not run here)

import cdp  # noqa: E402
from lutin import ephemeral, external_agents, task_tree, tasks, team, web_app  # noqa: E402
from test_web_app_chat import CHROME, WATCH  # noqa: E402  # the browser lookup and the policy watcher of the Chat page test

CHECKS = [{"name": "ok", "command": "python -B check_ok.py", "timeout": 60}]


def worker(ident, path):
    return {
        "id": ident,
        "title": "Worker " + ident,
        "brief": "Write " + path,
        "write_set": [path],
        "read_first": [],
        "depends_on": [],
        "checks": ["ok"],
    }


PLAN = {"goal": "Two files", "workers": [worker("a", "one"), worker("b", "two")], "checks": CHECKS, "commands": []}


class TeamPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        cls.folder = tempfile.mkdtemp(prefix="lutin-team-page-")
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        Path(cls.folder, "check_ok.py").write_bytes(b"import sys\nsys.exit(0)\n")
        configuration = Path(tempfile.mkdtemp(prefix="lutin-team-page-config-"))
        cls.addClassCleanup(shutil.rmtree, configuration, True)
        (configuration / "config.json").write_bytes(
            json.dumps({"emplacements": {"travail": cls.folder}}).encode("utf-8")
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(configuration / "config.json")})
        environment.start()
        cls.addClassCleanup(environment.stop)
        loop = mock.patch.object(team, "ensure_loop", lambda: None)
        loop.start()
        cls.addClassCleanup(loop.stop)
        for kind in (*task_tree.NODE_KINDS, "mission"):
            tasks.save(kind, [])
        cls.addClassCleanup(lambda: [tasks.save(kind, []) for kind in (*task_tree.NODE_KINDS, "mission")])
        cls.addClassCleanup(lambda: T.appel("PATCH", "/settings/tool-safety", {"team_mode": False}))
        cls.addClassCleanup(lambda: [ephemeral.destroy(m["id"]) for m in ephemeral.listing()])
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1280,900")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)
        cls.page.aller(T.BASE + "/app/#/agents/team")
        cls.page.attendre("!!document.querySelector('.team')")
        cls.project = T.appel("POST", "/projects", {"path": cls.folder, "name": "Team folder"}, attendu=201)[
            "projects"
        ][-1]["id"]

    def eventually(self, check, what, seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail("never true within %s s: %s" % (seconds, what))

    def button(self, label):
        """A JavaScript expression giving the enabled button of the team page with this text."""
        return (
            "[...document.querySelectorAll('.team button')].find(b => b.innerText.trim() === %s && !b.disabled)"
            % json.dumps(label)
        )

    def press(self, label):
        self.page.attendre("!!(%s)" % self.button(label))
        self.page.evaluer("(%s).click()" % self.button(label))

    def text(self):
        return self.page.evaluer("document.querySelector('.team').innerText")

    def test_1_the_tab_says_team_mode_is_off_and_the_machine_itself_turns_it_on(self):
        p = self.page
        self.assertEqual(
            p.evaluer("document.querySelector('nav a[aria-current=page]').getAttribute('href')"), "#/agents"
        )
        p.attendre("document.querySelector('.team').innerText.includes('désactivé')")
        self.assertIn("Mode équipe", self.text())
        self.assertFalse(
            p.evaluer("!!document.querySelector('.team form.start')"), "nothing can be started while it is off"
        )
        self.press("Activer le mode équipe")
        p.attendre("!!document.querySelector('.team form.start')")
        self.assertIn("Aucune équipe pour l'instant", self.text())
        self.assertEqual(T.appel("GET", "/team")["teams"], [])
        self.assertEqual(
            p.evaluer("window.__violations"), [], "the content security policy blocked something the page needs"
        )
        self.assertEqual(p.erreurs, [])

    def test_2_a_plan_is_approved_its_workers_start_and_stop_and_discard_ask_twice(self):
        p = self.page
        started = T.appel(
            "POST", "/team", {"project": self.project, "goal": "Two files", "plan": PLAN, "checks": CHECKS}, attendu=201
        )
        p.aller(T.BASE + "/app/?again=1#/agents/team")  # another address: the page is read anew, not just moved
        p.attendre("!!document.querySelector('.team .card')")
        self.assertFalse(
            p.evaluer("!!document.querySelector('.team form.start')"), "one run at a time: no new start while one waits"
        )
        text = self.text()
        self.assertIn("Plan à approuver", text)
        self.assertIn("python -B check_ok.py", text, "the exact command the approval covers is shown")
        self.assertIn("Attend ta décision", text)
        held, go, real = threading.Event(), threading.Event(), team.approve_plan
        self.addCleanup(go.set)

        def slow(*args):
            held.set()
            go.wait(20)
            return real(*args)

        with mock.patch.object(team, "approve_plan", slow):
            self.press("Approuver le plan")
            self.assertTrue(held.wait(20), "the approval reached the server")
            self.assertIn("Lutin prépare l'espace de travail", self.text(), "a big project takes a while to copy")
            self.assertNotIn("Attend ta décision", self.text())
            go.set()
        # git makes the workspace: a second alone, fifteen on a busy machine (the page says that it is being prepared)
        self.eventually(
            lambda: T.appel("GET", "/team/" + started["id"])["phase"] == "working", "the plan is approved", seconds=60
        )
        p.attendre("document.querySelector('.team .card').innerText.includes('Au travail')")
        self.assertEqual(p.evaluer("document.querySelectorAll('.team .workers > li').length"), 2)
        self.assertEqual(p.evaluer("document.querySelectorAll('.team .card .flow').length"), 1, "the graph of the team")
        self.assertIn("Worker a", self.text())
        # the budget of a running run can be raised from the page (POST /team/{id}/limits had no caller before)
        self.press("Changer le budget")
        p.attendre("!!document.querySelector('.team form.budget')")
        self.assertEqual(p.evaluer("document.querySelectorAll('.team form.budget input')[1].value"), "300")
        p.evaluer(
            "(() => { const box = document.querySelectorAll('.team form.budget input')[1]; box.value = '450';"
            " box.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        self.press("Appliquer le budget")
        self.eventually(
            lambda: T.appel("GET", "/team/" + started["id"])["limits"]["steps"] == 450, "the new budget is saved"
        )
        p.attendre("!document.querySelector('.team form.budget')")
        p.attendre("document.querySelector('.team .card').innerText.includes('sur 450')")
        self.press("Arrêter")
        p.attendre("!!(%s)" % self.button("Oui, arrêter"))
        self.assertEqual(T.appel("GET", "/team/" + started["id"])["state"], "running", "the first click only asks")
        self.press("Oui, arrêter")
        self.eventually(lambda: T.appel("GET", "/team/" + started["id"])["state"] == "cancelled", "the run is stopped")
        self.press("Jeter")
        p.attendre("!!(%s)" % self.button("Oui, jeter"))
        self.assertNotEqual(
            ephemeral.listing(), [], "the first click only asks: the integration workspace is still there"
        )
        self.press("Oui, jeter")
        self.eventually(lambda: ephemeral.listing() == [], "the workspaces are removed")
        self.assertEqual(
            [t["state"] for t in T.appel("GET", "/team")["teams"]],
            ["cancelled"],
            "the run stays listed, with its history",
        )
        p.attendre("!!document.querySelector('.team form.start')")  # nothing is running any more: a new run may start
        self.assertFalse(Path(self.folder, "one").exists())
        # several agents at once: what this machine holds is said before anything starts
        p.evaluer("document.querySelectorAll('.howmany input')[2].click()")
        p.attendre("document.querySelector('.team form.start').innerText.includes('sur 3')")
        # the profiles of the agents: read, and one of the person's own written then removed
        self.press("Profils des agents")
        p.attendre("document.querySelector('.team').innerText.includes('Relecture')")
        self.assertGreaterEqual(p.evaluer("document.querySelectorAll('.profiles li').length"), 7)
        self.assertEqual(p.evaluer("window.__violations"), [])
        self.assertEqual(p.erreurs, [])

    def picture(self, name, selector):
        if not (folder := os.environ.get("LUTIN_SCREENSHOTS")):
            return
        for theme in ("dark", "light"):
            self.page.evaluer("document.documentElement.dataset.theme = '%s'" % theme)
            self.page.evaluer("document.querySelector('%s').scrollIntoView({block: 'start'})" % selector)
            time.sleep(0.5)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(folder, "%s-%s.png" % (name, theme)).write_bytes(base64.b64decode(data))

    def test_3_an_agent_works_with_the_program_of_another_maker_and_does_a_run_alone(self):
        def program(ident, name, **more):
            shown = {"id": ident, "name": name, "page": "https://example.com/" + ident, "installed": True}
            return {**shown, "version": "1.2.3", "key": True, "provider": "", "local": False, "models": [], **more}

        shown = [
            program("aider", "Aider", local=True, key=False, installed=False, version=""),
            program("claude", "Claude Code", provider="anthropic", models=["some-model"]),
            program("codex", "Codex", provider="openai", key=False),
        ]
        patch = mock.patch.object(external_agents, "listing", lambda: shown)
        patch.start()
        self.addCleanup(patch.stop)
        T.appel("PATCH", "/settings/tool-safety", {"team_mode": True})
        p = self.page
        p.aller(T.BASE + "/app/?programs=1#/agents/team")
        self.press("Profils des agents")
        p.attendre("document.querySelectorAll('.team [data-program]').length === 3")
        card = "document.querySelector('.team [data-program=%s]').innerText"
        self.assertIn("Comment l'installer", p.evaluer(card % "aider"))
        self.assertIn("jamais ton abonnement", p.evaluer(card % "claude"))
        self.assertIn("Ajouter sa clé", p.evaluer(card % "codex"))
        self.picture("programs", ".team [data-program=aider]")
        p.evaluer("document.querySelector('.team [data-program=claude] button').click()")
        p.attendre("!!document.querySelector('.team .edit, .team form input[type=number]')")
        self.assertIn("ne peut rien y masquer", self.text())
        self.picture("program-form", ".team .note")
        self.press("Enregistrer le profil")
        self.eventually(
            lambda: any(one["program"] == "claude" for one in T.appel("GET", "/agent-profiles")["profiles"]), "saved"
        )
        saved = next(one for one in T.appel("GET", "/agent-profiles")["profiles"] if one["program"] == "claude")
        self.assertEqual((saved["name"], saved["budget"]), ("Claude Code", 1.0))
        # the words waited for next are also those of a field of the open form: the list read again is the real sign
        p.attendre(
            "[...document.querySelectorAll('.team form.start option')].some(o => o.value === %s)"
            % json.dumps(saved["id"])
        )
        p.attendre("document.querySelector('.team').innerText.includes('au plus par passage')")
        # this agent alone: no planner, one plan to approve, which says what leaves and what it may cost
        p.evaluer(
            "(() => { const set = (at, value, kind) => { at.value = value;"
            " at.dispatchEvent(new Event(kind, {bubbles: true})); };"
            " const form = document.querySelector('.team form.start');"
            " const who = [...form.querySelectorAll('select')].find(s => [...s.options].some(o => o.value === %s));"
            " set(who, %s, 'change'); const areas = form.querySelectorAll('textarea');"
            " set(areas[0], 'Add one file', 'input'); set(areas[1], 'ok: python -B check_ok.py', 'input'); })()"
            % (json.dumps(saved["id"]), json.dumps(saved["id"]))
        )
        p.attendre("!document.querySelector('.team form.start .howmany')")
        self.picture("alone", ".team form.start")
        p.evaluer("document.querySelector('.team form.start').requestSubmit()")
        p.attendre("document.querySelector('.team').innerText.includes('enverra la copie du projet')")
        run = next(t for t in T.appel("GET", "/team")["teams"] if t["goal"] == "Add one file")
        self.assertEqual([(w["profile"], w["program"]) for w in run["workers"]], [(saved["id"], "claude")])
        self.picture("alone-plan", ".team .card")
        T.appel("POST", "/team/%s/stop" % run["id"], {})
        T.appel("DELETE", "/agent-profiles/" + saved["id"])
        self.assertEqual(p.evaluer("window.__violations"), [])
        self.assertEqual(p.erreurs, [])


if __name__ == "__main__":
    unittest.main()
