"""The tightest moment of the memory while something runs (3.0, E.5).

A model that answers may still leave the machine with nothing free for a moment: that is when Windows moves the card's
memory into the PC's, or closes a program. A measure therefore keeps the least memory that was free while it ran, of the PC
and of the graphics card, read once a second. Only NVIDIA cards say theirs."""

import threading

from . import health

EVERY_S = 1.0


class Watch:
    """`with Watch() as seen: …` then `seen.result()`: `{"ram_libre", "vram_libre"}`, the least free bytes seen (None:
    unknown). The reading never fails the work it watches."""

    def __init__(self, ram=None, card=None, every=EVERY_S):
        self._ram = ram or health.system_memory
        self._card = card or health.video_memory
        self._every = every
        self._stop = threading.Event()
        self._least = {"ram_libre": None, "vram_libre": None}
        self._thread = threading.Thread(target=self._read, daemon=True, name="memory-peak")

    def _look(self):
        for name, source in (("ram_libre", self._ram), ("vram_libre", self._card)):
            try:
                free = (source() or {}).get("libre")
            except Exception:  # noqa: BLE001 — a silent card is not a failed measure
                free = None
            if free is not None:
                self._least[name] = free if self._least[name] is None else min(self._least[name], free)

    def _read(self):
        while True:
            self._look()
            if self._stop.wait(self._every):
                return

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *failure):
        self._stop.set()
        self._thread.join(10)

    def result(self):
        return dict(self._least)
