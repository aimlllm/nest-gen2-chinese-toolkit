#!/usr/bin/env bash
# Boot custom self-hosted NoLongerEvil Gen 2 RAM-only installer via native C
# omap_loader (linked against libusb 1.0) with automatic retry on transient
# macOS IOKit USB enumeration errors.
#
# Usage:
#   ./nle/flash-gen2-custom.sh [FIRMWARE_DIR]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

FW_DIR="${1:-$REPO_ROOT/private/nle-firmware-gen2}"
OMAP_LOADER="${OMAP_LOADER:-$REPO_ROOT/private/nolongerevil-firmware/firmware/installer/resources/binaries/omap_loader-macos-arm64}"

for f in x-load-gen2.bin u-boot.bin uImage; do
  if [[ ! -f "$FW_DIR/$f" ]]; then
    echo "ERROR: Missing $FW_DIR/$f" >&2
    exit 1
  fi
done

if [[ ! -f "$OMAP_LOADER" ]]; then
  echo "ERROR: Missing omap_loader binary at $OMAP_LOADER (set OMAP_LOADER=/path/to/omap_loader)" >&2
  exit 1
fi
chmod +x "$OMAP_LOADER"

echo "[→] Ensuring GUI installer is closed so only native omap_loader accesses USB..."
pkill -f "NoLongerEvil Installer" 2>/dev/null || true
sleep 0.3

echo "[→] Custom Gen 2 RAM-boot installer verified:"
shasum -a 256 "$FW_DIR/x-load-gen2.bin" "$FW_DIR/u-boot.bin" "$FW_DIR/uImage"

for attempt in $(seq 1 10); do
  echo "[ATTEMPT ${attempt}/10] Waiting for Nest Gen 2 DFU (0451:d00e) with native omap_loader..."
  if "$OMAP_LOADER" -v \
      -f "$FW_DIR/x-load-gen2.bin" \
      -f "$FW_DIR/u-boot.bin" -a 0x80100000 \
      -f "$FW_DIR/uImage" -a 0x80A00000 \
      -j 0x80100000; then
    echo "FLASH_SUCCESS: Custom self-hosted Gen 2 RAM-boot installer transferred and jumped to U-Boot!"
    exit 0
  fi
  echo "[!] Attempt ${attempt} returned non-zero; retrying immediately..."
  sleep 0.05
done

echo "FLASH_FAILED after 10 attempts" >&2
exit 1
