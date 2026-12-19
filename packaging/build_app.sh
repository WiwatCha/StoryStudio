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
PYHOME=${PY:h:h}
rsync -a --exclude __pycache__ --exclude test --exclude idlelib --exclude tkinter --exclude turtledemo "$PYHOME/" "$R/python/"
rm -f "$R/python/lib/python3.12/EXTERNALLY-MANAGED"

echo "4/7 ส่วนประกอบของเซิร์ฟเวอร์ (จาก uv.lock, ใช้ที่มีในเครื่องเท่านั้น)"
# uvicorn's optional speedups (httptools, uvloop, watchfiles…) are left out: one local user does not need them
uv export --project backend --frozen --no-dev --no-hashes --no-emit-project -q \
  | grep -vE "^(httptools|uvloop|watchfiles|websockets|python-dotenv|pyyaml)==" > "$OUT/requirements.txt"
uv pip install -q --offline --python "$R/python/bin/python3" --target "$R/site" -r "$OUT/requirements.txt"

echo "5/7 ffmpeg และ uv"
mkdir -p "$R/bin"
cp "$(readlink -f "$(command -v ffmpeg)")" "$R/bin/ffmpeg"
cp "$(readlink -f "$(command -v uv)")" "$R/bin/uv"
chmod +x "$R/bin/"*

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

echo "7/7 เซ็นแบบ ad-hoc และทำ .dmg"
codesign --force --deep --sign - "$APP" 2>/dev/null
STAGE="$OUT/dmg"; mkdir -p "$STAGE"; cp -R "$APP" "$STAGE/"; ln -s /Applications "$STAGE/Applications"
cat > "$STAGE/อ่านก่อนติดตั้ง.txt" <<TXT
Story Studio · ใช้กับ Mac ชิป Apple (M1 ขึ้นไป) RAM 16 GB ขึ้นไป (ทำวิดีโอแนะนำ 32 GB)

1. ลาก Story Studio ไปใส่ Applications
2. ครั้งแรก (แอปไม่ได้ลงทะเบียนกับ Apple จึงต้องยืนยันเองครั้งเดียว):
   เปิดแอป ถ้าขึ้นว่าเปิดไม่ได้ ไปที่ System Settings → Privacy & Security เลื่อนลงแล้วกด "Open Anyway"
   (macOS รุ่นเก่า: คลิกขวาที่แอป แล้วเลือก "เปิด")
3. หน้า "ตั้งค่าครั้งแรก" จะหาโมเดลที่มีในเครื่อง หรือดาวน์โหลดจากแหล่งทางการ

ข้อมูลและโมเดลอยู่ที่ ~/Library/Application Support/Story Studio
TXT
hdiutil create -quiet -volname "Story Studio" -srcfolder "$STAGE" -fs HFS+ -format UDZO -ov "$OUT/Story Studio.dmg"
rm -rf "$STAGE"
du -sh "$APP" "$OUT/Story Studio.dmg"
