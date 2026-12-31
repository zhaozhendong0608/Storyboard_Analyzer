"""BB-Video 本地执行器封装模块（Runner）。

负责以统一、可控、中文报错友好的方式调用 BB-Video 的底层脚本：
- T3.1: init_bb_project（项目脚手架初始化与 lib/ 更新）
- 后续 T3.2~T3.6 将依次扩展 run_tts / run_check / run_stills / run_render / run_assets。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from .env_check import get_bb_video_root
from .schemas import AspectRatio, LintIssue, RenderTaskConfig


@dataclass
class RunnerResult:
    """子进程执行结果统一封装。"""

    ok: bool
    returncode: int
    stdout: str
    stderr: str
    command: list[str]


def _ensure_node() -> str:
    """定位 node 可执行文件，缺失时抛出中文异常。"""
    node_path = shutil.which("node")
    if not node_path:
        raise RuntimeError("未检测到 node 命令，请先安装 Node.js 18 及以上版本。")
    return node_path


def _run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    timeout: float = 120.0,
) -> RunnerResult:
    """执行外部命令并返回结构化结果（中文异常提示）。"""
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return RunnerResult(
            ok=proc.returncode == 0,
            returncode=proc.returncode,
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
            command=cmd,
        )
    except subprocess.TimeoutExpired as exc:
        return RunnerResult(
            ok=False,
            returncode=-1,
            stdout=exc.stdout.decode("utf-8", errors="ignore") if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
            stderr=f"命令执行超时（>{timeout}秒）：{' '.join(cmd)}",
            command=cmd,
        )
    except Exception as exc:
        return RunnerResult(
            ok=False,
            returncode=-1,
            stdout="",
            stderr=f"命令启动失败：{exc}",
            command=cmd,
        )


def stream_cmd_lines(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    timeout: float = 600.0,
) -> Iterator[tuple[str, Any]]:
    """以流式子进程方式执行命令，逐行 yield ('line', line_text)，最后 yield ('result', RunnerResult)。"""
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    collected: list[str] = []
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
        )
    except Exception as exc:
        yield ("result", RunnerResult(ok=False, returncode=-1, stdout="", stderr=f"命令启动失败：{exc}", command=cmd))
        return

    assert proc.stdout is not None
    try:
        for raw_line in proc.stdout:
            line = raw_line.rstrip("\r\n")
            if line:
                collected.append(line)
                yield ("line", line)
        ret = proc.wait(timeout=timeout)
        joined = "\n".join(collected)
        yield (
            "result",
            RunnerResult(
                ok=ret == 0,
                returncode=ret,
                stdout=joined,
                stderr="" if ret == 0 else joined,
                command=cmd,
            ),
        )
    except subprocess.TimeoutExpired:
        proc.kill()
        joined = "\n".join(collected)
        yield (
            "result",
            RunnerResult(
                ok=False,
                returncode=-1,
                stdout=joined,
                stderr=f"命令执行超时（>{timeout}秒）：{' '.join(cmd)}",
                command=cmd,
            ),
        )
    except Exception as exc:
        try:
            proc.kill()
        except Exception:
            pass
        joined = "\n".join(collected)
        yield (
            "result",
            RunnerResult(
                ok=False,
                returncode=-1,
                stdout=joined,
                stderr=f"流式执行异常：{exc}",
                command=cmd,
            ),
        )


_RATIO_PROGRESS_RE = re.compile(r"(\d+)\s*/\s*(\d+)")
_PCT_PROGRESS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_SHOT_ID_LOG_RE = re.compile(r"\b(shot_\d+(?:_[a-z0-9]+)?|l\d+)\b", re.IGNORECASE)


def parse_tts_progress_line(
    line: str,
    *,
    total_lines: int,
    seen_count: int,
    current_pct: int,
) -> tuple[int, str, int]:
    """解析 tts.py 实时输出行，返回 (percent, stage_label, new_seen_count)。"""
    clean = (line or "").strip()
    low = clean.lower()
    total = max(1, int(total_lines or 1))
    new_seen = seen_count

    m_ratio = _RATIO_PROGRESS_RE.search(clean)
    if m_ratio:
        cur, tot = int(m_ratio.group(1)), max(1, int(m_ratio.group(2)))
        if cur <= tot and tot <= 500:
            pct = max(current_pct, min(90, 10 + int((cur / tot) * 80)))
            return pct, f"正在合成旁白（{cur}/{tot} 句）", max(new_seen, cur)

    if _SHOT_ID_LOG_RE.search(clean) and any(k in low for k in ("tts", "cache", "synth", "audio", "mp3", "wav", "ok", "✓", "s)")):
        new_seen = min(total, seen_count + 1)
        pct = max(current_pct, min(90, 10 + int((new_seen / total) * 80)))
        return pct, f"正在合成旁白（{new_seen}/{total} 句）", new_seen

    if any(k in low for k in ("timeline", "merge", "concat", "mix", "wrote", "duration")):
        return max(current_pct, 94), "正在合并配音音频与词级时间轴...", new_seen

    return current_pct, clean[:80] or "正在合成旁白语音...", new_seen


def parse_render_progress_line(line: str, *, current_pct: int) -> tuple[int, str]:
    """解析 render.mjs 实时输出行，返回 (percent, stage_label)。"""
    clean = (line or "").strip()
    low = clean.lower()

    m_ratio = _RATIO_PROGRESS_RE.search(clean)
    if m_ratio:
        cur, tot = int(m_ratio.group(1)), max(1, int(m_ratio.group(2)))
        if tot >= 5 and cur <= tot:
            pct = max(current_pct, min(86, 14 + int((cur / tot) * 72)))
            return pct, f"正在逐帧渲染（{cur}/{tot} 帧）"

    m_pct = _PCT_PROGRESS_RE.search(clean)
    if m_pct and any(k in low for k in ("frame", "render", "帧", "渲染", "progress")):
        raw_p = float(m_pct.group(1))
        pct = max(current_pct, min(86, 14 + int(raw_p * 0.72)))
        return pct, f"正在逐帧渲染（{raw_p:.0f}%）"

    if any(k in low for k in ("launch", "chrome", "browser", "cdp")):
        return max(current_pct, 10), "正在启动无头浏览器渲染环境..."
    if any(k in low for k in ("check", "lint", "质检", "检查")):
        return max(current_pct, 14), "正在执行渲染前画面质检..."
    if any(k in low for k in ("bgm", "audio", "mix", "sound", "混音", "音轨")):
        return max(current_pct, 89), "正在混音旁白与背景音乐..."
    if any(k in low for k in ("ffmpeg", "encode", "mux", "mp4", "编码", "封装")):
        return max(current_pct, 93), "正在使用 FFmpeg 封装 1080p MP4..."
    if any(k in low for k in ("scan", "wrote", "done", "完成", "成片")):
        return max(current_pct, 97), "正在收尾并校验成片文件..."

    return current_pct, clean[:80] or "正在渲染视频..."


def init_bb_project(
    project_dir: Path,
    *,
    style_id: str = "whiteboard",
    lang: str = "zh-CN",
    workflow_mode: str = "explainer",
    update_lib: bool = False,
) -> RunnerResult:
    """调用 BB-Video new.mjs 初始化代码视频工程目录及 lib/ 运行时。

    Args:
        project_dir: 目标项目目录路径。
        style_id: 风格 ID（如 whiteboard / dossier / swiss / chat / manga 等）。
        lang: 主语言代码（如 zh-CN / en）。
        workflow_mode: 制作模式（explainer 旁白驱动 / promo 无旁白 BPM 踩点宣传片）。
        update_lib: 是否仅刷新 lib/ 运行时文件而不覆盖用户文件。
    """
    node_path = _ensure_node()
    bb_root = get_bb_video_root()
    clean_style = (style_id or "whiteboard").strip().lower()
    use_promo = clean_style == "supercut" or str(workflow_mode or "").strip().lower() == "promo"

    if use_promo:
        script = bb_root / "promo" / "scripts" / "new.mjs"
    else:
        script = bb_root / "explainer" / "scripts" / "new.mjs"

    if not script.is_file():
        raise FileNotFoundError(f"找不到 BB-Video 初始化脚本：{script}")

    cmd = [node_path, str(script), str(project_dir.resolve())]
    if update_lib:
        cmd.append("--update-lib")
    else:
        cmd.extend(["--style", clean_style])
        if not use_promo and lang:
            cmd.extend(["--lang", lang.strip()])

    res = _run_cmd(cmd, cwd=bb_root, timeout=60.0)
    if res.ok and not update_lib:
        sync_style_audio_assets(project_dir, clean_style)
    return res


def sync_style_audio_assets(project_dir: Path, style_id: str) -> int:
    """同步指定风格官方专属的配乐（score.js）与拟真音效（sound.js）到项目根目录。"""
    clean_style = (style_id or "").strip().lower()
    if not clean_style:
        return 0
    bb_root = get_bb_video_root()
    style_dir = bb_root / "styles" / clean_style
    if not style_dir.is_dir():
        return 0
    pdir = project_dir.resolve()
    pdir.mkdir(parents=True, exist_ok=True)
    copied = 0
    for fname in ("score.js", "sound.js"):
        src = style_dir / fname
        if src.is_file():
            shutil.copy2(src, pdir / fname)
            copied += 1
    return copied


def sync_style_runtime_lib(project_dir: Path, style_id: str = "") -> int:
    """将 BB-Video 引擎的 core/explainer/promo 运行时文件同步至项目 lib/，彻底避免切换风格后 404。

    仅增量复制缺失或更新的运行时资源，绝不覆盖项目的 index.html / script.json / audio / assets。
    返回本次复制的文件数量。
    """
    bb_root = get_bb_video_root()
    lib_dir = project_dir.resolve() / "lib"
    lib_dir.mkdir(parents=True, exist_ok=True)

    runtime_dirs = [
        bb_root / "core" / "runtime",
        bb_root / "explainer" / "runtime",
        bb_root / "promo" / "runtime",
    ]
    copied = 0
    for rdir in runtime_dirs:
        if not rdir.is_dir():
            continue
        for item in rdir.iterdir():
            dst = lib_dir / item.name
            if item.is_file():
                if not dst.exists() or item.stat().st_mtime > dst.stat().st_mtime:
                    shutil.copy2(item, dst)
                    copied += 1
            elif item.is_dir():
                if not dst.exists():
                    shutil.copytree(item, dst)
                    copied += 1

    # 按当前风格刷新 lib/fonts.css，避免切换风格后沿用旧风格字体表
    clean_style = (style_id or "").strip().lower()
    font_map = {
        "whiteboard": "fonts.css",
        "ink": "fonts-ink.css",
        "riso": "fonts-riso.css",
    }
    font_name = font_map.get(clean_style)
    if font_name:
        src_font = bb_root / "explainer" / "runtime" / font_name
        if src_font.is_file():
            shutil.copy2(src_font, lib_dir / "fonts.css")
            copied += 1
    if style_id:
        copied += sync_style_audio_assets(project_dir, style_id)
    return copied


def load_timeline(project_dir: Path) -> dict[str, Any]:
    """读取项目目录下已生成的 timeline.json，不存在时返回空结构。"""
    tl_path = project_dir.resolve() / "timeline.json"
    if not tl_path.is_file():
        return {"duration": 0.0, "lines": [], "chapters": []}
    return json.loads(tl_path.read_text(encoding="utf-8"))


def run_tts(project_dir: Path, *, timeout: float = 180.0) -> tuple[RunnerResult, dict[str, Any]]:
    """调用 BB-Video tts.py 合成旁白音频并生成词级时间轴 timeline.json。

    未修改的台词行会自动命中音频缓存，仅增量合成变更的句子。
    返回 (RunnerResult, timeline_dict)。
    """
    bb_root = get_bb_video_root()
    tts_script = bb_root / "explainer" / "scripts" / "tts.py"
    if not tts_script.is_file():
        raise FileNotFoundError(f"找不到 BB-Video 配音脚本：{tts_script}")

    pdir = project_dir.resolve()
    if not (pdir / "script.json").is_file():
        raise FileNotFoundError(f"项目目录缺少 script.json：{pdir}")

    cmd = [sys.executable, str(tts_script), str(pdir)]
    res = _run_cmd(cmd, cwd=bb_root, timeout=timeout)
    timeline = load_timeline(pdir) if res.ok else {"duration": 0.0, "lines": [], "chapters": []}
    return res, timeline


_LINT_LINE_RE = re.compile(
    r"^\s*(?:[✗×!]|\[?(?:error|warn(?:ing)?)\]?)\s*"
    r"(?P<lvl>错误|提醒|error|warning|warn)\s+"
    r"(?P<time>\d+(?:\.\d+)?)s\s+"
    r"(?P<rest>.+)$",
    re.IGNORECASE,
)
_LINE_NUM_RE = re.compile(r"(?:index\.html:|line\s+)(\d+)", re.IGNORECASE)


def _find_shot_id_at_time(time_sec: float | None, timeline: dict[str, Any] | None) -> str:
    """根据时间点反查所属的镜头/台词 ID。"""
    if time_sec is None or not timeline:
        return ""
    lines = timeline.get("lines") or []
    for item in lines:
        st = float(item.get("start", 0.0))
        ed = float(item.get("end", 0.0))
        if st <= time_sec <= ed + 0.35:
            return str(item.get("id", ""))
    return ""


def parse_lint_output(
    raw_text: str,
    *,
    timeline: dict[str, Any] | None = None,
) -> list[LintIssue]:
    """将 render.mjs --check 的原始控制台输出解析为结构化 LintIssue 列表。"""
    issues: list[LintIssue] = []
    for raw_line in raw_text.splitlines():
        m = _LINT_LINE_RE.match(raw_line)
        if not m:
            continue
        lvl_raw = m.group("lvl").lower()
        level = "error" if lvl_raw in ("错误", "error") else "warning"
        time_sec = float(m.group("time"))
        time_label = f"{int(time_sec // 60):02d}:{time_sec % 60:04.1f}"
        rest = m.group("rest").strip()

        line_num: int | None = None
        lm = _LINE_NUM_RE.search(rest)
        if lm:
            line_num = int(lm.group(1))

        issues.append(
            LintIssue(
                level=level,
                time_sec=time_sec,
                time_label=time_label,
                line_number=line_num,
                shot_id=_find_shot_id_at_time(time_sec, timeline),
                message=rest,
            )
        )
    return issues


def run_check(
    project_dir: Path,
    *,
    aspect: AspectRatio = "16:9",
    offline: bool = False,
    timeout: float = 90.0,
) -> tuple[RunnerResult, list[LintIssue]]:
    """调用 render.mjs --check 执行自动质检并返回结构化问题列表。"""
    node_path = _ensure_node()
    bb_root = get_bb_video_root()
    render_script = bb_root / "core" / "scripts" / "render.mjs"
    if not render_script.is_file():
        raise FileNotFoundError(f"找不到 BB-Video 渲染脚本：{render_script}")

    pdir = project_dir.resolve()
    cmd = [node_path, str(render_script), str(pdir), "--check", "--aspect", aspect]
    if offline:
        cmd.append("--offline")

    res = _run_cmd(cmd, cwd=bb_root, timeout=timeout)
    timeline = load_timeline(pdir)
    combined = f"{res.stdout}\n{res.stderr}"
    issues = parse_lint_output(combined, timeline=timeline)
    return res, issues


def _list_review_pngs(project_dir: Path) -> set[str]:
    """列出项目 review/ 目录下现有的 PNG 相对路径集合。"""
    review_dir = project_dir / "review"
    if not review_dir.is_dir():
        return set()
    return {
        f"review/{p.name}"
        for p in review_dir.iterdir()
        if p.is_file() and p.suffix.lower() == ".png"
    }


def run_stills(
    project_dir: Path,
    times: list[float],
    *,
    aspect: AspectRatio = "16:9",
    offline: bool = False,
    allow_font_fallback: bool = True,
    timeout: float = 90.0,
) -> tuple[RunnerResult, list[str]]:
    """调用 render.mjs --stills 截取指定时间点的静态帧，返回 review/*.png 相对路径列表。"""
    if not times:
        raise ValueError("times 不能为空，请至少指定一个截屏时间点（秒）")
    node_path = _ensure_node()
    bb_root = get_bb_video_root()
    render_script = bb_root / "core" / "scripts" / "render.mjs"
    if not render_script.is_file():
        raise FileNotFoundError(f"找不到 BB-Video 渲染脚本：{render_script}")

    pdir = project_dir.resolve()
    before = _list_review_pngs(pdir)
    times_arg = ",".join(f"{max(0.0, float(t)):.2f}" for t in times)
    cmd = [node_path, str(render_script), str(pdir), "--stills", times_arg, "--aspect", aspect]
    if offline:
        cmd.append("--offline")
    if allow_font_fallback:
        cmd.append("--allow-font-fallback")

    res = _run_cmd(cmd, cwd=bb_root, timeout=timeout)
    after = _list_review_pngs(pdir)
    created = sorted(after - before) or sorted(after)
    return res, created


def run_strip(
    project_dir: Path,
    start_sec: float,
    end_sec: float,
    *,
    count: int = 8,
    aspect: AspectRatio = "16:9",
    offline: bool = False,
    allow_font_fallback: bool = True,
    timeout: float = 90.0,
) -> tuple[RunnerResult, list[str]]:
    """调用 render.mjs --strip 抽取指定时间区间的连续帧拼图，返回 review/*.png 相对路径列表。"""
    if end_sec < start_sec:
        raise ValueError("end_sec 不能小于 start_sec")
    node_path = _ensure_node()
    bb_root = get_bb_video_root()
    render_script = bb_root / "core" / "scripts" / "render.mjs"
    if not render_script.is_file():
        raise FileNotFoundError(f"找不到 BB-Video 渲染脚本：{render_script}")

    pdir = project_dir.resolve()
    before = _list_review_pngs(pdir)
    strip_arg = f"{max(0.0, float(start_sec)):.2f},{max(0.0, float(end_sec)):.2f},{max(2, int(count))}"
    cmd = [node_path, str(render_script), str(pdir), "--strip", strip_arg, "--aspect", aspect]
    if offline:
        cmd.append("--offline")
    if allow_font_fallback:
        cmd.append("--allow-font-fallback")

    res = _run_cmd(cmd, cwd=bb_root, timeout=timeout)
    after = _list_review_pngs(pdir)
    created = sorted(after - before) or sorted(after)
    return res, created


def build_render_command(project_dir: Path, config: RenderTaskConfig) -> list[str]:
    """根据 RenderTaskConfig 拼装 render.mjs 渲染命令行参数。"""
    node_path = _ensure_node()
    bb_root = get_bb_video_root()
    render_script = bb_root / "core" / "scripts" / "render.mjs"
    if not render_script.is_file():
        raise FileNotFoundError(f"找不到 BB-Video 渲染脚本：{render_script}")

    cmd = [node_path, str(render_script), str(project_dir.resolve()), "--aspect", config.aspect]
    if config.draft:
        cmd.append("--draft")
    if config.from_sec is not None:
        cmd.extend(["--from", f"{max(0.0, float(config.from_sec)):.2f}"])
    if config.to_sec is not None:
        cmd.extend(["--to", f"{max(0.0, float(config.to_sec)):.2f}"])
    if config.allow_font_fallback:
        cmd.append("--allow-font-fallback")
    if config.no_bgm:
        cmd.append("--no-bgm")
    if config.offline:
        cmd.append("--offline")
    if config.force:
        cmd.append("--force")
    if config.motion_blur and int(config.motion_blur) > 1:
        cmd.extend(["--blur", str(int(config.motion_blur))])
    return cmd


def _collect_render_outputs(project_dir: Path, config: RenderTaskConfig) -> dict[str, str]:
    """扫描项目 out/ 目录，返回本次渲染对应的视频、封面、知识大图与字幕相对路径。"""
    out_dir = project_dir / "out"
    if not out_dir.is_dir():
        return {}
    ratio_tag = config.aspect.replace(":", "x")
    outputs: dict[str, str] = {}

    video_candidates = (
        ["draft.mp4", f"draft-{ratio_tag}.mp4", f"video-{ratio_tag}.mp4", "video.mp4"]
        if config.draft
        else [f"video-{ratio_tag}.mp4", "video.mp4", "draft.mp4"]
    )
    for name in video_candidates:
        if (out_dir / name).is_file():
            outputs["video"] = f"out/{name}"
            break

    for key, names in (
        ("cover", [f"cover-{ratio_tag}.png", "cover.png"]),
        ("board", ["board.png"]),
        ("captions", [f"captions-{ratio_tag}.srt", "captions.srt"]),
    ):
        for name in names:
            if (out_dir / name).is_file():
                outputs[key] = f"out/{name}"
                break
    return outputs


collect_render_outputs = _collect_render_outputs


def run_render(
    project_dir: Path,
    config: RenderTaskConfig | None = None,
    *,
    timeout: float = 600.0,
) -> tuple[RunnerResult, dict[str, str]]:
    """执行视频渲染（支持草稿、局部片段、16:9 / 9:16 / 1:1 多画幅终版）。"""
    cfg = config or RenderTaskConfig()
    bb_root = get_bb_video_root()
    pdir = project_dir.resolve()
    cmd = build_render_command(pdir, cfg)
    res = _run_cmd(cmd, cwd=bb_root, timeout=timeout)
    outputs = _collect_render_outputs(pdir, cfg) if res.ok else {}
    return res, outputs


def run_assets(
    project_dir: Path,
    *,
    timeout: float = 120.0,
) -> tuple[RunnerResult, Path | None]:
    """调用 BB-Video assets.mjs 预处理 assets/src/ 下的基础图片并生成 assets/manifest.js。"""
    node_path = _ensure_node()
    bb_root = get_bb_video_root()
    assets_script = bb_root / "explainer" / "scripts" / "assets.mjs"
    if not assets_script.is_file():
        raise FileNotFoundError(f"找不到 BB-Video 素材预处理脚本：{assets_script}")

    pdir = project_dir.resolve()
    (pdir / "assets" / "src").mkdir(parents=True, exist_ok=True)
    cmd = [node_path, str(assets_script), str(pdir)]
    res = _run_cmd(cmd, cwd=bb_root, timeout=timeout)
    manifest = pdir / "assets" / "manifest.js"
    return res, (manifest if res.ok and manifest.is_file() else None)


def resolve_segment_preview_window(
    project_dir: Path,
    *,
    shot_id: str = "",
    start_sec: float | None = None,
    end_sec: float | None = None,
    padding_sec: float = 0.2,
) -> tuple[float, float]:
    """根据 shot_id 或显式时间区间计算片段试看渲染的 [from_sec, to_sec] 窗口。"""
    pdir = project_dir.resolve()
    tl = load_timeline(pdir)
    duration = float(tl.get("duration", 0.0) or 0.0)

    if start_sec is not None and end_sec is not None:
        st, ed = max(0.0, float(start_sec)), max(float(start_sec), float(end_sec))
        return round(st, 2), round(ed, 2)

    if shot_id.strip():
        lines = tl.get("lines") or []
        if not lines:
            raise ValueError("尚未生成配音时间轴（timeline.json 为空），请先点击「合成配音 TTS」")
        for item in lines:
            if str(item.get("id", "")).strip() == shot_id.strip():
                st = max(0.0, float(item.get("start", 0.0)) - padding_sec)
                ed = float(item.get("end", st + 2.0)) + padding_sec
                if duration > 0:
                    ed = min(duration, ed)
                return round(st, 2), round(max(st + 0.5, ed), 2)
        raise KeyError(f"在 timeline.json 中未找到镜头 ID：{shot_id}（请重新点击「合成配音 TTS」同步时间轴）")

    raise ValueError("必须提供 shot_id 或 (start_sec, end_sec) 以计算片段试看窗口")


def render_segment_preview(
    project_dir: Path,
    *,
    shot_id: str = "",
    start_sec: float | None = None,
    end_sec: float | None = None,
    aspect: AspectRatio = "16:9",
    offline: bool = False,
    allow_font_fallback: bool = True,
    timeout: float = 180.0,
) -> tuple[RunnerResult, dict[str, Any]]:
    """快速草稿渲染单个时间片段（--from/--to --draft），用于局部修复后几秒内验收。"""
    pdir = project_dir.resolve()
    from_s, to_s = resolve_segment_preview_window(
        pdir,
        shot_id=shot_id,
        start_sec=start_sec,
        end_sec=end_sec,
    )
    cfg = RenderTaskConfig(
        aspect=aspect,
        draft=True,
        from_sec=from_s,
        to_sec=to_s,
        offline=offline,
        allow_font_fallback=allow_font_fallback,
    )
    res, outputs = run_render(pdir, cfg, timeout=timeout)
    return res, {
        "shot_id": shot_id,
        "from_sec": from_s,
        "to_sec": to_s,
        "outputs": outputs,
    }
