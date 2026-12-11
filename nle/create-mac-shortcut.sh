#!/usr/bin/env bash
set -euo pipefail

# Create a native macOS Dock / Applications shortcut ("我们的 Nest 控制器.app")
# with a multi-resolution Retina .icns icon built from nle/webui/nle-icon.png.
#
# Usage:
#   ./nle/create-mac-shortcut.sh --url http://<MAC_LAN_IP>:8082 [--dest ~/Applications]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ICON_SRC="$SCRIPT_DIR/webui/nle-icon.png"
URL=""
DEST_DIR="$HOME/Applications"
APP_NAME="我们的 Nest 控制器"
BUNDLE_ID="com.local.nest-controller"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --url) URL="$2"; shift 2 ;;
    --dest) DEST_DIR="$2"; shift 2 ;;
    --name) APP_NAME="$2"; shift 2 ;;
    --bundle-id) BUNDLE_ID="$2"; shift 2 ;;
    -h|--help)
      echo "Usage: $0 --url http://<MAC_LAN_IP>:8082 [--dest <DIR>] [--name <APP_NAME>]"
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

if [[ -z "$URL" ]]; then
  echo "ERROR: --url http://<MAC_LAN_IP>:8082 is required" >&2
  exit 1
fi

if [[ ! -f "$ICON_SRC" ]]; then
  echo "ERROR: icon source not found: $ICON_SRC" >&2
  exit 1
fi

mkdir -p "$DEST_DIR"
APP_PATH="$DEST_DIR/${APP_NAME}.app"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

ICONSET="$TMP_DIR/AppIcon.iconset"
mkdir -p "$ICONSET"

SQUIRCLE_PNG="$TMP_DIR/squircle_512.png"
if python3 -c "import PIL" >/dev/null 2>&1; then
  python3 - "$ICON_SRC" "$SQUIRCLE_PNG" << 'PY'
import sys
from PIL import Image, ImageDraw
src, dst = sys.argv[1], sys.argv[2]
im = Image.open(src).convert("RGBA").resize((512, 512), Image.Resampling.LANCZOS)
canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
inner = im.resize((436, 436), Image.Resampling.LANCZOS)
mask = Image.new("L", (436, 436), 0)
ImageDraw.Draw(mask).rounded_rectangle((0, 0, 435, 435), radius=98, fill=255)
inner.putalpha(mask)
canvas.paste(inner, (38, 38), inner)
canvas.save(dst, format="PNG")
PY
else
  cp "$ICON_SRC" "$SQUIRCLE_PNG"
fi

for sz in 16 32 128 256 512; do
  sips -z "$sz" "$sz" "$SQUIRCLE_PNG" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
done
for sz in 16 32 128 256; do
  sz2=$((sz * 2))
  sips -z "$sz2" "$sz2" "$SQUIRCLE_PNG" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$TMP_DIR/AppIcon.icns"

rm -rf "$APP_PATH"
mkdir -p "$APP_PATH/Contents/MacOS" "$APP_PATH/Contents/Resources"
cp "$TMP_DIR/AppIcon.icns" "$APP_PATH/Contents/Resources/AppIcon.icns"

cat > "$APP_PATH/Contents/MacOS/launcher" << EOF
#!/usr/bin/env bash
open "${URL}"
EOF
chmod +x "$APP_PATH/Contents/MacOS/launcher"

cat > "$APP_PATH/Contents/Info.plist" << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>${APP_NAME}</string>
  <key>CFBundleDisplayName</key>
  <string>${APP_NAME}</string>
  <key>CFBundleIdentifier</key>
  <string>${BUNDLE_ID}</string>
  <key>CFBundleVersion</key>
  <string>1.0</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0</string>
  <key>CFBundleExecutable</key>
  <string>launcher</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSUIElement</key>
  <true/>
</dict>
</plist>
EOF

touch "$APP_PATH"
echo "Created macOS shortcut app: $APP_PATH (opens $URL)"
