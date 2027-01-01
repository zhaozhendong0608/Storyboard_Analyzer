"""统一配置与环境变量管理中心。

职责边界：
- 集中读写本地配置文件 `.framemind_settings.json`；
- 集中解析所有外部环境变量（大模型、视觉模型、图库、部署模式等）；
- 提供统一的密钥脱敏工具；
- 严禁依赖 `web/` 或任何具体业务域模块。
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger("framemind.core.settings")

# 默认本地配置文件路径（保持与历史版本一致）
SETTINGS_FILE = Path("./.framemind_settings.json").resolve()

# 各类密钥对应的环境变量回退顺序
ENV_LLM_API_KEY_NAMES = ("FRAMEMIND_LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY")
ENV_VISION_API_KEY_NAMES = ("FRAMEMIND_VISION_API_KEY", "ZHIPU_API_KEY", "DASHSCOPE_API_KEY")
ENV_QWEN_VIDEO_API_KEY_NAMES = ("FRAMEMIND_QWEN_VIDEO_API_KEY", "DASHSCOPE_API_KEY")

DEFAULT_LLM_BASE_URL = "https://api.deepseek.com"
DEFAULT_LLM_MODEL = "deepseek-chat"


@dataclass(frozen=True)
class ResolvedLLMConfig:
    """解析完成后的大模型连接配置。"""

    api_key: str
    api_key_source: str
    base_url: str
    model: str


def load_settings(settings_file: Path | None = None) -> dict[str, Any]:
    """读取本地 JSON 配置文件，文件不存在或损坏时安全回退为空字典。"""
    target = settings_file or SETTINGS_FILE
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            logger.warning("读取配置文件失败（%s）：%s，已回退为空配置", target, exc)
            return {}
    return {}


def save_settings(data: dict[str, Any], settings_file: Path | None = None) -> None:
    """将配置字典以 UTF-8 格式化写入本地 JSON 文件。"""
    target = settings_file or SETTINGS_FILE
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def mask_api_key(key: str) -> str:
    """对 API Key 进行脱敏显示，例如 'sk-****1234'。"""
    cleaned = (key or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:3]}****{cleaned[-4:]}"


def resolve_llm_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    """解析大模型 API Key，返回 (raw_api_key, source)。

    优先级：本地设置文件 > 环境变量（FRAMEMIND_LLM_API_KEY / DEEPSEEK_API_KEY / OPENAI_API_KEY）。
    source 取值为 'settings'、'env' 或 ''。
    """
    s = settings if settings is not None else load_settings()
    saved = str(s.get("llm_api_key", "") or "").strip()
    if saved:
        return saved, "settings"
    for env_name in ENV_LLM_API_KEY_NAMES:
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, "env"
    return "", ""


def resolve_llm_config(
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    settings: dict[str, Any] | None = None,
) -> ResolvedLLMConfig:
    """综合显式入参、本地设置文件与环境变量，解析完整的大模型连接配置。

    优先级：显式入参 > 本地设置文件 > 环境变量 > 默认值。
    """
    s = settings if settings is not None else load_settings()

    explicit_key = (api_key or "").strip()
    if explicit_key and "****" not in explicit_key:
        final_key, key_source = explicit_key, "request"
    else:
        final_key, key_source = resolve_llm_api_key(s)

    final_base_url = (
        (base_url or "").strip()
        or str(s.get("llm_base_url", "") or "").strip()
        or os.environ.get("FRAMEMIND_LLM_BASE_URL", "").strip()
        or os.environ.get("OPENAI_BASE_URL", "").strip()
        or DEFAULT_LLM_BASE_URL
    ).rstrip("/")

    final_model = (
        (model or "").strip()
        or str(s.get("llm_model", "") or "").strip()
        or os.environ.get("FRAMEMIND_LLM_MODEL", "").strip()
        or DEFAULT_LLM_MODEL
    )

    return ResolvedLLMConfig(
        api_key=final_key,
        api_key_source=key_source,
        base_url=final_base_url,
        model=final_model,
    )


def resolve_pexels_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    """解析 Pexels 图库 API Key。"""
    s = settings if settings is not None else load_settings()
    stored = str(s.get("pexels_api_key") or "").strip()
    if stored:
        return stored, "settings"
    env_val = os.environ.get("PEXELS_API_KEY", "").strip()
    if env_val:
        return env_val, "env:PEXELS_API_KEY"
    return "", "none"


def resolve_pixabay_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    """解析 Pixabay 图库 API Key。"""
    s = settings if settings is not None else load_settings()
    stored = str(s.get("pixabay_api_key") or "").strip()
    if stored:
        return stored, "settings"
    env_val = os.environ.get("PIXABAY_API_KEY", "").strip()
    if env_val:
        return env_val, "env:PIXABAY_API_KEY"
    return "", "none"


def resolve_vision_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    """解析多模态视觉模型 API Key（优先本地设置，其次环境变量）。"""
    s = settings if settings is not None else load_settings()
    saved = str(s.get("vision_api_key", "") or "").strip()
    if saved and "****" not in saved:
        return saved, "settings"
    for env_name in ENV_VISION_API_KEY_NAMES:
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, f"env:{env_name}"
    return "", "none"


def resolve_qwen_video_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    """解析通义千问原生视频模型 API Key（阿里云百炼 DashScope）。"""
    s = settings if settings is not None else load_settings()
    saved = str(s.get("qwen_video_api_key", "") or "").strip()
    if saved and "****" not in saved:
        return saved, "settings"
    for env_name in ENV_QWEN_VIDEO_API_KEY_NAMES:
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, f"env:{env_name}"
    return "", "none"


def get_deploy_mode() -> str:
    """获取当前部署模式：'public'（公网）或 'local'（本地单机）。"""
    explicit = os.environ.get("FRAMEMIND_DEPLOY_MODE", "").strip().lower()
    if explicit in ("public", "local"):
        return explicit
    if (
        os.environ.get("RENDER", "").strip()
        or os.environ.get("FRAMEMIND_PUBLIC_MODE", "").strip().lower() in ("1", "true", "yes")
        or os.environ.get("FRAMEMIND_ACCESS_ANSWER", "").strip()
    ):
        return "public"
    return "local"


def is_public_mode() -> bool:
    """判断当前是否为公网部署模式。"""
    return get_deploy_mode() == "public"
