"""The files and the conversations of a project, « This conversation » and what stands over the field, in a real Chrome against a real server
(the harness of tests/test_web_app_chat.py): one list for the files wherever they are shown, each opened, changed, renamed, deleted and put
back; every note over the field can be closed; a plan being followed is one line. Skipped without a build of the interface or a browser."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

from lutin import produced_files, progress_sheet

T, js = W.T, W.js


def button(scope, text):
    return "[...document.querySelectorAll(%s)].find(b => b.innerText.trim().startsWith(%s))" % (js(scope), js(text))


class TheListsOfAProject(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    eventually = W.Chat.eventually
    press = W.Chat.press

    def picture(self, name):
        self.page.attendre(W.SETTLED)  # a page fades in: a picture is taken once it is there
        W.Chat.picture(self, name)

    axe_violations = W.Chat.axe_violations
    axe = W.Chat.axe

    def setUp(self):
        p = self.page
        p.commande("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)
        self.addCleanup(p.commande, "Emulation.clearDeviceMetricsOverride")
        p.erreurs.clear()
        settings, folder = (Path(tempfile.mkdtemp(prefix="lutin-files-")) for _ in range(2))
        for made in (settings, folder):
            self.addCleanup(shutil.rmtree, made, True)
        (settings / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(T.A.ROOT)}}), encoding="utf-8"
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(settings / "config.json")})
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(T.A.set_root, T.A.ROOT)
        self.folder = folder.resolve()
        (self.folder / "notes").mkdir()
        (self.folder / "index.html").write_text("<p>Bonjour</p>\n", encoding="utf-8")
        (self.folder / "notes/idées.md").write_text("# Idées\n", encoding="utf-8")
        (self.folder / ".env").write_text("X=1", encoding="utf-8")
        listed = T.A.add_work(str(self.folder), "Flipper")["liste"]
        self.project = next(entry["id"] for entry in listed if entry["nom"] == "Flipper")
        T.A.choose_work(self.project)

    def conversation(self, title):
        c = T.A.conv_new()
        c["titre"], c["travail"] = title, self.project
        c["messages"] = [{"role": "user", "content": "Fais un flipper"}, {"role": "assistant", "content": "Voilà."}]
        T.A.conv_write(c)
        self.addCleanup(lambda: (progress_sheet.delete(c["id"]), T.A.conv_exists(c["id"]) and T.A.conv_delete(c["id"])))
        return c

    def visit(self, address, ready):
        p = self.page
        p.aller(T.BASE + "/app/" + address)
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && (%s)" % ready, 10)

    def fill(self, selector, text):
        self.page.attendre("!!document.querySelector(%s)" % js(selector))
        self.page.evaluer(
            "(() => { const box = document.querySelector(%s); box.focus(); box.value = %s; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % (js(selector), js(text))
        )

    def row(self, name):
        return "[...document.querySelectorAll('.file-row')].find(r => r.innerText.includes(%s))" % js(name)

    def choose(self, name, action):
        """One line of the « … » menu of a file."""
        self.press(self.row(name) + "?.querySelector('.more')")
        self.page.attendre("!!%s" % button(".menu-box [role=menuitem]", action))
        # bits-ui answers the pointer, then the click
        self.page.evaluer("(%s).click()" % button(".menu-box [role=menuitem]", action))
        self.page.attendre("!document.querySelector('.menu-box')")

    def clean(self):
        self.assertEqual(self.page.erreurs, [])
        self.assertEqual(self.page.evaluer("window.__violations"), [])

    def test_1_the_files_of_a_project_are_opened_changed_renamed_deleted_and_put_back(self):
        p = self.page
        self.visit("#/projects/overview/" + self.project, "document.querySelectorAll('.figures a.figure').length >= 2")
        self.picture("files-1-overview")
        self.press("document.querySelector('.figures a[href*=\"/files/\"]')")
        p.attendre("document.querySelectorAll('.file-row').length === 2")
        said = p.evaluer("document.querySelector('.files-browser').innerText")
        self.assertIn("index.html", said)
        self.assertIn("notes", said)
        self.assertFalse(
            p.evaluer("!!(%s).querySelector('.act.open')" % self.row(".env")), "a file of keys is not opened"
        )
        self.picture("files-2-list")
        self.axe("on the files of a project")
        self.press("document.querySelector('.folder button')")
        p.attendre("document.querySelector('.file-row')?.innerText.includes('idées.md')")
        self.press(self.row("idées.md") + "?.querySelector('.edit')")
        p.attendre("document.querySelector('.file-editor textarea')?.value === '# Idées\\n'")
        self.fill(".file-editor textarea", "# Idées\n- un flipper\n")
        self.picture("files-3-editor")
        self.axe("on the editor of a file")
        self.press("document.querySelector('.file-editor .button.primary')")
        p.attendre("document.querySelector('.file-editor .said').innerText === 'Enregistré.'")
        self.assertIn("un flipper", (self.folder / "notes/idées.md").read_text(encoding="utf-8"))
        self.press(button(".file-editor header .button", "Fermer"))
        p.attendre("!document.querySelector('.file-editor')")
        self.choose("idées.md", "Renommer")
        self.fill(".ask input", "plan.md")
        self.press("document.querySelector('.ask .button.primary')")
        p.attendre("!!(%s)" % self.row("plan.md"))
        self.choose("plan.md", "Supprimer")
        self.press("document.querySelector('.ask .button.danger')")
        p.attendre("document.querySelector('.files-browser .notice').innerText.includes('corbeille')")
        self.assertFalse((self.folder / "notes/plan.md").exists())
        self.press("document.querySelector('.files-browser .notice .link')")
        p.attendre("!!(%s)" % self.row("plan.md"))
        self.assertTrue((self.folder / "notes/plan.md").is_file())
        self.fill(".files-browser .find input", "index")
        self.press("document.querySelector('.files-browser .steps button')")
        self.fill(".files-browser .find input", "plan")
        p.attendre("document.querySelectorAll('.file-row').length === 1 && !!(%s)" % self.row("plan.md"))
        self.assertIn("notes", p.evaluer("(%s).innerText" % self.row("plan.md")), "where it was found")
        self.clean()

    def test_2_the_conversations_of_a_project_are_found_and_changed_from_its_page(self):
        p = self.page
        first, second = self.conversation("Un flipper"), self.conversation("Des factures")
        self.visit(
            "#/projects/conversations/" + self.project, "document.querySelectorAll('.conversations li').length === 2"
        )
        self.picture("files-4-conversations")
        self.axe("on the conversations of a project")
        self.fill(".conversations .find input", "flip")
        p.attendre("document.querySelectorAll('.conversations li').length === 1")
        self.press("document.querySelector('.conversations li .more')")
        self.page.attendre("!!%s" % button(".menu-box [role=menuitem]", "Renommer"))
        p.evaluer("(%s).click()" % button(".menu-box [role=menuitem]", "Renommer"))
        self.fill(".ask input", "Flipper 98")
        self.press("document.querySelector('.ask .button.primary')")
        p.attendre("document.querySelector('.conversations li')?.innerText.includes('Flipper 98')")
        self.assertEqual(T.A.conv_read(first["id"])["titre"], "Flipper 98")
        self.press("document.querySelector('.conversations li a')")
        p.attendre("document.querySelector('.main h1')?.innerText === 'Flipper 98'")
        self.assertNotEqual(first["id"], second["id"])
        self.clean()

    def test_3_this_conversation_shows_its_files_and_its_folder_follows_its_title(self):
        p = self.page
        c = self.conversation("Un flipper")
        own = self.folder / produced_files.place_of(c)["path"]
        own.mkdir(parents=True)
        (own / "flipper.html").write_text("<p>jeu</p>", encoding="utf-8")
        produced_files.save([produced_files.entry(self.folder / "index.html")], c["id"])
        self.visit("#/chat/" + c["id"], "!!document.querySelector('.tools-button')")
        self.press("document.querySelector('.tools-button')")
        p.attendre("!!(%s) && !!(%s)" % (self.row("flipper.html"), self.row("index.html")))
        said = p.evaluer("document.querySelector('.conversation-tools').innerText")
        self.assertIn("Le dossier de cette conversation", said)
        self.assertIn("Écrits ailleurs dans le projet", said)
        self.picture("files-5-panel")
        self.axe("on the files of a conversation")
        for part, words in (("follow", "Fiche de suivi"), ("share", "Exporter"), ("more", "Rejouer")):
            self.press("document.querySelector('#tools-tab-%s')" % part)
            p.attendre("document.querySelector('#tools-body').innerText.includes(%s)" % js(words))
            self.picture("files-6-" + part)
            self.axe("on the part « %s » of the panel" % part)
        self.press("document.querySelector('#tools-tab-files')")
        self.press("document.querySelector('.rename-button')")
        self.fill("#title", "Mon grand flipper")
        p.evaluer("document.querySelector('form.rename').requestSubmit()")
        p.attendre("document.querySelector('.main h1')?.innerText === 'Mon grand flipper'")
        self.eventually(
            lambda: (
                [f.name.rsplit("-", 1)[0] for f in (self.folder / "conversations").iterdir()] == ["mon-grand-flipper"]
            ),
            "the folder took the name of the conversation",
        )
        p.attendre("!!(%s)" % self.row("flipper.html"))
        self.press("document.querySelector('.conversation-tools header .close')")
        p.attendre("!document.querySelector('.conversation-tools')")
        self.clean()

    def test_4_a_plan_is_one_line_that_can_be_closed_and_leaves_once_done(self):
        p = self.page
        c = self.conversation("Un plan")
        progress_sheet.set_structure(c["id"], {"goal": ["Un jeu"], "steps": ["Dessiner la table", "Ajouter la bille"]})
        self.visit("#/chat/" + c["id"], "!!document.querySelector('.dock .progress')")
        self.assertIn("Dessiner la table", p.evaluer("document.querySelector('.dock .progress').innerText"))
        self.press("document.querySelector('.dock .progress .fold')")
        p.attendre("document.querySelector('.dock .progress').innerText.includes('rien à valider')")
        self.picture("files-7-plan")
        self.axe("on the plan being followed")
        self.press("document.querySelector('.dock .progress .link')")
        p.attendre("!!document.querySelector('.conversation-tools .splan')")
        self.press("document.querySelector('.conversation-tools header .close')")
        self.press("document.querySelector('.dock .progress .close-note')")
        p.attendre("!document.querySelector('.dock .progress')")
        self.visit("#/chat/" + c["id"], "document.querySelectorAll('.thread > li').length === 2")
        self.assertFalse(p.evaluer("!!document.querySelector('.dock .progress')"), "closed: it does not come back")
        self.clean()

    def test_5_the_conversation_uses_the_room_it_has_and_a_long_code_is_folded(self):
        p = self.page
        c = self.conversation("Du code")
        code = "\n".join(f"line_{n} = {n}" for n in range(200))
        c["messages"][1]["content"] = f"Voici :\n```python\n{code}\n```\nFin."
        T.A.conv_write(c)
        widths = []
        for width in (1280, 1920, 2560):
            p.commande(
                "Emulation.setDeviceMetricsOverride", width=width, height=1000, deviceScaleFactor=1, mobile=False
            )
            self.visit("#/chat/" + c["id"], "!!document.querySelector('.code .fold')")
            widths.append(p.evaluer("document.querySelector('.thread').getBoundingClientRect().width"))
            self.assertTrue(
                p.evaluer(
                    "document.querySelector('.scroll').scrollWidth <= document.querySelector('.scroll').clientWidth"
                )
            )
            self.picture(f"files-8-width-{width}")
        self.assertLess(widths[0], widths[1], widths)
        self.assertGreaterEqual(widths[1], 1100, widths)
        self.assertLessEqual(widths[2], 1200, "a line can still be read")
        self.assertLess(p.evaluer("document.querySelector('.code .view').clientHeight"), 450)
        self.press("document.querySelector('.code .fold')")
        p.attendre("document.querySelector('.code .view').clientHeight > 2000")
        self.press("document.querySelector('.code .fold')")
        p.attendre("document.querySelector('.code .view').clientHeight < 450")
        self.clean()

    def test_6_on_a_phone_everything_keeps_its_place(self):
        p = self.page
        c = self.conversation("Un flipper")
        own = self.folder / produced_files.place_of(c)["path"]
        own.mkdir(parents=True)
        (own / "un-nom-de-fichier-vraiment-tres-long-pour-un-telephone.html").write_text("x", encoding="utf-8")
        progress_sheet.set_structure(c["id"], {"goal": ["Un jeu"], "steps": ["Dessiner la table", "Ajouter la bille"]})
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        for name, address, ready in (
            ("chat", "#/chat/" + c["id"], "!!document.querySelector('.dock .progress')"),
            ("files", "#/projects/files/" + self.project, "!!document.querySelector('.file-row')"),
            (
                "conversations",
                "#/projects/conversations/" + self.project,
                "!!document.querySelector('.conversations li')",
            ),
        ):
            self.visit(address, ready)
            self.picture("files-9-phone-" + name)
            self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth"), 390, name)
            self.axe("on a phone: " + name)
        self.visit("#/chat/" + c["id"], "!!document.querySelector('.tools-button')")
        self.press("document.querySelector('.tools-button')")
        p.attendre("!!document.querySelector('.conversation-tools .file-row')")
        self.picture("files-9-phone-panel")
        self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth"), 390)
        self.axe("on a phone: this conversation")
        self.clean()

    def test_7_a_device_of_a_container_reads_what_is_in_use_and_what_to_run(self):
        """The choice in use was drawn as a greyed one, close to an empty box, above a button nobody could press."""
        from lutin import access
        from lutin.api_v1 import access_control

        of_access, of_devices = access_control._access_view, access_control._devices_view
        network = {"level": "network", "restart_needed": False, "can_change": False}
        paired = [
            {"id": "abcdef1234", "name": "Un PC", "paired_at": 1.0e9, "seen_at": 1.7e9, "write": True},
            {"id": "bbcdef1234", "name": "Un téléphone", "paired_at": 1.0e9, "seen_at": 1.7e9, "write": False},
        ]
        for patched in (
            mock.patch.object(access, "in_docker", lambda: True),
            mock.patch.object(access, "restart_needed", lambda: True),
            mock.patch.object(T.A.Handler, "_strict_configurator", lambda handler: False),
            mock.patch.object(T.A.Handler, "_configurator", lambda handler: False),
            mock.patch.object(access_control, "_access_view", lambda request: of_access(request) | network),
            mock.patch.object(
                access_control,
                "_devices_view",
                lambda: of_devices() | {"level": "network", "pairing_possible": True, "devices": paired},
            ),
        ):
            patched.start()
            self.addCleanup(patched.stop)
        p = self.page
        self.visit(
            "#/machines/devices",
            "!!document.querySelector('.access .levels') && !!document.querySelector('.devices .list')",
        )
        self.assertIn(
            "Mon réseau local en cours", " ".join(p.evaluer("document.querySelector('.access .now').innerText").split())
        )
        self.assertFalse(
            p.evaluer("!!document.querySelector('.access :is(input, .button), .devices input')"),
            "nothing one cannot press",
        )
        said = p.evaluer("document.querySelector('.devices').innerText")
        for words in ("Peut écrire", "Lecture seule", "devices write bbcdef1234", "lutin pin --write"):
            self.assertIn(words, said)
        self.assertIn("docker restart lutin", p.evaluer("document.querySelector('.restart-needed').innerText"))
        self.picture("files-10-access")
        self.axe("on the access of a container")
        self.clean()

    def test_8_a_code_typed_at_the_address_of_a_conversation_opens_it(self):
        """An address with a « # » replaced by itself loads nothing: the right code left the page of the code on screen."""
        from lutin import security

        conv = self.conversation("Après le code")
        for patched in (
            mock.patch.object(T.A.SECURITY, "niveau", security.RESEAU),
            mock.patch.object(T.A.Handler, "_on_this_machine", lambda handler: False),
        ):
            patched.start()
            self.addCleanup(patched.stop)
        p = self.page
        self.addCleanup(p.commande, "Network.clearBrowserCookies")
        self.addCleanup(T.A.DEVICES.revoquer)
        p.aller(T.BASE + "/#/chat/" + conv["id"])
        p.attendre("!!document.querySelector('#pin')")
        self.assertIn("lutin pin --write", p.evaluer("document.body.innerText"))
        code = T.A.DEVICES.nouveau_pin(write=True)
        p.evaluer("document.querySelector('#pin').value = %s" % js(code))
        self.press("document.querySelector('#f button')")
        p.attendre("!!document.querySelector('.composer textarea, .dock textarea')")
        self.assertTrue(p.evaluer("location.hash").endswith(conv["id"]))

    def test_9_a_link_pressed_while_a_conversation_is_read_is_followed(self):
        """The address changes at the press, the screen a moment later: a conversation read in between took its address back, and the press was lost."""
        first, second = self.conversation("La première"), self.conversation("La seconde")
        self.visit("#/chat/" + first["id"], "document.querySelector('header h1')?.innerText === 'La première'")
        p = self.page
        # the press falls exactly there: once the answer has come, before the page takes it
        p.evaluer(
            "(() => { const real = Response.prototype.json; window.__pressed = false; Response.prototype.json = async function () {"
            " const read = await real.call(this); if (!window.__pressed && this.url.endsWith(%s)) { window.__pressed = true; location.hash = '#/settings'; }"
            " return read; }; })()" % js("/conversations/" + second["id"])
        )
        p.evaluer(
            "[...document.querySelectorAll('.list .entry')].find(e => e.innerText.includes('La seconde')).click()"
        )
        p.attendre("window.__pressed")
        p.attendre("document.querySelector('main')?.innerText.includes('Un changement est gardé')", 8)
        self.assertEqual(p.evaluer("location.hash"), "#/settings")
        self.clean()


if __name__ == "__main__":
    unittest.main()
