"""Read j49 raw NAND into local root-slot images for inspection, without ECC correction.

The input is opened read-only. This script never accesses a USB device and never
creates a flashable NAND image. Keep its output private because firmware files
may contain device-specific settings.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import zlib


PAGE = 2048
OOB = 64
PAGE_RAW = PAGE + OOB
PAGES_PER_BLOCK = 64
BLOCK = PAGE * PAGES_PER_BLOCK
BLOCK_RAW = PAGE_RAW * PAGES_PER_BLOCK
NAND_RAW_BYTES = (256 << 20) // PAGE * PAGE_RAW
SLOTS = {"root0": (12 << 20, 46 << 20), "root1": (66 << 20, 46 << 20)}


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def strip_block(raw):
    if len(raw) != BLOCK_RAW:
        raise ValueError("Expected one complete raw NAND block")
    bad = any(raw[p * PAGE_RAW + PAGE:p * PAGE_RAW + PAGE + 2] != b"\xff\xff" for p in (0, 1))
    if bad:
        return b"\xff" * BLOCK, True
    return b"".join(raw[p * PAGE_RAW:p * PAGE_RAW + PAGE] for p in range(PAGES_PER_BLOCK)), False


def inspect_environment(file, offset):
    file.seek(offset // PAGE * PAGE_RAW)
    raw = file.read(BLOCK_RAW)
    data, bad = strip_block(raw)
    valid = not bad and zlib.crc32(data[5:]) == struct.unpack_from("<I", data)[0]
    # Only return boot order. Do not disclose the other U-Boot variables.
    result = {"offset": offset, "crc_valid": valid}
    if valid:
        values = dict(item.split(b"=", 1) for item in data[5:].split(b"\0\0", 1)[0].split(b"\0") if b"=" in item)
        result.update({"generation": data[4], "bootcmd": values.get(b"bootcmd", b"").decode("ascii", errors="replace")})
    return result


def extract(backup, output):
    if backup.stat().st_size != NAND_RAW_BYTES:
        raise ValueError("This tool accepts only a 256 MiB j49 chip with raw 2112-byte pages")
    expected = Path(str(backup) + ".sha256").read_text().split()[0]
    if sha256(backup) != expected:
        raise ValueError("Backup SHA-256 does not match its sidecar")
    if output.exists():
        raise ValueError("Output exists; preserve earlier extraction records")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="root-inspection-", dir=output.parent) as temporary:
        staged = Path(temporary) / "result"
        staged.mkdir(mode=0o700)
        report = {"input_sha256": expected, "ecc_correction": False,
                  "purpose": "local inspection; validate extracted assets against known hashes", "slots": {}}
        with backup.open("rb") as file:
            report["environment"] = [inspect_environment(file, offset) for offset in (0x340000, 0x3A0000)]
            for name, (offset, length) in SLOTS.items():
                file.seek(offset // PAGE * PAGE_RAW)
                bad_blocks = []
                path = staged / f"{name}.jffs2"
                with path.open("xb") as target:
                    for index in range(length // BLOCK):
                        data, bad = strip_block(file.read(BLOCK_RAW))
                        if bad:
                            bad_blocks.append(index)
                        target.write(data)
                path.chmod(0o600)
                report["slots"][name] = {"bytes": length, "sha256": sha256(path),
                                         "factory_bad_blocks_replaced_with_erased_data": bad_blocks}
        if sha256(backup) != expected:
            raise ValueError("Input backup changed during inspection")
        (staged / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        staged.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(extract(args.backup, args.output), indent=2))
