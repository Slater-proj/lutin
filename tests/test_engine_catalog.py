"""Signed engine catalogue: RFC 8032 vectors, signed envelope, refusal of any changed or badly signed catalogue, shipped copy enough offline, adding an engine with a single line."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-catmoteurs-"))
for cle, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(cle, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (imported first: otherwise import cycle)
from lutin import engine_catalog as cm  # noqa: E402
from lutin import ed25519  # noqa: E402

# Test vectors of RFC 8032 (section 7.1): seed, public key, message, signature.
VECTEURS = [
    (
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        "",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
    ),
    (
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        "72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    ),
]

# A seed and a public key of the test's own: never the real keys.
GRAINE_TEST = bytes(range(32))
CLE_TEST = "test"


def minimal(**plus):
    base = {
        "version": 1,
        "date": "2026-01-01",
        "moteurs": [
            {
                "id": "demo",
                "nom": "Demo",
                "genre": "openai",
                "adresse_defaut": "http://127.0.0.1:9000/v1",
                "description": {"fr": "Un serveur de démonstration."},
            }
        ],
    }
    base.update(plus)
    return base


class Ed25519(unittest.TestCase):
    def test_rfc_8032_vectors(self):
        for graine, publique, message, signature in VECTEURS:
            graine, publique, message, signature = (bytes.fromhex(x) for x in (graine, publique, message, signature))
            self.assertEqual(ed25519.public_key(graine), publique)
            self.assertEqual(ed25519.sign(graine, message), signature)
            self.assertTrue(ed25519.check(publique, message, signature))

    def test_refusal_of_anything_changed_or_malformed(self):
        _graine, publique, message, signature = (bytes.fromhex(x) for x in VECTEURS[1])
        self.assertFalse(ed25519.check(publique, message + b"x", signature))
        self.assertFalse(ed25519.check(publique, message, signature[:-1] + bytes([signature[-1] ^ 1])))
        self.assertFalse(ed25519.check(bytes.fromhex(VECTEURS[0][1]), message, signature))  # wrong key
        for bad in (b"", b"\x00" * 64, signature[:63], signature + b"\x00", None, "texte"):
            self.assertFalse(ed25519.check(publique, message, bad))
        self.assertFalse(ed25519.check(b"\xff" * 32, message, signature))
        self.assertFalse(ed25519.check(publique[:31], message, signature))

    def test_non_canonical_signature_refused(self):
        """s >= L: a « malleable » signature is refused."""
        _graine, publique, message, signature = (bytes.fromhex(x) for x in VECTEURS[0])
        s = int.from_bytes(signature[32:], "little") + ed25519.L
        if s < 2**256:
            self.assertFalse(ed25519.check(publique, message, signature[:32] + s.to_bytes(32, "little")))


class Enveloppe(unittest.TestCase):
    def setUp(self):
        self.ancien = dict(cm.PUBLIC_KEYS)
        cm.PUBLIC_KEYS[CLE_TEST] = ed25519.public_key(GRAINE_TEST).hex()

    def tearDown(self):
        cm.PUBLIC_KEYS.clear()
        cm.PUBLIC_KEYS.update(self.ancien)

    def test_well_signed_catalogue_accepted(self):
        e = cm.sign(minimal(), GRAINE_TEST, CLE_TEST)
        self.assertEqual(cm.check(json.loads(json.dumps(e)))["moteurs"][0]["id"], "demo")

    def test_a_changed_comma_is_refused(self):
        e = cm.sign(minimal(), GRAINE_TEST, CLE_TEST)
        e["catalogue"]["moteurs"][0]["adresse_defaut"] = "http://127.0.0.1:9001/v1"
        with self.assertRaisesRegex(cm.CatalogueError, "signature invalide"):
            cm.check(e)

    def test_unknown_key_missing_or_unreadable_signature(self):
        e = cm.sign(minimal(), GRAINE_TEST, CLE_TEST)
        for abime in (
            dict(e, cle="inconnue"),
            dict(e, signature="!!pas du base64!!"),
            dict(e, signature=""),
            {k: v for k, v in e.items() if k != "signature"},
            {"catalogue": minimal()},
            [],
            None,
        ):
            with self.assertRaises(cm.CatalogueError):
                cm.check(abime)

    def test_signed_by_another_key_refused(self):
        e = cm.sign(minimal(), bytes([7]) * 32, CLE_TEST)  # the named key is not the one that signed
        with self.assertRaisesRegex(cm.CatalogueError, "signature invalide"):
            cm.check(e)

    def test_schema_is_strict_even_when_well_signed(self):
        bad = [minimal(moteurs=[]), minimal(extra=1), minimal(version="1"), minimal(version=True)]
        for champ, value in (
            ("genre", "ollama"),
            ("id", "Majuscule"),
            ("id", "ollama"),
            ("adresse_defaut", "ftp://x"),
            ("adresse_defaut", "http://a b"),
            ("site", "http://pas-https.example"),
            ("description", ""),
            ("description", {"en": "sans français"}),
            ("description", {"fr": "x" * 500}),
            ("nom", ""),
            ("inconnu", 1),
            ("cle_requise", "oui"),
            ("plateformes", ["plan9"]),
            ("points_forts", "texte"),
        ):
            c = minimal()
            c["moteurs"][0][champ] = value
            bad.append(c)
        c = minimal()
        c["moteurs"].append(copy.deepcopy(c["moteurs"][0]))  # identifiant en double
        bad.append(c)
        for catalogue in bad:
            with self.assertRaises(cm.CatalogueError, msg=str(catalogue)[:120]):
                cm.check(cm.sign(catalogue, GRAINE_TEST, CLE_TEST))


class Livre(unittest.TestCase):
    def test_shipped_catalogue_is_valid_and_signed_by_embedded_key(self):
        c = cm.read_file(cm.SHIPPED_FILE)
        self.assertGreaterEqual(len(c["moteurs"]), 5)
        self.assertEqual(len(cm.PUBLIC_KEYS), 2)  # two keys, so the key can change without breaking installations
        for m in c["moteurs"]:
            self.assertIn("fr", m["description"])
            self.assertIn("en", m["description"], m["id"] + " : description anglaise manquante")

    def test_shipped_copy_is_the_source_copy(self):
        """A source changed without re-signing would make the shipped file lie: rerun tools/sign_engine_catalog.py."""
        source = json.loads(
            (Path(__file__).resolve().parent.parent / "tools" / "moteurs.source.json").read_text(encoding="utf-8")
        )
        self.assertEqual(cm.read_file(cm.SHIPPED_FILE), source)

    def test_seen_in_current_language(self):
        os.environ["LUTIN_LANGUE"] = "en"
        try:
            v = {x["id"]: x for x in cm.presets()}
            self.assertIn("desktop app", v["lmstudio"]["description"].lower())
            os.environ["LUTIN_LANGUE"] = "fr"
            self.assertIn("bureau", {x["id"]: x for x in cm.presets()}["lmstudio"]["description"])
        finally:
            os.environ.pop("LUTIN_LANGUE", None)


class Lecture(unittest.TestCase):
    def setUp(self):
        self.ancien = dict(cm.PUBLIC_KEYS)
        cm.PUBLIC_KEYS[CLE_TEST] = ed25519.public_key(GRAINE_TEST).hex()
        self.dossier = Path(tempfile.mkdtemp(dir=_TEMP))

    def tearDown(self):
        cm.PUBLIC_KEYS.clear()
        cm.PUBLIC_KEYS.update(self.ancien)

    def _ecrire(self, nom, enveloppe):
        f = self.dossier / nom
        f.write_text(json.dumps(enveloppe), encoding="utf-8")
        return f

    def test_offline_shipped_catalogue_is_enough(self):
        self.assertEqual(cm.load(self.dossier / "absent.json")["version"], cm.read_file(cm.SHIPPED_FILE)["version"])
        self.assertEqual(cm.load(None)["version"], cm.read_file(cm.SHIPPED_FILE)["version"])

    def test_newer_well_signed_online_cache_is_taken(self):
        plus_recent = cm.sign(minimal(version=99, moteurs=minimal()["moteurs"]), GRAINE_TEST, CLE_TEST)
        self.assertEqual(cm.load(self._ecrire("c.json", plus_recent))["version"], 99)

    def test_tampered_or_old_cache_is_ignored(self):
        livre = cm.read_file(cm.SHIPPED_FILE)["version"]
        e = cm.sign(minimal(version=99), GRAINE_TEST, CLE_TEST)
        e["catalogue"]["version"] = 100  # changed after signing
        self.assertEqual(cm.load(self._ecrire("f.json", e))["version"], livre)
        self.assertEqual(
            cm.load(self._ecrire("v.json", cm.sign(minimal(version=0), GRAINE_TEST, CLE_TEST)))["version"], livre
        )  # plus ancien
        (self.dossier / "x.json").write_text("{pas du json", encoding="utf-8")
        self.assertEqual(cm.load(self.dossier / "x.json")["version"], livre)

    def test_download_keeps_only_valid(self):
        good = json.dumps(cm.sign(minimal(version=50), GRAINE_TEST, CLE_TEST)).encode()
        falsifie = json.loads(good)
        falsifie["catalogue"]["moteurs"][0]["nom"] = "Pirate"
        cache = self.dossier / "dl.json"
        self.assertEqual(
            cm.download("https://x/m.json", cache, lambda u, h: (200, {}, json.dumps(falsifie).encode())), "echec"
        )
        self.assertFalse(cache.exists())
        self.assertEqual(cm.download("https://x/m.json", cache, lambda u, h: (200, {}, b"<html>")), "echec")
        self.assertEqual(cm.download("https://x/m.json", cache, lambda u, h: (404, {}, b"")), "echec")
        self.assertEqual(
            cm.download("https://x/m.json", cache, lambda u, h: (200, {}, b"x" * (cm.MAX_SIZE + 1))), "echec"
        )

        def coupe(u, h):
            raise OSError("pas de réseau")

        self.assertEqual(cm.download("https://x/m.json", cache, coupe), "echec")
        self.assertEqual(cm.download("", cache, coupe), "absent")
        self.assertEqual(cm.download("https://x/m.json", cache, lambda u, h: (200, {}, good)), "maj")
        self.assertEqual(cm.load(cache)["version"], 50)

    def test_an_engine_added_by_one_line_without_touching_code(self):
        """Roadmap criterion: the engine appears in the presets, with its address, only because it is in the catalogue."""
        c = copy.deepcopy(minimal(version=77))
        c["moteurs"].append(
            {
                "id": "nouveau-moteur",
                "nom": "Nouveau moteur",
                "genre": "openai",
                "adresse_defaut": "http://127.0.0.1:5555/v1",
                "description": {"fr": "Un autre serveur."},
            }
        )
        cache = self._ecrire("n.json", cm.sign(c, GRAINE_TEST, CLE_TEST))
        seen = {x["id"]: x for x in (cm.view(m) for m in cm.load(cache)["moteurs"])}
        self.assertEqual(seen["nouveau-moteur"]["adresse"], "http://127.0.0.1:5555/v1")
        self.assertEqual(seen["nouveau-moteur"]["description"], "Un autre serveur.")


class Page(unittest.TestCase):
    def test_catalogue_gives_presets(self):
        """The OpenAI-compatible servers of the signed catalogue, each with its usual address (what a preset is made of)."""
        listing = [cm.view(m) for m in cm.running()["moteurs"] if m.get("type", "externe") == "externe"]
        self.assertIn("lmstudio", [p["id"] for p in listing])
        self.assertTrue(
            all(p["adresse"].startswith("http") or p["experimental"] for p in listing),
            "seuls les expérimentaux peuvent ne pas avoir d'adresse habituelle vérifiée",
        )


if __name__ == "__main__":
    unittest.main()
