"""Strict offline mode and the features added since 1.0 (V2 SECURITY-007), proved with a network that does not exist.

`tests/test_offline.py` holds the 1.0 egress points. Here, for each V2 feature that could reach out, the strict offline mode
is switched on for real (the setting `LUTIN_HORS_LIGNE`, read by `offline.is_active`, never a patched answer) and the
socket layer is replaced by `network_block.NetworkBlock`, which refuses and records every attempt to leave this machine.
What is fixed, per feature:

- fallback chain (`provider_retry`): a remote engine of the chain is never tried, the person is told why the chain stopped,
  and a local engine of the chain still answers; the same chain online does try the remote one (the positive control: the
  block sees what it must);
- Docker workspace: the container has no network in strict mode even when the setting allows it, a missing image is never
  pulled, and Lutin itself opens no connection while it opens, runs and destroys a workspace;
- memory portability: export and import work offline (a bundle is a file the person carries), a text that holds an address
  is kept as text and never fetched, and an address given in place of a bundle is refused clearly;
- OTLP export: refused in strict mode (`offline`) whatever the address, even this machine's, with nothing sent and no
  thread started; allowed online to a remote address only when the person said so (positive control);
- trajectory export: written on this machine only, works offline, and refuses clearly without the consent.

The OTLP and trajectory classes run when those modules are present (they come from the observability and learning batches
and are tested here once the branches are merged).
"""

import json
import os
import random
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import test_agent_model_call as MC  # the scripted engine and its environment (imported as a module: its tests do not run here)
import test_projects as P  # a temporary data folder with every migration done (idem)
from fake_docker_program import FakeDocker
from network_block import NetworkBlock
from outbound_rules import allowing

from lutin import core as _m  # noqa: E402
from lutin import docker_workspace, engines, failures, memory_portability, memory_store, offline, openai_engine  # noqa: E402
from lutin import provider_retry, store  # noqa: E402

OFFLINE = {"LUTIN_HORS_LIGNE": "1"}
ONLINE = {"LUTIN_HORS_LIGNE": "non"}


WHO = {"roots": [], "users": ["zelda-user"], "machines": ["NEBULA-PC"]}


class TheBlockItself(unittest.TestCase):
    """The positive control of everything below: the block sees a call that leaves, and lets this machine through."""

    def test_a_call_that_leaves_is_seen_and_refused(self):
        import socket
        import urllib.request

        datagram = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(datagram.close)
        with NetworkBlock() as block:
            with self.assertRaises(OSError):
                urllib.request.urlopen("http://203.0.113.9/x", timeout=2)
            with self.assertRaises(OSError):
                socket.create_connection(("collector.example", 4318), timeout=2)
            with self.assertRaises(OSError):
                datagram.sendto(b"x", ("198.51.100.4", 53))
        self.assertGreaterEqual(len(block.attempts), 3)
        self.assertTrue(any(host == "203.0.113.9" for _kind, host in block.attempts))
        self.assertTrue(any(host == "collector.example" for _kind, host in block.attempts))

    def test_this_machine_passes_through(self):
        import socket

        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with NetworkBlock() as block:
            socket.create_connection(server.getsockname(), timeout=2).close()
        server.close()
        self.assertEqual(block.attempts, [])


# ------------------------------------------------------------------------------------------------ the fallback chain
class Cloud(openai_engine.OpenAIEngine):
    """An engine reached at a remote address (a cloud provider)."""

    id, name = "cloud-offline-test", "Cloud"

    def address(self):
        return "https://api.example.com/v1"


class Local(MC.Scripted):
    """A scripted engine on this machine: it has no address, as Ollama follows its own local one."""

    id, name = "local-offline-test", "Local"


def refused():
    import urllib.error

    return urllib.error.URLError(ConnectionRefusedError(10061, "connection refused"))


class FallbackChain(MC.Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(engines.ENGINES.pop, Cloud.id, None)
        self.addCleanup(engines.ENGINES.pop, Local.id, None)
        engines.save(Cloud())
        engines.save(Local([[MC.chunk("ok"), MC.done()]]))

    def run_chain(self, chain, mode):
        primary = MC.Scripted([refused(), refused(), refused()])
        r = {"modele": "small", "num_ctx": 4096, "moteur": "fake", "repli_fournisseurs": chain, "machine": ""}

        class Stop(threading.Event):
            def wait(self, timeout=None):
                return False

        with (
            mock.patch.dict(os.environ, mode),
            mock.patch.object(provider_retry, "_random", random.Random(3)),
            mock.patch.dict(engines.CONTEXT, {"hors_ligne": offline.is_active}),  # the real answer, not a stub
            NetworkBlock() as block,
        ):
            result, events, _conv, r, _ctx = self.call(primary, stop=Stop(), r=r)
        return result, events, r, block

    def test_strict_mode_never_tries_a_remote_engine_of_the_chain(self):
        result, events, r, block = self.run_chain([f"{Cloud.id}:big-model"], OFFLINE)
        self.assertEqual(block.attempts, [], "nothing left this machine")
        self.assertEqual(r["moteur"], "fake", "the chain did not switch to the remote engine")
        self.assertEqual(result[:2], (False, False))
        self.assertEqual([e for e in events if e.get("type") == "fournisseur"], [], "no switch announced")
        said = [e for e in events if e.get("type") == "info" and e.get("category") == failures.SECURITY]
        self.assertEqual(len(said), 1, "the person is told why the chain stopped")
        self.assertIn(Cloud.id, said[0]["texte"])

    def test_strict_mode_still_falls_back_to_an_engine_on_this_machine(self):
        _result, _events, r, block = self.run_chain([f"{Cloud.id}:big-model", f"{Local.id}:m"], OFFLINE)
        self.assertEqual(block.attempts, [])
        self.assertEqual(r["moteur"], Local.id)

    def test_online_the_chain_says_that_the_remote_engine_is_farther_and_a_request_sent_there_leaves(self):
        allowing(self, "", internet=True)
        _result, events, r, _block = self.run_chain([f"{Cloud.id}:big-model"], ONLINE)
        self.assertEqual(r["moteur"], "fake", "a request does not go farther by itself (ADR 0048)")
        said = [e["texte"] for e in events if e.get("type") == "info" and e.get("category") == failures.SECURITY]
        self.assertEqual(len(said), 1)
        self.assertIn("choisis-le toi-même", said[0], "not the refusal of the strict mode")
        # the person chooses it: the block sees the request leave
        with (
            mock.patch.dict(os.environ, ONLINE),
            mock.patch.dict(engines.CONTEXT, {"hors_ligne": offline.is_active}),
            NetworkBlock() as block,
        ):
            self.call(engines.ENGINES[Cloud.id], r=dict(r, moteur=Cloud.id, modele="big-model"))
        self.assertTrue(any(host == "api.example.com" for _kind, host in block.attempts), block.attempts)

    def test_the_choice_of_the_next_engine_follows_the_real_mode(self):
        allowing(self, "", internet=True)
        settings = {provider_retry.SETTING: [f"{Cloud.id}:m"], "moteur": Cloud.id}  # it already answers there
        for mode, expected in ((OFFLINE, provider_retry.OFFLINE), (ONLINE, None)):
            with mock.patch.dict(os.environ, mode), mock.patch.dict(engines.CONTEXT, {"hors_ligne": offline.is_active}):
                found, skipped = provider_retry.next_in_chain(settings, [], project="")
            self.assertEqual(found is None, expected is not None, mode)
            self.assertEqual([reason for _entry, reason in skipped], [expected] if expected else [])


# ------------------------------------------------------------------------------------------------ the Docker workspace
class DockerWorkspace(unittest.TestCase):
    IMAGE = "workspace-test:1"

    def setUp(self):
        self.docker = FakeDocker()
        self.addCleanup(shutil.rmtree, self.docker.state, True)
        self.project = Path(tempfile.mkdtemp(prefix="lutin-offline-ws-"))
        self.addCleanup(shutil.rmtree, self.project, True)
        for patch in (
            mock.patch.dict(os.environ, {"LUTIN_DOCKER_EXE": str(self.docker.exe)}),
            mock.patch.object(_m, "settings", return_value={"docker_image": self.IMAGE, "docker_reseau": True}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        docker_workspace.CACHE.clear()
        docker_workspace.RUNNING.clear()
        self.addCleanup(docker_workspace.RUNNING.clear)
        shutil.rmtree(docker_workspace.folder(), ignore_errors=True)

    def run_command(self, mode):
        with mock.patch.dict(os.environ, mode), NetworkBlock() as block:
            workspace = docker_workspace.open_workspace(self.project)
            docker_workspace.exec_plan(docker_workspace.read(workspace["id"]), "echo hi", True)
            docker_workspace.destroy(workspace["id"]) if hasattr(docker_workspace, "destroy") else None
        return self.docker.where("run")[-1], block

    def network_of(self, run):
        return run[run.index("--network") + 1]

    def test_strict_mode_gives_the_container_no_network_even_when_the_setting_allows_it(self):
        run, block = self.run_command(OFFLINE)
        self.assertEqual(self.network_of(run), "none")
        self.assertEqual(block.attempts, [], "Lutin itself opened no connection")

    def test_online_the_setting_is_what_gives_a_network(self):
        run, _block = self.run_command(ONLINE)
        self.assertEqual(self.network_of(run), "bridge")

    def test_a_missing_image_is_never_pulled_in_either_mode(self):
        for mode in (OFFLINE, ONLINE):
            docker_workspace.RUNNING.clear()
            self.docker.set({})
            workspace = docker_workspace.open_workspace(self.project)  # opened while the image was there
            self.docker.set({"images": []})  # then it is removed
            with (
                mock.patch.dict(os.environ, mode),
                NetworkBlock() as block,
                self.assertRaises(docker_workspace.DockerError) as caught,
            ):
                docker_workspace.exec_plan(docker_workspace.read(workspace["id"]), "echo hi", True)
            self.assertEqual(caught.exception.code, "no_image", mode)
            self.assertIn("ne télécharge jamais", str(caught.exception))
            self.assertEqual(block.attempts, [], mode)
        self.assertEqual(self.docker.where("pull"), [])
        self.assertTrue(all("pull" not in call["argv"] for call in self.docker.calls()))


# ------------------------------------------------------------------------------------------------ memory portability
class MemoryPortability(P.Base):
    def setUp(self):
        super().setUp()
        self.fact = memory_store.add(
            "La documentation est sur https://docs.example.org/guide",
            author="user",
            source="page",
            scope="project",
            project="site",
        )
        memory_store.add("Le thème est sombre", author="user", source="page", scope="project", project="site")
        env = mock.patch.dict(os.environ, OFFLINE)
        env.start()
        self.addCleanup(env.stop)
        self.assertTrue(offline.is_active())

    def test_export_and_import_work_offline_and_open_no_connection(self):
        with NetworkBlock() as block:
            bundle = memory_portability.export_bundle("project", "site")
            self.assertEqual(len(bundle["memories"]), 2)
            for memory in memory_store.listing("project", "site"):
                memory_store.purge(memory["id"])
            self.assertEqual(memory_store.listing("project", "site"), [])
            seen = memory_portability.import_bundle(bundle, dry_run=True)
            self.assertEqual(memory_store.listing("project", "site"), [], "a dry run writes nothing")
            memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual(block.attempts, [])
        self.assertTrue(seen)
        back = {m["text"] for m in memory_store.listing("project", "site")}
        self.assertIn("La documentation est sur https://docs.example.org/guide", back, "an address stays text")

    def test_an_address_in_place_of_a_bundle_is_refused_and_not_fetched(self):
        with NetworkBlock() as block:
            for given in (
                "https://example.org/memory.json",
                {"url": "https://example.org/memory.json"},
                {"format": "lutin-memory", "version": 1, "source": "https://example.org/x"},
            ):
                with self.assertRaises(ValueError) as caught:
                    memory_portability.import_bundle(given, dry_run=False)
                self.assertTrue(str(caught.exception), "the refusal says something")
        self.assertEqual(block.attempts, [])

    def test_the_module_reaches_for_no_network_at_all(self):
        source = Path(memory_portability.__file__).read_bytes().decode("utf-8")
        for word in ("socket", "urllib", "http.client", "requests", "ssl", "smtplib"):
            self.assertNotIn("import " + word, source)
            self.assertNotIn("from " + word, source)


# ------------------------------------------------------------------------------------------------ OTLP export
class OtlpExport(P.Base):
    EVENTS = Path(__file__).resolve().parent / "fixtures" / "replay_stored_events.json"

    def setUp(self):
        super().setUp()
        from lutin import otlp_export

        self.otlp = otlp_export
        self.events = json.loads(self.EVENTS.read_bytes().decode("utf-8"))

    def settings(self, address, remote=False):
        return {"export_otlp": True, "otlp_adresse": address, "otlp_distant": remote}

    def test_strict_mode_refuses_the_export_whatever_the_address_and_sends_nothing(self):
        for address, remote in (
            ("http://127.0.0.1:4318", False),
            ("https://collector.example.com:4318", True),
            ("http://203.0.113.5:4318", True),
        ):
            with (
                mock.patch.dict(os.environ, OFFLINE),
                NetworkBlock() as block,
                self.assertRaises(self.otlp.Refused) as caught,
            ):
                self.otlp.export("abcd1234", settings=self.settings(address, remote), events=self.events)
            self.assertEqual(caught.exception.code, "offline", address)
            self.assertEqual(block.attempts, [], address)

    def test_a_turn_that_ends_starts_no_export_in_strict_mode(self):
        with (
            mock.patch.dict(os.environ, OFFLINE),
            mock.patch.object(self.otlp.threading, "Thread", side_effect=AssertionError("a thread was started")),
            NetworkBlock() as block,
        ):
            started = self.otlp.turn_ended("abcd1234", self.settings("https://collector.example.com", True))
        self.assertFalse(started)
        self.assertEqual(block.attempts, [])

    def test_online_a_remote_address_the_person_allowed_is_what_gets_the_export(self):
        with (
            mock.patch.dict(os.environ, ONLINE),
            NetworkBlock() as block,
            self.assertRaises(OSError),  # the block refuses: the export did try
        ):
            self.otlp.export("abcd1234", settings=self.settings("http://203.0.113.5:4318", True), events=self.events)
        self.assertTrue(any(host == "203.0.113.5" for _kind, host in block.attempts), block.attempts)

    def test_off_by_default_it_never_connects(self):
        with (
            mock.patch.dict(os.environ, ONLINE),
            NetworkBlock() as block,
            self.assertRaises(self.otlp.Refused) as caught,
        ):
            self.otlp.export("abcd1234", settings={"otlp_adresse": "http://203.0.113.5:4318"}, events=self.events)
        self.assertEqual(caught.exception.code, "off")
        self.assertEqual(block.attempts, [])


# ------------------------------------------------------------------------------------------------ trajectory export
class TrajectoryExport(P.Base):
    def setUp(self):
        super().setUp()
        from lutin import trajectory

        self.trajectory = trajectory
        trajectory.folder().mkdir(parents=True, exist_ok=True)
        self.addCleanup(lambda: [f.unlink() for f in trajectory.folder().glob("*") if f.is_file()])
        self.conv = _m.conv_new()
        self.conv["messages"] = [
            {"role": "user", "content": "Bonjour", "ts": "x"},
            {"role": "assistant", "content": "Bonjour, voir https://example.org/doc"},
        ]
        _m.conv_write(self.conv)

    def test_the_export_is_a_local_file_and_works_offline(self):
        with mock.patch.dict(os.environ, OFFLINE), NetworkBlock() as block:
            done = self.trajectory.export(self.conv["id"], consent=True, who=WHO)
        self.assertEqual(block.attempts, [])
        self.assertTrue((self.trajectory.folder() / done["file"]).is_file())

    def test_without_the_consent_it_refuses_clearly_and_touches_nothing(self):
        before = sorted(p.name for p in self.trajectory.folder().glob("*"))
        with (
            mock.patch.dict(os.environ, OFFLINE),
            NetworkBlock() as block,
            self.assertRaises(self.trajectory.ConsentRequired) as caught,
        ):
            self.trajectory.export(self.conv["id"], who=WHO)
        self.assertTrue(str(caught.exception))
        self.assertEqual(block.attempts, [])
        self.assertEqual(sorted(p.name for p in self.trajectory.folder().glob("*")), before)

    def test_there_is_no_way_to_send_a_trajectory(self):
        public = {name for name in dir(self.trajectory) if not name.startswith("_")}
        self.assertFalse({n for n in public if any(w in n.lower() for w in ("send", "upload", "post", "push", "sync"))})


if __name__ == "__main__":
    store.close()
    unittest.main()
