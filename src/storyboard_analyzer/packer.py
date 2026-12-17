from __future__ import annotations

import json
import shutil
from pathlib import Path

from .config import PROMPTS_DIR, StyleFocus
from .ingestor import IngestedMedia, sanitize_filename
from .preprocessor import PreprocessedArtifacts
from .schemas import SceneSegment, StoryboardReport, TranscriptSegment, format_ms


def build_system_prompt(style_focus: StyleFocus) -> str:
    """Assemble base system prompt + style guide + Pydantic JSON Schema."""
    base = (PROMPTS_DIR / "base_system.md").read_text(encoding="utf-8").strip()
    style_file = PROMPTS_DIR / "styles" / f"{style_focus}.md"
    style_text = style_file.read_text(encoding="utf-8").strip() if style_file.exists() else ""
    schema_json = json.dumps(
        StoryboardReport.model_json_schema(), ensure_ascii=False, indent=2
    )
    return (
        f"{base}\n\n"
        f"{style_text}\n\n"
        f"### 必须严格遵守的 JSON Schema\n"
        f"```json\n{schema_json}\n```\n"
    )


def _format_scenes_section(scenes: list[SceneSegment]) -> str:
    lines = ["### 切镜时间轴与边界转场提示（由本地 CV 预检测）"]
    for s in scenes:
        lines.append(
            f"- 镜头 #{s.shot_id:03d}: {format_ms(s.start_ms)} - {format_ms(s.end_ms)} "
            f"({s.start_ms}ms - {s.end_ms}ms) | 入场转场提示: {s.transition_hint}"
        )
    return "\n".join(lines)


def _format_transcript_section(transcript: list[TranscriptSegment]) -> str:
    if not transcript:
        return (
            "### 语音逐字稿\n"
            "（未提供本地逐字稿，请直接结合上传的 `audio.mp3` 原生音频提取台词、情绪与音效特征。）"
        )
    lines = ["### 带时间戳逐字稿"]
    for seg in transcript:
        lines.append(f"[{format_ms(seg.start_ms)} - {format_ms(seg.end_ms)}] {seg.text}")
    return "\n".join(lines)


def build_user_prompt(
    media: IngestedMedia,
    style_focus: StyleFocus,
    scenes: list[SceneSegment],
    transcript: list[TranscriptSegment],
) -> str:
    """Build the user prompt combining metadata, scene cuts, and transcript."""
    header = (
        f"请分析以下视频并严格按照 System Instructions 中的 JSON Schema 输出分镜拆解报告。\n\n"
        f"### 视频基础信息\n"
        f"- 标题: {media.title}\n"
        f"- 来源: {media.source}\n"
        f"- 总时长: {format_ms(media.duration_ms)} ({media.duration_ms} ms)\n"
        f"- 风格预设 (`style_focus`): {style_focus}\n"
        f"- 预检测镜头总数: {len(scenes)}\n"
    )
    return (
        f"{header}\n"
        f"{_format_scenes_section(scenes)}\n\n"
        f"{_format_transcript_section(transcript)}\n"
    )


def create_prompt_pack(
    media: IngestedMedia,
    artifacts: PreprocessedArtifacts,
    style_focus: StyleFocus,
    output_root: Path,
) -> Path:
    """Export a ready-to-drag folder for Google AI Studio web UI."""
    pack_dir = output_root / f"{sanitize_filename(media.title)}_pack"
    grids_out = pack_dir / "grids"
    if grids_out.exists():
        shutil.rmtree(grids_out)
    grids_out.mkdir(parents=True, exist_ok=True)

    for grid_path in artifacts.grid_paths:
        shutil.copy2(grid_path, grids_out / grid_path.name)

    shots_out = pack_dir / "shots"
    if shots_out.exists():
        shutil.rmtree(shots_out)
    if artifacts.shots_dir and artifacts.shots_dir.exists():
        shots_out.mkdir(parents=True, exist_ok=True)
        for shot_img in sorted(artifacts.shots_dir.glob("shot_*.jpg")):
            shutil.copy2(shot_img, shots_out / shot_img.name)

    if artifacts.audio_path and artifacts.audio_path.exists():
        shutil.copy2(artifacts.audio_path, pack_dir / "audio.mp3")

    system_prompt = build_system_prompt(style_focus)
    user_prompt = build_user_prompt(media, style_focus, artifacts.scenes, artifacts.transcript)

    (pack_dir / "01_system_prompt.md").write_text(system_prompt, encoding="utf-8")
    (pack_dir / "02_user_prompt.md").write_text(user_prompt, encoding="utf-8")

    guide = (
        "=== Google AI Studio 网页版 3 步操作指引 ===\n\n"
        "1. 打开 https://aistudio.google.com ，选择模型 Gemini 2.5 Flash（或 Pro）。\n"
        "2. 将 `01_system_prompt.md` 的全部内容复制到顶部 System Instructions 框中。\n"
        "3. 将 `grids/` 中的所有拼图 + `audio.mp3` 拖入聊天输入框，再粘贴 `02_user_prompt.md` 的内容并发送。\n"
        "4. 将模型返回的 JSON 复制保存为 `raw_result.json`，在终端运行：\n"
        f"   storyboard render --input \"{pack_dir / 'raw_result.json'}\" --output ./output\n"
    )
    (pack_dir / "README_操作指引.txt").write_text(guide, encoding="utf-8")
    return pack_dir
