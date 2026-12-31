"""Server robustness: absurd requests on every route (invalid JSON, unexpected types, huge texts, trap paths) must never give an
internal error (500) nor bring the server down.

It is a real Lutin server in a temporary folder (see tools/captures.py). The routes that act on the machine (shutdown, restart,
update, model installation, access level, models folder...) are excluded: the test is about the robustness of the request
parsing, not about those actions."""

import http.client
import json
import re
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import context  # noqa: F401

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
# Excluded routes: they really act on the machine, on the Internet or on other data than the test server's.
EXCLUDED = (
    "/access",
    "/lutin/update",
    "/lutin/restart",
    "/lutin/check",
    "/lutin/startup",
    "/offline",
    "/actions/",
    "/install",
    "/helper-programs",
    "/models/folder",
    "/models/check",
    "/models/library",
    "/models/variants",
    "/bench",
    "/speed-test",
    "/calibration",
    "/self-test",
    "/unload",
    "/free-graphics-memory",
    "/takeover",
    "/import-claude",
    "/git",
    "/web-search/test",
    "/move",
    "/language",
    "/third-party-skills",
    "/backup/restore",
    "/engines/comparison",
    "/measure",
    "/run",
    "/node/shutdown",
    "/machines/",
    "/search-by-meaning",
    "/github",
    "/models/proposals",
    "/models/recommendation",
    "/engines/x/models",
    "/devices",
    "/node/pairing-code",
)
CLES = (
    "id",
    "conversation",
    "chemin",
    "nom",
    "texte",
    "mode",
    "modele",
    "message",
    "requete",
    "fichier",
    "fichiers",
    "dossier",
    "action",
    "pin",
    "url",
    "titre",
    "liste",
    "epingle",
    "choix",
    "garder",
    "reglages",
    "flux",
    "brouillon",
    "publication",
    "quand",
    "brief",
    "motifs",
    "consigne",
    "regulier",
    "intervalle_h",
    "actif",
    "section",
    "ok",
    "images",
    "pieces",
    "travail",
    "remplacer_depuis",
    "note",
    "heure",
    "jours",
    "prompt",
    "commande",
    "ancien",
    "nouveau",
    "contenu",
    "debut",
    "fin",
    "motif",
    "images",
    "version",
)


def routes():
    """Every route of /api/v1 (its table, lutin.api_v1.ROUTES), its parameters filled with "x", but those of EXCLUDED; and the
    models, deleted, kept out (DELETE /models/x would ask the engine)."""
    sys.path.insert(0, str(SRC))
    from lutin import api_v1

    found = sorted({(r["method"], re.sub(r"\{[a-z_]+\}", "x", r["path"])) for r in api_v1.table()})
    return [
        (m, r)
        for m, r in found
        if not any(x in r for x in EXCLUDED)
        and not (m in ("POST", "DELETE") and r in ("/api/v1/models", "/api/v1/models/x"))
    ]


def variants():
    """The absurd request bodies: every known key gets a value of an unexpected type."""
    for value in (
        None,
        123,
        -1,
        3.5,
        True,
        "x" * 5000,
        "../../../etc/passwd",
        "C:\\Windows\\System32",
        "\x00\x01",
        ["a", 1],
        {"a": {"b": []}},
        "é" * 300,
    ):
        yield json.dumps(dict.fromkeys(CLES, value)).encode("utf-8")
    yield b"{}"
    yield b"[1, 2, 3]"
    yield b"null"
    yield b'"texte"'
    yield b"{pas du json"
    yield b""
    yield json.dumps({"message": "x" * 70000, "conversation": "x" * 200}).encode("utf-8")
    yield ("[" * 3000 + "]" * 3000).encode("utf-8")


class Robustesse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tools"))
        import captures

        cls.server_context = captures.serveur_demo()
        cls.port, cls.tmp = cls.server_context.__enter__()
        cls.jeton = json.loads((cls.tmp / "home" / "donnees" / "console.json").read_text(encoding="utf-8"))["jeton"]

    @classmethod
    def tearDownClass(cls):
        cls.server_context.__exit__(None, None, None)

    def call(self, path, body=None, method=None):
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path),
            data=body,
            method=method or ("POST" if body is not None else "GET"),
            headers={"Content-Type": "application/json", "X-Token": self.jeton},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                r.read(200000)
                return r.status
        except urllib.error.HTTPError as e:
            e.read()
            return e.code
        except (http.client.HTTPException, OSError) as e:
            self.cut = repr(e)  # said when the test fails: a reset, an abort and a time-out have different causes
            return 0  # connection cut without an answer

    def test_no_route_gives_an_internal_error(self):
        listing = routes()
        self.assertGreater(len(listing), 120, "les routes du serveur sont bien trouvées")
        faults = []
        for method, path in listing:
            for body in [None] if method == "GET" else list(variants()):
                code = self.call(path, body, method)
                if code == 0 or (code >= 500 and code != 503):
                    faults.append((method, path, code or self.cut, (body or b"")[:60]))
        summary = sorted({(m, c, str(code)) for m, c, code, _ in faults})
        self.assertEqual(
            summary, [], "%d requête(s) absurde(s) ont donné une erreur interne ou coupé la connexion" % len(faults)
        )
        self.assertEqual(self.call("/api/v1/status"), 200, "le serveur répond toujours après toutes ces requêtes")

    def test_paths_and_oversized_requests(self):
        for path in (
            "/",
            "/api",
            "/api/",
            "/api/inconnue",
            "/api/v1/",
            "/api/v1/inconnue",
            "/..%2f..%2fetc/passwd",
            "/api/v1/status?a=" + "b" * 20000,
            "/%00",
            "/api/v1/conversations/" + "x" * 5000,
            "/api/v1/conversations/..%2f..%2fx/memory",
            "/api/v1/background-jobs/..%2f..%2fx/report",
            "/api/v1/addons/..%2f..%2fx/panel",
            "/api/v1/addons/%00/flow",
            "/api/conversation?id=" + "x" * 5000,
            "/image/..%2f..%2fx",
            "/fichier/x/..%2f..%2fx",
        ):
            code = self.call(path)
            self.assertLess(code, 500, path[:60])
        self.assertEqual(self.call("/api/v1/status"), 200)


if __name__ == "__main__":
    unittest.main()
