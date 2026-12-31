"""有序逐镜参考特征提取器（任务 07）。

纯函数 build_reference_profile(report, evidence=None, options=None)：
- 保留精确镜头顺序、cut_points_ms（首镜不计切镜）、duration_sequence_ms 与逐镜景别/运镜/转场/意图。
- 对齐 [0, total_duration_ms] 并按区间并集计算 coverage_ratio，检测乱序/重叠/缺口/越界/稀疏报告。
- 无音轨证据时不虚构 BPM；不破坏既有 aggregate_style_fingerprint 与 schema_version=1.0.0。
"""

from __future__ import annotations

from typing import Any


def _compute_union_ms(intervals: list[tuple[int, int]]) -> int:
    """计算半开区间列表 [start, end) 的并集总毫秒数。"""
    valid = sorted((s, e) for s, e in intervals if e > s)
    if not valid:
        return 0
    total = 0
    cur_s, cur_e = valid[0]
    for s, e in valid[1:]:
        if s <= cur_e:
            cur_e = max(cur_e, e)
        else:
            total += cur_e - cur_s
            cur_s, cur_e = s, e
    total += cur_e - cur_s
    return total


def _extract_rules_suggestions(report: dict[str, Any]) -> list[dict[str, str]]:
    """将 reusable_rules 规范化为可确认的 trigger/action/scope/source 建议清单。"""
    out: list[dict[str, str]] = []
    for raw in report.get("reusable_rules") or []:
        if isinstance(raw, dict):
            out.append({
                "trigger": str(raw.get("trigger") or raw.get("condition") or "").strip(),
                "action": str(raw.get("action") or raw.get("rule") or "").strip(),
                "scope": str(raw.get("scope") or "conditional").strip(),
                "source": "report_reusable_rules",
            })
        elif isinstance(raw, str) and raw.strip():
            out.append({
                "trigger": "contextual",
                "action": raw.strip(),
                "scope": "conditional",
                "source": "report_reusable_rules",
            })
    return [r for r in out if r["action"]]


def build_reference_profile(
    report: dict[str, Any],
    evidence: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """从单份分镜报告与可选检测证据提取有序逐镜参考特征（纯函数）。"""
    data = report.model_dump() if hasattr(report, "model_dump") else dict(report or {})
    ev = dict(evidence or {})
    opts = dict(options or {})

    metadata = data.get("metadata") or {}
    title = str(metadata.get("title") or (data.get("overview") or {}).get("theme") or "未命名参考").strip()
    source_id = str(metadata.get("source") or opts.get("source_id") or "").strip()
    raw_shots = data.get("shots") or []
    warnings: list[str] = [str(w).strip() for w in (data.get("warnings") or []) if str(w).strip()]
    anomalies: list[str] = []

    # 1. 解析原始镜头并检测乱序、零长/负值
    parsed: list[tuple[int, dict[str, Any]]] = []
    prev_raw_start: int | None = None
    out_of_order = False
    for idx, s in enumerate(raw_shots, start=1):
        if not isinstance(s, dict):
            continue
        raw_st = s.get("start_ms")
        raw_ed = s.get("end_ms")
        if raw_st is None or raw_ed is None:
            anomalies.append(f"镜头 {s.get('shot_id', idx)} 缺少 start_ms/end_ms")
            continue
        st = int(round(float(raw_st)))
        ed = int(round(float(raw_ed)))
        if st < 0 or ed <= st:
            anomalies.append(f"镜头 {s.get('shot_id', idx)} 时间区间非法 [{st}, {ed})")
            continue
        if prev_raw_start is not None and st < prev_raw_start:
            out_of_order = True
        prev_raw_start = st
        parsed.append((idx, {
            "shot_id": s.get("shot_id", idx),
            "raw_start_ms": st,
            "raw_end_ms": ed,
            "shot_size": str(s.get("shot_size") or "").strip(),
            "camera_movement": str(s.get("camera_movement") or "").strip(),
            "transition_in": str(s.get("transition_in") or "").strip(),
            "editing_intent": str(s.get("editing_intent") or "").strip(),
            "visual_description": str(s.get("visual_description") or "").strip(),
            "on_screen_text": s.get("on_screen_text"),
        }))

    if out_of_order:
        anomalies.append("原报告镜头存在乱序，已按 start_ms 稳定排序")

    # 按 start_ms 稳定排序（保留原始序号作为 tie-breaker）
    parsed.sort(key=lambda pair: (pair[1]["raw_start_ms"], pair[0]))

    # 计算参考总时长
    meta_dur_ms = int(round(float(metadata.get("duration_ms") or 0)))
    max_shot_end = max((p[1]["raw_end_ms"] for p in parsed), default=0)
    total_duration_ms = meta_dur_ms if meta_dur_ms > 0 else max_shot_end

    # 2. 裁剪到 [0, total_duration_ms] 并检查重叠与缺口
    ordered_shots: list[dict[str, Any]] = []
    clamped_intervals: list[tuple[int, int]] = []
    for order_idx, (_, item) in enumerate(parsed, start=1):
        st = max(0, min(item["raw_start_ms"], total_duration_ms)) if total_duration_ms > 0 else item["raw_start_ms"]
        ed = max(0, min(item["raw_end_ms"], total_duration_ms)) if total_duration_ms > 0 else item["raw_end_ms"]
        if ed <= st:
            continue
        if ordered_shots:
            prev_ed = ordered_shots[-1]["end_ms"]
            if st < prev_ed:
                anomalies.append(f"镜头 {item['shot_id']} 与上一镜重叠（{prev_ed - st}ms）")
            elif st > prev_ed:
                anomalies.append(f"镜头 {item['shot_id']} 前存在 {st - prev_ed}ms 时间缺口")
        dur = ed - st
        norm_st = round(st / total_duration_ms, 6) if total_duration_ms > 0 else 0.0
        norm_ed = round(ed / total_duration_ms, 6) if total_duration_ms > 0 else 0.0
        ordered_shots.append({
            "source_id": source_id,
            "order": order_idx,
            "shot_id": item["shot_id"],
            "start_ms": st,
            "end_ms": ed,
            "duration_ms": dur,
            "raw_start_ms": item["raw_start_ms"],
            "raw_end_ms": item["raw_end_ms"],
            "norm_start": norm_st,
            "norm_end": norm_ed,
            "shot_size": item["shot_size"],
            "camera_movement": item["camera_movement"],
            "transition_in": "none" if order_idx == 1 else (item["transition_in"] or "Cut"),
            "editing_intent": item["editing_intent"],
            "visual_description": item["visual_description"],
            "on_screen_text": item["on_screen_text"],
        })
        clamped_intervals.append((st, ed))

    union_ms = _compute_union_ms(clamped_intervals)
    coverage_ratio = round(union_ms / total_duration_ms, 6) if total_duration_ms > 0 else 0.0

    # 3. 精确切点（首镜开场不计入切镜，连续 N 镜产生 N-1 个内部边界）
    duration_sequence_ms = [s["duration_ms"] for s in ordered_shots]
    cut_points_ms = [s["start_ms"] for s in ordered_shots[1:]]

    # 4. 前 6 秒观察窗统计（[0, 6000)）
    win_end = 6000
    win_starts = sum(1 for s in ordered_shots if 0 <= s["start_ms"] < win_end)
    win_internal_bounds = sum(1 for cp in cut_points_ms if 0 < cp < win_end)

    # 5. 景别统计（镜数分布与时长加权分布分列）
    size_by_count: dict[str, int] = {}
    size_by_duration_ms: dict[str, int] = {}
    for s in ordered_shots:
        sz = s["shot_size"] or "UNKNOWN"
        size_by_count[sz] = size_by_count.get(sz, 0) + 1
        size_by_duration_ms[sz] = size_by_duration_ms.get(sz, 0) + s["duration_ms"]

    # 6. 来源质量与是否允许逐镜迁移
    has_rep_points_only = bool(data.get("content_segments")) and not ordered_shots
    if not ordered_shots:
        source_quality = "sparse" if has_rep_points_only else "none"
        shot_level_allowed = False
        if has_rep_points_only:
            warnings.append("仅包含 representative_point 静态代表时刻，无可靠切点，已禁用逐镜迁移")
    elif coverage_ratio < 0.85 or any("重叠" in a for a in anomalies):
        source_quality = "partial"
        shot_level_allowed = len(ordered_shots) >= 2 and coverage_ratio >= 0.5
    else:
        source_quality = "full"
        shot_level_allowed = True

    # 无音轨实测证据时严禁虚构 BPM
    bpm_val = ev.get("measured_bpm") if isinstance(ev.get("measured_bpm"), (int, float)) else None

    return {
        "schema_version": "1.0.0",
        "title": title,
        "source_id": source_id,
        "total_duration_ms": total_duration_ms,
        "coverage_ms": union_ms,
        "coverage_ratio": coverage_ratio,
        "source_quality": source_quality,
        "shot_level_transfer_allowed": shot_level_allowed,
        "shots": ordered_shots,
        "duration_sequence_ms": duration_sequence_ms,
        "cut_points_ms": cut_points_ms,
        "opening_window_6s": {
            "window_ms": [0, win_end],
            "shot_starts": win_starts,
            "internal_boundaries": win_internal_bounds,
        },
        "shot_size_by_count": size_by_count,
        "shot_size_by_duration_ms": size_by_duration_ms,
        "pacing_metrics": data.get("pacing_metrics") or {},
        "narrative_structure": data.get("narrative_structure") or [],
        "bpm": bpm_val,
        "field_evidence": {
            "cuts": "video_detect" if ev.get("scene_cuts_ms") else ("report_inferred" if ordered_shots else "unknown"),
            "bpm": "audio_measured" if bpm_val is not None else "unknown",
        },
        "rules_suggestions": _extract_rules_suggestions(data),
        "anomalies": anomalies,
        "warnings": warnings,
    }
