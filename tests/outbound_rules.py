"""What the tests of the outbound gate share: the rules of a project and a log folder, given for the length of a test.

`allowing(test, "", internet=True)` lets what belongs to no project reach the Internet, and sends the log to a temporary
folder: a test never writes in the data folder of the machine that runs it."""

import tempfile
from pathlib import Path
from unittest import mock

from lutin import locality, outbound_log, outbound_policy


def _no_name_server(host):
    raise OSError(f"{host}: no name server in a test")  # a name nobody knows is on the Internet


def allowing(test, *projects, internet=False, local_network=False):
    """These projects let that leave, every other one nothing, until the end of `test`. Returns the folder of the log."""
    folder = Path(tempfile.mkdtemp(prefix="lutin-outbound-"))
    entry = {"internet": internet, "local_network": local_network}
    for patch in (
        mock.patch.object(outbound_policy, "_stored", lambda: {project: dict(entry) for project in projects}),
        mock.patch.object(outbound_log, "folder", lambda: folder),
        mock.patch.object(locality, "_resolve", _no_name_server),
    ):
        patch.start()
        test.addCleanup(patch.stop)
    return folder
