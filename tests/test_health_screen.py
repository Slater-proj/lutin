"""What the Health screen draws: the numbers behind its gauges, the latest answers behind its speed curve, and the kind of each check of
the self-test.

Hermetic: the machine's measures are fixed and what reads the computer is replaced."""

import contextlib
import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import health, observatory  # noqa: E402

A = V.A
GB = 1024**3


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


def measures(**changes):
    base = {
        "ram": {"total": 32 * GB, "libre": 20 * GB, "engagement_libre": 40 * GB},
        "vram": {"nom": "Card", "total": 12 * GB, "utilise": 2 * GB, "libre": 10 * GB},
        "comfy": {},
        "disques": {"Projet": {"libre": 300 * GB, "total": 1000 * GB, "racine": "C:\\"}},
        "donnees_octets": 1 * GB,
    }
    base.update(changes)
    return base


class Gauges(unittest.TestCase):
    def numbers(self, **changes):
        items = health.assess_health(measures(**changes), A.settings())["items"]
        return {item["id"]: item.get("nombres") for item in items}

    def test_the_measured_lines_give_bytes_used_out_of_bytes(self):
        found = self.numbers()
        self.assertEqual(found["ram"], {"utilise": 12 * GB, "total": 32 * GB})
        self.assertEqual(found["vram"], {"utilise": 2 * GB, "total": 12 * GB})
        self.assertEqual(found["disque-projet"], {"utilise": 700 * GB, "total": 1000 * GB})
        ceiling = A.settings()["plafond_donnees_go"] * GB
        self.assertEqual(found["donnees"], {"utilise": 1 * GB, "total": ceiling})
        self.assertIsNone(found["engagement"], "free commit alone has no total: no gauge")

    def test_an_unreachable_disk_has_no_numbers(self):
        self.assertIsNone(self.numbers(disques={"Projet": None})["disque-projet"])

    def test_the_route_gives_them_in_english_and_null_when_missing(self):
        state = {
            "niveau": "ok",
            "items": [
                {
                    "id": "ram",
                    "nom": "RAM",
                    "niveau": "ok",
                    "valeur": "v",
                    "conseil": "",
                    "nombres": {"utilise": 1, "total": 4},
                },
                {"id": "x", "nom": "X", "niveau": "ok", "valeur": "v", "conseil": ""},
            ],
        }
        resources = {"ram": {"total": 4, "libre": 3}, "vram": None, "charges": [], "programmes": []}
        from lutin import loaded_resources

        with (
            mock.patch.object(A, "health_state", lambda: state),
            mock.patch.object(loaded_resources, "state", lambda: resources),
        ):
            items = call("GET", "/api/v1/health")[1]["items"]
        self.assertEqual([item["numbers"] for item in items], [{"used": 1, "total": 4}, None])


class Activity(unittest.TestCase):
    def test_the_latest_answers_come_oldest_first_with_their_speed(self):
        events = [
            {
                "type": "tour",
                "quand": "2026-01-01 10:0%d:00" % n,
                "modele": "m",
                "jetons": 10 * n,
                "tok_s": 20.0 + n,
                "duree_s": 1.5,
            }
            for n in (3, 2, 1)  # observatory.read gives the most recent first
        ] + [{"type": "outil", "outil": "lire", "ok": True, "duree_ms": 5}]
        with mock.patch.object(observatory, "read", lambda n=400: events):
            answer = call("GET", "/api/v1/health/activity")[1]
        self.assertEqual([r["tokens"] for r in answer["recent"]], [10, 20, 30])
        self.assertEqual(
            answer["recent"][0],
            {"at": "2026-01-01 10:01:00", "model": "m", "tokens": 10, "tokens_per_s": 21.0, "seconds": 1.5},
        )
        self.assertEqual(len(answer["recent"]), 3, "a tool call is not an answer")

    def test_no_more_than_forty_are_listed_and_they_are_the_latest(self):
        events = [
            {"type": "tour", "quand": "t%d" % n, "modele": "m", "jetons": n, "tok_s": 1.0} for n in range(100, 0, -1)
        ]
        with mock.patch.object(observatory, "read", lambda n=400: events):
            recent = call("GET", "/api/v1/health/activity")[1]["recent"]
        self.assertEqual((len(recent), recent[0]["tokens"], recent[-1]["tokens"]), (40, 61, 100))


class CheckKinds(unittest.TestCase):
    def run_check(self, state):
        patches = [
            mock.patch.object(A, "engine_state", return_value={"actif": True, "installes": ["m1"]}),
            mock.patch.object(A, "capabilities", return_value=None),
            mock.patch.object(A, "git_state", return_value=state),
            mock.patch.object(A, "tool_web_search", return_value="resultats"),
            mock.patch.object(A, "system_measures", return_value=measures()),
            mock.patch.object(A, "model_ps", return_value=None),
            mock.patch.object(A, "settings", return_value=dict(A.settings(), modele="m1")),
        ]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            report = call("POST", "/api/v1/health/self-test", {})[1]
        return {c["name"]: c for c in report["checks"]}, report

    def test_a_repository_is_a_plain_success(self):
        checks, _ = self.run_check({"dispo": True, "branche": "main", "total": 0})
        self.assertEqual((checks["Git"]["kind"], checks["Git"]["ok"]), ("ok", True))

    def test_a_refusal_of_git_stays_a_failure(self):
        checks, report = self.run_check({"dispo": False, "code": "refused", "raison": "propriétaire différent"})
        self.assertEqual((checks["Git"]["kind"], checks["Git"]["ok"]), ("failed", False))
        self.assertTrue(report["ok"], "git is not an important check")

    def test_a_failed_important_check_is_failed(self):
        # without a model installed under the name asked for, the check « active model installed » fails
        with mock.patch.object(A, "engine_state", return_value={"actif": True, "installes": []}):
            report = call("POST", "/api/v1/health/self-test", {})[1]
        checks = {c["name"]: c for c in report["checks"]}
        self.assertEqual(checks["Modèle actif installé"]["kind"], "failed")
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
