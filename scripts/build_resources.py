"""Build an offline zh_CN resource overlay from a locally supplied stock rootfs."""

import argparse
import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
import plistlib
import re
import tempfile


STRINGS = re.compile(r'^"([^"\n]+)"\s*=\s*"((?:\\.|[^"\\])*)";', re.MULTILINE)
FORMAT = re.compile(r'%(?:\d+\$)?[-+#0 ]*(?:\d+|\*)?(?:\.(?:\d+|\*))?(?:hh|ll|[hljztL])?[diuoxXfFeEgGaAcsp@%]')


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def private_characters(text):
    return Counter(char for char in text if 0xE000 <= ord(char) <= 0xF8FF)


def same_parameters(original, translated):
    before, after = FORMAT.findall(original), FORMAT.findall(translated)
    if Counter(before) != Counter(after):
        return False
    # Unnumbered printf arguments cannot be reordered safely. Positional ones
    # can, provided the exact indexed specifiers and multiplicity are retained.
    sequential = lambda tokens: [t for t in tokens if t != "%%" and not re.match(r"%\d+\$", t)]
    return sequential(before) == sequential(after)


def translate(source, translations):
    records = STRINGS.findall(source)
    keys = [key for key, _ in records]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate source string keys")
    unknown = translations.keys() - set(keys)
    if unknown:
        raise ValueError(f"Unknown translation keys: {sorted(unknown)}")

    def replace(match):
        key, raw_value = match.groups()
        if key not in translations:
            return match.group(0)
        original = ast.literal_eval('"' + raw_value + '"')
        value = translations[key]
        if not same_parameters(original, value):
            raise ValueError(f"Format parameters changed for {key}")
        if private_characters(original) != private_characters(value):
            raise ValueError(f"Private-use icon changed for {key}")
        return f'"{key}" = {json.dumps(value, ensure_ascii=False)};'

    result = STRINGS.sub(replace, source)
    if [key for key, _ in STRINGS.findall(result)] != keys:
        raise ValueError("Output string keys differ")
    return result, len(keys)


def glyph_shape(font, glyph_name):
    coordinates, endpoints, flags = font["glyf"][glyph_name].getCoordinates(font["glyf"])
    return list(coordinates), list(endpoints), list(flags)


def extend_font(original_path, chinese_path, codepoints, weight, output_path):
    from fontTools import subset
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    original = TTFont(original_path)
    original_map = original.getBestCmap()
    chinese = TTFont(chinese_path)
    missing = codepoints - original_map.keys()
    absent = missing - chinese.getBestCmap().keys()
    if absent:
        raise ValueError(f"Chinese font lacks codepoints: {sorted(absent)}")
    if original["head"].unitsPerEm != chinese["head"].unitsPerEm:
        raise ValueError("Font units per em differ")

    options = subset.Options()
    options.layout_features = []
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(unicodes=missing)
    subsetter.subset(chinese)
    if "fvar" in chinese:
        instantiateVariableFont(chinese, {"wght": weight}, inplace=True)
    for table in ("GSUB", "GPOS", "GDEF", "BASE", "STAT"):
        if table in chinese:
            del chinese[table]
    # Append glyphs to the original font instead of a general font merge. This
    # retains existing glyph IDs, legacy cmaps, hint programs, kerning and layout
    # tables, including the private-use Nest icons. Chinese glyphs are flattened
    # and unhinted so they cannot reference the original font's hint functions.
    merged = TTFont(original_path, recalcTimestamp=False)
    order = merged.getGlyphOrder()[:]
    chinese_map = chinese.getBestCmap()
    glyph_set = chinese.getGlyphSet()
    additions = {}
    imported = {}
    for codepoint in sorted(missing):
        source_glyph = chinese_map[codepoint]
        if source_glyph not in imported:
            target_glyph = f"zh.u{codepoint:06X}"
            if target_glyph in order:
                raise ValueError(f"Glyph name collision: {target_glyph}")
            recording = DecomposingRecordingPen(glyph_set)
            glyph_set[source_glyph].draw(recording)
            pen = TTGlyphPen(None)
            recording.replay(pen)
            merged["glyf"][target_glyph] = pen.glyph()
            merged["hmtx"].metrics[target_glyph] = chinese["hmtx"].metrics[source_glyph]
            imported[source_glyph] = target_glyph
            order.append(target_glyph)
        additions[codepoint] = imported[source_glyph]
    if any(cp > 0xFFFF for cp in additions):
        raise ValueError("This probe requires BMP characters for legacy cmap compatibility")
    merged.setGlyphOrder(order)
    for table in merged["cmap"].tables:
        if table.isUnicode() and table.format in (4, 12):
            table.cmap.update(additions)
    merged["OS/2"].usLastCharIndex = max([merged["OS/2"].usLastCharIndex, *additions])
    merged.save(output_path)
    checked = TTFont(output_path)
    checked_map = checked.getBestCmap()
    if checked.getGlyphOrder()[:len(original.getGlyphOrder())] != original.getGlyphOrder():
        raise ValueError("Original glyph IDs changed")
    for tag in ("fpgm", "prep", "cvt ", "kern", "GSUB", "GPOS"):
        if tag in original and original.getTableData(tag) != checked.getTableData(tag):
            raise ValueError(f"Original font table changed: {tag}")
    for glyph in original.getGlyphOrder():
        if original["hmtx"].metrics[glyph] != checked["hmtx"].metrics[glyph]:
            raise ValueError(f"Original advance changed: {glyph}")
        if glyph_shape(original, glyph) != glyph_shape(checked, glyph):
            raise ValueError(f"Original glyph changed: {glyph}")
        original_program = getattr(original["glyf"][glyph], "program", None)
        result_program = getattr(checked["glyf"][glyph], "program", None)
        if (original_program.getBytecode() if original_program else b"") != (result_program.getBytecode() if result_program else b""):
            raise ValueError(f"Original glyph instructions changed: {glyph}")
    for codepoint, glyph in original_map.items():
        result_glyph = checked_map[codepoint]
        if original["hmtx"].metrics[glyph] != checked["hmtx"].metrics[result_glyph]:
            raise ValueError(f"Original advance changed: U+{codepoint:04X}")
        if glyph_shape(original, glyph) != glyph_shape(checked, result_glyph):
            raise ValueError(f"Original glyph changed: U+{codepoint:04X}")
    if codepoints - checked_map.keys():
        raise ValueError("Merged font lacks translated characters")
    return {
        "original_sha256": sha256(original_path),
        "output_sha256": sha256(output_path),
        "original_mappings_verified": len(original_map),
        "original_glyphs_verified": len(original.getGlyphOrder()),
        "original_layout_and_hint_tables_verified": True,
        "private_use_mappings_verified": sum(0xE000 <= cp <= 0xF8FF for cp in original_map),
        "added_mappings": len(checked_map) - len(original_map),
        "original_bytes": original_path.stat().st_size,
        "output_bytes": output_path.stat().st_size,
    }


def build(stock_root, chinese_font, translations_path, output, locale_glyphs_path):
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    translations = json.loads(translations_path.read_text())
    locale_root = stock_root / "nestlabs/share/client/locales"
    english_path = locale_root / "en_US.lproj/Localizable.strings"
    translated, count = translate(english_path.read_text(), translations)
    info = plistlib.loads((locale_root / "Info.plist").read_bytes())
    locales = info["CFBundleLocalizations"]
    if "zh_CN" in locales:
        raise ValueError("The input already registers zh_CN")
    locales.append("zh_CN")
    locale_text = locale_glyphs_path.read_text()
    codepoints = {ord(char) for value in [*translations.values(), locale_text] for char in value if ord(char) >= 0x20}
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="nest-zh-", dir=output.parent) as directory:
        scratch = Path(directory)
        overlay = scratch / "result/overlay"
        target_locales = overlay / "nestlabs/share/client/locales"
        target_chinese = target_locales / "zh_CN.lproj"
        target_chinese.mkdir(parents=True)
        (target_chinese / "Localizable.strings").write_text(translated)
        (target_locales / "Info.plist").write_bytes(plistlib.dumps(info))
        target_fonts = overlay / "nestlabs/share/fonts"
        target_fonts.mkdir(parents=True)
        fonts = {}
        for style, weight in (("Regular", 400), ("Bold", 700)):
            filename = f"AkkuratNest-{style}.ttf"
            fonts[filename] = extend_font(
                stock_root / "nestlabs/share/fonts" / filename,
                chinese_font, codepoints, weight, target_fonts / filename,
            )
        report = {
            "status": "offline-prototype",
            "source_english_sha256": sha256(english_path),
            "source_locale_info_sha256": sha256(locale_root / "Info.plist"),
            "chinese_font_sha256": sha256(chinese_font),
            "locale_glyphs_sha256": sha256(locale_glyphs_path),
            "locale_dynamic_characters": "".join(sorted({c for c in locale_text if not c.isspace()})),
            "source_key_count": count,
            "translated_key_count": len(translations),
            "coverage_percent": round(len(translations) / count * 100, 2),
            "fonts": fonts,
            "device_validation": "pending",
            "nle_integration": "resource overlay inherits the base system network configuration",
            "input_config_sha256": {
                name: sha256(stock_root / "etc/nestlabs" / name)
                for name in ("client.config", "product.config")
            },
            "files": {
                str(path.relative_to(overlay)): {"sha256": sha256(path), "bytes": path.stat().st_size}
                for path in sorted(overlay.rglob("*")) if path.is_file()
            },
        }
        (scratch / "result/report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        (scratch / "result").rename(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-root", type=Path, required=True)
    parser.add_argument("--chinese-font", type=Path, required=True)
    parser.add_argument("--translations", type=Path, default=Path(__file__).parents[1] / "data/zh_CN.json")
    parser.add_argument("--locale-glyphs", type=Path, default=Path(__file__).parents[1] / "data/locale_glyphs.txt")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build(args.stock_root, args.chinese_font, args.translations, args.output, args.locale_glyphs)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
