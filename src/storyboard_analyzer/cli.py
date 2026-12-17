from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console

from .config import (
    DEFAULT_MAX_SHOTS_PER_BATCH,
    DEFAULT_MIN_SHOT_MS,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_TEMP_DIR,
    DeviceOption,
    SceneSensitivity,
    StyleFocus,
)
from .exporter import export_report, parse_report_from_text
from .ingestor import ingest_source
from .packer import build_system_prompt, create_prompt_pack
from .preprocessor import (
    PreprocessedArtifacts,
    build_storyboard_grids,
    detect_scenes,
    extract_compressed_audio,
    extract_transcript,
)

app = typer.Typer(
    name="storyboard",
    help="AI 镜头语言与分镜拆解工具（本地预处理打包 + Google AI Studio 网页版协作 + Obsidian 归档）",
    no_args_is_help=True,
)
console = Console()


@app.command()
def pack(
    source: str = typer.Option(..., "--source", "-s", help="本地视频路径或在线视频 URL（YouTube/B站）"),
    style_focus: StyleFocus = typer.Option(
        "explainer_doc",
        "--style",
        help="镜头语言偏重预设: explainer_doc | travel_vlog | talking_head | cinematic",
    ),
    output_dir: Path = typer.Option(DEFAULT_OUTPUT_DIR, "--output", "-o", help="拖放包输出目录"),
    temp_dir: Path = typer.Option(DEFAULT_TEMP_DIR, "--temp-dir", help="缓存工作区目录"),
    device: DeviceOption = typer.Option("auto", "--device", help="Whisper 设备: auto | mps | cuda | cpu"),
    whisper_model: str = typer.Option("small", "--whisper-model", help="Whisper 模型大小（如 base/small/medium）"),
    skip_whisper: bool = typer.Option(
        False, "--skip-whisper", help="跳过本地 Whisper 转录（仅保留 audio.mp3 给 Gemini 直接听取）"
    ),
    sensitivity: SceneSensitivity = typer.Option(
        "standard",
        "--sensitivity",
        help="切镜检测灵敏度: loose（宽松防过切）| standard（标准）| fine（精细抓口播跳切）",
    ),
    min_shot_ms: int = typer.Option(
        DEFAULT_MIN_SHOT_MS,
        "--min-shot-ms",
        min=0,
        help="最短镜头时长阈值（毫秒），短于该值的碎片镜头将自动合并到相邻镜头；0 表示不合并",
    ),
    max_shots_per_batch: int = typer.Option(
        DEFAULT_MAX_SHOTS_PER_BATCH,
        "--max-shots-per-batch",
        min=0,
        help="单批最大镜头数，超过时自动拆分 part_01/part_02... 分段打包；0 表示不分段",
    ),
    creator: str = typer.Option(
        "",
        "--creator",
        help="归属博主或分类名称（用于按 output/<博主>/<视频>/pack/ 归档；留空归入 未分类）",
    ),
    tags: str = typer.Option(
        "",
        "--tags",
        help="合集标签，多个标签用逗号分隔（如: 地理科普,地图动效）",
    ),
    no_cache: bool = typer.Option(False, "--no-cache", help="忽略本地缓存强制重新预处理"),
    cookies_from_browser: Optional[str] = typer.Option(
        None, "--cookies-from-browser", help="传给 yt-dlp 的浏览器名称（如 chrome / safari）"
    ),
    cookies_file: Optional[Path] = typer.Option(
        None, "--cookies", help="传给 yt-dlp 的 cookies.txt 路径"
    ),
) -> None:
    """预处理本地或在线视频，生成可直接拖入 Google AI Studio 网页版的 Prompt Pack。"""
    console.print(f"[bold cyan]1/4 接入视频源:[/bold cyan] {source}")
    media, cache = ingest_source(
        source=source,
        style_focus=style_focus,
        temp_root=temp_dir,
        no_cache=no_cache,
        cookies_from_browser=cookies_from_browser,
        cookies_file=cookies_file,
    )
    console.print(f"    标题: {media.title} | 时长: {media.duration_ms / 1000:.1f}s | Hash: {media.content_hash}")

    console.print(f"[bold cyan]2/4 切镜检测（灵敏度: {sensitivity}，最短镜头: {min_shot_ms}ms）与 3x3 故事板拼图...[/bold cyan]")
    scenes = detect_scenes(
        media.video_path,
        media.duration_ms,
        cache,
        sensitivity=sensitivity,
        min_duration_ms=min_shot_ms,
    )
    grid_paths = build_storyboard_grids(
        media.video_path,
        scenes,
        cache,
        sensitivity=sensitivity,
        min_duration_ms=min_shot_ms,
        max_shots_per_batch=max_shots_per_batch,
    )
    console.print(f"    检测到 {len(scenes)} 个镜头，生成 {len(grid_paths)} 张 3x3 拼图")

    console.print("[bold cyan]3/4 提取压缩音频与逐字稿...[/bold cyan]")
    audio_path = extract_compressed_audio(media.video_path, cache)
    transcript = extract_transcript(
        audio_path=audio_path,
        subtitle_path=media.subtitle_path,
        cache=cache,
        device=device,
        whisper_model=whisper_model,
        skip_whisper=skip_whisper,
        log_fn=lambda msg: console.print(f"    {msg}"),
    )

    console.print("[bold cyan]4/4 打包 Google AI Studio 拖放目录...[/bold cyan]")
    artifacts = PreprocessedArtifacts(
        scenes=scenes,
        grid_paths=grid_paths,
        transcript=transcript,
        audio_path=audio_path,
        shots_dir=cache.shots_dir,
    )
    pack_dir = create_prompt_pack(
        media,
        artifacts,
        style_focus,
        output_dir,
        max_shots_per_batch=max_shots_per_batch,
        creator=creator,
        tags=tags,
    )
    console.print(f"\n[bold green]完成！[/bold green]拖放包已生成至: [underline]{pack_dir}[/underline]")
    if (pack_dir / "parts_manifest.json").exists():
        console.print("[bold yellow]提示：[/bold yellow]镜头数超过单批上限，已自动分段生成 `part_01/`、`part_02/`... 子包。")
    console.print("请按包内 [bold]README_操作指引.txt[/bold] 拖入 Google AI Studio 网页版。")


@app.command()
def prompt(
    style_focus: StyleFocus = typer.Option(
        "explainer_doc",
        "--style",
        help="镜头语言偏重预设: explainer_doc | travel_vlog | talking_head | cinematic",
    ),
    output_file: Optional[Path] = typer.Option(
        None, "--output", "-o", help="可选：将 Prompt 保存到文件；省略则直接打印到终端"
    ),
) -> None:
    """导出标准 System Prompt（适合公开 YouTube 短视频直接贴链接到 AI Studio 网页版时使用）。"""
    text = build_system_prompt(style_focus)
    if output_file:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(text, encoding="utf-8")
        console.print(f"[bold green]已导出 System Prompt:[/bold green] {output_file}")
    else:
        console.print(text)


@app.command()
def render(
    input_file: Path = typer.Option(..., "--input", "-i", help="从 Google AI Studio 网页版保存的 JSON 文件路径"),
    output_dir: Path = typer.Option(DEFAULT_OUTPUT_DIR, "--output", "-o", help="Obsidian Markdown 与 JSON 输出目录"),
) -> None:
    """清洗并校验网页版 Gemini 输出的 JSON，渲染为 Obsidian Markdown 报告与标准 JSON。"""
    if not input_file.exists():
        console.print(f"[bold red]错误：输入文件不存在[/bold red] -> {input_file}")
        raise typer.Exit(code=1)

    raw_text = input_file.read_text(encoding="utf-8")
    try:
        report = parse_report_from_text(raw_text)
    except Exception as exc:
        console.print(f"[bold red]JSON 契约校验失败：[/bold red]{exc}")
        raise typer.Exit(code=1)

    coverage = report.timeline_coverage() * 100.0
    if coverage < 95.0:
        console.print(
            f"[bold yellow]警告：[/bold yellow]时序覆盖率为 {coverage:.1f}%（低于 95%），请检查是否有漏镜。"
        )

    md_path, json_path = export_report(report, output_dir)
    console.print(f"[bold green]渲染完成！[/bold green]（时序覆盖率: {coverage:.1f}%）")
    console.print(f"  Markdown 报告: {md_path}")
    console.print(f"  标准 JSON 数据: {json_path}")


@app.command()
def web(
    host: str = typer.Option("127.0.0.1", "--host", help="监听地址"),
    port: int = typer.Option(8000, "--port", "-p", help="监听端口"),
) -> None:
    """启动本地可视化 Web 工作台。"""
    import uvicorn

    console.print(f"[bold cyan]FrameMind Web 工作台已启动：[/bold cyan]http://{host}:{port}")
    uvicorn.run("storyboard_analyzer.web.server:app", host=host, port=port, reload=True)


if __name__ == "__main__":
    app()
