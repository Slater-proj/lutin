"""The no-progress guard (V2 task L-7, RUNTIME-008): warn, then refuse, then a controlled stop, for identical calls, the same
tool failing, and searches that go on without reading or acting. Contextual: a call made again after a successful change
(re-running the tests after a fix) is not a repeat. The thresholds come from one setting, `loop_guard`."""

import unittest

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import loop_detection  # noqa: E402

T, A, api = U.T, U.A, U.api


def call(guard, name, args, result):
    """What the agent does for a call (tool_calls._run_calls): count, refuse beyond the threshold, else note the result."""
    n = guard.compter(name, args)
    if n >= guard.seuils.call:
        guard.refuser(name, args)
        return n, loop_detection.Guard.message(n)
    guard.noter_resultat(name, args, result)
    return n, guard.noter_erreur(name, guard.noter_recherche(name, result))


class Thresholds(unittest.TestCase):
    def test_each_sensitivity_has_its_thresholds_and_normal_is_the_old_behaviour(self):
        normal = loop_detection.thresholds("normal")
        self.assertEqual(
            (normal.call, normal.call_stop, normal.errors, normal.errors_stop),
            (
                loop_detection.CALL_THRESHOLD,
                loop_detection.GIVE_UP_THRESHOLD,
                loop_detection.ERRORS_THRESHOLD,
                loop_detection.ERRORS_GIVE_UP,
            ),
        )
        strict, lenient = loop_detection.thresholds("strict"), loop_detection.thresholds("souple")
        for field in normal._fields:
            self.assertLess(getattr(strict, field), getattr(normal, field), field)
            self.assertGreater(getattr(lenient, field), getattr(normal, field), field)
            self.assertLess(getattr(strict, field), 50)
        self.assertEqual(loop_detection.thresholds("unknown"), normal)
        self.assertEqual(loop_detection.thresholds(None), normal)

    def test_a_strict_guard_stops_sooner(self):
        guard = loop_detection.Guard(loop_detection.thresholds("strict"))
        for _ in range(guard.seuils.call_stop):
            call(guard, "lire", {"chemin": "a.txt"}, "same")
        self.assertTrue(guard.abandon)
        self.assertEqual(guard.raison, "same_call")


class Searches(unittest.TestCase):
    def test_searches_without_reading_or_acting_are_warned_then_stopped(self):
        guard = loop_detection.Guard()
        limits = guard.seuils
        for n in range(1, limits.searches):
            _, result = call(guard, "chercher", {"motif": "word %d" % n}, "found %d" % n)
            self.assertEqual(result, "found %d" % n, "no advice before the threshold")
        _, result = call(guard, "chercher", {"motif": "one more"}, "found")
        self.assertIn("recherches de suite", result, "the model is told to read or answer")
        self.assertFalse(guard.abandon)
        for n in range(limits.searches + 1, limits.searches_stop + 1):
            call(guard, "web_chercher", {"requete": "query %d" % n}, "results %d" % n)
        self.assertTrue(guard.abandon)
        self.assertEqual(guard.raison, "searches")

    def test_reading_a_result_is_progress(self):
        guard = loop_detection.Guard()
        for n in range(30):
            call(guard, "chercher", {"motif": "w%d" % n}, "r%d" % n)
            if n % 3 == 2:
                call(guard, "lire", {"chemin": "f%d.txt" % n}, "content %d" % n)
        self.assertFalse(guard.abandon)


class Context(unittest.TestCase):
    def test_running_the_tests_again_after_a_change_is_not_a_repeat(self):
        guard = loop_detection.Guard()
        for attempt in range(10):
            n, _ = call(guard, "executer", {"commande": "pytest"}, "1 failed")
            self.assertLess(n, guard.seuils.call, "attempt %d" % attempt)
            guard.noter_changement("modifier", "Modifié : a.py.")
        self.assertFalse(guard.abandon)

    def test_a_refused_or_failed_change_changes_nothing(self):
        guard = loop_detection.Guard()
        counts = []
        for _ in range(3):
            counts.append(call(guard, "executer", {"commande": "pytest"}, "1 failed")[0])
            guard.noter_changement("modifier", "Erreur : passage introuvable.")
            guard.noter_changement("ecrire", "Refusé par l'utilisateur : rien n'a été écrit.")
        self.assertEqual(counts, [1, 2, 3])

    def test_a_read_is_not_a_change(self):
        guard = loop_detection.Guard()
        call(guard, "lire", {"chemin": "a"}, "x")
        guard.noter_changement("lire", "x")
        self.assertEqual(guard.compter("lire", {"chemin": "a"}), 2)


def said(events):
    """What the turn says it put right: a notice, or a short status whose detail is the whole sentence."""
    return " ".join(e.get("detail") or e["text"] for e in events if e["type"] in ("notice", "status"))


class InATurn(unittest.TestCase):
    def test_the_same_command_after_each_change_is_never_refused(self):
        """What a model does when it fixes a test: run it, change the file, run it again (same output each time)."""
        target = T.PROJET / "guard-change.txt"
        self.addCleanup(target.unlink, True)
        conversation = U.new_conversation()
        scenario = []
        for n in range(4):
            scenario.append([T.appel_outil("executer", commande="echo same")])
            scenario.append([T.appel_outil("ecrire", chemin="guard-change.txt", contenu="version %d" % n)])
        scenario.append([T.appel_outil("executer", commande="echo same")])
        scenario.append([{"content": "Fixed."}])
        status, _, events = U.turn(conversation, {"message": "Fix it"}, scenario, approve=lambda event: True)
        self.assertEqual(status, 200)
        notices = said(events)
        self.assertNotIn("même appel", notices, "a call after a change is a new call")
        results = [e["text"] for e in events if e["type"] == "tool_result" and e["name"] == "executer"]
        self.assertEqual(len(results), 5)
        self.assertTrue(all("same" in r for r in results), results)


class Setting(unittest.TestCase):
    def setUp(self):
        before = api("GET", "/api/v1/settings")[1]["loop_guard"]
        self.addCleanup(api, "PATCH", "/api/v1/settings/tool-safety", {"loop_guard": before})

    def test_the_setting_is_a_word_and_the_turn_uses_it(self):
        self.assertEqual(api("GET", "/api/v1/settings")[1]["loop_guard"], "normal")
        self.assertEqual(api("PATCH", "/api/v1/settings/tool-safety", {"loop_guard": "strict"})[0], 200)
        self.assertEqual(A.settings()["garde_boucles"], "strict")
        self.assertEqual(api("PATCH", "/api/v1/settings/tool-safety", {"loop_guard": "never"})[0], 400)
        conversation = U.new_conversation()
        # no web: the guided web search of a « search » request is another path
        self.assertEqual(api("PATCH", "/api/v1/conversations/%s/options" % conversation, {"web": False})[0], 200)
        strict = loop_detection.thresholds("strict")
        words = ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet")
        searches = [[T.appel_outil("chercher", motif=words[n])] for n in range(strict.searches_stop)]
        status, _, events = U.turn(conversation, {"message": "Search"}, [*searches, [{"content": "Concluded."}]])
        self.assertEqual(status, 200)
        notices = said(events)
        self.assertIn("recherches", notices, "the stop is said")
        calls = [e for e in events if e["type"] == "tool_call"]
        self.assertEqual(len(calls), strict.searches_stop, "stopped at the strict threshold")
        self.assertIn("Concluded.", "".join(e["text"] for e in events if e["type"] == "text"), "then asked to conclude")


if __name__ == "__main__":
    unittest.main()
