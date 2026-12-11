#!/usr/bin/env bash
# Safely switch current_locale (e.g. zh_CN or en_US) on a Nest Gen 2 running
# self-hosted NoLongerEvil firmware with temporary SSH enabled.
# Stops nlclient via monit before updating /nestlabs/etc/user/settings.config
# so nlclient does not overwrite the file on shutdown.
#
# Usage:
#   ./scripts/set_nest_locale.sh --host <NEST_IP> --locale zh_CN [--identity <SSH_KEY>]

set -euo pipefail

HOST=""
LOCALE=""
USER_NAME="root"
IDENTITY=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --locale) LOCALE="$2"; shift 2 ;;
    --user) USER_NAME="$2"; shift 2 ;;
    --identity) IDENTITY="$2"; shift 2 ;;
    -h|--help)
      echo "Usage: $0 --host <NEST_IP> --locale <zh_CN|en_US> [--user root] [--identity <SSH_KEY>]"
      exit 0
      ;;
    *) echo "Unknown arg: $1" >&2; exit 1 ;;
  esac
done

if [[ -z "$HOST" || -z "$LOCALE" ]]; then
  echo "Error: --host and --locale are required" >&2
  exit 1
fi

if [[ ! "$LOCALE" =~ ^[a-z]{2}_[A-Z]{2}$ ]]; then
  echo "Error: invalid locale format: $LOCALE" >&2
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

ssh "${SSH_OPTS[@]}" "${USER_NAME}@${HOST}" "sh -eu -c '
  CFG=\"/nestlabs/etc/user/settings.config\"
  /usr/sbin/monit stop nlclient || true
  for i in 1 2 3 4 5 6 7 8; do
    pidof nlclient >/dev/null 2>&1 || break
    sleep 1
  done
  if [ ! -f /nestlabs/share/.nest-zh-backup/settings.config.orig ]; then
    mkdir -p /nestlabs/share/.nest-zh-backup
    cp -p \"\$CFG\" /nestlabs/share/.nest-zh-backup/settings.config.orig
  fi
  if grep -q \"key=\\\"current_locale\\\"\" \"\$CFG\"; then
    sed \"s|<s key=\\\"current_locale\\\" value=\\\"[^\\\"]*\\\"|<s key=\\\"current_locale\\\" value=\\\"${LOCALE}\\\"|g\" \"\$CFG\" > \"\${CFG}.tmp\"
  else
    sed \"s|</config>|  <s key=\\\"current_locale\\\" value=\\\"${LOCALE}\\\"/>\\n</config>|\" \"\$CFG\" > \"\${CFG}.tmp\"
  fi
  chmod 0644 \"\${CFG}.tmp\"
  mv \"\${CFG}.tmp\" \"\$CFG\"
  sync
  grep current_locale \"\$CFG\"
  for i in 1 2 3 4 5; do
    /usr/sbin/monit start nlclient && break
    sleep 2
  done
'"
