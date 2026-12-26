"""`/api/v1/activity`: what Lutin is downloading or installing, in one list for the bar at the top of every screen (engine tasks, downloads of Ollama), on the real server of
tests/test_api_v1.py and a FAKE engine (nothing is installed or started)."""

import threading
import time
import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import api_v1, engines, operations  # noqa: E402

A = V.A


class Fake(engines.Engine):
    id, name, kind, manages_models, description = "fake", "Fake engine", "openai", True, "An engine for the tests."


def setUpModule():
    V.setUpModule()


def items():
    status, body = V.call("GET", "/api/v1/activity", V.OWNER)
    assert status == 200, (status, body)
    return {item["id"]: item for item in body["items"]}


class Activity(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(engines.ENGINES, {"fake": Fake()})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: engines.TASKS.pop("fake", None))
        pulls = mock.patch.dict(api_v1._m.PULLS, clear=True)
        pulls.start()
        self.addCleanup(pulls.stop)
        operations.forget()
        self.addCleanup(operations.forget)

    def test_a_running_task_of_an_engine_is_listed_with_its_progress(self):
        engines.TASKS["fake"] = {
            "action": "installer",
            "statut": "en cours",
            "texte": "Downloading the model: 3 / 14 GB",
            "fait": 3,
            "total": 14,
            "erreur": "",
            "debut": time.time(),
        }
        item = items()["engine:fake"]
        self.assertEqual(
            (item["kind"], item["name"], item["action"], item["state"], item["done"], item["total"]),
            ("engine", "Fake engine", "install", "running", 3, 14),
        )
        self.assertEqual(item["text"], "Downloading the model: 3 / 14 GB")

    def test_a_download_of_a_model_by_the_engine_names_the_model_and_the_engine(self):
        """Reported with ExLlamaV3: the progress of the download of a model was only on the page of the engines, nothing said where to look."""
        engines.TASKS["fake"] = {
            "action": "telecharger:turboderp/Qwen-exl3@4.0bpw",
            "statut": "en cours",
            "texte": "Downloading: 3,2 / 14,8 GB (21 %)",
            "fait": 3_200_000_000,
            "total": 14_800_000_000,
            "erreur": "",
            "debut": time.time(),
        }
        item = items()["engine:fake"]
        self.assertEqual(
            (item["action"], item["name"], item["done"], item["total"]),
            ("download", "turboderp/Qwen-exl3 (Fake engine)", 3_200_000_000, 14_800_000_000),
        )

    def test_a_real_download_by_exllamav3_reaches_the_bar_with_its_progress(self):
        """Maintainer, 2026-11-21: « no status bar, no progress » for an ExLlamaV3 download. From the button of the models page to the bar: the engine task
        of ExLlamaV3 (an engine of its own, ADR 0020), the progress its downloader measures, the name of the model. Only the downloader is replaced."""
        import threading
        from lutin import exllamav3, managed_models

        gate = threading.Event()

        def download(depot, revision, folders, dire, annule=None, progres=None, **kwargs):
            progres(4_000_000_000, 16_000_000_000)
            dire("Téléchargement : 4,0 / 16,0 Go (25 %)")
            gate.wait(10)

        self.addCleanup(gate.set)
        self.addCleanup(lambda: engines.TASKS.pop("exllamav3", None))
        with (
            mock.patch.object(exllamav3, "download_model", download),
            mock.patch.object(managed_models, "chosen", lambda kind: kind == "exllamav3"),
            mock.patch.dict(engines.CONTEXT, hors_ligne=lambda: False),
        ):
            managed_models.download("exllamav3", "turboderp/Qwen3.6-27B-exl3", "4.0bpw")
            for _ in range(100):
                item = items().get("engine:exllamav3")
                if item and item["done"]:
                    break
                time.sleep(0.05)
            gate.set()
            for _ in range(100):  # the task ends before the test cleans up after it
                if engines.TASKS.get("exllamav3", {}).get("statut") != "en cours":
                    break
                time.sleep(0.05)
        self.assertEqual(
            (item["state"], item["action"], item["name"]),
            ("running", "download", "turboderp/Qwen3.6-27B-exl3 (ExLlamaV3)"),
        )
        self.assertEqual((item["done"], item["total"]), (4_000_000_000, 16_000_000_000))
        self.assertIn("25 %", item["text"])

    def test_a_model_downloaded_for_comfyui_and_the_copy_of_ollamas_models_are_in_the_bar(self):
        """Maintainer, 2026-11-20: the bar did not cover « skills, add-ons, ComfyUI, auxiliary programs ». The long background tasks that were missing: the download of a model
        into ComfyUI and the copy of the models of Ollama to another folder. A task that ended well leaves quietly; a failure stays until it is closed, as for the others."""
        from lutin import addons_comfyui, locations

        idle = {"etat": "", "nom": "", "fait": 0, "total": 0, "erreur": ""}
        with (
            mock.patch.dict(
                addons_comfyui.DOWNLOAD,
                dict(idle, etat="en cours", nom="flux-dev.safetensors", fait=2_000_000_000, total=11_000_000_000),
            ),
            mock.patch.dict(
                locations.COPY,
                {
                    "etat": "en cours",
                    "fait": 5_000_000_000,
                    "total": 20_000_000_000,
                    "fichier": "blob",
                    "source": "C:/a",
                    "cible": "D:/b",
                },
            ),
        ):
            seen = items()
        comfy, copy = seen["comfyui:download"], seen["copy:models"]
        self.assertEqual(
            (comfy["kind"], comfy["action"], comfy["name"], comfy["state"], comfy["done"], comfy["total"]),
            ("comfyui", "download", "flux-dev.safetensors (ComfyUI)", "running", 2_000_000_000, 11_000_000_000),
        )
        self.assertEqual(
            (copy["kind"], copy["action"], copy["state"], copy["done"], copy["total"]),
            ("copy", "copy", "running", 5_000_000_000, 20_000_000_000),
        )
        with (
            mock.patch.dict(
                addons_comfyui.DOWNLOAD, dict(idle, etat="erreur", nom="flux-dev.safetensors", erreur="Disk full")
            ),
            mock.patch.dict(locations.COPY, {"etat": "fini", "fait": 1, "total": 1}),
        ):
            seen = items()
        self.assertEqual((seen["comfyui:download"]["state"], seen["comfyui:download"]["text"]), ("failed", "Disk full"))
        self.assertNotIn("copy:models", seen, "a copy that ended well is not kept")
        with mock.patch.dict(addons_comfyui.DOWNLOAD, dict(idle, etat="fini", nom="x")):
            self.assertNotIn("comfyui:download", items())

    def test_what_ended_stays_a_moment_and_then_goes(self):
        now = time.time()
        engines.TASKS["fake"] = {
            "action": "installer",
            "statut": "termine",
            "resultat": "Installed: Fake 1.0",
            "texte": "",
            "fait": 0,
            "total": 0,
            "fin": now,
        }
        item = items()["engine:fake"]
        self.assertEqual((item["state"], item["text"]), ("done", "Installed: Fake 1.0"))
        engines.TASKS["fake"]["fin"] = now - engines.END_RESULT_S - 5
        self.assertNotIn("engine:fake", items(), "a success is kept 25 s")
        engines.TASKS["fake"].update(statut="erreur", erreur="No space left on the disk", fin=now - 60)
        item = items()["engine:fake"]
        self.assertEqual((item["state"], item["text"]), ("failed", "No space left on the disk"))
        engines.TASKS["fake"]["fin"] = now - engines.END_ERROR_S - 5
        self.assertNotIn("engine:fake", items(), "an error is kept longer, and then it goes too")

    def test_stopping_a_server_is_not_an_activity(self):
        engines.TASKS["fake"] = {
            "action": "arreter",
            "statut": "en cours",
            "texte": "",
            "fait": 0,
            "total": 0,
            "erreur": "",
            "debut": time.time(),
        }
        self.assertNotIn("engine:fake", items())

    def test_a_download_of_a_model_by_ollama_is_listed_while_it_runs_or_when_it_failed(self):
        api_v1._m.PULLS.update(
            {
                "qwen3:8b": {"statut": "en cours", "texte": "pulling", "fait": 5, "total": 10},
                "old:1b": {"statut": "termine", "texte": "", "fait": 10, "total": 10},
                "broken:7b": {"statut": "erreur", "texte": "no such model", "fait": 0, "total": 0},
            }
        )
        listed = items()
        self.assertEqual(
            (listed["model:qwen3:8b"]["state"], listed["model:qwen3:8b"]["done"], listed["model:qwen3:8b"]["total"]),
            ("running", 5, 10),
        )
        self.assertEqual(
            (listed["model:broken:7b"]["state"], listed["model:broken:7b"]["text"]), ("failed", "no such model")
        )
        self.assertNotIn("model:old:1b", listed, "a finished download is on the Models screen, not in the bar")

    def test_a_file_of_a_model_for_llamacpp_is_named_and_not_the_engine(self):
        """Maintainer, 2026-12-25: with llama.cpp the download was « very discreet »: the task did not say which model, so the bar announced a
        download of the engine and no card could show it."""
        from lutin import model_sources

        fake = engines.ENGINES["fake"]
        launched = []
        with (
            mock.patch.object(fake, "downloadable", lambda: {"possible": True, "raison": ""}),
            mock.patch.object(engines, "launch_task", lambda engine, action, work: launched.append(action)),
            mock.patch.object(model_sources.LlamaCppSource, "_require_in_use", lambda self: None),
        ):
            model_sources.LlamaCppSource(fake).download("author/Model-GGUF", "Model-Q4_K_M.gguf")
        engines.TASKS["fake"] = {"action": launched[0], "statut": "en cours", "fait": 1, "total": 4}
        item = items()["engine:fake"]
        self.assertEqual(
            (item["action"], item["name"], item["target"], item["stop"]),
            (
                "download",
                "Model-Q4_K_M.gguf (Fake engine)",
                "author/Model-GGUF@Model-Q4_K_M.gguf",
                "/engines/fake/task",
            ),
        )

    def test_a_download_that_just_ended_says_so_for_a_moment(self):
        api_v1._m.PULLS["new:8b"] = {"statut": "termine", "fin": time.time()}
        api_v1._m.PULLS["done:8b"] = {"statut": "termine", "fin": time.time() - engines.END_RESULT_S - 1}
        listed = items()
        self.assertEqual((listed["model:new:8b"]["state"], listed["model:new:8b"]["stop"]), ("done", ""))
        self.assertNotIn("model:done:8b", listed)

    def test_the_update_of_lutin_is_followed_too(self):
        from lutin import access

        with mock.patch.dict(access.UPDATE, etat="en cours", lignes=["Looking…", "Downloading 3.0.1"]):
            item = items()["lutin:update"]
        self.assertEqual((item["kind"], item["action"], item["text"]), ("lutin", "update", "Downloading 3.0.1"))
        self.assertNotIn("lutin:update", items())

    def test_a_program_being_installed_says_how_far_it_is(self):
        """The helper programs, the connectors and the skills end with their request: the other screens follow them all the same."""
        with operations.track("program", "Node.js", "install") as follow:
            follow("download", 10, 40)
            item = next(one for one in items().values() if one["kind"] == "program")
            self.assertEqual((item["name"], item["done"], item["total"]), ("Node.js", 10, 40))
        item = next(one for one in items().values() if one["kind"] == "program")
        self.assertEqual(item["state"], "done")

    def test_a_model_being_removed_is_listed_for_every_screen_then_says_it_ended(self):
        """Maintainer, 2026-11-21: the removal of a model was seen only on the screen that asked. It is listed while it runs, then « done » a moment."""
        started, release = threading.Event(), threading.Event()

        def slow_removal(name):
            started.set()
            release.wait(10)

        answers = []
        with mock.patch.object(api_v1._m, "delete_model", side_effect=slow_removal):
            worker = threading.Thread(
                target=lambda: answers.append(V.call("DELETE", "/api/v1/models/big%3A70b", V.OWNER))
            )
            worker.start()
            self.assertTrue(started.wait(10))
            running = [item for item in items().values() if item["kind"] == "model" and item["action"] == "remove"]
            release.set()
            worker.join(10)
        self.assertEqual([(item["name"], item["state"]) for item in running], [("big:70b", "running")])
        self.assertEqual(answers[0][0], 200, answers)
        ended = [item for item in items().values() if item["kind"] == "model" and item["action"] == "remove"]
        self.assertEqual([(item["state"], bool(item["finished_at"])) for item in ended], [("done", True)])

    def test_a_removal_that_fails_says_why(self):
        with mock.patch.object(api_v1._m, "delete_model", side_effect=ValueError("the file is in use")):
            V.call("DELETE", "/api/v1/models/held%3A8b", V.OWNER)
        failed = [item for item in items().values() if item["action"] == "remove"]
        self.assertEqual([(item["state"], item["text"]) for item in failed], [("failed", "the file is in use")])

    def test_a_deleted_conversation_is_told_by_its_title(self):
        status, created = V.call("POST", "/api/v1/conversations", V.OWNER, {})
        self.assertIn(status, (200, 201), created)
        self.assertEqual(V.call("DELETE", "/api/v1/conversations/" + created["id"], V.OWNER)[0], 200)
        told = [item for item in items().values() if item["kind"] == "conversation"]
        self.assertEqual([(item["action"], item["state"]) for item in told], [("remove", "done")])
        self.assertTrue(told[0]["name"])

    def test_what_ended_goes_after_its_delay(self):
        with operations.track("model", "m", "remove"):
            pass
        self.assertEqual(len(operations.items()), 1)
        self.assertEqual(operations.items(now=time.time() + operations.KEEP_DONE_S + 1), [])

    def test_nothing_running_is_an_empty_list_and_a_visitor_without_session_is_refused(self):
        self.assertEqual([item for item in items() if item.startswith(("engine:fake", "model:"))], [])
        self.assertEqual(V.call("GET", "/api/v1/activity", {})[0], 401)


if __name__ == "__main__":
    unittest.main()
