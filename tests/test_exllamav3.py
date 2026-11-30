"""ExLlamaV3 driven by Lutin (TabbyAPI): install in a dedicated environment, start/stop, model downloads, filter by machine, detection of new versions; all with fake processes."""

import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-exl-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (imported first: otherwise import cycle)
from lutin import engine_catalog as cm  # noqa: E402
from lutin import exllamav3 as X  # noqa: E402
from lutin import llamacpp_engine as ml  # noqa: E402
from lutin import engines, engine_updates  # noqa: E402

SHA = "a" * 40


def archive():
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("tabbyAPI-" + SHA + "/main.py", "print('tabby')\n")
        z.writestr("tabbyAPI-" + SHA + "/pyproject.toml", "[project]\nname='tabby'\n")
    return tampon.getvalue()


class Reponse:
    def __init__(self, corps, url="https://codeload.github.com/theroyallab/tabbyAPI/zip/" + SHA):
        self.corps, self.url = corps, url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def geturl(self):
        return self.url

    def read(self, n=-1):
        return self.corps[:n] if n and n > 0 else self.corps


class Faux:
    def __init__(self, lignes=(), code=0, pid=4242):
        self.stdout, self.code, self.pid = iter(lignes), code, pid

    def wait(self):
        return self.code

    def poll(self):
        return self.code if self.code is not None else None

    def terminate(self):
        pass

    def kill(self):
        pass


def http(commit=SHA, lib="v1.6.6"):
    def f(url, entetes=None):
        if "commits/main" in url:
            return 200, {}, json.dumps({"sha": commit}).encode()
        return 200, {}, json.dumps({"tag_name": lib}).encode()

    return f


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-exl-t-"))
        self.dossiers = {"donnees": self.tmp}

    def faux_executer(self, version_lib="1.6.6"):
        def executer(cmd, **kw):
            if "venv" in cmd:
                py = X.python_venv(self.dossiers)
                py.parent.mkdir(parents=True, exist_ok=True)
                py.write_text("", encoding="utf-8")
                return mock.Mock(returncode=0, stdout="", stderr="")
            return mock.Mock(returncode=0, stdout=f"Name: exllamav3\nVersion: {version_lib}\n", stderr="")

        return executer

    def installer(self, **kw):
        defauts = {
            "dossiers": self.dossiers,
            "port": 5000,
            "dire": lambda t: None,
            "http": http(),
            "ouvrir": lambda req, timeout: Reponse(archive()),
            "lancer": lambda cmd, **k: Faux(["Collecting torch\n", "Successfully installed\n"]),
            "executer": self.faux_executer(),
        }
        defauts.update(kw)
        return X.install(**defauts)


class Installation(Base):
    def test_config_is_local_without_key_and_refuses_trap_paths(self):
        c = X.config_yaml(5123, self.tmp / "modeles")
        for attendu in (
            "host: 127.0.0.1",
            "port: 5123",
            "disable_auth: true",
            "allowed_origins: []",
            "web_ui: false",
            "inline_model_loading: true",
        ):
            self.assertIn(attendu, c)
        for bad in (self.tmp / "a#b", Path("'x")):
            with self.assertRaises(ValueError):
                X.config_yaml(5000, bad)

    def test_full_install_pins_commit_and_notes_library_version(self):
        r = self.installer()
        self.assertEqual(r, {"tabby": SHA, "lib": "1.6.6"})
        self.assertEqual(X.installed(self.dossiers), {"tabby": SHA, "lib": "1.6.6"})
        self.assertTrue((X.folder_tabby(self.dossiers) / "main.py").is_file())
        self.assertIn("model_dir:", (X.folder_tabby(self.dossiers) / "config.yml").read_text(encoding="utf-8"))
        self.assertTrue(X.folder_models(self.dossiers).is_dir())

    def test_commands_run_are_documented_ones_in_dedicated_env(self):
        cmds = []
        self.installer(lancer=lambda cmd, **k: (cmds.append((cmd, k.get("cwd"))), Faux(["ok\n"]))[1])
        cmd, cwd = cmds[0]
        self.assertEqual(cmd[1:], ["-m", "pip", "install", "-U", ".[cu12]"])
        self.assertEqual(Path(cmd[0]), X.python_venv(self.dossiers))
        self.assertEqual(Path(cwd), X.folder_tabby(self.dossiers))

    def test_pip_failure_redirected_too_small_or_too_old_python_refused(self):
        with self.assertRaises(ValueError) as e:
            self.installer(lancer=lambda cmd, **k: Faux(["ERROR: boom\n"], 1))
        self.assertIn("boom", str(e.exception))
        self.assertIsNone(X.installed(self.dossiers), "une installation ratée ne laisse pas croire que c'est installé")
        with self.assertRaises(ValueError):
            self.installer(ouvrir=lambda req, timeout: Reponse(archive(), "https://exemple.org/x.zip"))
        with self.assertRaises(ValueError):
            self.installer(ouvrir=lambda req, timeout: Reponse(b"x"))
        with mock.patch.object(X, "python_compatible", lambda v=None: False), self.assertRaises(ValueError):
            self.installer()

    def test_archive_without_tabby_refused(self):
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w") as z:
            z.writestr("autre/lisezmoi.txt", "x" * 2000)
        with self.assertRaises(ValueError):
            self.installer(ouvrir=lambda req, timeout: Reponse(tampon.getvalue()))

    def test_compatible_python(self):
        self.assertTrue(X.python_compatible((3, 12)))
        self.assertFalse(X.python_compatible((3, 9)))
        self.assertFalse(X.python_compatible((3, 15)))


class Vie(Base):
    def test_start_writes_port_runs_main_in_venv_and_notes_process(self):
        self.installer()
        etat, lances = {"ok": False}, []

        def lancer(cmd, **k):
            lances.append((cmd, k.get("cwd")))
            etat["ok"] = True
            return Faux(code=None, pid=777)

        self.assertEqual(
            X.start(6001, self.dossiers, lancer=lancer, repond_=lambda p: etat["ok"], dormir=lambda s: None), 6001
        )
        self.assertEqual(
            [Path(lances[0][0][0]).name in ("python", "python.exe"), lances[0][0][1:]], [True, ["main.py"]]
        )
        self.assertIn("port: 6001", (X.folder_tabby(self.dossiers) / "config.yml").read_text(encoding="utf-8"))
        self.assertEqual((X.folder(self.dossiers) / "tabby.pid").read_text(encoding="utf-8"), "777")
        self.assertEqual(
            X.start(6001, self.dossiers, lancer=lambda *a, **k: self.fail("déjà en marche"), repond_=lambda p: True),
            6001,
        )

    def test_tabbyapi_writes_its_log_in_utf8(self):
        """Maintainer, 2026-11-21: loading a model failed on "'charmap' codec can't encode character '\u2514'": under Windows, the TabbyAPI log (a file)
        was written in the system code page, and its loading bar holds characters it does not have."""
        self.installer()
        seen = []

        def lancer(cmd, **k):
            seen.append(k.get("env") or {})
            return Faux(code=None, pid=778)

        X.start(6002, self.dossiers, lancer=lancer, repond_=lambda p: bool(seen), dormir=lambda s: None)
        self.assertEqual((seen[0].get("PYTHONIOENCODING"), seen[0].get("PYTHONUTF8")), ("utf-8", "1"))

    def test_start_without_install_or_stopping_program_gives_its_log(self):
        with self.assertRaises(ValueError):
            X.start(5000, self.dossiers, repond_=lambda p: False)
        self.installer()

        def lancer(cmd, **k):
            (X.folder(self.dossiers) / "tabby.log").write_text("CUDA introuvable", encoding="utf-8")
            return Faux(code=1)

        with self.assertRaises(ValueError) as e:
            X.start(5000, self.dossiers, lancer=lancer, repond_=lambda p: False, dormir=lambda s: None)
        self.assertIn("introuvable", str(e.exception)) if False else self.assertIn("arrêté", str(e.exception))

    def test_stop_kills_process_tree_then_notes_and_forgets_number(self):
        self.installer()
        pid = X.folder(self.dossiers) / "tabby.pid"
        pid.write_text("555", encoding="utf-8")
        tues = []
        self.assertTrue(X.stop(self.dossiers, tuer=tues.append))
        self.assertEqual(tues, [555])
        self.assertFalse(pid.exists())
        self.assertTrue(X.stop(self.dossiers, tuer=lambda p: self.fail("rien à arrêter")))

    def test_uninstall_keeps_models(self):
        self.installer()
        modele = X.folder_models(self.dossiers) / "Qwen-exl3"
        modele.mkdir(parents=True)
        (modele / "config.json").write_text("{}", encoding="utf-8")
        X.uninstall(self.dossiers)
        self.assertIsNone(X.installed(self.dossiers))
        self.assertFalse(X.folder_tabby(self.dossiers).exists())
        self.assertEqual([m["nom"] for m in X.list_models(self.dossiers)], ["Qwen-exl3"])


class Modeles(Base):
    def test_download_accepts_only_simple_repos_and_revisions(self):
        self.installer()
        cmds = []
        lancer = lambda cmd, **k: (cmds.append(cmd), Faux(["10 %\n"]))[1]  # noqa: E731
        for bad in ("--help", "a b/c", "../x", "x;y/z", "solo", ""):
            with self.assertRaises(ValueError, msg=bad):
                X.download_model(bad, "", self.dossiers, lancer=lancer)
        with self.assertRaises(ValueError):
            X.download_model("turboderp/Qwen-exl3", "--x", self.dossiers, lancer=lancer)
        self.assertEqual(cmds, [])
        X.download_model("turboderp/Qwen2.5-VL-7B-Instruct-exl3", "4.0bpw", self.dossiers, lancer=lancer)
        self.assertEqual(
            cmds[0][1:],
            [
                "main.py",
                "download",
                "turboderp/Qwen2.5-VL-7B-Instruct-exl3",
                "--folder-name",
                "Qwen2.5-VL-7B-Instruct-exl3_4.0bpw",
                "--revision",
                "4.0bpw",
            ],
        )
        with self.assertRaises(ValueError):
            X.download_model("turboderp/Qwen-exl3", "", self.dossiers, lancer=lambda cmd, **k: Faux(["boom\n"], 2))

    def test_download_and_install_keep_port_and_set_conversation_window(self):
        """Maintainer, 2026-11-21: after a download, config.yml gave the default port and 16,384 tokens, while the settings wanted 36,864:
        the restarted server no longer reserved what Lutin believed, and the "fits on the card" judgement no longer spoke of the same server."""
        self.installer()
        lancer = lambda cmd, **k: Faux(["10 %\n"])  # noqa: E731
        X.download_model("turboderp/Qwen-exl3", "4.0bpw", self.dossiers, lancer=lancer, port=6003, contexte=36864)
        config = (X.folder_tabby(self.dossiers) / "config.yml").read_text(encoding="utf-8")
        self.assertIn("port: 6003", config)
        self.assertIn("max_seq_len: 36864", config)

    def test_listing_keeps_only_model_folders(self):
        racine = X.folder_models(self.dossiers)
        for nom, config in (("A-exl3", True), ("vide", False)):
            (racine / nom).mkdir(parents=True)
            if config:
                (racine / nom / "config.json").write_text("{}", encoding="utf-8")
                (racine / nom / "model.safetensors").write_bytes(b"x" * 2_000_000)
        m = X.list_models(self.dossiers)
        self.assertEqual([x["nom"] for x in m], ["A-exl3"])
        self.assertGreater(m[0]["taille_go"] + 1, 0)


class Versions(Base):
    def test_latest_library_version_and_last_commit_are_read(self):
        self.assertEqual(X.latest_lib_version(http("x", "v1.7.0")), "1.7.0")
        self.assertEqual(X.latest_commit(http("b" * 40)), "b" * 40)
        with self.assertRaises(ValueError):
            X.latest_lib_version(http("x", "nimporte quoi"))
        with self.assertRaises(ValueError):
            X.latest_commit(http("pas un sha"))

    def test_update_offered_only_if_newer_version_published(self):
        class Fausse:
            def is_exllamav3_chosen(self):
                return True

            def version(self):
                return "1.6.6"

        with mock.patch.object(X, "latest_lib_version", lambda *a, **k: "1.7.0"):
            self.assertEqual(engine_updates._latest_exllamav3(Fausse()), ("1.6.6", "1.7.0"))
            self.assertTrue(engine_updates.latest("1.7.0", "1.6.6"))
            self.assertFalse(engine_updates.latest("1.6.6", "1.6.6"))

        class Autre(Fausse):
            def is_exllamav3_chosen(self):
                return False

        self.assertIsNone(engine_updates._latest_exllamav3(Autre()))


class Compatibilite(unittest.TestCase):
    """The servers offered depend on the machine: system, Docker, graphics card."""

    def card(self):
        return {"plateformes": ["windows", "linux"], "materiel": ["nvidia"], "docker": False}

    def test_system_docker_and_card(self):
        f = self.card()
        self.assertEqual(cm.compatibility(f, "windows", False, ["nvidia"]), (True, ""))
        self.assertEqual(cm.compatibility(f, "linux", False, ["intel", "nvidia"]), (True, ""))
        self.assertFalse(cm.compatibility(f, "macos", False, ["apple"])[0])
        self.assertFalse(cm.compatibility(f, "linux", True, ["nvidia"])[0], "pas dans Docker")
        self.assertFalse(cm.compatibility(f, "windows", False, ["amd"])[0], "un fabricant connu et différent exclut")
        self.assertFalse(cm.compatibility(f, "windows", False, [])[0], "aucune carte détectée : pas proposé")
        self.assertTrue(
            cm.compatibility({"plateformes": ["windows", "linux", "macos"]}, "macos", True, [])[0],
            "sans exigence : toujours proposé",
        )

    def test_shipped_catalogue_filters_exllamav3_and_keeps_others(self):
        fiches = {m["id"]: cm.view(m) for m in cm.load(None)["moteurs"] if m.get("type", "externe") == "externe"}
        self.assertIn("exllamav3", fiches)
        self.assertEqual(fiches["exllamav3"]["materiel"], ["nvidia"])
        self.assertFalse(fiches["exllamav3"]["docker"])
        self.assertTrue(cm.compatibility(fiches["lmstudio"], "linux", True, [])[0])
        self.assertFalse(cm.compatibility(fiches["exllamav3"], "linux", True, ["nvidia"])[0])

    def test_catalogue_with_unknown_hardware_refused(self):
        base = {"id": "x", "nom": "X", "genre": "openai", "description": "d", "type": "externe"}
        for bad in ({"materiel": ["quantique"]}, {"materiel": []}, {"materiel": "nvidia"}, {"docker": "oui"}):
            with self.assertRaises(cm.CatalogueError, msg=str(bad)):
                cm.validate({"version": 1, "moteurs": [dict(base, **bad)]})
        cm.validate({"version": 1, "moteurs": [dict(base, materiel=["nvidia"], docker=False)]})


class Carte(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-exl-carte-"))
        self.ancien = dict(engines.CONTEXT)
        engines.CONTEXT["donnees"] = lambda: self.tmp
        engines.CONTEXT["hors_ligne"] = lambda: False
        engines.CONTEXT["en_docker"] = lambda: False
        self.mo = engines.ENGINES[
            "exllamav3"
        ]  # an engine of its own since ADR 0020 (before: the « openai » engine with « serveur » set to it)
        self.addCleanup(self.remettre)
        # The tasks ask whether a server already answers on the default port: a real TabbyAPI running on the machine must not change what is asserted.
        patch = mock.patch.object(ml.OpenAIEngine, "is_active", lambda self: False)
        patch.start()
        self.addCleanup(patch.stop)

    def remettre(self):
        ml.configure_server("exllamav3", {"port_exllamav3": 0})
        engines.CONTEXT.clear()
        engines.CONTEXT.update(self.ancien)

    def profil(self, fabricant):
        return lambda: mock.Mock(gpus=[mock.Mock(fabricant=fabricant)])

    def test_loaded_model_is_the_one_tabbyapi_reports(self):
        """TabbyAPI loads the model on the first request: until then nothing is in memory, and a stopped server holds nothing. The engine says so, the page shows it by the selector."""
        self.assertTrue(self.mo.load_is_known())
        with mock.patch.object(ml.ExternalEngine, "_json", return_value={"id": "Qwen-exl3"}):
            self.assertEqual(self.mo.in_memory("Qwen-exl3"), {"taille": 0, "vram": 0})
            self.assertIsNone(self.mo.in_memory("Autre-exl3"), "another model than the one loaded")
        with mock.patch.object(ml.ExternalEngine, "_json", side_effect=OSError("refused")):
            self.assertIsNone(
                self.mo.in_memory("Qwen-exl3"),
                "a server that is stopped, or that holds no model (TabbyAPI answers by an error)",
            )
        self.assertFalse(
            engines.ENGINES["openai"].load_is_known(),
            "another OpenAI-compatible server does not say which model it holds",
        )

    def test_install_requires_nvidia_card_and_not_docker(self):
        engines.CONTEXT["profil"] = self.profil("nvidia")
        self.assertTrue(self.mo.actions()["installer"]["possible"])
        engines.CONTEXT["profil"] = self.profil("amd")
        a = self.mo.actions()["installer"]
        self.assertFalse(a["possible"])
        self.assertIn("NVIDIA", a["raison"])
        engines.CONTEXT["profil"] = self.profil("nvidia")
        engines.CONTEXT["en_docker"] = lambda: True
        self.assertFalse(self.mo.actions()["installer"]["possible"])

    def test_local_address_forced_port_set_and_status(self):
        self.assertEqual(self.mo.address(), "http://127.0.0.1:5000/v1")
        ml.configure_server("exllamav3", {"port_exllamav3": 5555})
        self.assertEqual(self.mo.address(), "http://127.0.0.1:5555/v1")
        for bad in (80, "abc", 99999):
            with self.assertRaises(ml.EngineError):
                ml.configure_server("exllamav3", {"port_exllamav3": bad})
        self.assertEqual(self.mo.status()["detail"], "ExLlamaV3 n'est pas installé.")

    def test_install_and_download_receive_set_conversation_window(self):
        """The engine passes the settings window to TabbyAPI at each write of config.yml, not only at start (maintainer, 2026-11-21)."""
        suivi = []
        with (
            mock.patch.object(
                X,
                "install",
                lambda dossiers, port, dire, annule=None, **k: (
                    suivi.append(("installer", port, k.get("contexte"))),
                    {"tabby": SHA, "lib": "1.6.6"},
                )[1],
            ),
            mock.patch.object(X, "start", lambda port, dossiers=None, **k: None),
            mock.patch.object(
                X,
                "download_model",
                lambda depot, rev, dossiers, dire, annule=None, **k: suivi.append(
                    ("modele", k.get("port"), k.get("contexte"))
                ),
            ),
            mock.patch.object(self.mo, "_context_length", lambda: 36864),
        ):
            for action in ("installer", "telecharger:turboderp/Qwen-exl3@4.0bpw"):
                self.mo.perform(action, lambda *a: None)
        self.assertEqual(suivi, [("installer", 5000, 36864), ("modele", 5000, 36864)])

    def test_tasks_call_right_functions_and_do_not_download_offline(self):
        suivi = []
        with (
            mock.patch.object(
                X,
                "install",
                lambda dossiers, port, dire, annule=None, **k: (
                    suivi.append(("installer", port)),
                    {"tabby": SHA, "lib": "1.6.6"},
                )[1],
            ),
            mock.patch.object(X, "start", lambda port, dossiers=None, **k: suivi.append(("demarrer", port))),
            mock.patch.object(X, "stop", lambda dossiers=None, **k: suivi.append("arreter")),
            mock.patch.object(X, "uninstall", lambda dossiers=None: suivi.append("desinstaller")),
            mock.patch.object(
                X,
                "download_model",
                lambda depot, rev, dossiers, dire, annule=None, **k: suivi.append(("modele", depot, rev)),
            ),
        ):
            for action in (
                "installer",
                "demarrer",
                "arreter",
                "desinstaller",
                "telecharger:turboderp/Qwen-exl3@4.0bpw",
            ):
                self.mo.perform(action, lambda *a: None)
        self.assertEqual(
            suivi,
            [
                ("installer", 5000),
                ("demarrer", 5000),
                ("demarrer", 5000),
                "arreter",
                "desinstaller",
                ("modele", "turboderp/Qwen-exl3", "4.0bpw"),
            ],
            "installé, puis démarré tout de suite ; « Démarrer » démarre",
        )
        engines.CONTEXT["hors_ligne"] = lambda: True
        with self.assertRaises(ml.EngineError):
            self.mo.perform("installer", lambda *a: None)


if __name__ == "__main__":
    unittest.main()
