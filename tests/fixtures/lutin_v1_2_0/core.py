"""What the 1.2.0 store reads of `core`: the data folder (set by the test) and the log."""

DATA = None
LOGGED = []


def log_event(text):
    LOGGED.append(text)
