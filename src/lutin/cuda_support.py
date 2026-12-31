"""Which builds for CUDA the NVIDIA card of this machine can run.

The engines publish their programs for one or several versions of CUDA, and drop the old ones when they move on. A name
written in Lutin would stop matching that day, so the choice is made from what is published and from what the driver
says: the version it accepts is in the header of `nvidia-smi`, and the generation of the card in `compute_cap`.
"""

import re
import shutil

from . import hardware

# CUDA 13 no longer runs on the cards before the RTX 20 and GTX 16 series (compute capability under 7.5).
OLDEST_CARD = {13: 7.5}
USUAL = 12  # works with every driver Lutin meets: taken first as long as it is published


def parse_driver(text):
    """The version of CUDA the driver accepts, as (13, 0), from the header of `nvidia-smi`; None when it is not said."""
    found = re.search(r"CUDA(?:\s+\w+)?\s+Version\s*:\s*(\d+)\.(\d+)", text or "")
    return (int(found.group(1)), int(found.group(2))) if found else None


def parse_cards(text):
    """The compute capability of the oldest card (`nvidia-smi --query-gpu=compute_cap`), or None."""
    levels = [float(line) for line in re.findall(r"^\s*(\d+\.\d+)\s*$", text or "", re.MULTILINE)]
    return min(levels) if levels else None


def read(launcher=hardware.launch):
    """{driver: (major, minor) | None, card: float | None} for this machine."""
    if not shutil.which("nvidia-smi"):
        return {"driver": None, "card": None}
    return {
        "driver": parse_driver(launcher(["nvidia-smi"])),
        "card": parse_cards(launcher(["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"])),
    }


def accepts(major, facts):
    """Can a program built for CUDA `major` run here? Up to version 12, always tried, as before; above, only when the
    driver says so and the card is not one that this version dropped."""
    if major <= USUAL:
        return True
    driver, card = facts.get("driver"), facts.get("card")
    if driver is None or driver[0] < major:
        return False
    oldest = max((level for version, level in OLDEST_CARD.items() if version <= major), default=0)
    return card is None or card >= oldest


def order(majors, facts):
    """The versions of `majors` that run here, the one to take first in front: 12, then the nearest above, then the
    older ones."""
    usable = {major for major in majors if accepts(major, facts)}
    return sorted(usable, key=lambda major: (major < USUAL, abs(major - USUAL)))
