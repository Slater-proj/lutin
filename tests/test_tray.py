"""The notification area (lutin zone): supervision of the server, the first installation, the menu and its actions. The real window
is only tested under Windows."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import tray as zone


class FakeChild:
    """A fake process: waits for `code`, and knows that it was stopped."""

    def __init__(self, code):
        self.code = code
        self.stopped = False

    def wait(self):
        return self.code

    def poll(self):
        return None if not self.stopped else self.code

    def terminate(self):
        self.stopped = True


class ServerRun(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="zone-test-"))
        self.folders = {"donnees": str(self.folder)}

    def test_starts_the_server_without_window_and_browser_after_the_first_time(self):
        s = zone.Server(self.folders)
        with mock.patch.object(zone.subprocess, "Popen", return_value=FakeChild(0)) as popen:
            self.assertEqual(s.lancer(True), 0)
            command = popen.call_args[0][0]
            self.assertIn("serve", command)
            self.assertNotIn("--no-browser", command, "la première fois, le navigateur s'ouvre")
            self.assertEqual(popen.call_args[1]["creationflags"], zone.CREATE_NO_WINDOW, "aucune console")
            s.lancer(False)
            self.assertIn(
                "--no-browser", popen.call_args[0][0], "les relances n'ouvrent pas le navigateur une deuxième fois"
            )

    def test_restart_returns_the_supervisor_restart_code(self):
        from lutin.cli import RESTART_CODE

        s = zone.Server(self.folders)
        s.redemarrage = True
        with mock.patch.object(zone.subprocess, "Popen", return_value=FakeChild(1)):
            self.assertEqual(s.lancer(False), RESTART_CODE, "le superviseur relance sans compter une panne")
        self.assertFalse(s.redemarrage, "le drapeau est remis à zéro")

    def test_restart_stops_the_running_server(self):
        s = zone.Server(self.folders)
        s.enfant = FakeChild(1)
        s.redemarrer()
        self.assertTrue(s.enfant.stopped)
        self.assertTrue(s.redemarrage)

    def test_stop_never_restarts(self):
        s = zone.Server(self.folders)
        s.arreter()
        with mock.patch.object(zone.subprocess, "Popen") as popen:
            self.assertEqual(s.lancer(False), 0)
            popen.assert_not_called()

    def test_stop_during_the_server_ends_it(self):
        s = zone.Server(self.folders)
        child = FakeChild(1)
        s.enfant = child
        s.arreter()
        self.assertTrue(child.stopped)

    def test_the_server_output_goes_to_a_log(self):
        s = zone.Server(self.folders)
        with mock.patch.object(zone.subprocess, "Popen", return_value=FakeChild(0)):
            s.lancer(True)
        self.assertTrue((self.folder / "serveur.log").is_file())


class FirstUse(unittest.TestCase):
    """Without a console, the area could not ask the questions of the guided installation: it opens it in a console, as the old
    shortcut did."""

    def test_already_installed_nothing_to_do(self):
        with mock.patch.object(zone.subprocess, "run") as run:
            cfg = {"installe": True}
            self.assertIs(zone.prepare({"donnees": "x"}, cfg), cfg)
            run.assert_not_called()

    def test_pas_installe_la_configuration_de_base_se_fait_sans_fenetre_et_les_questions_dans_le_navigateur(self):
        """Maintainer's remark (2026-11-19): a console asked the questions, then the page asked them again. Under Windows, only the page asks them."""
        from lutin import config

        with (
            mock.patch.object(zone.subprocess, "run") as run,
            mock.patch.object(config, "load", return_value={"installe": True, "x": 1}),
        ):
            cfg = zone.prepare({"donnees": "x"}, {"installe": False})
        self.assertEqual(
            cfg, {"installe": True, "x": 1}, "on repart de la configuration que l'installation vient d'écrire"
        )
        command = run.call_args[0][0]
        self.assertEqual(
            command[1:],
            ["-m", "lutin", "setup", "--yes", "--no-models", "--no-ollama"],
            "valeurs conseillées, sans moteur ni modèle : le guide du navigateur les propose",
        )
        self.assertEqual(run.call_args[1]["creationflags"], zone.CREATE_NO_WINDOW, "aucune fenêtre de console")

    def test_failed_base_setup_does_not_start_and_is_logged(self):
        from lutin import config

        folder = Path(tempfile.mkdtemp(prefix="zone-test-"))
        with (
            mock.patch.object(
                zone.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="", stderr="Erreur X")
            ),
            mock.patch.object(config, "load", return_value={"installe": False}),
        ):
            self.assertIsNone(zone.prepare({"donnees": str(folder)}, {"installe": False}))
        self.assertIn("Erreur X", (folder / "zone.log").read_text(encoding="utf-8"))

    def test_the_base_setup_asks_no_question(self):
        """The command "lutin setup --yes --no-models --no-ollama" goes to the end without a keyboard, and installs neither engine nor model."""
        from lutin import cli

        args = cli.parser().parse_args(zone.FIRST_SETUP)
        self.assertTrue(args.oui and args.sans_modeles and args.sans_ollama)

    def test_console_python_prefers_python_exe_to_pythonw(self):
        d = Path(tempfile.mkdtemp(prefix="zone-py-"))
        (d / "pythonw.exe").write_text("")
        (d / "python.exe").write_text("")
        with mock.patch.object(zone.sys, "executable", str(d / "pythonw.exe")):
            self.assertEqual(Path(zone.python_console()).name, "python.exe")


class Command(unittest.TestCase):
    def test_refused_outside_windows_with_a_message(self):
        with mock.patch.object(zone, "available", return_value=False), mock.patch("sys.stderr"):
            self.assertEqual(zone.command({"donnees": "x"}, {"installe": True}), 1)

    def test_address_by_port(self):
        self.assertEqual(zone.address({"securite": {"port": 8790}}), "http://127.0.0.1:8790/")

    def test_at_local_level_the_address_is_simple(self):
        cfg = {"securite": {"niveau": "local", "port": 8790}}
        self.assertEqual(zone.address_opening({"donnees": "x"}, cfg), "http://127.0.0.1:8790/")

    def test_au_niveau_reseau_le_navigateur_de_cette_machine_s_appaire_avec_un_pin(self):
        """At network level, the page asks for a PIN code even here: the icon asks the server for one and slips it into the address
        (#pin=), and the sign-in page validates it alone."""
        from lutin import client

        cfg = {"securite": {"niveau": "reseau", "port": 8790}}
        with mock.patch.object(
            client.LocalClient, "envoyer", return_value={"code": "123456", "valid_seconds": 600}
        ) as envoyer:
            self.assertEqual(zone.address_opening({"donnees": "x"}, cfg), "http://127.0.0.1:8790/#pin=123456")
        envoyer.assert_called_once_with("/devices/pairing-code", {})

    def test_server_not_ready_yet_the_simple_address_is_enough(self):
        from lutin import client

        cfg = {"securite": {"niveau": "reseau", "port": 8790}}
        with mock.patch.object(client.LocalClient, "envoyer", side_effect=client.ClientError("pas prêt")):
            self.assertEqual(zone.address_opening({"donnees": "x"}, cfg), "http://127.0.0.1:8790/")


@unittest.skipUnless(zone.available(), "fenêtre : Windows seulement")
class MenuAndWindow(unittest.TestCase):
    """The real menu is tried by hand and in tests/ (see DECISIONS); here: its actions, with the user's choice simulated."""

    def make_tray(self):
        server = mock.Mock()
        z = zone.Tray({"securite": {"port": 8793}}, {"donnees": tempfile.mkdtemp(prefix="zone-menu-")}, server)
        return z, server

    def test_the_menu_has_the_five_entries_in_order(self):
        z, _ = self.make_tray()
        with mock.patch.object(zone.user32, "AppendMenuW") as added:
            z.menu()
        self.assertEqual(
            [c.args[2] for c in added.call_args_list],
            [zone.MENU_PIN, zone.MENU_OUVRIR, zone.MENU_MAJ, zone.MENU_REDEMARRER, zone.MENU_QUITTER],
        )

    def test_open_opens_the_interface(self):
        z, _ = self.make_tray()
        with mock.patch.object(zone, "open_interface") as open_mock:
            z.action(zone.MENU_OUVRIR)
        open_mock.assert_called_once_with(z.dossiers, z.cfg)

    def test_restart_restarts_the_server(self):
        z, server = self.make_tray()
        with mock.patch.object(zone.threading, "Thread") as thread_mock:
            z.action(zone.MENU_REDEMARRER)
        self.assertEqual(thread_mock.call_args[1]["target"], server.redemarrer)

    def test_quit_stops_the_server_then_closes_the_window(self):
        z, server = self.make_tray()
        with mock.patch.object(zone.user32, "PostMessageW") as posted:
            z.hwnd = 1234
            z.quitter()
        server.arreter.assert_called_once()
        posted.assert_called_once_with(1234, zone.WM_CLOSE, 0, 0)

    def test_pin_shows_the_code_in_a_box(self):
        z, _ = self.make_tray()
        done = threading.Event()
        with (
            mock.patch.object(zone, "pin_code", return_value="Code : 123456"),
            mock.patch.object(zone, "message", side_effect=lambda t, m: done.set()) as box,
        ):
            z.action(zone.MENU_PIN)
            self.assertTrue(done.wait(5))
        self.assertEqual(box.call_args[0][1], "Code : 123456")

    def test_right_click_opens_the_menu_and_runs_the_choice(self):
        z, _ = self.make_tray()
        z.hwnd = 1
        with (
            mock.patch.object(zone.user32, "TrackPopupMenu", return_value=zone.MENU_OUVRIR),
            mock.patch.object(zone.user32, "SetForegroundWindow"),
            mock.patch.object(zone.user32, "PostMessageW"),
            mock.patch.object(zone, "open_interface") as open_mock,
        ):
            z.traiter(1, zone.ICON_MESSAGE, 1, zone.WM_RBUTTONUP)
        open_mock.assert_called_once()

    def test_update_from_the_icon_restarts_the_server_and_the_icon(self):
        from lutin import cli

        z, _ = self.make_tray()
        z.hwnd = 1
        with (
            mock.patch.object(cli, "detailed_update", return_value=(0, "0.6.2", "0.6.3")),
            mock.patch.object(zone, "message") as box,
            mock.patch.object(zone, "relaunch_icon_after_quit") as relaunch_mock,
            mock.patch.object(z, "quitter") as quit_mock,
        ):
            z.mettre_a_jour()
        relaunch_mock.assert_called_once()
        quit_mock.assert_called_once()
        box.assert_called_once()
        # nothing to install, or a failure: we do not quit
        with (
            mock.patch.object(cli, "detailed_update", return_value=(0, "0.6.3", None)),
            mock.patch.object(zone, "message"),
            mock.patch.object(zone, "relaunch_icon_after_quit") as relaunch_mock,
            mock.patch.object(z, "quitter") as quit_mock,
        ):
            z.mettre_a_jour()
        relaunch_mock.assert_not_called()
        quit_mock.assert_not_called()
        with (
            mock.patch.object(cli, "detailed_update", side_effect=OSError("pip absent")),
            mock.patch.object(zone, "message") as box,
            mock.patch.object(zone, "relaunch_icon_after_quit") as relaunch_mock,
            mock.patch.object(z, "quitter"),
        ):
            z.mettre_a_jour()
        relaunch_mock.assert_not_called()
        self.assertIn("pip absent", box.call_args[0][1], "l'erreur est dite dans la fenêtre")

    def test_left_click_opens_the_interface_without_menu(self):
        z, _ = self.make_tray()
        with (
            mock.patch.object(zone, "open_interface") as open_mock,
            mock.patch.object(zone.user32, "TrackPopupMenu") as menu,
        ):
            z.traiter(1, zone.ICON_MESSAGE, 1, zone.WM_LBUTTONUP)
        open_mock.assert_called_once()
        menu.assert_not_called()

    def test_an_error_in_the_menu_goes_to_the_log_instead_of_vanishing(self):
        z, _ = self.make_tray()
        with mock.patch.object(zone.user32, "GetCursorPos", side_effect=RuntimeError("boum")):
            z.traiter(1, zone.ICON_MESSAGE, 1, zone.WM_RBUTTONUP)
        self.assertIn("boum", (Path(z.dossiers["donnees"]) / "zone.log").read_text(encoding="utf-8"))

    def test_explorer_restarts_and_the_icon_comes_back(self):
        z, _ = self.make_tray()
        z.msg_barre = 0xC123
        with mock.patch.object(z, "ajouter_icone") as added:
            z.traiter(1, 0xC123, 0, 0)
        added.assert_called_once()

    def test_the_real_window_is_created_and_closed(self):
        z, _ = self.make_tray()
        try:
            z.creer()
        except OSError as erreur:
            self.skipTest(f"pas de session de bureau : {erreur}")
        self.assertTrue(z.hwnd)
        self.assertTrue(z.icone, "web/lutin.ico se charge")
        threading.Timer(0.5, lambda: zone.user32.PostMessageW(z.hwnd, zone.WM_CLOSE, 0, 0)).start()
        z.boucle()  # rend la main quand la fenêtre est fermée


if __name__ == "__main__":
    unittest.main()
