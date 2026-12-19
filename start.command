#!/bin/zsh
# Double-click to start Story Studio. Keeps the Mac awake while it runs; close this window to stop.
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
PORT=$(/usr/bin/python3 -c "import json;print(json.load(open('config.json')).get('port',8790))" 2>/dev/null || echo 8790)
if [[ ! -d frontend/dist ]]; then
  echo "กำลังเตรียมหน้าจอครั้งแรก…"; (cd frontend && npm install --silent && npm run build) || exit 1
fi
if curl -s "http://127.0.0.1:$PORT/api/meta" | grep -q '"sizes"'; then
  echo "Story Studio เปิดอยู่แล้ว"; open "http://127.0.0.1:$PORT"; exit 0
elif lsof -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  echo "พอร์ต $PORT ถูกโปรแกรมอื่นใช้อยู่ แก้ค่า port ใน config.json แล้วเปิดใหม่"; read -k1; exit 1
fi
echo "กำลังเปิด Story Studio… (ปิดหน้าต่างนี้เพื่อหยุด)"
uv sync --project backend -q || { echo "ติดตั้งส่วนประกอบไม่สำเร็จ"; read -k1; exit 1; }
backend/.venv/bin/uvicorn --factory studio.app:create_default --host 127.0.0.1 --port $PORT --app-dir backend &
SERVER=$!
for i in {1..20}; do curl -s "http://127.0.0.1:$PORT/api/meta" | grep -q '"sizes"' && break; kill -0 $SERVER 2>/dev/null || break; sleep 0.5; done
if ! kill -0 $SERVER 2>/dev/null; then
  wait $SERVER; [[ $? == 3 ]] && echo "\nปิดแอป Story Studio ก่อน แล้วเปิด start.command ใหม่"; read -k1; exit 1
fi
caffeinate -ims -w $SERVER &
# Closing this window sends HUP: stop the server cleanly so the running job is requeued and its model stops.
stop_server() { kill -TERM $SERVER 2>/dev/null; wait $SERVER 2>/dev/null; exit 0 }
trap stop_server HUP INT TERM
for i in {1..240}; do curl -s "http://127.0.0.1:$PORT/api/meta" | grep -q '"sizes"' && break; sleep 0.5; done
open "http://127.0.0.1:$PORT"
wait $SERVER
