"""P0-04 三风格（橡皮管/白板/瑞士排版）共 6 条同源 A/B 真实 MP4 对照渲染脚本。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from storyboard_analyzer.code_video.motion_plan import (
    MotionEvent,
    MotionPlan,
    MotionShotPlan,
    MotionTarget,
    resolve_motion_plan,
    save_motion_plan,
)
from storyboard_analyzer.code_video.motion_runtime import FM_MOTION_RUNTIME_JS, build_ab_scene_html
from storyboard_analyzer.code_video.runner import build_render_command, probe_and_verify_media
from storyboard_analyzer.code_video.schemas import RenderTaskConfig
from storyboard_analyzer.code_video.translator import translate_raw_copy_with_source_plan

PACK_EXAMPLES = ROOT / "FrameMind_Step7_49风格运动开发包_969d25a" / "examples"
OUT_ROOT = ROOT / "output" / "code_video_motion_ab"

STYLES = [
    ("rubberhose", "01_橡皮管导入文案.txt", "橡皮管卡通", "hose", "actor"),
    ("whiteboard", "02_白板导入文案.txt", "白板手绘", "draw", "graphic"),
    ("swiss", "03_瑞士排版导入文案.txt", "瑞士排版", "snap", "accent_bar"),
]


def _make_deterministic_timeline(script_json: dict) -> dict:
    """构造与三份同题文案严格对应的确定性词级时间轴（6.5s，含精确“按下”词锚点）。"""
    lines = script_json.get("lines") or []
    tl_lines = [
        {
            "id": lines[0]["id"],
            "start": 0.4,
            "end": 2.4,
            "text": lines[0]["text"],
            "words": [
                {"text": "闹钟", "start": 0.45, "end": 0.85},
                {"text": "也想", "start": 0.85, "end": 1.2},
                {"text": "再睡", "start": 1.2, "end": 1.65},
                {"text": "五分钟", "start": 1.65, "end": 2.3},
            ],
        },
        {
            "id": lines[1]["id"],
            "start": 2.6,
            "end": 4.6,
            "text": lines[1]["text"],
            "words": [
                {"text": "它", "start": 2.65, "end": 2.85},
                {"text": "按下", "start": 3.15, "end": 3.55},
                {"text": "了", "start": 3.55, "end": 3.7},
                {"text": "贪睡键", "start": 3.7, "end": 4.45},
            ],
        },
        {
            "id": lines[2]["id"],
            "start": 4.8,
            "end": 6.3,
            "text": "",
            "silence": True,
            "words": [],
        },
    ]
    return {"duration": 6.5, "lines": tl_lines}


def _generate_shared_audio(audio_path: Path, duration: float = 6.5) -> None:
    """生成同源确定性静音/轻提示音轨（确保 A/B 共享完全一致的音轨与时长，零外部网络依赖）。"""
    if audio_path.is_file() and audio_path.stat().st_size > 1024:
        return
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r=44100:cl=stereo:d={duration:.2f}",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(audio_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> None:
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    report: list[dict] = []

    for style_id, copy_file, zh_name, primary_verb, target_kind in STYLES:
        raw_copy = (PACK_EXAMPLES / copy_file).read_text(encoding="utf-8")
        brief_md, script_json, source_plan = translate_raw_copy_with_source_plan(
            raw_copy,
            style_id=style_id,
            workflow_mode="explainer",
        )
        timeline_data = _make_deterministic_timeline(script_json)

        for variant_key, enabled in (("A_original", False), ("B_enhanced", True)):
            pdir = OUT_ROOT / f"{style_id}_{variant_key}"
            (pdir / "lib").mkdir(parents=True, exist_ok=True)
            (pdir / "brief.md").write_text(brief_md, encoding="utf-8")
            (pdir / "script.json").write_text(json.dumps(script_json, ensure_ascii=False, indent=2), encoding="utf-8")
            (pdir / "timeline.json").write_text(
                json.dumps(timeline_data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (pdir / "source_plan.json").write_text(
                json.dumps(source_plan.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (pdir / "lib" / "fm_motion_runtime.js").write_text(FM_MOTION_RUNTIME_JS, encoding="utf-8")
            core_js_src = ROOT / "engines" / "bb-video" / "skills" / "bb-video" / "core" / "runtime" / "core.js"
            if core_js_src.is_file():
                (pdir / "lib" / "core.js").write_bytes(core_js_src.read_bytes())

            # 生成共享同源音轨
            _generate_shared_audio(pdir / "narration.m4a", duration=timeline_data["duration"])

            plan = MotionPlan(
                style_id=style_id,
                workflow_mode="explainer",
                enabled=enabled,
                default_intensity=68 if style_id == "rubberhose" else 60,
                seed=42,
                shots=[
                    MotionShotPlan(
                        shot_id="shot_02",
                        enabled=enabled,
                        targets=[
                            MotionTarget(target_id="main_target", kind=target_kind),
                            MotionTarget(target_id="snooze_btn", kind="prop"),
                        ],
                        events=[
                            MotionEvent(
                                event_id="ev_press",
                                target_id="main_target",
                                contact_target_id="snooze_btn",
                                verb=primary_verb,
                                trigger_keyword="按下",
                                trigger_nth=0,
                            )
                        ],
                    )
                ],
            )
            save_motion_plan(pdir, plan)
            resolved = resolve_motion_plan(plan, timeline_data)
            (pdir / "motion_plan.resolved.json").write_text(
                json.dumps(resolved, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            ev_trig = resolved["shots"][0]["events"][0]["trigger"]["at"]
            motion_cfg = {
                "enabled": enabled,
                "effective_intensity": resolved["shots"][0]["effective_intensity"],
                "trigger_at": ev_trig,
                "shot_start": 0.4,
                "shot_end": 6.3,
                "reveal_at": 4.85,
                "draw_fps": 12 if style_id == "rubberhose" else 30,
                "seed": 42,
            }
            html = build_ab_scene_html(
                style_id=style_id,
                title=f"{zh_name} - {variant_key}",
                timeline_data=timeline_data,
                motion_cfg=motion_cfg,
            )
            (pdir / "index.html").write_text(html, encoding="utf-8")

            out_mp4 = OUT_ROOT / f"{style_id}_{variant_key}.mp4"
            cfg = RenderTaskConfig(
                aspect="16:9",
                draft=False,
                allow_font_fallback=True,
                no_bgm=True,
                offline=True,
                force=True,
                motion_blur=1,
                motion_blur_mode="off",
            )
            cmd = build_render_command(pdir, cfg)
            print(f"[渲染] {style_id} ({variant_key}) -> {out_mp4.name}")
            proc = subprocess.run(cmd, cwd=str(ROOT / "engines" / "bb-video" / "skills" / "bb-video"), capture_output=True, text=True)
            rendered_src = next(iter(sorted((pdir / "out").glob("*.mp4"))), None) if (pdir / "out").is_dir() else None
            if proc.returncode == 0 and rendered_src and rendered_src.is_file():
                out_mp4.write_bytes(rendered_src.read_bytes())
            ok = proc.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 1024
            media_info = probe_and_verify_media(out_mp4, require_audio=False) if ok else {}
            report.append({
                "style_id": style_id,
                "variant": variant_key,
                "enabled": enabled,
                "trigger_at": ev_trig,
                "mp4_path": str(out_mp4),
                "ok": ok,
                "returncode": proc.returncode,
                "bytes": out_mp4.stat().st_size if out_mp4.is_file() else 0,
                "media": media_info,
                "stderr_tail": (proc.stderr or "")[-400:] if not ok else "",
            })

    report_path = OUT_ROOT / "ab_render_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
