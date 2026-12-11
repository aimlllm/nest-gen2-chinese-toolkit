"""Regression tests for Nest Gen 2 UI polish (decimal dot, Chinese dates, LanguageLayer UX)."""

from pathlib import Path
import struct
import unittest

from patch_nest_ui import patch_libnlappcore, patch_nlclient


STOCK_ROOT = Path(__file__).parents[1] / "private/stock-j49-5.9.4-5"
DEVICE_ROOT = Path(__file__).parents[1] / "private/ecc-inspection-v3/device-root0"
FONT_DIR = Path(__file__).parents[1] / "artifacts/full-zh-v1/overlay/nestlabs/share/fonts"


class PatchNestUiTests(unittest.TestCase):
    def _assert_root(self, root: Path, hist_fo: int):
        orig_lib = (root / "nestlabs/lib/libnlappcore.so").read_bytes()
        patched_lib, rep_lib = patch_libnlappcore(orig_lib)
        self.assertEqual(len(patched_lib), len(orig_lib))
        self.assertEqual(rep_lib["changed_bytes"], 18)
        self.assertEqual(patched_lib[0x39100:0x39108], b"%s%d\xe6\x97\xa5\x00")
        self.assertEqual(patched_lib[0x390D8:0x390E4], b"%s%d\xe6\x97\xa5 %d\x00\x00")
        # Verify en_US stock format strings remain 100% untouched
        self.assertEqual(patched_lib[0x390C4:0x390CA], b"%s %d\x00")
        self.assertEqual(patched_lib[0x390E4:0x390EE], b"%s %d, %d\x00")
        with self.assertRaisesRegex(ValueError, "Unexpected instruction"):
            patch_libnlappcore(patched_lib)

        orig_bin = (root / "nestlabs/sbin/nlclient").read_bytes()
        patched_bin, rep_bin = patch_nlclient(orig_bin)
        self.assertEqual(len(patched_bin), len(orig_bin))
        self.assertEqual(rep_bin["patch_count"], 17)
        self.assertLessEqual(rep_bin["changed_bytes"], 72)
        self.assertEqual(struct.unpack_from("<I", patched_bin, 0x4DE104)[0], 0x004ECEB0)
        self.assertEqual(patched_bin[hist_fo : hist_fo + 12], b"%s %s%d\xe6\x97\xa5\x00\x00")
        # Verify en_US History header "%s %s %d" immediately after remains untouched
        self.assertEqual(patched_bin[hist_fo + 12 : hist_fo + 21], b"%s %s %d\x00")
        with self.assertRaisesRegex(ValueError, "Mismatch at nlclient"):
            patch_nlclient(patched_bin)

    @unittest.skipUnless((STOCK_ROOT / "nestlabs/lib/libnlappcore.so").exists(), "Stock rootfs not present")
    def test_patch_reference_stock_5945(self):
        self._assert_root(STOCK_ROOT, hist_fo=0x3B9044)

    @unittest.skipUnless((DEVICE_ROOT / "nestlabs/lib/libnlappcore.so").exists(), "Device rootfs not present")
    def test_patch_device_root0_5945(self):
        self._assert_root(DEVICE_ROOT, hist_fo=0x3B9034)

    @unittest.skipUnless((FONT_DIR / "AkkuratNest-Regular.ttf").exists(), "Merged fonts not present")
    def test_chinese_date_corner_case_pixel_widths(self):
        try:
            from fontTools.ttLib import TTFont
        except ImportError:
            self.skipTest("fontTools not installed")

        reg = TTFont(FONT_DIR / "AkkuratNest-Regular.ttf")
        bold = TTFont(FONT_DIR / "AkkuratNest-Bold.ttf")

        def measure(font, text, px):
            cmap = font.getBestCmap()
            hmtx = font["hmtx"].metrics
            upm = font["head"].unitsPerEm
            for ch in text:
                self.assertIn(ord(ch), cmap, f"Missing glyph {ch!r}")
            return sum(hmtx[cmap[ord(ch)]][0] for ch in text) * px / upm

        months = [f"{m}月" for m in range(1, 13)]
        days_full = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
        days_abbr = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

        # Exhaustive worst-case checks across all 12 months x 31 days x 7 weekdays
        max_tile = max(measure(reg, f"{m}{d}日", 22) for m in months for d in range(1, 32))
        max_full_weekday = max(measure(reg, f"{w}，{m}{d}日", 24) for w in days_full for m in months for d in range(1, 32))
        max_history = max(measure(bold, f"{w} {m}{d}日", 22) for w in days_abbr for m in months for d in range(1, 32))
        max_update = max(measure(reg, f"更新于 {m}{d}日", 22) for m in months for d in range(1, 32))
        max_full = max(measure(reg, f"{m}{d}日 2028", 22) for m in months for d in range(1, 32))

        self.assertLess(max_tile, 120.0)
        self.assertLess(max_full_weekday, 240.0)
        self.assertLess(max_history, 180.0)
        self.assertLess(max_update, 200.0)
        self.assertLess(max_full, 180.0)


if __name__ == "__main__":
    unittest.main()
