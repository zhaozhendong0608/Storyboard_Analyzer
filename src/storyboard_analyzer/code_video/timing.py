"""配音后校时与无旁白宣传片独立时钟模块（任务 09）。

提供：
- calibrate_edit_plan_with_timeline：根据实测 timeline.json 校正 EditPlan（区分 fixed 溢出阻断与 natural 自然总长）
- build_promo_clock_plan：不依赖 TTS 的宣传片独立时钟排程（仅在用户明确提供 BPM 时生成节拍事件）
- find_word_timestamp_ms：支持重复词 occurrence 的词级时间戳查找与无 words 估算降级
- compute_tts_cache_key：关联文本、音色、语速、语调与引擎版本的配音缓存键
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .edit_plan import BeatEvent, EditPlan, EditSlot
from .schemas import SourcePlan


def _ms_to_frame(ms: int, fps: int) -> int:
    return int(round(ms * fps / 1000.0))


def calibrate_edit_plan_with_timeline(
    plan: EditPlan | dict[str, Any],
    timeline: dict[str, Any],
    *,
    clock_mode: str = "natural",
    target_duration_ms: int | None = None,
) -> tuple[EditPlan, dict[str, Any]]:
    """用实测 timeline.json 校正剪辑计划，返回 (calibrated_plan, timing_report)。"""
    p = plan if isinstance(plan, EditPlan) else EditPlan.model_validate(plan)
    tl_lines = list(timeline.get("lines") or [])
    actual_duration_ms = int(round(float(timeline.get("duration") or 0.0) * 1000))
    if actual_duration_ms <= 0 and tl_lines:
        actual_duration_ms = max(int(round(float(l.get("end") or 0.0) * 1000)) for l in tl_lines)

    planned_ms = int(target_duration_ms) if target_duration_ms is not None else int(p.duration_ms)
    last_speech_end_ms = 0
    offending_line_ids: list[str] = []
    for line in tl_lines:
        end_ms = int(round(float(line.get("end") or 0.0) * 1000))
        if end_ms > last_speech_end_ms:
            last_speech_end_ms = end_ms
        if clock_mode == "fixed" and end_ms > planned_ms:
            lid = str(line.get("id") or "")
            if lid:
                offending_line_ids.append(lid)

    speech_overrun_ms = max(0, last_speech_end_ms - planned_ms)
    total_overrun_ms = max(0, actual_duration_ms - planned_ms)

    report: dict[str, Any] = {
        "clock_mode": clock_mode,
        "planned_duration_ms": planned_ms,
        "actual_duration_ms": actual_duration_ms,
        "last_speech_end_ms": last_speech_end_ms,
        "speech_overrun_ms": speech_overrun_ms,
        "total_overrun_ms": total_overrun_ms,
        "offending_line_ids": offending_line_ids,
        "delta_ms": actual_duration_ms - planned_ms,
    }

    if clock_mode == "fixed" and (speech_overrun_ms > 0 or total_overrun_ms > 0):
        conflicts = [
            f"固定总长 {planned_ms / 1000:.1f}s 无法容纳实测配音："
            f"发声结束于 {last_speech_end_ms / 1000:.1f}s（超出 {speech_overrun_ms / 1000:.1f}s），"
            f"含尾音总长 {actual_duration_ms / 1000:.1f}s（超出 {total_overrun_ms / 1000:.1f}s）"
        ]
        suggestions = [
            f"精简超出行（{', '.join(offending_line_ids) or '末行'}）的台词字数",
            "在允许范围内适当调快语速（如 +5% ~ +10%）",
            f"切换为自然语速模式，或将目标总长延长至 {actual_duration_ms / 1000:.1f}s",
        ]
        failed = p.model_copy(
            update={
                "feasible": False,
                "conflicts": list(p.conflicts) + conflicts,
                "suggestions": list(p.suggestions) + suggestions,
            }
        )
        return failed, report

    final_ms = actual_duration_ms if clock_mode == "natural" else planned_ms
    if final_ms <= 0:
        final_ms = p.duration_ms

    # 保持所有可行切点，若总长变化则调整末槽右边界确保连续覆盖 [0, final_ms)
    new_slots: list[EditSlot] = []
    for idx, slot in enumerate(p.slots):
        st = 0 if idx == 0 else new_slots[-1].end_ms
        if idx == len(p.slots) - 1:
            ed = final_ms
        else:
            ed = min(final_ms - (len(p.slots) - 1 - idx), max(st + 1, slot.end_ms))
        new_slots.append(
            slot.model_copy(
                update={
                    "start_ms": st,
                    "end_ms": max(st + 1, ed),
                    "start_frame": _ms_to_frame(st, p.fps),
                    "end_frame": _ms_to_frame(max(st + 1, ed), p.fps),
                }
            )
        )

    calibrated = p.model_copy(
        update={
            "duration_ms": final_ms,
            "clock_mode": "natural" if clock_mode == "natural" else "voiceover",
            "feasible": True,
            "slots": new_slots,
        }
    )
    return calibrated, report


def build_promo_clock_plan(
    source_plan: SourcePlan | dict[str, Any],
    *,
    target_duration_ms: int,
    fps: int = 30,
    bpm: float | None = None,
    offset_ms: int = 0,
) -> EditPlan:
    """构建无旁白宣传片独立时钟计划（不依赖 TTS，无用户 BPM 时绝不伪造节拍）。"""
    sp = source_plan if isinstance(source_plan, SourcePlan) else SourcePlan.model_validate(source_plan)
    total_ms = max(1000, int(target_duration_ms))
    shots = sp.shots or []
    count = max(1, len(shots))

    slots: list[EditSlot] = []
    for idx in range(count):
        st = int(round(idx * total_ms / count))
        ed = total_ms if idx == count - 1 else int(round((idx + 1) * total_ms / count))
        src_shot = shots[idx] if idx < len(shots) else None
        slots.append(
            EditSlot(
                slot_id=f"v_{idx + 1:02d}",
                start_ms=st,
                end_ms=max(st + 1, ed),
                start_frame=_ms_to_frame(st, fps),
                end_frame=_ms_to_frame(max(st + 1, ed), fps),
                source_shot_id=src_shot.source_shot_id if src_shot else (idx + 1),
                line_ids=[src_shot.line_id] if src_shot else [],
                reference_shot_ids=[],
                size=(src_shot.shot_size if src_shot and src_shot.shot_size else "MS"),
                motion="static",
                transition_in="none" if idx == 0 else "cut",
                transition_ms=0,
                visual_state=(src_shot.visual_action if src_shot else ""),
                provenance="promo_fixed_clock",
            )
        )

    beat_events: list[BeatEvent] = []
    if bpm is not None and float(bpm) > 0:
        beat_interval_ms = 60000.0 / float(bpm)
        n = 0
        while True:
            at = int(round(offset_ms + n * beat_interval_ms))
            if at >= total_ms:
                break
            if at >= 0:
                owner = next((s.slot_id for s in slots if s.start_ms <= at < s.end_ms), slots[-1].slot_id)
                beat_events.append(
                    BeatEvent(
                        event_id=f"beat_{n + 1:03d}",
                        slot_id=owner,
                        at_ms=at,
                        kind="bpm_beat",
                        description=f"BPM {bpm} 第 {n + 1} 拍",
                    )
                )
            n += 1

    return EditPlan(
        fps=fps,
        duration_ms=total_ms,
        clock_mode="promo_fixed",
        strategy="promo_fixed",
        intensity=0,
        feasible=True,
        slots=slots,
        beat_events=beat_events,
    )


def find_word_timestamp_ms(
    line: dict[str, Any],
    keyword: str,
    *,
    occurrence: int = 1,
) -> tuple[int | None, str]:
    """在单行 timeline 中查找关键词第 occurrence 次出现的起始毫秒，缺 words 时按字长线性估算。"""
    kw = (keyword or "").strip()
    if not kw or occurrence < 1:
        return None, "invalid"

    words = line.get("words") or []
    if words:
        hits = 0
        for w in words:
            wtext = str(w.get("text") or "")
            if kw in wtext:
                hits += 1
                if hits == occurrence:
                    return int(round(float(w.get("start") or 0.0) * 1000)), "word_timestamp"
        return None, "not_found"

    # 无 words 降级估算
    text = str(line.get("text") or "")
    start_ms = int(round(float(line.get("start") or 0.0) * 1000))
    end_ms = int(round(float(line.get("end") or 0.0) * 1000))
    if not text or end_ms <= start_ms:
        return None, "estimated_unavailable"
    pos = -1
    search_from = 0
    for _ in range(occurrence):
        pos = text.find(kw, search_from)
        if pos == -1:
            return None, "not_found"
        search_from = pos + len(kw)
    ratio = pos / max(1, len(text))
    return int(round(start_ms + ratio * (end_ms - start_ms))), "estimated"


def compute_tts_cache_key(
    lines: list[dict[str, Any]],
    *,
    voice: str,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    engine_version: str = "1",
) -> str:
    """生成关联文本、音色、语速、语调与引擎版本的稳定配音缓存键。"""
    payload = {
        "lines": lines,
        "voice": voice,
        "rate": rate,
        "pitch": pitch,
        "engine_version": engine_version,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]
