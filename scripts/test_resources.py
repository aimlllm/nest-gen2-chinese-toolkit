"""Regression checks for parameter, icon, and catalog integrity in Chinese resources."""

import json
from pathlib import Path
import tempfile
import unittest

from build_resources import translate
from merge_catalog import merge_parts


class ResourceIntegrityTests(unittest.TestCase):
    def test_translated_text_retains_keys_and_fallback(self):
        source = '"mode" = "Heat";\n"fallback" = "Sample";\n'
        result, count = translate(source, {"mode": "供暖"})
        self.assertEqual(count, 2)
        self.assertIn('"mode" = "供暖";', result)
        self.assertIn('"fallback" = "Sample";', result)

    def test_rejects_changed_format_parameters(self):
        with self.assertRaisesRegex(ValueError, "Format parameters"):
            translate('"minutes" = "%d min";', {"minutes": "%s 分钟"})

    def test_preserves_positional_parameters(self):
        result, _ = translate('"time" = "%1$d h %2$d m";', {"time": "%1$d 小时 %2$d 分钟"})
        self.assertIn("%1$d 小时 %2$d 分钟", result)

    def test_rejects_reordered_sequential_parameters(self):
        with self.assertRaisesRegex(ValueError, "Format parameters"):
            translate('"notice" = "%s in %d minutes";', {"notice": "%d 分钟后 %s"})

    def test_allows_reordered_indexed_parameters(self):
        result, _ = translate('"notice" = "%1$s in %2$d minutes";', {"notice": "%2$d 分钟后 %1$s"})
        self.assertIn("%2$d 分钟后 %1$s", result)

    def test_rejects_missing_private_use_icon(self):
        with self.assertRaisesRegex(ValueError, "Private-use icon"):
            translate('"cancel" = "\ue011 Cancel";', {"cancel": "取消"})

    def test_rejects_unknown_key(self):
        with self.assertRaisesRegex(ValueError, "Unknown translation"):
            translate('"mode" = "Heat";', {"missing": "供暖"})

    def test_catalog_parts_merge_cleanly_and_match_zh_cn_json(self):
        root = Path(__file__).parents[1]
        parts = sorted((root / "data/catalog").glob("zh_CN.part-*.json"))
        self.assertGreaterEqual(len(parts), 2)
        with tempfile.TemporaryDirectory() as tmpdir:
            merged_path = Path(tmpdir) / "zh_CN.json"
            count = merge_parts(parts, merged_path)
            self.assertEqual(count, 1685)
            self.assertEqual(
                json.loads(merged_path.read_text(encoding="utf-8")),
                json.loads((root / "data/zh_CN.json").read_text(encoding="utf-8")),
            )


if __name__ == "__main__":
    unittest.main()
