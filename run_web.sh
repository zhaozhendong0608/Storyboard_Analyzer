#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${SCRIPT_DIR}/.venv"
PORT="${1:-8000}"

# 查找满足 Python >= 3.10 的解释器
find_python() {
  for candidate in \
    /opt/homebrew/bin/python3.12 \
    /opt/homebrew/bin/python3.11 \
    /opt/homebrew/bin/python3.13 \
    /opt/homebrew/bin/python3.10 \
    "$(command -v python3.12 2>/dev/null || true)" \
    "$(command -v python3.11 2>/dev/null || true)" \
    "$(command -v python3.13 2>/dev/null || true)" \
    "$(command -v python3.10 2>/dev/null || true)" \
    "$(command -v python3 2>/dev/null || true)"; do
    if [ -n "${candidate}" ] && [ -x "${candidate}" ]; then
      if "${candidate}" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
        echo "${candidate}"
        return 0
      fi
    fi
  done
  return 1
}

# 如果虚拟环境不存在，或者虚拟环境中的 Python 版本低于 3.10，则重新创建
NEED_VENV=0
if [ ! -x "${VENV_DIR}/bin/python" ]; then
  NEED_VENV=1
elif ! "${VENV_DIR}/bin/python" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
  echo "[INIT] 检测到现有 .venv 的 Python 版本低于 3.10，正在重建虚拟环境..."
  rm -rf "${VENV_DIR}"
  NEED_VENV=1
fi

if [ "${NEED_VENV}" -eq 1 ]; then
  PYTHON_BIN="$(find_python)" || {
    echo "[ERROR] 未找到 Python 3.10+，请先安装（如：brew install python@3.12）"
    exit 1
  }
  echo "[INIT] 创建虚拟环境 (${PYTHON_BIN})..."
  "${PYTHON_BIN}" -m venv "${VENV_DIR}"
fi

if ! "${VENV_DIR}/bin/python" -c "import fastapi, uvicorn, multipart" 2>/dev/null; then
  echo "[INIT] 正在升级 pip 并安装 Web 工作台依赖 (FastAPI / Uvicorn)..."
  "${VENV_DIR}/bin/pip" install --upgrade pip
  "${VENV_DIR}/bin/pip" install -e "${SCRIPT_DIR}"
fi

echo "[WEB] 启动 FrameMind 可视化工作台 -> http://127.0.0.1:${PORT}"
exec "${VENV_DIR}/bin/storyboard" web --host 127.0.0.1 --port "${PORT}"
