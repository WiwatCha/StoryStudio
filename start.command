#!/bin/zsh
# Double-click to start Story Studio. Keeps the Mac awake while it runs; close this window to stop.
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
PORT=8765
if [[ ! -d frontend/dist ]]; then
  echo "กำลังเตรียมหน้าจอครั้งแรก…"; (cd frontend && npm install --silent && npm run build) || exit 1
fi
if lsof -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Story Studio เปิดอยู่แล้ว"; open "http://localhost:$PORT"; exit 0
fi
echo "กำลังเปิด Story Studio… (ปิดหน้าต่างนี้เพื่อหยุด)"
caffeinate -ims uv run --project backend uvicorn --factory studio.app:create_default --port $PORT --app-dir backend &
SERVER=$!
trap "kill $SERVER 2>/dev/null" EXIT INT TERM
for i in {1..60}; do curl -s "http://localhost:$PORT/api/meta" >/dev/null && break; sleep 0.5; done
open "http://localhost:$PORT"
wait $SERVER
