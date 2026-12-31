"""节奏排程引擎（任务 08）。

将标准化 SourcePlan、有序 ReferenceProfile 与可选模拟/实测时间轴映射为
连续无漂移、可离线验证的 EditPlan（支持一行跨多镜、多行共一镜、等比拉伸、压缩合并与硬锁冲突检测）。
"""

from __future__ import annotations

from typing import Any

from .edit_plan import BeatEvent, EditPlan, EditSlot
from .schemas import SourcePlan


def _normalize_motion(raw: str) -> str:
    low = (raw or "").strip().lower()
    if low in ("zoom in", "push in", "push_in", "dolly in", "推近", "缓推"):
        return "push_in"
    if low in ("zoom out", "pull out", "pull_out", "dolly out", "拉远"):
        return "pull_out"
    if low in ("pan left", "pan_left", "左摇"):
        return "pan_left"
    if low in ("pan right", "pan_right", "右摇"):
        return "pan_right"
    if low in ("static", "固定", "静止", ""):
        return "static"
    return "static"


def _normalize_transition(raw: str, *, is_first: bool, dissolve_ms: int = 400) -> tuple[str, int]:
    if is_first:
        return "none", 0
    low = (raw or "").strip().lower()
    if low in ("dissolve", "cross dissolve", "叠化", "溶入"):
        return "dissolve", int(dissolve_ms)
    return "cut", 0


def _build_semantic_segments(
    source_plan: SourcePlan,
    target_duration_ms: int,
    timeline: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """构造原稿各语义段在 [0, target_duration_ms) 上的归属区间。"""
    shots = source_plan.shots
    if not shots:
        return []

    raw_weights = [
        int(round((s.estimated_duration_sec or 3.0) * 1000))
        for s in shots
    ]
    total_w = sum(raw_weights) or len(shots) * 1000

    # 按累计比例计算无漂移边界
    segments: list[dict[str, Any]] = []
    acc = 0
    for idx, (s, w) in enumerate(zip(shots, raw_weights)):
        st = int(round(acc * target_duration_ms / total_w))
        acc += w
        ed = target_duration_ms if idx == len(shots) - 1 else int(round(acc * target_duration_ms / total_w))
        segments.append({
            "source_shot_id": s.source_shot_id,
            "line_id": s.line_id,
            "start_ms": st,
            "end_ms": max(st + 1, ed),
            "size": s.shot_size or "MS",
            "visual_action": s.visual_action or s.spoken_or_vo,
        })
    return segments


def _assign_semantic_owner(
    start_ms: int,
    end_ms: int,
    segments: list[dict[str, Any]],
) -> tuple[int | str, list[str], str]:
    """根据最大重叠区间确定该视觉槽对应的 source_shot_id 与覆盖的 line_ids。"""
    if not segments:
        return 1, [], ""
    overlaps: list[tuple[int, dict[str, Any]]] = []
    for seg in segments:
        ov = min(end_ms, seg["end_ms"]) - max(start_ms, seg["start_ms"])
        if ov > 0:
            overlaps.append((ov, seg))
    if not overlaps:
        # 兜底取最近段
        nearest = min(segments, key=lambda g: abs(g["start_ms"] - start_ms))
        return nearest["source_shot_id"], [nearest["line_id"]], nearest["visual_action"]

    # 主归属取最大重叠段（平局取先出现者）
    best = max(overlaps, key=lambda pair: pair[0])[1]
    line_ids = [seg["line_id"] for _, seg in overlaps]
    return best["source_shot_id"], line_ids, best["visual_action"]


def _ms_to_frame(ms: int, fps: int) -> int:
    return int(round(ms * fps / 1000.0))


def plan_pacing(
    source_plan: SourcePlan | dict[str, Any],
    reference_profile: dict[str, Any] | None = None,
    *,
    timeline: dict[str, Any] | None = None,
    target_duration_ms: int | None = None,
    fps: int = 30,
    strategy: str = "reference_first",
    intensity: int = 100,
    min_slot_ms: int = 1000,
    default_dissolve_ms: int = 400,
    transfer_pacing: bool = True,
    transfer_visual: bool = True,
    transfer_transition: bool = True,
    hard_locks: list[dict[str, Any]] | None = None,
) -> EditPlan:
    """生成连续无漂移的剪辑排程计划 EditPlan。"""
    sp = source_plan if isinstance(source_plan, SourcePlan) else SourcePlan.model_validate(source_plan)

    # 1. 确定目标总时长（毫秒）
    if target_duration_ms is not None:
        total_ms = int(target_duration_ms)
    elif timeline and timeline.get("duration"):
        total_ms = int(round(float(timeline["duration"]) * 1000))
    elif sp.target_duration_sec:
        total_ms = int(round(float(sp.target_duration_sec) * 1000))
    else:
        total_ms = int(round(sum((s.estimated_duration_sec or 3.0) for s in sp.shots) * 1000)) or 24000

    # 2. 校验硬锁可行性
    locks = list(hard_locks or [])
    locked_total_ms = sum(int(l.get("duration_ms") or 0) for l in locks)
    if locked_total_ms > total_ms:
        return EditPlan(
            fps=fps,
            duration_ms=total_ms,
            strategy=strategy,
            intensity=intensity,
            feasible=False,
            conflicts=[
                f"硬锁总时长（{locked_total_ms}ms）超过目标总时长（{total_ms}ms），无法排出可行方案"
            ],
            suggestions=[
                f"将目标总时长延长至至少 {locked_total_ms}ms，或解锁部分硬锁镜头"
            ],
        )

    segments = _build_semantic_segments(sp, total_ms, timeline=timeline)

    # 3. 决定是否使用参考片逐镜切点
    ref = reference_profile or {}
    ref_shots = list(ref.get("shots") or [])
    ref_total_ms = int(ref.get("total_duration_ms") or 0)
    use_ref_pacing = (
        bool(ref_shots)
        and ref_total_ms > 0
        and ref.get("shot_level_transfer_allowed", True)
        and transfer_pacing
        and strategy == "reference_first"
        and int(intensity) > 0
    )

    raw_slots: list[dict[str, Any]] = []
    dropped_notes: list[str] = []

    if use_ref_pacing:
        # 单调时间映射：t_target = round(t_ref * total_ms / ref_total_ms)
        mapped: list[dict[str, Any]] = []
        for idx, rs in enumerate(ref_shots):
            st = 0 if idx == 0 else int(round(int(rs["start_ms"]) * total_ms / ref_total_ms))
            ed = total_ms if idx == len(ref_shots) - 1 else int(round(int(rs["end_ms"]) * total_ms / ref_total_ms))
            mapped.append({
                "start_ms": st,
                "end_ms": ed,
                "ref_ids": [rs.get("shot_id", idx + 1)],
                "size": str(rs.get("shot_size") or "MS") if transfer_visual else "MS",
                "motion": _normalize_motion(str(rs.get("camera_movement") or "")) if transfer_visual else "static",
                "raw_transition": str(rs.get("transition_in") or "Cut") if transfer_transition else "Cut",
                "provenance": f"ref_shot:{rs.get('shot_id', idx + 1)}",
            })

        # 合并小于 min_slot_ms 的过短镜头（保留来源 ID 与合并理由）
        for item in mapped:
            dur = item["end_ms"] - item["start_ms"]
            if dur < min_slot_ms and raw_slots:
                raw_slots[-1]["end_ms"] = item["end_ms"]
                raw_slots[-1]["ref_ids"].extend(item["ref_ids"])
                dropped_notes.append(
                    f"参考镜 {item['ref_ids'][0]} 映射后仅 {dur}ms < {min_slot_ms}ms，已合并入上一槽"
                )
            else:
                raw_slots.append(item)

        # 若首槽过短且有后续槽，向后合并
        if len(raw_slots) > 1 and (raw_slots[0]["end_ms"] - raw_slots[0]["start_ms"]) < min_slot_ms:
            first = raw_slots.pop(0)
            raw_slots[0]["start_ms"] = 0
            raw_slots[0]["ref_ids"] = first["ref_ids"] + raw_slots[0]["ref_ids"]
            dropped_notes.append(f"首参考镜过短（<{min_slot_ms}ms），已向后合并")
    else:
        # 无参考基线 / 强度 0 / 原稿优先：按原稿语义段生成视觉槽
        for idx, seg in enumerate(segments):
            raw_slots.append({
                "start_ms": seg["start_ms"],
                "end_ms": seg["end_ms"],
                "ref_ids": [],
                "size": seg["size"],
                "motion": "static",
                "raw_transition": "Cut",
                "provenance": f"source_shot:{seg['source_shot_id']}",
            })

    # 4. 构造最终连续无漂移 EditSlot 列表
    final_slots: list[EditSlot] = []
    for idx, item in enumerate(raw_slots, start=1):
        st = 0 if idx == 1 else final_slots[-1].end_ms
        ed = total_ms if idx == len(raw_slots) else max(st + 1, int(item["end_ms"]))
        src_sid, line_ids, vis_action = _assign_semantic_owner(st, ed, segments)
        trans_in, trans_ms = _normalize_transition(
            item["raw_transition"],
            is_first=(idx == 1),
            dissolve_ms=default_dissolve_ms,
        )
        final_slots.append(
            EditSlot(
                slot_id=f"v_{idx:02d}",
                start_ms=st,
                end_ms=ed,
                start_frame=_ms_to_frame(st, fps),
                end_frame=_ms_to_frame(ed, fps),
                source_shot_id=src_sid,
                line_ids=line_ids,
                reference_shot_ids=item["ref_ids"],
                size=item["size"],
                motion=item["motion"],
                transition_in=trans_in,
                transition_ms=trans_ms,
                visual_state=vis_action,
                provenance=item["provenance"],
            )
        )

    return EditPlan(
        fps=fps,
        duration_ms=total_ms,
        clock_mode="voiceover",
        strategy=strategy,
        intensity=int(intensity),
        feasible=True,
        slots=final_slots,
        beat_events=[],
        dropped_notes=dropped_notes,
    )
