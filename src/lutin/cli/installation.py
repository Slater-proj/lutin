"""The installation a command works on: its folders and settings, and a client for the Lutin that runs."""

import sys

from .. import client, config
from ..i18n import t as _t


def context():
    d = config.folders()
    return d, config.load(d)


def ready_client():
    d, _ = context()
    c = client.LocalClient(d["donnees"])
    if not c.disponible():
        print(
            _t("Lutin ne tourne pas. Lance « lutin serve » (ou « lutin ») dans une autre fenêtre, puis recommence."),
            file=sys.stderr,
        )
        return None
    return c
