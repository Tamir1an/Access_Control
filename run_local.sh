#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PYTHON_BIN="${PYTHON_BIN:-.venv/bin/python}"
export RECOGNITION_URLS="${RECOGNITION_URLS:-http://127.0.0.1:8002,http://127.0.0.1:8006}"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Install dependencies first: python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi
pids=()
cleanup() {
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM
for pair in 'camera 8001' 'recognition 8002' 'authorization 8003' 'turnstile 8004' 'events 8005' 'recognition 8006'; do
  read -r module port <<< "$pair"
  "$PYTHON_BIN" -m uvicorn "${module}:app" --host 127.0.0.1 --port "$port" > "${module}_${port}.log" 2>&1 &
  pids+=("$!")
done
echo "Web interface: http://127.0.0.1:8001"
echo "Camera API: http://127.0.0.1:8001/docs"
wait
