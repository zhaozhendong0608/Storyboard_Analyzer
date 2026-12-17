from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from storyboard_analyzer.exporter import (
    export_report,
    extract_json_payload,
    parse_report_from_text,
    render_obsidian_markdown,
)
from storyboard_analyzer.packer import build_system_prompt
from storyboard_analyzer.preprocessor import (
    TILE_H,
    TILE_W,
    _fit_frame_to_tile,
    parse_subtitle_file,
)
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


def test_fit_frame_to_tile_preserves_aspect_ratio() -> None:
    # 9:16 vertical frame should be pillarboxed (dark bars on left/right, content centered)
    vertical = Image.new("RGB", (1080, 1920), (200, 100, 50))
    tile_v = _fit_frame_to_tile(vertical, TILE_W, TILE_H)
    assert tile_v.size == (TILE_W, TILE_H)
    assert tile_v.getpixel((5, TILE_H // 2)) == (18, 18, 18)
    assert tile_v.getpixel((TILE_W - 5, TILE_H // 2)) == (18, 18, 18)
    assert tile_v.getpixel((TILE_W // 2, TILE_H // 2)) == (200, 100, 50)

    # 16:9 landscape frame should fill the tile completely without bars
    landscape = Image.new("RGB", (1920, 1080), (40, 180, 90))
    tile_h = _fit_frame_to_tile(landscape, TILE_W, TILE_H)
    assert tile_h.size == (TILE_W, TILE_H)
    assert tile_h.getpixel((0, 0)) == (40, 180, 90)
    assert tile_h.getpixel((TILE_W - 1, TILE_H - 1)) == (40, 180, 90)


def test_mask_and_resolve_api_key(monkeypatch: object | None = None) -> None:
    import os
    from storyboard_analyzer.web.server import _mask_api_key, _resolve_llm_api_key

    assert _mask_api_key("") == ""
    assert _mask_api_key("short") == "*****"
    assert _mask_api_key("sk-1234567890abcd") == "sk-****abcd"

    # Saved settings take priority over environment variables
    old_val = os.environ.get("FRAMEMIND_LLM_API_KEY")
    try:
        os.environ["FRAMEMIND_LLM_API_KEY"] = "sk-env-secret-9999"
        key, src = _resolve_llm_api_key({"llm_api_key": "sk-saved-1111"})
        assert key == "sk-saved-1111" and src == "settings"

        key_env, src_env = _resolve_llm_api_key({})
        assert key_env == "sk-env-secret-9999" and src_env == "env"
    finally:
        if old_val is None:
            os.environ.pop("FRAMEMIND_LLM_API_KEY", None)
        else:
            os.environ["FRAMEMIND_LLM_API_KEY"] = old_val


def test_resolve_scene_threshold() -> None:
    from storyboard_analyzer.config import resolve_scene_threshold

    assert resolve_scene_threshold("loose") > resolve_scene_threshold("standard")
    assert resolve_scene_threshold("standard") > resolve_scene_threshold("fine")


def test_cache_dir_stats_and_format_bytes(tmp_path: Path) -> None:
    from storyboard_analyzer.web.server import _format_bytes, _get_dir_stats

    assert _format_bytes(0) == "0 B"
    assert _format_bytes(1024) == "1.00 KB"
    assert _format_bytes(1024 * 1024 * 2) == "2.00 MB"

    sub = tmp_path / "nested"
    sub.mkdir()
    (sub / "a.bin").write_bytes(b"12345")
    (tmp_path / "b.bin").write_bytes(b"1234567890")
    total, count = _get_dir_stats(tmp_path)
    assert total == 15
    assert count == 2


def test_repair_truncated_json_mid_shots() -> None:
    full_json = json.dumps(SAMPLE_REPORT, ensure_ascii=False)
    # Cut right in the middle of the second shot object
    cut_idx = full_json.find('"And if it closes tomorrow')
    assert cut_idx > 0
    truncated = full_json[:cut_idx]

    report = parse_report_from_text(truncated)
    assert len(report.shots) == 1
    assert report.shots[0].shot_id == 1
    assert report.reusable_rules == []
    assert 0.0 < report.timeline_coverage() < 1.0


def test_no_audio_fallback(tmp_path: Path) -> None:
    from storyboard_analyzer.cache import TaskCache
    from storyboard_analyzer.preprocessor import extract_transcript

    cache = TaskCache(tmp_path, "no_audio_hash")
    segs = extract_transcript(
        audio_path=None,
        subtitle_path=None,
        cache=cache,
        skip_whisper=False,
    )
    assert segs == []
    assert cache.is_done("transcript")


def test_parse_vtt_subtitle_with_tags(tmp_path: Path) -> None:
    vtt = tmp_path / "sample.vtt"
    vtt.write_text(
        "WEBVTT\n\n"
        "00:01.200 --> 00:03.500\n<c>Hello</c> <i>VTT</i>\n\n",
        encoding="utf-8",
    )
    segs = parse_subtitle_file(vtt)
    assert len(segs) == 1
    assert segs[0].start_ms == 1200
    assert segs[0].end_ms == 3500
    assert segs[0].text == "Hello VTT"


def test_web_api_settings_and_render(tmp_path: Path) -> None:
    from fastapi import HTTPException
    from storyboard_analyzer.web import server

    orig_settings = server.SETTINGS_FILE
    orig_output = server.OUTPUT_ROOT
    orig_temp = server.TEMP_ROOT
    try:
        server.SETTINGS_FILE = (tmp_path / ".framemind_settings.json").resolve()
        server.OUTPUT_ROOT = (tmp_path / "output").resolve()
        server.TEMP_ROOT = (tmp_path / "temp").resolve()

        # Settings mask & preserve existing key when updating model only
        server.update_settings(
            server.SettingsRequest(
                llm_api_key="sk-test-secret-9876",
                llm_model="deepseek-chat",
            )
        )
        s1 = server.get_settings()
        assert s1["llm_api_key"] == ""
        assert s1["llm_api_key_masked"] == "sk-****9876"
        assert s1["llm_api_key_configured"] is True

        server.update_settings(server.SettingsRequest(llm_model="deepseek-reasoner"))
        s2 = server.get_settings()
        assert s2["llm_model"] == "deepseek-reasoner"
        assert s2["llm_api_key_masked"] == "sk-****9876"

        # Render endpoint
        res = server.render_json_report(
            server.RenderRequest(raw_text=json.dumps(SAMPLE_REPORT, ensure_ascii=False))
        )
        assert res["coverage_pct"] == 100.0
        assert res["needs_continuation"] is False
        assert Path(res["md_path"]).exists()
        assert Path(res["json_path"]).exists()

        # Partial render + merge endpoint
        partial = json.loads(json.dumps(SAMPLE_REPORT))
        partial["shots"] = [SAMPLE_REPORT["shots"][0]]
        partial["reusable_rules"] = []
        partial_res = server.render_json_report(
            server.RenderRequest(raw_text=json.dumps(partial, ensure_ascii=False))
        )
        assert partial_res["needs_continuation"] is True
        assert "#2" in partial_res["continuation_prompt"]

        merged_res = server.merge_json_report(
            server.MergeRenderRequest(
                base_report=partial_res["report"],
                continuation_text=json.dumps(
                    {
                        "shots": [SAMPLE_REPORT["shots"][1]],
                        "reusable_rules": SAMPLE_REPORT["reusable_rules"],
                    },
                    ensure_ascii=False,
                ),
            )
        )
        assert merged_res["coverage_pct"] == 100.0
        assert merged_res["needs_continuation"] is False
        assert merged_res["report"]["metadata"]["total_shots"] == 2

        # Unknown task returns 404
        try:
            server.get_task_status("nonexistent_task")
            assert False, "Expected HTTPException 404"
        except HTTPException as exc:
            assert exc.status_code == 404

        # Distill token estimate endpoint
        est = server.estimate_distill_tokens(
            server.DistillRequest(
                report_filenames=[Path(res["json_path"]).name],
                mode="single_review",
            )
        )
        assert est["report_count"] == 1
        assert est["total_chars"] > 0
        assert est["estimated_tokens"] > 0
        assert est["warning"] is False

        # SSE event formatting
        sse = server._sse_event("delta", {"text": "你好"})
        assert sse.startswith("event: delta\ndata: ")
        assert '"你好"' in sse
        assert sse.endswith("\n\n")
    finally:
        server.SETTINGS_FILE = orig_settings
        server.OUTPUT_ROOT = orig_output
        server.TEMP_ROOT = orig_temp


def test_continuation_prompt_and_merge() -> None:
    from storyboard_analyzer.exporter import (
        build_continuation_prompt,
        merge_report_continuation,
    )

    # Start with a truncated report containing only shot #1 (0..6000ms out of 14000ms)
    partial_data = json.loads(json.dumps(SAMPLE_REPORT))
    partial_data["shots"] = [SAMPLE_REPORT["shots"][0]]
    partial_data["reusable_rules"] = []
    partial_report = parse_report_from_text(json.dumps(partial_data, ensure_ascii=False))
    assert partial_report.timeline_coverage() < 0.9

    prompt = build_continuation_prompt(partial_report)
    assert "#1" in prompt
    assert "#2" in prompt

    # Merge continuation chunk containing shot #2 + reusable_rules
    cont_chunk = json.dumps(
        {
            "shots": [SAMPLE_REPORT["shots"][1]],
            "reusable_rules": SAMPLE_REPORT["reusable_rules"],
        },
        ensure_ascii=False,
    )
    merged = merge_report_continuation(partial_report, f"```json\n{cont_chunk}\n```")
    assert len(merged.shots) == 2
    assert [s.shot_id for s in merged.shots] == [1, 2]
    assert merged.metadata.total_shots == 2
    assert merged.metadata.avg_shot_duration_ms == 7000
    assert len(merged.reusable_rules) == 1
    assert merged.timeline_coverage() == 1.0


def test_export_report_with_obsidian_thumbnails(tmp_path: Path) -> None:
    shots_src = tmp_path / "pack_shots"
    shots_src.mkdir()
    Image.new("RGB", (320, 180), (120, 80, 200)).save(shots_src / "shot_001.jpg", format="JPEG")

    report = parse_report_from_text(json.dumps(SAMPLE_REPORT, ensure_ascii=False))
    out_dir = tmp_path / "obsidian_vault"
    md_path, _ = export_report(report, out_dir, shots_source_dir=shots_src)

    md_text = md_path.read_text(encoding="utf-8")
    assert "| 镜头 | 画面与运镜 | 声音与转场 | 剪辑意图 |" in md_text
    assert r"![[assets/Test Geography Video_shots/shot_001.jpg\|200]]" in md_text
    assert (out_dir / "assets" / "Test Geography Video_shots" / "shot_001.jpg").is_file()


def test_merge_short_scenes() -> None:
    from storyboard_analyzer.preprocessor import merge_short_scenes
    from storyboard_analyzer.schemas import SceneSegment

    raw = [
        SceneSegment(shot_id=1, start_ms=0, end_ms=200, transition_hint="Cut"),
        SceneSegment(shot_id=2, start_ms=200, end_ms=1200, transition_hint="Cut"),
        SceneSegment(shot_id=3, start_ms=1200, end_ms=1450, transition_hint="Dip to White"),
        SceneSegment(shot_id=4, start_ms=1450, end_ms=3000, transition_hint="Cut"),
        SceneSegment(shot_id=5, start_ms=3000, end_ms=3200, transition_hint="Cut"),
    ]
    merged = merge_short_scenes(raw, min_duration_ms=400)
    assert len(merged) == 2
    assert [(s.shot_id, s.start_ms, s.end_ms) for s in merged] == [
        (1, 0, 1450),
        (2, 1450, 3200),
    ]

    # Disabled threshold keeps all scenes untouched
    unmerged = merge_short_scenes(raw, min_duration_ms=0)
    assert len(unmerged) == 5

    # All-short scenes collapse into a single scene covering the full span
    all_short = [
        SceneSegment(shot_id=1, start_ms=0, end_ms=150, transition_hint="Cut"),
        SceneSegment(shot_id=2, start_ms=150, end_ms=300, transition_hint="Cut"),
    ]
    collapsed = merge_short_scenes(all_short, min_duration_ms=400)
    assert len(collapsed) == 1
    assert (collapsed[0].shot_id, collapsed[0].start_ms, collapsed[0].end_ms) == (1, 0, 300)


def test_create_prompt_pack_auto_splits_batches(tmp_path: Path) -> None:
    from storyboard_analyzer.ingestor import IngestedMedia
    from storyboard_analyzer.packer import create_prompt_pack
    from storyboard_analyzer.preprocessor import PreprocessedArtifacts, map_grids_to_batches
    from storyboard_analyzer.schemas import SceneSegment, TranscriptSegment

    # 5 scenes with max_shots_per_batch=3 -> 2 parts (3 scenes + 2 scenes)
    scenes = [
        SceneSegment(shot_id=i, start_ms=(i - 1) * 1000, end_ms=i * 1000, transition_hint="Cut")
        for i in range(1, 6)
    ]
    grids_src = tmp_path / "src_grids"
    grids_src.mkdir()
    g1 = grids_src / "grid_001.jpg"
    g2 = grids_src / "grid_002.jpg"
    Image.new("RGB", (64, 36), (10, 20, 30)).save(g1, format="JPEG")
    Image.new("RGB", (64, 36), (40, 50, 60)).save(g2, format="JPEG")

    pairs = map_grids_to_batches(scenes, [g1, g2], max_shots_per_batch=3)
    assert len(pairs) == 2
    assert len(pairs[0][0]) == 3 and pairs[0][1] == [g1]
    assert len(pairs[1][0]) == 2 and pairs[1][1] == [g2]

    media = IngestedMedia(
        title="Long Video",
        source="local.mp4",
        video_path=tmp_path / "local.mp4",
        duration_ms=5000,
        content_hash="abc123",
    )
    transcript = [
        TranscriptSegment(start_ms=500, end_ms=1500, text="第一段台词"),
        TranscriptSegment(start_ms=3500, end_ms=4500, text="第二段台词"),
    ]
    artifacts = PreprocessedArtifacts(
        scenes=scenes,
        grid_paths=[g1, g2],
        transcript=transcript,
        audio_path=None,
        shots_dir=None,
    )

    out_root = tmp_path / "out"
    pack_dir = create_prompt_pack(
        media, artifacts, "explainer_doc", out_root, max_shots_per_batch=3
    )

    manifest = json.loads((pack_dir / "parts_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest) == 2
    assert (pack_dir / "part_01" / "grids" / "grid_001.jpg").is_file()
    assert (pack_dir / "part_02" / "grids" / "grid_002.jpg").is_file()
    p1_prompt = (pack_dir / "part_01" / "02_user_prompt.md").read_text(encoding="utf-8")
    p2_prompt = (pack_dir / "part_02" / "02_user_prompt.md").read_text(encoding="utf-8")
    assert "第 1/2 段" in p1_prompt and "第一段台词" in p1_prompt and "第二段台词" not in p1_prompt
    assert "第 2/2 段" in p2_prompt and "第二段台词" in p2_prompt and "第一段台词" not in p2_prompt

    # Re-packing without splitting cleans up old part_* directories and manifest
    create_prompt_pack(media, artifacts, "explainer_doc", out_root, max_shots_per_batch=10)
    assert not (pack_dir / "parts_manifest.json").exists()
    assert not (pack_dir / "part_01").exists()


def test_build_batch_samples_tri_frame_strategy() -> None:
    from storyboard_analyzer.preprocessor import _build_batch_samples
    from storyboard_analyzer.schemas import SceneSegment

    scenes = [
        SceneSegment(shot_id=1, start_ms=0, end_ms=500, transition_hint="Cut"),
        SceneSegment(shot_id=2, start_ms=500, end_ms=2500, transition_hint="Cut"),
        SceneSegment(shot_id=3, start_ms=2500, end_ms=6500, transition_hint="Cut"),
        SceneSegment(shot_id=4, start_ms=6500, end_ms=14500, transition_hint="Cut"),
    ]
    samples = _build_batch_samples(scenes)
    assert samples == [
        (1, 250, ""),
        (2, 800, ""),
        (3, 2800, ""),
        (3, 6200, "end"),
        (4, 6800, ""),
        (4, 10500, "mid"),
        (4, 14200, "end"),
    ]


def test_plan_b_creator_tags_archive_and_move(tmp_path: Path) -> None:
    from storyboard_analyzer.ingestor import IngestedMedia
    from storyboard_analyzer.packer import create_prompt_pack
    from storyboard_analyzer.preprocessor import PreprocessedArtifacts
    from storyboard_analyzer.schemas import SceneSegment
    from storyboard_analyzer.web import server

    orig_output = server.OUTPUT_ROOT
    try:
        server.OUTPUT_ROOT = (tmp_path / "output").resolve()
        server.OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

        # 1. Create a pack with no creator -> lands in 未分类/<title>/pack
        grids_src = tmp_path / "g"
        grids_src.mkdir()
        g1 = grids_src / "grid_001.jpg"
        Image.new("RGB", (64, 36), (10, 20, 30)).save(g1, format="JPEG")
        shots_src = tmp_path / "s"
        shots_src.mkdir()
        Image.new("RGB", (64, 36), (100, 120, 140)).save(shots_src / "shot_001.jpg", format="JPEG")

        media = IngestedMedia(
            title="Test Geography Video",
            source="local.mp4",
            video_path=tmp_path / "local.mp4",
            duration_ms=14000,
            content_hash="xyz789",
        )
        artifacts = PreprocessedArtifacts(
            scenes=[SceneSegment(shot_id=1, start_ms=0, end_ms=6000, transition_hint="Cut")],
            grid_paths=[g1],
            transcript=[],
            audio_path=None,
            shots_dir=shots_src,
        )
        pack_dir = create_prompt_pack(
            media, artifacts, "explainer_doc", server.OUTPUT_ROOT, creator="", tags=["地理科普"]
        )
        assert pack_dir == server.OUTPUT_ROOT / "未分类" / "Test Geography Video" / "pack"

        packs = server.list_packs()
        assert len(packs) == 1
        assert packs[0]["name"] == "未分类/Test Geography Video/pack"
        assert packs[0]["tags"] == ["地理科普"]

        # 2. Render report -> inherits tags from pack_meta and writes Plan B storyboard.{json,md}
        render_res = server.render_json_report(
            server.RenderRequest(
                raw_text=json.dumps(SAMPLE_REPORT, ensure_ascii=False),
                pack_name=packs[0]["name"],
            )
        )
        assert render_res["filename"] == "未分类/Test Geography Video/storyboard.json"
        assert render_res["report"]["metadata"]["tags"] == ["地理科普"]
        assert (server.OUTPUT_ROOT / "未分类" / "Test Geography Video" / "storyboard.md").is_file()

        # 3. Assign creator via PATCH /api/reports/meta -> automatically moves report + pack!
        moved_res = server.update_report_meta(
            server.UpdateReportMetaRequest(
                filename=render_res["filename"],
                creator="Johnny Harris",
                tags=["地理科普", "地图动效"],
            )
        )
        assert moved_res["moved"] is True
        assert moved_res["filename"] == "Johnny Harris/Test Geography Video/storyboard.json"
        assert (server.OUTPUT_ROOT / "Johnny Harris" / "Test Geography Video" / "pack" / "shots" / "shot_001.jpg").is_file()
        assert not (server.OUTPUT_ROOT / "未分类" / "Test Geography Video").exists()

        md_text = Path(moved_res["md_path"]).read_text(encoding="utf-8")
        assert 'creator: "Johnny Harris"' in md_text
        assert "  - 地图动效" in md_text

        # 4. Export to Obsidian vault -> creator subfolder, clean .md only, vault-root assets/
        vault = (tmp_path / "obsidian_vault").resolve()
        obs_res = server.export_to_obsidian(
            server.ExportObsidianRequest(
                report=moved_res["report"],
                obsidian_dir=str(vault),
            )
        )
        assert Path(obs_res["md_path"]) == vault / "Johnny Harris" / "Test Geography Video.md"
        assert Path(obs_res["md_path"]).is_file()
        assert not (vault / "Johnny Harris" / "Test Geography Video.json").exists()
        assert (vault / "assets" / "Test Geography Video_shots" / "shot_001.jpg").is_file()
    finally:
        server.OUTPUT_ROOT = orig_output


def test_task_persistence_cancel_and_restart_recovery(tmp_path: Path) -> None:
    from storyboard_analyzer.web import server

    orig_temp = server.TEMP_ROOT
    orig_tasks = dict(server._TASKS)
    try:
        server.TEMP_ROOT = (tmp_path / "temp").resolve()
        server.TEMP_ROOT.mkdir(parents=True, exist_ok=True)
        with server._TASKS_LOCK:
            server._TASKS.clear()
            server._TASK_CANCEL_EVENTS.clear()

        # 1. Create a task -> persisted to tasks.json
        server._create_task(
            "t_cancel_1",
            message="任务已创建",
            params={"source": "/tmp/demo.mp4", "style_focus": "explainer_doc"},
        )
        assert (server.TEMP_ROOT / "tasks.json").is_file()

        # 2. Cancel task -> status becomes cancelled and cancel event is set
        cancelled = server.cancel_task("t_cancel_1")
        assert cancelled["status"] == "cancelled"
        assert server._is_task_cancelled("t_cancel_1") is True

        # 3. Simulate server restart with a previously running task -> marked interrupted
        server._create_task(
            "t_running_2",
            message="正在切镜检测...",
            params={"source": "/tmp/demo2.mp4", "style_focus": "travel_vlog"},
        )
        server._update_task("t_running_2", status="running", step=2)

        # Reload from disk as if server restarted
        server._load_persisted_tasks()
        recovered = server.get_task_status("t_running_2")
        assert recovered["status"] == "interrupted"
        assert "重试" in recovered["message"]

        tasks_list = server.list_tasks()
        assert {t["task_id"] for t in tasks_list} == {"t_cancel_1", "t_running_2"}
    finally:
        server.TEMP_ROOT = orig_temp
        with server._TASKS_LOCK:
            server._TASKS.clear()
            server._TASKS.update(orig_tasks)
