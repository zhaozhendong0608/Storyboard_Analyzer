"""全站提示词模板统一注册与加载中心。

职责边界：
- 统一按 `prompt_id` 读取 `prompts/` 目录下的默认提示词文件；
- 支持叠加 `.framemind_settings.json` 中的用户自定义提示词覆盖（优先级：用户自定义 > 默认模板）；
- 严禁依赖 `web/` 或具体业务模块。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.settings import load_settings

PROMPTS_DIR = Path(__file__).resolve().parent

# 已纳管的默认提示词文件映射（后续每拆解一个模块，顺手将其提示词迁入此处）
BUILTIN_PROMPT_FILES: dict[str, Path] = {
    "base_system": PROMPTS_DIR / "base_system.md",
    "script_studio": PROMPTS_DIR / "script_studio.md",
    "style.explainer_doc": PROMPTS_DIR / "styles" / "explainer_doc.md",
    "style.travel_vlog": PROMPTS_DIR / "styles" / "travel_vlog.md",
    "style.talking_head": PROMPTS_DIR / "styles" / "talking_head.md",
    "style.cinematic": PROMPTS_DIR / "styles" / "cinematic.md",
}


def list_builtin_prompts() -> list[str]:
    """返回所有已注册的内置提示词 ID 列表。"""
    return sorted(BUILTIN_PROMPT_FILES.keys())


def get_default_prompt(prompt_id: str) -> str:
    """读取指定 `prompt_id` 对应的内置默认提示词原文。"""
    path = BUILTIN_PROMPT_FILES.get(prompt_id)
    if path is None:
        raise KeyError(f"未注册的提示词模板 ID：{prompt_id}")
    if not path.exists():
        raise FileNotFoundError(f"提示词模板文件不存在：{path}")
    return path.read_text(encoding="utf-8")


def get_prompt(
    prompt_id: str,
    *,
    settings_override_key: str | None = None,
    settings: dict[str, Any] | None = None,
) -> str:
    """获取最终生效的提示词内容（支持用户配置热覆盖）。

    参数：
    - prompt_id: 内置模板 ID（见 `BUILTIN_PROMPT_FILES`）
    - settings_override_key: 可选，`.framemind_settings.json` 中对应的自定义覆盖字段名
    - settings: 可选，已加载的配置字典（避免重复读盘）
    """
    if settings_override_key:
        s = settings if settings is not None else load_settings()
        custom = str(s.get(settings_override_key) or "").strip()
        if custom:
            return custom
    return get_default_prompt(prompt_id)
