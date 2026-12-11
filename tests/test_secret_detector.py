"""The shared secrets detector (V2 F-8, SECURITY-008, SECURITY-010): known shapes found, ordinary text left alone.

Every fake secret is built at run time from pieces, so that the repository's own secret scan (gitleaks, in CI) never
reads a whole one in this file.
"""

import random
import string
import unittest

import context  # noqa: F401

from lutin import secret_detector as D

_RANDOM = random.Random(20261204)


def chars(n, alphabet=string.ascii_letters + string.digits):
    return "".join(_RANDOM.choice(alphabet) for _ in range(n))


def j(*pieces):
    return "".join(pieces)


UPPER_DIGITS = string.ascii_uppercase + string.digits
URLSAFE = string.ascii_letters + string.digits + "_-"

# (kind, text, the secret itself, which must be gone after redaction)
SECRETS = []


def secret(kind, value, before="", after=""):
    SECRETS.append((kind, before + value + after, value))


secret("openai key", j("s", "k-", "proj-", chars(48, URLSAFE)), "OPENAI=")
secret("openai key", j("s", "k-", chars(40)), "key ", " in the file")
secret("anthropic key", j("s", "k-", "ant-", "api03-", chars(80, URLSAFE)))
secret("github token", j("gh", "p_", chars(36)), "token ")
secret("github token", j("github", "_pat_", chars(22), "_", chars(59)))
secret("gitlab token", j("gl", "pat-", chars(20, URLSAFE)))
secret("slack token", j("xo", "xb-", chars(12, string.digits), "-", chars(24)))
secret("aws access key", j("AK", "IA", chars(16, UPPER_DIGITS)), "id=")
secret("google key", j("AI", "za", chars(35, URLSAFE)))
secret("stripe key", j("sk", "_live_", chars(24)))
secret("hugging face token", j("h", "f_", chars(34)))
secret("npm token", j("np", "m_", chars(36)))
secret("pypi token", j("pypi", "-AgE", chars(60, URLSAFE)))
secret("tavily key", j("tv", "ly-", chars(32)))
secret("groq key", j("gs", "k_", chars(52)))
secret("telegram bot token", j(chars(9, string.digits), ":AA", chars(33, URLSAFE)))
secret(
    "json web token",
    j("ey", "J", chars(20, URLSAFE), ".ey", "J", chars(30, URLSAFE), ".", chars(43, URLSAFE)),
    "cookie: ",
)
secret(
    "private key",
    j("-----BEGIN ", "RSA PRIVATE", " KEY-----\n", chars(64), "\n", chars(64), "\n-----END RSA PRIVATE", " KEY-----"),
    "here:\n",
    "\nend",
)
secret(
    "private key",
    j("-----BEGIN ", "OPENSSH PRIVATE", " KEY-----\n", chars(70), "\n-----END OPENSSH PRIVATE", " KEY-----"),
)
secret("password in an address", j("Hu", chars(10)), "postgres://app:", "@db.local:5432/app")
secret("password in an address", j("p4", chars(8)), "mongodb+srv://user:", "@cluster0.example.net/db")
secret("password in an address", j("r3", chars(8)), "redis://:", "@cache:6379/0")
secret("password", j("Zx", chars(12)), "Server=db;Database=app;User Id=sa;Password=", ";")
secret("authorization header", j(chars(40, URLSAFE)), "Authorization: Bearer ")
secret("authorization header", j(chars(28, string.ascii_letters + "+/"), "=="), "Authorization: Basic ")
secret("secret value", j("Kq", chars(14)), "password = '", "'")
secret("secret value", j("v9", chars(20)), '{"api_key": "', '"}')
secret("secret value", j("Xy", chars(16)), "DB_PASSWORD=")
secret("secret value", j("Mm", chars(18)), "client_secret: ")
secret("secret value", j("t0", chars(22)), "export SERVICE_TOKEN=")
# Added last, so the values above (and the indices `test_secret_storage` takes) stay the same.
secret("authorization header", j(chars(32, URLSAFE)), "curl -H 'X-Upstream: Bearer ", "'")
secret("password", j("Pw", chars(12)), "Driver={SQL Server};Server=db;Uid=sa;Pwd=", ";")

ORDINARY = [
    "The password is required to log in.",
    "Le mot de passe est demandé à la connexion.",
    "token budget: 4096 tokens per turn",
    "password = os.environ['DB_PASSWORD']",
    "api_key = config.get('api_key')",
    'api_key = "<your key here>"',
    "API_KEY=${API_KEY}",
    "TOKEN=%TOKEN%",
    "password: changeme",
    "secret: xxxxxxxx",
    "password = ********",
    "commit 98dce182a8ffd838dafffc1dcdd8b46b71d9b46a",
    "id 3b3449dc-aaa0-4923-b228-323f014f5957",
    "pip install scikit-learn sk-video",
    "def check_password(password):",
    "https://user@example.com/path",
    "http://example.com:8080/a@b",
    "mailto:someone@example.com",
    "BEGIN PRIVATE KEY is a header line, not a key",
    "the access_key field holds the key id",
    "Bearer tokens expire after an hour.",
    "ghp_ is the prefix of a GitHub token",
    "time 12:30 at the station",
    "password_hint = 'the name of the dog'",
    "",
]


class Detector(unittest.TestCase):
    longMessage = False

    def test_each_known_shape_is_found_and_redacted(self):
        for kind, text, value in SECRETS:
            with self.subTest(kind=kind):
                found = D.find(text)
                self.assertTrue(found, f"{kind}: not found")
                self.assertIn(kind, [f.kind for f in found], f"{kind}: found as {[f.kind for f in found]}")
                self.assertTrue(D.contains(text))
                redacted = D.redact(text)
                self.assertNotIn(value, redacted, f"{kind}: still there after redaction")
                self.assertIn(D.MARK.format(kind), redacted)

    def test_ordinary_text_is_left_alone(self):
        for text in ORDINARY:
            with self.subTest(text=text):
                self.assertEqual(D.find(text), [], f"false finding in: {text}")
                self.assertEqual(D.redact(text), text)

    def test_what_surrounds_a_secret_is_kept(self):
        key = j("gh", "p_", chars(36))
        text = f"set the token {key} then run git push"
        self.assertEqual(D.redact(text), "set the token [secret removed: github token] then run git push")

    def test_several_secrets_and_overlaps(self):
        key, password = j("s", "k-", chars(40)), j("Pw", chars(12))
        text = f"OPENAI_API_KEY={key}\npassword={password}\n"
        self.assertEqual([f.kind for f in D.find(text)], ["openai key", "secret value"])
        redacted = D.redact(text)
        self.assertNotIn(key, redacted)
        self.assertNotIn(password, redacted)
        self.assertEqual(redacted.count("[secret removed:"), 2, "one mark per secret, never two for one")

    def test_an_unfinished_private_key_is_still_removed(self):
        text = j("-----BEGIN ", "EC PRIVATE", " KEY-----\n", chars(64), "\n", chars(20))
        self.assertEqual(D.redact(text), D.MARK.format("private key"))

    def test_kinds_never_repeat_the_secret(self):
        key = j("h", "f_", chars(34))
        self.assertEqual(D.kinds(f"a {key} b {key}"), ["hugging face token"])

    def test_redaction_is_stable(self):
        for _, text, _ in SECRETS:
            once = D.redact(text)
            self.assertEqual(D.redact(once), once, "a redacted text has nothing left to find")

    def test_large_text_stays_fast(self):
        import time

        text = ("ordinary words and numbers 12345 " * 30000) + j("gh", "p_", chars(36))
        started = time.perf_counter()
        self.assertEqual(len(D.find(text)), 1)
        self.assertLess(time.perf_counter() - started, 2.0, "about 1 MB is read in well under two seconds")


if __name__ == "__main__":
    unittest.main()
