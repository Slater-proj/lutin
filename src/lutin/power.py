"""Power (decision D8): wake a machine, shut it down (with consent), start Lutin when a session opens.

- **Wake**: a "magic packet" (6 bytes 0xFF then the MAC address 16 times) sent over UDP to the whole local network.
  Standard library only. It works only if the machine accepts it: BIOS (Wake-on-LAN), network card, Ethernet cable
  (Wi-Fi rarely wakes), and on Windows "fast startup" turned off. `raison_echec()` says which of these limits to check
  when nothing answers.
- **Shutdown**: an EXPLICIT action. The owner of the machine to shut down must have allowed it (box unticked by default,
  in the Machines tab); the request comes from a paired machine, with its token; the shutdown has a 30 second delay and
  can be cancelled; everything is logged on both sides.
- **Automatic start**: the "Run" key of the user's session on Windows (a scheduled task "at session open" requires
  administrator rights) (not a service: a service runs in session 0, with no access to the graphics card or the
  desktop), a user systemd unit on Linux. A machine that must start with NOBODY in front of it has to open its session
  by itself (Windows auto-login): that is a limit, told to the user.
"""

import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from .i18n import t as _t
from . import app_context as _context

RE_MAC = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")
SHUTDOWN_DELAY_S = 30
# five minutes: beyond that, the wake did not succeed: the state goes back to "not started" with the reason, instead of
# staying stuck on "wake sent"
WAKE_WAIT_S = 300
REASONS_THRESHOLD_S = 120  # after two minutes without an answer, list what usually blocks
# a machine that is on accepts or REFUSES a connection on one of them (a closed port answers "refused"): proof it is
# there
PROBE_PORTS = (
    445,
    135,
    139,
    3389,
    22,
    80,
    443,
    5985,
)
TASK_NAME = "Lutin"
UNIT_NAME = "lutin.service"


# --------------------------------------------------------------------------- wake


def magic_packet(mac):
    """The wake packet for this MAC address (102 bytes). Raises ValueError if the address is invalid."""
    mac = str(mac or "").strip()
    if not RE_MAC.match(mac):
        raise ValueError(_t("Adresse MAC invalide (exemple : 00:1A:2B:3C:4D:5E)."))
    mac_bytes = bytes.fromhex(re.sub(r"[:-]", "", mac))
    return b"\xff" * 6 + mac_bytes * 16


def broadcasts(machine_address=""):
    """The broadcast addresses to send the packet to: the whole local network, and the machine's /24 if its address is
    known."""
    targets = ["255.255.255.255"]
    m = re.match(r"^(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}$", str(machine_address or ""))
    if m:
        targets.append(m.group(1) + ".255")
    return targets


def local_addresses():
    """The IPv4 addresses of this machine (one per network card, without loopback and self-assigned addresses).

    A broadcast packet leaves through ONE card only unless told which: with a VPN, Hyper-V, WSL or Docker it is often
    the wrong one, and the wake never reaches the network.

    """
    found = []
    try:
        found.extend(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    try:
        # the address of the default route (nothing is sent)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    output = []
    for a in found:
        if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", a) and not a.startswith(("127.", "169.254.", "0.")) and a not in output:
            output.append(a)
    return output


def limited_send():
    """A message if this machine CANNOT reach the local network by broadcast, else "".

    That is the case of a Docker container on a "bridge" network: the packet stays in Docker's internal network.
    """
    if not (os.environ.get("LUTIN_DOCKER") or os.path.exists("/.dockerenv")):
        return ""
    local_ips = local_addresses()
    if local_ips and not all(re.match(r"^172\.(1[6-9]|2\d|3[01])\.", a) for a in local_ips):
        return ""
    return _t(
        "Lutin tourne dans Docker en réseau « bridge » : un paquet de réveil ne sort pas sur ton réseau local. Dans docker-compose.yml, ajoute « network_mode: host » (et retire « ports: ») pour pouvoir réveiller des machines (le code PIN de Lutin reste demandé)."
    )


def send_wake(mac, machine_address="", ports=(9, 7), socket_factory=socket.socket, locales=None):
    """Send the magic packet through EACH NETWORK CARD of this machine; returns the list of (address, port) reached.

    Raises ValueError if nothing could leave.
    """
    packet = magic_packet(mac)
    sent = []
    sources = ["", *(local_addresses() if locales is None else locales)]
    for source in sources:
        targets = broadcasts(machine_address)
        m = re.match(r"^(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}$", source)
        if m and m.group(1) + ".255" not in targets:
            targets.append(m.group(1) + ".255")
        try:
            s = socket_factory(socket.AF_INET, socket.SOCK_DGRAM)
        except OSError:
            continue
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            if source:
                try:
                    s.bind((source, 0))
                except OSError:
                    continue
            for target in targets:
                for port in ports:
                    try:
                        s.sendto(packet, (target, port))
                        if (target, port) not in sent:
                            sent.append((target, port))
                    except OSError:
                        continue
        finally:
            s.close()
    if not sent:
        raise ValueError(
            _t(
                "Le paquet de réveil n'a pu partir sur aucun réseau : cette machine est-elle connectée au réseau local ?"
            )
        )
    return sent


def failure_reason(seconds_since_wake, machine_address=""):
    """When the machine still does not answer: what to check, in order. Empty while it is too early to conclude."""
    if seconds_since_wake < REASONS_THRESHOLD_S:
        return ""
    return _t(
        "Elle ne répond toujours pas. Vérifie : le Wake-on-LAN activé dans le BIOS de la machine ; la carte réseau autorisée à la réveiller ; "
        "un câble Ethernet (le Wi-Fi réveille rarement) ; sous Windows, le « démarrage rapide » désactivé ; l'adresse MAC exacte ; et qu'elle ouvre sa session toute seule (auto-connexion) pour que Lutin démarre."
    )


# --------------------------------------------------------------------------- is the machine on? (without depending on
# Lutin or its port)


def _tcp(host, port, timeout_s):
    """True if the machine ANSWERED a connection (accepted or refused); false if nothing comes back (off, firewall
    dropping everything, no route)."""
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True
    except ConnectionRefusedError:
        return True
    except OSError as e:
        return getattr(e, "errno", None) in (111, 10061)  # "refused": Linux, Windows


NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: a console program started by Lutin opens no window

# Windows: the checks below call the IP Helper API (iphlpapi) directly instead of starting ping.exe and powershell.exe.
# They run every few seconds while a paired machine is shown; a program started for them is a console window that a
# person may see flash (« a window with ping in it »), whatever the flags asked. No program, no window.
_NEIGHBOR_STATES = ("Unreachable", "Incomplete", "Probe", "Delay", "Stale", "Reachable", "Permanent")
_ROW2_SIZE, _ROW2_ADDRESS, _ROW2_MAC, _ROW2_MAC_LENGTH, _ROW2_STATE = 88, 4, 40, 72, 76  # MIB_IPNET_ROW2 (x64 and x86)


def _ipv4(host):
    try:
        return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
    except (OSError, IndexError, UnicodeError):
        return ""


def _echo_answered(reply, target):
    """An ICMP_ECHO_REPLY says the machine itself answered: status 0 and the reply comes from `target` (a router that
    says « destination unreachable » answers too, from its own address and with another status)."""
    return len(reply) >= 8 and int.from_bytes(reply[4:8], "little") == 0 and reply[0:4] == target


def _icmp_echo(host, timeout_s):
    """Windows: one ICMP echo through IcmpSendEcho. True only when the machine itself answered."""
    import ctypes
    from ctypes import wintypes

    address = _ipv4(host)
    if not address:
        return False
    api = ctypes.WinDLL("iphlpapi")
    api.IcmpCreateFile.restype = wintypes.HANDLE
    api.IcmpSendEcho.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.WORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    api.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
    handle = api.IcmpCreateFile()
    if not handle or handle == wintypes.HANDLE(-1).value:
        return False
    try:
        data = b"lutin"
        size = 64 + len(data) + 8  # an ICMP_ECHO_REPLY, the data echoed back, and room for an ICMP error
        reply = ctypes.create_string_buffer(size)
        target = socket.inet_aton(address)
        count = api.IcmpSendEcho(
            handle, int.from_bytes(target, "little"), data, len(data), None, reply, size, max(1, int(timeout_s * 1000))
        )
        return count > 0 and _echo_answered(reply.raw, target)
    finally:
        api.IcmpCloseHandle(handle)


def _neighbor_line_windows(host):
    """Windows: the IPv4 neighbour entry of `host` read with GetIpNetTable2, written as Get-NetNeighbor does
    (« Reachable AA-BB-CC-DD-EE-FF »); '' when the table has none."""
    import ctypes
    from ctypes import wintypes

    address = _ipv4(host)
    if not address:
        return ""
    api = ctypes.WinDLL("iphlpapi")
    api.GetIpNetTable2.argtypes = [wintypes.USHORT, ctypes.POINTER(ctypes.c_void_p)]
    api.FreeMibTable.argtypes = [ctypes.c_void_p]
    table = ctypes.c_void_p()
    if api.GetIpNetTable2(socket.AF_INET, ctypes.byref(table)) != 0 or not table.value:
        return ""
    try:
        wanted = socket.inet_aton(address)
        for i in range(ctypes.c_ulong.from_address(table.value).value):
            row = ctypes.string_at(table.value + 8 + i * _ROW2_SIZE, _ROW2_SIZE)
            if int.from_bytes(row[0:2], "little") != socket.AF_INET or row[_ROW2_ADDRESS : _ROW2_ADDRESS + 4] != wanted:
                continue
            length = min(8, int.from_bytes(row[_ROW2_MAC_LENGTH : _ROW2_MAC_LENGTH + 4], "little"))
            state = int.from_bytes(row[_ROW2_STATE : _ROW2_STATE + 4], "little")
            name = _NEIGHBOR_STATES[state] if 0 <= state < len(_NEIGHBOR_STATES) else ""
            return (name + " " + "-".join("%02X" % b for b in row[_ROW2_MAC : _ROW2_MAC + length])).strip()
        return ""
    finally:
        api.FreeMibTable(table)


def _ping(host, timeout_s, runner=subprocess.run):
    """True if the machine answers a ping (many firewalls forbid it: a "no" proves nothing). Windows: through the API,
    no program started; elsewhere `ping`."""
    if os.name == "nt":
        try:
            return _icmp_echo(host, timeout_s)
        except (OSError, AttributeError, ValueError):
            return False
    command = ["ping", "-c", "1", "-W", str(max(1, int(timeout_s))), host]
    try:
        r = runner(command, capture_output=True, text=True, timeout=timeout_s + 3)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def neighbor(host, mac="", spawn=subprocess.run):
    """What the local network neighbour table (ARP: no firewall touches it) says of this address.

    True (confirmed, with the right MAC address), False (resolution failed, or ANOTHER machine has this address), None
    (unknown: no readable table, stale entry, other network, container).
    """
    mac = normalize_mac(mac)
    try:
        if os.name == "nt":
            output = _neighbor_line_windows(host)  # the API: no powershell.exe started
        else:
            output = spawn(["ip", "-4", "neigh", "show", host], capture_output=True, text=True, timeout=5).stdout or ""
    except (OSError, subprocess.SubprocessError, AttributeError, ValueError):
        return None
    return parse_neighbor(output, mac)


def parse_neighbor(text, mac=""):
    """Interpret a line of the neighbour table (Windows: "Reachable AA-BB-..."; Linux: "192.168.1.5 dev eth0 lladdr
    aa:bb:... REACHABLE"), see neighbor()."""
    line = " ".join(str(text or "").split()).lower()
    if not line:
        return None
    found_mac = re.search(r"((?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2})", line)
    words = set(re.split(r"[^a-z]+", line))  # whole words: "unreachable" does not contain "reachable"
    state = next(
        (
            e
            for e in ("reachable", "permanent", "stale", "delay", "probe", "incomplete", "failed", "unreachable")
            if e in words
        ),
        "",
    )
    if state in ("failed", "incomplete", "unreachable"):
        return False
    if state not in ("reachable", "permanent") or not found_mac:
        return None  # "stale": may date from before the shutdown
    seen = normalize_mac(found_mac.group(1))
    return (seen == mac) if (mac and seen) else True


def host_is_up(host, mac="", lutin_port=0, timeout=0.7, tcp=_tcp, ping=_ping, table=neighbor):
    """Is the machine on? True / False. Three clues, from the most to the least reliable:

    1. the neighbour table (ARP) after knocking at its door: confirmed with the right MAC address = on; failure or
       another MAC = no (what firewalls and ports cannot fake);
    2. a TCP connection accepted OR refused on Lutin's port or a common port (445, 3389...): a system that answers
       "refused" is alive;
    3. a ping.

    None of this depends on Lutin: that is what tells "the machine is on but Lutin does not run there" from "it is
    still off".
    """
    ports = ([lutin_port] if lutin_port else []) + [p for p in PROBE_PORTS if p != lutin_port]
    answers = []
    lock = threading.Lock()

    def probe(p):
        if tcp(host, p, timeout):
            with lock:
                answers.append(p)

    threads = [threading.Thread(target=probe, args=(p,), daemon=True) for p in ports]
    for f in threads:
        f.start()
    for f in threads:
        f.join(timeout + 0.5)
    verdict = table(host, mac)  # after the connections: they forced the ARP resolution
    if verdict is not None:
        return verdict
    return bool(answers) or bool(ping(host, timeout))


# --------------------------------------------------------------------------- the MAC address of this machine, and can
# it be woken remotely?


def normalize_mac(mac):
    """ "00-1A-2B-3C-4D-5E" or "001a2b3c4d5e" -> "00:1A:2B:3C:4D:5E"; "" if it is not a usable MAC address (null,
    multicast, malformed)."""
    raw = re.sub(r"[^0-9A-Fa-f]", "", str(mac or ""))
    if len(raw) != 12 or int(raw, 16) == 0 or int(raw[1], 16) & 1:
        return ""
    return ":".join(raw[i : i + 2] for i in range(0, 12, 2)).upper()


def parse_windows_adapters(text):
    """JSON output of `Get-NetAdapter -Physical` (+ IPv4 addresses) -> [{nom, mac, ip, filaire, pret}]."""
    import json

    try:
        raw = json.loads(text) if str(text).strip() else []
    except ValueError:
        return []
    if isinstance(raw, dict):
        raw = [raw]
    adapters = []
    for x in raw if isinstance(raw, list) else []:
        mac = normalize_mac(x.get("mac"))
        if mac and str(x.get("etat", "")).lower() == "up":
            adapters.append(
                {
                    "nom": str(x.get("nom") or ""),
                    "mac": mac,
                    "ip": str(x.get("ip") or ""),
                    "filaire": not re.search(
                        r"wi-?fi|wireless|wlan|sans fil",
                        str(x.get("description") or "") + " " + str(x.get("nom") or ""),
                        re.I,
                    ),
                    "reveil": x.get("reveil"),
                }
            )
    return adapters


WINDOWS_ADAPTERS_SCRIPT = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $r=@(Get-NetAdapter -Physical -ErrorAction SilentlyContinue | ForEach-Object { $i=$_; $ip=(Get-NetIPAddress -InterfaceIndex $i.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | Select-Object -First 1).IPAddress; "
    "$w=$null; try { $pm=Get-NetAdapterPowerManagement -Name $i.Name -ErrorAction Stop; $w=($pm.WakeOnMagicPacket -eq 'Enabled') } catch {}; "
    "[pscustomobject]@{nom=$i.Name; description=$i.InterfaceDescription; mac=$i.MacAddress; etat=[string]$i.Status; ip=$ip; reveil=$w} }); ConvertTo-Json -Compress -InputObject $r"
)


def network_adapters(launcher=subprocess.run, systeme_actuel=None, racine_sys="/sys/class/net", sortie_ip=None):
    """The active physical network cards of this machine: [{nom, mac, ip, filaire, reveil}] (reveil: True / False / None
    when unknown)."""
    s = systeme_actuel or system()
    try:
        if s == "windows":
            r = launcher(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_ADAPTERS_SCRIPT],
                capture_output=True,
                timeout=20,
                creationflags=0x08000000,
            )
            return parse_windows_adapters(r.stdout.decode("utf-8", "replace"))
        if s == "linux":
            addresses = {}
            text = (
                sortie_ip
                if sortie_ip is not None
                else launcher(["ip", "-o", "-4", "addr"], capture_output=True, timeout=10).stdout.decode(
                    "utf-8", "replace"
                )
            )
            for line in text.splitlines():
                m = re.match(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)", line)
                if m:
                    addresses.setdefault(m.group(1), m.group(2))
            adapters = []
            for d in sorted(Path(racine_sys).iterdir()):
                if not (d / "device").exists():
                    continue  # lo, docker0, veth..., bridges: no hardware behind
                if (d / "operstate").read_text(encoding="utf-8", errors="replace").strip() != "up":
                    continue
                mac = normalize_mac((d / "address").read_text(encoding="utf-8", errors="replace"))
                if mac:
                    adapters.append(
                        {
                            "nom": d.name,
                            "mac": mac,
                            "ip": addresses.get(d.name, ""),
                            "filaire": not (d / "wireless").exists(),
                            "reveil": linux_wake(d.name, launcher),
                        }
                    )
            return adapters
    except (OSError, subprocess.SubprocessError):
        pass
    return []


def linux_wake(interface, runner=subprocess.run):
    """`Wake-on: g` according to ethtool: True / False; None if ethtool is missing or refuses (it often needs root)."""
    try:
        r = runner(["ethtool", interface], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"^\s*Wake-on:\s*(\S+)", r.stdout.decode("utf-8", "replace"), re.M)
    return ("g" in m.group(1)) if m else None


def choose_adapter(adapters, local_ip=""):
    """The card to retain to wake this machine: the one carrying the address through which the other Lutin reached it,
    otherwise a wired card, otherwise the first."""
    if not adapters:
        return None
    return next((c for c in adapters if local_ip and c["ip"] == local_ip), None) or next(
        (c for c in adapters if c["filaire"]), adapters[0]
    )


def windows_fast_startup():
    """Is Windows "fast startup" on? (a machine shut down with it often does not wake over the network) True / False /
    None."""
    if os.name != "nt":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Power", 0, winreg.KEY_READ
        ) as key:
            return bool(winreg.QueryValueEx(key, "HiberbootEnabled")[0])
    except OSError:
        return None


def wake_state(local_ip="", cartes=None, en_docker=False, systeme_actuel=None, demarrage_rapide=None):
    """What this machine says of its ability to be woken remotely: {mac, carte, pret, avertissements}.

    `pret`: True (all in order), False (a setting is missing), None (cannot be checked from here).
    """
    s = systeme_actuel or system()
    if en_docker:
        return {
            "mac": "",
            "carte": "",
            "pret": None,
            "avertissements": [
                _t(
                    "Lutin tourne dans un conteneur : il ne voit pas la carte réseau de la machine hôte. Renseigne son adresse MAC à la main (« ip link » sur l'hôte) et active le Wake-on-LAN sur l'hôte."
                )
            ],
        }
    cartes = cartes if cartes is not None else network_adapters(systeme_actuel=s)
    adapter = choose_adapter(cartes, local_ip)
    if adapter is None:
        return {
            "mac": "",
            "carte": "",
            "pret": None,
            "avertissements": [
                _t("Aucune carte réseau physique active n'a été trouvée : l'adresse MAC est à saisir à la main.")
            ],
        }
    warnings = []
    ready = True
    if adapter["reveil"] is False:
        ready = False
        warnings.append(
            _t(
                "Le réveil par le réseau (Wake-on-LAN) est désactivé sur la carte « {} » : active-le dans les propriétés de la carte (Gestion de l'alimentation > « Autoriser ce périphérique à sortir l'ordinateur de veille » et « Magic packet ») et dans le BIOS."
            ).format(adapter["nom"])
            if s == "windows"
            else _t(
                "Le Wake-on-LAN est désactivé sur la carte « {} » : « sudo ethtool -s {} wol g » (à rendre permanent avec NetworkManager ou systemd-networkd), et activé dans le BIOS."
            ).format(adapter["nom"], adapter["nom"])
        )
    elif adapter["reveil"] is None:
        ready = None
        warnings.append(
            _t(
                "Impossible de vérifier d'ici que le Wake-on-LAN est activé sur la carte « {} » : vérifie-le dans ses propriétés et dans le BIOS."
            ).format(adapter["nom"])
        )
    if not adapter["filaire"]:
        ready = False if ready is not None else ready
        warnings.append(_t("Cette machine est en Wi-Fi : le réveil par le réseau marche rarement sans câble Ethernet."))
    if s == "windows":
        fast = windows_fast_startup() if demarrage_rapide is None else demarrage_rapide
        if fast:
            ready = False
            warnings.append(
                _t(
                    "Le « démarrage rapide » de Windows est actif : une machine éteinte avec lui ne se réveille souvent pas par le réseau. Désactive-le (Options d'alimentation > Choisir l'action des boutons d'alimentation)."
                )
            )
    return {"mac": adapter["mac"], "carte": adapter["nom"], "pret": ready, "avertissements": warnings}


# --------------------------------------------------------------------------- shutdown

SHUTDOWN_COMMANDS = {
    "windows": ["shutdown", "/s", "/t", "0"],
    "linux": ["systemctl", "poweroff"],
    "macos": ["osascript", "-e", 'tell application "System Events" to shut down'],
}
SHUTDOWN = {"minuteur": None, "quand": 0.0, "par": ""}
LOCK = threading.Lock()


def system():
    if os.name == "nt":
        return "windows"
    return "macos" if sys.platform == "darwin" else "linux"


def schedule_shutdown(
    requester, launcher=subprocess.run, timeout=SHUTDOWN_DELAY_S, systeme_actuel=None, journaliser=lambda t: None
):
    """Shut this machine down in `delai` seconds (cancellable). Returns the delay.

    Call only if the owner allowed it.
    """
    command = SHUTDOWN_COMMANDS.get(systeme_actuel or system())
    if not command:
        raise ValueError(_t("Système non pris en charge."))

    def power_off():
        journaliser(f"extinction lancée (demandée par {requester})")
        try:
            launcher(command, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            journaliser(f"extinction impossible : {e}")

    with LOCK:
        if SHUTDOWN["minuteur"] is not None:
            SHUTDOWN["minuteur"].cancel()
        t = threading.Timer(timeout, power_off)
        t.daemon = True
        SHUTDOWN.update(minuteur=t, quand=time.time() + timeout, par=requester)
        t.start()
    journaliser(f"extinction demandée par {requester} : dans {timeout} s")
    return timeout


def cancel_shutdown(log=lambda t: None):
    """Cancel a pending shutdown. True if something was cancelled."""
    with LOCK:
        t = SHUTDOWN["minuteur"]
        if t is None or not t.is_alive():
            return False
        t.cancel()
        SHUTDOWN.update(minuteur=None, quand=0.0, par="")
    log("extinction annulée")
    return True


def pending_shutdown():
    with LOCK:
        t = SHUTDOWN["minuteur"]
        if t is None or not t.is_alive():
            return None
        return {"dans_s": max(0, round(SHUTDOWN["quand"] - time.time())), "par": SHUTDOWN["par"]}


# --------------------------------------------------------------------------- automatic start


def lutin_command():
    """The program that starts Lutin: [python, -m, lutin] (the one running right now, hence the installed one)."""
    return [sys.executable, "-m", "lutin", "serve", "--no-browser"]


def unit_text(command=None):
    """The USER systemd unit (~/.config/systemd/user/lutin.service)."""
    command = command or lutin_command()
    return "[Unit]\nDescription=Lutin, assistant IA local\nAfter=network-online.target\n\n[Service]\nExecStart={}\nRestart=on-failure\nRestartSec=10\n\n[Install]\nWantedBy=default.target\n".format(
        " ".join(shlex.quote(c) for c in command)
    )


def unit_folder(home=None):
    return Path(home or Path.home()) / ".config" / "systemd" / "user"


def limits(current_system=None):
    """What automatic start can NOT do, told to the user."""
    s = current_system or system()
    if s == "windows":
        return _t(
            "Lutin démarre à l'ouverture de ta session Windows (pas comme service : un service n'a ni la carte graphique ni le bureau). Pour un PC qui doit démarrer sans personne, active l'auto-connexion Windows et, dans le BIOS, « redémarrer après une coupure de courant »."
        )
    if s == "linux":
        return _t(
            "Lutin démarre à l'ouverture de ta session. Pour qu'il démarre au démarrage de la machine sans ouvrir de session, lance une fois « sudo loginctl enable-linger $USER »."
        )
    return _t("Le démarrage automatique n'est pas pris en charge sur ce système.")


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def forbidden_during_tests():
    """Tests (LUTIN_TESTS=1, set by tests/context.py) may not modify the real registry: they must give a fake one.

    Prevents a dummy value from staying on the development machine.
    """
    if os.environ.get("LUTIN_TESTS") == "1":
        raise OSError("écriture du registre interdite pendant les tests : utilise un faux registre")


class WindowsRegistry:
    """The user's "Run" key (HKCU): the programs started when HIS session opens.

    No administrator right is needed, unlike a scheduled task "at session open", which Windows refuses ("Access denied")
    to an ordinary user. Replaceable by a fake in the tests.
    """

    def lire(self, name):
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
                return str(winreg.QueryValueEx(key, name)[0])
        except OSError:
            return ""

    def ecrire(self, name, value):
        forbidden_during_tests()
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def supprimer(self, name):
        forbidden_during_tests()
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except OSError:
            pass


def windows_command(command=None):
    """The command of the Run key: `pythonw.exe` (no console window) when it exists next to Python."""
    command = list(command or lutin_command())
    exe = Path(command[0])
    windowless = exe.with_name("pythonw.exe")
    if exe.name.lower() == "python.exe" and windowless.is_file():
        command[0] = str(windowless)
    return subprocess.list2cmdline(command)


def startup_state(launcher=subprocess.run, systeme_actuel=None, home=None, registre=None):
    """{installe, possible, limites}."""
    s = systeme_actuel or system()
    if s == "windows":
        installed = bool((registre or WindowsRegistry()).lire(TASK_NAME))
        # an old version may have created a scheduled task: it counts too (and is removed with the button)
        if not installed:
            try:
                installed = (
                    launcher(
                        ["schtasks", "/Query", "/TN", TASK_NAME],
                        capture_output=True,
                        timeout=15,
                        creationflags=NO_WINDOW,
                    ).returncode
                    == 0
                )
            except (OSError, subprocess.SubprocessError):
                installed = False
        return {"installe": installed, "possible": True, "limites": limits(s)}
    if s == "linux":
        return {"installe": (unit_folder(home) / UNIT_NAME).is_file(), "possible": True, "limites": limits(s)}
    return {"installe": False, "possible": False, "limites": limits(s)}


STARTUP_MEMO = {"t": 0.0, "v": None}


def startup_state_memo():
    """Like startup_state, kept for 30 s (on Windows it launches a program; the page asks for it every 8 s)."""
    if STARTUP_MEMO["v"] is None or time.monotonic() - STARTUP_MEMO["t"] > 30:
        STARTUP_MEMO.update(t=time.monotonic(), v=startup_state())
    return STARTUP_MEMO["v"]


def install_startup(launcher=subprocess.run, systeme_actuel=None, home=None, commande=None, registre=None):
    s = systeme_actuel or system()
    if s == "windows":
        # "zone" = the server AND the icon near the clock; "serve" alone ran without any icon
        commande = commande or [sys.executable, "-m", "lutin", "zone", "--no-browser"]
        try:
            (registre or WindowsRegistry()).ecrire(TASK_NAME, windows_command(commande))
        except OSError as e:
            raise ValueError(_t("Windows a refusé d'inscrire Lutin au démarrage de ta session : {}").format(e)) from e
        try:
            # an old scheduled task "Lutin" would start a SECOND Lutin at each session open
            launcher(
                ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
                capture_output=True,
                timeout=15,
                creationflags=NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    elif s == "linux":
        d = unit_folder(home)
        d.mkdir(parents=True, exist_ok=True)
        (d / UNIT_NAME).write_text(unit_text(commande), encoding="utf-8")
        for args in (["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", UNIT_NAME]):
            try:
                launcher(args, capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError) as e:
                raise ValueError(_t("systemd n'a pas répondu : {}").format(e)) from e
    else:
        raise ValueError(_t("Le démarrage automatique n'est pas pris en charge sur ce système."))
    STARTUP_MEMO["v"] = None
    return startup_state(launcher, s, home, registre)


def remove_startup(launcher=subprocess.run, systeme_actuel=None, home=None, registre=None):
    s = systeme_actuel or system()
    if s == "windows":
        (registre or WindowsRegistry()).supprimer(TASK_NAME)
        try:
            # the old scheduled task, if there is one
            launcher(
                ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
                capture_output=True,
                timeout=15,
                creationflags=NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    elif s == "linux":
        try:
            launcher(["systemctl", "--user", "disable", UNIT_NAME], capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass
        (unit_folder(home) / UNIT_NAME).unlink(missing_ok=True)
    STARTUP_MEMO["v"] = None
    return startup_state(launcher, s, home, registre)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, SHUTDOWN, STARTUP_MEMO, initial=True)
