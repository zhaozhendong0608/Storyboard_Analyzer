"""代码视频工坊本地运行环境探测模块。

用于检测 Node.js（>= 18）、FFmpeg、本地 Chrome/Chromium、edge-tts
以及 BB-Video 引擎目录是否就绪，并返回结构化中文诊断信息。
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


# 项目根目录（src/storyboard_analyzer/code_video/env_check.py 向上 4 层）
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENGINE_ROOT = PROJECT_ROOT / "engines" / "bb-video" / "skills" / "bb-video"


def get_bb_video_root() -> Path:
    """获取 BB-Video 核心引擎目录路径（支持通过环境变量 BB_VIDEO_ROOT 覆盖）。"""
    env_root = os.environ.get("BB_VIDEO_ROOT", "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    return DEFAULT_ENGINE_ROOT


def _run_version_cmd(cmd: list[str], timeout: float = 5.0) -> tuple[bool, str]:
    """执行轻量版本探测命令，返回 (是否成功, 首行输出文本)。"""
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        first_line = out.splitlines()[0].strip() if out else ""
        return proc.returncode == 0, first_line
    except Exception as exc:
        return False, str(exc)


def _check_node() -> dict[str, Any]:
    """检测 Node.js 是否存在且主版本号 >= 18。"""
    node_path = shutil.which("node")
    if not node_path:
        return {
            "id": "node",
            "name": "Node.js (>= 18)",
            "ok": False,
            "path": "",
            "version": "",
            "message": "未检测到 node 命令，请安装 Node.js 18 及以上版本（macOS: brew install node）。",
        }
    ok, raw = _run_version_cmd([node_path, "-v"])
    major = 0
    m = re.search(r"v?(\d+)\.", raw)
    if m:
        major = int(m.group(1))
    version_ok = ok and major >= 18
    return {
        "id": "node",
        "name": "Node.js (>= 18)",
        "ok": version_ok,
        "path": node_path,
        "version": raw,
        "message": f"已就绪（{raw}）" if version_ok else f"当前版本过低或异常（{raw or '未知'}），请升级至 Node.js 18+。",
    }


def _check_ffmpeg() -> dict[str, Any]:
    """检测 FFmpeg 是否可用。"""
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        return {
            "id": "ffmpeg",
            "name": "FFmpeg",
            "ok": False,
            "path": "",
            "version": "",
            "message": "未检测到 ffmpeg，请先安装（macOS: brew install ffmpeg）。",
        }
    ok, raw = _run_version_cmd([ffmpeg_path, "-version"])
    return {
        "id": "ffmpeg",
        "name": "FFmpeg",
        "ok": ok,
        "path": ffmpeg_path,
        "version": raw,
        "message": "已就绪" if ok else f"ffmpeg 执行异常：{raw}",
    }


def _check_chrome() -> dict[str, Any]:
    """检测本地 Chrome / Chromium / Edge 浏览器可执行文件路径（与 render.mjs 保持一致）。"""
    candidates: list[str] = []
    env_chrome = os.environ.get("CHROME_PATH", "").strip()
    if env_chrome:
        candidates.append(env_chrome)

    candidates.extend([
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ])
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            candidates.append(found)

    chrome_path = next((p for p in candidates if p and Path(p).exists()), "")
    if not chrome_path:
        return {
            "id": "chrome",
            "name": "本地 Chrome / Chromium",
            "ok": False,
            "path": "",
            "version": "",
            "message": "未找到 Chrome 浏览器，请安装 Google Chrome 或设置环境变量 CHROME_PATH。",
        }
    return {
        "id": "chrome",
        "name": "本地 Chrome / Chromium",
        "ok": True,
        "path": chrome_path,
        "version": "",
        "message": "已就绪（可通过 CDP 无头渲染）",
    }


def _check_edge_tts() -> dict[str, Any]:
    """检测 edge-tts 配音依赖是否已安装。"""
    has_module = importlib.util.find_spec("edge_tts") is not None
    cli_path = shutil.which("edge-tts") or ""
    # 同时检查项目根目录 .venv 下是否安装了 edge-tts
    venv_cli = PROJECT_ROOT / ".venv" / "bin" / "edge-tts"
    if not cli_path and venv_cli.exists():
        cli_path = str(venv_cli)

    ok = has_module or bool(cli_path)
    return {
        "id": "edge_tts",
        "name": "edge-tts 语音合成",
        "ok": ok,
        "path": cli_path or (sys.executable if has_module else ""),
        "version": "",
        "message": "已就绪" if ok else "未安装 edge-tts，请运行：.venv/bin/pip install edge-tts",
    }


def _check_engine() -> dict[str, Any]:
    """检测 BB-Video 核心引擎脚本与风格目录是否完整。"""
    root = get_bb_video_root()
    required = [
        root / "core" / "scripts" / "render.mjs",
        root / "explainer" / "scripts" / "tts.py",
        root / "explainer" / "scripts" / "new.mjs",
        root / "explainer" / "scripts" / "assets.mjs",
        root / "styles",
    ]
    missing = [str(p.relative_to(root)) for p in required if not p.exists()]
    ok = root.exists() and not missing
    return {
        "id": "bb_video_engine",
        "name": "BB-Video 渲染引擎",
        "ok": ok,
        "path": str(root),
        "version": "",
        "message": "核心脚本与风格目录完整" if ok else f"引擎目录缺失关键文件：{', '.join(missing) or str(root)}",
    }


def check_code_video_environment() -> dict[str, Any]:
    """执行代码视频工坊全量环境探测，返回汇总状态与各项明细。"""
    checks = [
        _check_engine(),
        _check_node(),
        _check_ffmpeg(),
        _check_chrome(),
        _check_edge_tts(),
    ]
    ready = all(item["ok"] for item in checks)
    missing_names = [item["name"] for item in checks if not item["ok"]]
    summary = (
        "代码视频引擎全部依赖已就绪"
        if ready
        else f"缺少运行依赖：{', '.join(missing_names)}"
    )
    return {
        "ready": ready,
        "summary": summary,
        "engine_root": str(get_bb_video_root()),
        "checks": checks,
    }


if __name__ == "__main__":
    import json

    print(json.dumps(check_code_video_environment(), ensure_ascii=False, indent=2))
