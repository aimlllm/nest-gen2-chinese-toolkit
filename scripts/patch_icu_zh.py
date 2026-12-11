"""Patch stock Nest Gen 2 libicudata.so.44.1 to add icudt44l/lang/zh.res.

Stock Nest 5.9.4-5 strips icudt44l/lang/zh.res from libicudata.so.44.1, causing
CoreFoundation's CFLocaleCopyDisplayNameForPropertyValue("zh_CN", language, "zh")
to hit U_USING_DEFAULT_WARNING (-127) and return NULL. As a result, nlclient's
Settings -> Language menu cannot display a label for zh_CN.

This tool performs a size-preserving, ELF-layout-preserving in-place patch inside
.rodata (icudt44_dat):
  1. Renames the unused icudt44l/lang/de.res TOC entry to icudt44l/lang/zh.res
     (identical 20-byte length) and re-sorts the 57-entry ICU TOC array.
  2. Writes UTF-16LE labels for "zh" (default "简体中文") and "en" (default "英文")
     inside the unshared 22-byte Languages["zh"] ("Chinesisch\\0") slot of that
     bundle, updating Languages["en"]'s 16-bit string offset to point to "英文\\0".
  3. Updates icudt44l/lang/res_index.res InstalledLocales ("de" -> "zh", re-sorted).
  4. Independently decodes and verifies the resulting ELF + ICU ResB v2.0 tables.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct


U_DATA_MAGIC = (0xDA, 0x27)
OLD_ENTRY = "icudt44l/lang/de.res"
NEW_ENTRY = "icudt44l/lang/zh.res"


def _find_rodata_section(data: bytes) -> tuple[int, int]:
    """Return (file_offset, size) of the .rodata section from a 32-bit LE ELF."""
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        raise ValueError("Input is not a 32-bit little-endian ELF binary")
    e_shoff = struct.unpack_from("<I", data, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 46)
    shstr_off = struct.unpack_from("<I", data, e_shoff + e_shstrndx * e_shentsize + 16)[0]
    for idx in range(e_shnum):
        ent = e_shoff + idx * e_shentsize
        sh_name, _, _, _, sh_offset, sh_size = struct.unpack_from("<IIIIII", data, ent)
        end = data.index(b"\x00", shstr_off + sh_name)
        name = data[shstr_off + sh_name : end].decode("ascii", errors="replace")
        if name == ".rodata":
            return sh_offset, sh_size
    raise ValueError("ELF .rodata section not found")


def _parse_icu_toc(data: bytes, rodata_off: int) -> tuple[int, list[tuple[str, int, int]]]:
    hdr_size, m1, m2 = struct.unpack_from("<HBB", data, rodata_off)
    if (m1, m2) != U_DATA_MAGIC:
        raise ValueError(f"Unexpected ICU UData magic: 0x{m1:02x} 0x{m2:02x}")
    if data[rodata_off + 12 : rodata_off + 16] != b"CmnD":
        raise ValueError("ICU .rodata payload is not a common .dat (CmnD) archive")
    toc_off = rodata_off + hdr_size
    count = struct.unpack_from("<I", data, toc_off)[0]
    entries: list[tuple[str, int, int]] = []
    for i in range(count):
        noff, doff = struct.unpack_from("<II", data, toc_off + 4 + i * 8)
        s_start = toc_off + noff
        s_end = data.index(b"\x00", s_start)
        name = data[s_start:s_end].decode("ascii")
        entries.append((name, noff, doff))
    return toc_off, entries


def _entry_slice(data: bytes, toc_off: int, entries: list[tuple[str, int, int]], name: str) -> tuple[int, int]:
    # Data offsets are not guaranteed monotonic with TOC order after renaming, so sort by doff.
    by_doff = sorted((doff, n) for n, _, doff in entries)
    for idx, (doff, n) in enumerate(by_doff):
        if n == name:
            nxt = by_doff[idx + 1][0] if idx + 1 < len(by_doff) else len(data) - toc_off
            return toc_off + doff, nxt - doff
    raise KeyError(f"ICU entry not found: {name}")


def _decode_lang_bundle(data: bytes, bundle_off: int, bundle_sz: int, pool_payload: bytes) -> dict:
    chunk = data[bundle_off : bundle_off + bundle_sz]
    uh_sz, m1, m2 = struct.unpack_from("<HBB", chunk, 0)
    if (m1, m2) != U_DATA_MAGIC or chunk[12:16] != b"ResB":
        raise ValueError("Entry is not a valid ICU ResB bundle")
    payload = chunk[uh_sz:]
    root_res = struct.unpack_from("<I", payload, 0)[0]
    indexes = struct.unpack_from("<8I", payload, 4)
    keys_top = indexes[1] * 4
    pool_hdr_end = (1 + struct.unpack_from("<I", pool_payload, 4)[0]) * 4

    def get_key(k: int) -> str:
        o = pool_hdr_end + k
        return pool_payload[o : pool_payload.index(b"\x00", o)].decode("ascii")

    def read_str_v2(u16_off: int) -> tuple[str, int, int]:
        boff = keys_top + u16_off * 2
        first = struct.unpack_from("<H", payload, boff)[0]
        if (first & 0xFC00) != 0xDC00:
            p = boff
            while struct.unpack_from("<H", payload, p)[0] != 0:
                p += 2
            return payload[boff:p].decode("utf-16le"), boff, p + 2
        length = first & 0x3FF
        return payload[boff + 2 : boff + 2 + length * 2].decode("utf-16le"), boff, boff + 2 + length * 2

    root_type = root_res >> 28
    if root_type != 2:
        raise ValueError(f"Expected root URES_TABLE (2), got {root_type}")
    r_boff = (root_res & 0x0FFFFFFF) * 4
    rn = struct.unpack_from("<H", payload, r_boff)[0]
    rk = struct.unpack_from(f"<{rn}H", payload, r_boff + 2)
    rval_off = r_boff + 2 + rn * 2
    if rval_off % 4:
        rval_off += 2
    rv = struct.unpack_from(f"<{rn}I", payload, rval_off)

    languages_res = None
    for k, v in zip(rk, rv):
        if get_key(k) == "Languages":
            languages_res = v
            break
    if languages_res is None or (languages_res >> 28) != 5:
        raise ValueError("Languages TABLE16 not found in bundle")

    lb = keys_top + (languages_res & 0x0FFFFFFF) * 2
    ln = struct.unpack_from("<H", payload, lb)[0]
    lk = struct.unpack_from(f"<{ln}H", payload, lb + 2)
    lv_off = lb + 2 + ln * 2
    lv = struct.unpack_from(f"<{ln}H", payload, lv_off)

    items = {}
    for idx, (kk, vv) in enumerate(zip(lk, lv)):
        key = get_key(kk)
        text, s0, s1 = read_str_v2(vv)
        items[key] = {
            "text": text,
            "u16_off": vv,
            "payload_start": s0,
            "payload_end": s1,
            "file_start": bundle_off + uh_sz + s0,
            "file_end": bundle_off + uh_sz + s1,
            "val_file_off": bundle_off + uh_sz + lv_off + idx * 2,
        }
    return {
        "uh_sz": uh_sz,
        "keys_top": keys_top,
        "pool_checksum": indexes[7],
        "languages": items,
    }


def _decode_res_index(data: bytes, off: int, sz: int) -> tuple[int, list[tuple[str, int, int]]]:
    """Decode InstalledLocales key table inside icudt44l/lang/res_index.res."""
    chunk = data[off : off + sz]
    uh_sz = struct.unpack_from("<H", chunk, 0)[0]
    payload = chunk[uh_sz:]
    root_res = struct.unpack_from("<I", payload, 0)[0]
    r_boff = (root_res & 0x0FFFFFFF) * 4
    rn = struct.unpack_from("<H", payload, r_boff)[0]
    rk = struct.unpack_from(f"<{rn}H", payload, r_boff + 2)
    rval_off = r_boff + 2 + rn * 2
    if rval_off % 4:
        rval_off += 2
    rv = struct.unpack_from(f"<{rn}I", payload, rval_off)

    installed_res = None
    for k, v in zip(rk, rv):
        end = payload.index(b"\x00", k)
        if payload[k:end].decode("ascii") == "InstalledLocales":
            installed_res = v
            break
    if installed_res is None or (installed_res >> 28) != 5:
        raise ValueError("InstalledLocales TABLE16 not found in lang/res_index.res")

    # For res_index.res (format 2.0 without pool), TABLE16 offset is in 16-bit units from byte 0 of payload?
    # Wait: indexes[1] * 4 = 0x10 * 4 = 0x40, installed_res off = 0x00000001 -> Wait: 0x40 + 0 = 0x40!
    indexes = struct.unpack_from("<7I", payload, 4)
    keys_top = indexes[1] * 4
    tb = keys_top + (installed_res & 0x0FFFFFFF) * 2 - 2  # verify via direct offset check
    # Actually let's check both keys_top + off*2 and off*2 explicitly:
    cand = keys_top + (installed_res & 0x0FFFFFFF) * 2
    # In lang/res_index.res: installed_res = 0x50000001 ->Wait: 0x50000000 is TABLE16 at offset 0 of 16-bit units!
    # Wait: earlier raw hex ended with `0100 2000 0100 0050` -> little-endian 0x50000001? No, 0x50000001 is at byte 0x62!
    # Let's check exact byte offset where count=6 (06 00) lives: keys_top = 0x40!
    if struct.unpack_from("<H", payload, keys_top)[0] == 6:
        tb = keys_top
    elif struct.unpack_from("<H", payload, cand)[0] == 6:
        tb = cand
    else:
        raise ValueError("Could not locate InstalledLocales count in lang/res_index.res")

    n = struct.unpack_from("<H", payload, tb)[0]
    koffs = struct.unpack_from(f"<{n}H", payload, tb + 2)
    keys = []
    for koff in koffs:
        end = payload.index(b"\x00", koff)
        keys.append((payload[koff:end].decode("ascii"), koff, off + uh_sz + koff))
    return off + uh_sz + tb + 2, keys


def verify_patched_icudata(
    original: bytes,
    patched: bytes,
    zh_label: str = "简体中文",
    en_label: str = "英文",
) -> dict:
    if len(patched) != len(original):
        raise ValueError(f"ELF size changed: {len(original)} -> {len(patched)}")

    ro_off, ro_sz = _find_rodata_section(original)
    if patched[:ro_off] != original[:ro_off] or patched[ro_off + ro_sz :] != original[ro_off + ro_sz :]:
        raise ValueError("Bytes outside .rodata were modified")

    toc_off, entries = _parse_icu_toc(patched, ro_off)
    names = [n for n, _, _ in entries]
    if names != sorted(names):
        raise ValueError("Patched ICU TOC is not strictly sorted")
    if OLD_ENTRY in names:
        raise ValueError(f"{OLD_ENTRY} still present in TOC")
    if NEW_ENTRY not in names:
        raise ValueError(f"{NEW_ENTRY} missing from TOC")

    pool_off, pool_sz = _entry_slice(patched, toc_off, entries, "icudt44l/lang/pool.res")
    pool_uh = struct.unpack_from("<H", patched, pool_off)[0]
    pool_payload = patched[pool_off + pool_uh : pool_off + pool_sz]

    zh_off, zh_sz = _entry_slice(patched, toc_off, entries, NEW_ENTRY)
    zh_info = _decode_lang_bundle(patched, zh_off, zh_sz, pool_payload)
    if zh_info["languages"]["zh"]["text"] != zh_label:
        raise ValueError(f"Expected zh label {zh_label!r}, got {zh_info['languages']['zh']['text']!r}")
    if zh_info["languages"]["en"]["text"] != en_label:
        raise ValueError(f"Expected en label {en_label!r}, got {zh_info['languages']['en']['text']!r}")

    en_off, en_sz = _entry_slice(patched, toc_off, entries, "icudt44l/lang/en.res")
    if patched[en_off : en_off + en_sz] != original[en_off : en_off + en_sz]:
        raise ValueError("icudt44l/lang/en.res was unexpectedly modified")
    en_info = _decode_lang_bundle(patched, en_off, en_sz, pool_payload)
    if en_info["languages"]["en"]["text"] != "English" or en_info["languages"]["zh"]["text"] != "Chinese":
        raise ValueError("icudt44l/lang/en.res verification failed")

    ri_off, ri_sz = _entry_slice(patched, toc_off, entries, "icudt44l/lang/res_index.res")
    _, ri_keys = _decode_res_index(patched, ri_off, ri_sz)
    ri_names = [k for k, _, _ in ri_keys]
    if ri_names != sorted(ri_names) or "zh" not in ri_names or "en" not in ri_names:
        raise ValueError(f"Invalid lang/res_index.res InstalledLocales: {ri_names}")

    changed_bytes = sum(a != b for a, b in zip(original, patched))
    return {
        "original_sha256": hashlib.sha256(original).hexdigest(),
        "patched_sha256": hashlib.sha256(patched).hexdigest(),
        "bytes": len(patched),
        "changed_bytes": changed_bytes,
        "toc_entries": len(entries),
        "zh_display_in_zh": zh_info["languages"]["zh"]["text"],
        "en_display_in_zh": zh_info["languages"]["en"]["text"],
        "en_display_in_en": en_info["languages"]["en"]["text"],
        "zh_display_in_en": en_info["languages"]["zh"]["text"],
        "lang_res_index": ri_names,
    }


def patch_icudata(
    original: bytes,
    zh_label: str = "简体中文",
    en_label: str = "英文",
) -> tuple[bytes, dict]:
    ro_off, _ = _find_rodata_section(original)
    toc_off, entries = _parse_icu_toc(original, ro_off)

    names = [n for n, _, _ in entries]
    if NEW_ENTRY in names:
        raise ValueError(f"Input already contains {NEW_ENTRY}")
    if OLD_ENTRY not in names:
        raise ValueError(f"Input lacks expected {OLD_ENTRY}")
    if len(OLD_ENTRY) != len(NEW_ENTRY):
        raise ValueError("TOC entry length mismatch")

    buf = bytearray(original)

    # 1. Decode pool & de.res BEFORE mutating so we verify exact slot boundaries and zero overlaps.
    pool_off, pool_sz = _entry_slice(original, toc_off, entries, "icudt44l/lang/pool.res")
    pool_uh = struct.unpack_from("<H", original, pool_off)[0]
    pool_payload = original[pool_off + pool_uh : pool_off + pool_sz]

    de_off, de_sz = _entry_slice(original, toc_off, entries, OLD_ENTRY)
    de_info = _decode_lang_bundle(original, de_off, de_sz, pool_payload)
    zh_item = de_info["languages"]["zh"]
    en_item = de_info["languages"]["en"]

    slot_start = zh_item["file_start"]
    slot_end = zh_item["file_end"]
    slot_len = slot_end - slot_start

    # Ensure no other language entry overlaps the zh slot (no suffix sharing).
    for lang_key, info in de_info["languages"].items():
        if lang_key == "zh":
            continue
        if info["file_start"] < slot_end and info["file_end"] > slot_start:
            raise ValueError(f"Languages['zh'] slot overlaps with Languages[{lang_key!r}]")

    zh_enc = (zh_label + "\x00").encode("utf-16le")
    en_enc = (en_label + "\x00").encode("utf-16le")
    if len(zh_enc) + len(en_enc) > slot_len:
        raise ValueError(
            f"Combined UTF-16LE labels ({len(zh_enc) + len(en_enc)} bytes) exceed slot ({slot_len} bytes)"
        )

    # 2. Write "简体中文\0" + "英文\0" + NUL padding into the dedicated Languages["zh"] slot,
    #    and retarget Languages["en"]'s 16-bit offset in TABLE16 to "英文\0".
    packed = zh_enc + en_enc + b"\x00" * (slot_len - len(zh_enc) - len(en_enc))
    buf[slot_start:slot_end] = packed

    en_payload_off = zh_item["payload_start"] + len(zh_enc)
    if (en_payload_off - de_info["keys_top"]) % 2 != 0:
        raise ValueError("Unaligned UTF-16 offset for en label")
    en_u16_off = (en_payload_off - de_info["keys_top"]) // 2
    struct.pack_into("<H", buf, en_item["val_file_off"], en_u16_off)

    # 3. Rename TOC entry string "icudt44l/lang/de.res" -> "icudt44l/lang/zh.res" and re-sort TOC.
    new_entries = []
    for name, noff, doff in entries:
        if name == OLD_ENTRY:
            s_off = toc_off + noff
            assert buf[s_off : s_off + len(OLD_ENTRY) + 1] == OLD_ENTRY.encode("ascii") + b"\x00"
            buf[s_off : s_off + len(NEW_ENTRY)] = NEW_ENTRY.encode("ascii")
            new_entries.append((NEW_ENTRY, noff, doff))
        else:
            new_entries.append((name, noff, doff))
    new_entries.sort(key=lambda item: item[0])
    for i, (_, noff, doff) in enumerate(new_entries):
        struct.pack_into("<II", buf, toc_off + 4 + i * 8, noff, doff)

    # 4. Update lang/res_index.res ("de" -> "zh", keep InstalledLocales keys strictly sorted).
    ri_off, ri_sz = _entry_slice(original, toc_off, entries, "icudt44l/lang/res_index.res")
    karr_file_off, ri_keys = _decode_res_index(original, ri_off, ri_sz)
    updated_ri = []
    for key, koff, foff in ri_keys:
        if key == "de":
            assert buf[foff : foff + 3] == b"de\x00"
            buf[foff : foff + 2] = b"zh"
            updated_ri.append(("zh", koff))
        else:
            updated_ri.append((key, koff))
    updated_ri.sort(key=lambda item: item[0])
    for i, (_, koff) in enumerate(updated_ri):
        struct.pack_into("<H", buf, karr_file_off + i * 2, koff)

    patched = bytes(buf)
    report = verify_patched_icudata(original, patched, zh_label=zh_label, en_label=en_label)
    return patched, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Path to stock libicudata.so.44.1")
    parser.add_argument("--output", type=Path, required=True, help="Path to write patched libicudata.so.44.1")
    parser.add_argument("--zh-label", default="简体中文", help="Chinese display name for zh_CN")
    parser.add_argument("--en-label", default="英文", help="Chinese display name for en")
    args = parser.parse_args()

    original = args.input.read_bytes()
    patched, report = patch_icudata(original, zh_label=args.zh_label, en_label=args.en_label)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(patched)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
