#!/usr/bin/env bash
set -euo pipefail

# Deploy (or restore) the localized warm Chinese Web UI ("我们的 Nest 控制器")
# into your local self-hosted nolongerevil-server instance.
#
# Usage:
#   ./nle/apply-webui.sh --server-dir /path/to/nolongerevil-server [--launchd-label com.local.nolongerevil]
#   ./nle/apply-webui.sh --server-dir /path/to/nolongerevil-server --restore

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="$SCRIPT_DIR/webui"
SERVER_DIR="${NLE_SERVER_DIR:-}"
LAUNCHD_LABEL="${NLE_LAUNCHD_LABEL:-com.local.nolongerevil}"
RESTORE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --server-dir) SERVER_DIR="$2"; shift 2 ;;
    --launchd-label) LAUNCHD_LABEL="$2"; shift 2 ;;
    --restore) RESTORE=1; shift ;;
    -h|--help)
      echo "Usage: $0 --server-dir <path> [--launchd-label <label>] [--restore]"
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

if [[ -z "$SERVER_DIR" ]]; then
  echo "ERROR: --server-dir <path/to/nolongerevil-server> (or NLE_SERVER_DIR env var) is required." >&2
  exit 1
fi

FILES=(index.html login.html account.html nle-icon.png nle-favicon.png)

TARGET_DIRS=()
SRC_TMPL_DIR="$SERVER_DIR/src/nolongerevil/routes/control/templates"
if [[ -d "$SRC_TMPL_DIR" ]]; then
  TARGET_DIRS+=("$SRC_TMPL_DIR")
fi

VENV_PY="$SERVER_DIR/.venv/bin/python"
if [[ -x "$VENV_PY" ]]; then
  RUNTIME_TMPL_DIR="$("$VENV_PY" -c "import nolongerevil.routes.control.webui as w; print(w.TEMPLATE_DIR.resolve())" 2>/dev/null || true)"
  if [[ -n "$RUNTIME_TMPL_DIR" && -d "$RUNTIME_TMPL_DIR" ]]; then
    SRC_RESOLVED="$(cd "$SRC_TMPL_DIR" 2>/dev/null && pwd -P || true)"
    if [[ "$RUNTIME_TMPL_DIR" != "$SRC_RESOLVED" ]]; then
      TARGET_DIRS+=("$RUNTIME_TMPL_DIR")
    fi
  fi
fi

if [[ "${#TARGET_DIRS[@]}" -eq 0 ]]; then
  echo "ERROR: no templates directory found under $SERVER_DIR" >&2
  exit 1
fi

if [[ "$RESTORE" -eq 0 ]]; then
  if ! grep -qx '<body>' "$SRC_DIR/index.html"; then
    echo "ERROR: $SRC_DIR/index.html must contain an exact bare <body> line for webui.py injection." >&2
    exit 1
  fi
  for f in "${FILES[@]}"; do
    if [[ ! -f "$SRC_DIR/$f" ]]; then
      echo "ERROR: missing source template $SRC_DIR/$f" >&2
      exit 1
    fi
  done
fi

for TMPL_DIR in "${TARGET_DIRS[@]}"; do
  BACKUP_DIR="$TMPL_DIR/.upstream-backup"
  if [[ "$RESTORE" -eq 1 ]]; then
    if [[ ! -d "$BACKUP_DIR" ]]; then
      echo "ERROR: upstream backup not found at $BACKUP_DIR" >&2
      exit 1
    fi
    for f in "${FILES[@]}"; do
      cp "$BACKUP_DIR/$f" "$TMPL_DIR/$f"
    done
    echo "Restored upstream templates in $TMPL_DIR"
  else
    mkdir -p "$BACKUP_DIR"
    for f in "${FILES[@]}"; do
      if [[ ! -f "$BACKUP_DIR/$f" ]]; then
        cp "$TMPL_DIR/$f" "$BACKUP_DIR/$f"
        echo "Backed up upstream $f -> $BACKUP_DIR/$f"
      fi
      cp "$SRC_DIR/$f" "$TMPL_DIR/$f"
      echo "Installed $f -> $TMPL_DIR/$f"
    done
  fi
done

UID_NUM="$(id -u)"
if command -v launchctl >/dev/null 2>&1 && launchctl print "gui/$UID_NUM/$LAUNCHD_LABEL" >/dev/null 2>&1; then
  echo "Restarting LaunchAgent gui/$UID_NUM/$LAUNCHD_LABEL ..."
  launchctl kickstart -k "gui/$UID_NUM/$LAUNCHD_LABEL"
else
  echo "NOTE: LaunchAgent gui/$UID_NUM/$LAUNCHD_LABEL is not loaded; restart server manually if needed."
fi

for _ in $(seq 1 20); do
  if curl -fsS http://127.0.0.1:8082/health >/dev/null 2>&1 && curl -fsS http://127.0.0.1:8000/info >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

echo "Checking endpoints..."
curl -fsS http://127.0.0.1:8000/info >/dev/null && echo "  [OK] http://127.0.0.1:8000/info"
curl -fsS http://127.0.0.1:8082/health >/dev/null && echo "  [OK] http://127.0.0.1:8082/health"
