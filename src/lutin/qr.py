"""A QR code without dependency (byte mode, error correction M, versions 1 to 10: up to 213 bytes), to pair a phone by
pointing its camera at the screen.

`matrix(text)` returns a list of rows of 0 and 1 (1 = dark module), WITHOUT the white margin (the page adds it).
Checked against a reference library by tests/test_qr.py.
"""

# versions 1 to 10, level M: (data bytes, correction bytes per block, [(number of blocks, data bytes per block), ...])
VERSIONS = {
    1: (16, 10, [(1, 16)]),
    2: (28, 16, [(1, 28)]),
    3: (44, 26, [(1, 44)]),
    4: (64, 18, [(2, 32)]),
    5: (86, 24, [(2, 43)]),
    6: (108, 16, [(4, 27)]),
    7: (124, 18, [(4, 31)]),
    8: (154, 22, [(2, 38), (2, 39)]),
    9: (182, 22, [(3, 36), (2, 37)]),
    10: (216, 26, [(4, 43), (1, 44)]),
}
ALIGNMENT = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}
MAX_CAPACITY = 213


class TooLong(ValueError):
    """The text does not fit in the largest QR version this module draws (213 bytes)."""


# ---- Reed-Solomon over GF(256), polynomial 0x11D
EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i], LOG[_x] = _x, _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _mul(a, b):
    """Multiply two elements of GF(256)."""
    return 0 if a == 0 or b == 0 else EXP[LOG[a] + LOG[b]]


def _generator(n):
    """The generator polynomial of degree n."""
    g = [1]
    for i in range(n):
        nxt = [0] * (len(g) + 1)
        for j, c in enumerate(g):
            nxt[j] ^= c
            nxt[j + 1] ^= _mul(c, EXP[i])
        g = nxt
    return g


def _correction(data, n):
    """The n correction bytes of one block of data bytes."""
    g = _generator(n)
    rest = list(data) + [0] * n
    for i in range(len(data)):
        c = rest[i]
        if c:
            for j in range(1, len(g)):
                rest[i + j] ^= _mul(g[j], c)
    return rest[len(data) :]


def _data_bits(octets, version):
    """The data codewords: mode, length, the bytes, terminator, padding to the capacity of the version."""
    capacity = VERSIONS[version][0]
    bits = "0100" + format(len(octets), "016b" if version >= 10 else "08b") + "".join(format(b, "08b") for b in octets)
    bits += "0" * min(4, capacity * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i : i + 8], 2) for i in range(0, len(bits), 8)]
    # the standard padding bytes, alternated up to the capacity
    words += [0xEC if k % 2 == 0 else 0x11 for k in range(capacity - len(words))]
    return words


def _final_codewords(words, version):
    """Split the data into blocks, then interleave the data and the correction bytes of the blocks."""
    _, ec, groups = VERSIONS[version]
    blocks, i = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(words[i : i + size])
            i += size
    corrections = [_correction(b, ec) for b in blocks]
    out = []
    for k in range(max(len(b) for b in blocks)):
        out.extend(b[k] for b in blocks if k < len(b))
    for k in range(ec):
        out.extend(c[k] for c in corrections)
    return out


def _bch(value, generator, degree):
    """Append the BCH check bits of `value` (a BCH code over GF(2))."""
    r = value << degree
    while r.bit_length() > degree:
        r ^= generator << (r.bit_length() - generator.bit_length())
    return (value << degree) | r


MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
]


def _functions(version):
    """Base matrix: the function modules placed (None = free for data), and the mask of the reserved modules."""
    n = 17 + 4 * version
    m = [[None] * n for _ in range(n)]

    def pose(r, c, v):
        if 0 <= r < n and 0 <= c < n:
            m[r][c] = v

    # position markers, with their white separator
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                ext = dr in (-1, 7) or dc in (-1, 7)
                if 0 <= r0 + dr < n and 0 <= c0 + dc < n:
                    centre = 2 <= dr <= 4 and 2 <= dc <= 4
                    bord = dr in (0, 6) or dc in (0, 6)
                    pose(r0 + dr, c0 + dc, 0 if ext else (1 if (bord or centre) else 0))
    # timing patterns
    for i in range(8, n - 8):
        m[6][i] = m[i][6] = 1 - i % 2
    # alignment patterns, except the three that would overlap a position marker
    pos = ALIGNMENT[version]
    for r in pos:
        for c in pos:
            if (r, c) in ((6, 6), (6, pos[-1]), (pos[-1], 6)):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    m[r + dr][c + dc] = 1 if max(abs(dr), abs(dc)) != 1 else 0
    m[n - 8][8] = 1  # the fixed dark module
    # format information areas (reserved, filled later)
    for i in range(9):
        for r, c in ((8, i), (i, 8)) + (((8, n - 1 - i), (n - 1 - i, 8)) if i < 8 else ()):
            if m[r][c] is None:
                m[r][c] = 0
    if version >= 7:  # version information
        info = _bch(version, 0x1F25, 12)
        for i in range(18):
            bit = (info >> i) & 1
            a, b = i // 3, n - 11 + i % 3
            m[a][b] = m[b][a] = bit
    reserve = [[m[r][c] is not None for c in range(n)] for r in range(n)]
    return m, reserve


def _place_data(base, reserve, words):
    """Write the bits of the codewords into the free modules, in the zigzag order of the standard."""
    n = len(base)
    m = [row[:] for row in base]
    bits = "".join(format(b, "08b") for b in words)
    i, up, c = 0, True, n - 1
    while c > 0:
        if c == 6:
            c -= 1
        rows = range(n - 1, -1, -1) if up else range(n)
        for r in rows:
            for dc in (0, 1):
                col = c - dc
                if not reserve[r][col]:
                    m[r][col] = int(bits[i]) if i < len(bits) else 0
                    i += 1
        up = not up
        c -= 2
    return m


def _with_mask(base, reserve, data, mask):
    """Apply the mask to the data modules, then write the format information (two copies)."""
    n = len(base)
    m = [row[:] for row in data]
    for r in range(n):
        for c in range(n):
            if not reserve[r][c] and MASKS[mask](r, c):
                m[r][c] ^= 1
    bits = _bch(mask, 0x537, 10) ^ 0x5412  # level M = 00, then the mask number (3 bits)

    def bit(i):
        return (bits >> i) & 1

    # first copy, around the top-left marker
    for i in range(6):
        m[i][8] = bit(i)
    m[7][8], m[8][8], m[8][7] = bit(6), bit(7), bit(8)
    for i in range(9, 15):
        m[8][14 - i] = bit(i)
    # second copy: bottom-left and top-right
    for i in range(8):
        m[8][n - 1 - i] = bit(i)
    for i in range(8, 15):
        m[n - 15 + i][8] = bit(i)
    m[n - 8][8] = 1  # the fixed dark module
    return m


def _penalty(m):
    """The penalty score of a masked matrix (the lower, the better). Used to choose the mask."""
    n = len(m)
    total = 0
    for lines in (m, [list(x) for x in zip(*m, strict=False)]):
        for line in lines:
            run = 1
            for i in range(1, n):
                if line[i] == line[i - 1]:
                    run += 1
                else:
                    total += run - 2 if run >= 5 else 0
                    run = 1
            total += run - 2 if run >= 5 else 0
    for r in range(n - 1):
        for c in range(n - 1):
            if m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                total += 3
    pattern1, pattern2 = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0], [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
    for lines in (m, [list(x) for x in zip(*m, strict=False)]):
        for line in lines:
            for i in range(n - 10):
                piece = line[i : i + 11]
                if piece in (pattern1, pattern2):
                    total += 40
    dark = sum(sum(line) for line in m)
    total += 10 * (abs(dark * 100 // (n * n) - 50) // 5)
    return total


def matrix(texte):
    """The rows (0/1) of the QR code of `texte`, without margin. Raises TooLong beyond 213 bytes."""
    octets = texte.encode("utf-8")
    version = next((v for v in VERSIONS if len(octets) <= (VERSIONS[v][0] * 8 - (20 if v >= 10 else 12)) // 8), None)
    if version is None:
        raise TooLong(f"texte trop long pour le code QR ({len(octets)} octets, {MAX_CAPACITY} au plus)")
    base, reserve = _functions(version)
    placed = _place_data(base, reserve, _final_codewords(_data_bits(octets, version), version))
    best = min((_penalty(m), k, m) for k, m in ((k, _with_mask(base, reserve, placed, k)) for k in range(8)))
    return best[2]


def matrix_with_mask(texte, masque, version=None):
    """For the tests: the matrix with a forced mask (and a forced version, if wanted)."""
    octets = texte.encode("utf-8")
    version = version or next(v for v in VERSIONS if len(octets) <= (VERSIONS[v][0] * 8 - (20 if v >= 10 else 12)) // 8)
    base, reserve = _functions(version)
    placed = _place_data(base, reserve, _final_codewords(_data_bits(octets, version), version))
    return _with_mask(base, reserve, placed, masque)
