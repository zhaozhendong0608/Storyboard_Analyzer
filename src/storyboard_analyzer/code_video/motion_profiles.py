"""代码视频 49 风格运动策略与本机能力解析模块（P0-02）。

职责边界：
- 加载版本化静态策略 `data/style_motion_profiles.json` 与动词词表 `data/effect_vocabulary.json`；
- 按 `style_id` 精确匹配，结合本机 BB-Video 引擎目录、模板与制作模式求出实际能力交集；
- 独立标记 `policy_only / native / adapted / fallback / blocked` 状态，支持强度边界钳制与降级审计。
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from .env_check import get_bb_video_root

MotionStatus = Literal["policy_only", "native", "adapted", "fallback", "blocked"]

_DATA_DIR = Path(__file__).resolve().parent / "data"
_PROFILES_PATH = _DATA_DIR / "style_motion_profiles.json"
_VOCAB_PATH = _DATA_DIR / "effect_vocabulary.json"

# 已完成真实渲染与适配验证的风格集合（A 批：橡皮管、白板、瑞士排版）
ADAPTED_STYLES: set[str] = {"rubberhose", "whiteboard", "swiss"}


@lru_cache(maxsize=1)
def load_motion_profiles_bundle() -> dict[str, Any]:
    """加载内置 49 风格运动策略原始包（带版本与摘要）。"""
    raw = json.loads(_PROFILES_PATH.read_text(encoding="utf-8"))
    profiles_list = raw.get("profiles") or []
    by_id = {str(item["style_id"]): item for item in profiles_list if item.get("style_id")}
    return {
        "schema_version": str(raw.get("schema_version") or "1.0.0"),
        "profile_version": str(raw.get("profile_version") or "1.0.0"),
        "profiles": by_id,
    }


@lru_cache(maxsize=1)
def load_effect_vocabulary() -> dict[str, dict[str, Any]]:
    """加载 24 个内部运动动词词表（仅内部枚举，禁止直接拼接为引擎 JS API）。"""
    raw = json.loads(_VOCAB_PATH.read_text(encoding="utf-8"))
    return {str(item["id"]): item for item in raw if item.get("id")}


def compute_engine_digest(bb_root: Path | None = None) -> str:
    """计算本机 BB-Video 风格目录列表摘要，用于能力缓存失效判定。"""
    root = bb_root or get_bb_video_root()
    styles_dir = root / "styles"
    if not styles_dir.is_dir():
        return "missing_engine"
    names = sorted(p.name for p in styles_dir.iterdir() if p.is_dir())
    payload = "|".join(names).encode("utf-8")
    return hashlib.sha1(payload).hexdigest()[:12]


def probe_style_runtime(
    style_id: str,
    workflow_mode: str = "explainer",
    *,
    bb_root: Path | None = None,
) -> dict[str, Any]:
    """探测单个风格在本机引擎中的实际运行与模板状态。"""
    clean_id = (style_id or "").strip().lower()
    mode = "promo" if str(workflow_mode or "").strip().lower() == "promo" else "explainer"
    root = bb_root or get_bb_video_root()

    bundle = load_motion_profiles_bundle()
    profile = bundle["profiles"].get(clean_id)

    style_dir = root / "styles" / clean_id
    engine_present = (root / "core" / "scripts" / "render.mjs").is_file()
    style_dir_exists = style_dir.is_dir()

    # 按模式解析合法模板来源
    template_source = ""
    if mode == "explainer":
        for cand in (
            root / "explainer" / "templates" / f"{clean_id}.html",
            style_dir / "explain.html",
            style_dir / "index.html",
        ):
            if cand.is_file():
                template_source = str(cand.relative_to(root))
                break
    else:
        cand = style_dir / "index.html"
        if cand.is_file():
            template_source = str(cand.relative_to(root))

    # 模式兼容性硬检查（如 supercut 仅支持 promo）
    mode_blocked_reason = ""
    if clean_id == "supercut" and mode != "promo":
        mode_blocked_reason = "风格 supercut 仅支持宣传片模式（promo），解说模式不可用。"

    if not engine_present:
        status: MotionStatus = "blocked"
        reason = "本机未找到 BB-Video 渲染引擎（render.mjs 缺失）"
    elif mode_blocked_reason:
        status = "blocked"
        reason = mode_blocked_reason
    elif not style_dir_exists:
        status = "blocked"
        reason = f"本机 BB-Video 目录中缺少风格 `{clean_id}`，已保留原 style_id 且未静默替换为其他风格"
    elif profile is None:
        # 未知/新增风格：自动沿用原生旁路
        status = "native"
        reason = "未在静态策略中登记的新增风格，默认沿用引擎原生运动（旁路）"
    elif clean_id in ADAPTED_STYLES:
        status = "adapted"
        reason = "已完成 FrameMind 自管运动适配器与真渲染对照验证"
    else:
        status = "policy_only"
        reason = "已登记策略与本机目录就绪，尚未完成真渲染适配，运行时将安全旁路或降级"

    return {
        "style_id": clean_id,
        "name_zh": (profile or {}).get("name_zh", clean_id),
        "profile_version": bundle["profile_version"],
        "engine_digest": compute_engine_digest(root),
        "workflow_mode": mode,
        "status": status,
        "reason": reason,
        "displayable": bool(profile or style_dir_exists),
        "initializable": bool(engine_present and style_dir_exists and not mode_blocked_reason),
        "bindable": status == "adapted",
        "verified_render": clean_id in ADAPTED_STYLES and engine_present and style_dir_exists,
        "template_source": template_source,
        "default_intensity": int((profile or {}).get("default_intensity", 0)),
        "max_intensity": int((profile or {}).get("max_intensity", 0)),
        "allowed_verbs": list((profile or {}).get("verbs") or []),
        "fallback_hint": str((profile or {}).get("fallback") or ""),
        "avoid": str((profile or {}).get("avoid") or ""),
    }


def resolve_motion_capability(
    style_id: str,
    *,
    workflow_mode: str = "explainer",
    requested_verbs: list[str] | None = None,
    requested_intensity: int | None = None,
    has_bindable_target: bool = True,
    locked_fields: list[str] | None = None,
    bb_root: Path | None = None,
) -> dict[str, Any]:
    """计算「请求 → 允许 → 解析 → 生效/降级」完整能力审计记录。"""
    cap = probe_style_runtime(style_id, workflow_mode=workflow_mode, bb_root=bb_root)
    vocab = load_effect_vocabulary()
    locked = set(locked_fields or [])
    req_verbs = [v for v in (requested_verbs or []) if v]
    allowed = list(cap["allowed_verbs"])

    # 强度边界计算：0 为旁路；超过风格上限时记录 requested 与 effective
    req_int = cap["default_intensity"] if requested_intensity is None else int(requested_intensity)
    if req_int <= 0:
        eff_int = 0
        bypass = True
    else:
        max_int = cap["max_intensity"] if cap["max_intensity"] > 0 else 100
        eff_int = min(req_int, max_int)
        bypass = False

    effective_verbs: list[str] = []
    fallbacks: list[dict[str, str]] = []
    conflicts: list[str] = []

    if cap["status"] == "blocked":
        return {
            "style_id": cap["style_id"],
            "status": "blocked",
            "reason": cap["reason"],
            "requested_verbs": req_verbs,
            "allowed_verbs": allowed,
            "effective_verbs": [],
            "requested_intensity": req_int,
            "effective_intensity": 0,
            "bypass": True,
            "fallbacks": [],
            "conflicts": [cap["reason"]],
            "capability": cap,
        }

    if bypass:
        return {
            "style_id": cap["style_id"],
            "status": "native",
            "reason": "强度为 0，已旁路新增运动增强，保留风格原生表现",
            "requested_verbs": req_verbs,
            "allowed_verbs": allowed,
            "effective_verbs": [],
            "requested_intensity": req_int,
            "effective_intensity": 0,
            "bypass": True,
            "fallbacks": [],
            "conflicts": [],
            "capability": cap,
        }

    for verb in req_verbs or allowed[:2]:
        if verb not in vocab:
            conflicts.append(f"未知运动动词：{verb}")
            continue
        if verb == "hose" and not has_bindable_target:
            if "verbs" in locked or "motion" in locked:
                conflicts.append("已锁定动词包含 hose，但当前镜头缺少可绑定柔性肢体目标，禁止静默降级")
            else:
                alt = "contact" if "contact" in allowed else (allowed[0] if allowed else "hold")
                effective_verbs.append(alt)
                fallbacks.append({
                    "requested": verb,
                    "fallback": alt,
                    "reason": "当前镜头不存在可绑定的柔性肢体端点",
                    "source": "motion_profiles",
                })
            continue
        if allowed and verb not in allowed:
            if "verbs" in locked or "motion" in locked:
                conflicts.append(f"已锁定动词 `{verb}` 不被风格 `{cap['style_id']}` 支持")
            else:
                alt = allowed[0]
                effective_verbs.append(alt)
                fallbacks.append({
                    "requested": verb,
                    "fallback": alt,
                    "reason": f"风格 `{cap['style_id']}` 不支持 `{verb}`，已按策略替换为 `{alt}`",
                    "source": "style_motion_profiles",
                })
            continue
        effective_verbs.append(verb)

    final_status: MotionStatus = cap["status"]
    if fallbacks and final_status == "adapted":
        final_status = "fallback"

    return {
        "style_id": cap["style_id"],
        "status": final_status,
        "reason": cap["reason"],
        "requested_verbs": req_verbs,
        "allowed_verbs": allowed,
        "effective_verbs": list(dict.fromkeys(effective_verbs)),
        "requested_intensity": req_int,
        "effective_intensity": eff_int,
        "intensity_clamped": req_int > eff_int,
        "bypass": False,
        "fallbacks": fallbacks,
        "conflicts": conflicts,
        "capability": cap,
    }
