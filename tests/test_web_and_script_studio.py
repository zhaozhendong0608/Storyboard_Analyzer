from __future__ import annotations

import io
import json
import re
import subprocess
import unittest
import zipfile
from pathlib import Path

from storyboard_analyzer.schemas import (
    GeneratedScriptPlan,
    LocationConstraint,
    ScriptGenerationRequest,
    StyleFingerprint,
)
from storyboard_analyzer.script_studio import (
    _repair_truncated_script_json,
    build_script_continuation_prompt,
    merge_script_continuation,
    render_script_plan_xlsx,
)
from storyboard_analyzer.web.server import (
    _parse_frontmatter,
    app,
    list_distill_history,
    list_script_creators,
    list_script_history,
    script_studio_router,
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "src" / "storyboard_analyzer" / "web" / "static"


class TestFrontendJsIntegrity(unittest.TestCase):
    """Catch missing JS files, syntax errors, and undefined helper names early."""

    def test_static_js_files_exist_and_valid_syntax(self) -> None:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        srcs = re.findall(r'<script\s+src="/static/([^"]+)"', html)
        self.assertGreaterEqual(len(srcs), 3, "index.html should load modular static JS files")

        combined_js = ""
        for rel in srcs:
            js_path = STATIC_DIR / rel
            self.assertTrue(js_path.is_file(), f"Missing static JS file: {js_path}")
            combined_js += "\n" + js_path.read_text(encoding="utf-8")
            # Validate JS syntax via node --check when available
            res = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"JS syntax error in {rel}:\n{res.stderr}")

        # Guard against previously encountered undefined helper typos
        self.assertNotIn("escapeHtml(", combined_js)
        self.assertNotIn("renderMarkdown(", combined_js)
        self.assertIn("function escHtml(", combined_js)
        self.assertIn("function renderMarkdownToHtml(", combined_js)


class TestScriptStudioCore(unittest.TestCase):
    """Regression tests for truncated JSON recovery, continuation merge, and XLSX export."""

    def _sample_request(self) -> ScriptGenerationRequest:
        return ScriptGenerationRequest(
            topic="首尔暴走",
            target_duration_sec=180,
            style=StyleFingerprint(
                creator_name="赵振东",
                style_bible_markdown="快节奏剪辑",
                avg_shot_duration_ms=3000,
                hook_avg_shot_ms=1800,
            ),
            locations=[LocationConstraint(location_id="LOC_A", name="明洞夜市")],
        )

    def _sample_truncated_json(self) -> str:
        return """{
  "title_suggestions": ["周末 48 小时首尔暴走"],
  "target_duration_sec": 180,
  "total_estimated_sec": 3.0,
  "hook_plan": {"opening_line": "48小时暴走首尔", "highlight_shot_ids": [1], "hook_editing_note": "3镜快切"},
  "location_guides": [{
    "location_id": "LOC_A",
    "best_time_window": "19:30-21:00",
    "recommended_weather": "晴",
    "lighting_strategy": "霓虹侧光",
    "color_and_exposure_lock": "4000K",
    "bad_weather_plan_b": "室内大排档",
    "gear_setup_tips": "手持 Pocket 3",
    "sound_checklist": ["铁板滋滋声"]
  }],
  "shots": [
    {
      "shot_id": 1, "location_id": "LOC_A", "priority": "must_have", "estimated_duration_sec": 3.0,
      "shot_size": "MCU", "frame_rate_hint": "30fps", "focal_length_hint": "2x", "camera_angle": "平拍",
      "camera_movement": "手持", "time_and_weather_note": "傍晚", "lighting_and_exposure": "自然光",
      "composition_guide": "三分线", "visual_action": "开场", "human_reaction_or_interaction": "微笑",
      "spoken_or_vo": "大家好", "audio_and_sfx": "环境音", "transition_out": "硬切",
      "handle_seconds_hint": 2.0, "style_reference_note": "开篇"
    },
    {
      "shot_id": 2, "location_id": "LOC_A", "spoken_or_vo": "截断在这里"""

    def test_truncated_json_repair_and_continuation_and_xlsx(self) -> None:
        req = self._sample_request()
        data, repaired = _repair_truncated_script_json(self._sample_truncated_json())
        self.assertTrue(repaired)
        self.assertEqual(len(data["shots"]), 1)

        plan = GeneratedScriptPlan.model_validate(data)
        sys_p, usr_p = build_script_continuation_prompt(req, plan)
        self.assertIn("shot_id = 2", usr_p)
        self.assertIn("JSON", sys_p)

        cont_raw = json.dumps(
            {
                "shots": [
                    {
                        "shot_id": 2,
                        "location_id": "LOC_A",
                        "priority": "must_have",
                        "estimated_duration_sec": 4.5,
                        "shot_size": "CU",
                        "frame_rate_hint": "60fps",
                        "focal_length_hint": "1x",
                        "camera_angle": "俯拍",
                        "camera_movement": "推镜",
                        "time_and_weather_note": "夜晚",
                        "lighting_and_exposure": "霓虹",
                        "composition_guide": "居中",
                        "visual_action": "年糕特写",
                        "human_reaction_or_interaction": "竖大拇指",
                        "spoken_or_vo": "太香了",
                        "audio_and_sfx": "滋滋声",
                        "transition_out": "硬切",
                        "handle_seconds_hint": 2.0,
                        "style_reference_note": "美食特写",
                    }
                ]
            },
            ensure_ascii=False,
        )
        plan, added = merge_script_continuation(plan, cont_raw)
        self.assertEqual(added, 1)
        self.assertEqual(len(plan.shots), 2)
        self.assertEqual(plan.total_estimated_sec, 7.5)

        xlsx_bytes = render_script_plan_xlsx(plan, req)
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
            names = set(zf.namelist())
            self.assertIn("xl/worksheets/sheet1.xml", names)
            self.assertIn("xl/worksheets/sheet2.xml", names)

    def test_frontmatter_parser(self) -> None:
        meta, body = _parse_frontmatter('---\ntitle: "测试"\ncreator: "赵振东"\n---\n\n# 标题\n正文')
        self.assertEqual(meta["title"], "测试")
        self.assertEqual(meta["creator"], "赵振东")
        self.assertTrue(body.startswith("# 标题"))


class TestWebApiRoutes(unittest.TestCase):
    """Regression checks for modular APIRouter registration and endpoint handlers."""

    def test_router_paths_and_handlers(self) -> None:
        router_paths = {r.path for r in script_studio_router.routes if hasattr(r, "path")}
        for expected in (
            "/api/script/creators",
            "/api/script/prompt",
            "/api/script/history",
            "/api/script/history/content",
            "/api/script/render",
            "/api/script/export/xlsx",
            "/api/script/fetch-refs",
            "/api/script/generate/stream",
        ):
            self.assertIn(expected, router_paths)

        self.assertIsInstance(list_script_creators(), list)
        self.assertIsInstance(list_script_history(), list)
        self.assertIsInstance(list_distill_history(), list)
        self.assertIsNotNone(app)


if __name__ == "__main__":
    unittest.main()
