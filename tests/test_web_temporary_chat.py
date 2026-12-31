"""The temporary chat in a real Chrome, against a real server (the harness of tests/test_web_app_chat.py): the button next to « New conversation »,
the banner that says the chat is temporary, an answer that is written, a chat that is not listed and not kept by the server, and that is deleted
as soon as another conversation is opened or the Chat is left. Skipped without a build of the interface or without a browser."""

import unittest

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

T = W.T

from lutin import storage, store  # noqa: E402

TEXT = W.TEXT


class TemporaryChat(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    eventually = W.Chat.eventually
    press = W.Chat.press
    write = W.Chat.write

    def setUp(self):
        self.page.aller(T.BASE + "/app/#/chat")
        self.page.evaluer("window.__old = true; location.reload()")
        self.page.attendre("!window.__old && (!!document.querySelector('#message'))", 10)

    def tearDown(self):
        for ident in list(storage.TEMPORARY):
            T.A.conv_delete(ident)

    def temporary_button(self):
        return "document.querySelector('.list .temporary')"

    def test_a_temporary_chat_says_so_is_answered_is_not_listed_and_goes_when_another_chat_opens(self):
        p = self.page
        self.assertFalse(
            p.evaluer("!!document.querySelector('[data-testid=temporary-banner]')"), "an ordinary chat says nothing"
        )
        self.press(self.temporary_button())
        p.attendre("!!document.querySelector('[data-testid=temporary-banner]')")
        banner = p.evaluer("document.querySelector('[data-testid=temporary-banner]').innerText")
        self.assertIn("Conversation temporaire", banner)
        self.assertIn("supprimée", banner)
        T.SCENARIO[:] = [[{"content": "Réponse du chat temporaire."}]]
        self.write("Question du chat temporaire")
        p.evaluer("document.querySelector('.composer button[type=submit]').click()")
        p.attendre(TEXT + ".includes('Réponse du chat temporaire.')")
        p.attendre("!!document.querySelector('.composer button[type=submit]')")
        self.assertTrue(
            p.evaluer("!!document.querySelector('[data-testid=temporary-banner]')"),
            "the banner stays once the chat exists",
        )
        self.assertEqual(
            p.evaluer("location.hash"), "#/chat", "a temporary chat has no address: a reload starts afresh"
        )
        self.assertEqual(p.evaluer("document.querySelectorAll('.list .entry').length"), 0, "it is not in the list")
        self.assertEqual(len(storage.TEMPORARY), 1, "the server holds it in memory")
        (ident,) = list(storage.TEMPORARY)
        self.assertFalse(store.exists(ident), "and not in the store")
        # another conversation opens: the temporary one is deleted
        other = T.A.conv_new()
        other["titre"] = "Une autre"
        other["messages"] = [{"role": "user", "content": "Bonjour"}, {"role": "assistant", "content": "Salut"}]
        T.A.conv_write(other)
        self.addCleanup(T.A.conv_delete, other["id"])
        p.evaluer("location.hash = '#/chat'")
        p.evaluer("document.querySelector('.new').click()")
        self.eventually(
            lambda: not storage.TEMPORARY, "the temporary chat is deleted when a new conversation is started"
        )
        self.assertFalse(
            p.evaluer("!!document.querySelector('[data-testid=temporary-banner]')"), "the next chat is an ordinary one"
        )

    def test_leaving_the_chat_deletes_it_and_an_ordinary_chat_is_kept(self):
        p = self.page
        self.press(self.temporary_button())
        T.SCENARIO[:] = [[{"content": "Un mot."}]]
        self.write("Un test")
        p.evaluer("document.querySelector('.composer button[type=submit]').click()")
        p.attendre(TEXT + ".includes('Un mot.')")
        self.eventually(lambda: len(storage.TEMPORARY) == 1, "the chat exists")
        p.evaluer("location.hash = '#/models'")
        self.eventually(lambda: not storage.TEMPORARY, "leaving the Chat screen deletes the temporary chat")
        p.evaluer("location.hash = '#/chat'")
        p.attendre("!!document.querySelector('#message')")
        T.SCENARIO[:] = [[{"content": "Gardée."}]]
        self.write("Une vraie conversation")
        p.evaluer("document.querySelector('.composer button[type=submit]').click()")
        p.attendre(TEXT + ".includes('Gardée.')")
        self.assertEqual(storage.TEMPORARY, {}, "an ordinary chat is not temporary")
        self.assertTrue(any(c.get("messages") for c in T.A.conv_list()), "and it is kept")


if __name__ == "__main__":
    unittest.main()
