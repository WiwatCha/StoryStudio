#!/bin/zsh
# Build "Story Studio.app" and "Story Studio.dmg" from this checkout. No model weights go in: the app's
# first-run setup finds them on the Mac or downloads them. Needs: uv (with Python 3.12), node, swiftc, ffmpeg.
set -euo pipefail
cd "${0:A:h}/.."
ROOT=$PWD
OUT=${OUT:-$ROOT/packaging/build}
APP="$OUT/Story Studio.app"
VERSION=$(git describe --tags --always 2>/dev/null || echo dev)
rm -rf "$OUT"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
R="$APP/Contents/Resources"

echo "1/7 หน้าจอแอป"
(cd frontend && npx vite build --outDir "$R/app/frontend/dist" --emptyOutDir >/dev/null)

echo "2/7 เซิร์ฟเวอร์ (โค้ด)"
mkdir -p "$R/app/backend"
rsync -a --exclude __pycache__ backend/studio "$R/app/backend/"

echo "3/7 Python 3.12 (python-build-standalone ที่ uv เก็บไว้ในเครื่อง)"
PY=$(uv python find --managed-python 3.12)
PYHOME=$(readlink -f "${PY:h:h}")
rsync -a --exclude __pycache__ --exclude test --exclude idlelib --exclude tkinter --exclude turtledemo "$PYHOME/" "$R/python/"
rm -f "$R/python/lib/python3.12/EXTERNALLY-MANAGED"
# uv writes its own folder (with the builder's user name) into these; put back python-build-standalone's /install
sed -i '' "s|$PYHOME|/install|g" "$R"/python/lib/python3.12/_sysconfigdata_*.py
install_name_tool -id /install/lib/libpython3.12.dylib "$R/python/lib/libpython3.12.dylib" 2>/dev/null

echo "4/7 ส่วนประกอบของเซิร์ฟเวอร์ (จาก uv.lock, ใช้ที่มีในเครื่องเท่านั้น)"
# uvicorn's optional speedups (httptools, uvloop, watchfiles…) are left out: one local user does not need them
uv export --project backend --frozen --no-dev --no-hashes --no-emit-project -q \
  | grep -vE "^(httptools|uvloop|watchfiles|websockets|python-dotenv|pyyaml)==" > "$OUT/requirements.txt"
uv pip install -q --offline --python "$R/python/bin/python3" --target "$R/site" -r "$OUT/requirements.txt"
rm -rf "$R/site/bin"  # console scripts with the builder's paths; the app runs python -m

echo "5/7 ffmpeg และ uv"
mkdir -p "$R/bin"
cp "$(readlink -f "$(command -v ffmpeg)")" "$R/bin/ffmpeg"
cp "$(readlink -f "$(command -v uv)")" "$R/bin/uv"
chmod +x "$R/bin/"*
mkdir -p "$R/licenses"
cp packaging/THIRD_PARTY.md "$R/licenses/"
cp "$R/python/lib/python3.12/LICENSE.txt" "$R/licenses/Python-LICENSE.txt"
cp packaging/GPL-2.0.txt "$R/licenses/GPL-2.0.txt"

echo "6/7 ตัวเปิดแอป (Swift)"
swiftc -O -o "$APP/Contents/MacOS/Story Studio" packaging/Launcher.swift -framework AppKit -framework WebKit
[[ -f packaging/AppIcon.icns ]] && cp packaging/AppIcon.icns "$R/AppIcon.icns"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Story Studio</string>
  <key>CFBundleDisplayName</key><string>Story Studio</string>
  <key>CFBundleIdentifier</key><string>local.storystudio.app</string>
  <key>CFBundleExecutable</key><string>Story Studio</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>LSArchitecturePriority</key><array><string>arm64</string></array>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST

echo "ตรวจ: ไม่มีชื่อผู้ใช้ ที่อยู่ในเครื่อง โมเดล ภาพ เสียง หรือข้อมูลเรื่องในแอป"
find "$APP" -name __pycache__ -prune -exec rm -rf {} +
if grep -rl --binary-files=binary -e "$HOME" -e "/Users/$USER" "$APP" | grep . ; then echo "พบที่อยู่ในเครื่องในไฟล์ข้างบน"; exit 1; fi
if find "$APP" \( -iname "*.safetensors" -o -iname "*.gguf" -o -iname "*.onnx" -o -iname "*.wav" -o -iname "*.mp3" -o -iname "*.mp4" \
     -o -name studio_data -o -name config.json -o -iname "*higgs*" \) | grep . ; then echo "พบไฟล์ที่ไม่ควรอยู่ในแอป"; exit 1; fi
if find "$APP" \( -iname "*.png" -o -iname "*.jpg" \) -not -path "*/site/*" | grep . ; then echo "พบภาพในแอป"; exit 1; fi

echo "7/7 เซ็นแบบ ad-hoc และทำ .dmg"
codesign --force --deep --sign - "$APP" 2>/dev/null
STAGE="$OUT/dmg"; mkdir -p "$STAGE"; cp -R "$APP" "$STAGE/"; ln -s /Applications "$STAGE/Applications"
cp packaging/README-dmg.txt "$STAGE/อ่านก่อนติดตั้ง README.txt"
cp -R "$R/licenses" "$STAGE/Licences"
hdiutil create -quiet -volname "Story Studio" -srcfolder "$STAGE" -fs HFS+ -format UDZO -ov "$OUT/Story Studio.dmg"
rm -rf "$STAGE"
du -sh "$APP" "$OUT/Story Studio.dmg"
