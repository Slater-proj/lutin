"""The GGUF header reader (lutin.gguf_header) against damaged and hostile files. Fixed here: whatever the bytes, the
reader returns a dictionary (empty when the file is not a readable GGUF) and never raises (MemoryError, OverflowError,
struct.error, IndexError...), and it answers quickly even when the header declares huge counts or lengths. A truncated
file never gives more than the whole file gives. Seeded `random`, the files are built here, nothing is read from the
machine."""

import os
import random
import shutil
import struct
import tempfile
import time
import unittest

import context  # noqa: F401
from lutin import gguf_header

SEED = 20260210
FAST = 1.0  # seconds allowed for one file
U64 = 2**64 - 1
WANTED = {"architecture", "layers", "experts"}


def string(text):
    raw = text.encode("utf-8") if isinstance(text, str) else text
    return struct.pack("<Q", len(raw)) + raw


def entry(key, kind, payload):
    return string(key) + struct.pack("<I", kind) + payload


def header(entries, version=3, tensors=0, count=None):
    return b"GGUF" + struct.pack("<IQQ", version, tensors, len(entries) if count is None else count) + b"".join(entries)


def real_looking():
    """A header like a real model's: several kinds of values, a tokenizer array, then the figures Lutin wants."""
    words = [f"tok{i}" for i in range(50)]
    entries = [
        entry("general.name", 8, string("Model ✓")),
        entry("general.file_type", 4, struct.pack("<I", 15)),
        entry("general.quantization_version", 4, struct.pack("<I", 2)),
        entry("general.architecture", 8, string("llama")),
        entry("llama.context_length", 10, struct.pack("<Q", 131072)),
        entry("llama.rope.freq_base", 6, struct.pack("<f", 500000.0)),
        entry("llama.use_parallel_residual", 7, struct.pack("<?", True)),
        entry("llama.small", 0, b"\x01"),
        entry("llama.signed", 5, struct.pack("<i", -3)),
        entry("llama.double", 12, struct.pack("<d", 1.5)),
        entry("tokenizer.ggml.tokens", 9, struct.pack("<IQ", 8, len(words)) + b"".join(string(w) for w in words)),
        entry("tokenizer.ggml.scores", 9, struct.pack("<IQ", 6, 50) + b"\x00" * 200),
        entry("llama.block_count", 4, struct.pack("<I", 32)),
        entry("llama.expert_count", 4, struct.pack("<I", 8)),
    ]
    return header(entries)


class Reader(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.path = os.path.join(self.folder, "model.gguf")

    def read(self, data):
        """What the reader says of a file with these bytes; fails when it raises or is slow."""
        with open(self.path, "wb") as handle:
            handle.write(data)
        started = time.perf_counter()
        result = gguf_header.layers_and_experts(self.path)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, FAST, f"{elapsed:.1f} s for {len(data)} bytes")
        self.assertIsInstance(result, dict)
        self.assertLessEqual(set(result), WANTED)
        if "architecture" in result:
            self.assertIsInstance(result["architecture"], str)
        for key in ("layers", "experts"):
            if key in result:
                self.assertIsInstance(result[key], int)
                self.assertNotIsInstance(result[key], bool)
                self.assertGreaterEqual(result[key], 0)
        return result

    def test_the_real_looking_header_is_read(self):
        self.assertEqual(self.read(real_looking()), {"architecture": "llama", "layers": 32, "experts": 8})

    def test_truncated_at_every_offset(self):
        data = real_looking()
        whole = self.read(data)
        for size in range(len(data) + 1):
            result = self.read(data[:size])
            # A cut file never says more than the whole one, and never something else.
            for key, value in result.items():
                self.assertEqual(whole.get(key), value, f"cut at {size}")
            if size < len(data) - 40:
                self.assertNotEqual(result, whole, f"cut at {size}")

    def test_one_byte_changed_at_every_offset(self):
        rnd = random.Random(SEED)
        data = real_looking()
        for offset in range(len(data)):
            for value in (0, 255, rnd.randrange(256)):
                damaged = bytearray(data)
                damaged[offset] = value
                self.read(bytes(damaged))

    def test_several_bytes_changed(self):
        rnd = random.Random(SEED + 1)
        data = real_looking()
        for _ in range(1500):
            damaged = bytearray(data)
            for _ in range(rnd.randint(1, 8)):
                damaged[rnd.randrange(len(damaged))] = rnd.randrange(256)
            if rnd.random() < 0.3:
                del damaged[rnd.randrange(len(damaged)) :]
            if rnd.random() < 0.2:
                damaged[rnd.randrange(len(damaged)) : rnd.randrange(len(damaged))] = bytes(
                    rnd.randrange(256) for _ in range(rnd.randint(0, 20))
                )
            self.read(bytes(damaged))

    def test_random_bytes(self):
        rnd = random.Random(SEED + 2)
        for _ in range(400):
            size = rnd.choice([0, 1, 3, 4, 8, 23, 24, 25, 100, 2000])
            data = bytes(rnd.randrange(256) for _ in range(size))
            self.assertEqual(self.read(data), {})
            # With the signature and a known version, the rest is noise.
            noise = b"GGUF" + struct.pack("<I", rnd.choice([2, 3])) + data
            self.read(noise)
            self.read(noise[:24] + struct.pack("<Q", rnd.randint(0, 3)) + noise[32:])

    def test_not_a_gguf(self):
        for data in (
            b"",
            b"G",
            b"GGUF",
            b"GGUF\x03\x00\x00",
            b"GGML" + bytes(100),
            b"gguf" + bytes(100),
            b"\x00" * 5000,
        ):
            self.assertEqual(self.read(data), {})
        for version in (0, 1, 4, 255, 2**32 - 1):
            self.assertEqual(self.read(real_looking()[:4] + struct.pack("<I", version) + real_looking()[8:]), {})

    def test_missing_file_and_folder(self):
        self.assertEqual(gguf_header.layers_and_experts(os.path.join(self.folder, "nothing.gguf")), {})
        self.assertEqual(gguf_header.layers_and_experts(self.folder), {})
        self.assertEqual(gguf_header.layers_and_experts(os.path.join(self.folder, "x" * 5000)), {})

    # BUG: a path with a NUL character raises ValueError (gguf_header.py:75, `open` is not guarded against it).
    @unittest.expectedFailure
    def test_path_with_a_null_character(self):
        self.assertEqual(gguf_header.layers_and_experts(self.path + chr(0)), {})

    def test_huge_counts_of_entries(self):
        for count in (gguf_header.MAX_ENTRIES + 1, 2**32, 2**63, U64):
            self.assertEqual(self.read(header([], count=count)), {})
        # A count within the bound but no entry behind it.
        self.assertEqual(self.read(header([], count=gguf_header.MAX_ENTRIES)), {})
        self.assertEqual(self.read(header([], tensors=U64, count=0)), {})
        self.assertEqual(
            self.read(header([entry("general.architecture", 8, string("llama"))], tensors=U64)),
            {"architecture": "llama"},
        )

    def test_huge_lengths_of_strings(self):
        for length in (gguf_header.MAX_STRING + 1, 2**31, 2**32, 2**63, U64):
            # A key, a value, an item of an array.
            self.assertEqual(self.read(header([struct.pack("<Q", length) + b"abc"])), {})
            self.assertEqual(
                self.read(header([string("general.architecture") + struct.pack("<IQ", 8, length) + b"abc"])), {}
            )
            array = struct.pack("<IIQ", 9, 8, 1) + struct.pack("<Q", length)
            self.assertEqual(self.read(header([string("tokenizer.ggml.tokens") + array])), {})
        # A string as long as the bound, declared but not there.
        self.assertEqual(self.read(header([struct.pack("<Q", gguf_header.MAX_STRING) + b"abc"])), {})

    def test_huge_lengths_of_arrays(self):
        for count in (gguf_header.MAX_ARRAY + 1, 2**32, 2**63, U64):
            for inner in (0, 4, 6, 8, 10, 12):
                body = struct.pack("<IIQ", 9, inner, count)
                self.assertEqual(self.read(header([string("a.b") + body])), {})
        for count in (gguf_header.MAX_ARRAY, 2**20):
            for inner in (0, 4, 10, 12):  # skipped by a jump: the file is shorter, the next read fails at once
                self.assertEqual(self.read(header([string("a.b") + struct.pack("<IIQ", 9, inner, count)])), {})
            # Items of strings, the file stops before the count is reached.
            body = struct.pack("<IIQ", 9, 8, count) + string("one") * 3
            self.assertEqual(self.read(header([string("a.b") + body])), {})

    def test_array_of_empty_strings_is_walked_quickly(self):
        # 250,000 strings of no length: the loop runs to the end of the file, then stops.
        body = struct.pack("<IIQ", 9, 8, gguf_header.MAX_ARRAY) + b"\x00" * (8 * 250_000)
        self.assertEqual(self.read(header([string("a.b") + body])), {})

    def test_bad_types(self):
        for kind in (13, 14, 99, 2**31, 2**32 - 1):
            self.assertEqual(self.read(header([entry("a.b", kind, b"\x00" * 64)])), {})
        for inner in (9, 13, 255, 2**32 - 1):  # arrays of arrays and of unknown things
            self.assertEqual(self.read(header([entry("a.b", 9, struct.pack("<IQ", inner, 1) + b"\x00" * 64)])), {})

    def test_text_that_is_not_utf8(self):
        key = b"general.architecture"
        for bad in (b"\xff\xfe\xfd", b"\xc3", b"\xed\xa0\x80", b"\x00" * 20, "é".encode("latin-1")):
            result = self.read(header([entry(key, 8, string(bad))]))
            self.assertEqual(set(result), {"architecture"})
            self.read(header([entry(bad, 8, string("llama"))]))
        # An architecture made of anything, and the figures of an architecture that is not the one written.
        weird = "ll\u0000ama" + "é" * 1000
        data = header(
            [
                entry("general.architecture", 8, string(weird)),
                entry(weird + ".block_count", 4, struct.pack("<I", 7)),
                entry("llama.block_count", 4, struct.pack("<I", 9)),
            ]
        )
        self.assertEqual(self.read(data), {"architecture": weird, "layers": 7})

    def test_figures_of_odd_types_are_ignored(self):
        for kind, payload in (
            (6, struct.pack("<f", 1.0)),
            (7, b"\x01"),
            (8, string("32")),
            (12, struct.pack("<d", 3.0)),
        ):
            data = header(
                [entry("general.architecture", 8, string("llama")), entry("llama.block_count", kind, payload)]
            )
            self.assertEqual(self.read(data), {"architecture": "llama"}, kind)

    def test_negative_figures_are_ignored(self):
        data = header(
            [entry("general.architecture", 8, string("llama")), entry("llama.block_count", 5, struct.pack("<i", -1))]
        )
        self.assertEqual(self.read(data), {"architecture": "llama"})

    def test_huge_figures_are_not_believed(self):
        # 2.1 review: a layer count outside 1..512 or an implausible expert count is ignored (gguf_header.MAX_LAYERS,
        # MAX_EXPERTS): believed, it led to experts settings the llama.cpp setting refuses.
        data = header(
            [
                entry("general.architecture", 8, string("llama")),
                entry("llama.block_count", 10, struct.pack("<Q", U64)),
                entry("llama.expert_count", 11, struct.pack("<q", 2**63 - 1)),
            ]
        )
        self.assertEqual(self.read(data), {"architecture": "llama"})

    # BUG: an architecture written as a number is taken for the number of experts (gguf_header.py:94, the key is
    # "general.architecture" but the test `wanted` is true and it does not end with ".block_count").
    @unittest.expectedFailure
    def test_architecture_that_is_a_number(self):
        data = header([entry("general.architecture", 4, struct.pack("<I", 5))])
        self.assertEqual(self.read(data), {})


if __name__ == "__main__":
    unittest.main()
