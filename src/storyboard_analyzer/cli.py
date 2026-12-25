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


@app.command("init-admin")
def init_admin(
    username: str = typer.Option(..., "--username", "-u", prompt="管理员用户名 (3~24位字母数字下划线)"),
    nickname: str = typer.Option("运营管理员", "--nickname", "-n", help="展示昵称"),
    password: str = typer.Option(..., "--password", "-p", prompt=True, hide_input=True, confirmation_prompt=True),
    db_path: Optional[Path] = typer.Option(None, "--db", help="指定 SQLite 数据库路径（默认 output/_data/framemind.db）"),
) -> None:
    """在本地或受信任运维环境安全创建运营管理员账户（禁止使用固定密码或公开接口创建）。"""
    import os
    from .user_store import UserStore

    resolved = db_path or Path(os.environ.get("FRAMEMIND_USER_DB", "") or (DEFAULT_OUTPUT_DIR / "_data" / "framemind.db"))
    store = UserStore(resolved)
    try:
        user, _token, recovery_code = store.register_user(
            username=username,
            password=password,
            nickname=nickname,
            agreed_terms=True,
            source="CLI安全初始化",
            role="admin",
        )
    except Exception as exc:
        console.print(f"[bold red]创建管理员失败：[/bold red]{exc}")
        raise typer.Exit(code=1)

    console.print(f"[bold green]管理员账户创建成功！[/bold green] 用户名: {user['username']} | 角色: admin")
    console.print(f"[bold yellow]一次性恢复码（仅展示一次，请妥善离线保存）：[/bold yellow]{recovery_code}")
    console.print(f"数据库路径: {store.db_path}")


@app.command("migrate-legacy")
def migrate_legacy(
    output_dir: Path = typer.Option(DEFAULT_OUTPUT_DIR, "--output", "-o", help="历史项目输出目录"),
    db_path: Optional[Path] = typer.Option(None, "--db", help="SQLite 数据库路径"),
    assign_to: Optional[str] = typer.Option(None, "--assign-to", help="可选：显式将指定历史资源归属给某个已存在用户名（不填则仅盘点隔离）"),
) -> None:
    """盘点并安全隔离历史未归属数据（严禁自动归属给首个新注册用户）。"""
    import os
    from .user_store import UserStore

    resolved = db_path or Path(os.environ.get("FRAMEMIND_USER_DB", "") or (output_dir / "_data" / "framemind.db"))
    store = UserStore(resolved)
    drama_dir = output_dir / "_drama_projects"
    drama_ids = [d.name for d in sorted(drama_dir.iterdir()) if d.is_dir()] if drama_dir.is_dir() else []
    unassigned_drama = [pid for pid in drama_ids if store.get_resource_owner("drama_project", pid) is None]

    console.print(f"[bold cyan]历史数据盘点报告[/bold cyan] (数据库: {store.db_path})")
    console.print(f"  剧情项目总数: {len(drama_ids)} | 未归属(已隔离): {len(unassigned_drama)}")
    if assign_to:
        users = store.list_ops_users(q=assign_to, limit=5)["items"]
        target = next((u for u in users if u["username"] == assign_to.strip().lower()), None)
        if not target:
            console.print(f"[bold red]未找到目标用户：{assign_to}[/bold red]")
            raise typer.Exit(code=1)
        for pid in unassigned_drama:
            store.claim_resource("drama_project", pid, target["id"])
        console.print(f"[bold green]已将 {len(unassigned_drama)} 个历史剧情项目显式归属给 {target['username']}。[/bold green]")
    else:
        console.print("[dim]提示：未归属的历史数据已保持隔离，不会被新注册用户自动认领。如需显式归属，请传入 --assign-to <username>。[/dim]")


if __name__ == "__main__":
    app()
