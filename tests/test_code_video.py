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
    build_copy_copilot_system_prompt,
    build_initial_code_prompt,
    build_render_command,
    build_segment_patch_prompt,
    check_code_video_environment,
    ensure_style_head_tags,
    execute_segment_patch_loop,
    export_zero_api_prompt,
    extract_copy_plan_from_reply,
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


def test_enhanced_raw_copy_translator_and_copy_copilot() -> None:
    """验证纯文案增强拆镜（核心事实、画面指令分离、静默定格、多角色分音色）与 AI 导演方案卡解析。"""
    sample_copy = """# 乔丹后仰跳投拆解
## 核心事实
- 后仰倾角约 25 度
- 滞空时间约 0.92 秒
## 一、重心欺骗
解说员：第一步先压低重心做交叉步变向。 ｜ 画面：火柴人低重心运球，洋葱皮残影展示脚步
[静默 1.5s] ｜ 画面：定格标注膝盖与肩部夹角
教练：注意防守人的重心已经被彻底晃开！ ｜ 画面：红色箭头指向防守人失衡方向
"""
    brief, sj = translate_raw_copy_to_code_video(sample_copy, rate="+5%", bgm="none")
    assert "后仰倾角约 25 度" in brief
    assert "出场角色与音色映射" in brief
    assert "洋葱皮残影展示脚步" in brief
    assert sj["rate"] == "+5%"
    assert sj["bgm"] is False
    assert len(sj["lines"]) == 3
    # 画面指令不应污染 TTS 台词
    assert "画面" not in sj["lines"][0]["text"]
    assert "解说员：" in brief and "教练：" in brief
    assert sj["lines"][1]["silence"] == 1.5
    assert sj["lines"][0]["voice"] != sj["lines"][2]["voice"]

    # 单角色或普通解说中的「第一步：」不应误触发多角色
    _, sj_single = translate_raw_copy_to_code_video("# 测试\n第一步：先热身。\n第二步：再起跳。")
    assert "voice" not in sj_single["lines"][0]
    assert sj_single["lines"][0]["text"].startswith("第一步：")

    # 验证 AI 导演系统提示词与结构化方案卡提取
    sys_prompt = build_copy_copilot_system_prompt(current_title="测试标题", current_style_id="pencil")
    assert "`pencil`" in sys_prompt and "`ink`" in sys_prompt and "测试标题" in sys_prompt

    fake_reply = (
        "推荐你使用铅笔手绘动画来拆解乔丹动作，下面给出初版分镜：\n\n"
        "```framemind_copy_plan\n"
        + json.dumps(
            {
                "title": "乔丹后仰跳投火柴人拆解",
                "recommended_style": "pencil",
                "style_reason": "原画线稿与洋葱皮残影最适合表现运动轨迹",
                "alternative_styles": [
                    {"id": "parable", "reason": "3D 火柴人双人对比"},
                    {"id": "unknown_style", "reason": "无效风格应被过滤"},
                ],
                "aspect_ratio": "9:16",
                "voice": "zh-CN-YunjianNeural",
                "rate": "+5%",
                "bgm": "bright",
                "suggested_assets": ["乔丹后仰定格图"],
                "copy_markdown": "# 乔丹后仰跳投\n第一镜 ｜ 画面：起跳",
            },
            ensure_ascii=False,
        )
        + "\n```"
    )
    display_text, plan = extract_copy_plan_from_reply(fake_reply)
    assert "framemind_copy_plan" not in display_text
    assert plan is not None
    assert plan["recommended_style"] == "pencil"
    assert len(plan["alternative_styles"]) == 1 and plan["alternative_styles"][0]["id"] == "parable"
    assert plan["aspect_ratio"] == "9:16"
    assert plan["voice"] == "zh-CN-YunjianNeural"

    # 验证 Three.js 3D 风格（如 parable / qinglu）自动保留与补齐 <script type="importmap">
    synced_html = ensure_style_head_tags(
        "<!doctype html><html><head><title>t</title><script src='lib/core.js'></script></head><body></body></html>",
        "parable",
    )
    assert '<script type="importmap">' in synced_html
    assert '"three"' in synced_html
    assert synced_html.index('type="importmap"') < synced_html.index("lib/parable.js")

    # 验证硬崩溃兜底：当 --check 退出非 0 且 issues 为空时，必须注入显式 error 杜绝假绿灯
    from storyboard_analyzer.code_video.runner import RunnerResult
    from storyboard_analyzer.web.routes.code_video import _normalize_check_issues

    crash_res = RunnerResult(
        ok=False,
        returncode=1,
        command=["node", "render.mjs", "--check"],
        stdout="",
        stderr="TypeError: Failed to resolve module specifier 'three'",
    )
    norm_issues, detail = _normalize_check_issues(crash_res, [])
    assert len(norm_issues) == 1 and norm_issues[0].level == "error"
    assert "three" in norm_issues[0].message and "three" in detail

    # 验证 TTS 与 MP4 渲染进度解析器
    from storyboard_analyzer.code_video import parse_render_progress_line, parse_tts_progress_line

    p1, s1, seen1 = parse_tts_progress_line("synthesizing 5/10 shot_05", total_lines=10, seen_count=0, current_pct=8)
    assert p1 == 50 and "5/10" in s1 and seen1 == 5
    p2, s2 = parse_render_progress_line("rendered 450/900 frames", current_pct=14)
    assert p2 == 50 and "450/900" in s2
    p3, s3 = parse_render_progress_line("ffmpeg encoding video.mp4", current_pct=50)
    assert p3 >= 90 and "FFmpeg" in s3

    # 验证任务 1~4：6 大叙事范式 + 动态 STYLE.md 精华 + 官方范例注入 + 音效同步 + 宣传片模式 + --blur 6
    from storyboard_analyzer.code_video import sync_style_audio_assets

    chat_prompt = build_copy_copilot_system_prompt(current_style_id="chat", workflow_mode="promo")
    assert "六大风格专属文案写作心法" in chat_prompt
    assert "Chat log" in chat_prompt or "PROMO.chat" in chat_prompt
    assert "宣传片模式" in chat_prompt

    sp_promo, up_promo = build_initial_code_prompt(
        style_id="chat",
        brief_md="# 宣传片",
        timeline_data={"duration": 0, "lines": []},
        starter_html="<!doctype html><html><head></head><body></body></html>",
        workflow_mode="promo",
    )
    assert "BPM" in sp_promo and "PROMO.chat" in up_promo

    tmp_audio = Path(tempfile.mkdtemp())
    assert sync_style_audio_assets(tmp_audio, "chat") == 2
    assert (tmp_audio / "score.js").is_file() and (tmp_audio / "sound.js").is_file()

    blur_cmd = build_render_command(tmp_audio, RenderTaskConfig(aspect="16:9", motion_blur=6))
    assert "--blur" in blur_cmd and "6" in blur_cmd

    # 验证全局修复 Prompt 也注入了官方范例与 PROMO.compose 入口铁律
    from storyboard_analyzer.code_video import build_global_fix_prompt

    fix_sp, fix_up = build_global_fix_prompt(
        style_id="chat",
        current_html="<html><script>EV.composition({})</script></html>",
        brief_md="# 测试",
        timeline_data={"lines": []},
        error_message="Cannot read properties of undefined (reading 'fonts')",
    )
    assert "PROMO.compose" in fix_sp and "EV.composition" in fix_sp
    assert "PROMO.chat(F" in fix_up
