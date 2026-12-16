from __future__ import annotations

import json
from pathlib import Path

from storyboard_analyzer.exporter import (
    export_report,
    extract_json_payload,
    parse_report_from_text,
    render_obsidian_markdown,
)
from storyboard_analyzer.packer import build_system_prompt
from storyboard_analyzer.preprocessor import parse_subtitle_file
from storyboard_analyzer.schemas import format_ms


SAMPLE_REPORT = {
    "schema_version": "1.0.0",
    "style_focus": "explainer_doc",
    "metadata": {
        "title": "Test Geography Video",
        "source": "./demo.mp4",
        "duration_ms": 14000,
        "total_shots": 2,
        "avg_shot_duration_ms": 7000,
        "audiovisual_tone": "紧凑悬念，配合重音下潜",
    },
    "narrative_structure": [
        {
            "act_name": "开篇钩子",
            "start_ms": 0,
            "end_ms": 14000,
            "summary": "用地图特写提出反常识问题",
        }
    ],
    "pacing_metrics": {
        "hook_avg_shot_ms": 7000,
        "body_avg_shot_ms": 7000,
        "pacing_notes": "开篇节奏紧凑",
    },
    "shots": [
        {
            "shot_id": 1,
            "start_ms": 0,
            "end_ms": 6000,
            "shot_size": "CU",
            "camera_movement": "Static",
            "visual_description": "打印地图上的铅笔急速画线",
            "on_screen_text": "Strait of Hormuz",
            "dialogue_and_audio": "This choke point controls 20% of oil + 划纸声",
            "transition_in": "Cut",
            "editing_intent": "第一时间抓住视觉注意力",
        },
        {
            "shot_id": 2,
            "start_ms": 6000,
            "end_ms": 14000,
            "shot_size": "MS",
            "camera_movement": "Dolly In",
            "visual_description": "主播侧身面对镜头",
            "on_screen_text": None,
            "dialogue_and_audio": "And if it closes tomorrow... + 音乐骤停",
            "transition_in": "Dip to White",
            "editing_intent": "情绪陡转制造悬念",
        },
    ],
    "reusable_rules": [
        {
            "rule_name": "钩子黄金法则",
            "trigger_condition": "开篇前 5 秒",
            "action_description": "切镜不得低于 2 次并配合音效",
            "preset_params": {"action": "insert_sfx", "type": "bass_drop", "offset_ms": -80},
        }
    ],
}


def test_format_ms() -> None:
    assert format_ms(0) == "00:00.0"
    assert format_ms(84120) == "01:24.1"


def test_extract_and_parse_report_with_fences() -> None:
    fenced = f"这是生成的结果：\n```json\n{json.dumps(SAMPLE_REPORT, ensure_ascii=False)}\n```\n希望有帮助！"
    cleaned = extract_json_payload(fenced)
    assert cleaned.startswith("{") and cleaned.endswith("}")

    report = parse_report_from_text(fenced)
    assert report.schema_version == "1.0.0"
    assert report.timeline_coverage() == 1.0
    assert len(report.shots) == 2


def test_render_and_export(tmp_path: Path) -> None:
    report = parse_report_from_text(json.dumps(SAMPLE_REPORT, ensure_ascii=False))
    md = render_obsidian_markdown(report)
    assert "Test Geography Video" in md
    assert "Strait of Hormuz" in md
    assert "Dip to White" in md

    md_path, json_path = export_report(report, tmp_path)
    assert md_path.exists()
    assert json_path.exists()


def test_build_system_prompt() -> None:
    prompt = build_system_prompt("explainer_doc")
    assert "StoryboardReport" in prompt
    assert "Explainer Doc" in prompt


def test_parse_subtitle_file(tmp_path: Path) -> None:
    srt = tmp_path / "sample.srt"
    srt.write_text(
        "1\n00:00:01,500 --> 00:00:04,000\nHello <b>World</b>\n\n"
        "2\n00:00:04,500 --> 00:00:06,250\nSecond line\n",
        encoding="utf-8",
    )
    segs = parse_subtitle_file(srt)
    assert len(segs) == 2
    assert segs[0].start_ms == 1500
    assert segs[0].end_ms == 4000
    assert segs[0].text == "Hello World"
