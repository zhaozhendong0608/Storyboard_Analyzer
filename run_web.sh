#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${SCRIPT_DIR}/.venv"
PORT="${1:-8000}"

if [ ! -x "${VENV_DIR}/bin/python" ]; then
  PYTHON_BIN="/opt/homebrew/bin/python3.12"
  if [ ! -x "${PYTHON_BIN}" ]; then
    PYTHON_BIN="$(command -v python3)"
  fi
  echo "[INIT] 创建虚拟环境 (${PYTHON_BIN})..."
  "${PYTHON_BIN}" -m venv "${VENV_DIR}"
fi

if ! "${VENV_DIR}/bin/python" -c "import fastapi, uvicorn, multipart" 2>/dev/null; then
  echo "[INIT] 正在安装 Web 工作台依赖 (FastAPI / Uvicorn)..."
  "${VENV_DIR}/bin/pip" install -e "${SCRIPT_DIR}"
fi

echo "[WEB] 启动 FrameMind 可视化工作台 -> http://127.0.0.1:${PORT}"
exec "${VENV_DIR}/bin/storyboard" web --host 127.0.0.1 --port "${PORT}"
