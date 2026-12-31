"""任务 09 回归测试：配音后校时（固定总长溢出阻断、自然语速保留、尾静默 8s、promo 独立时钟与词级查找）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


FIXTURES_DIR = Path(__file__).resolve().parents[1] / "FrameMind_88cdbec" / "fixtures"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def test_calibrate_timeline_mock_and_overrun_fixed_vs_natural() -> None:
    """timeline_mock 首尾留白有画面；timeline_overrun_mock 固定 24s 报 2.1s/2.6s 溢出，自然模式保留 26.6s。"""
    from storyboard_analyzer.code_video.pace_planner import plan_pacing
    from storyboard_analyzer.code_video.reference_profile import build_reference_profile
    from storyboard_analyzer.code_video.timing import calibrate_edit_plan_with_timeline
    from storyboard_analyzer.code_video.translator import normalize_script_plan_to_source_plan

    sp = normalize_script_plan_to_source_plan(_load("script.json"))
    prof_a = build_reference_profile(_load("report_A.json"))
    base_plan = plan_pacing(sp, prof_a, target_duration_ms=24000, strategy="reference_first", intensity=100)

    # 1. timeline_mock.json（24s）：首帧 [0,500) 与尾部 [23300,24000) 均有画面覆盖
    cal_ok, rep_ok = calibrate_edit_plan_with_timeline(
        base_plan,
        _load("timeline_mock.json"),
        clock_mode="fixed",
        target_duration_ms=24000,
    )
    assert cal_ok.feasible is True
    assert cal_ok.duration_ms == 24000
    assert cal_ok.slots[0].start_ms == 0
    assert cal_ok.slots[-1].end_ms == 24000
    assert rep_ok["total_overrun_ms"] == 0

    # 2. timeline_overrun_mock.json（末句 26.1s，总长 26.6s）在固定 24s 下不可静默完成
    cal_fixed, rep_fixed = calibrate_edit_plan_with_timeline(
        base_plan,
        _load("timeline_overrun_mock.json"),
        clock_mode="fixed",
        target_duration_ms=24000,
    )
    assert cal_fixed.feasible is False
    assert rep_fixed["speech_overrun_ms"] == 2100
    assert rep_fixed["total_overrun_ms"] == 2600
    assert "shot_04" in rep_fixed["offending_line_ids"]
    assert cal_fixed.suggestions

    # 3. 自然语速模式保留 26600ms，不截断末句
    cal_nat, rep_nat = calibrate_edit_plan_with_timeline(
        base_plan,
        _load("timeline_overrun_mock.json"),
        clock_mode="natural",
    )
    assert cal_nat.feasible is True
    assert cal_nat.duration_ms == 26600
    assert cal_nat.slots[-1].end_ms == 26600
    assert rep_nat["actual_duration_ms"] == 26600


def test_trailing_silence_promo_clock_word_lookup_and_cache_key() -> None:
    """尾行纯静默 8s 保留、promo 独立时钟不虚构 BPM、重复词 occurrence 与无 words 降级、TTS 缓存键。"""
    from storyboard_analyzer.code_video.pace_planner import plan_pacing
    from storyboard_analyzer.code_video.timing import (
        build_promo_clock_plan,
        calibrate_edit_plan_with_timeline,
        compute_tts_cache_key,
        find_word_timestamp_ms,
    )
    from storyboard_analyzer.code_video.translator import normalize_script_plan_to_source_plan

    # 1. 尾行纯静默 8s（总长 14s）
    sp = normalize_script_plan_to_source_plan(_load("script.json"))
    base = plan_pacing(sp, target_duration_ms=14000, intensity=0)
    tl_sil = {
        "duration": 14.0,
        "lines": [
            {"id": "shot_01", "text": "一句", "start": 0.5, "end": 5.5},
            {"id": "shot_02", "silence": 8.0, "start": 6.0, "end": 14.0},
        ],
    }
    cal_sil, _ = calibrate_edit_plan_with_timeline(base, tl_sil, clock_mode="natural")
    assert cal_sil.duration_ms == 14000
    assert cal_sil.slots[-1].end_ms == 14000

    # 2. promo 独立时钟（无 TTS、无 BPM 不伪造节拍；有用户 BPM 时生成节拍候选）
    promo_no_bpm = build_promo_clock_plan(sp, target_duration_ms=12000, fps=30, bpm=None)
    assert promo_no_bpm.clock_mode == "promo_fixed"
    assert promo_no_bpm.duration_ms == 12000
    assert promo_no_bpm.beat_events == []

    promo_bpm = build_promo_clock_plan(sp, target_duration_ms=4000, fps=30, bpm=120.0, offset_ms=0)
    assert len(promo_bpm.beat_events) >= 4
    assert promo_bpm.beat_events[1].at_ms == 500  # 120 BPM -> 500ms/beat

    # 3. 重复词 occurrence 与无 words 估算降级
    line_dup = {
        "start": 1.0,
        "end": 5.0,
        "text": "测试一和测试二",
        "words": [
            {"text": "测试", "start": 1.0, "end": 1.8},
            {"text": "一和", "start": 1.8, "end": 2.5},
            {"text": "测试", "start": 2.5, "end": 3.4},
            {"text": "二", "start": 3.4, "end": 4.0},
        ],
    }
    ms2, src2 = find_word_timestamp_ms(line_dup, "测试", occurrence=2)
    assert ms2 == 2500 and src2 == "word_timestamp"

    line_no_words = {"start": 1.0, "end": 5.0, "text": "无词时间戳"}
    ms_est, src_est = find_word_timestamp_ms(line_no_words, "时间戳", occurrence=1)
    assert ms_est is not None and src_est == "estimated"

    # 4. TTS 缓存键对文字/音色/语速敏感
    k1 = compute_tts_cache_key([{"id": "s1", "text": "你好"}], voice="v1", rate="+0%", pitch="+0Hz", engine_version="1")
    k2 = compute_tts_cache_key([{"id": "s1", "text": "你好"}], voice="v2", rate="+0%", pitch="+0Hz", engine_version="1")
    assert k1 != k2
