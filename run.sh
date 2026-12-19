#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${SCRIPT_DIR}/.venv"

if [ $# -lt 1 ]; then
  echo "用法："
  echo "  1) 预处理视频（生成 Google AI Studio 拖放包）："
  echo "     ./run.sh <视频路径或URL> [风格: explainer_doc|travel_vlog|talking_head|cinematic] [输出目录]"
  echo ""
  echo "  2) 渲染结果（将网页版返回的 JSON 转为 Obsidian 报告）："
  echo "     ./run.sh <raw_result.json路径> [输出目录]"
  echo ""
  echo "示例："
  echo "  ./run.sh ~/Downloads/demo.mp4"
  echo "  ./run.sh ~/Downloads/demo.mp4 travel_vlog"
  echo "  ./run.sh https://www.bilibili.com/video/BVxxxx"
  echo "  ./run.sh ./output/demo_pack/raw_result.json"
  exit 1
fi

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

# 自动初始化虚拟环境与依赖（仅首次运行或 Python < 3.10 时需要）
NEED_INIT=0
if [ ! -x "${VENV_DIR}/bin/storyboard" ]; then
  NEED_INIT=1
elif ! "${VENV_DIR}/bin/python" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
  echo "[INIT] 检测到现有 .venv 的 Python 版本低于 3.10，正在重建虚拟环境..."
  rm -rf "${VENV_DIR}"
  NEED_INIT=1
fi

if [ "${NEED_INIT}" -eq 1 ]; then
  PYTHON_BIN="$(find_python)" || {
    echo "[ERROR] 未找到 Python 3.10+，请先安装（如：brew install python@3.12）"
    exit 1
  }
  echo "[INIT] 首次运行，正在创建虚拟环境并安装依赖 (${PYTHON_BIN})..."
  "${PYTHON_BIN}" -m venv "${VENV_DIR}"
  "${VENV_DIR}/bin/pip" install --upgrade pip
  "${VENV_DIR}/bin/pip" install -e "${SCRIPT_DIR}"
fi

INPUT="$1"

# 根据输入自动判断：.json 走 render，视频路径或 URL 走 pack
if [[ "${INPUT}" == *.json ]]; then
  OUTPUT_DIR="${2:-${SCRIPT_DIR}/output}"
  exec "${VENV_DIR}/bin/storyboard" render --input "${INPUT}" --output "${OUTPUT_DIR}"
else
  STYLE="${2:-explainer_doc}"
  OUTPUT_DIR="${3:-${SCRIPT_DIR}/output}"
  exec "${VENV_DIR}/bin/storyboard" pack --source "${INPUT}" --style "${STYLE}" --output "${OUTPUT_DIR}"
fi
