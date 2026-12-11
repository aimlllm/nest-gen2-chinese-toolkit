"""Unit tests for declarative Nest Gen 2 customizer & auto-generated delta deployer."""

import json
from pathlib import Path
import tempfile
import unittest

from nest_customize import apply_catalog_overrides, build_from_config, compute_byte_runs
from patch_nest_ui import patch_libnlappcore, patch_nlclient


# Allow running against either local private/ or sibling nest-zh/private/ during local dev
CANDIDATE_ROOTS = [
    Path(__file__).parents[1] / "private/stock-j49-5.9.4-5",
    Path(__file__).parents[2] / "nest-zh/private/stock-j49-5.9.4-5",
]
STOCK_ROOT = next((p for p in CANDIDATE_ROOTS if (p / "nestlabs/sbin/nlclient").exists()), None)


class NestCustomizeTests(unittest.TestCase):
    def test_compute_byte_runs_and_roundtrip(self):
        orig = bytearray(b"A" * 64)
        mod = bytearray(orig)
        mod[5] = ord("X")
        mod[7] = ord("Y")  # within max_gap=8 -> coalesced
        mod[40:44] = b"TEST"
        runs = compute_byte_runs(bytes(orig), bytes(mod), max_gap=8)
        self.assertEqual(len(runs), 2)
        rebuilt = bytearray(orig)
        for off, data in runs:
            rebuilt[off : off + len(data)] = data
        self.assertEqual(bytes(rebuilt), bytes(mod))

    def test_apply_catalog_overrides_modes(self):
        base = {
            "languagelayer.langconf.cancel.choice": "\ue011 取消",
            "string.december": "十二月",
            "string.january": "一月",
        }
        zh = apply_catalog_overrides(base, {"date_format": "zh_cn", "language_back_label": "\ue011 返回"})
        self.assertEqual(zh["string.december"], "12月")
        self.assertEqual(zh["languagelayer.langconf.cancel.choice"], "\ue011 返回")

        slash = apply_catalog_overrides(base, {"date_format": "us_slash"})
        self.assertEqual(slash["string.december"], "12")
        self.assertEqual(slash["string.january"], "1")

        stock = apply_catalog_overrides(base, {"date_format": "stock"})
        self.assertEqual(stock["string.december"], "十二月")

    @unittest.skipUnless(STOCK_ROOT is not None, "Stock 5.9.4-5 rootfs not present locally")
    def test_all_declarative_presets_and_delta_script_generation(self):
        assert STOCK_ROOT is not None
        orig_lib = (STOCK_ROOT / "nestlabs/lib/libnlappcore.so").read_bytes()
        orig_bin = (STOCK_ROOT / "nestlabs/sbin/nlclient").read_bytes()

        # 1. Default zh_cn preset matches verified production SHA-256 exactly
        lib_zh, rep_lib_zh = patch_libnlappcore(orig_lib, decimal_mark=".", date_format="zh_cn")
        bin_zh, rep_bin_zh = patch_nlclient(
            orig_bin, center_language_menu=True, add_language_back_button=True, date_format="zh_cn"
        )
        self.assertEqual(rep_lib_zh["patched_sha256"], "a6ced4b90f8bbf5e2beb9525b6d903a43f41691a1554d45915fe9dea5692db61")
        self.assertEqual(rep_bin_zh["patched_sha256"], "ed4fb9cb1e5abe6d606ea988bc32763a73b76552cecb87f9340682d4f15fe7f3")

        # 2. us_slash preset ("12/11", "12/11/2026", "周五 12/11")
        lib_slash, _ = patch_libnlappcore(orig_lib, decimal_mark=".", date_format="us_slash")
        bin_slash, _ = patch_nlclient(orig_bin, date_format="us_slash")
        self.assertEqual(lib_slash[0x39100:0x39108], b"%s/%d\x00\x00\x00")
        self.assertEqual(lib_slash[0x390D8:0x390E4], b"%s/%d/%d\x00\x00\x00\x00")
        self.assertEqual(bin_slash[0x3B9044 : 0x3B9044 + 12], b"%s %s/%d\x00\x00\x00\x00")

        # 3. Stock no-op preset changes 0 bytes
        lib_noop, rep_noop = patch_libnlappcore(orig_lib, decimal_mark=",", date_format="stock")
        bin_noop, rep_bnoop = patch_nlclient(
            orig_bin, center_language_menu=False, add_language_back_button=False, date_format="stock"
        )
        self.assertEqual(rep_noop["changed_bytes"], 0)
        self.assertEqual(rep_bnoop["changed_bytes"], 0)
        self.assertEqual(lib_noop, orig_lib)
        self.assertEqual(bin_noop, orig_bin)

        # 4. End-to-end build_from_config emits verified deploy-delta.sh
        cfg = json.loads((Path(__file__).parents[1] / "nest-config.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            rep = build_from_config(cfg, STOCK_ROOT, out, Path(__file__).parents[1] / "data/zh_CN.json")
            delta_sh = (out / "deploy-delta.sh").read_text(encoding="utf-8")
            self.assertIn(rep["libicudata"]["patched_sha256"], delta_sh)
            self.assertIn(rep["libnlappcore"]["patched_sha256"], delta_sh)
            self.assertIn(rep["nlclient"]["patched_sha256"], delta_sh)
            self.assertIn("--rollback", delta_sh)
            self.assertEqual(
                rep["total_changed_bytes"],
                rep["libicudata"]["changed_bytes"]
                + rep["libnlappcore"]["changed_bytes"]
                + rep["nlclient"]["changed_bytes"],
            )
            self.assertEqual(rep["total_changed_bytes"], 138)
            # Verify generated deploy-delta.sh passes bash -n syntax check
            import subprocess
            subprocess.run(["bash", "-n", str(out / "deploy-delta.sh")], check=True)


if __name__ == "__main__":
    unittest.main()
