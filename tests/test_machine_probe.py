"""The machine probe (lutin.machine_probe, 3.0 E.2) on recorded outputs: the cards with their link, the width and the speed
of the memory, the kind of the disk of the models, what is left to the other programs, and the direct read of a disk.
Nothing is asked of the machine that runs the tests."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import hardware, machine_probe as probe

GIB = 1 << 30

SMI = """NVIDIA GeForce RTX 4090, 24564, 22310, 4, 16, 581.29
Quadro P1000, 4096, 3161, 3, 16, 581.29
NVIDIA H100, 80 GB, 81559, [N/A], [N/A], [N/A], [N/A]
broken line
"""
DESKTOP = {
    "memory": [
        {"speed": 5600, "width": 64, "slot": "P0 CHANNEL A DIMM 1"},
        {"speed": 5600, "width": 64, "slot": "P0 CHANNEL B DIMM 1"},
    ],
    "disks": [{"id": "0", "media": "SSD", "bus": "NVMe"}, {"id": "1", "media": "HDD", "bus": "SATA"}],
    "parts": [{"letter": "C", "disk": "0"}, {"letter": "D", "disk": "1"}, {"letter": "E", "disk": "7"}],
}
DMIDECODE = """# dmidecode 3.3
Handle 0x0040, DMI type 17, 92 bytes
Memory Device
	Data Width: 64 bits
	Size: 16 GB
	Locator: DIMM_A2
	Bank Locator: P0 CHANNEL A
	Speed: 3600 MT/s
	Configured Memory Speed: 3200 MT/s

Handle 0x0041, DMI type 17, 92 bytes
Memory Device
	Data Width: 64 bits
	Size: 16 GB
	Locator: DIMM_B2
	Bank Locator: P0 CHANNEL B
	Configured Memory Speed: 3200 MT/s

Handle 0x0042, DMI type 17, 92 bytes
Memory Device
	Size: No Module Installed
	Configured Memory Speed: Unknown
"""


def profile(system="windows", gpus=()):
    return hardware.Profile(systeme=system, ram_go=32.0, ram_libre_go=20.0, gpus=list(gpus))


def machine(vram=0, ram=32 * GIB, disk=1000 * GIB, integrated=False):
    cards = [{"vram_total": vram, "integrated": integrated}] if vram else []
    return {"cards": cards, "memory": {"total": ram}, "disk": {"total": disk}}


class Cards(unittest.TestCase):
    def test_nvidia(self):
        cards = probe.parse_nvidia(SMI)
        self.assertEqual(
            [card["name"] for card in cards], ["NVIDIA GeForce RTX 4090", "Quadro P1000", "NVIDIA H100, 80 GB"]
        )
        self.assertEqual(cards[0]["vram_total"], 24564 << 20)
        self.assertEqual(cards[1]["vram_free"], 3161 << 20)
        self.assertAlmostEqual(cards[0]["link_speed"] / 1e9, 25.2, delta=0.1)
        self.assertEqual((cards[2]["vram_free"], cards[2]["link_speed"]), (None, None), "[N/A] is not a figure")
        self.assertEqual([card["driver"] for card in cards], ["581.29", "581.29", ""])
        self.assertEqual(probe.parse_nvidia(""), [])

    def test_the_cards_the_linux_kernel_shows(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        shown = {
            "card0": {"vendor": "0x1002", "mem_info_vram_total": 24 * GIB, "mem_info_vram_used": GIB},
            "card1": {"vendor": "0x8086"},
            "card2": {"vendor": "0x10de"},  # nvidia-smi tells more about it
            "card0-HDMI-A-1": {"vendor": "0x1002"},
        }
        shown["card0"].update(max_link_speed="16.0 GT/s PCIe", max_link_width="16")
        for name, files in shown.items():
            (root / name / "device").mkdir(parents=True)
            for file, value in files.items():
                (root / name / "device" / file).write_text(f"{value}\n")
        cards = probe.read_sysfs_cards(root)
        self.assertEqual([card["vendor"] for card in cards], ["amd", "intel"])
        self.assertEqual((cards[0]["vram_free"], cards[0]["integrated"]), (23 * GIB, False))
        self.assertEqual(cards[0]["link_speed"], probe.pcie_speed(4, 16))
        self.assertTrue(cards[1]["integrated"], "no memory of its own")
        self.assertEqual(probe.read_sysfs_cards(root / "nothing"), [])


class Memory(unittest.TestCase):
    def test_the_width_of_the_memory(self):
        def speed(*modules):
            return probe.memory_speed([{"speed": 3200, "width": width, "slot": slot} for width, slot in modules])

        one, two = round(3200e6 * 8), round(3200e6 * 16)
        self.assertEqual(speed((64, "DIMM1")), one)
        self.assertEqual(speed((64, "DIMM1"), (64, "DIMM2")), two)
        self.assertEqual(speed(*[(64, f"DIMM{n}") for n in range(4)]), two, "four modules, still two channels")
        self.assertEqual(speed((64, "ChannelA-DIMM0"), (64, "ChannelA-DIMM1")), one, "both on the same channel")
        self.assertEqual(speed(*[(64, f"P0 CHANNEL {c}") for c in "ABCDEFGH"]), one * 8, "a server names its channels")
        self.assertEqual(speed(*[(16, "") for _ in range(8)]), two, "the soldered memory of a laptop")
        self.assertIsNone(speed())
        self.assertIsNone(probe.memory_speed([{"speed": None, "width": 64}]))

    def test_the_slowest_module_gives_the_pace(self):
        modules = [{"speed": 3200, "width": 64}, {"speed": 2666, "width": 64}]
        self.assertEqual(probe.memory_speed(modules), round(2666e6 * 16))

    def test_dmidecode(self):
        modules = probe.parse_dmidecode(DMIDECODE)
        self.assertEqual([module["speed"] for module in modules], [3200, 3200], "the speed in use; no empty slot")
        self.assertEqual(probe.memory_speed(modules), 51_200_000_000)
        self.assertEqual(probe.parse_dmidecode("/dev/mem: Permission denied"), [])

    def test_what_linux_lets_programs_reserve(self):
        text = "MemTotal: 100 kB\nCommitLimit:   1000 kB\nCommitted_AS:   400 kB\n"
        self.assertEqual(probe.parse_commit(text), (1000 * 1024, 600 * 1024))
        self.assertEqual(probe.parse_commit("MemTotal: 100 kB"), (None, None))


class Windows(unittest.TestCase):
    def test_the_script(self):
        letters, speed = probe.parse_windows(json.dumps(DESKTOP))
        self.assertEqual(letters, {"C": "nvme", "D": "hdd", "E": "unknown"})
        self.assertEqual(speed, 89_600_000_000)

    def test_a_list_of_one_item_and_outputs_that_are_not_one(self):
        alone = {"memory": DESKTOP["memory"][0], "disks": DESKTOP["disks"][0], "parts": DESKTOP["parts"][0]}
        self.assertEqual(probe.parse_windows(json.dumps(alone)), ({"C": "nvme"}, 44_800_000_000))
        for text in ("", "Access denied", "[]", "null", '{"memory": null, "disks": 3, "parts": ["x"]}'):
            self.assertEqual(probe.parse_windows(text), ({}, None), text)

    def test_the_kind_of_a_disk(self):
        for media, bus, kind in (
            ("SSD", "NVMe", "nvme"),
            ("4", "17", "nvme"),
            ("SSD", "SATA", "ssd"),
            ("HDD", "SATA", "hdd"),
            ("Unspecified", "RAID", "unknown"),
        ):
            self.assertEqual(probe._disk_kind(media, bus), kind)


class Whole(unittest.TestCase):
    """`probe` put together, every reading of the machine replaced."""

    def setUp(self):
        probe._fixed.clear()
        probe._reads.clear()
        self.addCleanup(probe._fixed.clear)
        self.addCleanup(probe._reads.clear)
        self.asked = []
        memory = {"total": 32 * GIB, "free": 20 * GIB, "commit_limit": 40 * GIB, "commit_free": 25 * GIB}
        for name, value in (
            ("read_memory", lambda *_: dict(memory)),
            ("_nvml_memory_speeds", lambda: [1008_000_000_000]),
            (
                "disk_of",
                lambda path, system, letters: {"path": str(path), "kind": letters.get("C"), "total": 1, "free": 1},
            ),
        ):
            patch = mock.patch.object(probe, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(probe.shutil, "which", lambda name: name)
        patch.start()
        self.addCleanup(patch.stop)

    def launcher(self, command, timeout=8):
        self.asked.append(command[0])
        return SMI.splitlines()[0] if command[0] == "nvidia-smi" else json.dumps(DESKTOP)

    def test_a_desktop_with_a_card_and_a_graphics_part(self):
        gpus = [
            hardware.Gpu("NVIDIA GeForce RTX 4090", "nvidia", 24.0, 21.8, "nvidia-smi"),
            hardware.Gpu("Intel(R) UHD Graphics 770", "intel", 1.0, 0.0, "registre"),
        ]
        facts = probe.probe("C:/models", profile(gpus=gpus), self.launcher)
        self.assertEqual(
            [(card["vendor"], card["integrated"]) for card in facts["cards"]], [("nvidia", False), ("intel", True)]
        )
        self.assertEqual(facts["cards"][0]["memory_speed"], 1008_000_000_000)
        self.assertEqual((facts["memory"]["speed"], facts["disk"]["kind"]), (89_600_000_000, "nvme"))
        self.assertTrue(facts["silent_overflow"], "NVIDIA on Windows moves to the memory what overflows")
        self.assertFalse(facts["unified"])
        probe.probe("C:/models", profile(gpus=gpus), self.launcher)
        self.assertEqual(self.asked, ["powershell", "nvidia-smi", "nvidia-smi"], "the slow script runs once")

    def test_a_card_declared_by_hand_replaces_the_detection(self):
        gpus = hardware.parse_declared_gpu("Radeon RX 7900=20:amd")
        facts = probe.probe("C:/models", profile(gpus=gpus), self.launcher)
        self.assertEqual(
            [(card["name"], card["vram_total"]) for card in facts["cards"]], [("Radeon RX 7900", 20 * GIB)]
        )

    def test_the_machine_of_the_screenshots_asks_nothing(self):
        with mock.patch.dict(os.environ, {"LUTIN_DEMO": "1"}):
            facts = probe.probe("C:/models", hardware.demo_profile(), self.launcher)
        self.assertEqual((self.asked, facts["cards"][0]["vram_total"]), ([], 12 * GIB))


class Reserve(unittest.TestCase):
    def test_by_use_and_by_size(self):
        large = machine(vram=24 * GIB, ram=64 * GIB)
        self.assertEqual(probe.reserve(large, "nothing"), {"vram": GIB // 2, "ram": 4 * GIB, "disk": 5 * GIB})
        self.assertEqual(probe.reserve(large, "games"), {"vram": 4 * GIB, "ram": 16 * GIB, "disk": 20 * GIB})
        self.assertEqual(probe.reserve(large, "no such use"), probe.reserve(large, "office"))
        for use in probe.USES:
            kept = probe.reserve(machine(vram=4 * GIB, ram=8 * GIB, disk=100 * GIB), use)
            self.assertLessEqual(kept["vram"], 2 * GIB, use)
            self.assertLess(kept["ram"], 5 * GIB, use)

    def test_the_sliders_win(self):
        kept = probe.reserve(machine(vram=24 * GIB), "office", {"ram": 3 * GIB, "vram": 0, "disk": True})
        self.assertEqual((kept["ram"], kept["vram"], kept["disk"]), (3 * GIB, 0, 10 * GIB))
        self.assertEqual(
            probe.reserve(machine(), "office", {"ram": 500 * GIB})["ram"], 32 * GIB, "never past the memory"
        )

    def test_a_graphics_part_of_the_processor_has_no_memory_to_keep(self):
        self.assertEqual(probe.reserve(machine(vram=GIB, integrated=True))["vram"], 0)


class FakeDirect:
    """A file of the disk that answers at once and notes where it was read."""

    places = None

    def __init__(self, path):
        self.closed = False

    def read_into(self, buffer, offset):
        FakeDirect.places.append(offset)
        return len(buffer)

    def close(self):
        self.closed = True


class DirectRead(unittest.TestCase):
    def setUp(self):
        FakeDirect.places = []
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.addCleanup(probe._reads.clear)

    def file(self, name, size):
        with open(self.folder / name, "wb") as handle:
            handle.truncate(size)
        return self.folder / name

    def test_the_whole_file_is_read_before_a_place_comes_back(self):
        path = self.file("m.gguf", 13 * probe.READ_BLOCK + 5)
        self.assertGreater(probe.measure_read(path, 0.05, FakeDirect), 0)
        first = FakeDirect.places[:13]
        self.assertEqual(sorted(first), [number * probe.READ_BLOCK for number in range(13)])
        self.assertNotEqual(first, sorted(first), "not one after the other")

    def test_a_disk_that_refuses(self):
        path = self.file("m.gguf", probe.READ_BLOCK)
        self.assertIsNone(probe.measure_read(path, 0.05, mock.Mock(side_effect=OSError("no direct read"))))
        self.assertIsNone(probe.measure_read(self.file("small.gguf", 10), 0.05, FakeDirect))
        self.assertIsNone(probe.measure_read(self.folder / "nothing.gguf", 0.05, FakeDirect))

    @unittest.skipUnless(os.name == "nt", "the unbuffered read of Windows")
    def test_a_real_read_on_windows(self):
        content = os.urandom(probe.READ_BLOCK)
        (self.folder / "m.gguf").write_bytes(content * 2)
        self.assertGreater(probe.measure_read(self.folder / "m.gguf", 0.2), 0)
        import mmap

        file, buffer = probe._DirectFile(self.folder / "m.gguf"), mmap.mmap(-1, probe.READ_BLOCK)
        self.addCleanup(buffer.close)
        self.addCleanup(file.close)
        self.assertEqual(file.read_into(buffer, probe.READ_BLOCK), probe.READ_BLOCK)
        self.assertEqual(buffer[:], content)

    def test_the_largest_model_is_measured_and_the_figure_kept(self):
        self.file("a.gguf", probe.READ_LEAST)
        largest = self.file("b.gguf", probe.READ_LEAST + 1)
        self.file("notes.txt", probe.READ_LEAST + 2)
        self.assertEqual(probe.largest_file(self.folder), largest)
        with mock.patch.object(probe, "measure_read", lambda path, seconds: 3_000_000_000 if path == largest else None):
            self.assertEqual(probe.measure_disk(self.folder), 3_000_000_000)
        self.assertEqual(probe._reads, {str(self.folder): 3_000_000_000})
        self.assertIsNone(probe.measure_disk(self.folder / "nothing"))


if __name__ == "__main__":
    unittest.main()
