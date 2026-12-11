#!/usr/bin/env bash
# Configure the Nest Gen 2 Settings -> Language menu to show ONLY:
#   - ENGLISH (US)  (en_US)
#   - 简体中文       (zh_CN)
#
# Sub-second, WoWLAN- and Dropbear-friendly atomic deployment over Wi-Fi SSH:
#   - Pipes remote script via stdin (`ssh ... 'sh -eu'`) because Nest's older
#     Dropbear SSH server resets connections on long `exec` argument strings.
#   - Uses hard link (`ln`) instead of 1.2 MB JFFS2 `cp` to back up original
#     /usr/lib/libicudata.so.44.1 into /nestlabs/share/.nest-zh-backup/.
#   - Uses POSIX atomic `mv` (rename) so running nlclient's mapped old inode is
#     never corrupted, then triggers `monit restart nlclient` to load the new
#     libicudata.so.44.1 and 2-locale Info.plist immediately.
#   - Removes the 8 unused European .lproj folders to reclaim ~1.6 MB JFFS2 flash.
#
# Usage:
#   ./scripts/deploy_language_menu.sh --host <NEST_LAN_IP> --identity private/nest_maint_rsa \
#       --patched-icu artifacts/lang-menu-v1/libicudata.so.44.1
#   ./scripts/deploy_language_menu.sh --host <NEST_LAN_IP> --identity private/nest_maint_rsa --rollback

set -euo pipefail

HOST=""
USER_NAME="root"
IDENTITY=""
PATCHED_ICU=""
ROLLBACK=false
SKIP_UPLOAD=false

usage() {
  cat << 'EOF'
Usage:
  deploy_language_menu.sh --host <NEST_IP> --patched-icu <PATH> [--identity <SSH_KEY>] [--skip-upload]
  deploy_language_menu.sh --host <NEST_IP> --rollback [--identity <SSH_KEY>]
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --user) USER_NAME="$2"; shift 2 ;;
    --identity) IDENTITY="$2"; shift 2 ;;
    --patched-icu) PATCHED_ICU="$2"; shift 2 ;;
    --skip-upload) SKIP_UPLOAD=true; shift ;;
    --rollback) ROLLBACK=true; shift ;;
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
  -o ConnectTimeout=6
  -o ServerAliveInterval=3
  -o PubkeyAcceptedAlgorithms=+ssh-rsa
  -o HostKeyAlgorithms=+ssh-rsa
)
if [[ -n "$IDENTITY" ]]; then
  SSH_OPTS+=(-i "$IDENTITY" -o IdentitiesOnly=yes -o BatchMode=yes)
fi
TARGET="${USER_NAME}@${HOST}"

if [[ "$ROLLBACK" == true ]]; then
  echo "[→] Rolling back language menu & libicudata.so.44.1 on ${TARGET}..."
  ssh "${SSH_OPTS[@]}" "$TARGET" 'sh -eu' << 'REMOTE_ROLLBACK'
BACKUP="/nestlabs/share/.nest-zh-backup"
if [ ! -f "$BACKUP/libicudata.so.44.1.orig" ]; then
  echo "ERROR: $BACKUP/libicudata.so.44.1.orig not found!" >&2
  exit 1
fi
ln -f "$BACKUP/libicudata.so.44.1.orig" /usr/lib/libicudata.so.44.1.tmp
mv /usr/lib/libicudata.so.44.1.tmp /usr/lib/libicudata.so.44.1
if [ -f "$BACKUP/Info.plist" ]; then
  cp -p "$BACKUP/Info.plist" /nestlabs/share/client/locales/Info.plist.tmp
  mv /nestlabs/share/client/locales/Info.plist.tmp /nestlabs/share/client/locales/Info.plist
fi
sync
/usr/sbin/monit restart nlclient || true
echo "ROLLBACK_OK"
REMOTE_ROLLBACK
  exit 0
fi

if [[ -z "$PATCHED_ICU" ]] || [[ ! -f "$PATCHED_ICU" ]]; then
  echo "Error: --patched-icu <PATH> must point to a verified patched libicudata.so.44.1" >&2
  exit 1
fi

PATCHED_SHA=$(shasum -a 256 "$PATCHED_ICU" | awk '{print $1}')

if [[ "$SKIP_UPLOAD" == false ]]; then
  echo "[→] Uploading patched libicudata.so.44.1 (${PATCHED_SHA})..."
  ssh "${SSH_OPTS[@]}" "$TARGET" 'cat > /usr/lib/libicudata.so.44.1.new && chmod 0755 /usr/lib/libicudata.so.44.1.new' < "$PATCHED_ICU"
fi

echo "[→] Atomically installing 2-locale Info.plist + patched libicudata.so.44.1 and restarting nlclient..."
ssh "${SSH_OPTS[@]}" "$TARGET" 'sh -eu' << REMOTE_INSTALL
BACKUP="/nestlabs/share/.nest-zh-backup"
mkdir -p "\$BACKUP"

if [ -f /usr/lib/libicudata.so.44.1.new ]; then
  STAGED_SHA=\$(sha256sum /usr/lib/libicudata.so.44.1.new | awk '{print \$1}')
  if [ "\$STAGED_SHA" != "${PATCHED_SHA}" ]; then
    echo "ERROR: Staged SHA-256 mismatch (\$STAGED_SHA != ${PATCHED_SHA})" >&2
    exit 1
  fi
  if [ ! -f "\$BACKUP/libicudata.so.44.1.orig" ]; then
    ln /usr/lib/libicudata.so.44.1 "\$BACKUP/libicudata.so.44.1.orig"
  fi
  chmod 0755 /usr/lib/libicudata.so.44.1.new
  mv /usr/lib/libicudata.so.44.1.new /usr/lib/libicudata.so.44.1
else
  LIVE_SHA=\$(sha256sum /usr/lib/libicudata.so.44.1 | awk '{print \$1}')
  if [ "\$LIVE_SHA" != "${PATCHED_SHA}" ]; then
    echo "ERROR: Neither staged nor live libicudata matches ${PATCHED_SHA}" >&2
    exit 1
  fi
fi

if [ ! -f "\$BACKUP/Info.plist" ]; then
  cp -p /nestlabs/share/client/locales/Info.plist "\$BACKUP/Info.plist"
fi

rm -rf \
  /nestlabs/share/client/locales/de_DE.lproj \
  /nestlabs/share/client/locales/en_GB.lproj \
  /nestlabs/share/client/locales/es_ES.lproj \
  /nestlabs/share/client/locales/es_US.lproj \
  /nestlabs/share/client/locales/fr_CA.lproj \
  /nestlabs/share/client/locales/fr_FR.lproj \
  /nestlabs/share/client/locales/it_IT.lproj \
  /nestlabs/share/client/locales/nl_NL.lproj

cat > /nestlabs/share/client/locales/Info.plist.new << 'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>CFBundleLocalizations</key>
	<array>
		<string>en_US</string>
		<string>zh_CN</string>
	</array>
</dict>
</plist>
PLIST
chmod 0644 /nestlabs/share/client/locales/Info.plist.new
mv /nestlabs/share/client/locales/Info.plist.new /nestlabs/share/client/locales/Info.plist
sync

echo "--- INSTALLED LOCALES ---"
ls /nestlabs/share/client/locales/
echo "--- INFO.PLIST ---"
cat /nestlabs/share/client/locales/Info.plist
echo "--- LIBICUDATA SHA256 ---"
sha256sum /usr/lib/libicudata.so.44.1
echo "--- FREE SPACE ---"
df -h /nestlabs | tail -n 1
/usr/sbin/monit restart nlclient || true
echo "DEPLOY_LANG_MENU_OK"
REMOTE_INSTALL
