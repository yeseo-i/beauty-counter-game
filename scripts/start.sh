#!/usr/bin/env bash
# One server for the whole game: build the screen, then serve it and /api on port 8000.
#   scripts/start.sh   ->  http://localhost:8000
# Stops (without starting anything) if the port is already in use.
# Development with two terminals (uvicorn --reload + npm run dev) is unchanged.
set -euo pipefail

PORT="${PORT:-8000}"  # default 8000; PORT=... to use another port
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "오류: $PY 가 없습니다. .venv를 만들고 requirements.txt를 설치하세요." >&2
  exit 1
fi
if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "오류: frontend/node_modules 가 없습니다. 'cd frontend && npm install' 을 먼저 실행하세요." >&2
  exit 1
fi

# Port check: try to bind the port on every address. If that fails, something uses it.
if ! "$PY" - "$PORT" <<'EOF'
import socket, sys
port = int(sys.argv[1])
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    s.bind(("", port))
except OSError:
    sys.exit(1)
finally:
    s.close()
EOF
then
  echo "오류: ${PORT}번 포트가 이미 쓰이고 있습니다. 그 프로그램을 끈 뒤 다시 실행하세요." >&2
  echo "      (쓰고 있는 프로그램 확인: ss -ltnp | grep :${PORT})" >&2
  exit 1
fi

echo "== 화면 빌드 (npm run build)"
(cd "$ROOT/frontend" && npm run build)

echo "== 서버 시작: http://localhost:${PORT}  (끄려면 Ctrl+C)"
exec "$ROOT/.venv/bin/uvicorn" backend.app:app --host 127.0.0.1 --port "$PORT"
