"""What a demanding first user saw (3.0): the top bar after its project is removed, the « / » list under the arrows, the focus that comes back, the
cards of the creations, the map with nothing on it, the Log on a tablet, the room left in a note, the words found, the spaces of French. A real
Chrome on the real server, the harness of tests/test_web_app_chat.py."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)
from test_web_app_journal import send  # noqa: E402

from lutin import creations, locality, map_jobs, store  # noqa: E402  (after the harness: it prepares the data folder)

T, js = W.T, W.js
MESSAGE = "document.querySelector('#message')"
OPTIONS = "[...document.querySelectorAll('#slash-list [role=option]')]"
TAGS = """<!doctype html><html><head><style>body{background:#fff7ed}</style><script>window.__ran = true</script></head>
<body><h1>Chez Lucie</h1><p>Cuisine du march\u00e9</p><img src="x.png" onerror="window.__ran = true"><button>R\u00e9server</button></body></html>"""


class Look(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations
    press = W.Chat.press

    def setUp(self):
        self.page.commande("Emulation.clearDeviceMetricsOverride")
        self.page.erreurs.clear()
        self.page.evaluer("location.hash = '#/chat'")
        self.page.attendre("!!" + MESSAGE)

    def clean(self):
        self.assertEqual(self.page.erreurs, [])
        self.assertEqual(self.page.evaluer("window.__violations"), [])

    def width(self, width, height=900):
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False
        )

    def put(self, selector, text):
        self.page.evaluer(
            "(() => { const box = document.querySelector(%s); box.focus(); box.value = %s; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % (js(selector), js(text))
        )

    def key(self, key, code, text=""):
        for kind in ("keyDown", "keyUp"):
            extra = {"text": text} if kind == "keyDown" and text else {}
            self.page.commande(
                "Input.dispatchKeyEvent", type=kind, key=key, code=key, windowsVirtualKeyCode=code, **extra
            )

    def stored(self, title, *messages):
        c = T.A.conv_new()
        c["titre"] = title
        c["messages"] = [{"role": "user", "content": text} for text in messages] or [{"role": "user", "content": "x"}]
        store.write(c)
        self.addCleanup(lambda: T.A.conv_exists(c["id"]) and T.A.conv_delete(c["id"]))
        return c["id"]

    def project(self, name):
        """A project of its own configuration, chosen; nothing of this machine's list is touched."""
        root = T.A.ROOT
        settings, folder = (Path(tempfile.mkdtemp(prefix="lutin-look-")) for _ in range(2))
        for made in (settings, folder):
            self.addCleanup(shutil.rmtree, made, True)
        (settings / "config.json").write_text(json.dumps({"emplacements": {"travail": str(root)}}), encoding="utf-8")
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(settings / "config.json")})
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(T.A.set_root, root)
        ident = next(entry["id"] for entry in T.A.add_work(str(folder), name)["liste"] if entry["nom"] == name)
        T.A.choose_work(ident)
        self.page.evaluer("dispatchEvent(new Event('lutin-project-chosen'))")
        self.page.attendre("document.querySelector('.project-name').innerText === %s" % js(name))
        return ident

    def test_the_top_bar_forgets_the_project_removed_from_the_list(self):
        p = self.page
        ident = self.project("Look removed")
        p.evaluer("location.hash = %s" % js("#/projects/folder/" + ident))
        self.press("document.querySelector('.project-folder .button.danger')")
        self.press("document.querySelector('.projects .confirm .danger')")
        p.attendre("!document.querySelector('.projects').innerText.includes('Look removed')")
        p.attendre("document.querySelector('.project-name').innerText !== 'Look removed'")
        self.clean()

    def test_the_commands_are_chosen_with_the_arrows_and_say_what_follows_them(self):
        p = self.page
        self.put("#message", "/")
        p.attendre(OPTIONS + ".length > 5")
        marked = OPTIONS + ".filter(o => o.getAttribute('aria-selected') === 'true').map(o => o.id)"
        self.assertEqual(p.evaluer(marked), [p.evaluer(MESSAGE + ".getAttribute('aria-activedescendant')")])
        self.assertNotIn("[", p.evaluer("document.querySelector('#slash-list').innerText"), "no notation of a manual")
        self.axe("with the list of the commands open")
        self.key("ArrowDown", 40)
        p.attendre(OPTIONS + "[1].getAttribute('aria-selected') === 'true'")
        self.key("ArrowUp", 38)
        self.key("ArrowUp", 38)
        p.attendre(OPTIONS + ".at(-1).getAttribute('aria-selected') === 'true'")
        self.assertEqual(p.evaluer(MESSAGE + ".value"), "/", "the arrows moved in the list, not in the history")
        self.put("#message", "/ai")
        p.attendre(OPTIONS + ".length > 0 && " + OPTIONS + "[0].innerText.includes('/aide')")
        self.key("Tab", 9)
        p.attendre(MESSAGE + ".value.startsWith('/aide')")
        self.assertTrue(p.evaluer("document.activeElement === " + MESSAGE))
        self.put("#message", "/")
        p.attendre(OPTIONS + ".length > 0")
        self.key("Escape", 27)
        p.attendre(OPTIONS + ".length === 0")
        self.put("#message", "")
        self.clean()

    def test_the_focus_comes_back_where_it_was_after_a_dialog(self):
        p = self.page
        ident = self.stored("Look focus")
        p.evaluer("window.__old = true; location.hash = %s; location.reload()" % js("#/chat/" + ident))
        entry = "[...document.querySelectorAll('.list .entry')].find(e => e.innerText.includes('Look focus'))"
        p.attendre("!window.__old && !!(%s)" % entry)
        more = "(%s).closest('li').querySelector('.more')" % entry
        line = "[...document.querySelectorAll('.menu-box .menu-line')].find(e => e.innerText.includes('Supprimer'))"
        for button in (".actions .button:not(.danger)", ".confirm-delete"):
            p.evaluer("(b => { b.focus(); b.click(); })(%s)" % more)
            self.press(line)
            self.press("document.querySelector('.delete-conversation %s')" % button)
            p.attendre("!document.querySelector('.delete-conversation') && document.activeElement !== document.body")
        p.attendre("!(%s)" % entry)
        self.clean()

    def test_a_card_shows_what_the_creation_looks_like_and_runs_nothing_of_it(self):
        p = self.page
        conversation = self.stored("Look creations")
        creations.create(conversation, "page", "Le menu", TAGS)
        creations.create(conversation, "document", "La lettre", "# Titre\n\n- [x] **fait**\n- [ ] \u00e0 faire\n")
        creations.create(conversation, "diagram", "Le chemin", "flowchart LR\n  A[Demande] --> B{Accord ?}")
        p.evaluer("location.hash = '#/creations'")
        p.attendre("document.querySelectorAll('.cards .card .stage').length === 3")
        shown = p.evaluer("document.querySelector('.cards').innerText")
        for text in ("Chez Lucie", "R\u00e9server", "fait", "Demande"):
            self.assertIn(text, shown)
        for raw in ("<", "**", "- [", "-->", "__ran"):
            self.assertNotIn(raw, shown, "the source is not what a person recognises")
        self.assertEqual(p.evaluer("document.querySelectorAll('.cards :is(iframe, script, img)').length"), 0)
        self.assertFalse(p.evaluer("!!window.__ran"))
        self.axe("on the cards of the creations")
        self.clean()

    def test_an_empty_map_says_what_it_will_be_and_how_to_start(self):
        p = self.page
        ident = self.project("Look map")
        self.addCleanup(map_jobs.clear, ident)
        self.addCleanup(map_jobs.set_state, ident, map_jobs.OFF)
        p.evaluer("location.hash = %s" % js("#/map/" + ident))
        self.press("document.querySelector('.map-empty .button.primary')")  # turned on from here
        p.attendre("document.querySelector('.map-empty a.button.primary')?.getAttribute('href') === '#/chat'")
        self.assertEqual(map_jobs.state(ident), map_jobs.ON)
        self.assertEqual(
            p.evaluer("document.querySelectorAll('.map-empty .button.primary').length"), 1, "one next step"
        )
        self.axe("on an empty map")
        self.press("document.querySelector('.map-empty .off')")
        p.attendre("!document.querySelector('.map-empty .off')")
        self.assertEqual(map_jobs.state(ident), map_jobs.OFF)
        self.clean()

    def test_the_map_without_a_project_leads_to_the_first_one(self):
        p = self.page
        p.evaluer("location.hash = '#/map'")
        p.attendre("document.querySelector('.map-empty a.button.primary')?.getAttribute('href') === '#/projects'")
        self.assertEqual(p.evaluer("document.querySelectorAll('.map-empty :is(a, button)').length"), 1, "one next step")
        self.axe("on the map without a project")
        self.clean()

    def test_the_log_fits_a_tablet(self):
        p = self.page
        send(0.1, locality.INTERNET, "Mistral", "a-model-with-a-long-name")
        self.width(820, 1180)
        p.evaluer("location.hash = '#/journal/timeline'")
        p.attendre("document.querySelectorAll('.timeline .axis span').length > 1")
        self.assertEqual(
            p.evaluer(
                """(() => { const boxes = [...document.querySelectorAll('.timeline .axis > *')].filter(e => e.innerText.trim()).map(e => e.getBoundingClientRect());
              return boxes.some((a, i) => boxes.some((b, j) => i < j && a.left < b.right && b.left < a.right)); })()"""
            ),
            False,
            "two hours of the axis are never one on the other",
        )
        p.evaluer("location.hash = '#/journal/sends'")
        p.attendre("!!document.querySelector('.sends tbody tr')")
        self.assertEqual(
            p.evaluer(
                "[...document.querySelectorAll('.sends *')].filter(e => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX === 'auto').length"
            ),
            0,
            "nothing of the sends is behind a horizontal bar",
        )
        self.clean()

    def test_a_note_says_the_room_that_is_left(self):
        p = self.page
        p.evaluer("location.hash = '#/memory/memories'")
        p.attendre("!!document.querySelector('#mcentre-text')")
        self.put("#mcentre-text", "a" * 200)
        self.assertFalse(p.evaluer("!!document.querySelector('#mcentre-room')"))
        self.put("#mcentre-text", "a" * 580)
        p.attendre("document.querySelector('#mcentre-room')?.innerText === '580 caract\u00e8res sur 600'")
        self.assertEqual(p.evaluer("document.querySelector('#mcentre-text').maxLength"), 600)
        self.put("#mcentre-text", "")
        self.clean()

    def test_the_words_of_a_search_are_marked_in_its_results(self):
        p = self.page
        self.stored("Look search", "La r\u00e9colte des Topinambours commence en novembre")
        self.put(".list input[type=search]", "topinambour")
        p.attendre("document.querySelector('.list .extract mark')?.innerText === 'Topinambours'")
        self.put(".list input[type=search]", "")
        self.clean()

    def test_a_part_opens_at_its_top_and_is_shown_once_it_is_read(self):
        """One area scrolls for every screen: the next part opened as far down as the last one was read. And a part is out of sight while its first data
        comes (lib/settle.ts), never for good."""
        p = self.page
        p.evaluer("location.hash = '#/settings/safety'")
        p.attendre(
            "document.querySelector('.settings .content')?.dataset.settling === undefined && document.querySelectorAll('.settings .content > *').length > 3"
        )
        p.evaluer("document.getElementById('main').scrollTo(0, 400)")
        p.attendre("document.getElementById('main').scrollTop > 100")
        p.evaluer("location.hash = '#/settings/tools'")
        p.attendre("document.querySelector('.settings a[aria-current=page]')?.getAttribute('href').endsWith('/tools')")
        self.assertEqual(p.evaluer("document.getElementById('main').scrollTop"), 0)
        p.attendre("getComputedStyle(document.querySelector('.settings .content')).opacity === '1'")
        self.clean()

    def test_a_french_mark_stays_on_the_line_of_its_word(self):
        p = self.page
        p.attendre("!!document.querySelector('.welcome h1, .welcome h2')")
        title = "[...document.querySelector('.welcome :is(h1, h2)').childNodes].map(n => n.nodeValue || '').join('')"
        self.assertIn("\u00a0?", p.evaluer(title))
        self.clean()


if __name__ == "__main__":
    unittest.main()
