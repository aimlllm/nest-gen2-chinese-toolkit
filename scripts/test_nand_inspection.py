"""NAND page-boundary and factory-bad marker checks for local inspection."""

import unittest

from extract_j49_roots import BLOCK, BLOCK_RAW, PAGE, PAGE_RAW, strip_block


class RawInspectionTests(unittest.TestCase):
    def setUp(self):
        self.pages = [bytes([p]) * PAGE for p in range(64)]
        self.raw = bytearray(b"".join(page + b"\xff" * 64 for page in self.pages))

    def test_discards_only_spare_bytes(self):
        self.raw[PAGE + 36] = 0x17
        data, bad = strip_block(self.raw)
        self.assertFalse(bad)
        self.assertEqual(data, b"".join(self.pages))

    def test_first_page_bad_marker(self):
        self.raw[PAGE] = 0
        self.assertEqual(strip_block(self.raw), (b"\xff" * BLOCK, True))

    def test_second_page_bad_marker(self):
        self.raw[PAGE_RAW + PAGE + 1] = 0
        self.assertTrue(strip_block(self.raw)[1])

    def test_rejects_partial_block(self):
        with self.assertRaisesRegex(ValueError, "complete"):
            strip_block(self.raw[:BLOCK_RAW - 1])


if __name__ == "__main__":
    unittest.main()
