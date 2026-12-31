"""Where a destination is (lutin.locality, ADR 0048): one answer for every part of Lutin."""

import unittest
from unittest import mock

import context  # noqa: F401

from lutin import docker_engines, engines, locality, offline  # noqa: E402

HERE, LAN, FAR = locality.THIS_MACHINE, locality.LOCAL_NETWORK, locality.INTERNET


def names(table):
    """A name server that knows these names only."""

    def resolve(host):
        if host not in table:
            raise OSError("unknown")
        return set(table[host])

    return resolve


class Addresses(unittest.TestCase):
    def test_each_kind_of_address(self):
        for address, place in (
            ("http://127.0.0.1:11434", HERE),
            ("http://localhost:8080/v1", HERE),
            ("HTTP://LOCALHOST", HERE),
            ("http://[::1]:8080", HERE),
            ("::1", HERE),
            ("127.8.9.1", HERE),
            ("http://[::ffff:127.0.0.1]/", HERE),
            ("http://192.168.1.50:8000", LAN),
            ("10.1.2.3", LAN),
            ("172.31.255.1", LAN),
            ("100.101.1.2", LAN),
            ("169.254.3.4", LAN),
            ("fd12::1", LAN),
            ("http://[fe80::1%25eth0]:80", LAN),
            ("172.32.0.1", FAR),
            ("8.8.8.8", FAR),
            ("203.0.113.7", FAR),
            ("2606:4700::1111", FAR),
            ("0.0.0.0", FAR),
            ("", FAR),
            ("http://", FAR),
            ("http://[bad", FAR),
        ):
            with self.subTest(address):
                self.assertEqual(locality.of(address, env={}, resolve=names({})), place)

    def test_an_address_that_only_looks_local_is_not(self):
        for address in (
            "http://127.0.0.1@evil.example/",
            "http://127.0.0.1.evil.example",
            "http://localhost.evil.example",
        ):
            with self.subTest(address):
                self.assertFalse(locality.is_this_machine(address, env={}))
                self.assertEqual(locality.of(address, env={}, resolve=names({})), FAR)

    def test_a_name_is_as_far_as_its_farthest_address(self):
        known = names(
            {"nas": ["192.168.1.9"], "mixed": ["192.168.1.9", "93.184.216.34"], "me": ["127.0.0.1"], "void": []}
        )
        self.assertEqual(locality.of("http://nas:8080", env={}, resolve=known), LAN)
        self.assertEqual(locality.of("mixed", env={}, resolve=known), FAR)
        self.assertEqual(locality.of("me", env={}, resolve=known), LAN, "a name may lead elsewhere tomorrow")
        self.assertEqual(locality.of("void", env={}, resolve=known), FAR)
        self.assertEqual(locality.of("nobody-knows", env={}, resolve=known), FAR, "when in doubt, it leaves")

    def test_places_are_ordered(self):
        self.assertTrue(locality.farther(FAR, LAN))
        self.assertTrue(locality.farther(locality.PAIRED_MACHINE, HERE))
        self.assertFalse(locality.farther(LAN, LAN))


class Containers(unittest.TestCase):
    def test_the_containers_of_the_installation_are_this_machine_in_docker_only(self):
        for name in ("ollama", "llamacpp", "host.docker.internal"):
            with self.subTest(name):
                self.assertEqual(locality.of(f"http://{name}:1", env={"LUTIN_DOCKER": "1"}, resolve=names({})), HERE)
                self.assertEqual(locality.of(f"http://{name}:1", env={}, resolve=names({})), FAR)

    def test_a_name_said_by_the_person_is_added(self):
        env = {"LUTIN_DOCKER": "1", "LUTIN_LOCAL_HOSTS": "my-engine, 172.17.0.1"}
        self.assertEqual(locality.of("http://my-engine:80", env=env, resolve=names({})), HERE)
        self.assertEqual(locality.of("http://172.17.0.1:80", env=env, resolve=names({})), HERE)
        self.assertEqual(locality.of("http://other:80", env=env, resolve=names({"other": ["172.18.0.4"]})), LAN)

    def test_ollama_in_a_container_beside_is_still_not_installed_by_lutin(self):
        with mock.patch.dict("os.environ", {"LUTIN_DOCKER": "1"}):
            self.assertTrue(docker_engines.external_ollama({"OLLAMA_URL": "http://ollama:11434"}))
            self.assertFalse(docker_engines.external_ollama({"OLLAMA_URL": "http://127.0.0.1:11434"}))


class EveryoneAsksHere(unittest.TestCase):
    def test_the_functions_of_2_2_give_the_same_answer(self):
        with mock.patch.object(locality, "_resolve", names({})):
            for address in ("http://127.0.0.1:1", "http://192.168.1.9:1", "http://8.8.8.8"):
                place = locality.of(address)
                with self.subTest(address):
                    self.assertEqual(engines.is_local(address), place == HERE)
                    self.assertEqual(offline.address_allowed(locality.host_of(address)), place != FAR)


if __name__ == "__main__":
    unittest.main()
