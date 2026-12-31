"""任务 07 回归测试：有序逐镜参考特征提取（A/B 区分、C 景别运镜、D 叠化、稀疏报告与异常时间轴降级）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from storyboard_analyzer.script_studio import aggregate_style_fingerprint


FIXTURES_DIR = Path(__file__).resolve().parents[1] / "FrameMind_88cdbec" / "fixtures"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def test_ab_old_fingerprint_equal_but_reference_profile_distinguishes_order() -> None:
    """A 与 B 旧聚合指纹完全相同，但 build_reference_profile 精确区分前密后疏与前疏后密。"""
    from storyboard_analyzer.code_video.reference_profile import build_reference_profile

    rep_a = _load("report_A.json")
    rep_b = _load("report_B.json")

    from storyboard_analyzer.schemas import StoryboardReport

    fp_a = aggregate_style_fingerprint([StoryboardReport.model_validate(rep_a)], creator_name="Test", style_bible_markdown="同款风格")
    fp_b = aggregate_style_fingerprint([StoryboardReport.model_validate(rep_b)], creator_name="Test", style_bible_markdown="同款风格")
    assert fp_a.model_dump() == fp_b.model_dump()

    prof_a = build_reference_profile(rep_a)
    prof_b = build_reference_profile(rep_b)

    assert prof_a["duration_sequence_ms"] == [1000, 2000, 3000, 2000, 4000, 3000, 3000, 6000]
    assert prof_b["duration_sequence_ms"] == [6000, 3000, 3000, 4000, 2000, 3000, 2000, 1000]
    # 首镜开场不计入切镜，8 镜恰好 7 个内部切点
    assert prof_a["cut_points_ms"] == [1000, 3000, 6000, 8000, 12000, 15000, 18000]
    assert len(prof_a["cut_points_ms"]) == 7
    assert prof_a["opening_window_6s"]["shot_starts"] == 3
    assert prof_a["opening_window_6s"]["internal_boundaries"] == 2
    assert prof_b["opening_window_6s"]["shot_starts"] == 1
    assert prof_b["opening_window_6s"]["internal_boundaries"] == 0
    assert prof_a["coverage_ratio"] == 1.0
    assert prof_a["shot_level_transfer_allowed"] is True


def test_c_and_d_preserve_per_shot_visual_and_transition_differences() -> None:
    """C 仅第 2 镜景别/运镜变化，D 仅第 3 镜入场转场变化。"""
    from storyboard_analyzer.code_video.reference_profile import build_reference_profile

    prof_a = build_reference_profile(_load("report_A.json"))
    prof_c = build_reference_profile(_load("report_C.json"))
    prof_d = build_reference_profile(_load("report_D.json"))

    # C: 仅第 2 镜（下标 1）变化
    for idx in range(8):
        if idx == 1:
            assert prof_c["shots"][idx]["shot_size"] == "CU"
            assert prof_c["shots"][idx]["camera_movement"] == "Zoom In"
        else:
            assert prof_c["shots"][idx]["shot_size"] == prof_a["shots"][idx]["shot_size"]
            assert prof_c["shots"][idx]["camera_movement"] == prof_a["shots"][idx]["camera_movement"]

    # D: 仅第 3 镜（下标 2）入场变为 Dissolve
    for idx in range(8):
        if idx == 2:
            assert prof_d["shots"][idx]["transition_in"].lower() == "dissolve"
        else:
            assert prof_d["shots"][idx]["transition_in"] == prof_a["shots"][idx]["transition_in"]


def test_sparse_and_anomalous_reports_degrade_safely() -> None:
    """simple_sparse 无精确切点与 BPM；乱序、重叠、2 秒缺口与空报告均准确计算覆盖率并标记降级。"""
    from storyboard_analyzer.code_video.reference_profile import build_reference_profile

    # 1. simple_sparse.json
    prof_sparse = build_reference_profile(_load("simple_sparse.json"))
    assert prof_sparse["cut_points_ms"] == []
    assert prof_sparse["bpm"] is None
    assert prof_sparse["shot_level_transfer_allowed"] is False
    assert prof_sparse["source_quality"] == "sparse"

    # 2. 乱序 + 重叠 + 2 秒缺口（总长 10000ms，覆盖 [0,3000] U [2000,4000] U [6000,10000] = 8000ms -> 0.8）
    anomalous = {
        "metadata": {"title": "异常时间轴", "duration_ms": 10000},
        "shots": [
            {"shot_id": 3, "start_ms": 6000, "end_ms": 10000, "shot_size": "MS", "camera_movement": "Static"},
            {"shot_id": 1, "start_ms": 0, "end_ms": 3000, "shot_size": "MS", "camera_movement": "Static"},
            {"shot_id": 2, "start_ms": 2000, "end_ms": 4000, "shot_size": "CU", "camera_movement": "Static"},
        ],
    }
    prof_anom = build_reference_profile(anomalous)
    assert [s["shot_id"] for s in prof_anom["shots"]] == [1, 2, 3]
    assert abs(prof_anom["coverage_ratio"] - 0.8) < 1e-6
    assert any("重叠" in a for a in prof_anom["anomalies"])
    assert any("缺口" in a for a in prof_anom["anomalies"])

    # 3. 空报告
    prof_empty = build_reference_profile({"metadata": {"title": "空报告", "duration_ms": 0}, "shots": []})
    assert prof_empty["coverage_ratio"] == 0.0
    assert prof_empty["shot_level_transfer_allowed"] is False
