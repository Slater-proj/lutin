"""Docker: the `lutin doctor` diagnosis, the Compose profiles of the engines, the volumes (recreating a container loses no engine, model or setting), cancelling an install."""

import tempfile
import time
import unittest
from pathlib import Path

import context  # noqa: F401
from lutin import core as _m  # noqa: F401  (imported first: otherwise import cycle)
from lutin import docker_doctor, engines

ROOT = Path(__file__).resolve().parent.parent


class Response:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def unreachable(*a, **k):
    raise OSError("injoignable")


class Mounts(unittest.TestCase):
    def test_mount_points(self):
        text = "30 22 0:27 / /data rw,relatime - ext4 /dev/sda1 rw\n31 22 0:28 / /models rw - ext4 /dev/sdb rw\n32 22 0:1 / / rw - overlay overlay rw\n"
        self.assertEqual(docker_doctor.mount_points(text), {"/data", "/models", "/"})


class Container(unittest.TestCase):
    def prepare(self):
        tmp = Path(tempfile.mkdtemp(prefix="lutin-docker-"))
        (tmp / "data").mkdir()
        (tmp / "models").mkdir()
        return tmp

    def lines(self, tmp, montages, env=None, memoire=(None, 16e9), opener=unreachable):
        env = dict({"LUTIN_HOME": str(tmp / "data"), "OLLAMA_MODELS": str(tmp / "models")}, **(env or {}))
        return docker_doctor.check_container(
            env, montages=montages, memoire=memoire, opener=opener, libre=lambda d: 50e9
        )

    def test_mounted_volumes_are_ok(self):
        tmp = self.prepare()
        lines = self.lines(tmp, {str(tmp / "data"), str(tmp / "models")})
        self.assertFalse([line for line in lines if line[0] == "erreur"], lines)

    def test_folder_not_a_volume_is_clear_error(self):
        tmp = self.prepare()
        lines = self.lines(tmp, {str(tmp / "models")})
        errors = [t for n, t in lines if n == "erreur"]
        self.assertEqual(len(errors), 1)
        self.assertIn("disparaîtront", errors[0])

    def test_low_memory_is_reported(self):
        tmp = self.prepare()
        lines = self.lines(tmp, {str(tmp / "data"), str(tmp / "models")}, memoire=(4e9, 32e9))
        self.assertTrue(any(n == "attention" and "4.0 Go" in t for n, t in lines), lines)

    def test_unreachable_engine_is_error_saying_what_to_do(self):
        tmp = self.prepare()
        lines = self.lines(
            tmp, {str(tmp / "data"), str(tmp / "models")}, env={"LUTIN_LLAMACPP_URL": "http://llamacpp:8080/v1"}
        )
        errors = [t for n, t in lines if n == "erreur"]
        self.assertTrue(errors and "profil Compose" in errors[0], lines)

    def test_responding_engine_is_ok(self):
        tmp = self.prepare()
        lines = self.lines(
            tmp,
            {str(tmp / "data"), str(tmp / "models")},
            env={"OLLAMA_URL": "http://ollama:11434"},
            opener=lambda *a, **k: Response(),
        )
        self.assertTrue(any(n == "ok" and "http://ollama:11434" in t for n, t in lines), lines)


class Host(unittest.TestCase):
    def test_without_docker_nothing_to_say(self):
        self.assertEqual(docker_doctor.check_host(qui=lambda n: None), [])

    def test_docker_arrete(self):
        class R:
            returncode, stdout = 1, b""

        lines = docker_doctor.check_host(launcher=lambda *a, **k: R(), qui=lambda n: "docker")
        self.assertEqual(lines[0][0], "attention")

    def test_wsl_memory_too_small(self):
        replies = {"version": b"27.0.1", "compose": b"2.29.0", "info": b"6000000000|Docker Desktop"}

        def lanceur(cmd, **k):
            class R:
                returncode = 0
                stdout = replies[cmd[1]]

            return R()

        lines = docker_doctor.check_host(launcher=lanceur, qui=lambda n: "docker")
        self.assertTrue(any(n == "attention" and ".wslconfig" in t for n, t in lines), lines)


class ComposeAndVolumes(unittest.TestCase):
    """CI test of the volumes: the content of the Compose files guarantees that recreating the container loses nothing."""

    def read_file(self, nom):
        return (ROOT / nom).read_text(encoding="utf-8")

    def test_each_compose_keeps_data_in_named_volume(self):
        for nom in ("docker-compose.yml", "docker-compose.slim.yml", "docker-compose.moteurs.yml"):
            t = self.read_file(nom)
            self.assertIn("lutin-data:/data", t, nom)
            self.assertRegex(t, r"(?m)^volumes:\n(?:[ \t]+.*\n)*?[ \t]+lutin-data:", nom)

    def test_every_compose_mounts_the_workspace_folder_the_docs_create(self):
        """The docs create and chown ./workspace; a compose that mounts ./travail makes Docker create it as root, and the container refuses to start."""
        for f in sorted(ROOT.glob("docker-compose*.yml")):
            t = f.read_text(encoding="utf-8")
            self.assertNotIn("./travail", t, f.name)
            if "/data" in t:
                self.assertIn("./workspace:/workspace", t, f.name)

    def test_models_are_in_named_volume(self):
        self.assertIn("lutin-models:/models", self.read_file("docker-compose.yml"))
        self.assertIn("lutin-models:/root/.ollama", self.read_file("docker-compose.moteurs.yml"))

    def test_engine_profiles(self):
        t = self.read_file("docker-compose.moteurs.yml")
        for profile in ("ollama", "llamacpp-cpu", "llamacpp-cuda", "llamacpp-vulkan", "llamacpp-intel"):
            self.assertIn('profiles: ["%s"]' % profile, t)
        self.assertIn("LUTIN_LLAMACPP_URL: http://llamacpp:8080/v1", t)
        self.assertEqual(t.count("aliases: [llamacpp]"), 1, "l'alias vient du bloc commun")

    def test_start_neither_reinstalls_nor_erases(self):
        e = self.read_file("docker/entrypoint.sh")
        self.assertNotRegex(e, r"\brm\s+-rf?\b")
        self.assertIn("--reconfigure", e, "la configuration est réappliquée, pas recréée")
        self.assertIn("--no-models", e)
        self.assertIn("--no-ollama", e)

    def test_the_start_reads_the_english_name_of_each_variable_it_reads(self):
        """The shell reads its variables itself, before Lutin applies lutin.environment: an English name (LUTIN_LEVEL) was ignored in Docker."""
        from lutin import environment

        e = self.read_file("docker/entrypoint.sh")
        for english, original in environment.ALIASES.items():
            if original in e:
                self.assertIn(english, e, f"{original} is read by the start, {english} must be too")


class Settings(unittest.TestCase):
    def test_llamacpp_address_comes_from_environment(self):
        import os
        from unittest import mock

        engine = engines.ENGINES["llamacpp"]
        with mock.patch.dict(os.environ, {"LUTIN_LLAMACPP_URL": "http://llamacpp:8080"}):
            self.assertTrue(engine.is_external())
            self.assertEqual(engine.address(), "http://llamacpp:8080/v1")


class Cancellation(unittest.TestCase):
    def test_cancel_stops_operation_and_keeps_resume(self):
        class FakeEngine:
            id, name = "faux", "Faux"

            def perform(self, action, progress):
                for i in range(200):
                    progress("téléchargement", i, 200)  # raises ErreurAnnule when the user cancels
                    time.sleep(0.02)

            def status(self):
                return {}

        engines.launch_task(FakeEngine(), "installer")
        time.sleep(0.2)
        self.assertTrue(engines.cancel_task("faux"))
        for _ in range(100):
            if engines.task("faux")["statut"] != "en cours":
                break
            time.sleep(0.05)
        self.assertEqual(engines.task("faux")["statut"], "annule")
        self.assertEqual(engines.task("faux")["erreur"], "")
        self.assertFalse(engines.cancel_task("faux"), "rien à annuler ensuite")


if __name__ == "__main__":
    unittest.main()
