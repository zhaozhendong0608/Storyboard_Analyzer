"""任务 12 回归测试：半开区间定位（1.0s 归后镜、[0.5,3.1) 命中三镜）、多镜不静默截断、字段锁与单镜换图不影响音频。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from storyboard_analyzer.code_video import (
    CodeVideoStore,
    SegmentPatchRequest,
    execute_segment_patch_loop,
    resolve_shot_ids_by_time,
)
from storyboard_analyzer.code_video.pace_planner import plan_pacing
from storyboard_analyzer.code_video.reference_profile import build_reference_profile
from storyboard_analyzer.code_video.translator import normalize_script_plan_to_source_plan
from storyboard_analyzer.code_video.visual_mapping import build_render_directives


FIXTURES_DIR = Path(__file__).resolve().parents[1] / "FrameMind_88cdbec" / "fixtures"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def test_half_open_point_and_interval_selection_on_plan_a() -> None:
    """1.000s 精确归入 A 的第 2 镜（v_02），区间 [0.5, 3.1) 命中三镜（v_01, v_02, v_03）。"""
    from storyboard_analyzer.code_video.patcher import resolve_slot_ids_by_time

    sp = normalize_script_plan_to_source_plan(_load("script.json"))
    prof_a = build_reference_profile(_load("report_A.json"))
    plan_a = plan_pacing(sp, prof_a, timeline=_load("timeline_mock.json"), strategy="reference_first", intensity=100)

    assert resolve_slot_ids_by_time(plan_a, 1.000) == ["v_02"]
    assert resolve_slot_ids_by_time(plan_a, 0.5, 3.1) == ["v_01", "v_02", "v_03"]

    # timeline 边界点 4.0s 使用 [start, end) 只命中后镜 shot_02，不双重命中
    tl = {"duration": 10.0, "lines": [{"id": "shot_01", "start": 0.0, "end": 4.0}, {"id": "shot_02", "start": 4.0, "end": 9.0}]}
    assert resolve_shot_ids_by_time(tl, 4.0) == ["shot_02"]


def test_multi_shot_interval_not_silently_truncated_and_locked_fields_rejected(tmp_path: Path) -> None:
    """区间命中多镜时拒绝静默截为第一镜；命中锁定字段时拒绝修改且不调用模型。"""
    store = CodeVideoStore(tmp_path)
    p = store.create_project(title="局改锁测试")
    pdir = store.project_dir(p.project_id)
    html = (
        "<!doctype html><html><body><script>\n"
        "// @shot:start id=shot_01\nb.a();\n// @shot:end id=shot_01\n"
        "// @shot:start id=shot_02\nb.b();\n// @shot:end id=shot_02\n"
        "</script></body></html>"
    )
    store.write_project_file(p.project_id, "index.html", html)
    store.write_project_file(p.project_id, "script.json", json.dumps({"lines": [{"id": "shot_01", "text": "A"}, {"id": "shot_02", "text": "B"}]}))
    store.write_project_file(
        p.project_id,
        "source_plan.json",
        json.dumps({
            "schema_version": "1.0.0",
            "shots": [
                {"source_shot_id": 10, "line_id": "shot_01", "order": 1, "locked_fields": ["dialogue"]},
                {"source_shot_id": 20, "line_id": "shot_02", "order": 2, "locked_fields": []},
            ],
        }),
    )
    (pdir / "timeline.json").write_text(
        json.dumps({"duration": 9.0, "lines": [{"id": "shot_01", "start": 0.0, "end": 4.0}, {"id": "shot_02", "start": 4.0, "end": 9.0}]}),
        encoding="utf-8",
    )

    # 1. 区间 [1.0, 5.0] 命中两镜，未指定 shot_id 时不得静默截为 shot_01
    with pytest.raises(ValueError, match="多个镜头"):
        execute_segment_patch_loop(
            store,
            p.project_id,
            SegmentPatchRequest(start_sec=1.0, end_sec=5.0, instruction="改画面"),
            lambda _s, _u: "b.x();",
            rerun_tts=False,
        )

    # 2. shot_01 锁定了 dialogue，尝试改台词必须拒绝且不调用 LLM
    calls = {"n": 0}
    with pytest.raises(ValueError, match="锁定"):
        execute_segment_patch_loop(
            store,
            p.project_id,
            SegmentPatchRequest(shot_id="shot_01", new_dialogue="强行改词"),
            lambda _s, _u: (calls.__setitem__("n", calls["n"] + 1) or "b.x();"),
            rerun_tts=False,
        )
    assert calls["n"] == 0


def test_patch_slot_asset_only_preserves_other_slots_and_audio_hash(tmp_path: Path) -> None:
    """只换第 2 镜图片时，其余视觉槽与音频文件哈希完全不变。"""
    from storyboard_analyzer.code_video.patcher import patch_slot_asset_only

    store = CodeVideoStore(tmp_path)
    p = store.create_project(title="单镜换图")
    pdir = store.project_dir(p.project_id)
    (pdir / "audio").mkdir(exist_ok=True)
    audio_file = pdir / "audio" / "shot_01.mp3"
    audio_file.write_bytes(b"UNCHANGED_AUDIO_BYTES")
    audio_hash_before = hashlib.sha256(audio_file.read_bytes()).hexdigest()

    asset = store.add_asset(p.project_id, filename="new_pic.png", raw_bytes=b"\x89PNG\r\n\x1a\nNEW", caption="新图")
    sp = normalize_script_plan_to_source_plan(_load("script.json"))
    plan_a = plan_pacing(sp, build_reference_profile(_load("report_A.json")), timeline=_load("timeline_mock.json"))
    dirs_a = build_render_directives(plan_a, style_id="whiteboard")
    (pdir / "render_directives.json").write_text(
        json.dumps(dirs_a.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    res = patch_slot_asset_only(store, p.project_id, "v_02", asset.asset_id)
    assert res["ok"] is True
    assert res["affected_slots"] == ["v_02"]
    assert hashlib.sha256(audio_file.read_bytes()).hexdigest() == audio_hash_before
    updated_dirs = json.loads((pdir / "render_directives.json").read_text(encoding="utf-8"))
    assert updated_dirs["directives"][1]["provenance"].endswith(f"asset:{asset.asset_id}")
    assert updated_dirs["directives"][0]["provenance"] == dirs_a.directives[0].provenance
