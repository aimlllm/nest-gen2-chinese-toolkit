"""Surgical, declarative, size-preserving binary patches for Nest Gen 2 (5.9.4-5) UI customization.

Patches two stock ARM ELF binaries cleanly (with exact byte-before checks so it
refuses to patch unknown firmware versions), driven by high-level options rather
than manual ARM assembly edits:

1. /nestlabs/lib/libnlappcore.so (up to 18 bytes changed):
   - decimal_mark: "." (0x2e, e.g. "20.5°") or "," (stock European fallback)
   - date_format:
       * "zh_cn"    -> "12月11日" / "12月11日 2026" / "2026.12.11" (en_US untouched)
       * "us_slash" -> "12/11"    / "12/11/2026"    / "2026.12.11" (en_US untouched)
       * "stock"    -> leave date formatting untouched

2. /nestlabs/sbin/nlclient (up to 70 bytes changed):
   - center_language_menu: point Page0.choiceStyle -> 0x4eceb0 (vertical center)
   - add_language_back_button: allocate GetTotalLocales() + 1 slots with native
     localized cancel/back string and clean return-2 exit handler
   - date_format ("zh_cn" / "us_slash"): patch HistoryLayer unused (0x800 && 0x10000)
     header template ("%s %s%d日" or "%s %s/%d"; en_US "%s %s %d" untouched)
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct


VALID_DECIMAL_MARKS = {".", ","}
VALID_DATE_FORMATS = {"zh_cn", "us_slash", "stock"}


def _parse_elf_load_segments(data: bytes) -> list[tuple[int, int, int]]:
    """Return list of (file_offset, vaddr, filesz) for PT_LOAD segments."""
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        raise ValueError("Input is not a 32-bit little-endian ELF binary")
    e_phoff = struct.unpack_from("<I", data, 28)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 42)
    segs = []
    for i in range(e_phnum):
        p_type, p_offset, p_vaddr, _, p_filesz = struct.unpack_from(
            "<IIIII", data, e_phoff + i * e_phentsize
        )
        if p_type == 1:  # PT_LOAD
            segs.append((p_offset, p_vaddr, p_filesz))
    return segs


def _va_to_fo(segs: list[tuple[int, int, int]], va: int) -> int:
    for fo, v, sz in segs:
        if v <= va < v + sz:
            return fo + (va - v)
    raise ValueError(f"Virtual address 0x{va:08x} not in any PT_LOAD segment")


def _arm_branch(src_va: int, dst_va: int, cond: int = 0xE, link: bool = False) -> int:
    delta = dst_va - (src_va + 8)
    if delta % 4 != 0:
        raise ValueError("Unaligned ARM branch target")
    imm24 = (delta >> 2) & 0xFFFFFF
    opcode = 0xB if link else 0xA
    return (cond << 28) | (opcode << 24) | imm24


def patch_libnlappcore(
    original: bytes,
    *,
    decimal_mark: str = ".",
    date_format: str = "zh_cn",
) -> tuple[bytes, dict]:
    """Patch decimal mark and non-en_US date formatting declaratively."""
    if decimal_mark not in VALID_DECIMAL_MARKS:
        raise ValueError(f"Unsupported decimal_mark {decimal_mark!r}; expected one of {sorted(VALID_DECIMAL_MARKS)}")
    if date_format not in VALID_DATE_FORMATS:
        raise ValueError(f"Unsupported date_format {date_format!r}; expected one of {sorted(VALID_DATE_FORMATS)}")

    segs = _parse_elf_load_segments(original)
    buf = bytearray(original)
    applied: list[str] = []

    if decimal_mark == ".":
        va, exp_word, new_word = 0x2F9F0, 0x03A0502C, 0x03A0502E
        fo = _va_to_fo(segs, va)
        actual = struct.unpack_from("<I", original, fo)[0]
        if actual != exp_word:
            raise ValueError(
                f"Unexpected instruction at libnlappcore 0x{va:05x} (decimal mark): "
                f"0x{actual:08x} != 0x{exp_word:08x}"
            )
        struct.pack_into("<I", buf, fo, new_word)
        applied.append(f"0x{va:05x}: moveq r5, #46 ('.')")

    if date_format != "stock":
        flag_patches = [
            (0x2F8C8, 0xE3C33B42, 0xE3C33A01, "bic r3, r3, #4096 (clear DMY)"),
            (0x2F8CC, 0xE3833A01, 0xE3833B42, "orr r3, r3, #67584 (set 0x10800 MDY|Chinese)"),
        ]
        for va, exp_word, new_word, desc in flag_patches:
            fo = _va_to_fo(segs, va)
            actual = struct.unpack_from("<I", original, fo)[0]
            if actual != exp_word:
                raise ValueError(
                    f"Unexpected instruction at libnlappcore 0x{va:05x} ({desc}): "
                    f"0x{actual:08x} != 0x{exp_word:08x}"
                )
            struct.pack_into("<I", buf, fo, new_word)
            applied.append(f"0x{va:05x}: {desc}")

        if date_format == "zh_cn":
            str_patches = [
                (0x39100, b"%s %d.\x00\x00", b"%s%d\xe6\x97\xa5\x00", "short date '%s%d日'"),
                (0x390D8, b"%s %d. %d\x00\x00\x00", b"%s%d\xe6\x97\xa5 %d\x00\x00", "full date '%s%d日 %d'"),
            ]
        else:  # us_slash
            str_patches = [
                (0x39100, b"%s %d.\x00\x00", b"%s/%d\x00\x00\x00", "short date '%s/%d'"),
                (0x390D8, b"%s %d. %d\x00\x00\x00", b"%s/%d/%d\x00\x00\x00\x00", "full date '%s/%d/%d'"),
            ]

        for va, exp_bytes, new_bytes, desc in str_patches:
            assert len(exp_bytes) == len(new_bytes)
            fo = _va_to_fo(segs, va)
            actual = original[fo : fo + len(exp_bytes)]
            if actual != exp_bytes:
                raise ValueError(
                    f"Unexpected rodata at libnlappcore 0x{va:05x} ({desc}): {actual!r} != {exp_bytes!r}"
                )
            buf[fo : fo + len(new_bytes)] = new_bytes
            applied.append(f"0x{va:05x}: {desc}")

    patched = bytes(buf)
    changed = sum(a != b for a, b in zip(original, patched))
    return patched, {
        "file": "nestlabs/lib/libnlappcore.so",
        "original_sha256": hashlib.sha256(original).hexdigest(),
        "patched_sha256": hashlib.sha256(patched).hexdigest(),
        "bytes": len(patched),
        "changed_bytes": changed,
        "options": {"decimal_mark": decimal_mark, "date_format": date_format},
        "patches": applied,
    }


def patch_nlclient(
    original: bytes,
    *,
    center_language_menu: bool = True,
    add_language_back_button: bool = True,
    date_format: str = "zh_cn",
) -> tuple[bytes, dict]:
    """Declaratively patch LanguageLayer centering, Back button, and HistoryLayer date header."""
    if date_format not in VALID_DATE_FORMATS:
        raise ValueError(f"Unsupported date_format {date_format!r}; expected one of {sorted(VALID_DATE_FORMATS)}")

    segs = _parse_elf_load_segments(original)
    buf = bytearray(original)
    patches: list[tuple[int, tuple[int, ...], int, str]] = []

    if center_language_menu:
        style_arr_va = 0x004ECEB0
        style_fo = _va_to_fo(segs, style_arr_va)
        for i in range(10):
            w = struct.unpack_from("<I", original, style_fo + i * 4)[0]
            if w != 0x20000000:
                raise ValueError(f"Expected 0x20000000 at 0x{style_arr_va + i*4:08x}, got 0x{w:08x}")
        patches.append(
            (0x004EE104, (0x00000000,), style_arr_va, "Page0.choiceStyle = 0x4eceb0 (vertical center)")
        )

    if add_language_back_button:
        patches.extend(
            [
                # LanguageLayer::BuildList: allocate GetTotalLocales() + 1 choices
                (0x000E90E4, (0xE1A07000,), 0xE2807001, "add r7, r0, #1"),
                # Loop end: advance r5 += 28, jump to 0xe92bc to check r4 < r7 - 1 or append Back item
                (0x000E91F0, (0xE1540007,), 0xE285501C, "add r5, r5, #28"),
                (0x000E91F4, (0xE285501C,), _arm_branch(0x000E91F4, 0x000E92BC), "b 0xe92bc"),
                (0x000E91F8, (0x0A00006E,), 0xE1A00000, "nop"),
                # After en_GB & en_US checks, jump directly to default displayName copy (0xe93f8)
                (0x000E92B8, (0xE30C1A68, 0xE30C1A58), _arm_branch(0x000E92B8, 0x000E93F8), "b 0xe93f8"),
                # Loop-end check + Back choice populator (reuses dead fr_CA branch bytes 0xe92bc..0xe92d8)
                (0x000E92BC, (0xE24B0080,), 0xE2473001, "sub r3, r7, #1"),
                (0x000E92C0, (0xE340103A,), 0xE1540003, "cmp r4, r3"),
                (0x000E92C4, (0xEBFD0C6F,), _arm_branch(0x000E92C4, 0x000E91FC, cond=0xB), "blt 0xe91fc"),
                (0x000E92C8, (0xE2502000,), 0xE5960054, "ldr r0, [r6, #0x54]"),
                (0x000E92CC, (0x0A000009,), 0xE0800005, "add r0, r0, r5"),
                (0x000E92D0, (0xE5969054,), 0xE2861038, "add r1, r6, #0x38 (0x4f7540 cancel/back nlString)"),
                (0x000E92D4, (0xE24B0064,), _arm_branch(0x000E92D4, 0x0002A55C, link=True), "bl nlString::operator="),
                (0x000E92D8, (0xE0899005,), _arm_branch(0x000E92D8, 0x000E93B8), "b 0xe93b8"),
                # HandleEvent on Page 0: clicking Back item (index >= total locales) returns 2 to exit
                (0x000E983C, (0xE58D0000,), 0xE3A04002, "mov r4, #2 (exit LanguageLayer cleanly)"),
                (0x000E9840, (0xE30E27D8, 0xE30E27C8), _arm_branch(0x000E9840, 0x000E9830), "b 0xe9830"),
            ]
        )

    for va, exp_words, new_word, desc in patches:
        fo = _va_to_fo(segs, va)
        actual = struct.unpack_from("<I", original, fo)[0]
        if actual not in exp_words:
            exp_fmt = "/".join(f"0x{w:08x}" for w in exp_words)
            raise ValueError(
                f"Mismatch at nlclient 0x{va:08x} ({desc}): got 0x{actual:08x}, expected {exp_fmt}"
            )
        struct.pack_into("<I", buf, fo, new_word)

    applied = [f"0x{va:08x}: {desc}" for va, _, _, desc in patches]
    patch_count = len(patches)

    if date_format != "stock":
        # Decode exact .rodata VA from movw/movt at 0xb91d4 / 0xb91dc (auto-adapts to 16-byte shift)
        movw_w = struct.unpack_from("<I", original, _va_to_fo(segs, 0x000B91D4))[0]
        movt_w = struct.unpack_from("<I", original, _va_to_fo(segs, 0x000B91DC))[0]
        if (movw_w & 0xFFF0F000) != 0xE3003000 or (movt_w & 0xFFF0F000) != 0xE3403000:
            raise ValueError(f"Unexpected movw/movt at nlclient 0xb91d4/0xb91dc: 0x{movw_w:08x}/0x{movt_w:08x}")
        lo16 = ((movw_w >> 4) & 0xF000) | (movw_w & 0xFFF)
        hi16 = ((movt_w >> 4) & 0xF000) | (movt_w & 0xFFF)
        hist_fmt_va = (hi16 << 16) | lo16
        hist_fmt_fo = _va_to_fo(segs, hist_fmt_va)
        exp_hist = b"%s %s %d.\x00\x00\x00"
        if date_format == "zh_cn":
            new_hist = b"%s %s%d\xe6\x97\xa5\x00\x00"
            desc = "HistoryLayer header '%s %s%d日'"
        else:  # us_slash
            new_hist = b"%s %s/%d\x00\x00\x00\x00"
            desc = "HistoryLayer header '%s %s/%d'"
        assert len(exp_hist) == len(new_hist)
        if original[hist_fmt_fo : hist_fmt_fo + len(exp_hist)] != exp_hist:
            raise ValueError(
                f"Unexpected HistoryLayer format at 0x{hist_fmt_va:08x}: "
                f"{original[hist_fmt_fo : hist_fmt_fo + len(exp_hist)]!r}"
            )
        buf[hist_fmt_fo : hist_fmt_fo + len(new_hist)] = new_hist
        applied.append(f"0x{hist_fmt_va:08x}: {desc}")
        patch_count += 1

    patched = bytes(buf)
    changed = sum(a != b for a, b in zip(original, patched))
    return patched, {
        "file": "nestlabs/sbin/nlclient",
        "original_sha256": hashlib.sha256(original).hexdigest(),
        "patched_sha256": hashlib.sha256(patched).hexdigest(),
        "bytes": len(patched),
        "changed_bytes": changed,
        "patch_count": patch_count,
        "options": {
            "center_language_menu": center_language_menu,
            "add_language_back_button": add_language_back_button,
            "date_format": date_format,
        },
        "patches": applied,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-root", type=Path, required=True, help="Path to stock Nest 5.9.4-5 rootfs")
    parser.add_argument("--output-dir", type=Path, required=True, help="Output directory for patched binaries")
    parser.add_argument("--decimal-mark", choices=sorted(VALID_DECIMAL_MARKS), default=".")
    parser.add_argument("--date-format", choices=sorted(VALID_DATE_FORMATS), default="zh_cn")
    parser.add_argument("--no-center-language-menu", action="store_true")
    parser.add_argument("--no-language-back-button", action="store_true")
    args = parser.parse_args()

    out_lib = args.output_dir / "nestlabs/lib/libnlappcore.so"
    out_bin = args.output_dir / "nestlabs/sbin/nlclient"
    out_lib.parent.mkdir(parents=True, exist_ok=True)
    out_bin.parent.mkdir(parents=True, exist_ok=True)

    lib_bytes, lib_rep = patch_libnlappcore(
        (args.stock_root / "nestlabs/lib/libnlappcore.so").read_bytes(),
        decimal_mark=args.decimal_mark,
        date_format=args.date_format,
    )
    bin_bytes, bin_rep = patch_nlclient(
        (args.stock_root / "nestlabs/sbin/nlclient").read_bytes(),
        center_language_menu=not args.no_center_language_menu,
        add_language_back_button=not args.no_language_back_button,
        date_format=args.date_format,
    )

    out_lib.write_bytes(lib_bytes)
    out_bin.write_bytes(bin_bytes)

    report = {"libnlappcore": lib_rep, "nlclient": bin_rep}
    (args.output_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
