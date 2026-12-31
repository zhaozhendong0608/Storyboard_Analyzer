"""任务 11 回归测试：BB-Video 受控播放层、plan_data.js 绑定校验、无状态随机跳转与叠化/推近计算。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


FIXTURES_DIR = Path(__file__).resolve().parents[1] / "FrameMind_88cdbec" / "fixtures"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def test_plan_runtime_bundle_generation_and_binding_guard(tmp_path: Path) -> None:
    """受控层写出 plan_data.js + index.html；若模型返回忽略计划的 HTML，校验必须拦截。"""
    from storyboard_analyzer.code_video.pace_planner import plan_pacing
    from storyboard_analyzer.code_video.plan_player import (
        export_plan_runtime_bundle,
        verify_html_plan_binding,
    )
    from storyboard_analyzer.code_video.reference_profile import build_reference_profile
    from storyboard_analyzer.code_video.translator import normalize_script_plan_to_source_plan
    from storyboard_analyzer.code_video.visual_mapping import build_render_directives

    sp = normalize_script_plan_to_source_plan(_load("script.json"))
    prof_c = build_reference_profile(_load("report_C.json"))
    plan_c = plan_pacing(sp, prof_c, timeline=_load("timeline_mock.json"), strategy="reference_first", intensity=100)
    dirs_c = build_render_directives(plan_c, style_id="whiteboard", aspect="16:9")

    pdir = tmp_path / "proj_c"
    pdir.mkdir()
    bundle = export_plan_runtime_bundle(pdir, plan_c, dirs_c, diagnostic_mode=False)

    assert (pdir / "plan_data.js").is_file()
    assert (pdir / "edit_plan.json").is_file()
    assert (pdir / "render_directives.json").is_file()
    assert (pdir / "index.html").is_file()

    html = (pdir / "index.html").read_text(encoding="utf-8")
    assert "plan_data.js" in html
    assert "EV.composition" in html
    assert verify_html_plan_binding(html, bundle["plan_digest"]) is True

    # 模拟模型返回忽略计划的自由 HTML（平均 3 秒一镜、未载入 plan_data.js）
    rogue_html = "<!doctype html><html><body><script>EV.composition({build:()=>({render(){}})});</script></body></html>"
    assert verify_html_plan_binding(rogue_html, bundle["plan_digest"]) is False


def test_stateless_frame_evaluation_random_seek_c_zoom_and_d_dissolve() -> None:
    """无状态帧计算：先 8s 再回 1s 与顺序一致；C 第 2 镜线性推近；D 3.2s 半透明叠化、3.4s 仅新镜。"""
    from storyboard_analyzer.code_video.pace_planner import plan_pacing
    from storyboard_analyzer.code_video.plan_player import evaluate_frame_state
    from storyboard_analyzer.code_video.reference_profile import build_reference_profile
    from storyboard_analyzer.code_video.translator import normalize_script_plan_to_source_plan
    from storyboard_analyzer.code_video.visual_mapping import build_render_directives

    sp = normalize_script_plan_to_source_plan(_load("script.json"))
    tl = _load("timeline_mock.json")

    dirs_c = build_render_directives(
        plan_pacing(sp, build_reference_profile(_load("report_C.json")), timeline=tl),
        style_id="whiteboard",
    )
    dirs_d = build_render_directives(
        plan_pacing(sp, build_reference_profile(_load("report_D.json")), timeline=tl),
        style_id="whiteboard",
    )

    # 随机跳转一致性：先 8000ms 再 1000ms == 直接 1000ms
    s1_direct = evaluate_frame_state(dirs_c, 1000)
    _ = evaluate_frame_state(dirs_c, 8000)
    s1_after_seek = evaluate_frame_state(dirs_c, 1000)
    assert s1_direct == s1_after_seek

    # C 第 2 镜 [1000, 3000) 线性推近：1000ms -> 0.20, 2000ms -> 0.24
    assert abs(s1_direct["subject_width"] - 0.20) < 1e-6
    s_mid_c = evaluate_frame_state(dirs_c, 2000)
    assert s_mid_c["active_slot_id"] == "v_02"
    assert abs(s_mid_c["subject_width"] - 0.24) < 1e-6

    # D 第 3 镜 [3000, 3400) 叠化：3200ms 时 alpha=0.5 且保留 v_02；3400ms 时 alpha=1.0 无 prev
    s_dissolve_mid = evaluate_frame_state(dirs_d, 3200)
    assert s_dissolve_mid["active_slot_id"] == "v_03"
    assert s_dissolve_mid["prev_slot_id"] == "v_02"
    assert abs(s_dissolve_mid["alpha"] - 0.5) < 1e-6

    s_dissolve_end = evaluate_frame_state(dirs_d, 3400)
    assert s_dissolve_end["active_slot_id"] == "v_03"
    assert s_dissolve_end["prev_slot_id"] is None
    assert abs(s_dissolve_end["alpha"] - 1.0) < 1e-6
