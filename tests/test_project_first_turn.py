"""The first message of a conversation already works in its project: the notes of the project and its instructions are in what the model reads
(found by story 07 of tests/test_web_app_scenarios.py: they only came from the second message on, because the conversation kept its project after
its first turn). On the fake engine of tests/test_engine.py."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine and a server (imported as a module: its tests do not run here)

from lutin import memory_store, workspaces  # noqa: E402


def system_of_last_request():
    return "\n".join(str(m.get("content")) for m in T.RECUES[-1]["messages"] if m.get("role") == "system")


class FirstTurn(unittest.TestCase):
    def setUp(self):
        # the folder of the test server is the working folder of a temporary configuration
        configuration = Path(tempfile.mkdtemp(prefix="lutin-first-turn-"))
        self.addCleanup(shutil.rmtree, configuration, True)
        (configuration / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(T.A.ROOT)}}), encoding="utf-8"
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(configuration / "config.json")})
        environment.start()
        self.addCleanup(environment.stop)

    def test_the_notes_of_the_project_are_read_from_the_first_message(self):
        project = workspaces.active(T.A.read_config())["id"]
        note = memory_store.add(
            "La base de test s'appelle zorglub", author="user", source="page", scope="project", project=project
        )
        self.addCleanup(memory_store.purge, note["id"])
        T.chat("Premier message", reponses=[[{"content": "Bien reçu."}]])
        self.assertIn(
            "La base de test s'appelle zorglub", system_of_last_request(), "the first request holds the project's notes"
        )

    def test_another_project_notes_stay_out(self):
        note = memory_store.add(
            "Secret d'un autre dossier", author="user", source="page", scope="project", project="un-autre-projet"
        )
        self.addCleanup(memory_store.purge, note["id"])
        T.chat("Premier message", reponses=[[{"content": "Bien reçu."}]])
        self.assertNotIn("Secret d'un autre dossier", system_of_last_request())


if __name__ == "__main__":
    unittest.main()
