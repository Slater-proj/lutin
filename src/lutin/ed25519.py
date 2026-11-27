"""Ed25519 signatures (RFC 8032) in pure Python: verify a catalogue signature without any dependency.

`check` is what Lutin uses (about 10 ms); `public_key` and `sign` serve the signing tool
(tools/signer_catalogue_moteurs.py) and the tests. This is not a general-purpose cryptography module: it is not written
in constant time, which does not matter to VERIFY a signature (no secret involved) and is acceptable to sign a catalogue
on one's own machine."""

import hashlib

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
ROOT_M1 = pow(2, (P - 1) // 4, P)
BASE_Y = 4 * pow(5, P - 2, P) % P


def _inverse(x):
    return pow(x, P - 2, P)


def _x_from_y(y, sign_bit):
    x2 = (y * y - 1) * _inverse(D * y * y + 1) % P
    if x2 == 0:
        return None if sign_bit else 0
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P:
        x = x * ROOT_M1 % P
    if (x * x - x2) % P:
        return None
    return P - x if (x & 1) != sign_bit else x


BASE = None


def _addition(a, b):
    """Add two points in extended coordinates (X, Y, Z, T)."""
    a1 = (a[1] - a[0]) * (b[1] - b[0]) % P
    b1 = (a[1] + a[0]) * (b[1] + b[0]) % P
    c1 = 2 * a[3] * b[3] * D % P
    d1 = 2 * a[2] * b[2] % P
    e, f, g, h = b1 - a1, d1 - c1, d1 + c1, b1 + a1
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _multiply(s, point):
    result = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            result = _addition(result, point)
        point = _addition(point, point)
        s >>= 1
    return result


def _equal(a, b):
    return (a[0] * b[2] - b[0] * a[2]) % P == 0 and (a[1] * b[2] - b[1] * a[2]) % P == 0


def _compress(point):
    zi = _inverse(point[2])
    x, y = point[0] * zi % P, point[1] * zi % P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(data):
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign_bit = y >> 255
    y &= (1 << 255) - 1
    if y >= P:
        return None
    x = _x_from_y(y, sign_bit)
    return None if x is None else (x, y, 1, x * y % P)


def _initialise():
    global BASE
    x = _x_from_y(BASE_Y, 0)
    BASE = (x, BASE_Y, 1, x * BASE_Y % P)


_initialise()


def _sha512(*parts):
    return int.from_bytes(hashlib.sha512(b"".join(parts)).digest(), "little")


def _secret(seed):
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(graine):
    """The public key (32 bytes) of the secret seed (32 bytes)."""
    return _compress(_multiply(_secret(graine)[0], BASE))


def sign(graine, message):
    """The signature (64 bytes) of `message` (bytes)."""
    a, prefix = _secret(graine)
    public = _compress(_multiply(a, BASE))
    r = _sha512(prefix, message) % L
    big_r = _compress(_multiply(r, BASE))
    h = _sha512(big_r, public, message) % L
    return big_r + int.to_bytes((r + h * a) % L, 32, "little")


def check(publique, message, signature):
    """True only if `signature` is the valid signature of `message` by the key `publique`.

    Never raises: any malformed input gives False.
    """
    try:
        if len(publique) != 32 or len(signature) != 64:
            return False
        a = _decompress(bytes(publique))
        r = _decompress(bytes(signature[:32]))
        s = int.from_bytes(signature[32:], "little")
        if a is None or r is None or s >= L:
            return False
        h = _sha512(bytes(signature[:32]), bytes(publique), message) % L
        return _equal(_multiply(s, BASE), _addition(r, _multiply(h, a)))
    except (TypeError, ValueError):
        return False
