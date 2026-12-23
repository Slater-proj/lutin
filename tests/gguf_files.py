"""GGUF files built for the tests: a header with its metadata and its list of tensors, and the data when it is small."""

import struct

U32, F32, BOOL, STRING, ARRAY, U64 = 4, 6, 7, 8, 9, 10
ALIGNMENT = 32


def text(value):
    raw = value.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _value(value):
    """(type, bytes) of a metadata value: bool, int, float, str, or a list of one of them."""
    if isinstance(value, bool):
        return BOOL, struct.pack("<?", value)
    if isinstance(value, int):
        return (U32, struct.pack("<I", value)) if value < 2**32 else (U64, struct.pack("<Q", value))
    if isinstance(value, float):
        return F32, struct.pack("<f", value)
    if isinstance(value, str):
        return STRING, text(value)
    inner = _value(value[0])[0]
    return ARRAY, struct.pack("<IQ", inner, len(value)) + b"".join(_value(item)[1] for item in value)


def header(metadata, tensors=()):
    """The bytes of the header, padded up to the data. `tensors`: (name, shape, type, bytes of its data)."""
    out = [b"GGUF", struct.pack("<IQQ", 3, len(tensors), len(metadata))]
    for key, value in metadata.items():
        kind, data = _value(value)
        out.append(text(key) + struct.pack("<I", kind) + data)
    offset = 0
    for name, shape, kind, size in tensors:
        out.append(text(name) + struct.pack(f"<I{len(shape)}QIQ", len(shape), *shape, kind, offset))
        offset += -(-size // ALIGNMENT) * ALIGNMENT
    data = b"".join(out)
    return data + b"\0" * (-len(data) % ALIGNMENT)


def data_size(tensors):
    """The bytes of the data after the header, the last tensor not padded."""
    before = sum(-(-size // ALIGNMENT) * ALIGNMENT for *_rest, size in tensors[:-1])
    return before + tensors[-1][3] if tensors else 0
