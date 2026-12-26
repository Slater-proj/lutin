"""`/api/v1/models`: list, install, delete, on a real server with the fake engine of tests/test_engine.py.

What is fixed here: the fields of the list and of a download, the translated states, and the refusals with a code."""

import io
import json
import time
import unittest
import urllib.request
from unittest import mock

import test_api_v1_turns as U  # its callers and, through it, the fake engine of tests/test_engine.py (imported as modules: their tests do not run here)

from lutin import offline  # noqa: E402

T, A, api = U.T, U.A, U.api


class Models(unittest.TestCase):
    def setUp(self):
        installed, model = list(T.INSTALLES), A.settings()["modele"]

        def restore():
            T.INSTALLES[:] = installed
            A.PULLS.clear()
            A.save_settings({"modele": model})

        self.addCleanup(restore)

    def test_the_list_gives_what_the_model_selector_needs(self):
        status, answer = api("GET", "/api/v1/models")
        self.assertEqual(
            (status, sorted(answer)),
            (200, ["automatic", "current", "downloads", "engine", "models", "remote", "running"]),
        )
        self.assertEqual(
            (answer["engine"], answer["running"], answer["current"], answer["downloads"]),
            ("ollama", True, A.settings()["modele"], []),
        )
        self.assertEqual(
            answer["remote"], [], "no paired machine: no model of another machine (tests/test_api_v1_machines.py)"
        )
        self.assertEqual([sorted(model) for model in answer["models"]], [["name", "size_bytes"]] * len(T.INSTALLES))
        self.assertEqual([model["name"] for model in answer["models"]], T.INSTALLES)

    def test_the_model_of_the_search_by_meaning_is_not_offered_to_answer(self):
        T.INSTALLES.extend(["nomic-embed-text:latest", "seen-after:1b"])
        for _ in range(60):  # what the engine has is read again every few seconds
            names = [model["name"] for model in api("GET", "/api/v1/models")[1]["models"]]
            if "seen-after:1b" in names:
                break
            time.sleep(0.2)
        self.assertIn("seen-after:1b", names)
        self.assertNotIn("nomic-embed-text:latest", names)

    def pulled(self, *answers):
        """The end of a download whose successive requests to Ollama get these lists of events."""
        asked, answers = [], list(answers)

        def urlopen(request, timeout=0):
            asked.append(request.full_url)
            return io.BytesIO("\n".join(json.dumps(event) for event in answers.pop(0)).encode())

        from lutin.agent import models as agent_models

        A.PULLS["next:9b"] = {"statut": "en cours", "fait": 0, "total": 0, "texte": ""}
        failure = None
        with mock.patch.object(agent_models.urllib.request, "urlopen", urlopen):
            try:
                agent_models._pull("next:9b", sleeper=lambda seconds: None)
            except Exception as error:  # noqa: BLE001  (what the caller would show)
                failure = error
        return failure, len(asked)

    def test_a_pull_cut_by_the_network_is_asked_again(self):
        def piece(done):
            return {"status": "pulling", "digest": "sha256:a", "completed": done, "total": 1000}

        cut = {"error": "max retries exceeded: unexpected EOF"}
        failure, asked = self.pulled([piece(100), cut], [piece(400), cut], [piece(1000), {"status": "success"}])
        self.assertEqual((failure, asked), (None, 3))
        failure, asked = self.pulled([cut])
        self.assertEqual((type(failure), asked), (RuntimeError, 1), "nothing ever came: said at once")

    def test_a_pull_without_the_room_stops_before_it_fills_the_disk(self):
        from lutin import disk_room
        from lutin.agent import models as agent_models

        event = {"status": "pulling", "digest": "sha256:a", "completed": 0, "total": 232_000_000_000}
        with (
            mock.patch.object(agent_models, "_pull_folder", lambda: "."),
            mock.patch.object(disk_room, "free", lambda folder: 40_000_000_000),
        ):
            failure, asked = self.pulled([event, {"status": "success"}])
        self.assertRegex(str(failure), r"232[.,]0 Go")
        self.assertEqual(asked, 1)

    def test_a_model_for_a_later_ollama_offers_the_update_of_the_engine(self):
        from lutin.agent import models as agent_models

        said = "pull model manifest: 412: this model requires a newer version of Ollama."
        with mock.patch.object(agent_models, "_pull", mock.Mock(side_effect=RuntimeError(said))):
            api("POST", "/api/v1/models", {"name": "next:9b"})
            for _ in range(50):
                state = next(one for one in api("GET", "/api/v1/models")[1]["downloads"] if one["name"] == "next:9b")
                if state["state"] == "failed":
                    break
                time.sleep(0.1)
        self.assertEqual((state["state"], state["update_engine_advised"]), ("failed", True))
        self.assertIn("Mets Ollama à jour", state["text"])

    def test_a_download_is_started_then_followed_through_the_list(self):
        status, started = api("POST", "/api/v1/models", {"name": "gemma4:12b"})
        self.assertEqual(
            (status, sorted(started)),
            (
                202,
                [
                    "done_bytes",
                    "name",
                    "restart_engine_advised",
                    "state",
                    "text",
                    "total_bytes",
                    "update_engine_advised",
                ],
            ),
        )
        self.assertEqual(
            (started["name"], started["state"], started["restart_engine_advised"]), ("gemma4:12b", "downloading", False)
        )
        for _ in range(60):
            download = api("GET", "/api/v1/models")[1]["downloads"][0]
            if download["state"] != "downloading":
                break
            time.sleep(0.1)
        self.assertEqual(
            (download["name"], download["state"], download["done_bytes"], download["total_bytes"]),
            ("gemma4:12b", "done", 100, 100),
        )
        self.assertIn("gemma4:12b", [model["name"] for model in api("GET", "/api/v1/models")[1]["models"]])

    def test_a_failed_download_says_so(self):
        api("POST", "/api/v1/models", {"name": "inexistant:1m"})
        for _ in range(60):
            download = api("GET", "/api/v1/models")[1]["downloads"][0]
            if download["state"] != "downloading":
                break
            time.sleep(0.1)
        self.assertEqual((download["state"], bool(download["text"])), ("failed", True))

    def test_a_running_download_stops_and_an_ended_one_leaves_the_list(self):
        name = "gemma4:12b"

        class Pull:  # the stream of Ollama's /api/pull: the person stops the download after the first line
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def __iter__(self):
                yield b'{"status": "pulling", "completed": 10, "total": 100}\n'
                A.stop_or_forget_download(name)
                yield b'{"status": "pulling", "completed": 20, "total": 100}\n'
                yield b'{"status": "success"}\n'

        real = urllib.request.urlopen

        def urlopen(request, *args, **kwargs):  # only the pull is replaced: the list of the models is still read
            url = request.full_url if isinstance(request, urllib.request.Request) else str(request)
            return Pull() if url.endswith("/api/pull") else real(request, *args, **kwargs)

        with mock.patch("urllib.request.urlopen", urlopen):
            A.install_model(name)
            for _ in range(60):
                if A.PULLS[name]["statut"] != "en cours":
                    break
                time.sleep(0.05)
        download = api("GET", "/api/v1/models")[1]["downloads"][0]
        self.assertEqual(
            (download["state"], download["done_bytes"]), ("stopped", 10), "the line after the stop is not read"
        )
        self.assertEqual(api("DELETE", "/api/v1/models/downloads/gemma4%3A12b"), (200, {"downloads": []}), "it leaves")
        self.assertEqual(api("DELETE", "/api/v1/models/downloads/gemma4%3A12b")[1]["error"]["code"], "not_found")
        A.PULLS[name] = {"statut": "en cours", "fait": 0, "total": 0, "texte": ""}  # one that runs: asked to stop
        status, answer = api("DELETE", "/api/v1/models/downloads/gemma4%3A12b")
        self.assertEqual((status, answer["downloads"][0]["state"]), (202, "downloading"))
        self.assertTrue(A.PULLS[name]["arret"])

    def test_refusals_carry_a_code(self):
        fields = (400, {"error": {"code": "invalid_request", "message": "Champs acceptés : name."}})
        for body in ({}, {"name": 3}, {"name": "gemma4:12b", "modele": "x"}):
            self.assertEqual(api("POST", "/api/v1/models", body), fields, body)
        self.assertEqual(
            api("POST", "/api/v1/models", {"name": "bad name!"}),
            (400, {"error": {"code": "invalid_request", "message": "Nom de modèle invalide."}}),
        )
        self.assertEqual(
            api("DELETE", "/api/v1/models/bad%20name!"),
            (400, {"error": {"code": "invalid_request", "message": "Nom de modèle invalide."}}),
        )
        self.assertEqual(
            api("DELETE", "/api/v1/models/unknown:1b"),
            (400, {"error": {"code": "invalid_request", "message": "Ce modèle n'est pas installé."}}),
        )
        self.assertEqual(A.PULLS, {}, "no download was started by a refused request")
        with mock.patch.object(offline, "is_active", lambda *a: True):  # strict offline mode
            status, answer = api("POST", "/api/v1/models", {"name": "gemma4:12b"})
        self.assertEqual((status, answer["error"]["code"]), (409, "offline"))

    def test_deleting_the_model_in_use_switches_to_another(self):
        T.INSTALLES[:] = ["qwen3.8:27b", "other:7b"]
        A.save_settings({"modele": "qwen3.8:27b"})
        self.assertEqual(api("DELETE", "/api/v1/models/qwen3.8:27b"), (200, {"deleted": True, "current": "other:7b"}))
        self.assertEqual([model["name"] for model in api("GET", "/api/v1/models")[1]["models"]], ["other:7b"])
        self.assertEqual(
            api("DELETE", "/api/v1/models/other%3A7b"),
            (200, {"deleted": True, "current": "other:7b"}),
            "the last one: nothing to switch to",
        )
        self.assertEqual(api("GET", "/api/v1/models")[1]["models"], [])


if __name__ == "__main__":
    unittest.main()
