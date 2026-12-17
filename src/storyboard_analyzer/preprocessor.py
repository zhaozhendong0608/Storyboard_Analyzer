from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
from PIL import Image, ImageDraw, ImageFont

from .cache import TaskCache
from .config import (
    DEFAULT_MAX_SHOTS_PER_BATCH,
    DEFAULT_MIN_SHOT_MS,
    DeviceOption,
    SceneSensitivity,
    resolve_scene_threshold,
    resolve_whisper_device,
)
from .schemas import SceneSegment, TranscriptSegment, format_ms


TILE_W = 640
TILE_H = 360
GRID_COLS = 3
GRID_ROWS = 3
TILES_PER_GRID = GRID_COLS * GRID_ROWS


@dataclass
class PreprocessedArtifacts:
    scenes: list[SceneSegment]
    grid_paths: list[Path]
    transcript: list[TranscriptSegment]
    audio_path: Path | None
    shots_dir: Path | None = None


def _detect_boundary_transition(cap: cv2.VideoCapture, boundary_ms: int, fps: float) -> str:
    """Check brightness around a cut boundary (±2 frames) to catch white flash / black fade."""
    if fps <= 0:
        return "Cut"
    center_frame = int(round((boundary_ms / 1000.0) * fps))
    brightness_values: list[float] = []
    for offset in (-2, -1, 0, 1, 2):
        idx = max(0, center_frame + offset)
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        brightness_values.append(float(gray.mean()))
    if not brightness_values:
        return "Cut"
    if max(brightness_values) > 235.0:
        return "Dip to White"
    if min(brightness_values) < 15.0:
        return "Fade from Black"
    return "Cut"


def merge_short_scenes(
    segments: list[SceneSegment],
    min_duration_ms: int = DEFAULT_MIN_SHOT_MS,
) -> list[SceneSegment]:
    """Merge fragmented scenes shorter than min_duration_ms into neighboring scenes."""
    if min_duration_ms <= 0 or len(segments) <= 1:
        return [
            seg.model_copy(update={"shot_id": idx})
            for idx, seg in enumerate(segments, start=1)
        ]

    merged: list[SceneSegment] = []
    pending_first: SceneSegment | None = None

    for seg in segments:
        if pending_first is not None:
            combined = SceneSegment(
                shot_id=1,
                start_ms=pending_first.start_ms,
                end_ms=max(pending_first.end_ms, seg.end_ms),
                transition_hint=pending_first.transition_hint,
            )
            if (combined.end_ms - combined.start_ms) < min_duration_ms:
                pending_first = combined
            else:
                merged.append(combined)
                pending_first = None
            continue

        dur = seg.end_ms - seg.start_ms
        if dur < min_duration_ms:
            if merged:
                prev = merged[-1]
                merged[-1] = prev.model_copy(update={"end_ms": max(prev.end_ms, seg.end_ms)})
            else:
                pending_first = seg
        else:
            merged.append(seg)

    if pending_first is not None:
        merged.append(pending_first)

    return [
        seg.model_copy(update={"shot_id": idx})
        for idx, seg in enumerate(merged, start=1)
    ]


def detect_scenes(
    video_path: Path,
    duration_ms: int,
    cache: TaskCache,
    sensitivity: SceneSensitivity = "standard",
    min_duration_ms: int = DEFAULT_MIN_SHOT_MS,
) -> list[SceneSegment]:
    """Detect scene cuts via PySceneDetect AdaptiveDetector + boundary brightness check."""
    if (
        cache.is_done("scenes")
        and cache.get("scenes_sensitivity", "standard") == sensitivity
        and cache.get("scenes_min_duration_ms") == min_duration_ms
        and cache.scenes_path.exists()
    ):
        raw = json.loads(cache.scenes_path.read_text(encoding="utf-8"))
        return [SceneSegment.model_validate(item) for item in raw]

    from scenedetect import AdaptiveDetector, detect  # type: ignore

    threshold = resolve_scene_threshold(sensitivity)
    scene_list = detect(str(video_path), AdaptiveDetector(adaptive_threshold=threshold))

    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0

    segments: list[SceneSegment] = []
    if not scene_list:
        # Fallback: single scene covering entire video
        segments.append(
            SceneSegment(shot_id=1, start_ms=0, end_ms=duration_ms, transition_hint="Cut")
        )
    else:
        for idx, (start_tc, end_tc) in enumerate(scene_list, start=1):
            start_ms = int(round(start_tc.get_seconds() * 1000))
            end_ms = int(round(end_tc.get_seconds() * 1000))
            hint = "Cut" if idx == 1 else _detect_boundary_transition(cap, start_ms, fps)
            segments.append(
                SceneSegment(
                    shot_id=idx,
                    start_ms=start_ms,
                    end_ms=max(start_ms, end_ms),
                    transition_hint=hint,
                )
            )
    cap.release()

    segments = merge_short_scenes(segments, min_duration_ms=min_duration_ms)

    cache.scenes_path.write_text(
        json.dumps([s.model_dump() for s in segments], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    cache.mark_done("scenes", len(segments))
    cache.mark_done("scenes_sensitivity", sensitivity)
    cache.mark_done("scenes_min_duration_ms", min_duration_ms)
    return segments


def _load_watermark_font(size: int = 24) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/SFNSMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _fit_frame_to_tile(
    frame_img: Image.Image,
    target_w: int = TILE_W,
    target_h: int = TILE_H,
    bg_color: tuple[int, int, int] = (18, 18, 18),
) -> Image.Image:
    """Resize a video frame preserving aspect ratio and pad with letterbox/pillarbox bars."""
    src_w, src_h = frame_img.size
    if src_w <= 0 or src_h <= 0:
        return Image.new("RGB", (target_w, target_h), bg_color)
    scale = min(target_w / src_w, target_h / src_h)
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))
    resized = frame_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    if new_w == target_w and new_h == target_h:
        return resized
    tile = Image.new("RGB", (target_w, target_h), bg_color)
    offset_x = (target_w - new_w) // 2
    offset_y = (target_h - new_h) // 2
    tile.paste(resized, (offset_x, offset_y))
    return tile


def split_scene_batches(
    scenes: list[SceneSegment],
    max_shots_per_batch: int = DEFAULT_MAX_SHOTS_PER_BATCH,
) -> list[list[SceneSegment]]:
    """Split scenes into contiguous batches when scene count exceeds max_shots_per_batch."""
    if not scenes:
        return []
    if max_shots_per_batch <= 0 or len(scenes) <= max_shots_per_batch:
        return [scenes]
    return [
        scenes[i : i + max_shots_per_batch]
        for i in range(0, len(scenes), max_shots_per_batch)
    ]


def _build_batch_samples(scenes: list[SceneSegment]) -> list[tuple[int, int, str]]:
    """Build (shot_id, sample_ms, tag) sampling schedule for a list of scenes.

    Sampling strategy:
    - <= 2.5s: single anti-ghosting frame
    - 2.5s ~ 5.0s: start (+0.3s) + end (-0.3s)
    - > 5.0s: start (+0.3s) + mid + end (-0.3s)
    """
    samples: list[tuple[int, int, str]] = []
    for scene in scenes:
        dur = scene.end_ms - scene.start_ms
        if dur <= 600:
            first_ms = scene.start_ms + dur // 2
            samples.append((scene.shot_id, first_ms, ""))
            continue

        start_ms = scene.start_ms + 300
        samples.append((scene.shot_id, start_ms, ""))

        if dur > 5000:
            mid_ms = scene.start_ms + dur // 2
            end_ms = max(mid_ms, scene.end_ms - 300)
            samples.append((scene.shot_id, mid_ms, "mid"))
            samples.append((scene.shot_id, end_ms, "end"))
        elif dur > 2500:
            end_ms = max(start_ms, scene.end_ms - 300)
            samples.append((scene.shot_id, end_ms, "end"))
    return samples


def map_grids_to_batches(
    scenes: list[SceneSegment],
    grid_paths: list[Path],
    max_shots_per_batch: int = DEFAULT_MAX_SHOTS_PER_BATCH,
) -> list[tuple[list[SceneSegment], list[Path]]]:
    """Pair each scene batch with its corresponding non-overlapping grid image paths."""
    batches = split_scene_batches(scenes, max_shots_per_batch)
    result: list[tuple[list[SceneSegment], list[Path]]] = []
    cursor = 0
    for batch_scenes in batches:
        sample_count = len(_build_batch_samples(batch_scenes))
        grid_count = (sample_count + TILES_PER_GRID - 1) // TILES_PER_GRID if sample_count > 0 else 0
        result.append((batch_scenes, grid_paths[cursor : cursor + grid_count]))
        cursor += grid_count
    return result


def build_storyboard_grids(
    video_path: Path,
    scenes: list[SceneSegment],
    cache: TaskCache,
    sensitivity: SceneSensitivity = "standard",
    min_duration_ms: int = DEFAULT_MIN_SHOT_MS,
    max_shots_per_batch: int = DEFAULT_MAX_SHOTS_PER_BATCH,
) -> list[Path]:
    """Sample anti-ghosting keyframes (offset +0.3s, plus midpoint for >5s shots) into 3x3 grids."""
    if (
        cache.is_done("grids")
        and cache.get("grids_sensitivity", "standard") == sensitivity
        and cache.get("grids_min_duration_ms") == min_duration_ms
        and cache.get("grids_max_shots_per_batch") == max_shots_per_batch
        and cache.get("grids_sampling_version") == 2
        and cache.grids_dir.exists()
    ):
        existing = sorted(cache.grids_dir.glob("grid_*.jpg"))
        if existing:
            return existing

    if cache.grids_dir.exists():
        shutil.rmtree(cache.grids_dir)
    cache.grids_dir.mkdir(parents=True, exist_ok=True)
    if cache.shots_dir.exists():
        shutil.rmtree(cache.shots_dir)
    cache.shots_dir.mkdir(parents=True, exist_ok=True)

    # Chunk samples per scene batch so no 3x3 grid straddles two packing batches.
    grid_chunks: list[list[tuple[int, int, str]]] = []
    for batch_scenes in split_scene_batches(scenes, max_shots_per_batch):
        batch_samples = _build_batch_samples(batch_scenes)
        for offset in range(0, len(batch_samples), TILES_PER_GRID):
            grid_chunks.append(batch_samples[offset : offset + TILES_PER_GRID])

    cap = cv2.VideoCapture(str(video_path))
    font = _load_watermark_font(22)
    grid_paths: list[Path] = []

    for grid_num, batch in enumerate(grid_chunks, start=1):
        canvas = Image.new("RGB", (TILE_W * GRID_COLS, TILE_H * GRID_ROWS), (18, 18, 18))
        draw = ImageDraw.Draw(canvas)

        for tile_pos, (shot_id, sample_ms, tag) in enumerate(batch):
            cap.set(cv2.CAP_PROP_POS_MSEC, float(sample_ms))
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            tile = _fit_frame_to_tile(Image.fromarray(rgb), TILE_W, TILE_H)
            if not tag:
                thumb = tile.resize((TILE_W // 2, TILE_H // 2), Image.Resampling.LANCZOS)
                thumb.save(cache.shots_dir / f"shot_{shot_id:03d}.jpg", format="JPEG", quality=80)

            col = tile_pos % GRID_COLS
            row = tile_pos // GRID_COLS
            x0, y0 = col * TILE_W, row * TILE_H
            canvas.paste(tile, (x0, y0))

            suffix = f" ({tag})" if tag else ""
            label = f"#{shot_id:03d} {format_ms(sample_ms)}{suffix}"
            bbox = draw.textbbox((0, 0), label, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            draw.rectangle([x0 + 8, y0 + 8, x0 + 22 + tw, y0 + 18 + th], fill=(0, 0, 0))
            draw.text((x0 + 15, y0 + 12), label, fill=(255, 255, 255), font=font)

        out_path = cache.grids_dir / f"grid_{grid_num:03d}.jpg"
        canvas.save(out_path, format="JPEG", quality=85)
        grid_paths.append(out_path)

    cap.release()
    cache.mark_done("grids", len(grid_paths))
    cache.mark_done("grids_sensitivity", sensitivity)
    cache.mark_done("grids_min_duration_ms", min_duration_ms)
    cache.mark_done("grids_max_shots_per_batch", max_shots_per_batch)
    cache.mark_done("grids_sampling_version", 2)
    return grid_paths


def extract_compressed_audio(video_path: Path, cache: TaskCache) -> Path | None:
    """Extract lightweight 16kHz mono MP3 audio for native Gemini audio understanding."""
    if cache.is_done("audio") and cache.audio_path.exists():
        return cache.audio_path
    if not shutil.which("ffmpeg"):
        raise RuntimeError("未检测到 ffmpeg，请先安装 FFmpeg（macOS: brew install ffmpeg）")

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "32k",
        str(cache.audio_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not cache.audio_path.exists():
        # Video may have no audio track
        return None
    cache.mark_done("audio", True)
    return cache.audio_path


_SRT_TIME_RE = re.compile(
    r"(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{3})"
)


def _hms_to_ms(h: str | None, m: str, s: str, ms: str) -> int:
    hours = int(h) if h else 0
    return ((hours * 3600 + int(m) * 60 + int(s)) * 1000) + int(ms)


def parse_subtitle_file(subtitle_path: Path) -> list[TranscriptSegment]:
    """Parse SRT or VTT subtitle file into millisecond TranscriptSegments."""
    text = subtitle_path.read_text(encoding="utf-8", errors="ignore")
    blocks = re.split(r"\r?\n\r?\n", text.strip())
    segments: list[TranscriptSegment] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        match = None
        time_line_idx = -1
        for idx, ln in enumerate(lines):
            m = _SRT_TIME_RE.search(ln)
            if m:
                match = m
                time_line_idx = idx
                break
        if not match:
            continue
        start_ms = _hms_to_ms(match.group(1), match.group(2), match.group(3), match.group(4))
        end_ms = _hms_to_ms(match.group(5), match.group(6), match.group(7), match.group(8))
        content = " ".join(lines[time_line_idx + 1 :])
        # Strip HTML/VTT tags
        content = re.sub(r"<[^>]+>", "", content).strip()
        if content:
            segments.append(TranscriptSegment(start_ms=start_ms, end_ms=end_ms, text=content))
    return segments


def extract_transcript(
    audio_path: Path | None,
    subtitle_path: Path | None,
    cache: TaskCache,
    device: DeviceOption = "auto",
    whisper_model: str = "small",
    skip_whisper: bool = False,
    log_fn: Callable[[str], None] | None = None,
) -> list[TranscriptSegment]:
    """Load existing subtitle or transcribe audio locally with faster-whisper / mlx-whisper."""
    if cache.is_done("transcript") and cache.transcript_path.exists():
        raw = json.loads(cache.transcript_path.read_text(encoding="utf-8"))
        return [TranscriptSegment.model_validate(item) for item in raw]

    segments: list[TranscriptSegment] = []
    if subtitle_path and subtitle_path.exists():
        if log_fn:
            log_fn(f"[SUBTITLE] 使用已有字幕文件: {subtitle_path.name}")
        segments = parse_subtitle_file(subtitle_path)
    elif skip_whisper or audio_path is None:
        if log_fn:
            log_fn("[SUBTITLE] 跳过本地语音转录（将由网页版 Gemini 直接听取音频）")
        segments = []
    else:
        resolution = resolve_whisper_device(device)
        if log_fn:
            log_fn(resolution.format_log())

        if resolution.backend.startswith("mlx-whisper"):
            import mlx_whisper  # type: ignore

            result = mlx_whisper.transcribe(
                str(audio_path),
                path_or_hf_repo=f"mlx-community/whisper-{whisper_model}-mlx",
            )
            for seg in result.get("segments", []):
                txt = str(seg.get("text", "")).strip()
                if txt:
                    segments.append(
                        TranscriptSegment(
                            start_ms=int(round(float(seg["start"]) * 1000)),
                            end_ms=int(round(float(seg["end"]) * 1000)),
                            text=txt,
                        )
                    )
        else:
            try:
                from faster_whisper import WhisperModel  # type: ignore
            except ImportError:
                if log_fn:
                    log_fn(
                        "[WARN] 未安装 faster-whisper，跳过本地转文字（仍会保留 audio.mp3 供 Gemini 原生听取）。"
                        "如需本地转录请安装: pip install 'storyboard-analyzer[whisper]'"
                    )
                segments = []
            else:
                compute_type = "float16" if resolution.active == "cuda" else "int8"
                model = WhisperModel(
                    whisper_model, device=resolution.active, compute_type=compute_type
                )
                fw_segments, _ = model.transcribe(str(audio_path), vad_filter=True)
                for seg in fw_segments:
                    txt = seg.text.strip()
                    if txt:
                        segments.append(
                            TranscriptSegment(
                                start_ms=int(round(seg.start * 1000)),
                                end_ms=int(round(seg.end * 1000)),
                                text=txt,
                            )
                        )

    cache.transcript_path.write_text(
        json.dumps([s.model_dump() for s in segments], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    cache.mark_done("transcript", len(segments))
    return segments
