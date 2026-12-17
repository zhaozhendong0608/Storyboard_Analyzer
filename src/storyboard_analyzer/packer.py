from __future__ import annotations

import json
import shutil
from pathlib import Path

from .config import DEFAULT_CREATOR_DIR, DEFAULT_MAX_SHOTS_PER_BATCH, PROMPTS_DIR, StyleFocus
from .ingestor import IngestedMedia, sanitize_filename
from .preprocessor import PreprocessedArtifacts, map_grids_to_batches
from .schemas import SceneSegment, StoryboardReport, TranscriptSegment, format_ms


def resolve_creator_folder(creator: str | None) -> str:
    """Resolve safe directory name for a creator, defaulting to 未分类."""
    clean = (creator or "").strip()
    return sanitize_filename(clean) if clean else DEFAULT_CREATOR_DIR


def resolve_video_archive_dir(output_root: Path, title: str, creator: str | None = None) -> Path:
    """Plan B archive layout: output/<creator>/<video_title>/."""
    return output_root / resolve_creator_folder(creator) / sanitize_filename(title)


def normalize_tags(tags: list[str] | str | None) -> list[str]:
    """Normalize tags from a list or comma/whitespace-separated string into unique clean strings."""
    if not tags:
        return []
    raw_items = [tags] if isinstance(tags, str) else list(tags)
    seen: set[str] = set()
    result: list[str] = []
    for item in raw_items:
        for part in str(item).replace("，", ",").split(","):
            clean = part.strip().lstrip("#").strip()
            if clean and clean not in seen:
                seen.add(clean)
                result.append(clean)
    return result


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


def _filter_transcript_for_range(
    transcript: list[TranscriptSegment],
    start_ms: int,
    end_ms: int,
) -> list[TranscriptSegment]:
    return [seg for seg in transcript if seg.end_ms >= start_ms and seg.start_ms <= end_ms]


def build_user_prompt(
    media: IngestedMedia,
    style_focus: StyleFocus,
    scenes: list[SceneSegment],
    transcript: list[TranscriptSegment],
    part_index: int | None = None,
    total_parts: int | None = None,
    total_scenes: int | None = None,
    creator: str = "",
) -> str:
    """Build the user prompt combining metadata, scene cuts, and transcript."""
    part_notice = ""
    if part_index is not None and total_parts is not None and total_parts > 1 and scenes:
        first_shot = scenes[0]
        last_shot = scenes[-1]
        part_notice = (
            f"\n### 分段拆解说明（第 {part_index}/{total_parts} 段）\n"
            f"- 本视频镜头总数较多（共 {total_scenes or len(scenes)} 镜），已自动拆分为 {total_parts} 段以保证拆解精度。\n"
            f"- **本段仅需分析镜头 `#{first_shot.shot_id:03d}` 至 `#{last_shot.shot_id:03d}`** "
            f"（时间区间 `{format_ms(first_shot.start_ms)} - {format_ms(last_shot.end_ms)}`，共 {len(scenes)} 镜）。\n"
            f"- 请严格保持 `shot_id` 与下方时间轴编号一致，仅输出本段覆盖的镜头，后续将在本地合并为完整报告。\n"
        )

    creator_line = f"- 归属博主 (`creator`): {creator.strip()}\n" if creator.strip() else ""
    header = (
        f"请分析以下视频并严格按照 System Instructions 中的 JSON Schema 输出分镜拆解报告。\n\n"
        f"### 视频基础信息\n"
        f"- 标题: {media.title}\n"
        f"{creator_line}"
        f"- 来源: {media.source}\n"
        f"- 总时长: {format_ms(media.duration_ms)} ({media.duration_ms} ms)\n"
        f"- 风格预设 (`style_focus`): {style_focus}\n"
        f"- 预检测镜头总数: {total_scenes or len(scenes)}\n"
        f"{part_notice}"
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
    max_shots_per_batch: int = DEFAULT_MAX_SHOTS_PER_BATCH,
    creator: str = "",
    tags: list[str] | str | None = None,
) -> Path:
    """Export a ready-to-drag folder in Plan B layout: output/<creator>/<video_title>/pack/."""
    clean_creator = creator.strip()
    clean_tags = normalize_tags(tags)
    video_dir = resolve_video_archive_dir(output_root, media.title, clean_creator)
    pack_dir = video_dir / "pack"
    grids_out = pack_dir / "grids"
    if grids_out.exists():
        shutil.rmtree(grids_out)
    grids_out.mkdir(parents=True, exist_ok=True)

    for old_part in pack_dir.glob("part_*"):
        if old_part.is_dir():
            shutil.rmtree(old_part)
    manifest_path = pack_dir / "parts_manifest.json"
    if manifest_path.exists():
        manifest_path.unlink()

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
    user_prompt = build_user_prompt(
        media,
        style_focus,
        artifacts.scenes,
        artifacts.transcript,
        creator=clean_creator,
    )

    (pack_dir / "01_system_prompt.md").write_text(system_prompt, encoding="utf-8")
    (pack_dir / "02_user_prompt.md").write_text(user_prompt, encoding="utf-8")
    (pack_dir / "pack_meta.json").write_text(
        json.dumps(
            {
                "title": media.title,
                "creator": clean_creator,
                "tags": clean_tags,
                "style_focus": style_focus,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    batches = map_grids_to_batches(
        artifacts.scenes,
        artifacts.grid_paths,
        max_shots_per_batch=max_shots_per_batch,
    )
    parts_manifest: list[dict[str, object]] = []
    if len(batches) > 1:
        total_parts = len(batches)
        total_scenes = len(artifacts.scenes)
        for part_idx, (batch_scenes, batch_grids) in enumerate(batches, start=1):
            part_name = f"part_{part_idx:02d}"
            part_dir = pack_dir / part_name
            part_grids_dir = part_dir / "grids"
            part_grids_dir.mkdir(parents=True, exist_ok=True)
            for grid_path in batch_grids:
                shutil.copy2(grid_path, part_grids_dir / grid_path.name)
            if artifacts.audio_path and artifacts.audio_path.exists():
                shutil.copy2(artifacts.audio_path, part_dir / "audio.mp3")

            batch_start_ms = batch_scenes[0].start_ms
            batch_end_ms = batch_scenes[-1].end_ms
            part_transcript = _filter_transcript_for_range(
                artifacts.transcript, batch_start_ms, batch_end_ms
            )
            part_prompt = build_user_prompt(
                media,
                style_focus,
                batch_scenes,
                part_transcript,
                part_index=part_idx,
                total_parts=total_parts,
                total_scenes=total_scenes,
                creator=clean_creator,
            )
            (part_dir / "02_user_prompt.md").write_text(part_prompt, encoding="utf-8")
            parts_manifest.append(
                {
                    "part_index": part_idx,
                    "total_parts": total_parts,
                    "part_name": part_name,
                    "shot_start": batch_scenes[0].shot_id,
                    "shot_end": batch_scenes[-1].shot_id,
                    "shot_count": len(batch_scenes),
                    "grid_count": len(batch_grids),
                    "start_ms": batch_start_ms,
                    "end_ms": batch_end_ms,
                    "user_prompt_rel": f"{part_name}/02_user_prompt.md",
                }
            )
        manifest_path.write_text(
            json.dumps(parts_manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    if len(parts_manifest) > 1:
        guide = (
            f"=== Google AI Studio 网页版分段操作指引（共 {len(parts_manifest)} 段）===\n\n"
            f"检测到本视频共 {len(artifacts.scenes)} 个镜头，超过单批上限（{max_shots_per_batch} 镜），已自动拆分为 part_01 ~ part_{len(parts_manifest):02d}：\n"
            "1. 打开 https://aistudio.google.com ，选择模型 Gemini 2.5 Flash（或 Pro）。\n"
            "2. 将根目录 `01_system_prompt.md` 的全部内容复制到顶部 System Instructions 框中。\n"
            "3. 按顺序进入 `part_01/`、`part_02/` ...，将当前分片 `grids/` 中的拼图 + `audio.mp3` 拖入聊天框，并粘贴该分片内的 `02_user_prompt.md` 发送。\n"
            "4. 在 Web 工作台「3. 分镜报告」中依次粘贴各段 JSON 并点击「合并」，即可生成完整报告。\n"
        )
    else:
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
