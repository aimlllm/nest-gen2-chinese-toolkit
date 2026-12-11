"""Regression tests for patching stock Nest Gen 2 libicudata.so.44.1 for zh_CN."""

from pathlib import Path
import unittest

from patch_icu_zh import patch_icudata, verify_patched_icudata


STOCK_ICU = (
    Path(__file__).parents[1]
    / "private/stock-j49-5.9.4-5/usr/lib/libicudata.so.44.1"
)


class PatchIcuZhTests(unittest.TestCase):
    @unittest.skipUnless(STOCK_ICU.exists(), "Stock libicudata.so.44.1 not present locally")
    def test_patch_and_verify_stock_libicudata(self):
        original = STOCK_ICU.read_bytes()
        patched, report = patch_icudata(original, zh_label="简体中文", en_label="英文")
        self.assertEqual(len(patched), len(original))
        self.assertEqual(report["zh_display_in_zh"], "简体中文")
        self.assertEqual(report["en_display_in_zh"], "英文")
        self.assertEqual(report["en_display_in_en"], "English")
        self.assertEqual(report["zh_display_in_en"], "Chinese")
        self.assertEqual(report["lang_res_index"], ["en", "es", "fr", "it", "nl", "zh"])
        # Keep changes minimal and strictly bounded inside .rodata
        self.assertLess(report["changed_bytes"], 128)
        # Re-verify independently
        rechecked = verify_patched_icudata(original, patched)
        self.assertEqual(rechecked["patched_sha256"], report["patched_sha256"])

    @unittest.skipUnless(STOCK_ICU.exists(), "Stock libicudata.so.44.1 not present locally")
    def test_rejects_already_patched_input(self):
        original = STOCK_ICU.read_bytes()
        patched, _ = patch_icudata(original)
        with self.assertRaisesRegex(ValueError, "already contains"):
            patch_icudata(patched)

    @unittest.skipUnless(STOCK_ICU.exists(), "Stock libicudata.so.44.1 not present locally")
    def test_rejects_oversized_labels(self):
        original = STOCK_ICU.read_bytes()
        with self.assertRaisesRegex(ValueError, "exceed slot"):
            patch_icudata(original, zh_label="这是一个非常非常非常长的中文语言名称", en_label="英文")


if __name__ == "__main__":
    unittest.main()
