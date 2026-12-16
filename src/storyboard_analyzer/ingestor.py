from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .cache import TaskCache, compute_file_hash, compute_url_hash
from .config import StyleFocus, preferred_max_height

URL_PATTERN = re.compile(r"^https?://", re.IGNORECASE)


@dataclass
class IngestedMedia:
    source: str
    title: str
    video_path: Path
    duration_ms: int
    content_hash: str
    subtitle_path: Path | None = None
    is_online: bool = False


def is_url(source: str) -> bool:
    return bool(URL_PATTERN.match(source.strip()))


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    return cleaned[:80] or "untitled_video"


def probe_video_duration_ms(video_path: Path) -> int:
    """Use ffprobe to inspect video duration in milliseconds."""
    if not shutil.which("ffprobe"):
        raise RuntimeError("未检测到 ffprobe，请先安装 FFmpeg（macOS: brew install ffmpeg）")
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    duration_sec = float(data.get("format", {}).get("duration", 0.0))
    return int(round(duration_sec * 1000))


def _find_downloaded_subtitle(search_dir: Path) -> Path | None:
    for ext in ("*.srt", "*.vtt"):
        matches = sorted(search_dir.glob(ext))
        if matches:
            return matches[0]
    return None


def ingest_source(
    source: str,
    style_focus: StyleFocus,
    temp_root: Path,
    no_cache: bool = False,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
) -> tuple[IngestedMedia, TaskCache]:
    """Ingest a local video file or download an online video via yt-dlp."""
    if not is_url(source):
        video_path = Path(source).expanduser().resolve()
        if not video_path.exists() or not video_path.is_file():
            raise FileNotFoundError(f"本地视频文件不存在: {video_path}")
        content_hash = compute_file_hash(video_path)
        cache = TaskCache(temp_root, content_hash)
        if no_cache:
            cache.reset()
        duration_ms = probe_video_duration_ms(video_path)
        # Check for sidecar subtitle next to local video
        subtitle_path: Path | None = None
        for ext in (".srt", ".vtt"):
            candidate = video_path.with_suffix(ext)
            if candidate.exists():
                subtitle_path = candidate
                break
        media = IngestedMedia(
            source=str(video_path),
            title=video_path.stem,
            video_path=video_path,
            duration_ms=duration_ms,
            content_hash=content_hash,
            subtitle_path=subtitle_path,
            is_online=False,
        )
        return media, cache

    # Online video via yt-dlp
    max_height = preferred_max_height(style_focus)
    content_hash = compute_url_hash(source, max_height)
    cache = TaskCache(temp_root, content_hash)
    if no_cache:
        cache.reset()

    cached_video = cache.root / "source.mp4"
    if cache.is_done("ingested") and cached_video.exists():
        meta = cache.get("ingested")
        sub_path = _find_downloaded_subtitle(cache.root)
        return (
            IngestedMedia(
                source=source,
                title=meta.get("title", "online_video"),
                video_path=cached_video,
                duration_ms=meta.get("duration_ms", probe_video_duration_ms(cached_video)),
                content_hash=content_hash,
                subtitle_path=sub_path,
                is_online=True,
            ),
            cache,
        )

    try:
        import yt_dlp  # type: ignore
    except ImportError as exc:
        raise RuntimeError("缺少 yt-dlp 依赖，请先安装: pip install yt-dlp") from exc

    base_opts: dict = {
        "outtmpl": str(cache.root / "source.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
    }
    if cookies_from_browser:
        base_opts["cookiesfrombrowser"] = (cookies_from_browser,)
    if cookies_file:
        base_opts["cookiefile"] = str(cookies_file)

    # Step 1: Download video stream cleanly (never fail because of subtitle HTTP 429)
    video_opts = {
        **base_opts,
        "format": f"bestvideo[height<={max_height}][ext=mp4]+bestaudio[ext=m4a]/best[height<={max_height}]/best",
        "merge_output_format": "mp4",
    }
    with yt_dlp.YoutubeDL(video_opts) as ydl:
        info = ydl.extract_info(source, download=True)
        title = sanitize_filename(info.get("title") or "online_video")

    # Step 2: Best-effort subtitle download (ignore 429 / missing subtitle errors)
    sub_opts = {
        **base_opts,
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": ["zh-Hans", "zh-CN", "zh", "en"],
        "subtitlesformat": "srt/vtt/best",
        "ignoreerrors": True,
    }
    try:
        with yt_dlp.YoutubeDL(sub_opts) as ydl:
            ydl.extract_info(source, download=True)
    except Exception:
        pass

    # Locate downloaded video file
    video_path = cached_video
    if not video_path.exists():
        candidates = [
            p
            for p in cache.root.iterdir()
            if p.stem == "source" and p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"}
        ]
        if not candidates:
            raise RuntimeError("yt-dlp 下载完成但未找到视频文件")
        video_path = candidates[0]

    duration_ms = probe_video_duration_ms(video_path)
    subtitle_path = _find_downloaded_subtitle(cache.root)
    cache.mark_done("ingested", {"title": title, "duration_ms": duration_ms})

    return (
        IngestedMedia(
            source=source,
            title=title,
            video_path=video_path,
            duration_ms=duration_ms,
            content_hash=content_hash,
            subtitle_path=subtitle_path,
            is_online=True,
        ),
        cache,
    )
