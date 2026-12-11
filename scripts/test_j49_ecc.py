# SPDX-License-Identifier: GPL-3.0-only
"""BCH recovery, strict JFFS2 reconstruction and optional private regressions."""

import os
from pathlib import Path
import struct
import unittest
import zlib

from j49_bch import ECC_OFFSET, PAGE, PAGE_RAW, SECTOR, correct_sector, parity
from j49_jffs2 import Filesystem, crc


def inode(version, offset, size, content):
    node = bytearray(68 + len(content))
    struct.pack_into("<HHI", node, 0, 0x1985, 0xE002, len(node))
    struct.pack_into("<I", node, 8, crc(node[:8]))
    struct.pack_into("<II", node, 12, 42, version)
    struct.pack_into("<I", node, 28, size)
    struct.pack_into("<III", node, 44, offset, len(content), len(content))
    struct.pack_into("<I", node, 60, crc(content))
    struct.pack_into("<I", node, 64, crc(node[:60]))
    node[68:] = content
    return bytes(node) + b"\xff" * (-len(node) % 4)


class BCHTests(unittest.TestCase):
    def setUp(self):
        self.data = bytes((i * 73 + 19) & 255 for i in range(SECTOR))
        self.ecc = parity(self.data).to_bytes(7, "big")

    def test_clean_and_one_to_four_errors_including_ecc(self):
        for bits in ([], [0], [7, 4095], [100, 2000, 4100], [1, 2, 3, 4140]):
            with self.subTest(bits=bits):
                data, ecc = bytearray(self.data), bytearray(self.ecc)
                for bit in bits:
                    if bit < 4096:
                        data[bit // 8] ^= 0x80 >> (bit % 8)
                    else:
                        parity_bit = bit - 4096 + 4
                        ecc[parity_bit // 8] ^= 0x80 >> (parity_bit % 8)
                fixed = correct_sector(data, bytes(ecc))
                self.assertIsNotNone(fixed)
                content, positions, ecc_bits = fixed
                self.assertEqual(content, self.data)
                self.assertEqual(set(positions), {b for b in bits if b < 4096})
                self.assertEqual(len(positions) + ecc_bits, len(bits))

    def test_erased_sector_and_uncorrectable(self):
        erased = bytearray(b"\xff" * SECTOR)
        erased[10] = 0xFE
        self.assertEqual(correct_sector(erased, b"\xff" * 7)[0], b"\xff" * SECTOR)
        erased[11] = 0xF0  # Five stuck bits altogether.
        self.assertIsNone(correct_sector(erased, b"\xff" * 7))
        bad = bytearray(self.data)
        for bit in (1, 10, 100, 1000, 3000):
            bad[bit // 8] ^= 0x80 >> (bit % 8)
        self.assertIsNone(correct_sector(bad, self.ecc))

    def test_rejects_partial_sectors(self):
        with self.assertRaises(ValueError):
            correct_sector(self.data[:-1], self.ecc)


class JFFS2Tests(unittest.TestCase):
    def test_newer_fragment_overrides_old_independent_of_physical_order(self):
        fs = Filesystem(inode(2, 2, 6, b"XY") + inode(1, 0, 6, b"abcdef"))
        self.assertFalse(fs.errors)
        self.assertEqual(fs.contents(42), b"abXYef")

    def test_truncation_uses_latest_inode_size(self):
        fs = Filesystem(inode(1, 0, 6, b"abcdef") + inode(2, 0, 3, b"ABC"))
        self.assertEqual(fs.contents(42), b"ABC")

    def test_missing_fragment_does_not_silently_zero_fill(self):
        fs = Filesystem(inode(1, 2, 4, b"cd"))
        with self.assertRaisesRegex(ValueError, "Missing"):
            fs.contents(42)

    def test_data_crc_failure_is_reported(self):
        bad = bytearray(inode(1, 0, 4, b"abcd"))
        bad[68] ^= 1
        fs = Filesystem(bad)
        self.assertEqual(fs.errors[0]["error"], "data_crc_or_length")


@unittest.skipUnless(os.environ.get("NEST_PRIVATE_BACKUP"), "Set NEST_PRIVATE_BACKUP for real raw/OOB checks")
class KnownPrivateFlipTests(unittest.TestCase):
    def test_three_font_payload_bitflips_recover_crc_zlib_and_ota(self):
        backup = Path(os.environ["NEST_PRIVATE_BACKUP"])
        stock = backup.parents[1] / "stock-j49-5.9.4-5/nestlabs/share/fonts"
        anchors = [(12 << 20, 11074272, 23658192, 5, "Bold"),
                   (12 << 20, 11130564, 23713757, 5, "Bold"),
                   (66 << 20, 11208692, 80415816, 4, "Regular")]
        with backup.open("rb") as source:
            for base, node_offset, bad_byte, lsb_bit, weight in anchors:
                with self.subTest(weight=weight, node=node_offset):
                    begin = base + node_offset
                    first_page = begin // PAGE
                    source.seek(first_page * PAGE_RAW)
                    raw = source.read(2 * PAGE_RAW)
                    original, corrected, changed = bytearray(), bytearray(), []
                    for page in range(2):
                        chunk = raw[page * PAGE_RAW:(page + 1) * PAGE_RAW]
                        original.extend(chunk[:PAGE])
                        for sector in range(4):
                            data = chunk[sector * SECTOR:(sector + 1) * SECTOR]
                            at = PAGE + ECC_OFFSET + sector * 7
                            fixed = correct_sector(data, chunk[at:at + 7])
                            self.assertIsNotNone(fixed)
                            corrected.extend(fixed[0])
                            for bit in fixed[1]:
                                absolute = (first_page + page) * PAGE + sector * SECTOR + bit // 8
                                changed.append((absolute, 7 - bit % 8))
                    self.assertIn((bad_byte, lsb_bit), changed)
                    start = begin % PAGE
                    original, corrected = original[start:], corrected[start:]
                    csize = struct.unpack_from("<I", corrected, 48)[0]
                    expected_crc = struct.unpack_from("<I", corrected, 60)[0]
                    self.assertNotEqual(crc(original[68:68 + csize]), expected_crc)
                    self.assertEqual(crc(corrected[68:68 + csize]), expected_crc)
                    content = zlib.decompress(corrected[68:68 + csize])
                    offset, dsize = struct.unpack_from("<I", corrected, 44)[0], struct.unpack_from("<I", corrected, 52)[0]
                    self.assertEqual(len(content), dsize)
                    self.assertEqual(content, (stock / f"AkkuratNest-{weight}.ttf").read_bytes()[offset:offset + dsize])


if __name__ == "__main__":
    unittest.main()
