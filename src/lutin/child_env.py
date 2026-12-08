"""The environment a child process receives (V2 F-7, SECURITY-006, SECURITY-011, ADR 0033).

A command the model runs, an MCP server the person configured and the syntax check of a page start programs that
Lutin did not write. They get a minimal environment built here, never Lutin's own: no `LUTIN_*` variable, no token or
key Lutin happens to hold, no `PYTHONPATH` of Lutin's install. What is kept is what a program needs to find itself and
behave as it does in a terminal: the search path, the home and temporary folders, the system folders on Windows, the
language and time zone, the terminal type, certificate bundles, and a proxy address when it carries no password.
Values the caller gives (the access keys the person set for an MCP server) are added last and win.

Kept out on purpose: the SSH agent socket (`SSH_AUTH_SOCK`, it lets a child sign as the person), editor and CI
variables, every `*_TOKEN`, `*_KEY`, `*_SECRET`, `*_PASSWORD` the person exported, and Lutin's own variables.
"""

import os
import re
from urllib.parse import urlsplit

from . import secret_detector

# Names passed on every system (compared without case on Windows).
COMMON = {
    "PATH",
    "TEMP",
    "TMP",
    "TZ",
    "LANG",
    "LANGUAGE",
    "TERM",
    "COLORTERM",
    "NO_COLOR",
    # how Python and Node read and write text (no secret, and without them the output can change)
    "PYTHONUTF8",
    "PYTHONIOENCODING",
    # certificate bundles (behind a company proxy, without them pip, git and npm fail on TLS)
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS",
    "GIT_SSL_CAINFO",
}

WINDOWS = {
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "PSMODULEPATH",
    "OS",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "USERNAME",
    "USERDOMAIN",
    "COMPUTERNAME",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "ALLUSERSPROFILE",
    "PUBLIC",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMW6432",
    "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)",
    "COMMONPROGRAMW6432",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER",
    "PROCESSOR_LEVEL",
    "PROCESSOR_REVISION",
    "HOME",
}

POSIX = {
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TMPDIR",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
}

# Where the person's tool chains live: folders, no secret. Without them `java`, `go` or `cargo` behave differently.
TOOL_HOMES = {
    "JAVA_HOME",
    "GOPATH",
    "GOROOT",
    "GOMODCACHE",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "DOTNET_ROOT",
    "NVM_HOME",
    "NVM_DIR",
    "NVM_SYMLINK",
    "PNPM_HOME",
    "VOLTA_HOME",
    "BUN_INSTALL",
    "ANDROID_HOME",
    "MAVEN_HOME",
    "GRADLE_USER_HOME",
}

# Proxy addresses: passed only when they carry no user name or password.
PROXIES = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "FTP_PROXY"}

# The settings of the package managers an MCP server or a command runs through (a company mirror, a cache folder):
# passed unless the name says it is a credential or the value is an address with a password.
TOOL_SETTINGS = ("UV_", "NPM_CONFIG_", "PIP_", "PIPX_", "YARN_", "PNPM_")
_CREDENTIAL_NAME = re.compile(r"AUTH|TOKEN|PASSWORD|PASSWD|SECRET|KEY|CREDENTIAL|_PAT$|COOKIE|SESSION", re.I)

_LOCALE = re.compile(r"^LC_[A-Z]+$")


def _kept(name, value, windows):
    key = name.upper() if windows else name
    if key.startswith("LUTIN_"):
        return False
    if key in COMMON or key in TOOL_HOMES or key in (WINDOWS if windows else POSIX):
        return True
    if name.upper() in PROXIES:
        return _proxy_without_password(value)
    if key.startswith(TOOL_SETTINGS):
        # SECURITY-011: a setting whose value has the shape of a key (an `npm` token put in a registry setting) stays
        return (
            not _CREDENTIAL_NAME.search(key) and _proxy_without_password(value) and not secret_detector.contains(value)
        )
    return bool(_LOCALE.match(key))


def _proxy_without_password(value):
    """True for a proxy address that holds no credentials (NO_PROXY, a list of hosts, has none either)."""
    if "@" not in value:
        return True
    try:
        parts = urlsplit(value if "://" in value else "http://" + value)
    except ValueError:
        return False
    return not (parts.username or parts.password)


def minimal(given=None, path_first=(), parent=None, windows=None):
    """The environment for a child: the kept part of `parent` (Lutin's environment by default), then `given`.

    `path_first` are folders put before the search path (Node.js installed by Lutin, for npx). `windows` is for tests
    of the other system's rule; by default the current system's.
    """
    windows = (os.name == "nt") if windows is None else windows
    parent = os.environ if parent is None else parent
    env = {name: value for name, value in parent.items() if _kept(name, value, windows)}
    if path_first:
        path_name = next((n for n in env if (n.upper() if windows else n) == "PATH"), "PATH")
        env[path_name] = os.pathsep.join(
            [str(d) for d in path_first] + ([env[path_name]] if env.get(path_name) else [])
        )
    for name, value in (given or {}).items():
        name = str(name)
        if windows:
            # one name per variable: Windows reads them without case, a second spelling would be undefined
            for existing in [n for n in env if n.upper() == name.upper()]:
                del env[existing]
        env[name] = str(value)
    return env
