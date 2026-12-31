"""任务 03 回归测试：渲染隔离、禁止回退旧 draft.mp4、ffprobe 媒体校验、单调时钟超时与取消回收。"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from storyboard_analyzer.code_video import (
    CodeVideoStore,
    RenderTaskConfig,
    build_render_command,
    collect_render_outputs,
    run_render,
    stream_cmd_lines,
)
from storyboard_analyzer.code_video.runner import RunnerResult


def _make_ffmpeg_mp4(target: Path, *, width: int = 320, height: int = 180, duration: float = 1.0, with_audio: bool = True) -> None:
    """用本地 FFmpeg 合成极小的测试 MP4（不借用任何客户素材）。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:d={duration}:r=30",
    ]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:d={duration}"])
        cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(target)])
    else:
        cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(target)])
    subprocess.run(cmd, check=True)


def test_final_9x16_never_falls_back_to_old_draft_mp4(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """预放可播放的旧 out/draft.mp4，当前 9:16 终稿进程返回 0 但未产新文件时，必须失败且无下载路径。"""
    pdir = tmp_path / "proj"
    pdir.mkdir()
    _make_ffmpeg_mp4(pdir / "out" / "draft.mp4", width=320, height=180, duration=1.0, with_audio=True)

    # 1. collect_render_outputs 严格按画幅/类型匹配，绝不回退到 draft.mp4
    cfg_916 = RenderTaskConfig(aspect="9:16", draft=False)
    outputs = collect_render_outputs(pdir, cfg_916)
    assert "video" not in outputs

    # 2. run_render 进程返回 0 但无新产物 -> ok=False 且 outputs 为空
    from storyboard_analyzer.code_video import runner as runner_mod
    monkeypatch.setattr(
        runner_mod,
        "_run_cmd",
        lambda *a, **kw: RunnerResult(ok=True, returncode=0, command=[], stdout="done", stderr=""),
    )
    res, out = run_render(pdir, cfg_916)
    assert res.ok is False
    assert out == {}


def test_media_probe_rejects_corrupt_and_missing_audio_in_explainer(tmp_path: Path) -> None:
    """损坏文件、解说模式缺音轨必须失败；无旁白 promo 模式允许无声；合格成片通过校验。"""
    from storyboard_analyzer.code_video.runner import probe_and_verify_media

    # 1. 损坏文件
    bad = tmp_path / "corrupt.mp4"
    bad.write_bytes(b"not a real mp4 file")
    r_bad = probe_and_verify_media(bad, expected_aspect="16:9", require_audio=True)
    assert r_bad["ok"] is False

    # 2. 无声 MP4：explainer 模式失败，promo 模式通过
    silent_mp4 = tmp_path / "silent.mp4"
    _make_ffmpeg_mp4(silent_mp4, width=320, height=180, duration=1.0, with_audio=False)
    r_exp = probe_and_verify_media(silent_mp4, expected_aspect="16:9", require_audio=True)
    assert r_exp["ok"] is False
    assert any("音轨" in e for e in r_exp["errors"])

    r_promo = probe_and_verify_media(silent_mp4, expected_aspect="16:9", require_audio=False)
    assert r_promo["ok"] is True

    # 3. 带音轨 9:16 MP4 校验画幅匹配
    vert_mp4 = tmp_path / "vert.mp4"
    _make_ffmpeg_mp4(vert_mp4, width=180, height=320, duration=1.0, with_audio=True)
    r_ok = probe_and_verify_media(vert_mp4, expected_aspect="9:16", require_audio=True)
    assert r_ok["ok"] is True
    r_wrong_aspect = probe_and_verify_media(vert_mp4, expected_aspect="16:9", require_audio=True)
    assert r_wrong_aspect["ok"] is False


def test_isolated_render_output_and_delivery_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """不同 render_id 使用独立输出路径，互不覆盖，并生成 delivery_manifest.json。"""
    from storyboard_analyzer.code_video import runner as runner_mod

    store = CodeVideoStore(tmp_path)
    p = store.create_project(title="隔离渲染", style_id="whiteboard")
    pdir = store.project_dir(p.project_id)
    store.write_project_file(p.project_id, "index.html", "<!doctype html><html></html>")

    def _fake_render_cmd(cmd: list[str], **kw: Any) -> RunnerResult:
        # 从 --out 参数提取目标文件路径并写入真实合成 MP4
        if "--out" in cmd:
            out_path = Path(cmd[cmd.index("--out") + 1])
        else:
            out_path = pdir / "out" / "video.mp4"
        aspect = cmd[cmd.index("--aspect") + 1] if "--aspect" in cmd else "16:9"
        w, h = (180, 320) if aspect == "9:16" else (320, 180)
        _make_ffmpeg_mp4(out_path, width=w, height=h, duration=1.0, with_audio=True)
        return RunnerResult(ok=True, returncode=0, command=cmd, stdout="ok", stderr="")

    monkeypatch.setattr(runner_mod, "_run_cmd", _fake_render_cmd)

    res_169, out_169 = run_render(pdir, RenderTaskConfig(aspect="16:9", draft=False))
    res_916, out_916 = run_render(pdir, RenderTaskConfig(aspect="9:16", draft=False))
    assert res_169.ok is True and res_916.ok is True
    assert out_169["video"] != out_916["video"]
    assert (pdir / out_169["video"]).is_file()
    assert (pdir / out_916["video"]).is_file()
    assert (pdir / "delivery_manifest.json").is_file()
    manifest = json.loads((pdir / "delivery_manifest.json").read_text(encoding="utf-8"))
    assert manifest["aspect"] == "9:16"
    assert manifest["render_id"]
    assert manifest["media_probe"]["ok"] is True


def test_stream_cmd_lines_monotonic_timeout_and_cancel() -> None:
    """无输出挂起进程必须在单调超时内终止；主动取消事件能及时回收进程。"""
    # 1. 无输出超时
    t0 = time.monotonic()
    events = list(
        stream_cmd_lines(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            timeout=0.4,
        )
    )
    elapsed = time.monotonic() - t0
    assert elapsed < 3.0
    final = [v for k, v in events if k == "result"][-1]
    assert final.ok is False
    assert "超时" in final.stderr

    # 2. 主动取消
    cancel = threading.Event()
    def _trigger() -> None:
        time.sleep(0.2)
        cancel.set()

    threading.Thread(target=_trigger, daemon=True).start()
    t1 = time.monotonic()
    events2 = list(
        stream_cmd_lines(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            timeout=10.0,
            cancel_event=cancel,
        )
    )
    elapsed2 = time.monotonic() - t1
    assert elapsed2 < 3.0
    final2 = [v for k, v in events2 if k == "result"][-1]
    assert final2.ok is False
    assert "取消" in final2.stderr
