"""Trial feedback on 0.32: llama.cpp update under Windows ("Accès refusé"), Colibri managed from the "OpenAI-compatible" card, first-launch message, real video memory/RAM and forgotten programs."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from typing import ClassVar

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-correctifs-"))
for key, valeur in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, valeur)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402  (imported first: otherwise import cycle)
from lutin import engines, health  # noqa: E402
from lutin import llamacpp_engine as ml  # noqa: E402
from lutin import engine_replace, loaded_resources as rc  # noqa: E402


def dossier_avec(racine, files):
    racine.mkdir(parents=True, exist_ok=True)
    for nom, contenu in files.items():
        (racine / nom).write_text(contenu, encoding="utf-8")
    return racine


class RemplacerDossier(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-remplacer-"))
        self.neuf = dossier_avec(self.tmp / "bin.neuf", {"llama-server.exe": "v2"})
        self.cible = dossier_avec(self.tmp / "bin", {"llama-server.exe": "v1"})

    def test_normal_case(self):
        ml.replace_folder(self.neuf, self.cible, sleeper=lambda s: self.fail("aucune attente quand tout va bien"))
        self.assertEqual((self.cible / "llama-server.exe").read_text(encoding="utf-8"), "v2")
        self.assertFalse(self.neuf.exists())

    def test_passenger_access_refused_retried(self):
        vrai = os.replace
        essais = []

        def capricieux(a, b):
            essais.append(a)
            if len(essais) < 3:
                raise PermissionError(5, "Accès refusé")  # the antivirus scans brand-new files
            return vrai(a, b)

        attentes = []
        with mock.patch.object(ml.os, "replace", capricieux):
            ml.replace_folder(self.neuf, self.cible, sleeper=attentes.append)
        self.assertEqual((self.cible / "llama-server.exe").read_text(encoding="utf-8"), "v2")
        self.assertEqual(len(essais), 3)
        self.assertEqual(attentes, [1, 2], "pauses croissantes entre les essais")

    def test_rename_impossible_copy_as_last_resort(self):
        with mock.patch.object(ml.os, "replace", side_effect=PermissionError(5, "Accès refusé")):
            ml.replace_folder(self.neuf, self.cible, sleeper=lambda s: None)
        self.assertEqual((self.cible / "llama-server.exe").read_text(encoding="utf-8"), "v2")
        self.assertFalse(self.neuf.exists())

    def test_locked_file_stops_processes_then_says_why(self):
        calls = []
        with (
            mock.patch.object(engine_replace, "remove_tree", lambda d: None),
            mock.patch.object(ml.shutil, "copytree", side_effect=PermissionError(5, "Accès refusé")),
            self.assertRaises(engine_replace.ReplacementError) as e,
        ):
            ml.replace_folder(self.neuf, self.cible, sleeper=lambda s: None, liberer=lambda: calls.append(1))
        self.assertIn("Ferme tout ce qui utilise llama.cpp", str(e.exception))
        self.assertGreaterEqual(len(calls), 1, "les programmes restés dans le dossier sont arrêtés")

    def test_no_powershell_outside_windows(self):
        with (
            mock.patch.object(engine_replace.os, "name", "posix"),
            mock.patch.object(engine_replace.subprocess, "run", side_effect=AssertionError("ne doit rien lancer")),
        ):
            self.assertEqual(ml.free_process(self.tmp), 0)


class ModeleDuSetup(unittest.TestCase):
    """The model that `coli setup` prepared is found without its folder being given (read-only access to its setup.json)."""

    def test_model_folder_read_from_colibri_setup(self):
        from lutin import colibri

        base = Path(tempfile.mkdtemp(prefix="lutin-setup-"))
        modele = base / "colibri-models" / "qwen36-35b"
        modele.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"COLI_SETUP_HOME": str(base / "home")}):
            self.assertEqual(colibri.model_of_setup(), "", "pas encore de setup")
            (base / "home").mkdir()
            (base / "home" / "setup.json").write_text(json.dumps({"model_dir": str(modele)}), encoding="utf-8")
            self.assertEqual(colibri.model_of_setup(), str(modele))
            (base / "home" / "setup.json").write_text(json.dumps({"model_dir": str(base / "absent")}), encoding="utf-8")
            self.assertEqual(colibri.model_of_setup(), "", "un dossier qui n'existe plus n'est pas proposé")
            (base / "home" / "setup.json").write_text("pas du json", encoding="utf-8")
            self.assertEqual(colibri.model_of_setup(), "")


class Colibri(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-colibri-"))
        self.ancien = dict(engines.CONTEXT)
        engines.CONTEXT["donnees"] = lambda: self.tmp
        engines.CONTEXT["hors_ligne"] = lambda: False
        self.mo = engines.ENGINES[
            "colibri"
        ]  # an engine of its own since ADR 0020 (before: the « openai » engine with « serveur » set to it)
        self.adresse_seule = engines.ENGINES["openai"]

    def tearDown(self):
        engines.CONTEXT.clear()
        engines.CONTEXT.update(self.ancien)

    def regler(self, **d):
        ml.configure_server("colibri", d)

    def test_without_choice_nothing_installable_and_says_how(self):
        a = self.adresse_seule.actions()
        self.assertFalse(any(x["possible"] for x in a.values()))
        self.assertIn("Colibri", a["installer"]["raison"])

    def test_colibri_chosen_offers_install_then_rest(self):
        a = self.mo.actions()
        self.assertTrue(a["installer"]["possible"])
        self.assertFalse(
            a["desinstaller"]["possible"]
            or a["demarrer"]["possible"]
            or a["arreter"]["possible"]
            or a["mettre_a_jour"]["possible"]
        )
        self.assertEqual(self.mo.status()["detail"], "Colibri n'est pas installé.")
        self.assertEqual(self.mo.address(), "http://127.0.0.1:8000/v1", "adresse locale imposée, jamais une autre")

    def test_install_update_uninstall(self):
        from lutin import colibri

        vues = []

        def faux_installer(version=None, folders=None, dire=print, **kw):
            base = colibri.folder_colibri(folders) / "v2.1.0"
            dossier_avec(base, {"coli": "#!/usr/bin/env python3"})
            (colibri.folder_colibri(folders) / "actuelle.txt").write_text("2.1.0", encoding="utf-8")
            dire("✔ Somme SHA-256 vérifiée.")
            return "2.1.0", base

        with mock.patch.object(colibri, "install", faux_installer):
            self.mo.perform("installer", lambda *a: vues.append(a[0]))
        self.assertTrue(any("Installé" in v for v in vues))
        s = self.mo.status()
        self.assertTrue(s["installe"] and s["installe_par_lutin"])
        self.assertEqual(s["version"], "2.1.0")
        a = self.mo.actions()
        self.assertTrue(
            a["desinstaller"]["possible"] and a["mettre_a_jour"]["possible"] and a["reinstaller"]["possible"]
        )
        self.assertFalse(a["installer"]["possible"])
        self.assertFalse(a["demarrer"]["possible"], "sans dossier de modèle, on ne démarre pas")
        self.assertIn("Prépare d'abord un modèle", a["demarrer"]["raison"])
        modele = _TEMP / "modele-colibri"
        modele.mkdir(exist_ok=True)
        self.regler(modele_colibri=str(modele), port_colibri=8123)
        self.assertTrue(self.mo.actions()["demarrer"]["possible"])
        lances = []
        with mock.patch.object(colibri, "start", lambda m, port, **kw: lances.append((m, port))):
            self.mo.perform("demarrer", lambda *a: None)
        self.assertEqual(lances, [(str(modele), 8123)])
        self.mo.perform("desinstaller", lambda *a: None)
        self.assertIsNone(self.mo._colibri())
        self.assertTrue(self.mo.actions()["installer"]["possible"])

    def test_settings_refused(self):
        for d in (
            {"modele_colibri": "dossier/relatif"},
            {"modele_colibri": str(_TEMP / "absent")},
            {"port_colibri": 80},
            {"port_colibri": "abc"},
            {"serveur": "../x"},
        ):
            with self.assertRaises(ml.EngineError, msg=str(d)):
                self.regler(**d)
        with self.assertRaises(ml.EngineError):
            ml.configure_server("openai", {"serveur": "../x"})  # the old select, still read from an old client

    def test_offline_no_download(self):
        engines.CONTEXT["hors_ligne"] = lambda: True
        a = self.mo.actions()
        self.assertFalse(a["installer"]["possible"])
        self.assertIn("hors ligne", a["installer"]["raison"])

    def test_page_receives_chosen_server_and_colibri_settings(self):
        self.assertEqual(ml.settings_view("openai")["serveur"], "")
        v = ml.settings_view("colibri")
        self.assertEqual(v["serveur"], "colibri")
        self.assertEqual(v["colibri"]["port"], 8000)
        self.assertNotIn("colibri", ml.settings_view("openai"))


class ColibriRemplacement(unittest.TestCase):
    """Colibri goes through the same robust replacement as llama.cpp: a passenger "Accès refusé" under Windows, we retry."""

    def test_colibri_install_survives_passenger_access_refused(self):
        from lutin import colibri

        tmp = Path(tempfile.mkdtemp(prefix="lutin-colibri-rempl-"))
        partiel, cible = (
            dossier_avec(tmp / "v2.1.0.partiel", {"coli": "x"}),
            dossier_avec(tmp / "v2.1.0", {"coli": "ancien"}),
        )
        vrai, essais = os.replace, []

        def capricieux(a, b):
            essais.append(1)
            if len(essais) < 3:
                raise PermissionError(5, "Accès refusé")
            return vrai(a, b)

        with (
            mock.patch.object(engine_replace.os, "replace", capricieux),
            mock.patch.object(engine_replace.time, "sleep", lambda s: None),
        ):
            engine_replace.replace_folder(partiel, cible)
        self.assertEqual((cible / "coli").read_text(encoding="utf-8"), "x")
        self.assertTrue(hasattr(colibri, "replace_folder"), "colibri utilise le remplacement commun")


class SeuilVideoPourTousLesMoteurs(unittest.TestCase):
    def test_ollama_and_llamacpp_spread_by_themselves_not_external_server(self):
        for moteur, attendu in (("ollama", True), ("llamacpp", True), ("openai", False), (None, True)):
            self.assertEqual(health._engine_splits_itself({"moteur": moteur}), attendu, str(moteur))


class ProcessusMoteurs(unittest.TestCase):
    def test_router_tree(self):
        proc = [
            {"pid": 10, "ppid": 1, "nom": "llama-server", "exe": "", "ram": 1, "vram": 0},
            {"pid": 11, "ppid": 10, "nom": "llama-server", "exe": "", "ram": 1, "vram": 7 * 1024**3},
            {"pid": 12, "ppid": 11, "nom": "llama-server", "exe": "", "ram": 1, "vram": 1},
            {"pid": 99, "ppid": 1, "nom": "llama-server", "exe": "", "ram": 1, "vram": 5},
        ]
        self.assertEqual(rc.descendants(proc, 10), {10, 11, 12})

    def test_windows_snapshot_read_from_powershell_json(self):
        text = json.dumps(
            [
                {
                    "pid": 5,
                    "ppid": 1,
                    "nom": "llama-server.exe",
                    "exe": "E:\\IA\\llama.cpp\\bin\\llama-server.exe",
                    "ram": 100,
                    "vram": 3000,
                },
                {"pid": 6, "ppid": 5, "nom": "ollama.exe", "exe": None, "ram": 1, "vram": None},
                {"casse": 1},
            ]
        )
        r = rc.parse_snapshot(text)
        self.assertEqual([x["pid"] for x in r], [5, 6])
        self.assertEqual(r[0]["nom"], "llama-server")
        self.assertIsNone(r[1]["vram"], "inconnu n'est pas zéro")
        self.assertEqual(
            rc.parse_snapshot(json.dumps({"pid": 7, "nom": "x.exe"}))[0]["pid"],
            7,
            "PowerShell rend un objet seul sans liste",
        )
        self.assertEqual(rc.parse_snapshot("pas du json"), [])

    def test_router_vram_is_its_children_and_file_cache_is_not_ram(self):
        class Proc:
            pid = 10

            def poll(self):
                return None

        go = 1024**3
        instantane = [
            {"pid": 10, "ppid": 1, "nom": "llama-server", "exe": "", "ram": 1 * go, "vram": 0},
            {"pid": 11, "ppid": 10, "nom": "llama-server", "exe": "", "ram": 18 * go, "vram": 20 * go},
        ]
        journal = (
            "load_tensors: offloading 64 repeating layers to GPU\nload_tensors: offloaded 65/65 layers to GPU\nload_tensors:        CUDA0 model buffer size = 19000.00 MiB\n"
            "load_tensors:   CPU_Mapped model buffer size =   400.00 MiB\nllama_kv_cache:      CUDA0 KV buffer size =  1000.00 MiB\n"
        )
        ancien = dict(ml.SERVER)
        ml.SERVER.update(proc=Proc(), modele=ml.ROUTER, noms=("a",))
        try:
            with (
                mock.patch.object(rc, "snapshot_process", lambda **kw: instantane),
                mock.patch.object(rc, "placement_llamacpp", lambda mo: (rc.parse_log_llamacpp(journal), "cuda")),
            ):
                c = rc.loaded_llamacpp()[0]
        finally:
            ml.SERVER.update(ancien)
        self.assertEqual(c["vram"], 20 * go, "le routeur lui-même n'a rien : la carte est tenue par son fils")
        self.assertLess(
            c["ram"], 1 * go, "le modèle est sur la carte : seulement ce qui est réellement sur le processeur"
        )
        self.assertIn("cache libérable", c["detail"])
        self.assertEqual(c["pids"], [10, 11])

    def test_journal_last_load_and_host_memory(self):
        j = (
            "load_tensors: offloading 10 repeating layers to GPU\nload_tensors: offloaded 11/11 layers to GPU\nCUDA0 model buffer size = 100.00 MiB\nCPU_Mapped model buffer size = 50.00 MiB\n"
            "load_tensors: offloading 30 repeating layers to GPU\nload_tensors: offloaded 31/31 layers to GPU\nCUDA0 model buffer size = 4000.00 MiB\nCUDA_Host model buffer size = 300.00 MiB\nCUDA0 KV buffer size = 500.00 MiB\nCPU compute buffer size = 20.00 MiB\n"
        )
        p = rc.parse_log_llamacpp(j)
        self.assertEqual(p["couches"], 31)
        self.assertEqual(p["gpu"], 4000 * 1024**2, "seul le dernier chargement compte")
        self.assertEqual(p["cpu"], 300 * 1024**2, "la mémoire hôte est de la RAM")
        self.assertEqual(p["gpu_total"], 4500 * 1024**2)
        self.assertEqual(p["cpu_total"], 320 * 1024**2)

    def test_forgotten_server_listed_and_stoppable_only_if_from_lutin_folder(self):
        dossier = Path(tempfile.mkdtemp(prefix="lutin-llama-")).resolve()
        exe = dossier / "bin" / "llama-server.exe"
        exe.parent.mkdir()
        exe.write_text("x")
        instantane = [
            {"pid": 50, "ppid": 1, "nom": "llama-server", "exe": str(exe), "ram": 10, "vram": 7 * 1024**3},
            {"pid": 51, "ppid": 50, "nom": "llama-server", "exe": str(exe), "ram": 5, "vram": 1024},
            {"pid": 60, "ppid": 1, "nom": "LM Studio", "exe": "C:/Autre/LM Studio.exe", "ram": 3, "vram": None},
            {"pid": 70, "ppid": 1, "nom": "ollama", "exe": "", "ram": 3, "vram": 9},
        ]
        with (
            mock.patch.object(rc, "snapshot_process", lambda **kw: instantane),
            mock.patch.object(rc, "folders_lutin", lambda: [dossier]),
        ):
            c = rc.loaded_orphans(set())
            ids = {x["id"]: x for x in c}
            self.assertEqual(
                set(ids),
                {"processus:50", "processus:60"},
                "les fils sont regroupés avec leur père ; Ollama est vu par son interface",
            )
            self.assertEqual(ids["processus:50"]["vram"], 7 * 1024**3 + 1024)
            self.assertTrue(ids["processus:50"]["dechargeable"])
            self.assertFalse(ids["processus:60"]["dechargeable"])
            self.assertIsNone(ids["processus:60"]["vram"], "inconnu n'est pas zéro")
            self.assertEqual(
                rc.loaded_orphans({50, 51}) and [x["id"] for x in rc.loaded_orphans({50, 51})],
                ["processus:60"],
                "ce que Lutin pilote n'est pas compté deux fois",
            )
            arretes = []
            with mock.patch.object(rc, "stop_process", lambda pid, tous, **kw: arretes.append((pid, sorted(tous)))):
                self.assertIn("arrêté", rc.unload("processus:50")["message"])
                self.assertEqual(arretes, [(50, [50, 51])])
                with self.assertRaises(ValueError):
                    rc.unload("processus:60")  # not Lutin's
                with self.assertRaises(ValueError):
                    rc.unload("processus:12345")  # inconnu
                with self.assertRaises(ValueError):
                    rc.unload("processus:abc")
        self.assertEqual(len(arretes), 1)


class SanteVideo(unittest.TestCase):
    MESURES: ClassVar = {
        "ram": {"total": 64 * 1024**3, "libre": 40 * 1024**3, "engagement_libre": 60 * 1024**3},
        "vram": {"nom": "RTX 4090", "total": 24 * 1024**3, "utilise": 7 * 1024**3, "libre": 17 * 1024**3},
        "comfy": {},
        "disques": {},
        "donnees_octets": 0,
    }

    def item(self, partiel):
        r = _m.settings()
        return next(
            i
            for i in health.assess_health(self.MESURES, r, int(19.5 * 1024**3), None, partiel)["items"]
            if i["id"] == "vram"
        )

    def test_ollama_model_too_big_for_free_room_stays_blocking_but_explained(self):
        i = self.item(False)
        self.assertEqual(i["niveau"], "critique")
        self.assertIn("7,0 Go déjà pris", i["valeur"])
        self.assertIn("il manque environ 2,5 Go", i["conseil"])

    def test_llamacpp_spreads_by_itself_not_a_blocker(self):
        i = self.item(True)
        self.assertEqual(i["niveau"], "attention")
        self.assertIn("partie sur le processeur", i["conseil"])

    def blockers(self, need_gb, **changes):
        measures = {**self.MESURES, **changes}
        said = []
        with (
            mock.patch.object(_m, "system_measures", lambda: measures),
            mock.patch.object(_m, "model_ps", lambda name: None),
            mock.patch.object(_m, "kept_models", lambda sauf=None: []),
            mock.patch.object(health, "model_size", lambda *a: int(need_gb * 1024**3)),
        ):
            settings = {**_m.settings(), "moteur": "ollama", "seuil_ram_go": 3}
            found = health._blockers(settings, said.append, "spill-%s-%s" % (need_gb, sorted(changes)))
        return [i["id"] for i in found], " ".join(e["texte"] for e in said)

    def test_an_ollama_model_bigger_than_the_card_starts_when_the_memory_takes_the_rest(self):
        found, said = self.blockers(30)
        self.assertEqual(found, [], "13 GB go to the memory, 40 are free")
        self.assertIn("partie sur le processeur", said, "the person is told it will be slower")
        self.assertEqual(self.blockers(56)[0], ["vram"], "39 GB more would empty the memory")
        busy = {"actif": True, "en_cours": 1, "attente": 0}
        self.assertEqual(self.blockers(30, comfy=busy)[0], ["vram"], "ComfyUI gives the card back: wait for it")

    def test_llamacpp_loads_without_known_size_no_zero_percent(self):
        r = _m.settings()
        i = next(
            i
            for i in health.assess_health(self.MESURES, r, 0, {"taille": 0, "vram": 0}, True)["items"]
            if i["id"] == "vram"
        )
        self.assertEqual(i["niveau"], "ok")
        self.assertNotIn("0 %", i["valeur"])


class DossierDesMoteurs(unittest.TestCase):
    """One single folder for all engines, chosen in the page; folder names in English (engines), the old "moteurs" is taken over."""

    def setUp(self):
        from lutin import docker_engines as md

        self.md = md
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-dossier-moteurs-"))
        self.ancien = dict(engines.CONTEXT)
        engines.CONTEXT.update(donnees=lambda: self.tmp, en_docker=lambda: False, hors_ligne=lambda: False)
        for k in ("LUTIN_ENGINES", "LUTIN_MOTEURS", "LUTIN_DOCKER"):
            patcher = mock.patch.dict(os.environ)
            patcher.start()
            self.addCleanup(patcher.stop)
            os.environ.pop(k, None)

    def tearDown(self):
        engines.CONTEXT.clear()
        engines.CONTEXT.update(self.ancien)

    def test_by_default_engines_in_english(self):
        self.assertEqual(self.md.base_engines(), self.tmp / "engines")

    def test_old_engines_folder_renamed_without_losing_anything(self):
        (self.tmp / "moteurs" / "llamacpp").mkdir(parents=True)
        (self.tmp / "moteurs" / "llamacpp" / "version.txt").write_text("b1", encoding="utf-8")
        self.assertEqual(self.md.base_engines(), self.tmp / "engines")
        self.assertEqual((self.tmp / "engines" / "llamacpp" / "version.txt").read_text(encoding="utf-8"), "b1")
        self.assertFalse((self.tmp / "moteurs").exists())

    def test_rename_impossible_old_still_used(self):
        (self.tmp / "moteurs").mkdir()
        with mock.patch.object(Path, "rename", side_effect=PermissionError(5, "Accès refusé")):
            self.assertEqual(self.md.base_engines(), self.tmp / "moteurs")

    def test_choice_in_page_and_back_to_default(self):
        choisi = self.tmp / "ailleurs"
        ml.set_engines_folder(str(choisi))
        self.assertEqual(self.md.base_engines(), choisi)
        self.assertEqual(engines.ENGINES["llamacpp"].folder(), choisi / "llamacpp")
        v = ml.engines_folder_view()
        self.assertEqual((v["source"], v["personnalise"], v["actuel"]), ("reglage", True, str(choisi)))
        ml.set_engines_folder("")
        self.assertEqual(self.md.base_engines(), self.tmp / "engines")

    def test_refuses_relative_path_while_an_engine_is_installed_there(self):
        with self.assertRaises(ml.EngineError):
            ml.set_engines_folder("relatif/dossier")
        installe = engines.ENGINES["llamacpp"]
        exe = installe.default_folder() / "bin" / ("llama-server.exe" if os.name == "nt" else "llama-server")
        exe.parent.mkdir(parents=True)
        exe.write_text("x")
        with self.assertRaises(ml.EngineError) as e:
            ml.set_engines_folder(str(self.tmp / "autre"))
        self.assertIn("llama.cpp", str(e.exception))
        self.assertIn("désinstalle", str(e.exception))

    def test_docker_priorities_and_cause_when_engines_unused(self):
        env = {"LUTIN_DOCKER": "1"}
        engines.CONTEXT["en_docker"] = lambda: True
        d = self.md.detail_folder_engines(env, monte=lambda p: True, ecriture=lambda p: False)
        self.assertEqual(
            (d["source"], d["probleme"], d["dossier"]), ("donnees", "non_modifiable", self.tmp / "engines")
        )
        d = self.md.detail_folder_engines(env, monte=lambda p: False)
        self.assertEqual((d["source"], d["probleme"]), ("donnees", "non_monte"))
        d = self.md.detail_folder_engines(env, monte=lambda p: True, ecriture=lambda p: True)
        self.assertEqual((d["source"], d["dossier"]), ("montage", Path("/engines")))
        ml.set_engines_folder(str(self.tmp / "choisi"))
        d = self.md.detail_folder_engines(env, monte=lambda p: True, ecriture=lambda p: True)
        self.assertEqual(
            (d["source"], d["dossier"]), ("reglage", self.tmp / "choisi"), "le choix de la page passe avant /engines"
        )
        d = self.md.detail_folder_engines(dict(env, LUTIN_ENGINES="/vol"), monte=lambda p: True)
        self.assertEqual((d["source"], d["dossier"]), ("env", Path("/vol")), "la variable passe avant tout")
        d = self.md.detail_folder_engines(dict(env, LUTIN_MOTEURS="/ancien"), monte=lambda p: True)
        self.assertEqual(d["dossier"], Path("/ancien"), "l'ancienne variable française est encore lue")

    def test_docker_folder_chosen_in_page_unless_set_by_variable(self):
        engines.CONTEXT["en_docker"] = lambda: True
        with mock.patch.dict(os.environ, {"LUTIN_DOCKER": "1", "LUTIN_ENGINES": "/vol"}):
            self.assertFalse(ml.engines_folder_view()["modifiable"])
            with self.assertRaises(ml.EngineError):
                ml.set_engines_folder(str(self.tmp / "x"))


if __name__ == "__main__":
    unittest.main()
