"""One connection for every thread (store.LOCK): the readers V2 added to each request take the lock too.

Since P-1 and P-4 the system message of a turn reads the store (the project, the memory core, the version of the
schema), and two turns build theirs at the same time (ADR 0015). A query on the shared connection outside the lock
fails at random with « bad parameter or other API misuse » (the CI saw it on 2026-12-05). What is fixed here: readers and
a writer working together for a while raise nothing and read what was written.
"""

import threading
import time
import unittest

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import events, memory_core, memory_store, projects, schema_migrations, storage, traces  # noqa: E402

SECONDS = 1.5
SEQ = iter(range(1, 10**9))


def trace():
    """One event of a turn, as the journal keeps it (M-2)."""
    seq = next(SEQ)
    return events.Envelope(
        id=f"0000000a-{seq}",
        type="texte",
        version=1,
        time="2026-11-01T10:00:00.000",
        conversation="0000000a",
        seq=seq,
        payload={"texte": "Bonjour"},
    )


class Together(P.Base):
    def test_readers_and_a_writer_at_once_raise_nothing(self):
        self.add_site()
        errors, written = [], []
        stop = time.monotonic() + SECONDS

        def read():
            try:
                while time.monotonic() < stop:
                    memory_core.user_block(storage.read_memory("MEMOIRE.md"), 4096)
                    memory_core.project_block("site", 4096)
                    memory_store.search("note écrite", None, 5)
                    projects.get("site")
                    projects.of_conversation_id("0000000a")
                    schema_migrations.version()
                    schema_migrations.describe()
                    traces.record(trace(), {"traces": "metadonnees"})
                    traces.flush()  # its own thread in Lutin: reads the schema version before writing
                    for memory in memory_store.listing("user")[-3:]:
                        memory_store.history(memory["id"])
            except Exception as error:  # noqa: BLE001  (reported by the main thread)
                errors.append(error)

        def write():
            try:
                n = 0
                while time.monotonic() < stop:
                    written.append(memory_store.add(f"Note écrite {n}", author="user", source="test")["id"])
                    n += 1
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        threads = [threading.Thread(target=read) for _ in range(4)] + [threading.Thread(target=write)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(errors, [])
        self.assertGreater(len(written), 0)
        self.assertEqual(len(memory_store.listing("user")), len(written), "every note written is read back")


if __name__ == "__main__":
    unittest.main()
