"""The repo's docs: every link and image exists, and every page exists in English (X.md) and in French (X.fr.md), with a link to the other language."""

import re
import unittest
from pathlib import Path

import context  # noqa: F401

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)

ROOT = Path(__file__).resolve().parent.parent
PAGES = [
    ROOT / "README.md",
    ROOT / "CONTRIBUTING.md",
    *[p for p in sorted((ROOT / "docs").glob("*.md")) if not p.name.endswith(".fr.md")],
]
LINK = re.compile(
    r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)|\!\[[^\]]*\]\(([^)\s]+)\)|<img[^>]+src=\"([^\"]+)\"|<a href=\"([^\"]+)\""
)


def links(path):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"```.*?```", "", text, flags=re.S)  # code examples are not links
    return [next(g for g in m.groups() if g) for m in LINK.finditer(text)]


class Documentation(unittest.TestCase):
    def md_files(self):
        return sorted(ROOT.glob("*.md")) + sorted((ROOT / "docs").glob("*.md"))

    def test_each_relative_link_exists(self):
        broken = []
        for page in self.md_files():
            for link in links(page):
                if link.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target = (page.parent / link.split("#")[0]).resolve()
                if not target.exists():
                    broken.append(f"{page.relative_to(ROOT)} -> {link}")
        self.assertEqual(broken, [])

    def test_each_page_exists_in_both_languages_and_points_to_other(self):
        for en in PAGES:
            fr = en.with_name(en.stem + ".fr.md")
            self.assertTrue(fr.exists(), f"{en.name} n'a pas de version française")
            self.assertIn(fr.name, en.read_text(encoding="utf-8"), f"{en.name} ne renvoie pas vers {fr.name}")
            self.assertIn(en.name, fr.read_text(encoding="utf-8"), f"{fr.name} ne renvoie pas vers {en.name}")

    def test_no_orphan_french_page(self):
        for fr in list(ROOT.glob("*.fr.md")) + list((ROOT / "docs").glob("*.fr.md")):
            self.assertTrue(
                fr.with_name(fr.name.replace(".fr.md", ".md")).exists(),
                f"{fr.name} n'a pas de version anglaise",
            )

    def test_english_readme_uses_english_captures(self):
        english, french = ((ROOT / name).read_text(encoding="utf-8") for name in ("README.md", "README.fr.md"))
        captures_en, captures_fr = (re.findall(r"assets/(capture-[\w.-]+\.png)", text) for text in (english, french))
        self.assertTrue(captures_en and captures_fr, "chaque README montre l'interface")
        self.assertEqual(
            [c for c in captures_en if c.endswith(".fr.png")], [], "le README anglais montre les captures anglaises"
        )
        self.assertEqual(
            [c for c in captures_fr if not c.endswith(".fr.png")],
            [],
            "le README français montre les captures françaises",
        )
        for capture in captures_en + captures_fr:
            self.assertTrue((ROOT / "assets" / capture).is_file(), capture)
        self.assertIn("banner.svg", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("banner.fr.svg", (ROOT / "README.fr.md").read_text(encoding="utf-8"))

    def test_compose_file_depends_only_on_existing_files(self):
        for name in (
            "docker-compose.yml",
            "docker-compose.gpu.yml",
            "docker-compose.slim.yml",
            "docker-compose.amd.yml",
            "Dockerfile",
            "docker/entrypoint.sh",
        ):
            self.assertTrue((ROOT / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
