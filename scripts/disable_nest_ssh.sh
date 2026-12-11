#!/usr/bin/env bash
# Permanently disable temporary dropbear SSH maintenance access on a Nest Gen 2
# after self-hosted NoLongerEvil + Chinese UI deployment is verified.
#
# Preserves /etc/nestlabs/client.config, /etc/init.d/nleapi, /etc/monitrc, and
# all Chinese UI overlays/backups; only disables dropbear, removes authorized_keys
# & dropbear host keys, and restores stock locked root shadow entry.
#
# Usage:
#   ./scripts/disable_nest_ssh.sh --host <NEST_LAN_IP> --identity private/nest_maint_rsa

set -euo pipefail

HOST=""
USER_NAME="root"
IDENTITY=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --user) USER_NAME="$2"; shift 2 ;;
    --identity) IDENTITY="$2"; shift 2 ;;
    -h|--help)
      echo "Usage: disable_nest_ssh.sh --host <NEST_IP> [--user root] [--identity <SSH_KEY>]"
      exit 0
      ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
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

echo "[→] Disabling dropbear SSH and locking root shadow on ${TARGET}..."
ssh "${SSH_OPTS[@]}" "$TARGET" 'sh -eu' << 'REMOTE_LOCKDOWN'
# 1. Remove /bin/dropbear from /etc/init.d/rcS atomically (keep nleapi and all stock services)
grep -v '^/bin/dropbear$' /etc/init.d/rcS > /etc/init.d/rcS.new
chmod 0755 /etc/init.d/rcS.new
mv /etc/init.d/rcS.new /etc/init.d/rcS

# 2. Restore stock locked root password entry in /etc/shadow
{
  echo "root:*:13848:0:99999:7:::"
  grep -v '^root:' /etc/shadow || true
} > /etc/shadow.new
chmod 0600 /etc/shadow.new
mv /etc/shadow.new /etc/shadow

# 3. Remove maintenance SSH authorized_keys and host keys
rm -rf /root/.ssh /etc/dropbear

sync
echo "--- rcS tail ---"
tail -n 8 /etc/init.d/rcS
echo "--- shadow root ---"
grep '^root:' /etc/shadow
echo "--- client.config cloudregisterurl ---"
grep 'cloudregisterurl' /etc/nestlabs/client.config || true

# 4. Stop running dropbear daemon 1 second after returning cleanly
nohup sh -c 'sleep 1; killall dropbear 2>/dev/null || true' >/dev/null 2>&1 </dev/null &
echo "SSH_DISABLED_OK"
REMOTE_LOCKDOWN
