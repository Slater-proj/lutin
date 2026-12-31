"""The server behind the console: started apart so that its lines do not cross the screen, stopped with it.

It is the same `lutin serve` under the same supervisor; only its output goes to a file (`console-serveur.log`, in the folder of the
logs) and Ctrl+C no longer reaches it: in the console this key stops an answer.
"""

import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

STOP_S = 15  # time left to the server to stop its engines and close its database


class Host:
    def __init__(self, folders, browser=False):
        self.log = Path(folders["donnees"]) / "console-serveur.log"
        self.browser, self.child, self.thread, self.said, self.over = browser, None, None, [], False

    def start(self):
        from ..cli.serve import supervise

        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.log.write_text("", encoding="utf-8")  # of this start only
        self.thread = threading.Thread(
            target=lambda: (supervise(self._run, writer=self.said.append), setattr(self, "over", True)),
            daemon=True,
            name="console-serveur",
        )
        self.thread.start()

    def _run(self, first_time):
        if self.over:
            return 0
        command = [sys.executable, "-m", "lutin", "serve", "--no-supervisor"]
        if not (self.browser and first_time):
            command.append("--no-browser")
        apart = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        )
        with open(self.log, "ab") as output:
            self.child = subprocess.Popen(
                command,
                env=dict(os.environ, LUTIN_SUPERVISE="1", PYTHONUTF8="1"),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                **apart,
            )
            code = self.child.wait()
        return 0 if self.over else code

    def alive(self):
        return bool(self.thread and self.thread.is_alive())

    def last_lines(self, count=6):
        """The end of what the server wrote, to say why it did not start."""
        try:
            lines = self.log.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        return [line for line in lines + self.said if line.strip()][-count:]

    def stop(self):
        """Asks the server to end as Ctrl+C does (the engines stopped, the database closed), then makes sure."""
        self.over = True
        child = self.child
        if child is None or child.poll() is not None:
            return
        try:
            child.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM)
            child.wait(STOP_S)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            child.kill()
