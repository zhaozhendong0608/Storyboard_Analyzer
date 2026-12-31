"""参考来源服务端解析与摘要模块（任务 06）。

核心原则：
1. 前端只传参考引用（report_filenames / primary_report），服务端重新读取授权目录内的报告文件，绝不信任客户端声称的测量值。
2. 严格防护路径穿越；报告缺失或重命名时明确报错，禁止静默切换到别的文件。
3. 简约稀疏报告（无可靠逐镜切点）走独立降级分支，标为 source_quality="sparse" 并输出告警。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .schemas import ReferenceContext, ReferenceQuality, ReferenceSummary


def _safe_resolve_report_path(reports_root: Path, rel_name: str) -> Path:
    """将报告相对路径安全解析到 reports_root 内，防止路径穿越与越界。"""
    clean = (rel_name or "").strip()
    if not clean or clean.startswith("/") or clean.startswith("\\") or ".." in Path(clean).parts:
        raise ValueError(f"非法的参考报告路径：{rel_name!r}")
    root = reports_root.resolve()
    target = (root / clean).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"参考报告路径越界：{rel_name!r}") from exc
    if not target.is_file():
        raise FileNotFoundError(f"找不到参考报告文件：{clean}（可能已被重命名或删除）")
    return target


def _parse_single_report(path: Path, rel_name: str) -> dict[str, Any]:
    """解析单份报告（支持专业逐镜报告与简约稀疏报告降级）。"""
    raw_bytes = path.read_bytes()
    content_hash = hashlib.sha256(raw_bytes).hexdigest()[:16]
    data = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"参考报告格式错误（非 JSON 对象）：{rel_name}")

    metadata = data.get("metadata") or {}
    title = str(metadata.get("title") or (data.get("overview") or {}).get("theme") or path.stem).strip()
    raw_shots = data.get("shots") or []
    warnings: list[str] = [str(w).strip() for w in (data.get("warnings") or []) if str(w).strip()]

    ordered_shots: list[dict[str, Any]] = []
    for idx, s in enumerate(raw_shots, start=1):
        if not isinstance(s, dict):
            continue
        start_ms = s.get("start_ms")
        end_ms = s.get("end_ms")
        if start_ms is None or end_ms is None:
            continue
        st = int(round(float(start_ms)))
        ed = int(round(float(end_ms)))
        if ed <= st:
            continue
        ordered_shots.append({
            "shot_id": s.get("shot_id", idx),
            "start_ms": st,
            "end_ms": ed,
            "duration_ms": ed - st,
            "shot_size": str(s.get("shot_size") or "").strip(),
            "camera_movement": str(s.get("camera_movement") or "").strip(),
            "transition_in": str(s.get("transition_in") or "").strip(),
            "editing_intent": str(s.get("editing_intent") or "").strip(),
            "visual_description": str(s.get("visual_description") or "").strip(),
        })

    if ordered_shots:
        coverage_ms = max(s["end_ms"] for s in ordered_shots) - min(s["start_ms"] for s in ordered_shots)
        quality: ReferenceQuality = "full" if len(ordered_shots) >= 2 else "partial"
    else:
        # 简约稀疏报告降级适配器（仅有 representative_point 或无切镜时刻）
        coverage_ms = int(round(float(metadata.get("duration_ms") or 0)))
        quality = "sparse"
        if not any("切点" in w or "稀疏" in w or "关键帧" in w for w in warnings):
            warnings.append("该报告缺少可靠的逐镜切点时刻，已进入降级模式（仅提供参考建议，不参与逐镜迁移）")

    return {
        "filename": rel_name,
        "title": title,
        "source_revision": content_hash,
        "valid_shot_count": len(ordered_shots),
        "coverage_ms": max(0, coverage_ms),
        "source_quality": quality,
        "warnings": warnings,
        "shots": ordered_shots,
        "pacing_metrics": data.get("pacing_metrics") or {},
        "narrative_structure": data.get("narrative_structure") or [],
    }


def resolve_reference_context(
    ctx: ReferenceContext | dict[str, Any],
    *,
    reports_root: Path,
) -> tuple[dict[str, Any], ReferenceSummary]:
    """服务端解析 ReferenceContext，返回 (reference_profile_dict, ReferenceSummary)。"""
    context = ctx if isinstance(ctx, ReferenceContext) else ReferenceContext.model_validate(ctx)
    filenames: list[str] = []
    for name in context.report_filenames:
        clean = str(name or "").strip()
        if clean and clean not in filenames:
            filenames.append(clean)
    primary = context.primary_report.strip()
    if primary and primary not in filenames:
        filenames.insert(0, primary)
    if not primary and filenames:
        primary = filenames[0]

    if not filenames:
        empty_summary = ReferenceSummary(
            source_quality="none",
            warnings=["未选择参考报告，将按无参考模式生成"],
        )
        return {
            "schema_version": "1.0.0",
            "reference_context": context.model_dump(),
            "primary_report": "",
            "secondary_reports": [],
            "reports": {},
            "summary": empty_summary.model_dump(),
        }, empty_summary

    parsed_reports: dict[str, dict[str, Any]] = {}
    for rel in filenames:
        resolved_path = _safe_resolve_report_path(reports_root, rel)
        parsed_reports[rel] = _parse_single_report(resolved_path, rel)

    primary_data = parsed_reports[primary]
    secondary_list = [r for r in filenames if r != primary]
    all_warnings = list(primary_data["warnings"])

    summary = ReferenceSummary(
        primary_report=primary,
        primary_title=primary_data["title"],
        secondary_reports=secondary_list,
        valid_shot_count=primary_data["valid_shot_count"],
        coverage_ms=primary_data["coverage_ms"],
        source_quality=primary_data["source_quality"],
        source_revision=primary_data["source_revision"],
        warnings=all_warnings,
    )

    profile: dict[str, Any] = {
        "schema_version": "1.0.0",
        "source_revision": primary_data["source_revision"],
        "source_type": context.source_type,
        "primary_report": primary,
        "secondary_reports": secondary_list,
        "distill_notes": context.distill_notes,
        "reference_context": context.model_dump(),
        "reports": parsed_reports,
        "summary": summary.model_dump(),
    }
    return profile, summary
