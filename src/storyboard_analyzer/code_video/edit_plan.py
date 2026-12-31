"""剪辑计划（EditPlan）数据模型与独立验收投影导出器（任务 08）。"""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


ClockMode = Literal["voiceover", "promo_fixed", "natural"]


class BeatEvent(BaseModel):
    """镜内强调或动作事件（不产生切镜）。"""

    event_id: str = Field(min_length=1)
    slot_id: str = Field(min_length=1)
    at_ms: int = Field(ge=0)
    kind: str = Field(default="highlight")
    description: str = Field(default="")


class EditSlot(BaseModel):
    """单个视觉镜头槽（独立于配音行，支持一行跨多镜或多行共一镜）。"""

    slot_id: str = Field(min_length=1, description="稳定视觉槽编号，如 v_01")
    start_ms: int = Field(ge=0, description="左闭起始毫秒")
    end_ms: int = Field(gt=0, description="右开结束毫秒")
    start_frame: int = Field(default=0, ge=0, description="累计换算起始帧")
    end_frame: int = Field(default=0, ge=0, description="累计换算结束帧")
    source_shot_id: int | str = Field(description="关联原稿镜号")
    line_ids: list[str] = Field(default_factory=list, description="关联配音行 ID 列表")
    reference_shot_ids: list[int | str] = Field(default_factory=list, description="参考片来源镜号列表")
    size: str = Field(default="MS", description="景别，如 MS / CU / LS")
    motion: str = Field(default="static", description="运镜，如 static / push_in / pull_out")
    transition_in: str = Field(default="cut", description="入场转场：none / cut / dissolve")
    transition_ms: int = Field(default=0, ge=0, description="入场转场时长（毫秒）")
    visual_state: str = Field(default="", description="本镜可执行的内容状态描述")
    provenance: str = Field(default="", description="来源与调整说明")


class EditPlan(BaseModel):
    """完整剪辑排程计划（持久化于 edit_plan.json）。"""

    schema_version: str = Field(default="1.0.0")
    revision: int = Field(default=1, ge=1)
    fps: int = Field(default=30, ge=1)
    duration_ms: int = Field(ge=0)
    clock_mode: ClockMode = Field(default="voiceover")
    strategy: str = Field(default="reference_first")
    intensity: int = Field(default=100, ge=0, le=100)
    feasible: bool = Field(default=True)
    slots: list[EditSlot] = Field(default_factory=list)
    beat_events: list[BeatEvent] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    dropped_notes: list[str] = Field(default_factory=list)


def export_acceptance_projection(plan: EditPlan | dict[str, Any]) -> dict[str, Any]:
    """导出合同规定的独立验收投影 JSON（供 verify_transfer.py 独立检查）。"""
    p = plan if isinstance(plan, EditPlan) else EditPlan.model_validate(plan)
    return {
        "duration_ms": int(p.duration_ms),
        "fps": int(p.fps),
        "slots": [
            {
                "slot_id": s.slot_id,
                "start_ms": int(s.start_ms),
                "end_ms": int(s.end_ms),
                "source_shot_id": s.source_shot_id,
                "line_ids": list(s.line_ids),
                "reference_shot_ids": list(s.reference_shot_ids),
                "size": s.size,
                "motion": s.motion,
                "transition_in": s.transition_in,
                "transition_ms": int(s.transition_ms),
            }
            for s in p.slots
        ],
    }
