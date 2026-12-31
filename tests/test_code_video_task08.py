"""任务 08 回归测试：节奏排程（A/B 3-2-2-1 vs 1-2-2-3、36s 拉伸、24->15s 压缩、硬锁冲突、强度 0/50/100 与 verify_transfer 验收）。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any


FIXTURES_DIR = Path(__file__).resolve().parents[1] / "FrameMind_88cdbec" / "fixtures"
VERIFY_SCRIPT = Path(__file__).resolve().parents[1] / "FrameMind_88cdbec" / "verify_transfer.py"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def test_ab_pacing_and_independent_verify_transfer_plan(tmp_path: Path) -> None:
    """A/B 分别生成 3/2/2/1 与 1/2/2/3 视觉槽，并通过独立验收脚本 verify_transfer.py --stage plan --cases AB。"""
    from storyboard_analyzer.code_video.edit_plan import export_acceptance_projection
    from storyboard_analyzer.code_video.pace_planner import plan_pacing
    from storyboard_analyzer.code_video.reference_profile import build_reference_profile
    from storyboard_analyzer.code_video.translator import normalize_script_plan_to_source_plan

    source_plan = normalize_script_plan_to_source_plan(_load("script.json"))
    timeline = _load("timeline_mock.json")
    prof_a = build_reference_profile(_load("report_A.json"))
    prof_b = build_reference_profile(_load("report_B.json"))

    plan_a = plan_pacing(source_plan, prof_a, timeline=timeline, strategy="reference_first", intensity=100)
    plan_b = plan_pacing(source_plan, prof_b, timeline=timeline, strategy="reference_first", intensity=100)

    assert [s.start_ms for s in plan_a.slots] == [0, 1000, 3000, 6000, 8000, 12000, 15000, 18000]
    assert [s.start_ms for s in plan_b.slots] == [0, 6000, 9000, 12000, 16000, 18000, 21000, 23000]

    # 统计每句旁白覆盖的视觉槽数
    def _counts_by_line(plan: Any) -> list[int]:
        return [
            sum(1 for s in plan.slots if lid in s.line_ids)
            for lid in ("shot_01", "shot_02", "shot_03", "shot_04")
        ]

    assert _counts_by_line(plan_a) == [3, 2, 2, 1]
    assert _counts_by_line(plan_b) == [1, 2, 2, 3]

    # 导出合同投影并用官方独立检查器验收
    (tmp_path / "A.json").write_text(
        json.dumps(export_acceptance_projection(plan_a), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (tmp_path / "B.json").write_text(
        json.dumps(export_acceptance_projection(plan_b), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(VERIFY_SCRIPT), str(tmp_path), "--stage", "plan", "--cases", "AB"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"verify_transfer 失败：{proc.stdout}\n{proc.stderr}"


def test_stretch_36s_compress_15s_intensity_and_hard_lock_conflict() -> None:
    """验证 36s 等比拉伸、24->15s 压缩、强度 0/100 以及 5s 内放两个 4s 硬锁的冲突报告。"""
    from storyboard_analyzer.code_video.pace_planner import plan_pacing
    from storyboard_analyzer.code_video.reference_profile import build_reference_profile
    from storyboard_analyzer.code_video.translator import normalize_script_plan_to_source_plan

    source_plan = normalize_script_plan_to_source_plan(_load("script.json"))
    prof_a = build_reference_profile(_load("report_A.json"))

    # 1. A 等比拉伸到 36 秒
    plan_36 = plan_pacing(source_plan, prof_a, target_duration_ms=36000, strategy="reference_first", intensity=100)
    assert plan_36.duration_ms == 36000
    assert [s.start_ms for s in plan_36.slots] == [0, 1500, 4500, 9000, 12000, 18000, 22500, 27000]
    assert plan_36.slots[-1].end_ms == 36000

    # 2. 24 -> 15 秒压缩（所有槽 >= 1000ms，连续覆盖 [0, 15000)）
    plan_15 = plan_pacing(source_plan, prof_a, target_duration_ms=15000, min_slot_ms=1000, strategy="reference_first", intensity=100)
    assert plan_15.duration_ms == 15000
    assert plan_15.slots[0].start_ms == 0
    assert plan_15.slots[-1].end_ms == 15000
    assert all((s.end_ms - s.start_ms) >= 1000 for s in plan_15.slots)

    # 3. 强度 0 还原无参考基线（4 句 -> 4 槽）
    plan_0 = plan_pacing(source_plan, prof_a, target_duration_ms=24000, strategy="reference_first", intensity=0)
    assert len(plan_0.slots) == 4

    # 4. 5 秒内无法放下两个 4 秒硬锁 -> feasible=False 并返回冲突与调整建议
    plan_conflict = plan_pacing(
        source_plan,
        prof_a,
        target_duration_ms=5000,
        hard_locks=[
            {"slot_key": "lock_1", "duration_ms": 4000},
            {"slot_key": "lock_2", "duration_ms": 4000},
        ],
    )
    assert plan_conflict.feasible is False
    assert plan_conflict.conflicts
    assert plan_conflict.suggestions
