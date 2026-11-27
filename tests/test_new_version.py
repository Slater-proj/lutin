"""La nouvelle version de Lutin est annoncée sans rien installer : vérification espacée, silencieuse hors ligne, ignorable, vue par la page. (faux GitHub, serveur réel sur 127.0.0.1)"""

import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-version-"))
for cle, valeur in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(cle, valeur)
os.environ["LUTIN_CONFIG"] = str(_TEMP / "config" / "config.json")
os.environ["LUTIN_VERSION_CACHE"] = str(_TEMP / "cache" / "lutin-version.json")
for d in ("projet", "donnees", "memoire", "config", "cache"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import offline, updates  # noqa: E402
from lutin import core as A  # noqa: E402

DOSSIERS = {"cache": str(_TEMP / "cache")}
SERVEUR = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
threading.Thread(target=SERVEUR.serve_forever, daemon=True).start()
PORT = SERVEUR.server_address[1]


def fake_github(version, appels=None):
    def http(url, entetes=None, delai=10):
        if appels is not None:
            appels.append(url)
        corps = json.dumps(
            {
                "tag_name": "v" + version,
                "assets": [
                    {
                        "name": f"lutin-{version}-py3-none-any.whl",
                        "browser_download_url": "https://exemple/x.whl",
                    }
                ],
            }
        ).encode()
        return 200, {}, corps

    return http


def requete(methode, chemin, corps=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    h = {"Host": "127.0.0.1:%d" % PORT, "X-Token": A.TOKEN}
    donnees = None
    if corps is not None:
        donnees = json.dumps(corps).encode("utf-8")
        h["Content-Type"] = "application/json"
    c.request(methode, chemin, body=donnees, headers=h)
    r = c.getresponse()
    texte = r.read().decode("utf-8", "replace")
    c.close()
    return r.status, json.loads(texte)


class Verification(unittest.TestCase):
    def setUp(self):
        updates.version_file(DOSSIERS).unlink(missing_ok=True)

    def test_une_version_plus_recente_est_annoncee_une_fois_par_jour(self):
        appels = []
        t = [1_700_000_000.0]
        d = updates.check_lutin(DOSSIERS, http=fake_github("0.5.0", appels), maintenant=lambda: t[0])
        self.assertEqual(d["version"], "0.5.0")
        t[0] += 3600
        updates.check_lutin(DOSSIERS, http=fake_github("0.6.0", appels), maintenant=lambda: t[0])
        self.assertEqual(len(appels), 1, "une seule requête par 24 h")
        self.assertEqual(updates.read_version_file(updates.version_file(DOSSIERS))["version"], "0.5.0")
        t[0] += 24 * 3600
        updates.check_lutin(DOSSIERS, http=fake_github("0.6.0", appels), maintenant=lambda: t[0])
        self.assertEqual(len(appels), 2)

    def test_nouvelle_version_seulement_si_plus_recente_et_non_ignoree(self):
        chemin = updates.version_file(DOSSIERS)
        updates.check_lutin(DOSSIERS, http=fake_github("1.2.3"))
        n = updates.new_version(chemin, "1.2.0")
        self.assertEqual(
            (n["version"], n["actuelle"], n["page"], n["commande"]),
            ("1.2.3", "1.2.0", "https://github.com/Slater-proj/lutin/releases/tag/v1.2.3", "lutin update"),
        )
        self.assertIsNone(updates.new_version(chemin, "1.2.3"), "déjà à jour")
        self.assertIsNone(updates.new_version(chemin, "2.0.0"), "jamais de retour en arrière")
        self.assertIsNone(
            updates.new_version(chemin, "1.2.3rc4+branche"), "une candidate de la même version n'est pas « en retard »"
        )
        updates.ignore_version(chemin, "1.2.3")
        self.assertIsNone(updates.new_version(chemin, "1.2.0"))
        updates.check_lutin(DOSSIERS, http=fake_github("1.3.0"), force=True)
        self.assertEqual(
            updates.new_version(chemin, "1.2.0")["version"], "1.3.0", "la version suivante est annoncée de nouveau"
        )

    def test_api_bloquee_la_page_publique_donne_la_version(self):
        """Réseau d'entreprise, API de GitHub bloquée : github.com/…/releases/latest redirige vers …/tag/vX.Y.Z, c'est suffisant."""

        def api_bloquee(url, entetes=None, delai=10):
            if "api.github.com" in url:
                raise OSError("API bloquée par le réseau")
            return (
                200,
                {"x-lutin-url-finale": "https://github.com/Slater-proj/lutin/releases/tag/v0.7.0"},
                b"<html></html>",
            )

        version, roue, erreur = updates.latest_release_detail(http=api_bloquee)
        self.assertEqual((version, erreur), ("0.7.0", ""))
        self.assertEqual(
            roue, "https://github.com/Slater-proj/lutin/releases/download/v0.7.0/lutin-0.7.0-py3-none-any.whl"
        )
        d = updates.check_lutin(DOSSIERS, http=api_bloquee, force=True)
        self.assertEqual(d["version"], "0.7.0")
        self.assertNotIn("erreur", d)

    def test_tout_bloque_la_cause_est_gardee_et_la_date_ne_bouge_pas(self):
        def panne(url, entetes=None, delai=10):
            raise OSError("SSL: CERTIFICATE_VERIFY_FAILED")

        version, roue, erreur = updates.latest_release_detail(http=panne)
        self.assertEqual((version, roue), (None, None))
        self.assertIn("api.github.com : SSL: CERTIFICATE_VERIFY_FAILED", erreur)
        self.assertIn("github.com : SSL: CERTIFICATE_VERIFY_FAILED", erreur)
        d = updates.check_lutin(DOSSIERS, http=panne, force=True)
        self.assertIn("CERTIFICATE_VERIFY_FAILED", d["erreur"])
        self.assertFalse(d.get("date"), "pas de date : on réessaie au prochain démarrage")

    def test_hors_ligne_strict_le_dit_clairement(self):
        with mock.patch.object(offline, "is_active", return_value=True):
            version, _, erreur = updates.latest_release_detail()
        self.assertIsNone(version)
        self.assertIn("hors ligne", erreur.lower())

    def test_dans_un_conteneur_la_commande_est_celle_de_docker(self):
        with mock.patch.dict(os.environ, {"LUTIN_DOCKER": "1"}):
            self.assertEqual(updates.update_command(), "docker compose pull && docker compose up -d")

    def test_hors_ligne_et_reseau_absent_ne_cassent_rien(self):
        def panne(url, entetes=None, delai=10):
            raise OSError("pas de réseau")

        def refuse(url, entetes=None, delai=10):
            raise offline.OfflineError("hors ligne")

        for faux in (panne, refuse):
            d = updates.check_lutin(DOSSIERS, http=faux, force=True)
            self.assertNotIn("version", d)
        self.assertIsNone(updates.new_version(updates.version_file(DOSSIERS), "0.1.0"))
        self.assertIsNone(updates.new_version(_TEMP / "absent.json", "0.1.0"))


class Serveur(unittest.TestCase):
    def setUp(self):
        updates.version_file(DOSSIERS).unlink(missing_ok=True)

    def test_l_etat_annonce_la_version_et_on_peut_l_ignorer(self):
        self.assertIsNone(requete("GET", "/api/v1/status")[1]["new_version"])
        updates.check_lutin(DOSSIERS, http=fake_github("99.0.0"))
        n = requete("GET", "/api/v1/status")[1]["new_version"]
        self.assertEqual(n["version"], "99.0.0")
        self.assertEqual(
            requete("POST", "/api/v1/lutin/ignored-version", {"version": "99.0.0"}), (200, {"new_version": None})
        )
        self.assertIsNone(requete("GET", "/api/v1/status")[1]["new_version"])

    def test_la_page_contient_le_bandeau(self):
        bandeaux = (
            Path(__file__).resolve().parent.parent / "frontend" / "src" / "components" / "LutinBanners.svelte"
        ).read_text(encoding="utf-8")
        self.assertIn("new_version", bandeaux)
        self.assertIn("/lutin/ignored-version", bandeaux)


if __name__ == "__main__":
    unittest.main()
