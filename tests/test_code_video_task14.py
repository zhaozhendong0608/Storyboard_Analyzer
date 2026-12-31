"""任务 14 回归测试：四组参考报告端到端计划与消融验证，以及真实 BB-Video MP4 导出封装。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from storyboard_analyzer.code_video.edit_plan import export_acceptance_projection
from storyboard_analyzer.code_video.pace_planner import plan_pacing
from storyboard_analyzer.code_video.plan_player import export_plan_runtime_bundle
from storyboard_analyzer.code_video.reference_profile import build_reference_profile
from storyboard_analyzer.code_video.runner import build_render_command
from storyboard_analyzer.code_video.schemas import RenderTaskConfig
from storyboard_analyzer.code_video.timing import calibrate_edit_plan_with_timeline
from storyboard_analyzer.code_video.translator import normalize_script_plan_to_source_plan
from storyboard_analyzer.code_video.visual_mapping import build_render_directives


FIXTURES_DIR = Path(__file__).resolve().parents[1] / "FrameMind_88cdbec" / "fixtures"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def build_case_artifacts(case_key: str, work_dir: Path, out_dir: Path) -> dict[str, Path]:
    """按正式管线构建单个用例（A/B/C/D）的工程目录与验收投影 JSON。"""
    sp = normalize_script_plan_to_source_plan(_load("script.json"))
    tl = _load("timeline_mock.json")
    prof = build_reference_profile(_load(f"report_{case_key}.json"))

    plan = plan_pacing(sp, prof, timeline=tl, strategy="reference_first", intensity=100)
    cal_plan, _ = calibrate_edit_plan_with_timeline(plan, tl, clock_mode="fixed", target_duration_ms=24000)
    assert cal_plan.feasible is True

    directives = build_render_directives(cal_plan, style_id="whiteboard", aspect="16:9")
    proj_dir = work_dir / f"case_{case_key}"
    export_plan_runtime_bundle(
        proj_dir,
        cal_plan,
        directives,
        title=f"Transfer Acceptance {case_key}",
        diagnostic_mode=True,
        include_timeline_js=False,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{case_key}.json"
    json_path.write_text(
        json.dumps(export_acceptance_projection(cal_plan), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    mp4_path = out_dir / f"{case_key}.mp4"
    return {"proj_dir": proj_dir, "json_path": json_path, "mp4_path": mp4_path}


def test_ablation_switches_are_independent() -> None:
    """消融测试：无参考、关闭视觉、关闭节奏三个开关各自独立生效。"""
    sp = normalize_script_plan_to_source_plan(_load("script.json"))
    tl = _load("timeline_mock.json")
    prof_c = build_reference_profile(_load("report_C.json"))

    # 1. 无参考
    plan_no_ref = plan_pacing(sp, None, timeline=tl, strategy="reference_first", intensity=100)
    assert len(plan_no_ref.slots) == 4

    # 2. 关闭视觉（保留 C 的 8 镜节奏，但第 2 镜不再是 CU/push_in）
    plan_no_vis = plan_pacing(sp, prof_c, timeline=tl, transfer_pacing=True, transfer_visual=False)
    assert len(plan_no_vis.slots) == 8
    assert plan_no_vis.slots[1].size == "MS" and plan_no_vis.slots[1].motion == "static"

    # 3. 关闭节奏（回退到 4 镜语义基线）
    plan_no_pace = plan_pacing(sp, prof_c, timeline=tl, transfer_pacing=False, transfer_visual=True)
    assert len(plan_no_pace.slots) == 4


def test_build_case_artifacts_generates_valid_render_cmd(tmp_path: Path) -> None:
    """验证 A/B/C/D 构建产物完整并能拼装合法的 BB-Video render.mjs 命令。"""
    work_dir = tmp_path / "work"
    out_dir = tmp_path / "actual"
    for key in ("A", "B", "C", "D"):
        arts = build_case_artifacts(key, work_dir, out_dir)
        assert (arts["proj_dir"] / "index.html").is_file()
        assert (arts["proj_dir"] / "plan_data.js").is_file()
        assert arts["json_path"].is_file()
        cmd = build_render_command(
            arts["proj_dir"],
            RenderTaskConfig(aspect="16:9", draft=False, offline=True, no_bgm=True, force=True),
            out_file=arts["mp4_path"],
        )
        assert "--out" in cmd and str(arts["mp4_path"].resolve()) in cmd
