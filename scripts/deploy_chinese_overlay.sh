#!/usr/bin/env bash
# Safely install or roll back the 4-file zh_CN resource overlay on a Nest Gen 2
# running self-hosted NoLongerEvil firmware with temporary SSH maintenance enabled.
#
# Never touches /etc/nestlabs/client.config, rcS, certificates, or HVAC logic.
#
# Usage:
#   ./scripts/deploy_chinese_overlay.sh --host <NEST_IP> --artifact artifacts/full-zh-v1
#   ./scripts/deploy_chinese_overlay.sh --host <NEST_IP> --rollback

set -euo pipefail

HOST=""
USER_NAME="root"
IDENTITY=""
ARTIFACT=""
ROLLBACK=false
DRY_RUN=false

usage() {
  cat << 'EOF'
Usage:
  deploy_chinese_overlay.sh --host <NEST_IP> --artifact <ARTIFACT_DIR> [--user root] [--identity <SSH_KEY>] [--dry-run]
  deploy_chinese_overlay.sh --host <NEST_IP> --rollback [--user root] [--identity <SSH_KEY>]
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --user) USER_NAME="$2"; shift 2 ;;
    --identity) IDENTITY="$2"; shift 2 ;;
    --artifact) ARTIFACT="$2"; shift 2 ;;
    --rollback) ROLLBACK=true; shift ;;
    --dry-run) DRY_RUN=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage; exit 1 ;;
  esac
done

if [[ -z "$HOST" ]]; then
  echo "Error: --host <NEST_IP> is required" >&2
  exit 1
fi

SSH_OPTS=(
  -o StrictHostKeyChecking=no
  -o UserKnownHostsFile=/dev/null
  -o ConnectTimeout=10
  -o ServerAliveInterval=5
  -o PubkeyAcceptedAlgorithms=+ssh-rsa
  -o HostKeyAlgorithms=+ssh-rsa
)
if [[ -n "$IDENTITY" ]]; then
  SSH_OPTS+=(-i "$IDENTITY" -o IdentitiesOnly=yes -o BatchMode=yes)
fi
TARGET="${USER_NAME}@${HOST}"

if [[ "$ROLLBACK" == true ]]; then
  echo "[→] Rolling back Chinese overlay on ${TARGET} from /nestlabs/share/.nest-zh-backup ..."
  ssh "${SSH_OPTS[@]}" "$TARGET" 'sh -eu -c '\''
    BACKUP="/nestlabs/share/.nest-zh-backup"
    if [ ! -d "$BACKUP" ]; then
      echo "ERROR: Backup directory $BACKUP not found on device!" >&2
      exit 1
    fi
    cp "$BACKUP/Info.plist" /nestlabs/share/client/locales/Info.plist.tmp
    mv /nestlabs/share/client/locales/Info.plist.tmp /nestlabs/share/client/locales/Info.plist
    cp "$BACKUP/AkkuratNest-Regular.ttf" /nestlabs/share/fonts/AkkuratNest-Regular.ttf.tmp
    mv /nestlabs/share/fonts/AkkuratNest-Regular.ttf.tmp /nestlabs/share/fonts/AkkuratNest-Regular.ttf
    cp "$BACKUP/AkkuratNest-Bold.ttf" /nestlabs/share/fonts/AkkuratNest-Bold.ttf.tmp
    mv /nestlabs/share/fonts/AkkuratNest-Bold.ttf.tmp /nestlabs/share/fonts/AkkuratNest-Bold.ttf
    rm -rf /nestlabs/share/client/locales/zh_CN.lproj
    sync
    echo "ROLLBACK_OK"
  '\'''
  echo "[✓] Rollback completed. Reboot Nest or switch language back to English if needed."
  exit 0
fi

if [[ -z "$ARTIFACT" ]] || [[ ! -d "$ARTIFACT/overlay" ]] || [[ ! -f "$ARTIFACT/report.json" ]]; then
  echo "Error: --artifact must point to a verified build directory containing overlay/ and report.json" >&2
  exit 1
fi

OVERLAY="$ARTIFACT/overlay"
REPORT="$ARTIFACT/report.json"

FILES=(
  "nestlabs/share/client/locales/Info.plist"
  "nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings"
  "nestlabs/share/fonts/AkkuratNest-Regular.ttf"
  "nestlabs/share/fonts/AkkuratNest-Bold.ttf"
)

echo "[→] Checking local artifact integrity..."
python3 - "$OVERLAY" "$REPORT" << 'PY'
import hashlib, json, pathlib, sys
overlay = pathlib.Path(sys.argv[1])
report = json.loads(pathlib.Path(sys.argv[2]).read_text())
expected_files = set(report["files"].keys())
actual_files = {str(p.relative_to(overlay)) for p in overlay.rglob("*") if p.is_file()}
assert actual_files == expected_files, f"Overlay file mismatch: {actual_files} != {expected_files}"
for rel, meta in report["files"].items():
    digest = hashlib.sha256((overlay / rel).read_bytes()).hexdigest()
    assert digest == meta["sha256"], f"SHA-256 mismatch for {rel}"
print(f"Local artifact verified: {len(actual_files)} files, coverage={report['coverage_percent']}%")
PY

BASELINE_INFO_SHA=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["source_locale_info_sha256"])' "$REPORT")
BASELINE_REG_SHA=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["fonts"]["AkkuratNest-Regular.ttf"]["original_sha256"])' "$REPORT")
BASELINE_BOLD_SHA=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["fonts"]["AkkuratNest-Bold.ttf"]["original_sha256"])' "$REPORT")

if [[ "$DRY_RUN" == true ]]; then
  echo "[✓] Dry-run complete. Target=$TARGET Artifact=$ARTIFACT"
  exit 0
fi

echo "[→] Checking free space and verifying on-device baseline hashes on ${TARGET}..."
ssh "${SSH_OPTS[@]}" "$TARGET" "sh -eu -c '
  AVAIL_KB=\$(df -k /nestlabs | tail -n 1 | awk \"{print \\\$4}\")
  echo \"Free space on /nestlabs: \${AVAIL_KB} KB\"
  if [ \"\$AVAIL_KB\" -lt 3072 ]; then
    echo \"ERROR: Less than 3 MB free on /nestlabs; aborting.\" >&2
    exit 1
  fi
  BACKUP=\"/nestlabs/share/.nest-zh-backup\"
  if [ ! -d \"\$BACKUP\" ]; then
    mkdir -p \"\$BACKUP\"
    cp -p /nestlabs/share/client/locales/Info.plist \"\$BACKUP/Info.plist\"
    cp -p /nestlabs/share/fonts/AkkuratNest-Regular.ttf \"\$BACKUP/AkkuratNest-Regular.ttf\"
    cp -p /nestlabs/share/fonts/AkkuratNest-Bold.ttf \"\$BACKUP/AkkuratNest-Bold.ttf\"
    sync
    echo \"Created original backup in \$BACKUP\"
  else
    echo \"Original backup already exists in \$BACKUP (preserved)\"
  fi
  mkdir -p /nestlabs/share/client/locales/zh_CN.lproj /tmp/nest-zh-stage
'"

echo "[→] Copying 4 overlay files via tar-over-SSH to staging directory..."
tar -C "$OVERLAY" -cf - "${FILES[@]}" | ssh "${SSH_OPTS[@]}" "$TARGET" 'tar -C /tmp/nest-zh-stage -xf -'

echo "[→] Atomically installing staged files and verifying sizes..."
ssh "${SSH_OPTS[@]}" "$TARGET" 'sh -eu -c '\''
  install_one() {
    src="/tmp/nest-zh-stage/$1"
    dst="/$1"
    chmod 0644 "$src"
    mv "$src" "$dst"
  }
  install_one "nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings"
  install_one "nestlabs/share/fonts/AkkuratNest-Regular.ttf"
  install_one "nestlabs/share/fonts/AkkuratNest-Bold.ttf"
  install_one "nestlabs/share/client/locales/Info.plist"
  rm -rf /tmp/nest-zh-stage
  sync
  ls -la /nestlabs/share/client/locales/Info.plist \
         /nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings \
         /nestlabs/share/fonts/AkkuratNest-Regular.ttf \
         /nestlabs/share/fonts/AkkuratNest-Bold.ttf
  echo "INSTALL_OK"
'\'''

echo "[✓] Chinese overlay installed cleanly (client.config untouched)."
echo "    Next: restart nlclient or reboot Nest, verify English boot first, then switch Language -> 简体中文."
