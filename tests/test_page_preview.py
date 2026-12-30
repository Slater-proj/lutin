"""Page preview: the capture shown to the user, the text displayed and the console errors given back to the model; only the
project's files and the addresses of this machine."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-apercu-test-"))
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
from lutin import page_preview, images, change_review  # noqa: E402

# A stand-in browser: writes a PNG capture where it is asked to, displays a DOM, and complains in the console.
FAKE_BROWSER = _TEMP / "faux_navigateur.py"
FAKE_BROWSER.write_text(
    """import sys
args = sys.argv[1:]
for a in args:
    if a.startswith("--screenshot="):
        open(a.split("=", 1)[1], "wb").write(b"\\x89PNG\\r\\n\\x1a\\n" + b"x" * 200)
        sys.stderr.write('[1:2:1031/000000.000:INFO:CONSOLE:12] "Uncaught ReferenceError: demarrer is not defined", source: file:///projet/page.html (12)\\n')
        sys.stderr.write('[1:2:1031/000000.000:INFO:CONSOLE:3] "bonjour de la page", source: file:///projet/page.html (3)\\n')
    if a == "--dump-dom":
        sys.stdout.write("<html><head><title>Ma page</title><style>p{}</style></head><body><h1>Titre visible</h1><script>var x=1</script><p>Un &eacute;l&eacute;ment</p></body></html>")
""",
    encoding="utf-8",
)


class Preview(unittest.TestCase):
    def make_ctx(self, granted=True):
        self.agreements = []
        return {
            "accord": lambda t, d, df, auto=False: (self.agreements.append(t), granted)[1],
            "auto_commandes": False,
            "essai": False,
        }

    def setUp(self):
        (_m.ROOT / "page.html").write_text("<html></html>", encoding="utf-8")
        self.real_browser = page_preview.browser
        page_preview.browser = lambda: [sys.executable, str(FAKE_BROWSER)]

    def tearDown(self):
        page_preview.browser = self.real_browser

    def test_the_capture_is_shown_and_the_text_given_to_the_model(self):
        ctx = self.make_ctx()
        res = change_review.call_tool("apercu_page", {"chemin": "page.html", "largeur": 900, "hauteur": 600}, ctx)
        self.assertEqual(len(self.agreements), 1)
        self.assertIn("Titre de la page : Ma page", res)
        self.assertIn("Titre visible Un élément", res, "le texte affiché, sans script ni style")
        self.assertNotIn("var x", res)
        self.assertIn("demarrer is not defined", res)
        self.assertIn("1 erreur", res)
        self.assertIn("bonjour de la page", res)
        raw, mime = images.read_image(ctx["medias"][0])
        self.assertEqual(mime, "image/png")
        self.assertTrue(raw.startswith(b"\x89PNG"))

    def test_the_temporary_profile_is_removed(self):
        import glob

        before = set(glob.glob(os.path.join(tempfile.gettempdir(), "lutin-apercu-*")))
        change_review.call_tool("apercu_page", {"chemin": "page.html"}, self.make_ctx())
        self.assertEqual(set(glob.glob(os.path.join(tempfile.gettempdir(), "lutin-apercu-*"))) - before, set())

    def test_the_browser_only_reaches_this_machine_and_the_public_libraries(self):
        """The browser is another program: the guard of the strict offline mode does not hear it, its own option does."""
        for strict, libraries in ((False, True), (True, False)):
            with (
                mock.patch.object(page_preview.offline, "is_active", return_value=strict),
                mock.patch.object(page_preview, "_launch", side_effect=OSError("seen")) as launch,
            ):
                self.assertRaises(_m.ToolError, page_preview.screenshot, "http://127.0.0.1:1/")
            (rule,) = [a for a in launch.call_args.args[0] if a.startswith("--host-resolver-rules=")]
            self.assertIn("MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", rule)
            self.assertEqual("cdn.jsdelivr.net" in rule, libraries)
            self.assertIn("--no-proxy-server", launch.call_args.args[0])

    def test_an_address_left_out_is_not_a_mistake_of_the_page(self):
        line = "Failed to load resource: net::ERR_NAME_NOT_RESOLVED"
        self.assertFalse(page_preview._is_error(line))
        with mock.patch.object(
            page_preview, "screenshot", return_value=(b"\x89PNG\r\n\x1a\n" + b"x" * 200, "text", "t", [line])
        ):
            told = page_preview.tool_preview("page.html", 800, 600, self.make_ctx())
        self.assertIn("hors ligne strict", told)

    def test_refusal_and_dry_run_open_nothing(self):
        ctx = self.make_ctx(granted=False)
        res = change_review.call_tool("apercu_page", {"chemin": "page.html"}, ctx)
        self.assertIn("Refusé", res)
        self.assertNotIn("medias", ctx)

    def test_only_project_files_and_local_addresses(self):
        for target in (
            "https://example.com/",
            "http://192.168.1.5/x",
            "../dehors.html",
            "inexistant.html",
            "file:///C:/Windows/win.ini",
        ):
            with self.assertRaises(_m.ToolError, msg=target):
                page_preview.address(target)
        self.assertTrue(page_preview.address("page.html").startswith("file:///"))
        self.assertEqual(page_preview.address("http://127.0.0.1:8000/a"), "http://127.0.0.1:8000/a")
        self.assertEqual(page_preview.address("http://localhost/"), "http://localhost/")

    def test_without_browser_the_message_is_clear(self):
        page_preview.browser = lambda: None
        with self.assertRaises(_m.ToolError) as e:
            change_review.call_tool("apercu_page", {"chemin": "page.html"}, self.make_ctx())
        self.assertIn("Aucun navigateur", str(e.exception))

    def test_invalid_sizes(self):
        with self.assertRaises(_m.ToolError):
            change_review.call_tool("apercu_page", {"chemin": "page.html", "largeur": "large"}, self.make_ctx())


if __name__ == "__main__":
    unittest.main()
