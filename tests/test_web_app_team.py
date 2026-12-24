"""The team page of the new interface (V2 UI-004, ADR 0028), in a real Chrome, against a real server and the fake engine of tests/test_engine.py.

End to end: the tab is in the Agents screen, says that team mode is off and offers the switch to the machine itself, a plan given to the
server is shown with what the rules say of its checks, approving it starts the workers, Stop and Throw away each ask a second click, and the
page loads under its content security policy without a violation. The loop that moves a run is not started: the run stays where the test put it.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine and a server at the " this machine " level (imported as a module: its tests do not run here)

import cdp  # noqa: E402
from lutin import ephemeral, task_tree, tasks, team, web_app  # noqa: E402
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
        self.press("Approuver le plan")
        self.eventually(lambda: T.appel("GET", "/team/" + started["id"])["phase"] == "working", "the plan is approved")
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


if __name__ == "__main__":
    unittest.main()
