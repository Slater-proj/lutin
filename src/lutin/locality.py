"""Where a destination is: the one answer to « does this leave the machine? » (ADR 0048).

Four functions of 2.2 answered it differently. They now ask this module, which knows four places:

- `THIS_MACHINE`: a loopback address, or, in Docker, a container of the same installation (see `CONTAINER_NAMES`);
- `PAIRED_MACHINE`: a machine the person paired with this one. Only the registry of machines can say it, so the caller
  does (`gate`), never an address;
- `LOCAL_NETWORK`: a private, link-local or shared address (Tailscale), or a name whose every address is one;
- `INTERNET`: everything else, a name that cannot be resolved included: when in doubt, it leaves.

This module imports nothing of Lutin but the standard library: the engines and the offline mode read it.
"""

import ipaddress
import os
import re
import socket
from urllib.parse import urlsplit

THIS_MACHINE = "this_machine"
PAIRED_MACHINE = "paired_machine"
LOCAL_NETWORK = "local_network"
INTERNET = "internet"
# From the nearest to the farthest: a request may be answered nearer than asked, never farther without being told.
PLACES = (THIS_MACHINE, PAIRED_MACHINE, LOCAL_NETWORK, INTERNET)

# The local network, written out: `is_private` also says yes to ranges that belong to nobody's house (documentation,
# benchmarks). 100.64.0.0/10 is shared address space: Tailscale and carrier NAT, a network the user set up.
_LOCAL_NETWORKS = [
    ipaddress.ip_network(text)
    for text in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "100.64.0.0/10",
        "fc00::/7",
        "fe80::/10",
    )
]
_LOOPBACK_NAMES = {"localhost"}
# In Docker, the engines of the installation answer in containers beside Lutin's. These are the service names of Lutin's
# own Compose files and Docker's name for the host. Another name is given with LUTIN_LOCAL_HOSTS (separated by commas):
# a name on a Docker network cannot be told from a machine of the house, so it is said, never guessed.
CONTAINER_NAMES = frozenset({"ollama", "llamacpp", "host.docker.internal"})


def farther(place, than):
    """True when `place` is farther from the person than `than`."""
    return PLACES.index(place) > PLACES.index(than)


def host_of(address):
    """The host of a URL or of a bare host name, lower case, without port, brackets or credentials; '' for none."""
    text = str(address or "").strip()
    if _ip(text.strip("[]").split("%")[0]) is not None:  # a bare address: the colons of an IPv6 are not a port
        return text.strip("[]").split("%")[0].lower()
    try:
        host = urlsplit(text if re.match(r"^[a-z][a-z0-9+.\-]*://", text, re.I) else "//" + text).hostname
    except ValueError:
        return ""
    return (host or "").split("%")[0].lower()


def _ip(text):
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return None
    return ip.ipv4_mapped if ip.version == 6 and ip.ipv4_mapped else ip


def of_ip(text):
    """The place of an IP address given as text, or None when it is not one."""
    ip = _ip(str(text).split("%")[0])
    if ip is None:
        return None
    if ip.is_loopback:
        return THIS_MACHINE
    return LOCAL_NETWORK if any(ip in network for network in _LOCAL_NETWORKS) else INTERNET


def _containers(env):
    if not env.get("LUTIN_DOCKER"):
        return frozenset()
    added = {name.strip().lower() for name in env.get("LUTIN_LOCAL_HOSTS", "").split(",") if name.strip()}
    return CONTAINER_NAMES | added


def is_loopback(address):
    """Is it this very system (127.0.0.1, localhost, ::1), and not a container beside it?"""
    host = host_of(address)
    return host in _LOOPBACK_NAMES or of_ip(host) == THIS_MACHINE


def is_this_machine(address, env=None):
    """Does the address designate this machine? Never asks the name server, so it costs nothing."""
    return is_loopback(address) or host_of(address) in _containers(os.environ if env is None else env)


def _resolve(host):
    return {info[4][0] for info in socket.getaddrinfo(host, None)}


def of(address, env=None, resolve=None):
    """The place of a URL or a host: THIS_MACHINE, LOCAL_NETWORK or INTERNET.

    A name is resolved, and is as far as its farthest address: a name that gives one public address is on the Internet."""
    host = host_of(address)
    if is_this_machine(address, env):
        return THIS_MACHINE
    if not host:
        return INTERNET
    known = of_ip(host)
    if known is not None:
        return known
    try:
        found = (resolve or _resolve)(host)
    except (OSError, UnicodeError):  # unknown, or not a name at all
        return INTERNET
    places = [of_ip(ip) or INTERNET for ip in found]
    if not places:
        return INTERNET
    # a name of the network that leads here (this machine's own name) stays a name of the network: nothing says it will
    # lead here tomorrow
    return max([*places, LOCAL_NETWORK], key=PLACES.index)
