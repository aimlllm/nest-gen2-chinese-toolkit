"""Verify a built overlay against its actual source resources and manifest."""

import argparse
import ast
import json
from pathlib import Path
import plistlib

from fontTools.ttLib import TTFont

from build_resources import STRINGS, private_characters, same_parameters, sha256


EXPECTED_PATHS = {
    "nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings",
    "nestlabs/share/client/locales/Info.plist",
    "nestlabs/share/fonts/AkkuratNest-Regular.ttf",
    "nestlabs/share/fonts/AkkuratNest-Bold.ttf",
}


def verify(stock_root, artifact):
    overlay = artifact / "overlay"
    report = json.loads((artifact / "report.json").read_text())
    paths = {str(p.relative_to(overlay)) for p in overlay.rglob("*") if p.is_file()}
    assert paths == EXPECTED_PATHS, "Unexpected files, potentially including network configuration"
    assert set(report["files"]) == EXPECTED_PATHS
    for name, details in report["files"].items():
        assert sha256(overlay / name) == details["sha256"], f"File hash mismatch: {name}"
    for name, expected in report["input_config_sha256"].items():
        assert sha256(stock_root / "etc/nestlabs" / name) == expected, f"Input configuration changed: {name}"
    root = Path("nestlabs/share/client/locales")
    original_info = plistlib.loads((stock_root / root / "Info.plist").read_bytes())
    assert sha256(stock_root / root / "Info.plist") == report["source_locale_info_sha256"]
    result_info = plistlib.loads((overlay / root / "Info.plist").read_bytes())
    assert result_info["CFBundleLocalizations"] == original_info["CFBundleLocalizations"] + ["zh_CN"]
    decode = lambda raw: ast.literal_eval('"' + raw + '"')
    original = dict(STRINGS.findall((stock_root / root / "en_US.lproj/Localizable.strings").read_text()))
    assert sha256(stock_root / root / "en_US.lproj/Localizable.strings") == report["source_english_sha256"]
    result = dict(STRINGS.findall((overlay / root / "zh_CN.lproj/Localizable.strings").read_text()))
    assert set(original) == set(result), "Original UI string IDs changed"
    for key in original:
        before, after = decode(original[key]), decode(result[key])
        assert same_parameters(before, after), f"Format changed: {key}"
        assert private_characters(before) == private_characters(after), f"Icon changed: {key}"
    assert "accountlayer.getkey.choice" in result, "Pairing entry lost"
    assert "accountscreen.account.aw" in result, "Account menu lost"
    required = {ord(c) for c in report["locale_dynamic_characters"]}
    for raw in result.values():
        required.update(ord(c) for c in decode(raw) if ord(c) >= 0x20)
    for name in report["fonts"]:
        font = TTFont(overlay / "nestlabs/share/fonts" / name)
        assert not required - font.getBestCmap().keys(), f"Missing UI or locale glyphs: {name}"
    return {"keys_verified": len(result), "overlay_files_verified": len(paths),
            "network_and_product_config": "input hashes unchanged; absent from overlay",
            "runtime_nle_pairing": "not tested"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-root", type=Path, required=True)
    parser.add_argument("--artifact", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.stock_root, args.artifact), ensure_ascii=False, indent=2))
