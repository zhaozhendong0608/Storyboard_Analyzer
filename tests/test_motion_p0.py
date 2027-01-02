"""P0-01 至 P0-04 运动物理与视觉风格融合自动化验收测试。"""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

from storyboard_analyzer.code_video.ai_coder import build_initial_code_prompt
from storyboard_analyzer.code_video.candidate_guard import (
    RevisionConflictError,
    ScopeViolationError,
    assert_revision_match,
    cleanup_motion_plan_on_legacy_rollback,
    compute_project_revision,
    merge_scoped_candidate_html,
    validate_edit_scope,
)
from storyboard_analyzer.code_video.motion_plan import (
    MotionEvent,
    MotionPlan,
    MotionShotPlan,
    MotionTarget,
    resolve_motion_plan,
    save_motion_plan,
)
from storyboard_analyzer.code_video.motion_profiles import (
    load_motion_profiles_bundle,
    probe_style_runtime,
    resolve_motion_capability,
)
from storyboard_analyzer.code_video.motion_timing import (
    compute_phase_intervals,
    resolve_explainer_trigger,
    resolve_promo_trigger,
)
from storyboard_analyzer.code_video.runner import build_render_command
from storyboard_analyzer.code_video.schemas import RenderTaskConfig
from storyboard_analyzer.code_video.translator import translate_raw_copy_with_source_plan


class TestMotionP0Suite(unittest.TestCase):
    """覆盖 P0-01 ~ P0-04 核心行为与边界条件。"""

    def test_p0_01_isolated_visual_cue_and_supercut_guard(self) -> None:
        # 独立画面行附着到上一镜，不静默吞掉
        copy = "# 闹钟\n再睡五分钟。\n｜画面：闹钟伸手按键\n"
        brief, script, plan = translate_raw_copy_with_source_plan(copy)
        self.assertEqual(script["lines"][0]["text"], "再睡五分钟。")
        self.assertEqual(plan.shots[0].visual_action, "闹钟伸手按键")
        self.assertIn("闹钟伸手按键", brief)

        # 开头孤立画面行明确报错并带行号
        with self.assertRaises(ValueError) as ctx:
            translate_raw_copy_with_source_plan("｜画面：无前置镜头\n再睡五分钟。")
        self.assertIn("第 1 行", str(ctx.exception))

        # supercut 仅允许 promo 模式
        with self.assertRaises(ValueError):
            translate_raw_copy_with_source_plan(copy, style_id="supercut", workflow_mode="explainer")

    def test_p0_01_prompt_mode_clock_and_blur_command(self) -> None:
        # 宣传片模式 Prompt 不得强制 T.start()
        sys_p, _ = build_initial_code_prompt(
            style_id="rubberhose",
            brief_md="# 测试",
            timeline_data={"duration": 5.0, "lines": []},
            starter_html="<html></html>",
            workflow_mode="promo",
        )
        self.assertIn("F.beat(n)", sys_p)
        self.assertNotIn('必须锚定 `T.start("<id>")`', sys_p)

        # T26：模糊采样传参（default 省略 / off 传 --blur 1 / manual 传 --blur 6）
        pdir = Path(".")
        cmd_def = build_render_command(pdir, RenderTaskConfig(motion_blur_mode="default", motion_blur=1))
        cmd_off = build_render_command(pdir, RenderTaskConfig(motion_blur_mode="off", motion_blur=1))
        cmd_6 = build_render_command(pdir, RenderTaskConfig(motion_blur_mode="manual", motion_blur=6))
        self.assertNotIn("--blur", cmd_def)
        self.assertEqual(cmd_off[-2:], ["--blur", "1"])
        self.assertEqual(cmd_6[-2:], ["--blur", "6"])

    def test_p0_02_profiles_and_capability_audit(self) -> None:
        bundle = load_motion_profiles_bundle()
        self.assertEqual(len(bundle["profiles"]), 49)

        # A 批三风格为 adapted
        for sid in ("rubberhose", "whiteboard", "swiss"):
            cap = probe_style_runtime(sid, "explainer")
            self.assertEqual(cap["status"], "adapted")

        # 强度超限时记录 requested 与 effective；强度 0 为旁路
        res_hi = resolve_motion_capability("rubberhose", requested_intensity=100)
        self.assertEqual(res_hi["requested_intensity"], 100)
        self.assertEqual(res_hi["effective_intensity"], 92)
        self.assertTrue(res_hi["intensity_clamped"])

        res_zero = resolve_motion_capability("rubberhose", requested_intensity=0)
        self.assertTrue(res_zero["bypass"])
        self.assertEqual(res_zero["effective_intensity"], 0)

        # 缺失可绑定角色时 hose 降级；锁定时报冲突
        res_fb = resolve_motion_capability("rubberhose", requested_verbs=["hose"], has_bindable_target=False)
        self.assertEqual(res_fb["status"], "fallback")
        self.assertTrue(len(res_fb["fallbacks"]) >= 1)

        res_lock = resolve_motion_capability(
            "rubberhose", requested_verbs=["hose"], has_bindable_target=False, locked_fields=["verbs"]
        )
        self.assertTrue(len(res_lock["conflicts"]) >= 1)

    def test_p0_02_timing_repeat_word_short_shot_and_promo(self) -> None:
        # T07：重复词 nth=1 精确命中第二个“按”
        line = {
            "id": "shot_02",
            "start": 1.0,
            "end": 4.0,
            "text": "按一下再按一下",
            "words": [
                {"text": "按", "start": 1.1, "end": 1.3},
                {"text": "一下", "start": 1.3, "end": 1.7},
                {"text": "再", "start": 1.7, "end": 1.9},
                {"text": "按", "start": 2.1, "end": 2.3},
                {"text": "一下", "start": 2.3, "end": 2.7},
            ],
        }
        trig = resolve_explainer_trigger(line, keyword="按", nth=1)
        self.assertEqual(trig["source"], "exact_word")
        self.assertAlmostEqual(trig["at"], 2.1, places=3)

        # T08：0.25s 极短镜降级为单动作且绝不越界
        iv = compute_phase_intervals(shot_start=2.0, shot_end=2.25, trigger_at=2.1)
        self.assertEqual(iv["mode"], "single_action")
        self.assertTrue(iv["degraded"])
        self.assertGreaterEqual(iv["phases"]["action"][0], 2.0)
        self.assertLessEqual(iv["phases"]["action"][1], 2.25)

        # T22：宣传片拍位 offset=0.25, bpm=120, beat=4 -> 2.25s
        pt = resolve_promo_trigger(bpm=120, offset=0.25, beat=4, shot_start=0.0, shot_end=5.0)
        self.assertEqual(pt["source"], "exact_beat")
        self.assertAlmostEqual(pt["at"], 2.25, places=3)

    def test_p0_02_motion_plan_validation(self) -> None:
        # T09：相位和不为 1 或缺失目标应拒绝
        with self.assertRaises(Exception):
            MotionEvent(event_id="e1", target_id="t1", verb="hose", phase_ratios={"a": 0.4, "b": 0.4})
        with self.assertRaises(Exception):
            MotionEvent(event_id="e1", target_id="t1", verb="hose", fallback_ratio=math.nan)
        with self.assertRaises(Exception):
            MotionShotPlan(
                shot_id="shot_01",
                targets=[MotionTarget(target_id="actor_1", kind="actor")],
                events=[MotionEvent(event_id="e1", target_id="missing_target", verb="hose")],
            )

    def test_p0_03_scope_isolation_revision_and_rollback(self) -> None:
        # 空 selected 禁止扩大到全片
        with self.assertRaises(ScopeViolationError):
            validate_edit_scope("selected", selected_shot_ids=[])

        base_html = (
            "<script>\n"
            "// @shot:start id=shot_01\nconst a = 1;\n// @shot:end id=shot_01\n"
            "// @shot:start id=shot_02\nconst b = 2;\n// @shot:end id=shot_02\n"
            "</script>"
        )
        # 仅改 shot_02 -> 允许且 shot_01 逐字节一致
        good_cand = base_html.replace("const b = 2;", "const b = 99;")
        merged = merge_scoped_candidate_html(base_html, good_cand, ["shot_02"])
        self.assertEqual(merged["changed_shots"], ["shot_02"])
        self.assertIn("const a = 1;", merged["merged_html"])
        self.assertIn("const b = 99;", merged["merged_html"])

        # T13：试图越权修改 shot_01 -> 服务端阻断
        bad_cand = base_html.replace("const a = 1;", "const a = 888;").replace("const b = 2;", "const b = 99;")
        with self.assertRaises(ScopeViolationError):
            merge_scoped_candidate_html(base_html, bad_cand, ["shot_02"])

        # T14 & T15：并发 revision 冲突 + 旧快照回滚清理 motion_plan.json
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            (pdir / "index.html").write_text(base_html, encoding="utf-8")
            rev1 = compute_project_revision(pdir)
            plan = MotionPlan(style_id="rubberhose", enabled=True)
            save_motion_plan(pdir, plan)
            with self.assertRaises(RevisionConflictError):
                assert_revision_match(pdir, rev1)

            snap_dir = pdir / "snap_legacy"
            snap_dir.mkdir()
            cleaned = cleanup_motion_plan_on_legacy_rollback(pdir, snap_dir)
            self.assertTrue(cleaned)
            self.assertFalse((pdir / "motion_plan.json").exists())


if __name__ == "__main__":
    unittest.main()
