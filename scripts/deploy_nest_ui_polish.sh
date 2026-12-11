#!/usr/bin/env bash
# Deploy Nest Gen 2 (5.9.4-5) Chinese UI polish atomically over Wi-Fi SSH:
#   1. /nestlabs/lib/libnlappcore.so
#        - decimal dot '.' ("22.5°C" instead of "22,5°C")
#        - Chinese date order & templates ("12月11日", "12月11日 2026", "2026.12.11")
#          while keeping en_US ("December 11", "Dec 11, 2026") 100% untouched
#   2. /nestlabs/sbin/nlclient
#        - LanguageLayer Page 0 vertical centering + trailing Back button
#        - HistoryLayer Chinese header "%s %s%d日" ("周五 12月11日")
#   3. /nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings
#        - "languagelayer.langconf.cancel.choice" = "\ue011 返回"
#        - "string.january".."string.december" = "1月".."12月"
#
# Sub-2-second, WoWLAN- and Dropbear-friendly atomic deployment:
#   - Uses a SINGLE SSH connection piping a ~2.8 KB POSIX shell script via stdin
#     (`ssh ... 'sh -eu'`) — avoids both Dropbear's MAX_CMD_LEN reset and 5 MB Wi-Fi transfers.
#   - Patches locally from preserved stock originals in /nestlabs/share/.nest-zh-backup/
#     (or live stock files on first run) via POSIX `printf '%b' | dd conv=notrunc` and `sed`,
#     and verifies the EXACT full-file SHA-256 of all 3 outputs BEFORE touching any live file.
#   - Preserves zero-copy hard-link (`ln`) originals for instant --rollback, swaps atomically
#     via POSIX `mv`, syncs, and restarts nlclient.
#
# Usage:
#   ./scripts/deploy_nest_ui_polish.sh --host <NEST_LAN_IP> --identity private/nest_maint_rsa \
#       --bundle-dir artifacts/ui-polish-device-v2
#   ./scripts/deploy_nest_ui_polish.sh --host <NEST_LAN_IP> --identity private/nest_maint_rsa --rollback

set -euo pipefail

HOST=""
USER_NAME="root"
IDENTITY=""
BUNDLE_DIR=""
ROLLBACK=false
FULL_UPLOAD=false

usage() {
  cat << 'EOF'
Usage:
  deploy_nest_ui_polish.sh --host <NEST_IP> --bundle-dir <DIR> [--identity <SSH_KEY>] [--full-upload]
  deploy_nest_ui_polish.sh --host <NEST_IP> --rollback [--identity <SSH_KEY>]
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --user) USER_NAME="$2"; shift 2 ;;
    --identity) IDENTITY="$2"; shift 2 ;;
    --bundle-dir) BUNDLE_DIR="$2"; shift 2 ;;
    --full-upload) FULL_UPLOAD=true; shift ;;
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
  -o ServerAliveCountMax=2
  -o PubkeyAcceptedAlgorithms=+ssh-rsa
  -o HostKeyAlgorithms=+ssh-rsa
)
if [[ -n "$IDENTITY" ]]; then
  SSH_OPTS+=(-i "$IDENTITY" -o IdentitiesOnly=yes -o BatchMode=yes)
fi
TARGET="${USER_NAME}@${HOST}"

if [[ "$ROLLBACK" == true ]]; then
  echo "[→] Rolling back libnlappcore.so, nlclient, and zh_CN Localizable.strings on ${TARGET}..."
  ssh "${SSH_OPTS[@]}" "$TARGET" 'sh -eu' << 'REMOTE_ROLLBACK'
BACKUP="/nestlabs/share/.nest-zh-backup"
for pair in \
  "libnlappcore.so.orig:/nestlabs/lib/libnlappcore.so:0755" \
  "nlclient.orig:/nestlabs/sbin/nlclient:0755" \
  "zh_CN.Localizable.strings.pre-ui-polish:/nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings:0644"
do
  bname="${pair%%:*}"
  rest="${pair#*:}"
  dest="${rest%%:*}"
  mode="${rest##*:}"
  if [ -f "$BACKUP/$bname" ]; then
    ln -f "$BACKUP/$bname" "${dest}.rollback"
    chmod "$mode" "${dest}.rollback"
    mv "${dest}.rollback" "$dest"
    echo "Restored $dest"
  fi
done
sync
/usr/sbin/monit restart nlclient || true
echo "ROLLBACK_UI_POLISH_OK"
REMOTE_ROLLBACK
  exit 0
fi

if [[ -z "$BUNDLE_DIR" ]]; then
  echo "Error: --bundle-dir <DIR> is required" >&2
  exit 1
fi

LIB_LOCAL="${BUNDLE_DIR}/nestlabs/lib/libnlappcore.so"
BIN_LOCAL="${BUNDLE_DIR}/nestlabs/sbin/nlclient"
STR_LOCAL="${BUNDLE_DIR}/nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings"

for f in "$LIB_LOCAL" "$BIN_LOCAL" "$STR_LOCAL"; do
  if [[ ! -f "$f" ]]; then
    echo "Error: missing artifact: $f" >&2
    exit 1
  fi
done

LIB_SHA=$(shasum -a 256 "$LIB_LOCAL" | awk '{print $1}')
BIN_SHA=$(shasum -a 256 "$BIN_LOCAL" | awk '{print $1}')
STR_SHA=$(shasum -a 256 "$STR_LOCAL" | awk '{print $1}')

# Verified Nest Gen 2 5.9.4-5 baseline + v2 target hashes (supports both device NAND build and reference build)
DEV_STOCK_LIB_SHA="f623758dd311b910055fe3b1999e7cb238434c2d6a944e17ef437d55c0ed3b69"
DEV_WANT_LIB_SHA="244288b30d2db8487a3e0c84e3dd650397c42d7f9867a59c104f54829fee19a0"
REF_STOCK_LIB_SHA="03bd4c15753d1fb8f76127e8ec5d960fa62f99d4c43fc06f47359f4eda988e2b"
REF_WANT_LIB_SHA="a6ced4b90f8bbf5e2beb9525b6d903a43f41691a1554d45915fe9dea5692db61"

DEV_STOCK_BIN_SHA="67596bb71d0225a3b54966e96cc19bc469c0e593ee72e37bfe96fc30a3741bb7"
DEV_WANT_BIN_SHA="9539788d3165a5f081d5a6f42f46b856c5c9fecf7ff5b4715d2bac94109d075f"
REF_STOCK_BIN_SHA="1a869f8ba45ab30b4429b49caffa7c60772c4f819b4a1a17d4ea12b83e5e171a"
REF_WANT_BIN_SHA="ed4fb9cb1e5abe6d606ea988bc32763a73b76552cecb87f9340682d4f15fe7f3"

WANT_STR_SHA="023ccd37b81f6b2c60b12dea0756cc6f648065b7b84dcb5040cfd60feb627877"

HIST_STR_OFF=""
if [[ "$LIB_SHA" == "$DEV_WANT_LIB_SHA" ]]; then
  STOCK_LIB_SHA="$DEV_STOCK_LIB_SHA"
  WANT_LIB_SHA="$DEV_WANT_LIB_SHA"
elif [[ "$LIB_SHA" == "$REF_WANT_LIB_SHA" ]]; then
  STOCK_LIB_SHA="$REF_STOCK_LIB_SHA"
  WANT_LIB_SHA="$REF_WANT_LIB_SHA"
else
  STOCK_LIB_SHA=""
  WANT_LIB_SHA="$LIB_SHA"
fi

if [[ "$BIN_SHA" == "$DEV_WANT_BIN_SHA" ]]; then
  STOCK_BIN_SHA="$DEV_STOCK_BIN_SHA"
  WANT_BIN_SHA="$DEV_WANT_BIN_SHA"
  HIST_STR_OFF="3903545"
elif [[ "$BIN_SHA" == "$REF_WANT_BIN_SHA" ]]; then
  STOCK_BIN_SHA="$REF_STOCK_BIN_SHA"
  WANT_BIN_SHA="$REF_WANT_BIN_SHA"
  HIST_STR_OFF="3903561"
else
  STOCK_BIN_SHA=""
  WANT_BIN_SHA="$BIN_SHA"
fi

if [[ "$FULL_UPLOAD" == false ]]; then
  if [[ -z "$STOCK_LIB_SHA" || -z "$STOCK_BIN_SHA" || "$STR_SHA" != "$WANT_STR_SHA" ]]; then
    echo "Error: bundle SHA-256 differs from verified fast-delta targets; pass --full-upload instead." >&2
    exit 1
  fi
  echo "[→] Applying 88-byte binary + catalog delta locally on ${TARGET} (single SSH session, full SHA-256 verified)..."
  ssh "${SSH_OPTS[@]}" "$TARGET" 'sh -eu' << REMOTE_FAST_PATCH
BACKUP="/nestlabs/share/.nest-zh-backup"
mkdir -p "\$BACKUP"

LIB="/nestlabs/lib/libnlappcore.so"
BIN="/nestlabs/sbin/nlclient"
STR="/nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings"

patch_bytes() {
  /usr/bin/printf "\$2" | dd of="\$1" bs=1 seek="\$3" conv=notrunc 2>/dev/null
}

# 1. libnlappcore.so (decimal '.' + zh_CN date flags 0x10800 + '%s%d日' / '%s%d日 %d')
CUR_LIB=\$(sha256sum "\$LIB" | awk '{print \$1}')
if [ "\$CUR_LIB" = "${WANT_LIB_SHA}" ]; then
  echo "libnlappcore.so already at v2"
else
  SRC_LIB="\$LIB"
  [ -f "\$BACKUP/libnlappcore.so.orig" ] && SRC_LIB="\$BACKUP/libnlappcore.so.orig"
  SRC_SHA=\$(sha256sum "\$SRC_LIB" | awk '{print \$1}')
  if [ "\$SRC_SHA" != "${STOCK_LIB_SHA}" ]; then
    echo "ERROR: Unexpected stock libnlappcore.so SHA (\$SRC_SHA)" >&2
    exit 1
  fi
  cp "\$SRC_LIB" "\${LIB}.new"
  patch_bytes "\${LIB}.new" '\001\072\303\343\102\073' 194760
  patch_bytes "\${LIB}.new" '\056' 195056
  patch_bytes "\${LIB}.new" '\045\144\346\227\245\040\045\144' 233690
  patch_bytes "\${LIB}.new" '\045\144\346\227\245' 233730
  GOT=\$(sha256sum "\${LIB}.new" | awk '{print \$1}')
  if [ "\$GOT" != "${WANT_LIB_SHA}" ]; then
    rm -f "\${LIB}.new"
    echo "ERROR: libnlappcore.so.new SHA mismatch (\$GOT)" >&2
    exit 1
  fi
fi

# 2. nlclient (LanguageLayer vertical center + Back choice + HistoryLayer '%s %s%d日')
CUR_BIN=\$(sha256sum "\$BIN" | awk '{print \$1}')
if [ "\$CUR_BIN" = "${WANT_BIN_SHA}" ]; then
  echo "nlclient already at v2"
else
  SRC_BIN="\$BIN"
  [ -f "\$BACKUP/nlclient.orig" ] && SRC_BIN="\$BACKUP/nlclient.orig"
  SRC_SHA=\$(sha256sum "\$SRC_BIN" | awk '{print \$1}')
  if [ "\$SRC_SHA" != "${STOCK_BIN_SHA}" ]; then
    echo "ERROR: Unexpected stock nlclient SHA (\$SRC_SHA)" >&2
    exit 1
  fi
  cp "\$SRC_BIN" "\${BIN}.new"
  patch_bytes "\${BIN}.new" '\001\160\200\342' 921828
  patch_bytes "\${BIN}.new" '\034\120\205\342\060\000\000\352\000\000\240\341' 922096
  patch_bytes "\${BIN}.new" '\116\000\000\352\001\060\107\342\003\000\124\341\314\377\377\272\124\000\226\345\005\000\200\340\070\020\206\342\240\004\375\353\066\000\000\352' 922296
  patch_bytes "\${BIN}.new" '\002\100\240\343\372\377\377\352' 923708
  patch_bytes "\${BIN}.new" '\045\144\346\227\245' ${HIST_STR_OFF}
  patch_bytes "\${BIN}.new" '\260\316\116' 5103876
  GOT=\$(sha256sum "\${BIN}.new" | awk '{print \$1}')
  if [ "\$GOT" != "${WANT_BIN_SHA}" ]; then
    rm -f "\${BIN}.new"
    echo "ERROR: nlclient.new SHA mismatch (\$GOT)" >&2
    exit 1
  fi
fi

# 3. zh_CN Localizable.strings (Back label + Arabic numeric months 1月..12月)
CUR_STR=\$(sha256sum "\$STR" | awk '{print \$1}')
if [ "\$CUR_STR" = "${WANT_STR_SHA}" ]; then
  echo "Localizable.strings already at v2"
else
  sed \
    -e 's/"languagelayer\.langconf\.cancel\.choice" = " 取消";/"languagelayer.langconf.cancel.choice" = " 返回";/' \
    -e 's/"string\.january" = "一月";/"string.january" = "1月";/' \
    -e 's/"string\.february" = "二月";/"string.february" = "2月";/' \
    -e 's/"string\.march" = "三月";/"string.march" = "3月";/' \
    -e 's/"string\.april" = "四月";/"string.april" = "4月";/' \
    -e 's/"string\.may" = "五月";/"string.may" = "5月";/' \
    -e 's/"string\.june" = "六月";/"string.june" = "6月";/' \
    -e 's/"string\.july" = "七月";/"string.july" = "7月";/' \
    -e 's/"string\.august" = "八月";/"string.august" = "8月";/' \
    -e 's/"string\.september" = "九月";/"string.september" = "9月";/' \
    -e 's/"string\.october" = "十月";/"string.october" = "10月";/' \
    -e 's/"string\.november" = "十一月";/"string.november" = "11月";/' \
    -e 's/"string\.december" = "十二月";/"string.december" = "12月";/' \
    "\$STR" > "\${STR}.new"
  GOT=\$(sha256sum "\${STR}.new" | awk '{print \$1}')
  if [ "\$GOT" != "${WANT_STR_SHA}" ]; then
    rm -f "\${STR}.new"
    echo "ERROR: Localizable.strings.new SHA mismatch (\$GOT)" >&2
    exit 1
  fi
fi

# All 3 verified bit-for-bit! Preserve originals via zero-copy hard links and swap atomically.
if [ -f "\${LIB}.new" ]; then
  [ -f "\$BACKUP/libnlappcore.so.orig" ] || ln "\$LIB" "\$BACKUP/libnlappcore.so.orig"
  chmod 0755 "\${LIB}.new"
  mv "\${LIB}.new" "\$LIB"
fi
if [ -f "\${BIN}.new" ]; then
  [ -f "\$BACKUP/nlclient.orig" ] || ln "\$BIN" "\$BACKUP/nlclient.orig"
  chmod 0755 "\${BIN}.new"
  mv "\${BIN}.new" "\$BIN"
fi
if [ -f "\${STR}.new" ]; then
  [ -f "\$BACKUP/zh_CN.Localizable.strings.pre-ui-polish" ] || ln "\$STR" "\$BACKUP/zh_CN.Localizable.strings.pre-ui-polish"
  chmod 0644 "\${STR}.new"
  mv "\${STR}.new" "\$STR"
fi

sync
echo "--- INSTALLED SHA256 ---"
sha256sum "\$LIB" "\$BIN" "\$STR"
echo "--- FREE SPACE ---"
df -h /nestlabs | tail -n 1
/usr/sbin/monit restart nlclient || true
echo "DEPLOY_UI_POLISH_OK"
REMOTE_FAST_PATCH
  exit 0
fi

# --full-upload fallback mode
echo "[→] Staging & uploading compressed UI polish bundle (~2.2 MB gzip, single stream)..."
STAGE_DIR=$(mktemp -d)
trap 'rm -rf "$STAGE_DIR"' EXIT
mkdir -p \
  "${STAGE_DIR}/nestlabs/lib" \
  "${STAGE_DIR}/nestlabs/sbin" \
  "${STAGE_DIR}/nestlabs/share/client/locales/zh_CN.lproj"
cp "$LIB_LOCAL" "${STAGE_DIR}/nestlabs/lib/libnlappcore.so.new"
cp "$BIN_LOCAL" "${STAGE_DIR}/nestlabs/sbin/nlclient.new"
cp "$STR_LOCAL" "${STAGE_DIR}/nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings.new"
chmod 0755 "${STAGE_DIR}/nestlabs/lib/libnlappcore.so.new" "${STAGE_DIR}/nestlabs/sbin/nlclient.new"
chmod 0644 "${STAGE_DIR}/nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings.new"
COPYFILE_DISABLE=1 tar --format=ustar -C "$STAGE_DIR" -cf - \
  nestlabs/lib/libnlappcore.so.new \
  nestlabs/sbin/nlclient.new \
  nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings.new \
  | gzip -1 | ssh "${SSH_OPTS[@]}" "$TARGET" 'gunzip | tar -C / -xf -'
echo "    ✓ Staged all 3 .new files on ${HOST}"

echo "[→] Verifying SHA-256, hard-linking backups, atomically swapping, and restarting nlclient..."
ssh "${SSH_OPTS[@]}" "$TARGET" 'sh -eu' << REMOTE_INSTALL
BACKUP="/nestlabs/share/.nest-zh-backup"
mkdir -p "\$BACKUP"

verify_and_swap() {
  dest="\$1"
  staged="\${dest}.new"
  want_sha="\$2"
  bak_name="\$3"
  mode="\$4"
  if [ -f "\$staged" ]; then
    got_sha=\$(sha256sum "\$staged" | awk '{print \$1}')
    if [ "\$got_sha" != "\$want_sha" ]; then
      echo "ERROR: Staged SHA-256 mismatch for \$staged (\$got_sha != \$want_sha)" >&2
      exit 1
    fi
    [ -f "\$BACKUP/\$bak_name" ] || ln "\$dest" "\$BACKUP/\$bak_name"
    chmod "\$mode" "\$staged"
    mv "\$staged" "\$dest"
  fi
}

verify_and_swap "/nestlabs/lib/libnlappcore.so" "${LIB_SHA}" "libnlappcore.so.orig" "0755"
verify_and_swap "/nestlabs/sbin/nlclient" "${BIN_SHA}" "nlclient.orig" "0755"
verify_and_swap "/nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings" "${STR_SHA}" "zh_CN.Localizable.strings.pre-ui-polish" "0644"

sync
sha256sum /nestlabs/lib/libnlappcore.so /nestlabs/sbin/nlclient /nestlabs/share/client/locales/zh_CN.lproj/Localizable.strings
df -h /nestlabs | tail -n 1
/usr/sbin/monit restart nlclient || true
echo "DEPLOY_UI_POLISH_OK"
REMOTE_INSTALL
