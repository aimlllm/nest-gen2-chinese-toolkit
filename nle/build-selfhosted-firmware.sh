#!/usr/bin/env bash
# Reproducibly build custom self-hosted NoLongerEvil Gen 2 RAM-boot installer
# (uImage + initramfs/rootme) with your local LAN server URL baked in so your
# Nest connects directly to your home server instead of a third-party IoT cloud.
#
# Usage:
#   ./nle/build-selfhosted-firmware.sh http://<MAC_LAN_IP>:8000 [--rebuild-image]
#
# Requirements:
#   - Docker daemon running (on Apple Silicon: Colima with --vm-type vz --vz-rosetta
#     plus `docker run --privileged --rm tonistiigi/binfmt --install 386`)

set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 http://<MAC_LAN_IP>:8000 [--rebuild-image]" >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

API_URL="$1"
REBUILD_IMAGE=false
if [[ "${2:-}" == "--rebuild-image" ]]; then
  REBUILD_IMAGE=true
fi

NLE_REPO="${NLE_REPO:-$REPO_ROOT/private/nolongerevil-firmware}"
OUT_DIR="${OUT_DIR:-$REPO_ROOT/private/nle-firmware-gen2}"

if [[ ! -d "$NLE_REPO/firmware/builder" ]]; then
  echo "Cloning NoLongerEvil-Thermostat into $NLE_REPO ..."
  mkdir -p "$(dirname "$NLE_REPO")"
  git clone --depth 1 https://github.com/codykociemba/NoLongerEvil-Thermostat.git "$NLE_REPO"
fi

cd "$NLE_REPO/firmware/builder"

if [[ "$REBUILD_IMAGE" == true ]] || ! docker image inspect nest-firmware-builder:latest >/dev/null 2>&1; then
  echo "[→] Building nest-firmware-builder Docker image..."
  docker build --platform linux/amd64 -t nest-firmware-builder .
else
  echo "[✓] Reusing cached nest-firmware-builder:latest image (pass --rebuild-image to rebuild)"
fi

USER_ID=$(id -u)
GROUP_ID=$(id -g)

echo "[→] Building Gen 2 RAM-boot installer with API_URL=${API_URL} (temporary SSH enabled)..."
docker run --rm --platform linux/amd64 \
  -v "$(pwd):/work" \
  -v "nle-build-cache:/build" \
  -w /build \
  -e "PYTHONUNBUFFERED=1" \
  -e "TARGET_API_URL=${API_URL}" \
  nest-firmware-builder \
  bash -c '
    set -e
    rm -rf /build/scripts /build/firmware
    cp -r /work/scripts /build/
    mkdir -p /build/deps /build/firmware
    cp /work/deps/*.cpio /build/deps/ 2>/dev/null || true
    cp /work/deps/*.ppm /build/deps/ 2>/dev/null || true
    cp /work/*.png /build/ 2>/dev/null || true
    cp /work/build.sh /build/

    sed -i "s|make ARCH=arm CROSS_COMPILE=\$TOOLCHAIN_PREFIX uImage|make ARCH=arm CROSS_COMPILE=\$TOOLCHAIN_PREFIX prepare scripts \&\& (make -j\$(nproc) ARCH=arm CROSS_COMPILE=\$TOOLCHAIN_PREFIX uImage \|\| make ARCH=arm CROSS_COMPILE=\$TOOLCHAIN_PREFIX uImage)|" /build/scripts/build-kernel.sh

    export PATH="/build/deps/toolchain/arm-2008q3/bin:/build/deps/toolchain/arm-2008q3/libexec/gcc/arm-none-linux-gnueabi/4.3.2:$PATH"

    bash build.sh --generation gen2 --api-url "$TARGET_API_URL" --enable-root-access --force-build --yes

    mkdir -p /work/firmware
    rm -f /work/firmware/*
    cp -v /build/firmware/* /work/firmware/
    [ -f /build/build.log ] && cp /build/build.log /work/build.log || true

    echo "[→] Auditing /etc/init.d/rootme inside embedded initramfs_data.cpio..."
    cpio -i --to-stdout etc/init.d/rootme < /build/deps/linux/initramfs_data.cpio > /work/firmware/rootme.audited.sh
    grep -n "cloudregisterurl" /work/firmware/rootme.audited.sh
    if grep -q "backdoor.nolongerevil.com" /work/firmware/rootme.audited.sh; then
      echo "[!] ERROR: Found cloud backdoor.nolongerevil.com in rootme!" >&2
      exit 1
    fi

    chown -R '"$USER_ID"':'"$GROUP_ID"' /work/firmware /work/build.log 2>/dev/null || true
  '

mkdir -p "$OUT_DIR"
rm -f "$OUT_DIR"/*
cp -v "$NLE_REPO/firmware/builder/firmware/"* "$OUT_DIR/"
for f in x-load-gen2.bin u-boot.bin; do
  if [[ ! -f "$OUT_DIR/$f" ]] && [[ -f "$NLE_REPO/firmware/installer/resources/firmware/$f" ]]; then
    cp -v "$NLE_REPO/firmware/installer/resources/firmware/$f" "$OUT_DIR/$f"
  fi
done
cp -v "$NLE_REPO/firmware/builder/build.log" "$OUT_DIR/build.log" 2>/dev/null || true

echo "[→] Verifying built artifacts..."
file "$OUT_DIR/uImage" "$OUT_DIR/x-load-gen2.bin" "$OUT_DIR/u-boot.bin"
shasum -a 256 "$OUT_DIR"/* | tee "$OUT_DIR/SHA256SUMS.txt"
echo "[✓] Custom Gen 2 RAM-boot installer saved to: $OUT_DIR"
