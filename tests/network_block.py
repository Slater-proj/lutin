"""A network that does not exist, for the tests that prove « nothing leaves » (V2 SECURITY-007).

`NetworkBlock` is independent of Lutin's own offline net (`offline.install_net`): it patches the socket layer itself, so a
feature that forgot to ask the offline mode is still seen. Every attempt to reach an address that is not this machine is
recorded in `attempts` (as `(function, host)`) and refused with `Blocked`; this machine (`127.*`, `::1`, `localhost`) passes
through, because the fake services of the tests live there. A test says « nothing left » with `assertEqual(block.attempts, [])`
and proves the block sees something with a positive control (the same call, online, must show up in `attempts`).
"""

import socket
from unittest import mock

LOCAL_NAMES = {"localhost", "127.0.0.1", "::1", ""}


class Blocked(OSError):
    """What the blocked network answers: the connection cannot be made."""


def is_local(host):
    host = str(host or "").strip("[]").lower()
    return host in LOCAL_NAMES or host.startswith("127.")


class NetworkBlock:
    def __init__(self):
        self.attempts = []
        self._patches = []

    def _address(self, address):
        return address[0] if isinstance(address, tuple) else str(address)

    def __enter__(self):
        real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
        real_create, real_sendto = socket.create_connection, socket.socket.sendto
        real_resolve, real_by_name = socket.getaddrinfo, socket.gethostbyname

        def refuse(kind, host):
            self.attempts.append((kind, str(host)))
            raise Blocked(f"network blocked by the test: {kind} {host}")

        def connect(sock, address, *a, **k):
            return (
                real_connect(sock, address, *a, **k)
                if is_local(self._address(address))
                else refuse("connect", self._address(address))
            )

        def connect_ex(sock, address, *a, **k):
            return (
                real_connect_ex(sock, address, *a, **k)
                if is_local(self._address(address))
                else refuse("connect_ex", self._address(address))
            )

        def sendto(sock, data, *args):
            address = args[-1]
            return (
                real_sendto(sock, data, *args)
                if is_local(self._address(address))
                else refuse("sendto", self._address(address))
            )

        def create_connection(address, *a, **k):
            return (
                real_create(address, *a, **k)
                if is_local(self._address(address))
                else refuse("create_connection", self._address(address))
            )

        def getaddrinfo(host, *a, **k):
            return real_resolve(host, *a, **k) if is_local(host) else refuse("getaddrinfo", host)

        def gethostbyname(host):
            return real_by_name(host) if is_local(host) else refuse("gethostbyname", host)

        for target, name, replacement in (
            (socket.socket, "connect", connect),
            (socket.socket, "connect_ex", connect_ex),
            (socket.socket, "sendto", sendto),
            (socket, "create_connection", create_connection),
            (socket, "getaddrinfo", getaddrinfo),
            (socket, "gethostbyname", gethostbyname),
        ):
            patch = mock.patch.object(target, name, replacement)
            patch.start()
            self._patches.append(patch)
        return self

    def __exit__(self, *_):
        for patch in reversed(self._patches):
            patch.stop()
        self._patches.clear()
        return False
