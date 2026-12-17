from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from ..config import DEFAULT_OUTPUT_DIR, DEFAULT_TEMP_DIR, SceneSensitivity, StyleFocus
from ..exporter import (
    build_continuation_prompt,
    export_report,
    merge_report_continuation,
    parse_report_from_text,
)
from ..ingestor import ingest_source
from ..packer import create_prompt_pack
from ..preprocessor import (
    PreprocessedArtifacts,
    build_storyboard_grids,
    detect_scenes,
    extract_compressed_audio,
    extract_transcript,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
OUTPUT_ROOT = DEFAULT_OUTPUT_DIR.resolve()
TEMP_ROOT = DEFAULT_TEMP_DIR.resolve()
UPLOADS_DIR = TEMP_ROOT / "uploads"
SETTINGS_FILE = Path("./.framemind_settings.json").resolve()


def _load_settings() -> dict[str, Any]:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_settings(data: dict[str, Any]) -> None:
    SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


_ENV_API_KEY_NAMES = ("FRAMEMIND_LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY")


def _resolve_llm_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    """Return (raw_api_key, source) where source is 'settings', 'env', or ''."""
    s = settings if settings is not None else _load_settings()
    saved = str(s.get("llm_api_key", "") or "").strip()
    if saved:
        return saved, "settings"
    for env_name in _ENV_API_KEY_NAMES:
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, "env"
    return "", ""


def _mask_api_key(key: str) -> str:
    """Mask an API key for safe display, e.g. 'sk-****1234'."""
    key = key.strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:3]}****{key[-4:]}"


def _format_bytes(num_bytes: int) -> str:
    """Format byte count into human-readable string (e.g. '128.4 MB')."""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"


def _get_dir_stats(root: Path) -> tuple[int, int]:
    """Return (total_bytes, file_count) for all files under root."""
    if not root.exists():
        return 0, 0
    total_bytes = 0
    file_count = 0
    for item in root.rglob("*"):
        if item.is_file():
            try:
                total_bytes += item.stat().st_size
                file_count += 1
            except OSError:
                continue
    return total_bytes, file_count

app = FastAPI(title="FrameMind — Storyboard Analyzer", version="0.1.0")

# In-memory background task registry
_TASKS: dict[str, dict[str, Any]] = {}
_TASKS_LOCK = threading.Lock()


def _update_task(task_id: str, **kwargs: Any) -> None:
    with _TASKS_LOCK:
        if task_id in _TASKS:
            _TASKS[task_id].update(kwargs)


def _run_pack_job(
    task_id: str,
    source: str,
    style_focus: StyleFocus,
    skip_whisper: bool,
    cookies_from_browser: str | None,
    scene_sensitivity: SceneSensitivity = "standard",
) -> None:
    try:
        _update_task(task_id, status="running", step=1, message="正在接入视频源...")
        media, cache = ingest_source(
            source=source,
            style_focus=style_focus,
            temp_root=TEMP_ROOT,
            cookies_from_browser=cookies_from_browser or None,
        )
        _update_task(
            task_id,
            step=2,
            message=f"正在切镜检测（{scene_sensitivity}）与生成 3x3 故事板拼图（{media.title}）...",
        )
        scenes = detect_scenes(
            media.video_path, media.duration_ms, cache, sensitivity=scene_sensitivity
        )
        grid_paths = build_storyboard_grids(
            media.video_path, scenes, cache, sensitivity=scene_sensitivity
        )

        _update_task(
            task_id,
            step=3,
            message=f"已检测到 {len(scenes)} 个镜头，正在提取压缩音频与逐字稿...",
        )
        audio_path = extract_compressed_audio(media.video_path, cache)
        transcript = extract_transcript(
            audio_path=audio_path,
            subtitle_path=media.subtitle_path,
            cache=cache,
            skip_whisper=skip_whisper,
        )

        _update_task(task_id, step=4, message="正在打包 Google AI Studio 协作素材...")
        artifacts = PreprocessedArtifacts(
            scenes=scenes,
            grid_paths=grid_paths,
            transcript=transcript,
            audio_path=audio_path,
            shots_dir=cache.shots_dir,
        )
        pack_dir = create_prompt_pack(media, artifacts, style_focus, OUTPUT_ROOT)
        _update_task(
            task_id,
            status="done",
            step=4,
            message="预处理完成",
            pack_name=pack_dir.name,
            total_scenes=len(scenes),
            total_grids=len(grid_paths),
        )
    except Exception as exc:
        _update_task(task_id, status="error", message=str(exc))


class PackUrlRequest(BaseModel):
    source: str
    style_focus: StyleFocus = "explainer_doc"
    skip_whisper: bool = False
    scene_sensitivity: SceneSensitivity = "standard"
    cookies_from_browser: str | None = None


class RenderRequest(BaseModel):
    raw_text: str
    output_dir: str | None = None
    pack_name: str | None = None


class MergeRenderRequest(BaseModel):
    base_report: dict[str, Any]
    continuation_text: str
    output_dir: str | None = None
    pack_name: str | None = None


class SettingsRequest(BaseModel):
    obsidian_dir: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None


class ExportObsidianRequest(BaseModel):
    report: dict[str, Any]
    obsidian_dir: str | None = None


class DistillRequest(BaseModel):
    report_filenames: list[str]
    mode: str = "creator_playbook"  # single_review | creator_playbook | cross_fusion
    creator_name: str = ""
    custom_instruction: str = ""


class ExportMarkdownRequest(BaseModel):
    title: str
    markdown_content: str
    obsidian_dir: str | None = None


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_path = STATIC_DIR / "index.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/guide", response_class=HTMLResponse)
def guide() -> HTMLResponse:
    html_path = STATIC_DIR / "guide.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.post("/api/pack/source")
def start_pack_source(req: PackUrlRequest) -> dict[str, Any]:
    if not req.source.strip():
        raise HTTPException(status_code=400, detail="请输入本地视频路径或在线视频链接")
    task_id = uuid.uuid4().hex[:12]
    with _TASKS_LOCK:
        _TASKS[task_id] = {
            "task_id": task_id,
            "status": "queued",
            "step": 0,
            "message": "任务已创建",
        }
    t = threading.Thread(
        target=_run_pack_job,
        args=(
            task_id,
            req.source.strip(),
            req.style_focus,
            req.skip_whisper,
            req.cookies_from_browser,
            req.scene_sensitivity,
        ),
        daemon=True,
    )
    t.start()
    return {"task_id": task_id}


@app.post("/api/pack/upload")
async def start_pack_upload(
    file: UploadFile = File(...),
    style_focus: StyleFocus = Form("explainer_doc"),
    skip_whisper: bool = Form(False),
    scene_sensitivity: SceneSensitivity = Form("standard"),
) -> dict[str, Any]:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "upload.mp4").name
    dest = UPLOADS_DIR / safe_name
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    task_id = uuid.uuid4().hex[:12]
    with _TASKS_LOCK:
        _TASKS[task_id] = {
            "task_id": task_id,
            "status": "queued",
            "step": 0,
            "message": "文件已上传，准备开始预处理...",
        }
    t = threading.Thread(
        target=_run_pack_job,
        args=(task_id, str(dest), style_focus, skip_whisper, None, scene_sensitivity),
        daemon=True,
    )
    t.start()
    return {"task_id": task_id}


@app.get("/api/tasks/{task_id}")
def get_task_status(task_id: str) -> dict[str, Any]:
    with _TASKS_LOCK:
        task = _TASKS.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@app.get("/api/packs")
def list_packs() -> list[dict[str, Any]]:
    if not OUTPUT_ROOT.exists():
        return []
    items: list[dict[str, Any]] = []
    for p in sorted(OUTPUT_ROOT.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_dir() and p.name.endswith("_pack"):
            grids = sorted((p / "grids").glob("*.jpg")) if (p / "grids").exists() else []
            items.append(
                {
                    "name": p.name,
                    "title": p.name[:-5],
                    "grid_count": len(grids),
                    "has_audio": (p / "audio.mp3").exists(),
                    "has_raw_result": (p / "raw_result.json").exists(),
                }
            )
    return items


def _resolve_pack_dir(pack_name: str) -> Path:
    pack_dir = (OUTPUT_ROOT / pack_name).resolve()
    if not pack_dir.is_relative_to(OUTPUT_ROOT) or not pack_dir.is_dir():
        raise HTTPException(status_code=404, detail="素材包不存在")
    return pack_dir


@app.get("/api/packs/{pack_name}")
def get_pack_detail(pack_name: str) -> dict[str, Any]:
    pack_dir = _resolve_pack_dir(pack_name)
    grids_dir = pack_dir / "grids"
    grid_urls = (
        [f"/api/packs/{pack_name}/files/grids/{g.name}" for g in sorted(grids_dir.glob("*.jpg"))]
        if grids_dir.exists()
        else []
    )
    sys_prompt = (
        (pack_dir / "01_system_prompt.md").read_text(encoding="utf-8")
        if (pack_dir / "01_system_prompt.md").exists()
        else ""
    )
    user_prompt = (
        (pack_dir / "02_user_prompt.md").read_text(encoding="utf-8")
        if (pack_dir / "02_user_prompt.md").exists()
        else ""
    )
    raw_result = (
        (pack_dir / "raw_result.json").read_text(encoding="utf-8")
        if (pack_dir / "raw_result.json").exists()
        else ""
    )
    parts: list[dict[str, Any]] = []
    manifest_path = pack_dir / "parts_manifest.json"
    if manifest_path.exists():
        try:
            raw_parts = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(raw_parts, list):
                for item in raw_parts:
                    if not isinstance(item, dict):
                        continue
                    rel = str(item.get("user_prompt_rel", ""))
                    p_file = (pack_dir / rel).resolve() if rel else None
                    p_text = (
                        p_file.read_text(encoding="utf-8")
                        if p_file and p_file.is_relative_to(pack_dir) and p_file.is_file()
                        else ""
                    )
                    parts.append({**item, "user_prompt": p_text})
        except Exception:
            parts = []
    return {
        "name": pack_name,
        "title": pack_name[:-5] if pack_name.endswith("_pack") else pack_name,
        "local_path": str(pack_dir),
        "grids": grid_urls,
        "audio_url": f"/api/packs/{pack_name}/files/audio.mp3"
        if (pack_dir / "audio.mp3").exists()
        else None,
        "system_prompt": sys_prompt,
        "user_prompt": user_prompt,
        "raw_result": raw_result,
        "parts": parts,
    }


@app.get("/api/packs/{pack_name}/files/{rel_path:path}")
def serve_pack_file(pack_name: str, rel_path: str) -> FileResponse:
    pack_dir = _resolve_pack_dir(pack_name)
    target = (pack_dir / rel_path).resolve()
    if not target.is_relative_to(pack_dir) or not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(target)


@app.post("/api/packs/{pack_name}/open-folder")
def open_pack_folder(pack_name: str) -> dict[str, str]:
    pack_dir = _resolve_pack_dir(pack_name)
    system = platform.system()
    if system == "Darwin":
        subprocess.Popen(["open", str(pack_dir)])
    elif system == "Windows":
        subprocess.Popen(["explorer", str(pack_dir)])
    else:
        subprocess.Popen(["xdg-open", str(pack_dir)])
    return {"status": "opened", "path": str(pack_dir)}


def _continuation_meta(report: Any) -> dict[str, Any]:
    coverage_pct = round(report.timeline_coverage() * 100.0, 1)
    needs_continuation = coverage_pct < 90.0
    return {
        "coverage_pct": coverage_pct,
        "needs_continuation": needs_continuation,
        "continuation_prompt": build_continuation_prompt(report) if needs_continuation else "",
    }


def _save_raw_result_to_pack(
    report: Any, raw_text: str, pack_name: str | None = None
) -> str:
    from ..ingestor import sanitize_filename

    pack_dir: Path | None = None
    if pack_name:
        candidate = (OUTPUT_ROOT / pack_name).resolve()
        if candidate.is_relative_to(OUTPUT_ROOT) and candidate.is_dir():
            pack_dir = candidate
    if pack_dir is None:
        by_title = OUTPUT_ROOT / f"{sanitize_filename(report.metadata.title)}_pack"
        if by_title.is_dir():
            pack_dir = by_title
    if pack_dir is not None:
        raw_file = pack_dir / "raw_result.json"
        raw_file.write_text(raw_text, encoding="utf-8")
        return str(raw_file)
    return ""


def _find_shots_dir_for_report(report: Any, pack_name: str | None = None) -> Path | None:
    from ..ingestor import sanitize_filename

    candidates: list[Path] = []
    if pack_name:
        p = (OUTPUT_ROOT / pack_name).resolve()
        if p.is_relative_to(OUTPUT_ROOT):
            candidates.append(p / "shots")
    candidates.append(OUTPUT_ROOT / f"{sanitize_filename(report.metadata.title)}_pack" / "shots")
    for c in candidates:
        if c.is_dir():
            return c
    return None


@app.post("/api/render")
def render_json_report(req: RenderRequest) -> dict[str, Any]:
    if not req.raw_text.strip():
        raise HTTPException(status_code=400, detail="请先粘贴 Google AI Studio 返回的 JSON 内容")
    try:
        report = parse_report_from_text(req.raw_text)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"JSON 契约校验失败: {exc}")

    shots_src = _find_shots_dir_for_report(report, req.pack_name)
    target_dir = Path(req.output_dir).expanduser().resolve() if req.output_dir else OUTPUT_ROOT
    md_path, json_path = export_report(report, target_dir, shots_source_dir=shots_src)

    # Always keep a copy in local OUTPUT_ROOT so History & Step 4 Distillation can list it
    if target_dir != OUTPUT_ROOT:
        export_report(report, OUTPUT_ROOT, shots_source_dir=shots_src)

    raw_saved_path = _save_raw_result_to_pack(report, req.raw_text, req.pack_name)

    return {
        "report": report.model_dump(),
        **_continuation_meta(report),
        "md_path": str(md_path),
        "json_path": str(json_path),
        "raw_result_path": raw_saved_path,
    }


@app.post("/api/render/merge")
def merge_json_report(req: MergeRenderRequest) -> dict[str, Any]:
    from ..schemas import StoryboardReport

    if not req.continuation_text.strip():
        raise HTTPException(status_code=400, detail="请先粘贴 Google AI Studio 续写返回的 JSON 片段")
    try:
        base_report = StoryboardReport.model_validate(req.base_report)
        merged = merge_report_continuation(base_report, req.continuation_text)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"续写合并失败: {exc}")

    shots_src = _find_shots_dir_for_report(merged, req.pack_name)
    target_dir = Path(req.output_dir).expanduser().resolve() if req.output_dir else OUTPUT_ROOT
    md_path, json_path = export_report(merged, target_dir, shots_source_dir=shots_src)
    if target_dir != OUTPUT_ROOT:
        export_report(merged, OUTPUT_ROOT, shots_source_dir=shots_src)

    raw_saved_path = _save_raw_result_to_pack(
        merged, merged.model_dump_json(indent=2), req.pack_name
    )

    return {
        "report": merged.model_dump(),
        **_continuation_meta(merged),
        "md_path": str(md_path),
        "json_path": str(json_path),
        "raw_result_path": raw_saved_path,
    }


@app.get("/api/reports")
def list_reports() -> list[dict[str, Any]]:
    if not OUTPUT_ROOT.exists():
        return []
    reports: list[dict[str, Any]] = []
    for p in sorted(OUTPUT_ROOT.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            rep = parse_report_from_text(p.read_text(encoding="utf-8"))
            reports.append(
                {
                    "filename": p.name,
                    "title": rep.metadata.title,
                    "style_focus": rep.style_focus,
                    "total_shots": rep.metadata.total_shots,
                    "duration_ms": rep.metadata.duration_ms,
                }
            )
        except Exception:
            continue
    return reports


@app.get("/api/reports/{filename}")
def get_report(filename: str) -> dict[str, Any]:
    target = (OUTPUT_ROOT / filename).resolve()
    if not target.is_relative_to(OUTPUT_ROOT) or not target.is_file():
        raise HTTPException(status_code=404, detail="报告不存在")
    report = parse_report_from_text(target.read_text(encoding="utf-8"))
    md_path = target.with_suffix(".md")
    return {
        "report": report.model_dump(),
        **_continuation_meta(report),
        "md_path": str(md_path) if md_path.exists() else "",
        "json_path": str(target),
    }


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    s = _load_settings()
    raw_key, key_source = _resolve_llm_api_key(s)
    return {
        "obsidian_dir": s.get("obsidian_dir", ""),
        "llm_base_url": s.get("llm_base_url", "https://api.deepseek.com"),
        "llm_api_key": "",
        "llm_api_key_masked": _mask_api_key(raw_key),
        "llm_api_key_configured": bool(raw_key),
        "llm_api_key_source": key_source,
        "llm_model": s.get("llm_model", "deepseek-chat"),
    }


@app.post("/api/settings")
def update_settings(req: SettingsRequest) -> dict[str, Any]:
    settings = _load_settings()
    if req.obsidian_dir is not None:
        settings["obsidian_dir"] = req.obsidian_dir.strip()
    if req.llm_base_url is not None:
        settings["llm_base_url"] = req.llm_base_url.strip().rstrip("/")
    if req.llm_api_key is not None:
        new_key = req.llm_api_key.strip()
        if new_key and "****" not in new_key:
            settings["llm_api_key"] = new_key
    if req.llm_model is not None:
        settings["llm_model"] = req.llm_model.strip()
    _save_settings(settings)
    return get_settings()


@app.get("/api/cache/stats")
def get_cache_stats() -> dict[str, Any]:
    total_bytes, file_count = _get_dir_stats(TEMP_ROOT)
    return {
        "path": str(TEMP_ROOT),
        "total_bytes": total_bytes,
        "file_count": file_count,
        "human_size": _format_bytes(total_bytes),
    }


@app.post("/api/cache/clear")
def clear_cache() -> dict[str, Any]:
    with _TASKS_LOCK:
        active = any(t.get("status") in ("queued", "running") for t in _TASKS.values())
    if active:
        raise HTTPException(status_code=409, detail="当前有正在进行的预处理任务，请等待完成后再清理缓存")

    freed_bytes, _ = _get_dir_stats(TEMP_ROOT)
    if TEMP_ROOT.exists():
        for child in TEMP_ROOT.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                try:
                    child.unlink()
                except OSError:
                    pass
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    return {
        "status": "cleared",
        "freed_bytes": freed_bytes,
        "freed_human": _format_bytes(freed_bytes),
        "total_bytes": 0,
        "file_count": 0,
        "human_size": "0 B",
    }


@app.post("/api/pick-folder")
def pick_local_folder() -> dict[str, str]:
    """Open native macOS folder picker so users don't have to type paths manually."""
    if platform.system() != "Darwin":
        raise HTTPException(status_code=400, detail="当前系统不支持原生弹窗选目录，请手动输入路径")
    res = subprocess.run(
        ["osascript", "-e", 'POSIX path of (choose folder with prompt "选择本地 Obsidian 知识库导入目录")'],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return {"path": ""}
    chosen = res.stdout.strip().rstrip("/")
    settings = _load_settings()
    settings["obsidian_dir"] = chosen
    _save_settings(settings)
    return {"path": chosen}


@app.post("/api/export/obsidian")
def export_to_obsidian(req: ExportObsidianRequest) -> dict[str, str]:
    from ..schemas import StoryboardReport

    target_str = (req.obsidian_dir or _load_settings().get("obsidian_dir") or "").strip()
    if not target_str:
        raise HTTPException(status_code=400, detail="请先设置本地 Obsidian 知识库目录")
    target_dir = Path(target_str).expanduser().resolve()
    report = StoryboardReport.model_validate(req.report)
    shots_src = _find_shots_dir_for_report(report)
    md_path, json_path = export_report(report, target_dir, shots_source_dir=shots_src)
    return {
        "status": "exported",
        "md_path": str(md_path),
        "json_path": str(json_path),
    }


_DISTILL_PROMPTS: dict[str, str] = {
    "single_review": (
        "你是一位顶级影视导演与剪辑指导。请对以下单支视频的分镜拆解报告进行深度复盘：\n"
        "1. 拍摄与取景亮点（景别组合、构图、运镜）；\n"
        "2. 剪辑节奏与视听协同剖析（钩子设计、呼吸感、转场与音效）；\n"
        "3. 可改进的糟粕/冗余点（哪些镜头拖沓或可以更克制）；\n"
        "4. 给创作者的可执行优化建议与同款仿拍清单。\n"
        "请用结构清晰的 Markdown 输出。"
    ),
    "creator_playbook": (
        "你是一位顶级自媒体导演与视听方法论研究员。用户提供了【同一位博主】的多支视频分镜拆解报告。"
        "请你跨视频归纳、统计并提炼出这份《博主拍摄与剪辑风格圣经（Style Playbook）》：\n"
        "1. 拍摄与取景 DNA（高频景别比例、标志性构图与运镜习惯）；\n"
        "2. 叙事结构与黄金钩子公式（前 30 秒套路、中段展开方式、结尾收束）；\n"
        "3. 剪辑节奏与声画协同法则（平均切镜频率、转场偏好、BGM/音效打点规律）；\n"
        "4. 值得吸收的精华 vs 可以摒弃的糟粕/过度套路；\n"
        "5. 一份可直接照着拍的《同款风格拍摄与剪辑检查清单（Checklist）》。\n"
        "请用结构清晰的 Markdown 输出。"
    ),
    "cross_fusion": (
        "你是一位顶级创意总监。用户提供了【多位优秀博主】的视频分镜拆解报告，希望“取其精华、去其糟粕”，"
        "融合形成一套专属于用户自己的《个人拍摄与剪辑 SOP 手册》。请你：\n"
        "1. 横向对比各样本的核心优势与风格差异（用对比表格呈现）；\n"
        "2. 分别提取各自最值得借鉴的“精华模块”（如 A 的开篇钩子 + B 的景别呼吸感 + C 的音效转场）；\n"
        "3. 明确指出应当规避的“糟粕/审美疲劳点”；\n"
        "4. 融合输出一套可直接落地的《个人专属拍摄取景与剪辑 SOP》。\n"
        "请用结构清晰的 Markdown 输出。"
    ),
}


_DISTILL_TOKEN_WARN_THRESHOLD = 30000


def _estimate_tokens(text: str) -> int:
    """Fast local token estimate for mixed Chinese/English text (zero API cost)."""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, int(round(cjk * 0.75 + other * 0.3)))


def _prepare_distill_payload(req: DistillRequest) -> dict[str, Any]:
    if not req.report_filenames:
        raise HTTPException(status_code=400, detail="请至少选择 1 份分镜报告")

    docs: list[str] = []
    titles: list[str] = []
    for fname in req.report_filenames:
        target = (OUTPUT_ROOT / fname).resolve()
        if not target.is_relative_to(OUTPUT_ROOT) or not target.is_file():
            continue
        md_candidate = target.with_suffix(".md")
        content = (
            md_candidate.read_text(encoding="utf-8")
            if md_candidate.exists()
            else target.read_text(encoding="utf-8")
        )
        titles.append(target.stem)
        docs.append(f"=== 分镜报告：{target.stem} ===\n{content}")

    if not docs:
        raise HTTPException(status_code=404, detail="未找到有效的分镜报告文件")

    system_prompt = _DISTILL_PROMPTS.get(req.mode, _DISTILL_PROMPTS["creator_playbook"])
    extra = f"\n\n用户补充要求：{req.custom_instruction.strip()}" if req.custom_instruction.strip() else ""
    creator_hint = f"目标博主：{req.creator_name.strip()}\n" if req.creator_name.strip() else ""
    user_content = f"{creator_hint}共提供 {len(docs)} 份分镜报告：\n\n" + "\n\n".join(docs) + extra

    mode_titles = {
        "single_review": f"{titles[0]} - 深度复盘",
        "creator_playbook": f"{req.creator_name.strip() or titles[0]} - 博主拍摄与剪辑圣经",
        "cross_fusion": "跨博主融合 - 个人拍摄与剪辑SOP",
    }
    return {
        "system_prompt": system_prompt,
        "user_content": user_content,
        "title": mode_titles.get(req.mode, "分镜深度分析报告"),
        "report_count": len(docs),
        "total_chars": len(system_prompt) + len(user_content),
    }


@app.post("/api/analyze/distill/estimate")
def estimate_distill_tokens(req: DistillRequest) -> dict[str, Any]:
    prepared = _prepare_distill_payload(req)
    est_tokens = _estimate_tokens(prepared["system_prompt"] + prepared["user_content"])
    warning = est_tokens > _DISTILL_TOKEN_WARN_THRESHOLD
    warning_msg = (
        f"当前已选 {prepared['report_count']} 份报告（约 {est_tokens:,} tokens），"
        "接近上下文上限，建议减少勾选数量或分批蒸馏。"
        if warning
        else ""
    )
    return {
        "report_count": prepared["report_count"],
        "total_chars": prepared["total_chars"],
        "estimated_tokens": est_tokens,
        "warning": warning,
        "warning_message": warning_msg,
    }


@app.post("/api/analyze/distill")
def distill_reports(req: DistillRequest) -> dict[str, Any]:
    prepared = _prepare_distill_payload(req)

    raw_settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(raw_settings)
    base_url = str(raw_settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = str(raw_settings.get("llm_model") or "deepseek-chat")
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="请先在右上角「模型设置」中填写 API Key（或配置环境变量 FRAMEMIND_LLM_API_KEY / DEEPSEEK_API_KEY）",
        )

    system_prompt = prepared["system_prompt"]
    user_content = prepared["user_content"]

    endpoint = f"{base_url}/v1/chat/completions" if not base_url.endswith("/v1") else f"{base_url}/chat/completions"
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.4,
        }
    ).encode("utf-8")

    http_req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(http_req, timeout=180) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=502, detail=f"模型接口报错 ({exc.code}): {err_body[:300]}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"请求大模型失败: {exc}")

    choices = resp_data.get("choices") or []
    if not choices:
        raise HTTPException(status_code=502, detail="模型未返回有效内容")
    markdown = choices[0].get("message", {}).get("content", "").strip()

    return {
        "title": prepared["title"],
        "markdown": markdown,
        "model": model,
    }


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/api/analyze/distill/stream")
def distill_reports_stream(req: DistillRequest) -> StreamingResponse:
    prepared = _prepare_distill_payload(req)

    raw_settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(raw_settings)
    base_url = str(raw_settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = str(raw_settings.get("llm_model") or "deepseek-chat")
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="请先在右上角「模型设置」中填写 API Key（或配置环境变量 FRAMEMIND_LLM_API_KEY / DEEPSEEK_API_KEY）",
        )

    endpoint = f"{base_url}/v1/chat/completions" if not base_url.endswith("/v1") else f"{base_url}/chat/completions"
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": prepared["system_prompt"]},
                {"role": "user", "content": prepared["user_content"]},
            ],
            "temperature": 0.4,
            "max_tokens": 8192,
            "stream": True,
        }
    ).encode("utf-8")

    http_req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "Accept": "text/event-stream",
        },
        method="POST",
    )

    def _event_generator():
        yield _sse_event("meta", {"title": prepared["title"], "model": model})
        finish_reason: str | None = None
        saw_done = False
        try:
            with urllib.request.urlopen(http_req, timeout=180) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        saw_done = True
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    fr = choices[0].get("finish_reason")
                    if fr:
                        finish_reason = str(fr)
                    delta = choices[0].get("delta") or {}
                    reasoning = delta.get("reasoning_content")
                    if reasoning:
                        yield _sse_event("reasoning", {"text": reasoning})
                    content = delta.get("content")
                    if content:
                        yield _sse_event("delta", {"text": content})
            yield _sse_event(
                "done",
                {
                    "title": prepared["title"],
                    "model": model,
                    "finish_reason": finish_reason or "unknown",
                    "saw_done": saw_done,
                },
            )
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            yield _sse_event("error", {"detail": f"模型接口报错 ({exc.code}): {err_body[:300]}"})
        except Exception as exc:
            yield _sse_event("error", {"detail": f"请求大模型失败: {exc}"})

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/export/markdown")
def export_distilled_markdown(req: ExportMarkdownRequest) -> dict[str, str]:
    from ..ingestor import sanitize_filename

    target_str = (req.obsidian_dir or _load_settings().get("obsidian_dir") or "").strip()
    target_dir = Path(target_str).expanduser().resolve() if target_str else OUTPUT_ROOT
    target_dir.mkdir(parents=True, exist_ok=True)

    stem = sanitize_filename(req.title)
    md_path = target_dir / f"{stem}.md"
    frontmatter = (
        f"---\n"
        f'title: "{req.title}"\n'
        f"created_at: {date.today().isoformat()}\n"
        f"tags:\n"
        f"  - storyboard-distillation\n"
        f"  - editing-sop\n"
        f"---\n\n"
    )
    body = req.markdown_content if req.markdown_content.lstrip().startswith("---") else frontmatter + req.markdown_content
    md_path.write_text(body, encoding="utf-8")
    return {"status": "exported", "md_path": str(md_path)}
