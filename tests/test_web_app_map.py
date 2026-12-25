"""The map of a project as a constellation (2.2 step 6.3, docs/v2/PLAN_2_2.md §3.8 point 3), in a real Chrome against a real server (the harness of
tests/test_web_app_chat.py), on a project whose map is written by the scripted summariser of tests/test_map_tool.py.

Checked: the project at the centre, its topics around, its conversations at the edge; a star reached with Tab lights its path to the centre and
opens with Enter, its sources open the exact passage beside; the drawing zooms and moves with the buttons and the keyboard; a star blooms once
when its summary is written while the map is open, and nothing at the first reading; at rest nothing loops; « reduced » and « none » start no
animation and keep every use. Since 3.0: the menu of an element, its links, the filters, the list, and the decisions of the project. Hermetic: a temporary folder and configuration, the project's conversations and map removed afterwards.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)
import test_web_app_motion as MOTION  # the counter of loops

from lutin import map_jobs, memory_store, store  # noqa: E402

T, js = W.T, W.js
RECORD = """(() => { window.__anims = [];
  if (!window.__recording) { window.__recording = true;
    document.addEventListener('animationstart', e => window.__anims.push(e.animationName + ' @ '
      + (e.target.getAttribute('class') || e.target.tagName)), true); }
  return true; })()"""
CARD = "[...document.querySelectorAll('.projects .card')].find(c => c.innerText.includes('Carte étoilée'))"
MAP = "document.querySelector('.map-screen .map')"
SVG = MAP + "?.querySelector('.constellation svg')"
WORLD = SVG + "?.querySelector('.world')"


def summarise(messages):
    text = messages[-1]["content"]
    word = "pompe" if "pompe" in text else "vanne" if "vanne" in text else "divers"
    return "Résumé sur %s.\nMots-clés : %s" % (word, word)


class MapPage(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations

    def setUp(self):
        p = self.page
        p.commande(
            "Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "no-preference"}]
        )
        self.addCleanup(p.commande, "Emulation.setEmulatedMedia", features=[])
        # A headless page has no focus of the system: without this, moving the focus fires no focus event (what lights a star's path).
        p.commande("Emulation.setFocusEmulationEnabled", enabled=True)
        self.addCleanup(p.commande, "Emulation.setFocusEmulationEnabled", enabled=False)
        self.addCleanup(p.evaluer, "localStorage.removeItem('lutin.motion'); true")
        configuration = Path(tempfile.mkdtemp(prefix="lutin-map-config-"))
        self.addCleanup(shutil.rmtree, configuration, True)
        (configuration / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(T.A.ROOT)}}), encoding="utf-8"
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(configuration / "config.json")})
        environment.start()
        self.addCleanup(environment.stop)
        site = Path(tempfile.mkdtemp(prefix="lutin-map-site-"))
        self.addCleanup(shutil.rmtree, site, True)
        state = T.A.add_work(str(site), "Carte étoilée")
        self.project = next(entry["id"] for entry in state["liste"] if entry["nom"] == "Carte étoilée")
        self.addCleanup(T.A.remove_work, self.project, False)
        T.appel("GET", "/projects")  # the list of projects follows the configuration
        self.addCleanup(map_jobs.clear, self.project)
        self.addCleanup(map_jobs.set_state, self.project, map_jobs.OFF)
        self.conversations = []
        for ident, title, text in (
            ("0000a501", "Réglage de la pompe", "Règle la pompe à 3 bars"),
            ("0000a502", "Pompe qui fuit", "La pompe fuit"),
            ("0000a503", "Vanne du circuit", "Ferme la vanne"),
        ):
            self.conversation(ident, title, text)

    def conversation(self, ident, title, text):
        store.write(
            {
                "id": ident,
                "titre": title,
                "maj": "2026-12-01 10:00",
                "travail": self.project,
                "messages": [
                    {"role": "user", "content": text},
                    {"role": "assistant", "content": "C'est fait : " + text},
                ],
            }
        )
        self.addCleanup(store.delete, ident)

    def write_the_map(self):
        map_jobs.set_state(self.project, map_jobs.ON)
        while map_jobs.run_one(self.project, summarise) is not None:
            pass

    def open_the_map(self, motion="full"):
        p = self.page
        if motion == "full":
            p.evaluer("localStorage.removeItem('lutin.motion'); true")
        else:
            p.evaluer("localStorage.setItem('lutin.motion', %s); true" % js(motion))
        p.aller(T.BASE + "/app/#/projects")
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && !!(%s)" % CARD, 15)
        p.evaluer(RECORD)
        p.evaluer("location.hash = %s" % js("#/map/" + self.project))
        p.attendre("!!" + SVG, 15)

    def stars(self, level):
        return self.page.evaluer(
            "[...(%s).querySelectorAll('.star[data-level=%s]')].map(s => s.getAttribute('aria-label'))" % (SVG, level)
        )

    def key(self, key, code, vk, text=""):
        for kind in ("keyDown", "keyUp"):
            extra = {"text": text} if kind == "keyDown" and text else {}
            self.page.commande(
                "Input.dispatchKeyEvent", type=kind, key=key, code=code, windowsVirtualKeyCode=vk, **extra
            )

    def world(self):
        return self.page.evaluer("(%s).style.transform" % WORLD)

    def test_1_the_project_at_the_centre_its_topics_around_its_conversations_at_the_edge(self):
        p = self.page
        self.write_the_map()
        self.open_the_map()
        self.assertEqual(len(self.stars("project")), 1)
        self.assertEqual(len(self.stars("topic")), 2, "pompe and vanne")
        self.assertEqual(len(self.stars("conversation")), 3)
        self.assertEqual(p.evaluer("(%s).querySelectorAll('line').length" % SVG), 5)
        time.sleep(0.6)
        self.assertEqual(p.evaluer(MOTION.LOOPS), [], "nothing loops on the map at rest")
        self.assertEqual(
            p.evaluer("window.__anims.filter(a => a.includes('bloom'))"), [], "nothing blooms at the first reading"
        )
        # The list stays one choice away.
        p.evaluer(
            "%s.querySelector('input[value=list]').click()" % MAP,
        )
        p.attendre("!!%s.querySelector('.map-list') && !(%s)" % (MAP, SVG))
        self.assertEqual(p.evaluer("%s.querySelectorAll('.map-list tbody tr').length" % MAP), 6, "the same elements")
        self.axe("on the list of a project's map")
        p.evaluer("%s.querySelector('input[value=stars]').click()" % MAP)
        p.attendre("!!" + SVG)
        self.axe("on the constellation of a project's map")
        self.assertEqual(p.erreurs, [])

    def test_2_a_star_reached_with_the_keyboard_lights_its_path_and_opens_its_sources(self):
        p = self.page
        self.write_the_map()
        self.open_the_map()
        star = "(%s).querySelector('.star[data-id=\"conv:0000a503\"]')" % SVG
        p.evaluer(star + ".focus()")
        lit = "[...(%s).querySelectorAll('.star.lit')].map(s => s.dataset.level)" % SVG
        p.attendre("%s.length === 3" % lit, 5)
        self.assertEqual(sorted(p.evaluer(lit)), ["conversation", "project", "topic"], "its path to the centre")
        self.assertEqual(p.evaluer("(%s).querySelectorAll('line.lit').length" % SVG), 2)
        self.key("Enter", "Enter", 13, "\r")
        p.attendre("!!%s.querySelector('.node-card')" % MAP)
        chosen = p.evaluer("%s.querySelector('.node-card').innerText" % MAP)
        self.assertIn("Vanne du circuit", chosen)
        self.assertIn("Résumé sur vanne.", chosen)
        self.assertTrue(p.evaluer(star + ".classList.contains('chosen')"))
        p.evaluer("%s.querySelector('.node-card .chip').focus()" % MAP)
        self.key("Enter", "Enter", 13, "\r")
        p.attendre("!!%s.querySelector('.source-panel pre.passage')" % MAP)
        self.assertIn("Ferme la vanne", p.evaluer("%s.querySelector('.source-panel pre.passage').innerText" % MAP))
        self.axe("with a star and its source open")
        self.key("Escape", "Escape", 27)
        p.attendre("!%s.querySelector('.source-panel')" % MAP)
        self.assertTrue(p.evaluer("document.activeElement.classList.contains('chip')"), "the focus back on the chip")
        self.assertEqual(p.erreurs, [])

    def test_3_the_drawing_zooms_and_moves_with_the_buttons_and_the_keyboard(self):
        p = self.page
        self.write_the_map()
        self.open_the_map()
        self.assertEqual(self.world(), "translate(0px, 0px) scale(1)")
        p.evaluer("%s.querySelector('.constellation .tools button').click()" % MAP)  # zoom in
        p.attendre("(%s).style.transform.includes('scale(1.25)')" % WORLD)
        self.assertTrue(p.evaluer("(%s).classList.contains('gliding')" % WORLD), "a button eases the change")
        p.evaluer("(%s).focus()" % SVG)
        self.key("ArrowLeft", "ArrowLeft", 37)
        p.attendre("(%s).style.transform.startsWith('translate(60px, 0px)')" % WORLD)
        self.key("-", "Minus", 189, "-")
        self.key("0", "Digit0", 48, "0")
        p.attendre("(%s).style.transform === 'translate(0px, 0px) scale(1)'" % WORLD)
        for _ in range(20):
            self.key("-", "Minus", 189, "-")
        p.attendre("(%s).style.transform.includes('scale(0.5)')" % WORLD, 5)  # never smaller than half
        self.assertEqual(p.erreurs, [])

    def test_4_a_star_blooms_once_when_its_summary_is_written_while_the_map_is_open(self):
        p = self.page
        self.write_the_map()
        self.open_the_map()
        p.evaluer(RECORD)
        self.conversation("0000a504", "Pompe neuve", "Installe la pompe neuve")
        map_jobs.set_state(self.project, map_jobs.ON)
        # Read once by hand: a summary is waiting, so the open map reads itself again a few seconds later, with no click.
        p.evaluer("[...%s.querySelectorAll('.button')].find(b => b.innerText === 'Actualiser').click()" % MAP)
        time.sleep(1)
        # Readings that fail for a while (Lutin starts again, the network drops) do not stop the next ones.
        p.evaluer(
            "(() => { const real = window.fetch, back = Date.now() + 10000; window.__refused = 0; window.fetch = (input, init) => {"
            " if (Date.now() > back || !/\\/map$/.test(String(input.url ?? input).split('?')[0])) return real(input, init);"
            " window.__refused += 1; return Promise.reject(new TypeError('cut')); }; })()"
        )
        while map_jobs.run_one(self.project, summarise) is not None:
            pass
        p.attendre("!!(%s).querySelector('.star[data-id=\"conv:0000a504\"]')" % SVG, 30)
        self.assertGreater(p.evaluer("window.__refused"), 0)
        p.attendre("window.__anims.some(a => a.includes('bloom'))", 5)
        bloomed = p.evaluer("[...(%s).querySelectorAll('.star.bloom')].map(s => s.dataset.id)" % SVG)
        self.assertIn("conv:0000a504", bloomed)
        self.assertNotIn("conv:0000a503", bloomed, "what was not written again stays still")
        time.sleep(0.6)
        self.assertEqual(p.evaluer(MOTION.LOOPS), [], "the bloom ends: nothing loops")
        self.assertEqual(p.erreurs, [])

    def test_5_reduced_and_none_start_no_animation_and_keep_every_use(self):
        p = self.page
        self.write_the_map()
        for value in ("reduced", "none"):
            with self.subTest(motion=value):
                self.open_the_map(value)
                self.assertEqual(p.evaluer("document.documentElement.dataset.motion"), value)
                p.evaluer("%s.querySelector('.constellation .tools button').click()" % MAP)
                p.attendre("(%s).style.transform.includes('scale(1.25)')" % WORLD)
                self.assertFalse(p.evaluer("(%s).classList.contains('gliding')" % WORLD), "no glide")
                star = "(%s).querySelector('.star[data-id=\"conv:0000a501\"]')" % SVG
                p.evaluer(star + ".focus()")
                self.key("Enter", "Enter", 13, "\r")
                p.attendre("!!%s.querySelector('.node-card')" % MAP)
                p.evaluer("%s.querySelector('.node-card .chip').click()" % MAP)
                p.attendre("!!%s.querySelector('.source-panel pre.passage')" % MAP)
                p.evaluer("%s.querySelector('.source-panel .close').click()" % MAP)
                if value == "none":
                    self.assertEqual(p.evaluer("document.getAnimations().length"), 0)
                self.assertEqual(p.evaluer("window.__anims"), [], "no animation started in « %s »" % value)
        self.assertEqual(p.erreurs, [])

    def test_0_the_map_is_one_click_away(self):
        """The map is an area of its own (3.0): the « Map » button of a project's page and the address of 2.2, #/projects/map/<id>, open it in view;
        without a project in the address, it is the map of the project in use."""
        p = self.page
        self.write_the_map()
        p.aller(T.BASE + "/app/#/projects")
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && !!(%s)" % CARD, 15)
        p.evaluer("%s.querySelector('a').click()" % CARD)
        p.attendre("document.querySelector('#project-title')?.innerText.includes('Carte étoilée')")
        p.evaluer("document.querySelector('.project .actions a[href^=\"#/map/\"]').click()")
        p.attendre("location.hash === '#/map/%s'" % self.project)
        p.attendre("!!" + SVG, 15)
        self.assertLess(p.evaluer("(%s).getBoundingClientRect().top" % MAP), p.evaluer("innerHeight"), "in view")
        p.evaluer("location.hash = '#/chat'")
        p.attendre("!document.querySelector('.map-screen')")
        p.evaluer("location.hash = '#/projects/map/%s'" % self.project)  # a link kept since 2.2
        p.attendre("location.hash === '#/map/%s' && !!%s" % (self.project, SVG), 15)
        p.evaluer("location.hash = '#/map'")
        p.attendre(
            "document.querySelector('.map-screen select')?.value === %s" % js(T.appel("GET", "/projects")["current"])
        )
        self.assertEqual(p.erreurs, [])

    def test_6_the_decisions_of_the_project_are_listed_and_the_replaced_ones_apart(self):
        from lutin import proposals

        p = self.page
        old = memory_store.add(
            "Les essais se font le lundi",
            author="user",
            scope="project",
            project=self.project,
            kind="decision",
            source="test",
        )
        found = proposals.propose(
            "decision",
            {"scope": "project", "project": self.project},
            {"text": "Les essais se font le mardi", "replaces": old["id"]},
            evidence={"conversation": "0000a501", "first": 0, "last": 1},
            wait=True,
        )
        proposals.accept(found["id"])
        self.addCleanup(
            lambda: [
                memory_store.purge(m["id"])
                for s in ("active", "deleted")
                for m in memory_store.listing("project", self.project, s)
            ]
        )
        self.addCleanup(lambda: store.connection().execute("DELETE FROM proposals WHERE id = ?", (found["id"],)))
        p.aller(T.BASE + "/app/#/projects")
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && !!(%s)" % CARD, 15)
        p.evaluer("location.hash = %s" % js("#/projects/decisions/" + self.project))
        p.attendre("!!document.querySelector('.project .decisions .list li')")
        shown = p.evaluer("document.querySelector('.project .decisions .list').innerText")
        self.assertIn("Les essais se font le mardi", shown)
        self.assertNotIn("lundi", shown, "a replaced decision is not listed among the current ones")
        self.assertTrue(
            p.evaluer(
                "document.querySelector('.project .decisions .list a').getAttribute('href') === '#/chat/0000a501'"
            ),
            "the decision leads to the conversation it comes from",
        )
        p.evaluer("[...document.querySelectorAll('.project .decisions input')][1].click()")
        p.attendre("document.querySelector('.project .decisions .list').innerText.includes('lundi')")
        self.assertIn("remplacée le", p.evaluer("document.querySelector('.project .decisions .list').innerText"))
        self.assertEqual(p.erreurs, [])

    MENU = "document.querySelector('.menu-box')"

    def decide(self, text, replaces="", conversation="0000a501"):
        """A decision the person accepted, drawn from a conversation; its memory's id."""
        from lutin import proposals

        found = proposals.propose(
            "decision",
            {"scope": "project", "project": self.project},
            {"text": text, "replaces": replaces},
            evidence={"conversation": conversation, "first": 0, "last": 1},
            wait=True,
        )
        proposals.accept(found["id"])
        self.addCleanup(lambda: store.connection().execute("DELETE FROM proposals WHERE id = ?", (found["id"],)))
        return proposals.get(found["id"])["result"]["memory"]

    def forget_decisions(self):
        for status in ("active", "deleted"):
            for memory in memory_store.listing("project", self.project, status):
                memory_store.purge(memory["id"])

    def star(self, ident):
        return "(%s).querySelector('.star[data-id=\"%s\"]')" % (SVG, ident)

    def right_click(self, where):
        x, y = self.page.evaluer(
            "(() => { const e = %s, b = (e.querySelector('.dot') ?? e).getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()"
            % where
        )
        for kind in ("mousePressed", "mouseReleased"):
            self.page.commande("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="right", clickCount=1)
        self.page.attendre("!!" + self.MENU)

    def menu(self):
        return self.page.evaluer(
            "[...document.querySelectorAll('.menu-box .menu-line')].map(l => l.querySelector('.menu-label').firstChild.data)"
        )

    def pick(self, label):
        self.page.evaluer(
            "[...document.querySelectorAll('.menu-box .menu-line')].find(l => l.innerText.startsWith(%s)).click()"
            % js(label)
        )
        self.page.attendre("!" + self.MENU)

    def test_7_an_element_has_a_menu_with_the_mouse_and_with_the_keyboard(self):
        """The right click and Shift+F10 open the menu of an element, in the drawing and in the list; the focus comes back to it. A conversation is
        renamed there, and the map shows the new name without writing anything again."""
        p = self.page
        self.write_the_map()
        self.open_the_map()
        star = self.star("conv:0000a503")
        self.right_click(star + ".querySelector('.label')")  # its name is a part of it
        lines = self.menu()
        for line in (
            "Ouvrir la conversation",
            "Voir le texte",
            "Voir ses liens",
            "Centrer sur la carte",
            "Renommer…",
            "Supprimer…",
        ):
            self.assertIn(line, lines)
        self.axe("with the menu of an element open")
        self.assertTrue(
            p.evaluer(
                "(() => { const b = %s.getBoundingClientRect(); return b.top >= 0 && b.bottom <= innerHeight && b.right <= innerWidth; })()"
                % self.MENU
            ),
            "the menu is whole in the window",
        )
        self.key("Escape", "Escape", 27)
        p.attendre("!%s && document.activeElement === %s" % (self.MENU, star))

        p.commande(
            "Input.dispatchKeyEvent", type="keyDown", key="F10", code="F10", windowsVirtualKeyCode=121, modifiers=8
        )
        p.attendre("!!%s && %s.contains(document.activeElement)" % (self.MENU, self.MENU))
        self.pick("Voir ses liens")
        p.attendre("%s.querySelector('.node-card .links')?.innerText.includes('fait partie de')" % MAP)
        self.assertTrue(
            p.evaluer("document.activeElement.closest('.node-card') !== null"), "the reader is brought there"
        )
        self.axe("with the links of an element")

        self.right_click(star)
        self.pick("Renommer…")
        p.attendre("document.activeElement?.matches('.ask input')")
        self.assertEqual(p.evaluer("document.activeElement.value"), "Vanne du circuit")
        self.axe("with the renaming of a conversation")
        p.evaluer(
            "(() => { const i = document.activeElement; i.value = 'Vanne d\\'arrivée'; i.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        self.key("Enter", "Enter", 13, "\r")
        p.attendre(
            "!document.querySelector('.ask') && %s.getAttribute('aria-label') === \"Conversation : Vanne d'arrivée\""
            % star
        )
        self.assertEqual(store.read("0000a503")["titre"], "Vanne d'arrivée")
        self.assertEqual(map_jobs.pending(self.project), [], "a name writes no summary again")

        p.evaluer("%s.querySelector('input[value=list]').click()" % MAP)
        row = "%s.querySelector('.map-list tr[data-id=\"conv:0000a503\"] button')" % MAP
        p.attendre("!!" + row)
        self.right_click(row)
        self.assertIn("Renommer…", self.menu())
        self.key("Escape", "Escape", 27)
        p.attendre("!%s && document.activeElement === %s" % (self.MENU, row))
        self.key("ArrowUp", "ArrowUp", 38)
        self.assertTrue(
            p.evaluer(
                "document.activeElement !== %s && document.activeElement.closest('.map-list tbody') !== null" % row
            )
        )
        self.assertEqual(p.erreurs, [])

    def test_8_the_decisions_are_on_the_map_changed_revoked_and_brought_back(self):
        p = self.page
        self.addCleanup(self.forget_decisions)
        old = self.decide("Les essais se font le lundi")
        new = self.decide("Les essais se font le mardi", old)
        self.write_the_map()
        self.open_the_map()
        star = self.star("decision:" + new)
        p.attendre("!!" + star)
        self.assertEqual(
            p.evaluer("(%s).querySelectorAll('.star[data-level=decision]').length" % SVG), 1, "the past ones wait"
        )
        p.evaluer("%s.querySelector('.chip[data-kind=past]').click()" % MAP)
        p.attendre("!!" + self.star("decision:" + old))
        self.right_click(self.star("decision:" + old))
        self.assertNotIn("Révoquer…", self.menu(), "a replaced decision is no longer followed: nothing to revoke")
        self.key("Escape", "Escape", 27)
        p.attendre("!" + self.MENU)

        self.right_click(star)
        self.pick("Modifier…")
        p.attendre("document.activeElement?.matches('.ask textarea')")
        p.evaluer(
            "(() => { const i = document.activeElement; i.value = 'Les essais se font le jeudi'; i.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        p.evaluer("document.querySelector('.ask .button.primary').click()")
        p.attendre("!document.querySelector('.ask') && %s.getAttribute('aria-label').includes('jeudi')" % star)
        self.assertEqual(memory_store.get(new)["text"], "Les essais se font le jeudi")

        p.evaluer(star + ".dispatchEvent(new MouseEvent('click', {bubbles: true}))")
        p.attendre("!!%s.querySelector('.node-card')" % MAP)
        p.evaluer(
            "[...%s.querySelectorAll('.node-card .map-tabs button')].find(b => b.innerText === 'Historique').focus()"
            % MAP
        )
        p.attendre("%s.querySelectorAll('.node-card .versions li').length === 2" % MAP)
        self.assertIn(
            "mardi", p.evaluer("%s.querySelector('.node-card .versions').innerText" % MAP), "the old text stays"
        )
        self.axe("with the history of a decision")

        self.right_click(star)
        self.pick("Révoquer…")
        p.attendre("!!document.querySelector('.ask .button.danger')")
        self.assertEqual(memory_store.get(new)["status"], "active", "asking is not revoking")
        self.assertEqual(p.evaluer("document.activeElement.innerText"), "Annuler", "the safe answer has the focus")
        p.evaluer("document.querySelector('.ask .button.danger').click()")
        p.attendre("%s.classList.contains('past')" % star)
        self.assertEqual(memory_store.get(new)["status"], "deleted")
        p.evaluer("%s.querySelector('.notice .button').click()" % MAP)
        p.attendre("!%s.classList.contains('past')" % star)
        self.assertEqual(
            (memory_store.get(new)["status"], memory_store.get(new)["text"]), ("active", "Les essais se font le jeudi")
        )
        self.assertEqual(p.erreurs, [])

    def test_a_the_files_the_conversations_changed_are_on_the_map(self):
        """3.0 C.3: read from what each conversation keeps to put its files back; off the map until they are asked for."""
        for ident, files, date in (
            ("0000a501", ["src/pompe.py", "notes.md"], 1764000000),
            ("0000a502", ["src/pompe.py"], 1765000000),
        ):
            conversation = store.read(ident)
            conversation["annulables"] = [
                {"id": "20261201-100000-" + ident, "fichiers": files, "commandes": [], "date": date}
            ]
            store.write(conversation)
        said = T.appel("GET", "/projects/%s/files" % self.project)
        self.assertEqual(
            [(f["path"], [c["conversation"] for c in f["changed_by"]]) for f in said["files"]],
            [("src/pompe.py", ["0000a502", "0000a501"]), ("notes.md", ["0000a501"])],
        )
        self.assertEqual(said["more"], 0)
        p = self.page
        self.write_the_map()
        self.open_the_map()
        chip = MAP + "?.querySelector('.chip[data-kind=file]')"
        p.attendre("!!(%s)" % chip)
        self.assertEqual(p.evaluer("%s.textContent" % chip), "Fichiers2")
        self.assertEqual(len(self.stars("file")), 0, "asked for, not there at once")
        p.evaluer("%s.click()" % chip)
        p.attendre(SVG + "?.querySelectorAll('.star[data-level=file]').length === 2")
        self.assertEqual(p.evaluer(SVG + ".querySelectorAll('line.changed_in').length"), 3, "one line per conversation")
        p.evaluer("%s.dispatchEvent(new MouseEvent('click', {bubbles: true}))" % self.star("file:src/pompe.py"))
        card = MAP + "?.querySelector('.node-card')"
        p.attendre("(%s)?.textContent.includes('Modifié par 2 conversations')" % card)
        self.assertIn("src/pompe.py", p.evaluer("%s.textContent" % card))
        self.assertEqual(self.axe_violations(), [])
        self.right_click(self.star("file:src/pompe.py"))
        self.assertIn("Pompe qui fuit", self.menu())
        self.assertIn("Copier le chemin", self.menu())
        self.assertEqual(p.erreurs, [])

    def test_9_the_map_is_filtered_and_a_conversation_deleted_from_it_leaves_nothing(self):
        p = self.page
        self.write_the_map()
        self.open_the_map()
        kept = "[...(%s).querySelectorAll('.star:not(.back)')].map(s => s.dataset.id).sort()" % SVG
        p.evaluer(
            "(() => { const i = %s.querySelector('.search input'); i.value = 'reglage'; i.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % MAP
        )
        p.attendre("%s.length === 2" % kept)
        self.assertEqual(
            p.evaluer(kept), ["conv:0000a501", "project:" + self.project], "without the accent; the centre stays"
        )
        self.axe("on a filtered map")
        p.evaluer(
            "(() => { const i = %s.querySelector('.search input'); i.value = ''; i.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % MAP
        )
        p.attendre("%s.length === 6" % kept)
        self.right_click(self.star("conv:0000a503"))
        self.pick("Ne montrer que ses liens")
        p.attendre("%s.length === 3" % kept)
        p.evaluer("%s.querySelector('.found .chip').click()" % MAP)
        p.attendre("%s.length === 6" % kept)
        p.evaluer("%s.querySelector('.chip[data-kind=topic]').click()" % MAP)
        p.attendre("(%s).querySelectorAll('.star[data-level=topic]').length === 0" % SVG)
        self.assertEqual(len(self.stars("conversation")), 3, "they hang from the project then")
        p.evaluer("%s.querySelector('.chip[data-kind=topic]').click()" % MAP)

        self.right_click(self.star("conv:0000a503"))
        self.pick("Supprimer…")
        p.attendre("!!document.querySelector('.delete-conversation')")
        self.assertIsNotNone(store.read("0000a503"), "asking is not deleting")
        p.evaluer("document.querySelector('.delete-conversation .confirm-delete').click()")
        p.attendre("%s?.innerText.includes('est supprimée')" % (MAP + ".querySelector('.notice')"))
        p.attendre("!" + self.star("conv:0000a503"))
        self.assertIsNone(store.read("0000a503"))
        self.assertNotIn("vanne", json.dumps(map_jobs.nodes(self.project)).lower(), "nothing of it stays in the map")
        self.assertEqual(p.erreurs, [])


if __name__ == "__main__":
    unittest.main()
