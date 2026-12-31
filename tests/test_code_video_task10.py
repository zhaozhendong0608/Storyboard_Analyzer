"""任务 10 回归测试：视觉映射 VisualDirective、A/B/C/D 全量计划验收、品牌色锁定、竖屏安全区与降级标注。"""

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


def test_abcd_full_plan_passes_verify_transfer_and_directives_geometry(tmp_path: Path) -> None:
    """A/B/C/D 全量计划通过 verify_transfer.py --stage plan；A/C 仅第 2 镜几何变化，A/D 仅第 3 镜叠化。"""
    from storyboard_analyzer.code_video.edit_plan import export_acceptance_projection
    from storyboard_analyzer.code_video.pace_planner import plan_pacing
    from storyboard_analyzer.code_video.reference_profile import build_reference_profile
    from storyboard_analyzer.code_video.translator import normalize_script_plan_to_source_plan
    from storyboard_analyzer.code_video.visual_mapping import build_render_directives

    sp = normalize_script_plan_to_source_plan(_load("script.json"))
    tl = _load("timeline_mock.json")

    plans = {}
    directives = {}
    for key in ("A", "B", "C", "D"):
        prof = build_reference_profile(_load(f"report_{key}.json"))
        plan = plan_pacing(sp, prof, timeline=tl, strategy="reference_first", intensity=100)
        plans[key] = plan
        directives[key] = build_render_directives(plan, style_id="whiteboard", aspect="16:9")
        (tmp_path / f"{key}.json").write_text(
            json.dumps(export_acceptance_projection(plan), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    proc = subprocess.run(
        [sys.executable, str(VERIFY_SCRIPT), str(tmp_path), "--stage", "plan"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"verify_transfer ABCD plan 失败：{proc.stdout}\n{proc.stderr}"

    # A vs C：仅第 2 镜（v_02）构图与缩放曲线变化（MS 0.16 固定 -> CU 0.20..0.28 线性推近）
    dir_a = directives["A"].directives
    dir_c = directives["C"].directives
    for i in range(8):
        if i == 1:
            assert dir_a[i].scale_start == 1.0 and dir_a[i].scale_end == 1.0
            assert dir_c[i].scale_start == 1.25 and dir_c[i].scale_end == 1.75
            assert dir_c[i].subject_width_start == 0.20 and dir_c[i].subject_width_end == 0.28
        else:
            assert dir_a[i].scale_start == dir_c[i].scale_start
            assert dir_a[i].scale_end == dir_c[i].scale_end

    # A vs D：仅第 3 镜（v_03）入场变为 dissolve 400ms
    dir_d = directives["D"].directives
    for i in range(8):
        if i == 2:
            assert dir_a[i].transition_in == "cut" and dir_a[i].transition_ms == 0
            assert dir_d[i].transition_in == "dissolve" and dir_d[i].transition_ms == 400
        else:
            assert dir_a[i].transition_in == dir_d[i].transition_in
            assert dir_a[i].transition_ms == dir_d[i].transition_ms


def test_brand_lock_vertical_safe_area_and_style_capabilities() -> None:
    """品牌色锁定不受参考影响；竖屏重排安全区；不支持的 3D 运镜记录降级；风格能力表不虚标 49 套全支持。"""
    from storyboard_analyzer.code_video.edit_plan import EditPlan, EditSlot
    from storyboard_analyzer.code_video.visual_mapping import (
        build_render_directives,
        get_style_capabilities,
    )

    plan = EditPlan(
        fps=30,
        duration_ms=6000,
        slots=[
            EditSlot(
                slot_id="v_01",
                start_ms=0,
                end_ms=3000,
                source_shot_id=10,
                line_ids=["shot_01"],
                size="CU",
                motion="orbit_3d",
                transition_in="none",
                transition_ms=0,
            ),
            EditSlot(
                slot_id="v_02",
                start_ms=3000,
                end_ms=6000,
                source_shot_id=20,
                line_ids=["shot_02"],
                size="MS",
                motion="static",
                transition_in="dissolve",
                transition_ms=400,
            ),
        ],
    )

    brand = {"primary": "#112233", "accent": "#FF5500"}
    rd = build_render_directives(
        plan,
        style_id="whiteboard",
        aspect="9:16",
        brand_colors=brand,
        lock_brand=True,
    )
    assert rd.directives[0].color_tokens["primary"] == "#112233"
    assert rd.directives[0].color_tokens["accent"] == "#FF5500"
    assert rd.directives[0].support_status == "degraded"
    assert rd.directives[0].degrade_reason
    # 竖屏安全区限制主体焦点居中收敛，避免裁切
    assert 0.25 <= rd.directives[0].focus_x <= 0.75

    # 风格能力表：whiteboard 已验证，未验证风格明确标注 unverified
    cap_wb = get_style_capabilities("whiteboard")
    cap_other = get_style_capabilities("tarot")
    assert cap_wb["verified_adapter"] is True
    assert cap_other["verified_adapter"] is False
