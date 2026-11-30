import unittest

import context  # noqa: F401
from lutin import hardware
from lutin.hardware import Disk, Gpu, Profile

NVIDIA_4090 = "NVIDIA GeForce RTX 4090, 24564, 23012\n"
NVIDIA_DEUX = "NVIDIA GeForce RTX 3060, 12288, 11000\nNVIDIA GeForce GTX 1050 Ti, 4096, 3900\n"
# Hybrid laptop: the screen is on the Intel chip, the compute on the NVIDIA one.
# WMI caps AdapterRAM at 4 GB (4293918720 = 4 GB - 1 MB).
WIN_AMD_16GO = (
    '{"registre":[{"nom":"AMD Radeon RX 7800 XT","octets":[0,0,0,0,4,0,0,0]}],'
    '"wmi":[{"nom":"AMD Radeon RX 7800 XT","adapter":4293918720},{"nom":"Microsoft Basic Render Driver","adapter":0}]}'
)
WIN_SANS_REGISTRE = '{"registre":null,"wmi":{"nom":"Intel(R) UHD Graphics 770","adapter":1073741824}}'
MEMINFO = "MemTotal:       32768000 kB\nMemFree:         1000000 kB\nMemAvailable:   20000000 kB\n"


class Detection(unittest.TestCase):
    def test_nvidia_smi_one_card(self):
        g = hardware.parse_nvidia_smi(NVIDIA_4090)
        self.assertEqual(len(g), 1)
        self.assertEqual(
            (g[0].nom, g[0].fabricant, g[0].vram_go, g[0].libre_go), ("NVIDIA GeForce RTX 4090", "nvidia", 24.0, 22.5)
        )

    def test_nvidia_smi_two_cards_and_name_with_comma(self):
        self.assertEqual([g.vram_go for g in hardware.parse_nvidia_smi(NVIDIA_DEUX)], [12.0, 4.0])
        g = hardware.parse_nvidia_smi("NVIDIA RTX A6000, Edition, 49140, 48000")
        self.assertEqual(g[0].nom, "NVIDIA RTX A6000, Edition")

    def test_nvidia_smi_empty_or_broken_output(self):
        for text in ("", None, "No devices were found", "a,b,c"):
            self.assertEqual(hardware.parse_nvidia_smi(text), [])

    def test_windows_prefers_the_registry_to_the_capped_wmi_field(self):
        g = hardware.parse_gpus_windows(WIN_AMD_16GO)
        self.assertEqual(len(g), 1, "le pilote d'affichage de base est ignoré")
        self.assertEqual((g[0].fabricant, g[0].vram_go, g[0].source), ("amd", 16.0, "registre"))

    def test_windows_without_registry_reports_the_cap(self):
        g = hardware.parse_gpus_windows(WIN_SANS_REGISTRE)
        self.assertEqual((g[0].fabricant, g[0].vram_go), ("intel", 1.0))
        self.assertIn("plafonné", g[0].source)

    def test_windows_unreadable_output(self):
        for text in ("", "pas du json", "[]", None):
            self.assertEqual(hardware.parse_gpus_windows(text), [])

    def test_meminfo(self):
        total, available = hardware.parse_meminfo(MEMINFO)
        self.assertAlmostEqual(total, 31.25, places=1)
        self.assertAlmostEqual(available, 19.07, places=1)
        self.assertEqual(hardware.parse_meminfo(""), (0.0, 0.0))

    def test_container_memory_limit_cgroup_v2_and_v1(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertEqual(hardware.container_limit(str(root)), (0.0, 0.0), "pas de fichiers : pas de limite")
            (root / "memory.max").write_text("max\n")
            self.assertEqual(hardware.container_limit(str(root)), (0.0, 0.0), "« max » : illimité")
            (root / "memory.max").write_text(str(10 * 1024**3) + "\n")
            (root / "memory.current").write_text(str(3 * 1024**3) + "\n")
            self.assertEqual(
                hardware.container_limit(str(root)), (10.0, 3.0), "cgroup v2 : 10 Go de limite, 3 Go utilisés"
            )
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "memory").mkdir()
            (root / "memory" / "memory.limit_in_bytes").write_text("9223372036854771712\n")
            (root / "memory" / "memory.usage_in_bytes").write_text("1\n")
            self.assertEqual(
                hardware.container_limit(str(root)), (0.0, 0.0), "cgroup v1 sans limite : un nombre énorme"
            )
            (root / "memory" / "memory.limit_in_bytes").write_text(str(8 * 1024**3))
            (root / "memory" / "memory.usage_in_bytes").write_text(str(2 * 1024**3))
            self.assertEqual(hardware.container_limit(str(root)), (8.0, 2.0))

    def test_container_cpu_limit_is_counted(self):
        import os
        import tempfile
        from pathlib import Path

        cpus = os.cpu_count() or 1
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertEqual(hardware.cpus_available(str(root)), cpus, "pas de fichier : tous les processeurs")
            (root / "cpu.max").write_text("max 100000\n")
            self.assertEqual(hardware.cpus_available(str(root)), cpus, "« max » : aucune limite")
            (root / "cpu.max").write_text("200000 100000\n")
            self.assertEqual(hardware.cpus_available(str(root)), min(cpus, 2), "cgroup v2 : 2 processeurs")
            (root / "cpu.max").write_text("150000 100000\n")
            self.assertEqual(hardware.cpus_available(str(root)), min(cpus, 2), "1,5 processeur : arrondi au-dessus")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "cpu").mkdir()
            (root / "cpu" / "cpu.cfs_quota_us").write_text("300000\n")
            (root / "cpu" / "cpu.cfs_period_us").write_text("100000\n")
            self.assertEqual(hardware.cpus_available(str(root)), min(cpus, 3), "cgroup v1 : 3 processeurs")
            (root / "cpu" / "cpu.cfs_quota_us").write_text("-1\n")
            self.assertEqual(hardware.cpus_available(str(root)), cpus, "-1 : aucune limite")

    def test_budget_can_be_imposed_for_a_shared_server(self):
        import os

        p = Profile(ram_go=32.0, ram_libre_go=10.0)
        original = os.environ.get("LUTIN_BUDGET_GO")
        try:
            os.environ.pop("LUTIN_BUDGET_GO", None)
            self.assertEqual(p.budget_go(), 19.2, "sans consigne : 60 % de la RAM")
            os.environ["LUTIN_BUDGET_GO"] = "7,5"
            self.assertEqual(p.budget_go(), 7.5, "imposé (virgule française acceptée)")
            for absurd in ("", "abc", "0", "-3", "100000"):
                os.environ["LUTIN_BUDGET_GO"] = absurd
                self.assertEqual(p.budget_go(), 19.2, "valeur absurde ignorée : " + absurd)
        finally:
            if original is None:
                os.environ.pop("LUTIN_BUDGET_GO", None)
            else:
                os.environ["LUTIN_BUDGET_GO"] = original

    def test_cpu_name_read_from_cpuinfo(self):
        text = "processor\t: 0\nvendor_id\t: GenuineIntel\nmodel name\t: Intel(R) Core(TM) i7-1165G7\n\nprocessor\t: 1\nmodel name\t: autre\n"
        self.assertEqual(hardware.name_cpu_linux(text), "Intel(R) Core(TM) i7-1165G7")
        self.assertEqual(hardware.name_cpu_linux(""), "")

    def test_sysfs_amd(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as t:
            card = Path(t) / "card0" / "device"
            card.mkdir(parents=True)
            (card / "vendor").write_text("0x1002\n")
            (card / "mem_info_vram_total").write_text(str(16 * 1024**3))
            (Path(t) / "card0-HDMI-A-1").mkdir()  # a connector: ignored
            g = hardware.read_gpus_linux(t)
            self.assertEqual([(x.fabricant, x.vram_go) for x in g], [("amd", 16.0)])
            self.assertEqual(hardware.read_gpus_linux(str(Path(t) / "absent")), [])

    def test_detect_never_crashes_even_without_any_command(self):
        p = hardware.detect(launcher=lambda *a, **k: "")
        self.assertIn(p.systeme, ("windows", "linux", "macos"))
        self.assertGreater(p.coeurs, 0)
        self.assertGreaterEqual(len(p.disques), 1)


def make_profile(vram=None, ram=32.0, vendor="nvidia", ram_free=20.0):
    return Profile(
        systeme="windows",
        ram_go=ram,
        ram_libre_go=ram_free,
        gpus=[Gpu("Carte", vendor, vram)] if vram is not None else [],
        disques=[Disk("C:\\", 100, 500)],
    )


class DeclaredGpu(unittest.TestCase):
    def test_formats(self):
        a = hardware.parse_declared_gpu
        self.assertEqual([(g.nom, g.fabricant, g.vram_go) for g in a("24")], [("Carte déclarée", "nvidia", 24.0)])
        self.assertEqual(
            [(g.nom, g.fabricant, g.vram_go) for g in a("NVIDIA RTX 4090=24")], [("NVIDIA RTX 4090", "nvidia", 24.0)]
        )
        self.assertEqual([(g.fabricant, g.vram_go) for g in a("Radeon RX 7900 XTX=20")], [("amd", 20.0)])
        self.assertEqual([(g.fabricant, g.vram_go) for g in a("Ma carte=12:intel")], [("intel", 12.0)])
        self.assertEqual([g.vram_go for g in a("Ma carte=11,5")], [11.5])

    def test_absurd_values_ignored(self):
        for text in ("", None, "beaucoup", "=", "0", "-4", "99999", "x=y"):
            self.assertEqual(hardware.parse_declared_gpu(text), [], text)

    def test_declaration_replaces_detection(self):
        import os
        from unittest import mock

        with mock.patch.dict(os.environ, {"LUTIN_GPU": "NVIDIA RTX 3060=12"}):
            p = hardware.detect(launcher=lambda *a, **k: NVIDIA_4090 if "nvidia-smi" in str(a) else "")
        self.assertEqual([(g.nom, g.vram_go) for g in p.gpus], [("NVIDIA RTX 3060", 12.0)])
        self.assertEqual(p.classe(), "moyenne")


class Budget(unittest.TestCase):
    def test_classes(self):
        expected = {
            None: "sans_gpu",
            2: "sans_gpu",
            6: "petite",
            8: "petite",
            12: "moyenne",
            16: "moyenne",
            24: "grande",
            32: "grande",
            48: "tres_grande",
        }
        for vram, klass in expected.items():
            self.assertEqual(make_profile(vram).classe(), klass, "VRAM " + str(vram))

    def test_nvidia_budget_is_85_percent(self):
        self.assertEqual(make_profile(24).budget_go(), 20.4)

    def test_without_gpu_uses_ram(self):
        self.assertEqual(make_profile(None, ram=16).budget_go(), 9.6)
        self.assertTrue(make_profile(None).sans_gpu())

    def test_integrated_intel_is_not_a_compute_gpu(self):
        self.assertTrue(make_profile(1, vendor="intel").sans_gpu())

    def test_apple_shared_memory(self):
        self.assertEqual(make_profile(32, ram=32, vendor="apple").budget_go(), 24.0)

    def test_main_gpu_takes_the_largest_memory(self):
        p = make_profile(12)
        p.gpus.append(Gpu("Petite", "nvidia", 4))
        self.assertEqual(p.gpu_principal().vram_go, 12)

    def test_dict_round_trip(self):
        p = make_profile(24)
        self.assertEqual(Profile.depuis_dict(p.en_dict()).gpu_principal().vram_go, 24)


if __name__ == "__main__":
    unittest.main()
