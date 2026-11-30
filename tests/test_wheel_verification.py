"""The update wheel is checked against the SHA256SUMS.txt of the release BEFORE any installation: wrong digest, file missing from
the list, huge wheel or unexpected address = refusal, without a real network."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from lutin import cli, updates  # noqa: E402

URL = "https://github.com/Slater-proj/lutin/releases/download/v1.2.3/lutin-1.2.3-py3-none-any.whl"
CONTENT = b"contenu de la roue" * 100
DIGEST = hashlib.sha256(CONTENT).hexdigest()


class FakeStream:
    def __init__(self, data):
        self.data, self.position = data, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        block = self.data[self.position : self.position + n]
        self.position += len(block)
        return block


def http(status, text=""):
    return lambda url, entetes=None, timeout=10: (status, {}, text.encode("utf-8"))


class ExpectedDigests(unittest.TestCase):
    def test_reading_the_sha256sum_format(self):
        text = "{}  lutin-1.2.3-py3-none-any.whl\n{} *lutin-1.2.3.tar.gz\nbidule\n".format(DIGEST, "a" * 64)
        self.assertEqual(updates.expected_digest(text, "lutin-1.2.3-py3-none-any.whl"), DIGEST)
        self.assertEqual(
            updates.expected_digest(text, "lutin-1.2.3.tar.gz"), "a" * 64, "le mode binaire « * » est accepté"
        )
        self.assertIsNone(updates.expected_digest(text, "autre.whl"))
        self.assertIsNone(updates.expected_digest(text.upper().replace(DIGEST.upper(), "ZZ"), "x"))


class Download(unittest.TestCase):
    def call_download(self, status, text, data=CONTENT, url=URL):
        with tempfile.TemporaryDirectory() as d:
            res = updates.download_verified_wheel(
                url, d, http=http(status, text), opener=lambda req, timeout=0: FakeStream(data), pauses=()
            )
            return res[1], res[0].read_bytes() if res[0].exists() else None

    def test_correct_digest(self):
        verified, raw = self.call_download(200, f"{DIGEST}  lutin-1.2.3-py3-none-any.whl\n")
        self.assertTrue(verified)
        self.assertEqual(raw, CONTENT)

    def test_wrong_digest_refused_and_file_removed(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(updates.VerificationError) as e:
                updates.download_verified_wheel(
                    URL,
                    d,
                    http=http(200, "{}  lutin-1.2.3-py3-none-any.whl".format("0" * 64)),
                    opener=lambda req, timeout=0: FakeStream(CONTENT),
                )
            self.assertIn("SHA-256", str(e.exception))
            self.assertEqual(list(Path(d).iterdir()), [], "la roue douteuse ne reste pas sur le disque")

    def test_file_missing_from_the_list_refused(self):
        with self.assertRaises(updates.VerificationError):
            self.call_download(200, f"{DIGEST}  autre-chose.whl\n")

    def test_release_without_digests_flagged_but_accepted(self):
        verified, raw = self.call_download(404, "")
        self.assertFalse(verified, "ancienne publication : on le dit, on n'invente pas de vérification")
        self.assertEqual(raw, CONTENT)

    def test_other_http_error_refused(self):
        with self.assertRaises(updates.VerificationError):
            self.call_download(403, "")

    def test_a_passing_github_outage_is_waited_out_then_the_update_continues(self):
        responses = [
            (504, {}, b""),
            (502, {}, b""),
            (200, {}, f"{DIGEST}  lutin-1.2.3-py3-none-any.whl\n".encode()),
        ]
        calls = []

        def unstable_http(url, entetes=None, timeout=10):
            calls.append(url)
            return responses.pop(0)

        with tempfile.TemporaryDirectory() as d, mock.patch.object(updates.time, "sleep") as sleep_mock:
            path, verified = updates.download_verified_wheel(
                URL, d, http=unstable_http, opener=lambda req, timeout=0: FakeStream(CONTENT)
            )
            self.assertTrue(verified, "la somme est bien lue puis vérifiée : patienter ne dispense jamais de vérifier")
            self.assertEqual(path.read_bytes(), CONTENT)
        self.assertEqual(len(calls), 3)
        self.assertEqual([c.args[0] for c in sleep_mock.call_args_list], [2, 5])

    def test_github_still_down_refused_with_a_clear_message_and_nothing_installed(self):
        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.object(updates.time, "sleep"),
            self.assertRaises(updates.VerificationError) as e,
        ):
            updates.download_verified_wheel(
                URL,
                d,
                http=http(504, ""),
                opener=lambda req, timeout=0: self.fail("ne doit pas télécharger sans somme"),
            )
        self.assertIn("momentanément indisponible", str(e.exception))
        self.assertIn("504", str(e.exception))

    def test_a_cut_during_the_download_starts_again(self):
        attempts = []

        def ouvrir(req, timeout=0):
            attempts.append(1)
            if len(attempts) == 1:
                raise OSError("connexion coupée")
            return FakeStream(CONTENT)

        with tempfile.TemporaryDirectory() as d, mock.patch.object(updates.time, "sleep"):
            path, verified = updates.download_verified_wheel(
                URL, d, http=http(200, f"{DIGEST}  lutin-1.2.3-py3-none-any.whl\n"), opener=ouvrir
            )
            self.assertTrue(verified)
            self.assertEqual(path.read_bytes(), CONTENT)
        self.assertEqual(len(attempts), 2)

    def test_unexpected_addresses_and_names_refused(self):
        for url in (
            "http://github.com/x/lutin-1.2.3-py3-none-any.whl",
            "https://github.com/x/pas-lutin.whl",
            "https://github.com/x/lutin-1.2.3-py3-none-any.whl;rm",
            "https://github.com/x/../lutin-1.0.0.tar.gz",
        ):
            with self.subTest(url=url), self.assertRaises(updates.VerificationError):
                self.call_download(200, "", url=url)

    def test_abnormally_large_wheel_refused(self):
        with mock.patch.object(updates, "MAX_SIZE_WHEEL", 1000), self.assertRaises(updates.VerificationError):
            self.call_download(200, f"{DIGEST}  lutin-1.2.3-py3-none-any.whl")

    def test_no_network_is_an_oserror(self):
        def cut(*a, **k):
            raise OSError("pas de réseau")

        with tempfile.TemporaryDirectory() as d, self.assertRaises(OSError):
            updates.download_verified_wheel(URL, d, http=cut, pauses=())


class DuringUpdate(unittest.TestCase):
    def test_a_wrong_digest_installs_nothing(self):
        calls = []
        sorties, erreurs = [], []
        with (
            mock.patch.object(cli.update.config, "read_source", lambda: "github:Slater-proj/lutin"),
            mock.patch.object(cli.update, "__version__", "1.0.0"),
            mock.patch.object(cli.update.updates, "latest_release", lambda depot: ("1.2.3", URL)),
            mock.patch.object(cli.update, "backup_before_update", lambda dire=None: None),
            mock.patch.object(
                cli.update.updates, "download_verified_wheel", side_effect=updates.VerificationError("somme fausse")
            ),
            mock.patch.object(cli.update.subprocess, "run", lambda c, **k: calls.append(c)),
        ):
            code, _avant, apres = cli.detailed_update(dire=sorties.append, erreur=erreurs.append)
        self.assertEqual((code, apres, calls), (1, None, []), "pip n'est jamais lancé")
        self.assertTrue(any("somme fausse" in e for e in erreurs))


if __name__ == "__main__":
    unittest.main()
