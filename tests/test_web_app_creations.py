"""The creation area (ADR 0062) in a real Chrome against a real server: the card in the thread, the document drawn, edited, one passage changed,
the versions, a page that runs in its frame and can reach nothing, a long answer opened beside, the library. The model is replaced by its
answers. Skipped without a build of the interface or without a browser. SHOTS=<folder> keeps a picture of each state."""

import base64
import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T

import cdp  # noqa: E402
from lutin import change_review, creations, store, web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, WATCH  # noqa: E402
from test_web_app_online import SETTLED  # noqa: E402

LETTER = """# Letter to the town hall

Dear mayor,

The road of the mill is **in a very bad state** and it is dangerous for the children who walk to school.

## What we ask

- fill the holes before the winter
- add a light at the crossing

Best regards."""
PAGE = """<!doctype html>
<html><head><title>Counter</title><style>body{font-family:sans-serif;display:grid;place-items:center;height:90vh;background:#eef}
button{font-size:2rem;padding:1rem 2rem;border-radius:1rem}</style></head>
<body><button id="b">0</button><script>
let n = Number(localStorage.getItem('n') || 0);
b.onclick = () => { b.textContent = ++n; localStorage.setItem('n', n); };
let cookie = 'none'; try { cookie = document.cookie; } catch (e) { cookie = 'refused'; }
let above = 'read'; try { above = String(parent.document.title); } catch (e) { above = 'refused'; }
document.title = cookie + ' ' + above;
fetch('/api/v1/status').then(() => { b.textContent = 'reached'; }, () => { b.dataset.net = 'refused'; });
%s
</script></body></html>"""
# What a policy does not stop: each line would open a socket or a connection to the port given
WAYS_OUT = """<!doctype html><html><head><link rel="preconnect" href="http://127.0.0.1:%(tcp)d">
<script>const RTC = "const p = new (window.RTCPeerConnection || window.webkitRTCPeerConnection)({iceServers: [{urls: 'stun:127.0.0.1:%(udp)d'}]});"
  + "p.createDataChannel('x'); p.createOffer().then(o => p.setLocalDescription(o));";
const inside = "<script>" + RTC + "<" + "/script>", quoted = inside.replaceAll('"', "&quot;");</script></head>
<body><h1>Here</h1><div id="made"></div><div id="host"></div>
<iframe srcdoc="&lt;script&gt;const p = new RTCPeerConnection({iceServers: [{urls: 'stun:127.0.0.1:%(udp)d'}]});p.createDataChannel('x');p.createOffer().then(o => p.setLocalDescription(o));&lt;/script&gt;"></iframe>
<script>try { eval(RTC); } catch (e) { }</script>
<script>const f = document.createElement("iframe"); f.srcdoc = inside; document.body.append(f);</script>
<script>host.attachShadow({mode: "closed"}).innerHTML = '<iframe srcdoc="' + quoted + '"></iframe>';</script>
<script>const g = document.createElementNS("http://www.w3.org/1999/xhtml", "x:iframe"); g.setAttribute("srcdoc", inside); document.body.append(g);</script>
<script>const l = document.createElement("link"); l.rel = "preconnect"; l.href = "http://127.0.0.1:%(tcp)d"; document.head.append(l);</script>
<script>const x = new DOMParser().parseFromString('<x:link xmlns:x="http://www.w3.org/1999/xhtml" rel="preconnect" href="http://127.0.0.1:%(tcp)d"/>', "application/xml");
document.body.append(document.importNode(x.documentElement, true));</script>
<script>made.innerHTML = "<b>done</b>"; alert(made.innerText + ", left: " + document.querySelectorAll("iframe, link").length);</script></body></html>"""
LONG = (
    "# A guide\n\n"
    + "This paragraph explains one thing about the subject, slowly and clearly. " * 30
    + "\n\n```html\n<h1>Hi</h1>\n```\n"
)


class Creations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1500,900")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def js(self, expression):
        return self.page.evaluer(expression)

    def wait(self, expression):
        self.page.attendre(expression)

    def text(self, where):
        return self.js("(document.querySelector(%s) || {innerText: ''}).innerText" % json.dumps(where))

    def press(self, words, inside="document"):
        button = (
            "[...(%s?.querySelectorAll('button, [role=menuitem]') ?? [])].find(b => b.innerText.trim().startsWith(%s) && !b.disabled)"
            % (
                inside,
                json.dumps(words),
            )
        )
        self.wait("!!(%s)" % button)
        self.js("(%s).click()" % button)

    def menu(self, name, line):
        """Opens a menu of the panel (bits-ui listens to the pointer) and chooses a line."""
        self.wait("!document.querySelector('.menu-box')")
        x, y = self.js(
            "(() => { const r = document.querySelector(%s).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()"
            % json.dumps('.creation-panel button[aria-label*="%s"]' % name)
        )
        for kind in ("mousePressed", "mouseReleased"):
            self.page.commande("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
        self.wait("!!document.querySelector('.menu-box')")
        item = (
            "[...document.querySelectorAll('.menu-box [role=menuitem]')].find(b => b.innerText.includes(%s))"
            % json.dumps(line)
        )
        self.wait("!!(%s)" % item)
        self.js(
            "(() => { const i = %s; i.dispatchEvent(new PointerEvent('pointerup', {bubbles: true, button: 0})); i.click(); })()"
            % item
        )

    def shot(self, name):
        if os.environ.get("SHOTS"):
            self.page.attendre(SETTLED)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(os.environ["SHOTS"]).mkdir(parents=True, exist_ok=True)
            Path(os.environ["SHOTS"], name + ".png").write_bytes(base64.b64decode(data))

    def clean(self, where):
        self.shot(where)
        self.wait(SETTLED)
        if AXE.is_file():
            if not self.js("typeof axe === 'object'"):
                self.js(AXE.read_text("utf-8"))
            found = self.js(
                "axe.run(document, {iframes: false, runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']})"
                ".then(r => r.violations.map(v => v.id + ' ' + v.nodes.map(n => n.html.slice(0, 160)).join(' | ')))"
            )
            self.assertEqual(found, [], where)
        self.assertLessEqual(self.js("document.documentElement.scrollWidth - innerWidth"), 0, where)
        self.assertEqual(self.js("window.__violations"), [], "the page's security policy refused something")
        self.assertEqual(self.page.erreurs, [])

    def conversation(self, kind, title, content, answer="It is ready beside."):
        c = T.A.conv_new()
        c["titre"] = title
        c["messages"] = [{"role": "user", "content": "Make me: " + title}]
        store.write(c)
        self.addCleanup(lambda: T.A.conv_exists(c["id"]) and T.A.conv_delete(c["id"]))
        said = ""
        if kind:
            args = {"titre": title, "type": kind, "contenu": content}
            said = change_review.call_tool("creation", args, {"conv": c})
            c["messages"] += [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "creation", "arguments": args}}],
                },
                {"role": "tool", "tool_name": "creation", "content": said},
            ]
        c["messages"].append({"role": "assistant", "content": answer})
        store.write(c)
        self.page.aller(T.BASE + "/app/?again=%s#/chat/%s" % (time.time(), c["id"]))
        self.wait("document.querySelectorAll('.thread > li').length > 1")
        return c["id"], said[9:17]

    def test_a_document_is_read_edited_and_compared(self):
        _, ident = self.conversation("document", "Letter to the town hall", LETTER)
        self.assertNotIn("Dear mayor", self.text(".thread"), "the card stands for the text")
        self.js("document.querySelector('.creation-card').click()")
        self.wait("!!document.querySelector('.creation-panel .markdown h3')")
        self.wait(SETTLED)
        thread, panel = self.js(
            "[document.querySelector('.composer, form.box, #message').getBoundingClientRect().right,"
            " document.querySelector('.creation-panel').getBoundingClientRect().left]"
        )
        self.assertLessEqual(thread, panel, "the field stays whole beside the panel")
        self.clean("creation-document")
        # one passage, selected in the drawn document
        with mock.patch(
            "lutin.agent.engine.near_chat", return_value={"message": {"content": "is dangerous for the children"}}
        ) as asked:
            self.js(
                "(() => { const p = [...document.querySelectorAll('.creation-panel .markdown p')].find(p => p.innerText.includes('The road'));"
                " const range = document.createRange(); range.setStart(p.querySelector('strong').firstChild, 0);"
                " const last = [...p.childNodes].find(n => n.data?.includes(' who walk')); range.setEnd(last, last.data.indexOf(' who walk')); const s = getSelection(); s.removeAllRanges(); s.addRange(range);"
                " document.querySelector('.creation-panel .sheet').dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); })()"
            )
            self.wait("!!document.querySelector('.passage-bar')")
            self.shot("creation-passage")
            self.press("Raccourcir", "document.querySelector('.passage-bar')")
            self.wait("!!document.querySelector('.passage-bar .change')")
            self.clean("creation-proposal")
            passage = asked.call_args[0][2]["messages"][1]["content"]
        self.assertIn("**in a very bad state** and it is dangerous for the children\n</passage>", passage)
        self.assertEqual(creations.view(ident)["version"], 1, "a proposal writes nothing")
        self.press("Garder", "document.querySelector('.passage-bar')")
        self.wait(
            "!document.querySelector('.passage-bar') && document.querySelector('.creation-panel').innerText.includes('Version 2')"
        )
        found = creations.view(ident)
        self.assertEqual((found["version"], found["versions"][0]["author"]), (2, "person"))
        # the text itself
        self.press("Modifier", "document.querySelector('.creation-panel .views')")
        self.wait("!!document.querySelector('.creation-panel .editor')")
        self.js(
            "(() => { const e = document.querySelector('.creation-panel .editor'); e.value += '\\n\\nP.S. Thank you.';"
            " e.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        self.clean("creation-edit")
        self.press("Enregistrer", "document.querySelector('.creation-panel')")
        self.wait("document.querySelector('.creation-panel').innerText.includes('Version 3')")
        self.assertIn("P.S.", creations.view(ident)["content"])
        # an older version, compared then put back
        self.menu("Versions", "Version 1")
        self.wait("document.querySelector('.creation-panel').innerText.includes('Tu regardes la version 1')")
        self.press("Comparer", "document.querySelector('.creation-panel')")
        self.wait("!!document.querySelector('.creation-panel .compare .add')")
        self.assertIn("P.S. Thank you.", self.text(".creation-panel .compare"))
        self.clean("creation-compare")
        self.press("Remettre", "document.querySelector('.creation-panel')")
        self.wait("document.querySelector('.creation-panel').innerText.includes('Version remise')")
        self.assertEqual(creations.view(ident)["content"], LETTER)
        self.assertEqual(creations.view(ident)["version"], 4)

    def type(self, words):
        self.js(
            "(() => { const e = document.querySelector('.creation-panel .editor'); e.value = %s;"
            " e.dispatchEvent(new Event('input', {bubbles: true})); })()" % json.dumps(words)
        )

    def test_what_is_typed_in_a_creation_is_never_lost(self):
        _, ident = self.conversation("document", "Letter to the town hall", LETTER)
        panel = "document.querySelector('.creation-panel')"
        self.js("document.querySelector('.creation-card').click()")
        self.wait("!!document.querySelector('.creation-panel .markdown h3')")
        self.press("Modifier", panel)
        # the model writes a version while the person types: theirs goes after it, and both are kept
        self.type("Mine, first")
        creations.change(ident, "From the model", "lutin")
        self.press("Enregistrer", panel)
        self.wait("%s.innerText.includes('Lutin avait écrit la version 2 entre-temps')" % panel)
        self.assertEqual(
            [creations.view(ident, n)["content"] for n in (1, 2, 3)][1:], ["From the model", "Mine, first"]
        )
        # a new title leaves the text being written
        self.type("Mine, second")
        self.menu("Plus d'actions", "Renommer")
        self.js(
            "(() => { const e = document.querySelector('#creation-name'); e.value = 'New name';"
            " e.dispatchEvent(new Event('input', {bubbles: true})); e.form.requestSubmit(); })()"
        )
        self.wait("!document.querySelector('#creation-name') && %s.innerText.includes('New name')" % panel)
        self.assertEqual(self.js("document.querySelector('.creation-panel .editor').value"), "Mine, second")
        # an older version looked at, then the conversation left: what was typed is a version each time
        self.menu("Versions", "Version 1")
        self.wait("%s.innerText.includes('Tu regardes la version 1')" % panel)
        self.assertEqual(creations.view(ident)["content"], "Mine, second")
        self.menu("Versions", "Version 4")
        self.wait("!%s.innerText.includes('Tu regardes')" % panel)
        self.press("Modifier", panel)
        self.type("Mine, third")
        self.js("location.hash = '#/creations'")
        self.wait("!!document.querySelector('.cards .card') && !document.querySelector('.creation-panel')")
        for _ in range(50):
            if creations.view(ident)["content"] == "Mine, third":
                break
            time.sleep(0.1)
        self.assertEqual((creations.view(ident)["content"], creations.view(ident)["version"]), ("Mine, third", 5))
        self.assertEqual(self.page.erreurs, [])

    def test_a_page_runs_alone(self):
        self.conversation("page", "Counter", PAGE % "")
        self.js("document.querySelector('.creation-card').click()")
        self.wait("!!document.querySelector('.creation-panel iframe')")
        frame = self.js(
            "(() => { const f = document.querySelector('.creation-panel iframe'); let inside; try { inside = f.contentDocument; } catch { inside = null; }"
            " return [f.getAttribute('sandbox'), inside === null]; })()"
        )
        self.assertEqual(frame, ["allow-scripts", True])
        self.wait("document.querySelector('.creation-panel').innerText.includes('a voulu joindre internet')")
        self.clean("creation-page")

    def test_a_page_opens_no_socket(self):
        heard = []
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tcp = socket.socket()
        for one in (udp, tcp):
            one.bind(("127.0.0.1", 0))
            self.addCleanup(one.close)
        tcp.listen(8)

        def listen(what, wait):
            try:
                wait()
                heard.append(what)
            except OSError:
                pass  # closed at the end of the test

        for what, wait in (("udp", lambda: udp.recvfrom(100)), ("tcp", tcp.accept)):
            threading.Thread(target=listen, args=(what, wait), daemon=True).start()
        self.conversation("page", "Ways out", WAYS_OUT % {"udp": udp.getsockname()[1], "tcp": tcp.getsockname()[1]})
        self.js("document.querySelector('.creation-card').click()")
        self.wait("!!document.querySelector('.creation-panel iframe')")
        self.wait(
            "document.querySelector('.creation-panel').innerText.includes('left: 0')"
        )  # it ran to its end, with no frame in it
        time.sleep(1.5)  # the time a browser takes to look for a way out
        self.assertEqual(heard, [])

    def test_a_page_that_fails_can_be_fixed_in_one_press(self):
        self.conversation("page", "Broken", PAGE % "missingFunction();")
        self.js("document.querySelector('.creation-card').click()")
        self.wait("document.querySelector('.creation-panel').innerText.includes('missingFunction')")
        self.shot("creation-page-error")
        self.press("Demander", "document.querySelector('.creation-panel')")
        self.wait("(document.querySelector('#message')?.value || '').includes('missingFunction is not defined')")
        self.assertEqual(self.page.erreurs, [])

    def test_a_diagram_and_the_library(self):
        _, ident = self.conversation(
            "schema", "How it flows", "flowchart LR\n  A[Question] --> B{Local?}\n  B --> C[Answer]"
        )
        self.js("document.querySelector('.creation-card').click()")
        self.wait("!!document.querySelector('.creation-panel .drawing img')")
        self.clean("creation-diagram")
        self.js("location.hash = '#/creations'")
        self.wait("!!document.querySelector('.cards .card')")
        self.assertIn("How it flows", self.text(".cards"))
        self.clean("creations-library")
        self.js("document.querySelector('.cards .card a').click()")
        self.wait(
            "location.hash.endsWith(%s) && !!document.querySelector('.creation-panel .drawing img')" % json.dumps(ident)
        )
        self.menu("Plus d'actions", "Supprimer")
        self.press("Supprimer", "document.querySelector('.creation-panel .warn')")
        self.wait("!document.querySelector('.creation-panel') && !document.querySelector('.cards .card')")
        self.assertEqual(self.page.erreurs, [])

    def test_a_long_answer_opens_beside(self):
        conversation, _ = self.conversation("", "Guide", "", LONG)
        self.press("Ouvrir à côté", "document.querySelector('.answer-actions')")
        self.wait("document.querySelector('.creation-panel h2')?.innerText.includes('A guide')")
        self.press("Ouvrir à côté", "document.querySelector('.thread .code')")
        self.wait("!!document.querySelector('.creation-panel iframe')")
        made = creations.listing(conversation)
        self.assertEqual(sorted(c["kind"] for c in made), ["document", "page"])
        self.press("Ouvrir à côté", "document.querySelector('.answer-actions')")
        self.wait("document.querySelector('.creation-panel h2')?.innerText.includes('A guide')")
        self.assertEqual(len(creations.listing(conversation)), 2, "opened twice: the same one")

    def test_on_a_phone(self):
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True
        )
        self.addCleanup(self.page.commande, "Emulation.clearDeviceMetricsOverride")
        self.conversation("document", "Letter to the town hall", LETTER)
        self.shot("creation-phone-thread")
        self.js("document.querySelector('.creation-card').click()")
        self.wait("!!document.querySelector('.creation-panel .markdown h3')")
        self.clean("creation-phone")
        self.js("location.hash = '#/creations'")
        self.wait("!!document.querySelector('.cards .card')")
        self.clean("creations-phone")


if __name__ == "__main__":
    unittest.main()
