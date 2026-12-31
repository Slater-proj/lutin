"""The first launch in one button (`/api/v1/setup/prepare`, `lutin.prepare`): what is proposed, that nothing starts without a
yes, that the work goes on by itself to the end, and that a stop or a failure says where it stopped."""

import threading
import time
import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import engines, fit_assistant, hardware, model_fit, model_router, offline, prepare  # noqa: E402
from lutin.agent import engine as agent_engine  # noqa: E402

A = V.A
PATH = "/api/v1/setup/prepare"


def setUpModule():
    V.setUpModule()


class FakeEngine:
    """Ollama as the plan sees it: missing, then installed, then answering."""

    def __init__(self, installed=False, active=False, possible=True):
        self.id, self.name = engines.OLLAMA, "Ollama"
        self.installed, self.active, self.possible = installed, active, possible
        self.did, self.error, self.hold = [], "", threading.Event()
        self.hold.set()

    def status(self):
        return {"installe": self.installed, "actif": self.active, "version": "", "detail": ""}

    def actions(self):
        return {
            "installer": {"possible": self.possible, "raison": "Télécharge Ollama (1,2 Go)."},
            "demarrer": {"possible": self.installed, "raison": ""},
        }

    def perform(self, action, progress):
        self.did.append(action)
        progress("téléchargement", 10, 100)
        while not self.hold.wait(0.02):
            progress("téléchargement", 20, 100)
        if self.error:
            raise ValueError(self.error)
        self.installed = True
        self.active = action == "demarrer"


class Prepare(unittest.TestCase):
    def setUp(self):
        prepare._reset()
        self.engine, self.models, self.failing = FakeEngine(), [], ""
        real = engines.by_id(engines.OLLAMA)
        for name in ("grid", "loop_capabilities", "models"):
            setattr(self.engine, name, getattr(real, name))
        # each test starts from the settings of a first launch: what another one kept would change what is advised
        path = A.DATA / "reglages.json"
        before = path.read_bytes() if path.exists() else None
        self.addCleanup(lambda: path.unlink(missing_ok=True) if before is None else path.write_bytes(before))
        path.unlink(missing_ok=True)
        self.addCleanup(prepare._reset)
        self.addCleanup(engines.TASKS.clear)
        self.addCleanup(A.PULLS.clear)
        self.addCleanup(self.finish)
        for patch in (
            mock.patch.object(A, "current_engine", lambda *a: self.engine),
            mock.patch.object(
                A,
                "engine_state",
                lambda: {"actif": self.engine.active, "installes": list(self.models), "tailles": {}},
            ),
            mock.patch.object(A, "install_model", self.install),
            mock.patch.dict(
                model_fit._state, {"profil": hardware.demo_profile(), "quand": time.time(), "en_cours": False}
            ),
            mock.patch.object(offline, "is_active", lambda *a: False),
            mock.patch.object(prepare, "PAUSE", 0.01),
            mock.patch("lutin.api_v1.local_models._free_gb", lambda running: 200.0),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def finish(self):
        self.engine.hold.set()
        prepare.stop()
        self.wait()

    def install(self, name):
        if self.failing:
            A.PULLS[name] = {"statut": "erreur", "fait": 0, "total": 0, "texte": self.failing}
            return A.PULLS[name]
        A.PULLS[name] = {"statut": "termine", "fait": 5, "total": 5, "texte": ""}
        self.models.append(name)
        return A.PULLS[name]

    def ask(self, method="GET", body=None, who=None):
        return V.call(method, PATH, who or V.OWNER, body=body)

    def wait(self):
        for _ in range(500):
            if not prepare.running():
                return prepare.view()
            time.sleep(0.01)
        raise AssertionError("the preparation never ended: " + repr(prepare.view()))

    def test_the_plan_says_what_and_how_big_and_starts_nothing(self):
        status, seen = self.ask()
        self.assertEqual((status, seen["state"], seen["detected"], seen["steps"]), (200, "idle", True, []))
        plan = seen["plan"]
        self.assertEqual((plan["engine"]["action"], plan["blocker"]), ("install", None))
        self.assertIn("1,2 Go", plan["engine"]["reason"])
        self.assertGreater(plan["model"]["model"]["size_gb"], 0)
        self.assertNotEqual(plan["model"]["model"]["fit"]["level"], "too_big")
        self.assertGreaterEqual(
            plan["model"]["model"]["size_gb"],
            plan["fast"]["model"]["size_gb"] * model_router.FAST_GAIN,
            "a second model only when the automatic choice would use it",
        )
        status, refused = self.ask("POST", {})
        self.assertEqual((status, refused["error"]["code"]), (400, "confirmation_required"))
        self.assertEqual((self.engine.did, self.models), ([], []))

    def test_one_yes_does_everything(self):
        main = self.ask()[1]["plan"]["model"]
        status, started = self.ask("POST", {"confirm": True})
        self.assertEqual((status, [step["id"] for step in started["steps"]]), (202, ["engine", "model", "settings"]))
        seen = self.wait()
        self.assertEqual((seen["state"], {step["state"] for step in seen["steps"]}), ("done", {"done"}), seen)
        self.assertEqual(self.engine.did, ["installer", "demarrer"])
        self.assertEqual(self.models, [main["model"]["id"]])
        settings = A.settings()
        self.assertEqual(
            (settings["num_ctx"], bool(settings["routage"])), (main["context_tokens"], False), "the length for this PC"
        )
        self.assertIsNone(self.ask()[1]["plan"], "nothing is left to propose")

    def test_the_automatic_choice_brings_a_small_model_first(self):
        plan = self.ask()[1]["plan"]
        self.ask("POST", {"confirm": True, "models": "both"})
        self.assertEqual(self.wait()["state"], "done")
        self.assertEqual(
            self.models, [plan["fast"]["model"]["id"], plan["model"]["model"]["id"]], "the small one is ready first"
        )
        self.assertTrue(A.settings()["routage"])

    def test_the_light_choice_takes_the_small_model_alone(self):
        fast = self.ask()[1]["plan"]["fast"]
        self.ask("POST", {"confirm": True, "models": "light"})
        self.assertEqual(self.wait()["state"], "done")
        self.assertEqual((self.models, A.settings()["num_ctx"]), ([fast["model"]["id"]], fast["context_tokens"]))
        self.assertFalse(A.settings()["routage"])

    def test_nothing_is_proposed_before_the_real_speeds_are_known(self):
        with mock.patch.object(fit_assistant, "settled", lambda: False):
            self.assertEqual((self.ask()[1]["detected"], self.ask()[1]["plan"]), (False, None))

    def test_a_first_model_fits_with_ease(self):
        """A model that fits only just, or that answers slowly, is not what a first launch downloads when another one can do."""
        seen = []

        def judged(engine, model, profile, depots=False):
            tight = model["go"] > 15
            seen.append(model["id"])
            return {"num_ctx": 8192, "memoire_go": 5, "tient": "gpu", "vitesse": 30, "go": model["go"], "juste": tight}

        with mock.patch.object(fit_assistant, "judged", judged):
            self.assertLessEqual(self.ask()[1]["plan"]["model"]["model"]["size_gb"], 15)
            self.assertEqual(len(seen), len(set(seen)), "each model is weighed once")
        with mock.patch.object(fit_assistant, "judged", lambda *a, **k: dict(judged(*a), juste=True)):
            self.assertIsNotNone(self.ask()[1]["plan"]["model"], "all tight: the best of them")

    def test_an_engine_that_starts_at_the_first_request_is_not_waited_for(self):
        """llama.cpp, installed and at rest: the plan said that it could not be started, and the work waited for it in vain."""
        self.engine.installed = True
        status = self.engine.status
        self.engine.status = lambda: dict(status(), a_la_demande=self.engine.installed)
        self.engine.actions = lambda: {"demarrer": {"possible": False, "raison": "Il démarre tout seul."}}
        plan = self.ask()[1]["plan"]
        self.assertEqual((plan["engine"]["action"], plan["blocker"]), ("none", None))
        self.ask("POST", {"confirm": True})
        self.assertEqual((self.wait()["state"], self.engine.did), ("done", []))

    def test_what_is_there_is_not_done_again(self):
        self.engine.installed = self.engine.active = True
        self.models = [self.ask()[1]["plan"]["model"]["model"]["id"]]
        self.assertEqual(self.ask()[1]["plan"]["engine"]["action"], "none")
        self.ask("POST", {"confirm": True})
        self.assertEqual(self.wait()["state"], "done")
        self.assertEqual((self.engine.did, len(self.models)), ([], 1))

    def test_a_failure_stays_on_its_step_and_a_retry_does_the_rest(self):
        self.failing = "No space left on the disk."
        self.ask("POST", {"confirm": True})
        seen = self.wait()
        self.assertEqual(
            (seen["state"], [step["state"] for step in seen["steps"]]), ("failed", ["done", "failed", "waiting"])
        )
        self.assertEqual(seen["steps"][1]["text"], self.failing)
        self.assertEqual(self.ask()[1]["plan"]["engine"]["action"], "none", "the plan is what is left to do")
        self.failing = ""
        self.assertEqual(self.ask("POST", {"confirm": True})[0], 202)
        self.assertEqual(self.wait()["state"], "done")
        self.assertEqual(self.engine.did, ["installer", "demarrer"], "the engine was not installed twice")

    def test_an_engine_that_fails_says_why(self):
        self.engine.error = "The disk is full."
        self.ask("POST", {"confirm": True})
        seen = self.wait()
        self.assertEqual((seen["state"], seen["steps"][0]["text"]), ("failed", "The disk is full."))

    def test_it_can_be_stopped_and_only_one_runs(self):
        self.engine.hold.clear()
        self.ask("POST", {"confirm": True})
        self.assertEqual(self.ask("POST", {"confirm": True})[1]["error"]["code"], "busy")
        self.assertEqual(self.ask("DELETE"), (200, {"stopped": True}))
        self.assertEqual(self.wait()["state"], "stopped")
        self.assertEqual(self.models, [], "nothing goes on after a stop")
        self.assertEqual(self.ask("DELETE"), (200, {"stopped": False}))

    def test_a_stop_while_a_download_starts_reaches_it(self):
        def install(name):
            prepare.stop()  # before the download is in the list: there is nothing to stop yet
            A.PULLS[name] = {"statut": "en cours", "fait": 0, "total": 5, "texte": ""}
            return A.PULLS[name]

        with mock.patch.object(A, "install_model", install):
            self.ask("POST", {"confirm": True})
            self.assertEqual(self.wait()["state"], "stopped")
        self.assertEqual([bool(pull.get("arret")) for pull in A.PULLS.values()], [True])

    def test_what_stops_the_button_is_said_before_the_click(self):
        self.engine.possible = False
        plan = self.ask()[1]["plan"]
        self.assertEqual(plan["blocker"], "engine")
        self.assertEqual(self.ask("POST", {"confirm": True})[1]["error"]["code"], "action_impossible")
        self.engine.possible = True
        with mock.patch.object(offline, "is_active", lambda *a: True):
            self.assertEqual(self.ask()[1]["plan"]["blocker"], "offline")
        with mock.patch("lutin.api_v1.local_models._free_gb", lambda running: 0.5):
            self.assertEqual(self.ask("POST", {"confirm": True})[1]["error"]["code"], "no_space")
        with mock.patch.object(model_fit, "ready_profile", lambda *a: None):
            self.assertEqual((self.ask()[1]["detected"], self.ask()[1]["plan"]), (False, None))
            self.assertEqual(self.ask("POST", {"confirm": True})[1]["error"]["code"], "busy")

    def test_refusals(self):
        for body in ({"confirm": "yes"}, {"confirm": True, "model": "x"}, {"confirm": True, "models": "all"}):
            self.assertEqual(self.ask("POST", body)[1]["error"]["code"], "invalid_request", body)


class HandPicked(unittest.TestCase):
    """A model picked by hand is never replaced by the automatic choice."""

    def setUp(self):
        kept = {key: A.settings()[key] for key in ("modele", "routage")}
        self.addCleanup(A.save_settings, kept)

    def test_picking_a_model_stops_the_automatic_choice(self):
        V.call("PATCH", "/api/v1/settings", V.OWNER, body={"routing": True})
        self.assertTrue(V.call("GET", "/api/v1/models", V.OWNER)[1]["automatic"])
        name = A.settings()["modele"]
        self.assertFalse(V.call("PATCH", "/api/v1/settings", V.OWNER, body={"model": name})[1]["routing"])
        both = V.call("PATCH", "/api/v1/settings", V.OWNER, body={"model": name, "routing": True})[1]
        self.assertTrue(both["routing"], "asked for together, both are kept")

    def test_a_model_of_the_turn_or_of_the_project_stays(self):
        choice = {"modele": "small:1b", "raison": "short", "profil": "rapide"}
        with (
            mock.patch.object(agent_engine.agent, "routing_context", lambda: ([], set(), [])),
            mock.patch.object(model_router, "choose", lambda *a: choice),
        ):
            settings = {"routage": True, "modele": "big:9b", "moteur": engines.OLLAMA}
            free, picked = dict(settings), dict(settings, _modele_choisi=True)
            self.assertTrue(agent_engine.route_request(free, "hi", False, lambda e: None, "c1"))
            self.assertFalse(agent_engine.route_request(picked, "hi", False, lambda e: None, "c1"))
        self.assertEqual((free["modele"], picked["modele"]), ("small:1b", "big:9b"))


if __name__ == "__main__":
    unittest.main()
