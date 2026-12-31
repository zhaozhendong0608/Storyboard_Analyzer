"""任务 01 回归测试：统一导入标准化、8秒静默保护、临时目录原子初始化、修订号与完整快照回滚。"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException

from storyboard_analyzer.code_video import (
    CodeVideoStore,
    translate_drama_episode_to_code_video,
    translate_raw_copy_to_code_video,
    translate_script_plan_to_code_video,
)
from storyboard_analyzer.code_video.runner import RunnerResult
from storyboard_analyzer.web.routes import code_video as cv_routes


FIXTURES_DIR = Path(__file__).resolve().parents[1] / "FrameMind_88cdbec" / "fixtures"


def _load_hold8() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "hold8_requests.json").read_text(encoding="utf-8"))


def test_hold8_silence_preserved_across_three_translators() -> None:
    """三条入口（脚本/剧情/文案）对 8 秒静默请求均保留 8.0s，且 brief 与 script 一致。"""
    hold8 = _load_hold8()

    brief_s, sj_s = translate_script_plan_to_code_video(hold8["script"]["plan"])
    brief_d, sj_d = translate_drama_episode_to_code_video(
        hold8["drama"]["episode"],
        characters=hold8["drama"].get("characters"),
    )
    brief_r, sj_r = translate_raw_copy_to_code_video(
        hold8["copy"]["raw_text"],
        title=hold8["copy"].get("title", ""),
    )

    assert sj_s["lines"][0]["silence"] == 8.0
    assert sj_d["lines"][0]["silence"] == 8.0
    assert sj_r["lines"][0]["silence"] == 8.0
    assert "text" not in sj_s["lines"][0]
    assert "text" not in sj_d["lines"][0]
    assert "text" not in sj_r["lines"][0]
    assert "8.0s" in brief_s
    assert "8.0s" in brief_d
    assert "8.0s" in brief_r


def test_source_plan_normalization_and_validation() -> None:
    """标准化 source_plan 保留源镜号 10、剧情三字段，校验非法静默时长，以及 opening_line 去重。"""
    from storyboard_analyzer.code_video.translator import (
        normalize_drama_episode_to_source_plan,
        normalize_script_plan_to_source_plan,
    )

    hold8 = _load_hold8()
    sp_script = normalize_script_plan_to_source_plan(hold8["script"]["plan"])
    assert sp_script.schema_version
    assert sp_script.shots[0].source_shot_id == 10
    assert sp_script.shots[0].line_id == "shot_01"
    assert sp_script.shots[0].silence_sec == 8.0

    drama_ep = {
        "episode_title": "三字段保留测试",
        "shots": [
            {
                "shot_id": 10,
                "dialogue": "（无台词/静默）",
                "estimated_duration_sec": 8,
                "camera_angle_and_movement": "中景缓推",
                "visual_and_acting": "静止展示面板",
                "acting_cue": "停顿凝视",
            }
        ],
    }
    sp_drama = normalize_drama_episode_to_source_plan(
        drama_ep,
        characters=hold8["drama"].get("characters"),
    )
    assert sp_drama.shots[0].source_shot_id == 10
    assert sp_drama.shots[0].camera_angle_and_movement
    assert sp_drama.shots[0].visual_and_acting
    assert sp_drama.shots[0].acting_cue

    # 非法静默时长（0 / 负数 / NaN / 超限）必须拒绝
    for bad_dur in (0, -2.0, float("nan"), float("inf"), 999.0):
        bad_plan = {
            "title_suggestions": ["非法时长"],
            "shots": [{"shot_id": 1, "spoken_or_vo": "（无台词/静默）", "estimated_duration_sec": bad_dur}],
        }
        with pytest.raises(ValueError):
            translate_script_plan_to_code_video(bad_plan)

    # opening_line 与首句重复时自动去重，不重复配音
    dup_plan = {
        "title_suggestions": ["去重测试"],
        "hook_plan": {"opening_line": "第一句旁白"},
        "shots": [{"shot_id": 10, "spoken_or_vo": "第一句旁白", "estimated_duration_sec": 3.0}],
    }
    _, sj_dup = translate_script_plan_to_code_video(dup_plan)
    spoken_texts = [l.get("text") for l in sj_dup["lines"] if l.get("text")]
    assert spoken_texts.count("第一句旁白") == 1


def test_atomic_init_failure_leaves_no_partial_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """初始化返回非零、返回成功但缺少 index.html、以及 TTS 中断均不得留下残缺工程。"""
    store = CodeVideoStore(tmp_path)
    monkeypatch.setattr(cv_routes, "get_code_video_store", lambda: store)

    # 1. 初始化返回非零
    monkeypatch.setattr(
        cv_routes,
        "init_bb_project",
        lambda *a, **kw: RunnerResult(ok=False, returncode=1, command=[], stdout="", stderr="init boom"),
    )
    with pytest.raises(HTTPException) as exc1:
        cv_routes.import_from_script_studio(cv_routes.ImportScriptRequest(plan=_load_hold8()["script"]["plan"]))
    assert exc1.value.status_code >= 400
    assert store.list_projects() == []

    # 2. 初始化返回 ok=True 但缺少 index.html
    monkeypatch.setattr(
        cv_routes,
        "init_bb_project",
        lambda *a, **kw: RunnerResult(ok=True, returncode=0, command=[], stdout="ok", stderr=""),
    )
    with pytest.raises(HTTPException) as exc2:
        cv_routes.import_from_drama_studio(
            cv_routes.ImportDramaRequest(
                episode=_load_hold8()["drama"]["episode"],
                characters=_load_hold8()["drama"].get("characters"),
            )
        )
    assert exc2.value.status_code >= 400
    assert store.list_projects() == []

    # 3. auto_tts=True 时 TTS 中断，不留下残缺工程
    def _fake_init_ok(pdir: Path, *a: Any, **kw: Any) -> RunnerResult:
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "index.html").write_text("<!doctype html><html><body>ok</body></html>", encoding="utf-8")
        return RunnerResult(ok=True, returncode=0, command=[], stdout="ok", stderr="")

    monkeypatch.setattr(cv_routes, "init_bb_project", _fake_init_ok)
    monkeypatch.setattr(
        cv_routes,
        "run_tts",
        lambda *a, **kw: (RunnerResult(ok=False, returncode=1, command=[], stdout="", stderr="tts failed"), {}),
    )
    with pytest.raises(HTTPException) as exc3:
        cv_routes.import_raw_copy(
            cv_routes.ImportCopyRequest(
                raw_text=_load_hold8()["copy"]["raw_text"],
                title="TTS失败测试",
                auto_tts=True,
            )
        )
    assert exc3.value.status_code >= 400
    assert store.list_projects() == []

    # 4. promo 模式无 TTS 文件也能正常创建
    res_promo = cv_routes.create_project(
        cv_routes.CreateProjectRequest(title="宣传片测试", style_id="supercut", workflow_mode="promo")
    )
    assert res_promo["ok"] is True
    assert len(store.list_projects()) == 1


def test_revision_conflict_and_full_snapshot_restore(tmp_path: Path) -> None:
    """并发 expected_revision 冲突拦截；快照回滚还原风格、音频、时间轴、图镜绑定并清理过期派生文件。"""
    store = CodeVideoStore(tmp_path)
    p = store.create_project(title="版本测试", style_id="whiteboard")
    pdir = store.project_dir(p.project_id)

    # 写入 V1 状态：index.html, script.json, timeline.json/js, audio, lib, asset
    store.write_project_file(p.project_id, "index.html", "<h1>V1</h1>")
    store.write_project_file(p.project_id, "script.json", json.dumps({"lines": [{"id": "shot_01", "text": "V1"}]}))
    (pdir / "timeline.json").write_text(json.dumps({"duration": 5.0, "lines": [{"id": "shot_01", "start": 0, "end": 5}]}), encoding="utf-8")
    (pdir / "timeline.js").write_text("window.TIMELINE = {duration: 5.0};", encoding="utf-8")
    (pdir / "audio").mkdir(exist_ok=True)
    (pdir / "audio" / "shot_01.mp3").write_bytes(b"AUDIO_V1")
    asset1 = store.add_asset(p.project_id, filename="a.png", raw_bytes=b"\x89PNG\r\n\x1a\nV1", caption="图1", bound_shot_ids=["shot_01"])

    p_v1 = store.get_project(p.project_id)
    assert p_v1.revision >= 1
    snap_v1 = store.create_snapshot(p.project_id, note="V1基线")

    # 模拟并发修改冲突：用旧 revision 更新必须抛出 ValueError
    store.update_project(p.project_id, style_id="manga", expected_revision=p_v1.revision)
    with pytest.raises(ValueError):
        store.update_project(p.project_id, style_id="ink", expected_revision=p_v1.revision)

    # 修改 V2 状态：改脚本、换音频、改时间轴、替换素材、产生旧渲染产物
    store.write_project_file(p.project_id, "index.html", "<h1>V2</h1>")
    store.write_project_file(p.project_id, "script.json", json.dumps({"lines": [{"id": "shot_01", "text": "V2"}]}))
    (pdir / "timeline.json").write_text(json.dumps({"duration": 9.0, "lines": [{"id": "shot_01", "start": 0, "end": 9}]}), encoding="utf-8")
    (pdir / "timeline.js").write_text("window.TIMELINE = {duration: 9.0};", encoding="utf-8")
    (pdir / "audio" / "shot_01.mp3").write_bytes(b"AUDIO_V2")
    (pdir / "out").mkdir(exist_ok=True)
    (pdir / "out" / "final.mp4").write_bytes(b"STALE_MP4")
    store.delete_asset(p.project_id, asset1.asset_id)
    store.add_asset(p.project_id, filename="b.png", raw_bytes=b"\x89PNG\r\n\x1a\nV2", caption="图2", bound_shot_ids=["shot_02"])

    # 回滚到 V1 快照
    snaps_before = len(store.list_snapshots(p.project_id))
    store.restore_snapshot(p.project_id, snap_v1.snapshot_id)

    # 回滚前自动打了保护快照
    assert len(store.list_snapshots(p.project_id)) == snaps_before + 1

    # 校验全部状态回到 V1
    p_restored = store.get_project(p.project_id)
    assert p_restored.style_id == "whiteboard"
    assert store.read_project_file(p.project_id, "index.html") == "<h1>V1</h1>"
    assert json.loads(store.read_project_file(p.project_id, "script.json"))["lines"][0]["text"] == "V1"
    assert json.loads((pdir / "timeline.json").read_text(encoding="utf-8"))["duration"] == 5.0
    assert "5.0" in (pdir / "timeline.js").read_text(encoding="utf-8")
    assert (pdir / "audio" / "shot_01.mp3").read_bytes() == b"AUDIO_V1"
    restored_assets = store.list_assets(p.project_id)
    assert len(restored_assets) == 1 and restored_assets[0].asset_id == asset1.asset_id
    assert (pdir / restored_assets[0].rel_path).read_bytes() == b"\x89PNG\r\n\x1a\nV1"
    # 过期派生输出已被清理
    assert not (pdir / "out" / "final.mp4").exists()


def test_legacy_project_compatibility_and_needs_repair_flag(tmp_path: Path) -> None:
    """旧工程缺 revision 字段可只读打开；缺失核心文件的项目在列表中标为 needs_repair，不自动删除。"""
    legacy_dir = tmp_path / "legacy_proj"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "project.json").write_text(
        json.dumps({"project_id": "legacy_proj", "title": "旧项目", "style_id": "whiteboard"}),
        encoding="utf-8",
    )
    store = CodeVideoStore(tmp_path)
    items = store.list_projects()
    assert len(items) == 1
    assert items[0].project_id == "legacy_proj"
    assert items[0].needs_repair is True
    assert legacy_dir.exists()
