"""The pairing QR code: a reader written here reads back the text, the error correction is consistent, the shape is the
standard's. (The code was also checked by two independent readers, ZXing and OpenCV, on every length from 1 to 213 bytes and
the eight masks; these libraries are not dependencies.)"""

import hashlib
import unittest

import context  # noqa: F401
from lutin import qr

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


def read_back(m):
    """Reads the code: format, unmasking, zigzag, de-interleaving, error correction check, then the text."""
    n = len(m)
    version = (n - 17) // 4
    _base, reserve = qr._functions(version)
    bits_format = sum(m[8][n - 1 - i] << i for i in range(8)) | sum(m[n - 15 + i][8] << i for i in range(8, 15))
    mask = None
    for k in range(8):
        if (qr._bch(k, 0x537, 10) ^ 0x5412) == bits_format:
            mask = k
    assert mask is not None, "information de format illisible"
    bits, c, up = [], n - 1, True
    while c > 0:
        if c == 6:
            c -= 1
        for r in range(n - 1, -1, -1) if up else range(n):
            for dc in (0, 1):
                col = c - dc
                if not reserve[r][col]:
                    bits.append(m[r][col] ^ (1 if qr.MASKS[mask](r, col) else 0))
        up, c = not up, c - 2
    words = [int("".join(map(str, bits[i : i + 8])), 2) for i in range(0, len(bits) - 7, 8)]
    _, ec, groupes = qr.VERSIONS[version]
    sizes = [t for nombre, t in groupes for _ in range(nombre)]
    blocks = [[] for _ in sizes]
    i = 0
    for k in range(max(sizes)):
        for b, t in enumerate(sizes):
            if k < t:
                blocks[b].append(words[i])
                i += 1
    corrections = [[] for _ in sizes]
    for _k in range(ec):
        for b in range(len(sizes)):
            corrections[b].append(words[i])
            i += 1
    data = []
    for b, corr in zip(blocks, corrections, strict=False):
        for root in range(ec):  # syndromes: the whole block cancels on α^0 … α^(ec-1)
            value = 0
            for coef in b + corr:
                value = qr._mul(value, qr.EXP[root]) ^ coef
            assert value == 0, "correction d'erreur incohérente"
        data += b
    stream = "".join(format(x, "08b") for x in data)
    assert stream[:4] == "0100", "mode octets attendu"
    width = 16 if version >= 10 else 8
    length = int(stream[4 : 4 + width], 2)
    start = 4 + width
    return bytes(int(stream[start + 8 * k : start + 8 * k + 8], 2) for k in range(length)).decode("utf-8")


class QrCode(unittest.TestCase):
    def test_what_was_written_is_read_back_for_every_length(self):
        for length in range(1, 214):
            text = ("pin=%d;" % length) + "x" * length
            text = text[:length] if len(text.encode()) > length else text
            self.assertEqual(read_back(qr.matrix(text)), text, length)

    def test_all_eight_masks_are_read_back(self):
        for mask in range(8):
            self.assertEqual(
                read_back(qr.matrix_with_mask("http://192.168.1.50:8777/#pin=123456", mask)),
                "http://192.168.1.50:8777/#pin=123456",
            )

    def test_accents_and_symbols(self):
        for text in ("é à ü – 日本", "Lutin ✔"):
            self.assertEqual(read_back(qr.matrix(text)), text)

    def test_shape_of_the_standard(self):
        m = qr.matrix("http://192.168.1.50:8777/#pin=123456")
        self.assertEqual((len(m), {len(row) for row in m}), (29, {29}), "version 3")
        for r0, c0 in ((0, 0), (0, 22), (22, 0)):  # three finder patterns
            self.assertEqual([m[r0][c0 + i] for i in range(7)], [1] * 7)
            self.assertEqual([m[r0 + i][c0] for i in range(7)], [1] * 7)
            self.assertEqual(m[r0 + 3][c0 + 3], 1)
            self.assertEqual(m[r0 + 1][c0 + 1], 0)
        self.assertEqual([m[6][i] for i in range(8, 21)], [1, 0] * 6 + [1], "ligne de synchronisation")
        self.assertEqual(m[4 * 3 + 9][8], 1, "module sombre fixe")
        self.assertEqual(m[22][22], 1, "motif d'alignement (centre)")

    def test_a_known_value_does_not_change(self):
        m = qr.matrix("http://192.168.1.50:8777/#pin=123456")
        self.assertEqual(
            hashlib.sha256("".join("".join(map(str, row)) for row in m).encode()).hexdigest(),
            "af257280aa67efb57220c554096ee9225cdfb51cf23881d1a09a894bf22a5187",
        )

    def test_too_long(self):
        qr.matrix("x" * 213)
        with self.assertRaises(qr.TooLong):
            qr.matrix("x" * 214)


if __name__ == "__main__":
    unittest.main()
