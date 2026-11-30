"""The installation a command works on: its folders and settings, and a client for the Lutin that runs."""

import sys

from .. import client, config
from ..i18n import t as _t


def context():
    """Return (folders, settings) of the installation the command works on."""
    folders = config.folders()
    return folders, config.load(folders)


def ready_client():
    """Return a client for the running Lutin, or None (with a message on stderr) when it is not running."""
    folders, _ = context()
    local_client = client.LocalClient(folders["donnees"])
    if not local_client.is_available():
        print(
            _t("Lutin ne tourne pas. Lance « lutin serve » (ou « lutin ») dans une autre fenêtre, puis recommence."),
            file=sys.stderr,
        )
        return None
    return local_client
