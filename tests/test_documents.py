"""Writing PDF and Word documents: valid files, read back, accents kept, agreement asked, backup of the old version, never outside the working folder."""

import os
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.dom import minidom

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-documents-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import documents, text_extraction, change_review  # noqa: E402

MARKDOWN = """# Bilan de la semaine

Un paragraphe avec du **gras**, de l'*italique* et du `code`, des accents : é è à ç œ — « guillemets » et un euro €.

## Liste

- première puce
- deuxième puce
  - sous-puce

1. un
2. deux

```
print("bonjour")
```

---

| nom | valeur |
| a | 1 |
"""


class Documents(unittest.TestCase):
    def ctx(self, agreed=True):
        self.agreements = []
        return {
            "accord": lambda t, d, df, auto=False: (self.agreements.append(t), agreed)[1],
            "essai": False,
            "auto_ecriture": False,
            "stop": None,
            "tour": {"id": "t", "conversation": "abcdef01", "fichiers": {}},
            "conv": {"id": "abcdef01"},
        }

    def test_pdf_is_a_real_pdf_and_reads_back(self):
        raw = documents.pdf(MARKDOWN, "Rapport")
        self.assertTrue(raw.startswith(b"%PDF-1.4") and raw.rstrip().endswith(b"%%EOF"))
        # the cross-reference table points to real objects
        start = int(re.search(rb"startxref\n(\d+)", raw).group(1))
        self.assertEqual(raw[start : start + 4], b"xref")
        for n, m in enumerate(re.finditer(rb"(\d{10}) 00000 n", raw), 1):
            self.assertEqual(raw[int(m.group(1)) :].split(b" ")[0], b"%d" % n)
        f = _TEMP / "essai.pdf"
        f.write_bytes(raw)
        text = "\n".join(t for _, t in text_extraction.parts(str(f)))
        for expected in (
            "Rapport",
            "Bilan de la semaine",
            "é è à ç œ",
            "première puce",
            "deuxième puce",
            "bonjour",
            "1 / ",
        ):
            self.assertIn(expected, text)

    def test_long_text_makes_several_pages_without_overflow(self):
        raw = documents.pdf("\n\n".join("Paragraphe %d : " % i + "mot " * 80 for i in range(40)))
        self.assertGreater(len(re.findall(rb"/Type /Page /Parent", raw)), 2)
        for _, size, x, _, text in [(0, 11, 56, 0, "x" * 5)]:
            self.assertLess(documents._width(text, "F1", size) + x, documents.PAGE[0] - documents.MARGIN)
        for line in documents._wrap("supercalifragilistic" * 12 + " fin", "F1", 11, 483):
            self.assertLessEqual(documents._width(line, "F1", 11), 483 + 1)

    def test_non_latin_characters_do_not_break_pdf(self):
        raw = documents.pdf("Emoji 😀 et idéogramme 漢字 et parenthèses (a) \\ fin")
        f = _TEMP / "exotique.pdf"
        f.write_bytes(raw)
        text = "\n".join(t for _, t in text_extraction.parts(str(f)))
        self.assertIn("parenthèses (a)", text)

    def test_docx_is_valid_and_reads_back(self):
        raw = documents.docx(MARKDOWN, "Rapport")
        f = _TEMP / "essai.docx"
        f.write_bytes(raw)
        with zipfile.ZipFile(f) as z:
            self.assertIsNone(z.testzip())
            for name in z.namelist():
                minidom.parseString(z.read(name))  # each part is well-formed XML
            document = z.read("word/document.xml").decode("utf-8")
        self.assertIn("<w:b/>", document)
        self.assertIn("<w:i/>", document)
        self.assertIn('w:val="Titre1"', document)
        text = "\n".join(t for _, t in text_extraction.parts(str(f)))
        for expected in ("Rapport", "Bilan de la semaine", "é è à ç œ", "première puce", "bonjour", "gras"):
            self.assertIn(expected, text)

    def test_forbidden_xml_characters_are_removed(self):
        raw = documents.docx("avant \x00\x0b\x1f après & <balise>")
        with zipfile.ZipFile(__import__("io").BytesIO(raw)) as z:
            minidom.parseString(z.read("word/document.xml"))

    def test_tool_asks_agreement_writes_reads_and_saves(self):
        ctx = self.ctx()
        res = change_review.call_tool(
            "creer_document", {"chemin": "docs/bilan.pdf", "contenu": MARKDOWN, "titre": "Bilan"}, ctx
        )
        self.assertIn("relu", res)
        self.assertEqual(len(self.agreements), 1)
        f = _m.ROOT / "docs" / "bilan.pdf"
        self.assertTrue(f.read_bytes().startswith(b"%PDF"))
        res = change_review.call_tool(
            "creer_document", {"chemin": "docs/bilan.pdf", "contenu": "# Version 2"}, self.ctx()
        )
        self.assertIn("Ancienne version sauvegardée", res)
        res = change_review.call_tool("creer_document", {"chemin": "docs/note.docx", "contenu": "Bonjour"}, self.ctx())
        self.assertTrue(zipfile.is_zipfile(_m.ROOT / "docs" / "note.docx"), res)

    def test_markdown_and_text_written_as_they_are(self):
        change_review.call_tool(
            "creer_document", {"chemin": "docs/lisez.md", "contenu": "# Titre\n\ntexte"}, self.ctx()
        )
        self.assertEqual((_m.ROOT / "docs" / "lisez.md").read_text(encoding="utf-8"), "# Titre\n\ntexte")

    def test_refusal_of_unknown_format_and_path_outside_folder(self):
        change_review.call_tool("creer_document", {"chemin": "docs/refuse.pdf", "contenu": "x"}, self.ctx(agreed=False))
        self.assertFalse((_m.ROOT / "docs" / "refuse.pdf").exists())
        with self.assertRaises(_m.ToolError):
            change_review.call_tool("creer_document", {"chemin": "docs/x.xyz", "contenu": "x"}, self.ctx())
        with self.assertRaises(_m.ToolError):
            change_review.call_tool("creer_document", {"chemin": "../dehors.pdf", "contenu": "x"}, self.ctx())
        with self.assertRaises(_m.ToolError):
            change_review.call_tool(
                "creer_document", {"chemin": "docs/gros.pdf", "contenu": "x" * (documents.MAX_SIZE + 1)}, self.ctx()
            )


if __name__ == "__main__":
    unittest.main()
