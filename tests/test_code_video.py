"""代码视频工坊（Code Video Studio）核心单元测试。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from storyboard_analyzer.code_video import (
    BaseImageAsset,
    CodeVideoStore,
    LintIssue,
    RenderTaskConfig,
    SegmentPatchRequest,
    build_initial_code_prompt,
    build_render_command,
    build_segment_patch_prompt,
    check_code_video_environment,
    execute_segment_patch_loop,
    export_zero_api_prompt,
    extract_html_from_llm_response,
    extract_shot_block,
    list_shot_anchors,
    list_styles,
    parse_lint_output,
    replace_shot_block,
    resolve_segment_preview_window,
    resolve_shot_ids_by_time,
    scan_all_styles,
    translate_drama_episode_to_code_video,
    translate_raw_copy_to_code_video,
    translate_script_plan_to_code_video,
    update_script_line_text,
)


def test_env_check_and_full_styles() -> None:
    """验证环境探测与全量风格动态扫描。"""
    env = check_code_video_environment()
    assert "ready" in env and len(env["checks"]) == 5

    all_styles = scan_all_styles()
    assert len(all_styles) >= 49
    assert any(s["id"] == "whiteboard" for s in all_styles)
    assert any(s["id"] == "ink" for s in list_styles(keyword="水墨"))
    assert len(list_styles(category="3D微缩")) >= 5


def test_store_crud_snapshots_and_assets(tmp_path: Path) -> None:
    """验证项目 CRUD、版本快照回滚、基础图片管理与路径穿越防护。"""
    store = CodeVideoStore(tmp_path)
    p = store.create_project(title="单测视频", style_id="dossier")
    assert store.exists(p.project_id)

    store.write_project_file(p.project_id, "index.html", "<h1>V1</h1>")
    snap = store.create_snapshot(p.project_id, note="初始版本")
    store.write_project_file(p.project_id, "index.html", "<h1>V2</h1>")
    assert store.read_project_file(p.project_id, "index.html") == "<h1>V2</h1>"

    store.restore_snapshot(p.project_id, snap.snapshot_id)
    assert store.read_project_file(p.project_id, "index.html") == "<h1>V1</h1>"

    # 基础图片上传与图-镜绑定
    asset = store.add_asset(p.project_id, filename="demo.png", raw_bytes=b"\x89PNG\r\n\x1a\n", caption="演示图")
    updated = store.update_asset(p.project_id, asset.asset_id, bound_shot_ids=["shot_01"])
    assert updated.bound_shot_ids == ["shot_01"]
    assert store.delete_asset(p.project_id, asset.asset_id) is True

    # 路径穿越防护
    try:
        store.project_dir("../escape")
        raise AssertionError("应当拦截路径穿越")
    except ValueError:
        pass

    assert store.delete_project(p.project_id) is True
    assert not store.exists(p.project_id)


def test_translators() -> None:
    """验证脚本工坊、剧情工坊多角色与独立纯文案三种转译器。"""
    brief1, sj1 = translate_script_plan_to_code_video({
        "title_suggestions": ["测试脚本"],
        "target_duration_sec": 45,
        "hook_plan": {"opening_line": "前3秒钩子"},
        "shots": [
            {"location_id": "LOC_A", "spoken_or_vo": "第一句旁白", "visual_action": "画面A", "estimated_duration_sec": 3.0},
            {"location_id": "LOC_A", "spoken_or_vo": "（无台词/静默）", "visual_action": "纯画面", "estimated_duration_sec": 1.5},
        ],
    })
    assert "测试脚本" in brief1 and len(sj1["lines"]) == 3 and sj1["lines"][2]["silence"] == 1.5

    brief2, sj2 = translate_drama_episode_to_code_video(
        {
            "episode_title": "CC的店",
            "shots": [
                {"scene_block": "交锋", "speaker": "CC", "dialogue": "你好", "estimated_duration_sec": 2.0},
                {"scene_block": "交锋", "speaker": "婆婆", "dialogue": "哼", "estimated_duration_sec": 2.0},
            ],
        },
        characters=[{"name": "CC"}, {"name": "婆婆"}],
    )
    assert "CC" in brief2 and sj2["lines"][0]["voice"] != sj2["lines"][1]["voice"]

    brief3, sj3 = translate_raw_copy_to_code_video("# 标题\n## 章节一\n第一句。\n第二句。")
    assert "# 标题" in brief3 and len(sj3["lines"]) == 2 and sj3["lines"][0]["chapter"] == "章节一"


def test_patcher_and_auto_heal_loop(tmp_path: Path) -> None:
    """验证 @shot 锚点无损替换、括号保护、台词同步与 AI 自愈微循环。"""
    html = (
        "<script>\n"
        "  // @shot:start id=shot_01\n"
        "  b.title('A');\n"
        "  // @shot:end id=shot_01\n"
        "  // @shot:start id=shot_02\n"
        "  b.old();\n"
        "  // @shot:end id=shot_02\n"
        "</script>"
    )
    assert list_shot_anchors(html) == ["shot_01", "shot_02"]
    s1 = extract_shot_block(html, "shot_01")
    patched = replace_shot_block(html, "shot_02", "b.newCard();")
    assert extract_shot_block(patched, "shot_01") == s1
    assert "newCard" in extract_shot_block(patched, "shot_02")

    try:
        replace_shot_block(html, "shot_02", "b.broken(")
        raise AssertionError("应当拦截未闭合括号")
    except ValueError:
        pass

    tl = {"duration": 10.0, "lines": [{"id": "shot_01", "start": 0.0, "end": 4.0}, {"id": "shot_02", "start": 4.0, "end": 9.0}]}
    assert resolve_shot_ids_by_time(tl, 5.0, 6.0) == ["shot_02"]

    store = CodeVideoStore(tmp_path)
    p = store.create_project(title="自愈单测")
    pdir = store.project_dir(p.project_id)
    store.write_project_file(p.project_id, "index.html", html)
    (pdir / "brief.md").write_text("# 测试\n", encoding="utf-8")
    (pdir / "script.json").write_text(json.dumps({"lines": [{"id": "shot_01", "text": "A"}, {"id": "shot_02", "text": "旧B"}]}), encoding="utf-8")
    (pdir / "timeline.json").write_text(json.dumps(tl), encoding="utf-8")

    changed, _ = update_script_line_text(pdir, "shot_02", "新B", rerun_tts=False)
    assert changed is True

    calls = {"n": 0}
    def mock_llm(_sp: str, _up: str) -> str:
        calls["n"] += 1
        return "```js\nb.v1();\n```" if calls["n"] == 1 else "```js\nb.v2Clean();\n```"

    def mock_check(_d: Path):
        if calls["n"] == 1:
            return None, [LintIssue(level="error", time_sec=5.0, time_label="00:05.0", shot_id="shot_02", message="重叠")]
        return None, []

    res = execute_segment_patch_loop(
        store,
        p.project_id,
        SegmentPatchRequest(shot_id="shot_02", instruction="改成对比卡", max_retries=2),
        mock_llm,
        check_fn=mock_check,
        rerun_tts=False,
    )
    assert res["ok"] is True and res["attempts"] == 2
    assert "v2Clean" in store.read_project_file(p.project_id, "index.html")


def test_runner_helpers_and_prompts(tmp_path: Path) -> None:
    """验证 Lint 解析、渲染命令拼装、片段窗口计算与 Prompt 编排。"""
    issues = parse_lint_output("  ✗ 错误  2.50s    文字重叠 (index.html:42)", timeline={"lines": [{"id": "s1", "start": 1.0, "end": 4.0}]})
    assert len(issues) == 1 and issues[0].line_number == 42 and issues[0].shot_id == "s1"

    cmd = build_render_command(tmp_path, RenderTaskConfig(aspect="9:16", draft=True, from_sec=1.0, to_sec=5.0))
    assert "--aspect" in cmd and "9:16" in cmd and "--draft" in cmd

    (tmp_path / "timeline.json").write_text(json.dumps({"duration": 10.0, "lines": [{"id": "s1", "start": 2.0, "end": 5.0}]}), encoding="utf-8")
    st, ed = resolve_segment_preview_window(tmp_path, shot_id="s1")
    assert st == 1.8 and ed == 5.2

    sp, up = build_initial_code_prompt(
        style_id="whiteboard",
        brief_md="# 事实",
        timeline_data={"duration": 5.0, "lines": [{"id": "s1", "start": 0.5, "end": 4.0, "text": "你好"}]},
        starter_html="<!DOCTYPE html><html></html>",
        assets=[BaseImageAsset(asset_id="a1", filename="ui.png", rel_path="assets/src/ui.png")],
    )
    assert "ui.png" in export_zero_api_prompt(sp, up)
    assert extract_html_from_llm_response("```html\n<!DOCTYPE html><html></html>\n```").startswith("<!DOCTYPE html>")

    _, patch_up = build_segment_patch_prompt(
        style_id="whiteboard",
        shot_id="s1",
        current_shot_code="// @shot:start id=s1\n// @shot:end id=s1",
        timeline_data={"lines": [{"id": "s1", "start": 0.5, "end": 4.0, "text": "你好"}]},
        instruction="改折线图",
    )
    assert "改折线图" in patch_up
