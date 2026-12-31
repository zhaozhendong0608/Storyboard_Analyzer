"""视觉映射层（任务 10）：将 EditPlan 中的景别、运镜、构图与转场翻译为可执行的 VisualDirective。

将「美术风格（style_id）」与「剪辑/取景/运动规则（EditPlan）」解耦：
- 先提供经验证的 whiteboard / launch / swiss 适配器能力声明；未验证风格明确标注 verified_adapter=False。
- 使用归一化坐标与可调几何参数，支持横竖屏安全区重排与品牌色锁定。
"""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

from .edit_plan import EditPlan
from .schemas import AspectRatio


SupportStatus = Literal["supported", "degraded", "unsupported"]

_VERIFIED_STYLE_ADAPTERS: dict[str, dict[str, Any]] = {
    "whiteboard": {
        "verified_adapter": True,
        "supports_framing": True,
        "supports_2d_camera": True,
        "supports_dissolve": True,
        "supports_3d_camera": False,
        "component": "whiteboard_stage",
    },
    "launch": {
        "verified_adapter": True,
        "supports_framing": True,
        "supports_2d_camera": True,
        "supports_dissolve": True,
        "supports_3d_camera": False,
        "component": "launch_stage",
    },
    "swiss": {
        "verified_adapter": True,
        "supports_framing": True,
        "supports_2d_camera": True,
        "supports_dissolve": True,
        "supports_3d_camera": False,
        "component": "swiss_grid_stage",
    },
}

_SUPPORTED_2D_MOTIONS = frozenset({"static", "push_in", "pull_out", "pan_left", "pan_right"})


def get_style_capabilities(style_id: str) -> dict[str, Any]:
    """查询指定风格 ID 的视觉迁移适配器能力（绝不将 49 套未验证风格虚标为全部支持）。"""
    clean = (style_id or "").strip().lower()
    if clean in _VERIFIED_STYLE_ADAPTERS:
        return {"style_id": clean, **_VERIFIED_STYLE_ADAPTERS[clean]}
    return {
        "style_id": clean or "unknown",
        "verified_adapter": False,
        "supports_framing": False,
        "supports_2d_camera": False,
        "supports_dissolve": False,
        "supports_3d_camera": False,
        "component": "generic_fallback",
    }


class VisualDirective(BaseModel):
    """单个视觉槽的归一化画面指令（持久化于 render_directives.json）。"""

    slot_id: str = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    component: str = Field(default="whiteboard_stage")
    framing: str = Field(default="MS")
    motion: str = Field(default="static")
    focus_x: float = Field(default=0.5, ge=0.0, le=1.0)
    focus_y: float = Field(default=0.5, ge=0.0, le=1.0)
    subject_width_start: float = Field(default=0.16, gt=0.0, le=1.0)
    subject_width_end: float = Field(default=0.16, gt=0.0, le=1.0)
    subject_height: float = Field(default=0.20, gt=0.0, le=1.0)
    scale_start: float = Field(default=1.0, gt=0.0)
    scale_end: float = Field(default=1.0, gt=0.0)
    easing: str = Field(default="linear")
    color_tokens: dict[str, str] = Field(default_factory=dict)
    subtitle_safe_bottom: float = Field(default=0.14, ge=0.0, le=0.4)
    transition_in: str = Field(default="cut")
    transition_ms: int = Field(default=0, ge=0)
    support_status: SupportStatus = Field(default="supported")
    degrade_reason: str = Field(default="")
    provenance: str = Field(default="")


class RenderDirectives(BaseModel):
    """整片渲染指令集（持久化于 render_directives.json）。"""

    schema_version: str = Field(default="1.0.0")
    style_id: str = Field(default="whiteboard")
    aspect: AspectRatio = Field(default="16:9")
    fps: int = Field(default=30, ge=1)
    duration_ms: int = Field(ge=0)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    directives: list[VisualDirective] = Field(default_factory=list)


def _compute_framing_and_camera(
    size: str,
    motion: str,
) -> tuple[float, float, float, float, SupportStatus, str]:
    """将景别与运镜映射为 (scale_start, scale_end, width_start, width_end, support_status, degrade_reason)。"""
    base_w = 0.16
    sz = (size or "MS").strip().upper()
    mot = (motion or "static").strip().lower()

    # 景别基础缩放
    size_scale = {
        "ELS": 0.75,
        "LS": 0.85,
        "MS": 1.0,
        "MCU": 1.15,
        "CU": 1.25,
        "ECU": 1.45,
        "GFX": 1.0,
        "UNKNOWN": 1.0,
    }.get(sz, 1.0)

    status: SupportStatus = "supported"
    degrade_reason = ""

    if mot not in _SUPPORTED_2D_MOTIONS:
        status = "degraded"
        degrade_reason = f"运镜 '{motion}' 暂不支持原生执行，已降级为二维固定机位（static）"
        scale_start = size_scale
        scale_end = size_scale
    elif mot == "push_in":
        scale_start = size_scale
        # CU push_in: 1.25 -> 1.75 (0.20 -> 0.28 画宽)
        scale_end = round(size_scale + 0.50, 4)
    elif mot == "pull_out":
        scale_start = round(size_scale + 0.35, 4)
        scale_end = size_scale
    else:
        scale_start = size_scale
        scale_end = size_scale

    w_start = round(min(0.95, base_w * scale_start), 4)
    w_end = round(min(0.95, base_w * scale_end), 4)
    return scale_start, scale_end, w_start, w_end, status, degrade_reason


def build_render_directives(
    edit_plan: EditPlan | dict[str, Any],
    *,
    style_id: str = "whiteboard",
    aspect: AspectRatio = "16:9",
    brand_colors: dict[str, str] | None = None,
    lock_brand: bool = False,
    reference_colors: dict[str, str] | None = None,
    transfer_visual: bool = True,
    transfer_transition: bool = True,
) -> RenderDirectives:
    """将 EditPlan 翻译为可执行的 RenderDirectives（持久化于 render_directives.json）。"""
    plan = edit_plan if isinstance(edit_plan, EditPlan) else EditPlan.model_validate(edit_plan)
    caps = get_style_capabilities(style_id)

    # 品牌色锁定优先于参考色
    default_tokens = {"bg": "#000000", "fg": "#FFFFFF", "primary": "#2563EB", "accent": "#F59E0B"}
    if lock_brand and brand_colors:
        tokens = {**default_tokens, **brand_colors}
    elif reference_colors and transfer_visual:
        tokens = {**default_tokens, **reference_colors}
    elif brand_colors:
        tokens = {**default_tokens, **brand_colors}
    else:
        tokens = default_tokens

    directives: list[VisualDirective] = []
    for idx, slot in enumerate(plan.slots, start=1):
        # 奇数镜主体中心位于画宽 25%，偶数镜位于 75%（竖屏时收敛到安全区防裁切）
        raw_fx = 0.25 if (idx % 2 == 1) else 0.75
        focus_x = (0.40 if idx % 2 == 1 else 0.60) if aspect == "9:16" else raw_fx
        focus_y = 0.50

        eff_size = slot.size if transfer_visual else "MS"
        eff_motion = slot.motion if transfer_visual else "static"
        s_start, s_end, w_start, w_end, status, reason = _compute_framing_and_camera(eff_size, eff_motion)

        if not caps["verified_adapter"] and status == "supported":
            status = "degraded"
            reason = f"风格 '{style_id}' 尚未通过视觉适配器验收，将使用通用降级图层"

        trans_in = slot.transition_in if transfer_transition else ("none" if idx == 1 else "cut")
        trans_ms = slot.transition_ms if transfer_transition else 0
        # 转场时长不得超过本镜可用时长
        slot_dur = max(1, slot.end_ms - slot.start_ms)
        if trans_ms > slot_dur:
            trans_ms = slot_dur

        directives.append(
            VisualDirective(
                slot_id=slot.slot_id,
                start_ms=slot.start_ms,
                end_ms=slot.end_ms,
                component=str(caps["component"]),
                framing=eff_size,
                motion=eff_motion if status == "supported" else "static",
                focus_x=focus_x,
                focus_y=focus_y,
                subject_width_start=w_start,
                subject_width_end=w_end,
                subject_height=0.20,
                scale_start=s_start,
                scale_end=s_end,
                easing="linear",
                color_tokens=dict(tokens),
                subtitle_safe_bottom=0.18 if aspect == "9:16" else 0.14,
                transition_in=trans_in,
                transition_ms=trans_ms,
                support_status=status,
                degrade_reason=reason,
                provenance=slot.provenance,
            )
        )

    return RenderDirectives(
        style_id=style_id,
        aspect=aspect,
        fps=plan.fps,
        duration_ms=plan.duration_ms,
        capabilities=caps,
        directives=directives,
    )
