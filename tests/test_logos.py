"""Lutin's logo is everywhere, in the right format and size: without background where a background would show, with the sizes Windows asks for, identical in both copies."""

import re
import struct
import unittest
from pathlib import Path

import context  # noqa: F401

RACINE = Path(__file__).resolve().parent.parent
WEB = RACINE / "src" / "lutin" / "web"
WINDOWS = RACINE / "installateur" / "windows"
PAGE = (RACINE / "frontend" / "index.html").read_text(encoding="utf-8")  # the page of the interface (ADR 0002)
COMPOSANTS = RACINE / "frontend" / "src" / "components"


def entrees_ico(path):
    """[(width, height, data)] of an .ico file (0 = 256)."""
    brut = path.read_bytes()
    reserve, genre, nombre = struct.unpack("<HHH", brut[:6])
    assert (reserve, genre) == (0, 1), "ce n'est pas un .ico"
    sortie = []
    for i in range(nombre):
        largeur, hauteur, _, _, _, _, taille, decalage = struct.unpack("<BBBBHHII", brut[6 + 16 * i : 22 + 16 * i])
        sortie.append((largeur or 256, hauteur or 256, brut[decalage : decalage + taille]))
    return sortie


def entete_png(data):
    """(width, height, colour type) of a PNG; 6 = with transparency."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "pas un PNG"
    largeur, hauteur, _, type_couleur = struct.unpack(">IIBB", data[16:26])
    return largeur, hauteur, type_couleur


def taille_bmp(path):
    brut = path.read_bytes()
    assert brut[:2] == b"BM", "pas un BMP"
    largeur, hauteur = struct.unpack("<ii", brut[18:26])
    return largeur, abs(hauteur)


class LogoVectoriel(unittest.TestCase):
    def test_no_background_or_halo(self):
        svg = (WEB / "logo.svg").read_text(encoding="utf-8")
        self.assertNotIn(
            "<rect", svg, "un fond (carré) dans l'onglet du navigateur fait tache : seulement le personnage"
        )
        self.assertNotIn("lueur", svg, "pas de halo derrière l'étincelle")

    def test_tight_frame_around_character(self):
        svg = (WEB / "logo.svg").read_text(encoding="utf-8")
        x, _y, largeur, hauteur = (float(n) for n in re.search(r'viewBox="([^"]+)"', svg).group(1).split())
        self.assertLessEqual(
            largeur, 58, "le cadre est serré : sur la grille de 64, le logo occupe toute la place de l'onglet"
        )
        self.assertLessEqual(abs(largeur - hauteur), 3, "à peu près carré")
        self.assertGreater(x, 5)

    def test_both_copies_are_identical(self):
        self.assertEqual(
            (WEB / "logo.svg").read_text(encoding="utf-8"), (RACINE / "assets" / "logo.svg").read_text(encoding="utf-8")
        )

    def test_page_uses_it_in_tab_and_header(self):
        self.assertIn('rel="icon" type="image/svg+xml" href="/icone.svg"', PAGE)
        self.assertIn(
            '<img src="/logo.svg"',
            (COMPOSANTS / "Thread.svelte").read_text(encoding="utf-8"),
            "the logo beside each answer",
        )


class IconesWindows(unittest.TestCase):
    def test_both_ico_have_four_sizes_with_transparency(self):
        for chemin in (WEB / "lutin.ico", WINDOWS / "lutin.ico"):
            entrees = entrees_ico(chemin)
            self.assertEqual(
                sorted((width, h) for width, h, _ in entrees), [(16, 16), (32, 32), (48, 48), (256, 256)], chemin.name
            )
            for largeur, hauteur, donnees in entrees:
                self.assertEqual(
                    entete_png(donnees), (largeur, hauteur, 6), "PNG avec canal alpha : le personnage seul, sans carré"
                )

    def test_both_ico_are_the_same(self):
        self.assertEqual((WEB / "lutin.ico").read_bytes(), (WINDOWS / "lutin.ico").read_bytes())

    def test_setup_assistant_images(self):
        self.assertEqual(taille_bmp(WINDOWS / "assistant-grand.bmp"), (164, 314))
        self.assertEqual(taille_bmp(WINDOWS / "assistant-petit.bmp"), (55, 58))


class IconesDApplication(unittest.TestCase):
    def test_sizes(self):
        for n in (180, 192, 512):
            donnees = (WEB / "icones" / f"icone-{n}.png").read_bytes()
            self.assertEqual(entete_png(donnees)[:2], (n, n))

    def test_manifest_asks_no_crop(self):
        serveur = "".join(p.read_text(encoding="utf-8") for p in (RACINE / "src" / "lutin" / "server").glob("*.py"))
        self.assertNotIn(
            "maskable", serveur, "une icône « maskable » serait rognée : le personnage remplit déjà le carré"
        )


class Trombone(unittest.TestCase):
    def test_paperclip_is_a_drawing_filling_its_button(self):
        barre = (COMPOSANTS / "AttachmentBar.svelte").read_text(encoding="utf-8")
        bouton = re.search(r'<button type="button" class="attach"[^>]*>(.*?)</button>', barre, re.S).group(1)
        self.assertIn('<Icon name="attach"', bouton, "un dessin, pas le petit emoji")
        self.assertNotIn("📎", barre)
        self.assertIn(
            "attach:", (COMPOSANTS / "Icon.svelte").read_text(encoding="utf-8"), "the drawing of the paper clip"
        )


if __name__ == "__main__":
    unittest.main()
