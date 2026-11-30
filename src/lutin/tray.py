"""Lutin in the Windows notification area (bottom right): no console window, only an icon.

- Left click or "Open the interface": opens the Lutin page in the browser.
- Right click: PIN code (to connect a phone), open the interface, restart, quit.

The server runs in a child process (like `lutin serve`): if it stops on an error, it is started again. Its output goes
to donnees/serveur.log. Quitting and restarting stop the server (in a venv, `pythonw.exe` is a launcher that puts the
real Python in a Windows job: stopping the launcher stops it too; measured). Ollama, if the server started it, is not
touched: other programs may use it. First use: the basic configuration is done without a window (recommended values);
the questions are asked by the guide, in the browser. Everything goes through ctypes (the standard library): Lutin still
has no dependency. On another system, the command says so and stops."""

import ctypes
import os
import subprocess
import sys
import threading
import traceback
import webbrowser
from ctypes import wintypes
from pathlib import Path

from . import client, config
from .i18n import t

CREATE_NO_WINDOW, CREATE_NEW_CONSOLE = 0x08000000, 0x00000010
MENU_PIN, MENU_OUVRIR, MENU_REDEMARRER, MENU_QUITTER, MENU_MAJ = 1, 2, 3, 4, 5
ICON_MESSAGE = 0x0400 + 1  # WM_USER + 1: message sent by the icon
WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0203, 0x0205, 0x007B
WM_NULL, WM_CLOSE, WM_DESTROY = 0x0000, 0x0010, 0x0002
NIM_ADD, NIM_DELETE = 0, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x0010
MF_STRING = 0x0000
TPM_RIGHTBUTTON, TPM_BOTTOMALIGN, TPM_RETURNCMD = 0x0002, 0x0020, 0x0100
WS_EX_TOOLWINDOW = 0x00000080  # hidden window, never in the taskbar
MB_OK, MB_ICONINFORMATION, MB_TOPMOST = 0x0000, 0x0040, 0x00040000
ERROR_ALREADY_EXISTS = 183


def available():
    """True on Windows, the only system where the tray icon exists."""
    return sys.platform == "win32"


if available():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    HANDLE = ctypes.c_void_p
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HANDLE, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", HANDLE),
            ("hIcon", HANDLE),
            ("hCursor", HANDLE),
            ("hbrBackground", HANDLE),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", HANDLE),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", HANDLE),
            ("szTip", wintypes.WCHAR * 128),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hWnd", HANDLE),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", POINT),
        ]

    user32.DefWindowProcW.restype, user32.DefWindowProcW.argtypes = (
        LRESULT,
        [HANDLE, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM],
    )
    user32.RegisterClassW.restype, user32.RegisterClassW.argtypes = wintypes.ATOM, [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterWindowMessageW.restype, user32.RegisterWindowMessageW.argtypes = wintypes.UINT, [wintypes.LPCWSTR]
    user32.CreateWindowExW.restype = HANDLE
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        HANDLE,
        HANDLE,
        HANDLE,
        HANDLE,
    ]
    user32.DestroyWindow.argtypes = [HANDLE]
    user32.LoadImageW.restype = HANDLE
    user32.LoadImageW.argtypes = [HANDLE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), HANDLE, wintypes.UINT, wintypes.UINT]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostMessageW.argtypes = [HANDLE, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.CreatePopupMenu.restype = HANDLE
    user32.AppendMenuW.argtypes = [HANDLE, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.TrackPopupMenu.argtypes = [HANDLE, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, HANDLE, HANDLE]
    user32.DestroyMenu.argtypes = [HANDLE]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    user32.SetForegroundWindow.argtypes = [HANDLE]
    user32.MessageBoxW.argtypes = [HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    kernel32.CreateMutexW.restype = HANDLE
    kernel32.CreateMutexW.argtypes = [HANDLE, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = HANDLE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.CloseHandle.argtypes = [HANDLE]


def address(cfg):
    """The address of the Lutin page on this machine, on the port of the configuration."""
    return "http://127.0.0.1:{}/".format(cfg["securite"]["port"])


def address_opening(dossiers, cfg):
    """The address to open in the browser.

    At the « network » level, even this machine's browser pairs with a PIN code: a code is asked to the server (through
    the console, which serves only this machine) and put in the address (#pin=...), so the login page validates it by
    itself. Without an answer from the server, the plain address.
    """
    base = address(cfg)
    if cfg.get("securite", {}).get("niveau") == "reseau":
        try:
            return base + "#pin=" + client.LocalClient(dossiers["donnees"]).envoyer("/devices/pairing-code", {})["code"]
        except Exception:  # noqa: BLE001 — the server may still be starting: the login page will ask for the code
            pass
    return base


def open_interface(dossiers, cfg):
    """Open the interface in the browser, in its own thread (the address may need a request to the server)."""
    threading.Thread(
        target=lambda: webbrowser.open(address_opening(dossiers, cfg)), daemon=True, name="zone-ouvrir"
    ).start()


def log(dossiers, texte):
    """Append a line to zone.log in the data folder. Never raises: there is no console to show an error."""
    try:
        Path(dossiers["donnees"]).mkdir(parents=True, exist_ok=True)
        with open(Path(dossiers["donnees"]) / "zone.log", "a", encoding="utf-8") as f:
            f.write(texte + "\n")
    except OSError:
        pass


def python_console():
    """python.exe next to pythonw.exe: the guided installation needs a console."""
    exe = Path(sys.executable)
    candidate = exe.with_name("python.exe")
    return str(candidate) if candidate.is_file() else str(exe)


# the first configuration: safe defaults, no engine and no model downloaded
FIRST_SETUP = ["setup", "--yes", "--no-models", "--no-ollama"]


def prepare(dossiers, cfg):
    """The configuration to use, or None.

    First use: the basic configuration is done without a window, with the recommended values (system language, access
    from this machine only, usual working folder), without installing an engine or downloading a model. The real
    questions (engine, use, model, with the size before each download) are asked by the guide of the first launch, in
    the browser. Before, a console asked its questions and then the page asked them again (remark of the maintainer,
    2026-11-19). `lutin` on the command line keeps the console.
    """
    if cfg.get("installe"):
        return cfg
    result = subprocess.run(
        [python_console(), "-m", "lutin", *FIRST_SETUP],
        creationflags=CREATE_NO_WINDOW,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    cfg = config.load(dossiers)
    if not cfg.get("installe"):
        log(
            dossiers,
            "Configuration de base impossible (code {}) :\n{}\n{}".format(
                getattr(result, "returncode", "?"),
                getattr(result, "stdout", "") or "",
                getattr(result, "stderr", "") or "",
            ),
        )
        return None
    return cfg


class Server:
    """The Lutin server, in a child process with no window. `lancer` is what the supervisor calls at each start."""

    def __init__(self, dossiers, ouvrir=True):
        self.dossiers = dossiers
        self.ouvrir = ouvrir
        self.enfant = None
        self.arret = False
        self.redemarrage = False

    def lancer(self, premiere):
        """Start the server once. Returns its exit code, or RESTART_CODE when it was asked to restart."""
        # `cli` imports this module (cli.serve): a module-level import here would be a cycle.
        from .cli import RESTART_CODE

        if self.arret:
            return 0
        cmd = [sys.executable, "-m", "lutin", "serve", "--no-supervisor"] + (
            [] if premiere and self.ouvrir else ["--no-browser"]
        )
        Path(self.dossiers["donnees"]).mkdir(parents=True, exist_ok=True)
        with open(Path(self.dossiers["donnees"]) / "serveur.log", "a", encoding="utf-8") as log_file:
            self.enfant = subprocess.Popen(
                cmd,
                env=dict(os.environ, LUTIN_SUPERVISE="1"),
                stdout=log_file,
                stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW,
            )
            code = self.enfant.wait()
        if self.arret:
            return 0
        if self.redemarrage:
            self.redemarrage = False
            return RESTART_CODE
        return code

    def tuer(self):
        """Stop the server (the venv launcher also stops the real Python it started)."""
        if self.enfant and self.enfant.poll() is None:
            self.enfant.terminate()

    def redemarrer(self):
        """Stop the server and ask the supervisor to start it again."""
        self.redemarrage = True
        self.tuer()

    def arreter(self):
        """Stop the server for good: the supervisor will not start it again."""
        self.arret = True
        self.tuer()


def pin_code(dossiers):
    """Run `lutin pin` (the same code as the command) and return its text."""
    result = subprocess.run(
        [sys.executable, "-m", "lutin", "pin"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    text = (result.stdout or "").strip() or (result.stderr or "").strip()
    return text or t("Lutin ne répond pas : relance-le depuis l'icône.")


def relaunch_icon_after_quit(delai=4):
    """Start a new Lutin icon, a few seconds later and with no window.

    The update replaced the code: the old icon must quit and the new one take its place.
    """
    code = f"import time, subprocess, sys; time.sleep({int(delai)}); subprocess.Popen([sys.executable, '-m', 'lutin', 'zone'])"
    subprocess.Popen(
        [sys.executable, "-c", code], creationflags=CREATE_NO_WINDOW | 0x00000008, close_fds=True
    )  # 0x8 = DETACHED_PROCESS


def message(titre, texte):
    """Show a message box on top of the other windows."""
    user32.MessageBoxW(None, texte, titre, MB_OK | MB_ICONINFORMATION | MB_TOPMOST)


class Tray:
    """The icon and its menu. One message loop (the main thread); the slow actions run in their own thread."""

    def __init__(self, cfg, dossiers, serveur):
        self.cfg, self.dossiers, self.serveur = cfg, dossiers, serveur
        self.hwnd = None
        self.icone = None
        self.data = None
        self.msg_barre = 0
        self.proc = WNDPROC(self.traiter)
        self.classe = "LutinZone"

    def creer(self):
        """Register the window class, create the hidden window and add the icon."""
        instance = kernel32.GetModuleHandleW(None)
        window_class = WNDCLASSW()
        window_class.lpfnWndProc = self.proc
        window_class.hInstance = instance
        window_class.lpszClassName = self.classe
        if not user32.RegisterClassW(ctypes.byref(window_class)):
            raise ctypes.WinError(ctypes.get_last_error())
        # a real window, hidden and absent from the taskbar (not a « message-only » window: that one cannot come to the
        # front, and the menu needs it)
        self.hwnd = user32.CreateWindowExW(
            WS_EX_TOOLWINDOW, self.classe, "Lutin", 0, 0, 0, 0, 0, None, None, instance, None
        )
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        # the Explorer restarted: the icon must be put back
        self.msg_barre = user32.RegisterWindowMessageW("TaskbarCreated")
        self.icone = self.charger_icone()
        self.ajouter_icone()

    def ajouter_icone(self):
        """Add the icon to the notification area. Returns True on success."""
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = self.hwnd
        data.uID = 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = ICON_MESSAGE
        data.hIcon = self.icone
        data.szTip = "Lutin"
        self.data = data
        return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)))

    def charger_icone(self):
        """Load the icon file of the web folder, or None when it is missing."""
        path = Path(__file__).resolve().parent / "web" / "lutin.ico"
        return user32.LoadImageW(None, str(path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE) if path.is_file() else None

    def menu(self):
        """Build the popup menu (its items are translated) and return its handle."""
        popup = user32.CreatePopupMenu()
        user32.AppendMenuW(popup, MF_STRING, MENU_PIN, t("Code PIN (connecter un téléphone)"))
        user32.AppendMenuW(popup, MF_STRING, MENU_OUVRIR, t("Ouvrir l'interface"))
        user32.AppendMenuW(popup, MF_STRING, MENU_MAJ, t("Mettre à jour Lutin"))
        user32.AppendMenuW(popup, MF_STRING, MENU_REDEMARRER, t("Redémarrer"))
        user32.AppendMenuW(popup, MF_STRING, MENU_QUITTER, t("Quitter"))
        return popup

    def afficher_menu(self):
        """Show the menu at the cursor, and run the chosen action."""
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        popup = self.menu()
        user32.SetForegroundWindow(self.hwnd)
        choice = user32.TrackPopupMenu(
            popup, TPM_RIGHTBUTTON | TPM_BOTTOMALIGN | TPM_RETURNCMD, pt.x, pt.y, 0, self.hwnd, None
        )
        user32.DestroyMenu(popup)
        # the menu closes cleanly on the next click
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        if choice:
            self.action(choice)

    def action(self, choix):
        """Run the action of a menu item, in its own thread when it is slow."""
        if choix == MENU_OUVRIR:
            open_interface(self.dossiers, self.cfg)
        elif choix == MENU_PIN:
            threading.Thread(
                target=lambda: message(t("Lutin : code PIN"), pin_code(self.dossiers)), daemon=True, name="zone-pin"
            ).start()
        elif choix == MENU_REDEMARRER:
            threading.Thread(target=self.serveur.redemarrer, daemon=True, name="zone-redemarrer").start()
        elif choix == MENU_MAJ:
            threading.Thread(target=self.mettre_a_jour, daemon=True, name="zone-maj").start()
        elif choix == MENU_QUITTER:
            threading.Thread(target=self.quitter, daemon=True, name="zone-quitter").start()

    def mettre_a_jour(self):
        """Update Lutin (like `lutin update --app`) and show the result in a window.

        Then the server AND the icon are restarted, so the new version really runs.
        """
        # `cli` imports this module (cli.serve): a module-level import here would be a cycle.
        from . import cli

        lines = []
        try:
            code, _, after = cli.detailed_update(lines.append, lines.append, capturer=True)
        except Exception as error:  # noqa: BLE001 — no console: the window says what happened
            code, after = 1, None
            lines.append(str(error)[:300])
        message(t("Lutin : mise à jour"), chr(10).join(lines))
        if code == 0 and after:
            relaunch_icon_after_quit()
            self.quitter()

    def quitter(self):
        """Stop the server and close the window, which ends the message loop."""
        self.serveur.arreter()
        user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    def traiter(self, hwnd, msg, wparam, lparam):
        """The messages of the window. An exception here would stay invisible (no console): it goes to zone.log."""
        try:
            if msg == ICON_MESSAGE:
                event = lparam & 0xFFFF
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    open_interface(self.dossiers, self.cfg)
                elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self.afficher_menu()
                return 0
            if self.msg_barre and msg == self.msg_barre:
                self.ajouter_icone()
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                if self.data is not None:
                    shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.data))
                user32.PostQuitMessage(0)
                return 0
        except Exception:  # noqa: BLE001
            log(self.dossiers, traceback.format_exc())
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def boucle(self):
        """Run the message loop until the window is destroyed."""
        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


def command(dossiers, cfg, ouvrir=True):
    """Run Lutin in the notification area. Returns an exit code."""
    if not available():
        print(
            t("L'icône de zone de notification n'existe que sous Windows : utilise « lutin » dans un terminal."),
            file=sys.stderr,
        )
        return 1
    mutex = kernel32.CreateMutexW(None, True, "Local\\LutinZone")
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        # already running: show the interface instead of starting a second one
        if ouvrir:
            webbrowser.open(address_opening(dossiers, cfg))
        return 0
    try:
        cfg = prepare(dossiers, cfg)
        if cfg is None:
            message(
                "Lutin",
                t(
                    "La configuration de Lutin n'a pas pu se faire : le détail est dans zone.log (dossier des données). Relance Lutin pour réessayer."
                ),
            )
            return 1
        serveur = Server(dossiers, ouvrir)
        zone = Tray(cfg, dossiers, serveur)
        zone.creer()
        # `cli` imports this module (cli.serve): a module-level import here would be a cycle.
        from . import cli

        threading.Thread(
            target=lambda: (
                cli.supervise(serveur.lancer, ecrire=lambda text: log(dossiers, text))
                or user32.PostMessageW(zone.hwnd, WM_CLOSE, 0, 0)
            ),
            daemon=True,
            name="zone-serveur",
        ).start()
        zone.boucle()
        serveur.arreter()
    except Exception:  # noqa: BLE001 — no window to show the error: the log keeps it
        log(dossiers, traceback.format_exc())
        return 1
    finally:
        kernel32.CloseHandle(mutex)
    return 0
