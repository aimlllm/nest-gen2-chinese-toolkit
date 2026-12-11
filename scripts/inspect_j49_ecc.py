# SPDX-License-Identifier: GPL-3.0-only
# Modified 2026-12-10; see third_party/unfr0zen/NOTICE.md and LICENSE.
"""Read-only j49 root correction and allowlisted asset verification, never USB.

Derived JFFS2 files are inspection artifacts, not flash/restore inputs. This tool
reads only root0/root1, never environments or device settings. A failed run has
status=failed, exits nonzero and retains its report in the new private directory.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from j49_bch import ECC_BYTES, ECC_OFFSET, PAGE, PAGE_RAW, SECTOR, correct_sector
from j49_jffs2 import Filesystem

BLOCK = PAGE * 64
BLOCK_RAW = PAGE_RAW * 64
NAND_RAW_BYTES = (256 << 20) // PAGE * PAGE_RAW
SLOTS = {"root0": (12 << 20, 46 << 20), "root1": (66 << 20, 46 << 20)}
LOCALES = ("de_DE", "en_GB", "en_US", "es_ES", "es_US", "fr_CA", "fr_FR", "it_IT", "nl_NL")
ASSETS = [f"nestlabs/share/fonts/AkkuratNest-{weight}.ttf" for weight in ("Bold", "Regular")]
ASSETS += ["nestlabs/share/client/locales/Info.plist"]
ASSETS += [f"nestlabs/share/client/locales/{locale}.lproj/Localizable.strings" for locale in LOCALES]
BINARIES = ["nestlabs/sbin/nlclient", "nestlabs/lib/libnlappcore.so"]
REQUIRED_ASSETS = ASSETS[:3] + ["nestlabs/share/client/locales/en_US.lproj/Localizable.strings"]


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def correct_slot(source, destination, base, length):
    info = {"bytes": length, "pages_scanned": 0, "sectors_scanned": 0,
            "corrected_pages": 0, "corrected_sectors": 0, "corrected_data_bits": 0,
            "corrected_ecc_bits": 0, "uncorrectable_pages": 0, "uncorrectable_sectors": [],
            "factory_bad_blocks_replaced_with_erased_data": [], "corrections": []}
    source.seek(base // PAGE * PAGE_RAW)
    with destination.open("xb") as target:
        destination.chmod(0o600)
        for block in range(length // BLOCK):
            raw = source.read(BLOCK_RAW)
            if len(raw) != BLOCK_RAW:
                raise ValueError("Truncated source NAND block")
            if any(raw[p * PAGE_RAW + PAGE:p * PAGE_RAW + PAGE + 2] != b"\xff\xff" for p in (0, 1)):
                info["factory_bad_blocks_replaced_with_erased_data"].append(block)
                target.write(b"\xff" * BLOCK)
                continue
            for page in range(64):
                absolute_page = base // PAGE + block * 64 + page
                data, corrected, failed = bytearray(), False, False
                chunk = raw[page * PAGE_RAW:(page + 1) * PAGE_RAW]
                info["pages_scanned"] += 1
                for sector in range(4):
                    payload = chunk[sector * SECTOR:(sector + 1) * SECTOR]
                    at = PAGE + ECC_OFFSET + sector * ECC_BYTES
                    fixed = correct_sector(payload, chunk[at:at + ECC_BYTES])
                    info["sectors_scanned"] += 1
                    if fixed is None:
                        failed = True
                        info["uncorrectable_sectors"].append({"page": absolute_page, "sector": sector})
                        data.extend(payload)
                        continue
                    payload, bits, ecc_bits = fixed
                    data.extend(payload)
                    if bits or ecc_bits:
                        corrected = True
                        info["corrected_sectors"] += 1
                        info["corrected_data_bits"] += len(bits)
                        info["corrected_ecc_bits"] += ecc_bits
                        info["corrections"].append({"page": absolute_page, "sector": sector,
                            "data_bit_positions_msb_first": bits, "ecc_bits": ecc_bits})
                info["corrected_pages"] += corrected
                info["uncorrectable_pages"] += failed
                target.write(data)
    info["sha256"] = sha256(destination)
    return info


def inspect_files(image, destination, stock):
    fs = Filesystem(image.read_bytes())
    info = {"jffs2_node_counts": dict(fs.counts), "jffs2_errors": fs.errors,
            "jffs2_errors_count": len(fs.errors)}
    if fs.errors:
        return info
    files = {}
    for name in ASSETS + BINARIES:
        content = fs.read(name)
        expected = (stock / name).read_bytes()
        path = destination / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("xb") as target:
            target.write(content)
        path.chmod(0o600)
        files[name] = {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
                       "ota_sha256": hashlib.sha256(expected).hexdigest(), "matches_ota": content == expected}
    info["files"] = files
    info["fonts_and_locales_match_ota"] = all(files[name]["matches_ota"] for name in ASSETS)
    info["chinese_baseline_matches_ota"] = all(files[name]["matches_ota"] for name in REQUIRED_ASSETS)
    info["ota_differences"] = [name for name in files if not files[name]["matches_ota"]]
    return info


def inspect(backup, output, stock):
    backup, output, stock = backup.resolve(), output.resolve(), stock.resolve()
    if backup.stat().st_size != NAND_RAW_BYTES:
        raise ValueError("Requires a 256 MiB j49 chip in 2112-byte raw-page format")
    if output.exists():
        raise ValueError("Output exists; choose a new private directory")
    expected = Path(str(backup) + ".sha256").read_text().split()[0]
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or sha256(backup) != expected:
        raise ValueError("Backup SHA-256 does not match its sidecar")
    for name in ASSETS + BINARIES:
        if not (stock / name).is_file():
            raise ValueError(f"Missing OTA reference asset: {name}")
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    report = {"status": "failed", "format": "j49-BCH4-root-inspection-v2", "input_sha256": expected,
              "ecc_correction": True, "roots_only": True, "flashable": False, "slots": {}}
    with tempfile.TemporaryDirectory(prefix="ecc-inspection-", dir=output.parent) as temporary:
        staged = Path(temporary) / "result"
        staged.mkdir(mode=0o700)
        try:
            with backup.open("rb") as source:
                for name, (base, length) in SLOTS.items():
                    report["slots"][name] = correct_slot(source, staged / f"{name}.partial", base, length)
            if any(s["uncorrectable_sectors"] for s in report["slots"].values()):
                raise ValueError("Uncorrectable NAND sectors; incomplete images must not be used")
            for name in SLOTS:
                partial, image = staged / f"{name}.partial", staged / f"{name}.jffs2"
                partial.rename(image)
                info = inspect_files(image, staged / f"device-{name}", stock)
                report["slots"][name].update(info)
            if any(s["jffs2_errors_count"] for s in report["slots"].values()):
                raise ValueError("JFFS2 CRC/structure inspection failed")
            if any(not s["chinese_baseline_matches_ota"] for s in report["slots"].values()):
                raise ValueError("Required English/font baseline differs from OTA")
            report["status"] = "verified"
        except (ValueError, OSError) as error:
            report["error"] = str(error)
        finally:
            report["input_sha256_after"] = sha256(backup)
            if report["input_sha256_after"] != expected:
                report.update(status="failed", error="Input backup changed during inspection")
            (staged / "report.json").write_text(json.dumps(report, indent=2) + "\n")
            (staged / "report.json").chmod(0o600)
            staged.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stock-root", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = inspect(args.backup, args.output, args.stock_root)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Inspection failed: {error}\n")
    print(json.dumps({"status": result["status"], "report": str(args.output / "report.json")}))
    raise SystemExit(0 if result["status"] == "verified" else 1)
