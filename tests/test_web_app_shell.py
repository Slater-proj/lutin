"""The shell of the interface (3.0, ADR 0052): the areas and the addresses of 2.2 that still lead to them, the project at the top, the one queue of what
waits for the person, and the bar of a phone. A real Chrome on the real server, the harness of tests/test_web_app_chat.py."""

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

from lutin import mcp, memory_store, store  # noqa: E402
from lutin.server import pages  # noqa: E402  (after the harness: it prepares the data folder)

T, js, choose_in_list = W.T, W.js, W.choose_in_list
open_panel, close_panel = W.open_panel, W.close_panel
TRAY = "document.querySelector('.approval-tray')"
WAITING = "document.querySelector('.trust .segment.waiting')"


class Shell(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations
    press = W.Chat.press

    def setUp(self):
        self.page.erreurs.clear()
        self.page.evaluer("location.hash = '#/chat'")
        self.page.attendre("!!document.querySelector('#message')")

    def clean(self):
        self.assertEqual(self.page.erreurs, [])
        self.assertEqual(self.page.evaluer("window.__violations"), [])

    def click(self, selector):
        """A real click, where the control is: the menus open on the press of a pointer, not on a click made by a script."""
        x, y = self.page.evaluer(
            "(r => [r.left + r.width / 2, r.top + r.height / 2])(document.querySelector(%s).getBoundingClientRect())"
            % js(selector)
        )
        for kind in ("mousePressed", "mouseReleased"):
            self.page.commande("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

    def key(self, key, code=0):
        for kind in ("keyDown", "keyUp"):
            self.page.commande("Input.dispatchKeyEvent", type=kind, key=key, code=key, windowsVirtualKeyCode=code)

    def test_1_every_address_of_2_2_leads_to_its_place_and_the_back_button_works(self):
        p = self.page
        for old, new, area in (
            ("#/agents/tasks", "#/automations/tasks", "automations"),
            ("#/agents/automation", "#/automations/automation", "automations"),
            ("#/agents/store", "#/extensions/store", "extensions"),
            ("#/agents/store/connectors", "#/extensions/store/connectors", "extensions"),
            ("#/agents/addons", "#/extensions/addons", "extensions"),
            ("#/agents/connectors", "#/extensions/connectors", "extensions"),
            ("#/models/machines", "#/machines/paired", "machines"),
            ("#/settings/health", "#/machines/health", "machines"),
            ("#/settings/machine", "#/machines/limits", "machines"),
            ("#/settings/devices", "#/machines/devices", "machines"),
            ("#/settings/api", "#/machines/api", "machines"),
            ("#/settings/safety", "#/settings/safety", "settings"),
        ):
            p.evaluer("location.hash = %s" % js(old))
            p.attendre("location.hash === %s" % js(new))
            p.attendre(
                "document.querySelector('nav.rail a[aria-current=page]')?.getAttribute('href') === %s" % js("#/" + area)
            )
            if area != "map":
                p.attendre("document.querySelector('main .sections a[aria-current=page]') !== null")
        p.evaluer("location.hash = '#/projects/map'")
        p.attendre("location.hash === '#/map' && !!document.querySelector('.map-screen')")
        p.evaluer("location.hash = '#/settings/safety'")
        p.attendre("!!document.querySelector('.settings')")
        p.evaluer("history.back()")
        p.attendre("location.hash === '#/map' && !!document.querySelector('.map-screen')")
        self.clean()

    def test_2_the_project_in_use_is_changed_from_the_top(self):
        p = self.page
        # its own configuration: the list of the work folders is written there, never in the one of this machine
        settings = Path(tempfile.mkdtemp(prefix="lutin-shell-config-"))
        self.addCleanup(shutil.rmtree, settings, True)
        (settings / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(T.A.ROOT)}}), encoding="utf-8"
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(settings / "config.json")})
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("Shell first", "Shell second"):
            folder = tempfile.mkdtemp(prefix="lutin-shell-")
            self.addCleanup(shutil.rmtree, folder, True)
            state = T.A.add_work(folder, name)
            ident = next(entry["id"] for entry in state["liste"] if entry["nom"] == name)
            self.addCleanup(T.A.remove_work, ident, False)
            if name == "Shell first":
                T.A.choose_work(ident)
        p.evaluer("dispatchEvent(new Event('lutin-project-chosen'))")  # chosen outside the page: read again
        p.attendre("document.querySelector('.project-name').innerText === 'Shell first'")
        p.evaluer("location.hash = '#/projects'")
        p.attendre("document.querySelector('.projects .card.current')?.innerText.includes('Shell first')")
        self.click(".project-button")
        p.attendre("document.querySelectorAll('.menu-box .menu-line').length >= 5")
        self.assertIn(
            "Shell first", p.evaluer("document.querySelector('.menu-box .menu-line[aria-current=true]').innerText")
        )
        self.axe("with the menu of the projects open")
        p.evaluer(
            "[...document.querySelectorAll('.menu-box .menu-line')].find(e => e.innerText.includes('Shell second')).click()"
        )
        p.attendre("document.querySelector('.project-name').innerText === 'Shell second'")
        p.attendre("document.querySelector('.projects .card.current')?.innerText.includes('Shell second')")
        projects = T.appel("GET", "/projects")
        self.assertEqual(
            next(e["name"] for e in projects["projects"] if e["id"] == projects["current"]), "Shell second"
        )
        self.click(".project-button")
        p.attendre("!!document.querySelector('.menu-box')")
        self.key("Escape", 27)
        p.attendre("!document.querySelector('.menu-box')")
        p.attendre("document.activeElement?.classList.contains('project-button')")
        self.clean()

    def ask(self, conversation, title, **more):
        """An approval asked as a turn at work asks it, answered from the page. Returns (the request, the list its answer is written to)."""
        request = T.A.PendingApproval(title, more.get("detail", ""), more.get("diff", ""), conv=conversation)
        request.card = {
            "type": "approbation",
            "id": request.id,
            "titre": title,
            "detail": more.get("detail", ""),
            "diff": more.get("diff", ""),
        }
        answer = []
        waiter = threading.Thread(target=lambda: answer.append(request.wait(timeout=60)), daemon=True)
        waiter.start()
        self.addCleanup(T.A.PendingApproval.PENDING.pop, request.id, None)
        return waiter, answer

    def test_3_what_waits_is_said_and_answered_from_any_screen(self):
        p = self.page
        conversation = T.A.conv_new()
        conversation["titre"] = "Devis à envoyer"
        T.A.conv_write(conversation)
        self.addCleanup(T.A.conv_delete, conversation["id"])
        p.evaluer("location.hash = '#/models'")
        p.attendre("!!document.querySelector('.models')")
        self.assertIn("Rien ne t'attend", p.evaluer(WAITING + ".title"))
        first, yes = self.ask(conversation["id"], "Écrire devis.md", detail="devis.md", diff="+ Total : 1 200 €\n")
        second, no = self.ask(conversation["id"], "Lancer git push", detail="git push")
        p.evaluer("dispatchEvent(new Event('lutin-status'))")
        p.attendre(WAITING + ".querySelector('b')?.innerText === '2'")
        self.click(".trust .segment.waiting")
        p.attendre("%s?.querySelectorAll('.tray-item').length === 2" % TRAY)
        shown = p.evaluer(TRAY + ".innerText")
        for text in ("Écrire devis.md", "Total : 1 200 €", "Lancer git push"):
            self.assertIn(text, shown)
        self.axe("with the queue open")
        item = "[...%s.querySelectorAll('.tray-item')].find(e => e.innerText.includes(%s))"
        self.press((item % (TRAY, js("devis.md"))) + ".querySelector('.button.primary')")
        first.join(10)
        self.assertEqual(yes, [True], "approved from the queue")
        p.attendre("%s?.querySelectorAll('.tray-item').length === 1" % TRAY)
        self.press((item % (TRAY, js("git push"))) + ".querySelector('.button.danger')")
        second.join(10)
        self.assertEqual(no, [False], "refused from the queue")
        p.attendre('%s?.innerText.includes("Rien ne t\'attend")' % TRAY)
        p.attendre("!%s.querySelector('b')" % WAITING)
        self.key("Escape", 27)
        p.attendre("!" + TRAY)
        self.clean()

    def test_4_the_command_bar_opens_from_the_top_and_opens_the_queue(self):
        p = self.page
        p.evaluer("document.querySelector('.top .command').click()")
        p.attendre("document.activeElement?.id === 'palette-box'")
        p.evaluer(
            "(() => { const box = document.querySelector('#palette-box'); box.value = 'attend ma'; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        p.attendre("document.querySelector('.palette li[role=option]')?.innerText.includes('attend ma réponse')")
        p.evaluer("document.querySelector('.palette li[role=option]').click()")
        p.attendre("!document.querySelector('.palette') && !!" + TRAY)
        self.key("Escape", 27)
        p.attendre("!" + TRAY)
        self.clean()

    def test_4b_the_rail_shows_four_areas_and_keeps_the_others_behind_more(self):
        p = self.page
        shown = "[...document.querySelectorAll('nav.rail a')].filter(a => a.getClientRects().length).map(a => a.getAttribute('href').split('/')[1])"
        p.evaluer("location.hash = '#/chat'")
        p.attendre("%s.length === 5" % shown)
        self.assertEqual(p.evaluer(shown), ["chat", "projects", "creations", "models", "settings"])
        self.assertIn("Automatisations", p.evaluer("document.querySelector('.more-button').title"))
        p.evaluer("location.hash = '#/journal'")
        p.attendre("%s.includes('journal')" % shown)  # the area shown is never hidden
        self.press("document.querySelector('.more-button')")
        p.attendre("%s.length === 12" % shown)
        self.assertEqual(p.evaluer("document.querySelector('.more-button').getAttribute('aria-expanded')"), "true")
        self.axe("with every area in the rail")
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && %s.length === 12" % shown)  # remembered
        self.press("document.querySelector('.more-button')")
        p.attendre("%s.length === 6" % shown)
        self.clean()

    def test_5_on_a_phone_four_areas_and_the_others_behind_more(self):
        p = self.page
        p.commande("Emulation.setDeviceMetricsOverride", width=360, height=740, deviceScaleFactor=1, mobile=True)
        try:
            shown = "[...document.querySelectorAll('nav.rail a')].filter(a => a.getClientRects().length).map(a => a.getAttribute('href').split('/')[1])"
            p.attendre("%s.length === 4" % shown)
            self.assertEqual(p.evaluer(shown), ["chat", "projects", "creations", "models"])
            self.press("document.querySelector('.more-button')")
            p.attendre("%s.length === 12" % shown)
            self.assertTrue(
                p.evaluer(
                    "[...document.querySelectorAll('nav.rail a, .more-button, .top button')].filter(a => a.getClientRects().length).every(a => { const r = a.getBoundingClientRect(); return r.height >= 40 && r.width >= 40 && r.left >= 0 && r.right <= 360; })"
                ),
                "every control is in the screen and large enough for a thumb",
            )
            self.axe("with the other areas open on a phone")
            p.evaluer("document.querySelector('.sheet a[href=\"#/memory\"]').click()")
            p.attendre("!!document.querySelector('.memory-screen') && !document.querySelector('.sheet')")
            self.assertTrue(
                p.evaluer("document.querySelector('.more-button').classList.contains('here')"),
                "the bar says that the area shown is behind « More »",
            )
            self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth"), 360)
        finally:
            p.commande("Emulation.clearDeviceMetricsOverride")
        self.clean()

    def test_6_the_gallery_of_the_design_system_is_clean_in_both_themes(self):
        """Every token of text on every surface, the shared controls, the icons and the faces: the contrast is checked here once for all screens."""
        p = self.page
        p.evaluer("location.hash = '#/gallery'")
        p.attendre("document.querySelectorAll('.gallery .icons svg').length > 30")
        self.addCleanup(p.evaluer, "document.documentElement.removeAttribute('data-theme')")
        for theme in ("light", "dark"):
            p.evaluer("document.documentElement.setAttribute('data-theme', %s)" % js(theme))
            self.axe("in the gallery (%s)" % theme)
        for font in ("Inter Variable", "Geist Mono Variable"):
            p.attendre("document.fonts.check('16px \"%s\"')" % font)
            self.assertTrue(
                p.evaluer("[...document.fonts].some(f => f.family.includes(%s) && f.status === 'loaded')" % js(font)),
                "served by Lutin, not by the system: " + font,
            )
        self.clean()

    def test_7_a_stopped_lutin_says_so_and_the_page_comes_back_by_itself(self):
        """An installed Lutin whose server is stopped shows Lutin's own page, in both themes, and opens again where it was once the server answers.
        The server is not stopped for real: it answers what a proxy answers in front of nothing (502), for the page only."""
        p = self.page
        p.evaluer("navigator.serviceWorker.ready.then(() => true)")
        p.evaluer("location.hash = '#/memory'")
        stopped = mock.patch.object(
            pages.PagesMixin, "_new_interface", lambda handler, path: handler._send(502, "", "text/html; charset=utf-8")
        )
        stopped.start()
        try:
            p.evaluer("window.__old = true; location.reload()")
            p.attendre("!window.__old && document.querySelector('h1')?.innerText === 'Lutin est arrêté'")
            for scheme in ("light", "dark"):
                p.commande("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])
                self.axe("on the page of a stopped Lutin (%s)" % scheme)
        finally:
            stopped.stop()
            p.commande("Emulation.setEmulatedMedia", features=[])
        p.attendre("!!document.querySelector('.memory-screen')", 15)
        self.assertEqual(p.evaluer("location.hash"), "#/memory", "where the person was")
        p.erreurs.clear()  # the browser reports the 502 itself

    def test_8_a_project_has_its_page_its_parts_and_chooses_its_skills_and_connectors(self):
        """The list on the left, one project on the right, each part an address; a skill of its folder and a connector of the machine are set aside
        for this project only, with the keyboard; on a phone, the list then the project, with a way back."""
        p = self.page
        settings = Path(tempfile.mkdtemp(prefix="lutin-project-page-"))
        folder = Path(tempfile.mkdtemp(prefix="lutin-project-folder-"))
        for made in (settings, folder):
            self.addCleanup(shutil.rmtree, made, True)
        (settings / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(T.A.ROOT)}}), encoding="utf-8"
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(settings / "config.json")})
        environment.start()
        self.addCleanup(environment.stop)
        (folder / "skills").mkdir()
        (folder / "skills" / "devis.md").write_text("# Rédiger un devis\n", encoding="utf-8")
        tool = {"autorise": True, "lecture": True, "description": "d", "schema": {}}
        mcp.write(
            {
                "serveurs": {
                    "agenda": {"nom": "Agenda", "type": "http", "url": "http://127.0.0.1:9", "outils": {"lister": tool}}
                }
            }
        )
        self.addCleanup(mcp.write, {"serveurs": {}})
        state = T.A.add_work(str(folder), "Map")  # its id is made from its name: never taken for an address of 2.2
        ident = next(entry["id"] for entry in state["liste"] if entry["nom"] == "Map")
        self.addCleanup(T.A.remove_work, ident, False)
        self.addCleanup(p.evaluer, "document.documentElement.removeAttribute('data-theme')")

        p.evaluer("location.hash = '#/projects'")
        p.attendre("document.querySelectorAll('.projects .card').length === 2")
        p.evaluer("[...document.querySelectorAll('.projects .card a')].find(a => a.innerText.includes('Map')).click()")
        p.attendre("document.querySelector('#project-title')?.innerText === 'Map'")
        self.assertEqual(p.evaluer("location.hash"), "#/projects/overview/" + ident)
        self.assertEqual(
            p.evaluer("document.activeElement.id"), "project-title", "the reader is brought to the project"
        )
        self.assertNotEqual(
            T.appel("GET", "/projects")["current"], ident, "looking at a project does not change the one in use"
        )
        for theme in ("light", "dark"):
            p.evaluer("document.documentElement.setAttribute('data-theme', %s)" % js(theme))
            for part in ("overview", "instructions", "decisions", "tools", "permissions", "git", "folder"):
                p.evaluer("document.querySelector('.tabs a[data-tab=%s]').click()" % part)
                p.attendre("document.querySelector('.tabs a[aria-current=page]').dataset.tab === %s" % js(part))
                p.attendre(
                    "!!document.querySelector('.part').innerText.trim() && !document.querySelector('.part [role=status]')?.innerText"
                )
                self.axe("on the part « %s » of a project (%s)" % (part, theme))

        p.evaluer("document.querySelector('.tabs a[data-tab=tools]').click()")
        for box in ("#ptools-connector-agenda", '[id="ptools-skill-devis.md"]'):
            p.attendre("!!document.querySelector(%s) && !document.querySelector(%s).disabled" % (js(box), js(box)))
            p.evaluer("document.querySelector(%s).focus()" % js(box))
            self.key(" ", 32)
            p.attendre(
                "!document.querySelector(%s).checked && !document.querySelector(%s).disabled" % (js(box), js(box))
            )
        view = T.appel("GET", "/projects/%s/tools" % ident)
        self.assertEqual([entry["on"] for entry in view["skills"] + view["connectors"]], [False, False])

        p.commande("Emulation.setDeviceMetricsOverride", width=360, height=740, deviceScaleFactor=1, mobile=True)
        try:
            shown = "(s => !!document.querySelector(s)?.getClientRects().length)"
            p.attendre(shown + "('.project .tabs') && !" + shown + "('.projects .card')")
            self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth"), 360)
            self.axe("on a project on a phone")
            p.evaluer("document.querySelector('.projects .back').click()")
            p.attendre(shown + "('.projects .card') && !" + shown + "('.project .tabs')")
        finally:
            p.commande("Emulation.clearDeviceMetricsOverride")
        self.clean()

    def test_9_the_conversations_are_grouped_and_each_has_its_menu(self):
        """By when they were last active, of every project or of the one in use; the menu of one, with the mouse and the keyboard: rename, pin,
        duplicate, move to a project, export, delete."""
        p = self.page
        settings, folder = (Path(tempfile.mkdtemp(prefix="lutin-list-")) for _ in range(2))
        for made in (settings, folder):
            self.addCleanup(shutil.rmtree, made, True)
        (settings / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(T.A.ROOT)}}), encoding="utf-8"
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(settings / "config.json")})
        environment.start()
        self.addCleanup(environment.stop)
        T.A.add_work(str(folder), "Annexe")
        projects = {entry["name"]: entry["id"] for entry in T.appel("GET", "/projects")["projects"]}
        self.addCleanup(T.A.remove_work, projects["Annexe"], False)
        main = T.appel("GET", "/projects")["current"]
        for ident, title, day, project in (
            ("0000b001", "Devis récent", time.strftime("%Y-%m-%dT%H:%M:%S"), main),
            ("0000b002", "Vieux devis", "2026-01-05T10:00:00", main),
            ("0000b003", "Plan de l'annexe", "2026-01-04T10:00:00", projects["Annexe"]),
        ):
            store.write(
                {
                    "id": ident,
                    "titre": title,
                    "maj": day,
                    "travail": project,
                    "messages": [{"role": "user", "content": title}, {"role": "assistant", "content": "Bien reçu."}],
                }
            )
            self.addCleanup(store.delete, ident)
        self.addCleanup(p.evaluer, "localStorage.removeItem('lutin.chat.scope'); true")
        p.aller(T.BASE + "/app/#/chat")
        p.evaluer("window.__old = true; location.reload()")
        group = "[...document.querySelectorAll('.list ul[aria-labelledby=period-%s] .title')].map(t => t.innerText)"
        p.attendre(
            "!window.__old && %s.includes('Devis récent') && !!document.querySelector('.scope')" % (group % "today")
        )
        self.assertEqual(p.evaluer(group % "older"), ["Vieux devis", "Plan de l'annexe"])
        entry = "[...document.querySelectorAll('.list .entry')].find(e => e.innerText.includes(%s))"
        self.assertIn("Annexe · ", p.evaluer((entry % js("Plan de l'annexe")) + ".innerText"), "its project is said")
        self.axe("on the grouped list of conversations")
        p.evaluer("document.querySelector('.scope input[value=project]').click()")
        p.attendre("!(%s)" % (entry % js("Plan de l'annexe")))
        self.assertTrue(p.evaluer("!!(%s)" % (entry % js("Vieux devis"))))
        p.evaluer("document.querySelector('.scope input[value=all]').click()")

        menu = "document.querySelector('.menu-box')"
        old = entry % js("Vieux devis")
        p.evaluer("(%s).focus()" % old)
        p.commande(
            "Input.dispatchKeyEvent", type="keyDown", key="F10", code="F10", windowsVirtualKeyCode=121, modifiers=8
        )
        p.attendre("!!" + menu)
        self.axe("with the menu of a conversation")
        for kind in ("keyDown", "keyUp"):
            p.commande("Input.dispatchKeyEvent", type=kind, key="Escape", code="Escape", windowsVirtualKeyCode=27)
        p.attendre("!%s && document.activeElement === %s" % (menu, old))

        choose_in_list(p, "Vieux devis", "Renommer…")
        p.attendre("document.activeElement?.matches('.ask input')")
        p.evaluer(
            "(() => { const i = document.activeElement; i.value = 'Devis de janvier'; i.dispatchEvent(new Event('input', {bubbles: true})); i.form.requestSubmit(); })()"
        )
        p.attendre("%s.includes('Devis de janvier')" % (group % "today"))  # a change is an activity
        choose_in_list(p, "Devis de janvier", "Épingler")
        p.attendre("%s.includes('Devis de janvier')" % (group % "pinned"))

        T.appel("PATCH", "/conversations/0000b002/options", {"auto_approve_writes": True})
        choose_in_list(p, "Devis de janvier", "Déplacer vers un projet…")
        target = "[...document.querySelectorAll('.menu-box .menu-line')].find(l => l.innerText.startsWith('Annexe'))"
        p.attendre("!!" + target)
        p.evaluer(target + ".click()")
        p.attendre("(%s).innerText.includes('Annexe · ')" % (entry % js("Devis de janvier")))
        self.assertEqual(store.read("0000b002")["travail"], projects["Annexe"])
        self.assertFalse(T.appel("GET", "/conversations/0000b002/options")["auto_approve_writes"])
        p.evaluer("(%s).click()" % (entry % js("Devis de janvier")))
        p.attendre("document.querySelector('header h1')?.innerText === 'Devis de janvier'")
        open_panel(p, "tools")
        self.assertEqual(
            p.evaluer("[...document.querySelectorAll('.pop-tools .pop-links a')].map(a => a.getAttribute('href'))"),
            ["#/projects/%s/%s" % (part, projects["Annexe"]) for part in ("tools", "permissions")],
            "what belongs to its project is one click away",
        )
        close_panel(p, "tools")

        p.evaluer(
            "window.__saved = []; HTMLAnchorElement.prototype.click = function () { window.__saved.push(this.download); };"
        )
        self.addCleanup(lambda: p.evaluer("delete HTMLAnchorElement.prototype.click"))
        choose_in_list(p, "Devis récent", "Exporter en Markdown")
        p.attendre("window.__saved.length === 1")
        self.assertRegex(p.evaluer("window.__saved[0]"), r"^conversation-devis-recent-.*\.md$")

        choose_in_list(p, "Devis récent", "Dupliquer")
        p.attendre("document.querySelector('header h1')?.innerText === 'Devis récent (copie)'")
        copied = next(
            c["id"] for c in T.appel("GET", "/conversations")["conversations"] if c["title"].endswith("(copie)")
        )
        self.addCleanup(store.delete, copied)
        choose_in_list(p, "Devis récent (copie)", "Supprimer…")
        p.attendre("!!document.querySelector('.delete-conversation')")
        p.evaluer("document.querySelector('.delete-conversation .confirm-delete').click()")
        p.attendre("!(%s)" % (entry % js("(copie)")))
        self.assertIsNone(store.read(copied))
        self.assertEqual(p.erreurs, [])

    def test_10_a_note_is_for_the_person_or_for_one_project(self):
        """Memory (3.0): a note says who it is for when it is written, says it on its card, is handed from one to the other, and the list shows
        those of the person, of the project in use, or all of them."""
        p = self.page
        settings = Path(tempfile.mkdtemp(prefix="lutin-memory-scope-"))
        self.addCleanup(shutil.rmtree, settings, True)
        (settings / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(T.A.ROOT)}}), encoding="utf-8"
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(settings / "config.json")})
        environment.start()
        self.addCleanup(environment.stop)
        project = T.appel("GET", "/projects")["current"]
        self.assertTrue(project)

        def remove():
            for kept in ({"scope": "user"}, {"scope": "project", "project": project}):
                for status in ("active", "deleted"):
                    for note in memory_store.listing(kept["scope"], kept.get("project", ""), status=status):
                        if "mésange" in note["text"]:
                            memory_store.purge(note["id"])

        self.addCleanup(remove)
        fill = "((s, v) => { const box = document.querySelector(s); box.value = v; box.dispatchEvent(new Event(box.tagName === 'SELECT' ? 'change' : 'input', {bubbles: true})); })(%s, %s)"
        card = "[...document.querySelectorAll('.memories > li')].find(li => li.innerText.includes(%s))"
        press = "[...(" + card + ").querySelectorAll('button')].find(b => b.innerText === %s).click()"
        p.evaluer("location.hash = '#/memory'")
        p.attendre("!!document.querySelector('.new select')")
        for whom, text in (("me", "Une mésange pour moi"), ("project", "Une mésange du projet")):
            p.evaluer(fill % (js(".new select"), js(whom)))
            p.evaluer(fill % (js("#mcentre-text"), js(text)))
            p.evaluer("document.querySelector('.new').requestSubmit()")
            p.attendre("!!(%s)" % (card % js(text)))
        self.assertEqual(p.evaluer("(%s).querySelector('.owner').innerText" % (card % js("pour moi"))), "Moi")
        self.assertTrue(p.evaluer("!!(%s).querySelector('.owner.project')" % (card % js("du projet"))))
        self.axe("on the notes of the person and of the project")

        def texts(scope):
            p.evaluer("document.querySelector('.scopes input[value=%s]').click()" % scope)
            p.attendre("document.querySelector('.scopes input[value=%s]').checked" % scope)
            said = p.evaluer("[...document.querySelectorAll('.memories .text')].map(e => e.innerText)")
            return sorted(text for text in said if "mésange" in text)

        self.assertEqual(texts("me"), ["Une mésange pour moi"])
        self.assertEqual(texts("project"), ["Une mésange du projet"])
        self.assertEqual(len(texts("all")), 2)
        p.evaluer(press % (js("pour moi"), js("Réserver au projet")))
        p.attendre("!!(%s).querySelector('.owner.project')" % (card % js("pour moi")))
        self.assertEqual(len(texts("project")), 2)
        self.assertEqual([n for n in memory_store.listing("user") if "mésange" in n["text"]], [], "it left the person")
        p.evaluer(press % (js("pour moi"), js("Garder partout")))
        p.attendre("!(%s)" % (card % js("pour moi")))
        self.assertEqual(texts("me"), ["Une mésange pour moi"])
        self.clean()


if __name__ == "__main__":
    unittest.main()
