"""代码视频逐镜运动计划 Schema 校验与持久化模块（P0-02）。

职责边界：
- 定义 `MotionPlan`、`MotionShotPlan`、`MotionEvent`、`MotionTarget` 等严格 Pydantic 模型；
- 拒绝 NaN / Inf / 负时长 / 重复 ID / 相位比例和不为 1 / 缺失目标等非法输入，返回带字段路径的校验错误；
- 持久化保存至项目目录下的 `motion_plan.json`，不覆盖 `source_plan.json`。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .motion_profiles import resolve_motion_capability
from .motion_timing import compute_phase_intervals, resolve_explainer_trigger, resolve_promo_trigger

MOTION_PLAN_FILENAME = "motion_plan.json"


def _ensure_finite(v: float, field_name: str) -> float:
    if not math.isfinite(v):
        raise ValueError(f"{field_name} 必须为有限数值，禁止 NaN 或 Infinity")
    return v


class MotionTarget(BaseModel):
    """镜头内可绑定运动对象登记。"""

    target_id: str = Field(min_length=1, description="对象唯一 ID（如 alarm_actor / snooze_btn）")
    kind: Literal["actor", "prop", "graphic", "text_protected", "line", "accent_bar"] = Field(
        default="prop",
        description="对象类型；text_protected 受可读性保护，禁止弹性形变",
    )
    anchor: tuple[float, float] = Field(default=(0.5, 1.0), description="局部锚点（如脚底 (0.5, 1.0)）")
    protected: bool = Field(default=False, description="是否受保护（事实文字/数字/商标）")

    @field_validator("anchor")
    @classmethod
    def _check_anchor(cls, v: tuple[float, float]) -> tuple[float, float]:
        _ensure_finite(v[0], "anchor[0]")
        _ensure_finite(v[1], "anchor[1]")
        return v


class MotionEvent(BaseModel):
    """单个声明式运动事件。"""

    event_id: str = Field(min_length=1, description="事件唯一 ID")
    target_id: str = Field(min_length=1, description="主驱动对象 ID")
    contact_target_id: str = Field(default="", description="可选接触目标对象 ID")
    verb: str = Field(min_length=1, description="内部运动动词（见 effect_vocabulary.json）")
    trigger_keyword: str = Field(default="", description="解说模式触发关键词")
    trigger_nth: int = Field(default=0, ge=0, description="重复词匹配序号（从 0 计数）")
    trigger_beat: float | None = Field(default=None, ge=0.0, description="宣传片模式触发拍位")
    fallback_ratio: float = Field(default=0.45, ge=0.0, le=1.0, description="缺词/静默镜回退比例")
    phase_ratios: dict[str, float] | None = Field(
        default=None,
        description="可选自定义阶段比例，总和必须为 1.0（误差 <= 0.01）",
    )
    intensity: int | None = Field(default=None, ge=0, le=100, description="事件级强度（0=旁路）")

    @field_validator("fallback_ratio")
    @classmethod
    def _check_ratio(cls, v: float) -> float:
        return _ensure_finite(v, "fallback_ratio")

    @field_validator("phase_ratios")
    @classmethod
    def _check_phases(cls, v: dict[str, float] | None) -> dict[str, float] | None:
        if v is None:
            return None
        if not v:
            raise ValueError("phase_ratios 不能为空字典")
        total = 0.0
        for k, val in v.items():
            _ensure_finite(float(val), f"phase_ratios.{k}")
            if val < 0:
                raise ValueError(f"phase_ratios.{k} 不能为负数")
            total += float(val)
        if abs(total - 1.0) > 0.01:
            raise ValueError(f"phase_ratios 各项之和必须为 1.0，当前为 {total:.4f}")
        return v


class MotionShotPlan(BaseModel):
    """单镜运动配置与声明式事件集合。"""

    shot_id: str = Field(min_length=1, description="镜头 ID（与 script.json / timeline.json 一致）")
    enabled: bool = Field(default=True, description="是否启用增强运动（False=旁路沿用原版）")
    intensity: int | None = Field(default=None, ge=0, le=100, description="镜级强度覆盖（0=旁路）")
    locked_fields: list[str] = Field(default_factory=list, description="锁定字段列表")
    targets: list[MotionTarget] = Field(default_factory=list, description="本镜登记的对象列表")
    events: list[MotionEvent] = Field(default_factory=list, description="本镜运动事件列表")

    @model_validator(mode="after")
    def _validate_references(self) -> "MotionShotPlan":
        target_ids: set[str] = set()
        for t in self.targets:
            if t.target_id in target_ids:
                raise ValueError(f"镜头 {self.shot_id} 存在重复 target_id: {t.target_id}")
            target_ids.add(t.target_id)
        event_ids: set[str] = set()
        for ev in self.events:
            if ev.event_id in event_ids:
                raise ValueError(f"镜头 {self.shot_id} 存在重复 event_id: {ev.event_id}")
            event_ids.add(ev.event_id)
            if target_ids and ev.target_id not in target_ids:
                raise ValueError(f"事件 {ev.event_id} 引用了未登记的 target_id: {ev.target_id}")
            if ev.contact_target_id and target_ids and ev.contact_target_id not in target_ids:
                raise ValueError(
                    f"事件 {ev.event_id} 引用了未登记的 contact_target_id: {ev.contact_target_id}"
                )
        return self


class MotionPlan(BaseModel):
    """项目级运动计划（持久化于 motion_plan.json）。"""

    schema_version: str = Field(default="1.0.0")
    style_id: str = Field(min_length=1)
    workflow_mode: Literal["explainer", "promo"] = Field(default="explainer")
    enabled: bool = Field(default=False, description="总开关：False 为原版旁路，True 为增强版")
    default_intensity: int = Field(default=68, ge=0, le=100, description="项目默认运动强度")
    seed: int = Field(default=42, description="确定性随机种子，A/B 对照必须一致")
    bpm: float = Field(default=120.0, gt=0.0, description="宣传片模式 BPM")
    offset: float = Field(default=0.0, ge=0.0, description="宣传片模式首拍偏移秒数")
    shots: list[MotionShotPlan] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_unique_shots(self) -> "MotionPlan":
        seen: set[str] = set()
        for s in self.shots:
            if s.shot_id in seen:
                raise ValueError(f"motion_plan 存在重复 shot_id: {s.shot_id}")
            seen.add(s.shot_id)
        return self


def resolve_motion_plan(
    plan: MotionPlan,
    timeline_data: dict[str, Any] | None = None,
    *,
    fps: float = 30.0,
) -> dict[str, Any]:
    """将声明式 MotionPlan 结合时间轴与风格能力，解析为确定性的可执行运动规格（供前端与渲染使用）。"""
    tl = timeline_data or {}
    line_map = {str(l.get("id")): l for l in (tl.get("lines") or []) if l.get("id")}
    resolved_shots: list[dict[str, Any]] = []

    for shot in plan.shots:
        line_entry = line_map.get(shot.shot_id)
        shot_enabled = bool(plan.enabled and shot.enabled)
        req_intensity = 0 if not shot_enabled else (
            shot.intensity if shot.intensity is not None else plan.default_intensity
        )
        req_verbs = [ev.verb for ev in shot.events]
        has_actor = any(t.kind == "actor" for t in shot.targets)

        cap_audit = resolve_motion_capability(
            plan.style_id,
            workflow_mode=plan.workflow_mode,
            requested_verbs=req_verbs,
            requested_intensity=req_intensity,
            has_bindable_target=has_actor,
            locked_fields=shot.locked_fields,
        )

        resolved_events: list[dict[str, Any]] = []
        shot_start = float(line_entry.get("start", 0.0)) if line_entry else 0.0
        shot_end = float(line_entry.get("end", shot_start + 2.0)) if line_entry else 2.0

        for ev in shot.events:
            if plan.workflow_mode == "promo":
                trig = resolve_promo_trigger(
                    bpm=plan.bpm,
                    offset=plan.offset,
                    beat=ev.trigger_beat,
                    shot_start=shot_start,
                    shot_end=shot_end,
                    fallback_ratio=ev.fallback_ratio,
                )
            else:
                trig = resolve_explainer_trigger(
                    line_entry,
                    keyword=ev.trigger_keyword,
                    nth=ev.trigger_nth,
                    fallback_ratio=ev.fallback_ratio,
                )
            trigger_at = trig["at"] if trig["at"] is not None else shot_start
            intervals = compute_phase_intervals(
                shot_start=shot_start,
                shot_end=shot_end,
                trigger_at=trigger_at,
                phase_ratios=ev.phase_ratios,
                fps=fps,
            )
            resolved_events.append({
                "event_id": ev.event_id,
                "target_id": ev.target_id,
                "contact_target_id": ev.contact_target_id,
                "verb": ev.verb,
                "trigger": trig,
                "intervals": intervals,
            })

        resolved_shots.append({
            "shot_id": shot.shot_id,
            "enabled": shot_enabled and not cap_audit["bypass"],
            "requested_intensity": cap_audit["requested_intensity"],
            "effective_intensity": cap_audit["effective_intensity"],
            "status": cap_audit["status"],
            "fallbacks": cap_audit["fallbacks"],
            "conflicts": cap_audit["conflicts"],
            "events": resolved_events,
        })

    return {
        "schema_version": plan.schema_version,
        "style_id": plan.style_id,
        "workflow_mode": plan.workflow_mode,
        "enabled": plan.enabled,
        "seed": plan.seed,
        "shots": resolved_shots,
    }


def save_motion_plan(project_dir: Path, plan: MotionPlan) -> Path:
    """持久化保存 motion_plan.json 到项目目录。"""
    path = project_dir / MOTION_PLAN_FILENAME
    path.write_text(json.dumps(plan.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_motion_plan(project_dir: Path) -> MotionPlan | None:
    """读取项目目录下的 motion_plan.json；旧项目不存在时返回 None（保持旁路兼容）。"""
    path = project_dir / MOTION_PLAN_FILENAME
    if not path.is_file():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    return MotionPlan.model_validate(raw)
