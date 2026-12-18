from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from ..config import (
    DEFAULT_CREATOR_DIR,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_TEMP_DIR,
    SceneSensitivity,
    StyleFocus,
)
from ..exporter import (
    build_continuation_prompt,
    export_report,
    merge_report_continuation,
    parse_report_from_text,
)
from ..ingestor import ingest_source, sanitize_filename
from ..schemas import (
    LocationConstraint,
    ProductionConstraints,
    ScriptGenerationRequest,
    StoryboardReport,
)
from ..script_studio import (
    aggregate_style_fingerprint,
    build_script_continuation_prompt,
    build_script_studio_prompt,
    merge_script_continuation,
    parse_and_validate_script_plan,
    render_script_plan_markdown,
    render_script_plan_xlsx,
)
from ..packer import (
    create_prompt_pack,
    normalize_tags,
    resolve_creator_folder,
    resolve_video_archive_dir,
)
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

# Persistent background task registry (backed by TEMP_ROOT / "tasks.json")
_TASKS: dict[str, dict[str, Any]] = {}
_TASK_CANCEL_EVENTS: dict[str, threading.Event] = {}
_TASKS_LOCK = threading.Lock()
_MAX_PERSISTED_TASKS = 50


def _tasks_file() -> Path:
    return TEMP_ROOT / "tasks.json"


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _save_persisted_tasks_locked() -> None:
    """Persist _TASKS to disk atomically. Caller must hold _TASKS_LOCK."""
    try:
        tf = _tasks_file()
        tf.parent.mkdir(parents=True, exist_ok=True)
        # Keep only the most recent _MAX_PERSISTED_TASKS
        items = sorted(
            _TASKS.items(),
            key=lambda kv: str(kv[1].get("updated_at") or kv[1].get("created_at") or ""),
            reverse=True,
        )[:_MAX_PERSISTED_TASKS]
        trimmed = dict(items)
        tmp = tf.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(tf)
    except OSError:
        pass


def _load_persisted_tasks() -> None:
    """Load persisted tasks on startup and mark unfinished tasks as interrupted."""
    tf = _tasks_file()
    if not tf.is_file():
        return
    try:
        raw = json.loads(tf.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return
    except Exception:
        return
    changed = False
    with _TASKS_LOCK:
        _TASKS.clear()
        for tid, data in raw.items():
            if not isinstance(data, dict):
                continue
            if data.get("status") in ("queued", "running"):
                data["status"] = "interrupted"
                data["message"] = "服务重启导致任务中断，可点击重试"
                data["updated_at"] = _now_iso()
                changed = True
            _TASKS[str(tid)] = data
        if changed:
            _save_persisted_tasks_locked()


def _create_task(
    task_id: str,
    message: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    now = _now_iso()
    record: dict[str, Any] = {
        "task_id": task_id,
        "status": "queued",
        "step": 0,
        "message": message,
        "created_at": now,
        "updated_at": now,
        "params": params,
    }
    with _TASKS_LOCK:
        _TASKS[task_id] = record
        _TASK_CANCEL_EVENTS[task_id] = threading.Event()
        _save_persisted_tasks_locked()
    return dict(record)


def _is_task_cancelled(task_id: str) -> bool:
    ev = _TASK_CANCEL_EVENTS.get(task_id)
    if ev is not None and ev.is_set():
        return True
    with _TASKS_LOCK:
        t = _TASKS.get(task_id)
        return bool(t and t.get("status") == "cancelled")


def _update_task(task_id: str, **kwargs: Any) -> None:
    with _TASKS_LOCK:
        if task_id in _TASKS:
            _TASKS[task_id].update(kwargs)
            _TASKS[task_id]["updated_at"] = _now_iso()
            _save_persisted_tasks_locked()


_load_persisted_tasks()


def _run_pack_job(
    task_id: str,
    source: str,
    style_focus: StyleFocus,
    skip_whisper: bool,
    cookies_from_browser: str | None,
    scene_sensitivity: SceneSensitivity = "standard",
    creator: str = "",
    tags: list[str] | str | None = None,
) -> None:
    try:
        if _is_task_cancelled(task_id):
            _update_task(task_id, status="cancelled", message="任务已取消")
            return
        _update_task(task_id, status="running", step=1, message="正在接入视频源...")
        media, cache = ingest_source(
            source=source,
            style_focus=style_focus,
            temp_root=TEMP_ROOT,
            cookies_from_browser=cookies_from_browser or None,
        )
        if _is_task_cancelled(task_id):
            _update_task(task_id, status="cancelled", message="任务已取消")
            return
        _update_task(
            task_id,
            step=2,
            message=f"正在切镜检测（{scene_sensitivity}）与生成 3x3 故事板拼图（{media.title}）...",
        )
        scenes = detect_scenes(
            media.video_path, media.duration_ms, cache, sensitivity=scene_sensitivity
        )
        if _is_task_cancelled(task_id):
            _update_task(task_id, status="cancelled", message="任务已取消")
            return
        grid_paths = build_storyboard_grids(
            media.video_path, scenes, cache, sensitivity=scene_sensitivity
        )

        if _is_task_cancelled(task_id):
            _update_task(task_id, status="cancelled", message="任务已取消")
            return
        _update_task(
            task_id,
            step=3,
            message=f"已检测到 {len(scenes)} 个镜头，正在提取压缩音频与逐字稿...",
        )
        audio_path = extract_compressed_audio(media.video_path, cache)
        if _is_task_cancelled(task_id):
            _update_task(task_id, status="cancelled", message="任务已取消")
            return
        transcript = extract_transcript(
            audio_path=audio_path,
            subtitle_path=media.subtitle_path,
            cache=cache,
            skip_whisper=skip_whisper,
        )

        if _is_task_cancelled(task_id):
            _update_task(task_id, status="cancelled", message="任务已取消")
            return
        _update_task(task_id, step=4, message="正在打包 Google AI Studio 协作素材...")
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
            OUTPUT_ROOT,
            creator=creator,
            tags=tags,
        )
        pack_rel = pack_dir.relative_to(OUTPUT_ROOT).as_posix()
        _update_task(
            task_id,
            status="done",
            step=4,
            message="预处理完成",
            pack_name=pack_rel,
            total_scenes=len(scenes),
            total_grids=len(grid_paths),
        )
    except Exception as exc:
        if _is_task_cancelled(task_id):
            _update_task(task_id, status="cancelled", message="任务已取消")
        else:
            _update_task(task_id, status="error", message=str(exc))
    finally:
        _TASK_CANCEL_EVENTS.pop(task_id, None)


class PackUrlRequest(BaseModel):
    source: str
    style_focus: StyleFocus = "explainer_doc"
    skip_whisper: bool = False
    scene_sensitivity: SceneSensitivity = "standard"
    cookies_from_browser: str | None = None
    creator: str = ""
    tags: list[str] = Field(default_factory=list)


class PackActionRequest(BaseModel):
    pack_name: str


class RenderRequest(BaseModel):
    raw_text: str
    output_dir: str | None = None
    pack_name: str | None = None
    creator: str | None = None
    tags: list[str] | None = None


class MergeRenderRequest(BaseModel):
    base_report: dict[str, Any]
    continuation_text: str
    output_dir: str | None = None
    pack_name: str | None = None


class UpdateReportMetaRequest(BaseModel):
    filename: str
    creator: str = ""
    tags: list[str] = Field(default_factory=list)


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
    creator_name: str = ""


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
    clean_tags = normalize_tags(req.tags)
    _create_task(
        task_id,
        message="任务已创建",
        params={
            "source": req.source.strip(),
            "style_focus": req.style_focus,
            "skip_whisper": req.skip_whisper,
            "cookies_from_browser": req.cookies_from_browser,
            "scene_sensitivity": req.scene_sensitivity,
            "creator": req.creator.strip(),
            "tags": clean_tags,
        },
    )
    t = threading.Thread(
        target=_run_pack_job,
        args=(
            task_id,
            req.source.strip(),
            req.style_focus,
            req.skip_whisper,
            req.cookies_from_browser,
            req.scene_sensitivity,
            req.creator.strip(),
            clean_tags,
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
    creator: str = Form(""),
    tags: str = Form(""),
) -> dict[str, Any]:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "upload.mp4").name
    dest = UPLOADS_DIR / safe_name
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    task_id = uuid.uuid4().hex[:12]
    clean_tags = normalize_tags(tags)
    _create_task(
        task_id,
        message="文件已上传，准备开始预处理...",
        params={
            "source": str(dest),
            "style_focus": style_focus,
            "skip_whisper": skip_whisper,
            "cookies_from_browser": None,
            "scene_sensitivity": scene_sensitivity,
            "creator": creator.strip(),
            "tags": clean_tags,
        },
    )
    t = threading.Thread(
        target=_run_pack_job,
        args=(
            task_id,
            str(dest),
            style_focus,
            skip_whisper,
            None,
            scene_sensitivity,
            creator.strip(),
            clean_tags,
        ),
        daemon=True,
    )
    t.start()
    return {"task_id": task_id}


@app.get("/api/tasks")
def list_tasks() -> list[dict[str, Any]]:
    with _TASKS_LOCK:
        items = list(_TASKS.values())
    items.sort(key=lambda x: str(x.get("updated_at") or x.get("created_at") or ""), reverse=True)
    return items[:30]


@app.get("/api/tasks/{task_id}")
def get_task_status(task_id: str) -> dict[str, Any]:
    with _TASKS_LOCK:
        task = _TASKS.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@app.post("/api/tasks/{task_id}/cancel")
def cancel_task(task_id: str) -> dict[str, Any]:
    with _TASKS_LOCK:
        task = _TASKS.get(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="任务不存在")
        if task.get("status") in ("done", "error", "cancelled", "interrupted"):
            return dict(task)
        ev = _TASK_CANCEL_EVENTS.get(task_id)
        if ev is not None:
            ev.set()
        task["status"] = "cancelled"
        task["message"] = "任务已取消"
        task["updated_at"] = _now_iso()
        _save_persisted_tasks_locked()
        return dict(task)


@app.post("/api/tasks/{task_id}/retry")
def retry_task(task_id: str) -> dict[str, Any]:
    with _TASKS_LOCK:
        old_task = _TASKS.get(task_id)
        if not old_task:
            raise HTTPException(status_code=404, detail="任务不存在")
        params = dict(old_task.get("params") or {})
    source = str(params.get("source") or "").strip()
    if not source:
        raise HTTPException(status_code=400, detail="该历史任务缺少原始参数，无法重试")

    new_task_id = uuid.uuid4().hex[:12]
    _create_task(new_task_id, message="正在重试预处理任务...", params=params)
    t = threading.Thread(
        target=_run_pack_job,
        args=(
            new_task_id,
            source,
            params.get("style_focus", "explainer_doc"),
            bool(params.get("skip_whisper", False)),
            params.get("cookies_from_browser"),
            params.get("scene_sensitivity", "standard"),
            str(params.get("creator") or ""),
            params.get("tags") or [],
        ),
        daemon=True,
    )
    t.start()
    return {"task_id": new_task_id}


def _read_pack_meta(pack_dir: Path | None) -> dict[str, Any]:
    if not pack_dir:
        return {}
    meta_file = pack_dir / "pack_meta.json"
    if not meta_file.is_file():
        return {}
    try:
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _infer_pack_info(pack_dir: Path) -> dict[str, Any]:
    rel_id = pack_dir.relative_to(OUTPUT_ROOT).as_posix()
    meta = _read_pack_meta(pack_dir)
    is_plan_b = pack_dir.name == "pack" and pack_dir.parent != OUTPUT_ROOT
    if is_plan_b:
        default_title = pack_dir.parent.name
        parent_creator = (
            pack_dir.parent.parent.name
            if pack_dir.parent.parent != OUTPUT_ROOT
            else ""
        )
        default_creator = "" if parent_creator == DEFAULT_CREATOR_DIR else parent_creator
    else:
        default_title = pack_dir.name[:-5] if pack_dir.name.endswith("_pack") else pack_dir.name
        default_creator = ""

    title = str(meta.get("title") or default_title)
    creator = str(meta.get("creator") if meta.get("creator") is not None else default_creator).strip()
    tags = normalize_tags(meta.get("tags"))
    grids = sorted((pack_dir / "grids").glob("*.jpg")) if (pack_dir / "grids").exists() else []
    return {
        "name": rel_id,
        "title": title,
        "creator": creator,
        "tags": tags,
        "grid_count": len(grids),
        "has_audio": (pack_dir / "audio.mp3").exists(),
        "has_raw_result": (pack_dir / "raw_result.json").exists(),
    }


def _iter_pack_dirs() -> list[Path]:
    """Discover packs in both Plan B (output/<creator>/<video>/pack) and legacy (output/*_pack)."""
    if not OUTPUT_ROOT.exists():
        return []
    found: list[Path] = []
    seen: set[Path] = set()
    for p in OUTPUT_ROOT.iterdir():
        if not p.is_dir():
            continue
        if p.name.endswith("_pack"):
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                found.append(p)
            continue
        # Plan B: output/<creator>/<video>/pack
        for video_dir in p.iterdir():
            if not video_dir.is_dir():
                continue
            pack_candidate = video_dir / "pack"
            if pack_candidate.is_dir():
                rp = pack_candidate.resolve()
                if rp not in seen:
                    seen.add(rp)
                    found.append(pack_candidate)
    found.sort(key=lambda x: x.stat().st_mtime, reverse=True)
    return found


def _iter_report_files() -> list[Path]:
    """Discover report JSONs in both Plan B (output/<creator>/<video>/storyboard.json) and legacy (output/*.json)."""
    if not OUTPUT_ROOT.exists():
        return []
    found: list[Path] = []
    seen: set[Path] = set()
    # Legacy top-level JSONs
    for p in OUTPUT_ROOT.glob("*.json"):
        if p.is_file():
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                found.append(p)
    # Plan B nested JSONs: output/<creator>/<video>/*.json (excluding pack/)
    for creator_dir in OUTPUT_ROOT.iterdir():
        if not creator_dir.is_dir() or creator_dir.name.endswith("_pack") or creator_dir.name == "assets":
            continue
        for video_dir in creator_dir.iterdir():
            if not video_dir.is_dir() or video_dir.name == "pack":
                continue
            for jf in video_dir.glob("*.json"):
                if jf.is_file():
                    rp = jf.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        found.append(jf)
    found.sort(key=lambda x: x.stat().st_mtime, reverse=True)
    return found


def _resolve_report_path(filename: str) -> Path:
    target = (OUTPUT_ROOT / filename).resolve()
    if target.is_relative_to(OUTPUT_ROOT) and target.is_file():
        return target
    # Backwards-compatible fallback by basename
    for candidate in _iter_report_files():
        if candidate.name == filename:
            return candidate
    raise HTTPException(status_code=404, detail="报告不存在")


@app.get("/api/packs")
def list_packs() -> list[dict[str, Any]]:
    return [_infer_pack_info(p) for p in _iter_pack_dirs()]


def _resolve_pack_dir(pack_name: str) -> Path:
    pack_dir = (OUTPUT_ROOT / pack_name).resolve()
    if not pack_dir.is_relative_to(OUTPUT_ROOT) or not pack_dir.is_dir():
        raise HTTPException(status_code=404, detail="素材包不存在")
    return pack_dir


def _build_pack_detail_response(pack_name: str) -> dict[str, Any]:
    pack_dir = _resolve_pack_dir(pack_name)
    pack_rel = pack_dir.relative_to(OUTPUT_ROOT).as_posix()
    info = _infer_pack_info(pack_dir)
    q_pack = urllib.parse.quote(pack_rel, safe="")
    grids_dir = pack_dir / "grids"
    grid_urls = (
        [
            f"/api/packs/file?pack={q_pack}&rel={urllib.parse.quote(f'grids/{g.name}', safe='')}"
            for g in sorted(grids_dir.glob("*.jpg"))
        ]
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
        "name": pack_rel,
        "title": info["title"],
        "creator": info["creator"],
        "tags": info["tags"],
        "local_path": str(pack_dir),
        "grids": grid_urls,
        "audio_url": f"/api/packs/file?pack={q_pack}&rel=audio.mp3"
        if (pack_dir / "audio.mp3").exists()
        else None,
        "system_prompt": sys_prompt,
        "user_prompt": user_prompt,
        "raw_result": raw_result,
        "parts": parts,
    }


@app.get("/api/packs/detail")
def get_pack_detail_query(pack: str) -> dict[str, Any]:
    return _build_pack_detail_response(pack)


@app.get("/api/packs/file")
def serve_pack_file_query(pack: str, rel: str) -> FileResponse:
    pack_dir = _resolve_pack_dir(pack)
    target = (pack_dir / rel).resolve()
    if not target.is_relative_to(pack_dir) or not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(target)


@app.post("/api/packs/open-folder")
def open_pack_folder_body(req: PackActionRequest) -> dict[str, str]:
    return open_pack_folder(req.pack_name)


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


@app.get("/api/packs/{pack_name:path}")
def get_pack_detail(pack_name: str) -> dict[str, Any]:
    return _build_pack_detail_response(pack_name)


def _continuation_meta(report: Any) -> dict[str, Any]:
    coverage_pct = round(report.timeline_coverage() * 100.0, 1)
    needs_continuation = coverage_pct < 90.0
    return {
        "coverage_pct": coverage_pct,
        "needs_continuation": needs_continuation,
        "continuation_prompt": build_continuation_prompt(report) if needs_continuation else "",
    }


def _find_pack_dir_for_report(report: Any, pack_name: str | None = None) -> Path | None:
    if pack_name:
        candidate = (OUTPUT_ROOT / pack_name).resolve()
        if candidate.is_relative_to(OUTPUT_ROOT) and candidate.is_dir():
            return candidate
    plan_b = resolve_video_archive_dir(OUTPUT_ROOT, report.metadata.title, report.metadata.creator) / "pack"
    if plan_b.is_dir():
        return plan_b
    legacy = OUTPUT_ROOT / f"{sanitize_filename(report.metadata.title)}_pack"
    if legacy.is_dir():
        return legacy
    target_stem = sanitize_filename(report.metadata.title)
    for p in _iter_pack_dirs():
        info = _infer_pack_info(p)
        if sanitize_filename(info["title"]) == target_stem:
            return p
    return None


def _save_raw_result_to_pack(
    report: Any, raw_text: str, pack_name: str | None = None
) -> str:
    pack_dir = _find_pack_dir_for_report(report, pack_name)
    if pack_dir is not None:
        raw_file = pack_dir / "raw_result.json"
        raw_file.write_text(raw_text, encoding="utf-8")
        return str(raw_file)
    return ""


def _find_shots_dir_for_report(report: Any, pack_name: str | None = None) -> Path | None:
    pack_dir = _find_pack_dir_for_report(report, pack_name)
    if pack_dir is not None and (pack_dir / "shots").is_dir():
        return pack_dir / "shots"
    return None


def _resolve_report_pack_rel(report: Any, pack_name: str | None = None) -> str:
    pack_dir = _find_pack_dir_for_report(report, pack_name)
    if pack_dir is not None and (pack_dir / "shots").is_dir():
        return pack_dir.relative_to(OUTPUT_ROOT).as_posix()
    return ""


def _export_report_plan_b(
    report: Any,
    shots_src: Path | None,
) -> tuple[Path, Path]:
    """Export report into local Plan B directory: output/<creator>/<video>/storyboard.{md,json}."""
    video_dir = resolve_video_archive_dir(OUTPUT_ROOT, report.metadata.title, report.metadata.creator)
    return export_report(
        report,
        video_dir,
        shots_source_dir=shots_src,
        file_stem="storyboard",
        assets_root=video_dir,
        write_json=True,
    )


def _prune_empty_archive_parents(path: Path) -> None:
    """Clean up empty video/creator folders under OUTPUT_ROOT after moving an archive."""
    cur = path
    while cur != OUTPUT_ROOT and cur.is_relative_to(OUTPUT_ROOT):
        try:
            if cur.is_dir() and not any(cur.iterdir()):
                cur.rmdir()
                cur = cur.parent
            else:
                break
        except OSError:
            break


@app.post("/api/render")
def render_json_report(req: RenderRequest) -> dict[str, Any]:
    if not req.raw_text.strip():
        raise HTTPException(status_code=400, detail="请先粘贴 Google AI Studio 返回的 JSON 内容")
    try:
        report = parse_report_from_text(req.raw_text)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"JSON 契约校验失败: {exc}")

    pack_dir = _find_pack_dir_for_report(report, req.pack_name)
    pack_meta = _read_pack_meta(pack_dir)
    # Resolve creator & tags: explicit request > report JSON > pack_meta
    creator = (
        req.creator.strip()
        if req.creator is not None
        else (report.metadata.creator.strip() or str(pack_meta.get("creator", "")).strip())
    )
    tags = (
        normalize_tags(req.tags)
        if req.tags is not None
        else (normalize_tags(report.metadata.tags) or normalize_tags(pack_meta.get("tags")))
    )
    report = report.model_copy(
        update={
            "metadata": report.metadata.model_copy(
                update={"creator": creator, "tags": tags}
            )
        }
    )

    shots_src = _find_shots_dir_for_report(report, req.pack_name)
    local_md, local_json = _export_report_plan_b(report, shots_src)
    if req.output_dir:
        target_dir = Path(req.output_dir).expanduser().resolve()
        md_path, json_path = export_report(report, target_dir, shots_source_dir=shots_src)
    else:
        md_path, json_path = local_md, local_json

    raw_saved_path = _save_raw_result_to_pack(report, req.raw_text, req.pack_name)

    return {
        "report": report.model_dump(),
        "filename": local_json.relative_to(OUTPUT_ROOT).as_posix(),
        "pack_name": _resolve_report_pack_rel(report, req.pack_name),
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
    local_md, local_json = _export_report_plan_b(merged, shots_src)
    if req.output_dir:
        target_dir = Path(req.output_dir).expanduser().resolve()
        md_path, json_path = export_report(merged, target_dir, shots_source_dir=shots_src)
    else:
        md_path, json_path = local_md, local_json

    raw_saved_path = _save_raw_result_to_pack(
        merged, merged.model_dump_json(indent=2), req.pack_name
    )

    return {
        "report": merged.model_dump(),
        "filename": local_json.relative_to(OUTPUT_ROOT).as_posix(),
        "pack_name": _resolve_report_pack_rel(merged, req.pack_name),
        **_continuation_meta(merged),
        "md_path": str(md_path),
        "json_path": str(json_path),
        "raw_result_path": raw_saved_path,
    }


@app.get("/api/reports")
def list_reports() -> list[dict[str, Any]]:
    reports: list[dict[str, Any]] = []
    for p in _iter_report_files():
        try:
            rep = parse_report_from_text(p.read_text(encoding="utf-8"))
            rel_id = p.relative_to(OUTPUT_ROOT).as_posix()
            # Infer creator from Plan B directory if metadata.creator is empty
            creator = rep.metadata.creator.strip()
            if not creator and p.parent != OUTPUT_ROOT and p.parent.parent != OUTPUT_ROOT:
                dir_creator = p.parent.parent.name
                if dir_creator != DEFAULT_CREATOR_DIR:
                    creator = dir_creator
            reports.append(
                {
                    "filename": rel_id,
                    "title": rep.metadata.title,
                    "creator": creator,
                    "tags": normalize_tags(rep.metadata.tags),
                    "style_focus": rep.style_focus,
                    "total_shots": rep.metadata.total_shots,
                    "duration_ms": rep.metadata.duration_ms,
                }
            )
        except Exception:
            continue
    return reports


@app.get("/api/reports/item")
def get_report_query(filename: str) -> dict[str, Any]:
    return get_report(filename)


@app.patch("/api/reports/meta")
def update_report_meta(req: UpdateReportMetaRequest) -> dict[str, Any]:
    old_json = _resolve_report_path(req.filename)
    old_md = old_json.with_suffix(".md")
    report = parse_report_from_text(old_json.read_text(encoding="utf-8"))

    new_creator = req.creator.strip()
    new_tags = normalize_tags(req.tags)
    updated_report = report.model_copy(
        update={
            "metadata": report.metadata.model_copy(
                update={"creator": new_creator, "tags": new_tags}
            )
        }
    )

    new_video_dir = resolve_video_archive_dir(
        OUTPUT_ROOT, updated_report.metadata.title, new_creator
    )
    new_video_dir.mkdir(parents=True, exist_ok=True)

    old_video_dir = old_json.parent
    moved = False

    # Move associated pack & assets into the new Plan B archive folder if directory changed
    if old_video_dir.resolve() != new_video_dir.resolve():
        moved = True
        old_pack: Path | None = None
        if old_video_dir == OUTPUT_ROOT:
            legacy_pack = OUTPUT_ROOT / f"{sanitize_filename(updated_report.metadata.title)}_pack"
            if legacy_pack.is_dir():
                old_pack = legacy_pack
        else:
            nested_pack = old_video_dir / "pack"
            if nested_pack.is_dir():
                old_pack = nested_pack

        new_pack = new_video_dir / "pack"
        if old_pack is not None and not new_pack.exists():
            shutil.move(str(old_pack), str(new_pack))

        if old_video_dir != OUTPUT_ROOT:
            old_assets = old_video_dir / "assets"
            new_assets = new_video_dir / "assets"
            if old_assets.is_dir() and not new_assets.exists():
                shutil.move(str(old_assets), str(new_assets))

    # Sync pack_meta.json if pack exists under new_video_dir
    pack_meta_path = new_video_dir / "pack" / "pack_meta.json"
    if (new_video_dir / "pack").is_dir():
        pack_meta = _read_pack_meta(new_video_dir / "pack")
        pack_meta.update(
            {
                "title": updated_report.metadata.title,
                "creator": new_creator,
                "tags": new_tags,
                "style_focus": updated_report.style_focus,
            }
        )
        pack_meta_path.write_text(
            json.dumps(pack_meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    shots_src = (
        new_video_dir / "pack" / "shots"
        if (new_video_dir / "pack" / "shots").is_dir()
        else _find_shots_dir_for_report(updated_report)
    )
    new_md, new_json = _export_report_plan_b(updated_report, shots_src)

    # Clean up old report files if path changed
    if old_json.resolve() != new_json.resolve():
        try:
            old_json.unlink(missing_ok=True)
        except OSError:
            pass
    if old_md.exists() and old_md.resolve() != new_md.resolve():
        try:
            old_md.unlink(missing_ok=True)
        except OSError:
            pass
    if old_video_dir.resolve() != new_video_dir.resolve() and old_video_dir != OUTPUT_ROOT:
        _prune_empty_archive_parents(old_video_dir)

    new_rel = new_json.relative_to(OUTPUT_ROOT).as_posix()
    return {
        "report": updated_report.model_dump(),
        "filename": new_rel,
        "pack_name": _resolve_report_pack_rel(updated_report),
        "moved": moved,
        **_continuation_meta(updated_report),
        "md_path": str(new_md),
        "json_path": str(new_json),
    }


@app.get("/api/reports/{filename:path}")
def get_report(filename: str) -> dict[str, Any]:
    target = _resolve_report_path(filename)
    report = parse_report_from_text(target.read_text(encoding="utf-8"))
    md_path = target.with_suffix(".md")
    rel_id = target.relative_to(OUTPUT_ROOT).as_posix()
    return {
        "report": report.model_dump(),
        "filename": rel_id,
        "pack_name": _resolve_report_pack_rel(report),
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
    vault_root = Path(target_str).expanduser().resolve()
    report = StoryboardReport.model_validate(req.report)
    shots_src = _find_shots_dir_for_report(report)
    creator_dir = vault_root / resolve_creator_folder(report.metadata.creator)
    md_path, _ = export_report(
        report,
        creator_dir,
        shots_source_dir=shots_src,
        assets_root=vault_root,
        write_json=False,
    )
    return {
        "status": "exported",
        "md_path": str(md_path),
        "json_path": "",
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
        try:
            target = _resolve_report_path(fname)
        except HTTPException:
            continue
        md_candidate = target.with_suffix(".md")
        content = (
            md_candidate.read_text(encoding="utf-8")
            if md_candidate.exists()
            else target.read_text(encoding="utf-8")
        )
        # Prefer human-readable title from JSON metadata when file is named storyboard.json
        doc_title = target.parent.name if target.stem == "storyboard" else target.stem
        try:
            rep = parse_report_from_text(target.read_text(encoding="utf-8"))
            if rep.metadata.title:
                doc_title = rep.metadata.title
        except Exception:
            pass
        titles.append(doc_title)
        docs.append(f"=== 分镜报告：{doc_title} ===\n{content}")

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
        content_chunks: list[str] = []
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
                        content_chunks.append(content)
                        yield _sse_event("delta", {"text": content})
            saved_rel = ""
            full_md = "".join(content_chunks).strip()
            if full_md:
                try:
                    saved_path = _save_distilled_markdown(
                        prepared["title"], req.creator_name, full_md, req.mode
                    )
                    saved_rel = saved_path.relative_to(OUTPUT_ROOT).as_posix()
                except Exception:
                    pass
            yield _sse_event(
                "done",
                {
                    "title": prepared["title"],
                    "model": model,
                    "finish_reason": finish_reason or "unknown",
                    "saw_done": saw_done,
                    "saved_path": saved_rel,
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


def _save_distilled_markdown(
    title: str, creator_name: str, markdown_content: str, mode: str = ""
) -> Path:
    """Auto-save distilled markdown under OUTPUT_ROOT so it can be recalled later."""
    clean_creator = creator_name.strip()
    target_dir = (
        OUTPUT_ROOT / resolve_creator_folder(clean_creator)
        if clean_creator
        else OUTPUT_ROOT / "_distilled"
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = sanitize_filename(title)
    md_path = target_dir / f"{stem}.md"
    creator_yaml = f'creator: "{clean_creator}"\n' if clean_creator else ""
    mode_yaml = f'mode: "{mode}"\n' if mode else ""
    frontmatter = (
        f"---\n"
        f'title: "{title}"\n'
        f"{creator_yaml}"
        f"{mode_yaml}"
        f"created_at: {date.today().isoformat()}\n"
        f"tags:\n"
        f"  - storyboard-distillation\n"
        f"  - editing-sop\n"
        f"---\n\n"
    )
    body = (
        markdown_content
        if markdown_content.lstrip().startswith("---")
        else frontmatter + markdown_content
    )
    md_path.write_text(body, encoding="utf-8")
    return md_path


def _parse_frontmatter(raw_text: str) -> tuple[dict[str, str], str]:
    """Extract simple YAML frontmatter key/values and return (meta, body)."""
    text = raw_text.lstrip("\ufeff")
    if not text.startswith("---"):
        return {}, raw_text
    lines = text.splitlines()
    end_idx = -1
    for i in range(1, min(len(lines), 40)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx == -1:
        return {}, raw_text
    meta: dict[str, str] = {}
    for line in lines[1:end_idx]:
        if ":" in line and not line.lstrip().startswith("-"):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    body = "\n".join(lines[end_idx + 1 :]).lstrip("\n")
    return meta, body


def _get_obsidian_root() -> Path | None:
    raw = str(_load_settings().get("obsidian_dir") or "").strip()
    if not raw:
        return None
    try:
        p = Path(raw).expanduser().resolve()
        return p if p.exists() and p.is_dir() else None
    except OSError:
        return None


def _is_distilled_markdown(p: Path, check_frontmatter: bool = False) -> bool:
    if (
        not p.is_file()
        or p.suffix.lower() != ".md"
        or p.name == "storyboard.md"
        or p.name.endswith("_storyboard.md")
        or p.name.startswith("实拍分镜手册_")
    ):
        return False
    if not check_frontmatter:
        return True
    try:
        head = p.read_text(encoding="utf-8", errors="ignore")[:800]
        return "storyboard-distillation" in head or "editing-sop" in head
    except Exception:
        return False


def _iter_distilled_entries() -> list[tuple[str, Path, Path]]:
    """Discover saved distillation markdown files from Obsidian dir and OUTPUT_ROOT.

    Returns list of (source_label, root_dir, file_path) sorted by mtime descending.
    """
    entries: list[tuple[str, Path, Path]] = []
    seen: set[Path] = set()

    def _scan_root(source: str, root: Path, require_tag: bool) -> None:
        if not root.exists() or not root.is_dir():
            return
        root_res = root.resolve()
        for p in root_res.glob("*.md"):
            if _is_distilled_markdown(p, check_frontmatter=require_tag):
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    entries.append((source, root_res, rp))
        for sub in root_res.iterdir():
            if not sub.is_dir() or sub.name.startswith(".") or sub.name.endswith("_pack") or sub.name == "assets":
                continue
            for p in sub.glob("*.md"):
                if _is_distilled_markdown(p, check_frontmatter=require_tag):
                    rp = p.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        entries.append((source, root_res, rp))

    obs_root = _get_obsidian_root()
    if obs_root is not None:
        _scan_root("obsidian", obs_root, require_tag=True)
    _scan_root("output", OUTPUT_ROOT, require_tag=False)

    entries.sort(key=lambda item: item[2].stat().st_mtime, reverse=True)
    return entries


@app.get("/api/analyze/distill/history")
def list_distill_history() -> list[dict[str, Any]]:
    """List previously saved distillation markdown files (Obsidian + local output)."""
    items: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    for source, root_dir, p in _iter_distilled_entries():
        try:
            raw = p.read_text(encoding="utf-8", errors="ignore")
            meta, body = _parse_frontmatter(raw)
            rel = p.relative_to(root_dir).as_posix()
            parent_name = p.parent.name if p.parent != root_dir else ""
            creator = meta.get("creator") or (
                "" if parent_name in ("", "_distilled", "未分类") else parent_name
            )
            title = meta.get("title") or p.stem
            dedup_key = (creator.lower(), title.lower())
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            mtime = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            items.append(
                {
                    "path": f"{source}:{rel}",
                    "source": source,
                    "title": title,
                    "creator": creator,
                    "mode": meta.get("mode", ""),
                    "updated_at": mtime,
                    "size_chars": len(body),
                }
            )
        except Exception:
            continue
    return items


@app.get("/api/analyze/distill/history/content")
def get_distill_history_content(path: str) -> dict[str, Any]:
    """Read a saved distillation markdown file from Obsidian dir or OUTPUT_ROOT."""
    raw_spec = path.strip()
    if raw_spec.startswith("obsidian:"):
        root_dir = _get_obsidian_root()
        if root_dir is None:
            raise HTTPException(status_code=404, detail="未配置有效的 Obsidian 仓库目录")
        rel_str = raw_spec[len("obsidian:") :].lstrip("/")
        source = "obsidian"
    elif raw_spec.startswith("output:"):
        root_dir = OUTPUT_ROOT.resolve()
        rel_str = raw_spec[len("output:") :].lstrip("/")
        source = "output"
    else:
        root_dir = OUTPUT_ROOT.resolve()
        rel_str = raw_spec.lstrip("/")
        source = "output"

    target = (root_dir / rel_str).resolve()
    if root_dir not in target.parents or not target.is_file() or target.suffix.lower() != ".md":
        raise HTTPException(status_code=404, detail="未找到对应的历史蒸馏记录")
    raw = target.read_text(encoding="utf-8", errors="ignore")
    meta, body = _parse_frontmatter(raw)
    parent_name = target.parent.name if target.parent != root_dir else ""
    creator = meta.get("creator") or (
        "" if parent_name in ("", "_distilled", "未分类") else parent_name
    )
    title = meta.get("title") or target.stem
    return {
        "path": f"{source}:{target.relative_to(root_dir).as_posix()}",
        "source": source,
        "title": title,
        "creator": creator,
        "mode": meta.get("mode", ""),
        "markdown": body,
    }


@app.post("/api/export/markdown")
def export_distilled_markdown(req: ExportMarkdownRequest) -> dict[str, str]:
    target_str = (req.obsidian_dir or _load_settings().get("obsidian_dir") or "").strip()
    base_dir = Path(target_str).expanduser().resolve() if target_str else OUTPUT_ROOT
    clean_creator = req.creator_name.strip()
    target_dir = base_dir / resolve_creator_folder(clean_creator) if clean_creator else base_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    stem = sanitize_filename(req.title)
    md_path = target_dir / f"{stem}.md"
    creator_yaml = f'creator: "{clean_creator}"\n' if clean_creator else ""
    frontmatter = (
        f"---\n"
        f'title: "{req.title}"\n'
        f"{creator_yaml}"
        f"created_at: {date.today().isoformat()}\n"
        f"tags:\n"
        f"  - storyboard-distillation\n"
        f"  - editing-sop\n"
        f"---\n\n"
    )
    body = req.markdown_content if req.markdown_content.lstrip().startswith("---") else frontmatter + req.markdown_content
    md_path.write_text(body, encoding="utf-8")
    return {"status": "exported", "md_path": str(md_path)}


# ============================================================================
# Step 5: Script Studio (Style-Transfer & Constrained Field Shooting Scripts)
# ============================================================================


class ScriptStudioWebRequest(BaseModel):
    topic: str = Field(min_length=1)
    target_duration_sec: int = Field(default=180, ge=15, le=1800)
    creator_name: str = ""
    report_filenames: list[str] = Field(default_factory=list)
    style_bible_markdown: str = ""
    locations: list[LocationConstraint] = Field(min_length=1)
    production: ProductionConstraints = Field(default_factory=ProductionConstraints)


class ScriptStudioRenderRequest(BaseModel):
    request: ScriptStudioWebRequest
    raw_json: str = Field(min_length=2)


def _build_script_generation_request(req: ScriptStudioWebRequest) -> ScriptGenerationRequest:
    reports: list[StoryboardReport] = []
    for fname in req.report_filenames:
        try:
            rpath = _resolve_report_path(fname)
            if rpath.exists():
                reports.append(
                    StoryboardReport.model_validate_json(rpath.read_text(encoding="utf-8"))
                )
        except Exception:
            continue

    style = aggregate_style_fingerprint(
        reports=reports,
        creator_name=req.creator_name,
        style_bible_markdown=req.style_bible_markdown,
    )
    return ScriptGenerationRequest(
        topic=req.topic.strip(),
        target_duration_sec=req.target_duration_sec,
        locations=req.locations,
        production=req.production,
        style=style,
    )


@app.get("/api/script/creators")
def list_script_creators() -> list[dict[str, Any]]:
    """List analyzed creators with their report filenames and any saved style bible markdown."""
    by_creator: dict[str, list[str]] = {}
    for rpath in _iter_report_files():
        try:
            data = json.loads(rpath.read_text(encoding="utf-8"))
            meta = data.get("metadata") or {}
            creator = str(meta.get("creator") or "").strip()
            if not creator:
                continue
            rel = rpath.relative_to(OUTPUT_ROOT).as_posix()
            by_creator.setdefault(creator, []).append(rel)
        except Exception:
            continue

    results: list[dict[str, Any]] = []
    obs_root = _get_obsidian_root()
    for creator in sorted(by_creator.keys()):
        bible_md = ""
        bible_file = ""
        folder_name = resolve_creator_folder(creator)
        search_dirs = [OUTPUT_ROOT / folder_name]
        if obs_root is not None:
            search_dirs.insert(0, obs_root / folder_name)
        for creator_dir in search_dirs:
            if not creator_dir.exists() or not creator_dir.is_dir():
                continue
            # Prefer distilled bible/SOP markdown files (skip per-video storyboard reports)
            md_candidates = sorted(
                (
                    p
                    for p in creator_dir.glob("*.md")
                    if _is_distilled_markdown(p, check_frontmatter=(obs_root is not None and creator_dir.parent == obs_root))
                ),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if md_candidates:
                bible_file = md_candidates[0].name
                _, bible_md = _parse_frontmatter(
                    md_candidates[0].read_text(encoding="utf-8", errors="ignore")
                )
                break
        results.append(
            {
                "creator": creator,
                "report_filenames": by_creator[creator],
                "report_count": len(by_creator[creator]),
                "has_bible": bool(bible_md.strip()),
                "bible_file": bible_file,
                "style_bible_markdown": bible_md,
            }
        )
    return results


@app.post("/api/script/prompt")
def build_script_prompt_endpoint(req: ScriptStudioWebRequest) -> dict[str, Any]:
    gen_req = _build_script_generation_request(req)
    system_prompt, user_prompt = build_script_studio_prompt(gen_req)
    combined = f"{system_prompt}\n\n---\n\n{user_prompt}"
    return {
        "title": f"实拍分镜手册_{gen_req.topic}",
        "creator_name": gen_req.style.creator_name,
        "system_prompt": system_prompt,
        "user_prompt": user_prompt,
        "combined_prompt": combined,
        "estimated_tokens": _estimate_tokens(combined),
    }


@app.post("/api/script/render")
def render_script_json_endpoint(req: ScriptStudioRenderRequest) -> dict[str, Any]:
    gen_req = _build_script_generation_request(req.request)
    try:
        plan, warnings = parse_and_validate_script_plan(req.raw_json, gen_req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"脚本 JSON 解析或校验失败: {exc}") from exc

    markdown = render_script_plan_markdown(plan, gen_req, warnings)
    return {
        "title": f"实拍分镜手册_{gen_req.topic}",
        "creator_name": gen_req.style.creator_name,
        "plan": plan.model_dump(mode="json"),
        "warnings": warnings,
        "markdown": markdown,
    }


@app.post("/api/script/export/xlsx")
def export_script_xlsx_endpoint(req: ScriptStudioRenderRequest) -> Response:
    gen_req = _build_script_generation_request(req.request)
    try:
        plan, warnings = parse_and_validate_script_plan(req.raw_json, gen_req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"脚本 JSON 解析或校验失败: {exc}") from exc

    xlsx_bytes = render_script_plan_xlsx(plan, gen_req, warnings)
    filename = f"{sanitize_filename(f'实拍分镜脚本_{gen_req.topic}')}.xlsx"
    encoded_name = urllib.parse.quote(filename)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename=\"script.xlsx\"; filename*=UTF-8''{encoded_name}",
        },
    )


@app.post("/api/script/generate/stream")
def generate_script_stream(req: ScriptStudioWebRequest) -> StreamingResponse:
    gen_req = _build_script_generation_request(req)
    system_prompt, user_prompt = build_script_studio_prompt(gen_req)
    title = f"实拍分镜手册_{gen_req.topic}"

    raw_settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(raw_settings)
    base_url = str(raw_settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = str(raw_settings.get("llm_model") or "deepseek-chat")
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="请先在右上角「模型设置」中填写 API Key（或使用下方的「复制 Prompt 零 API 模式」）。",
        )

    endpoint = (
        f"{base_url}/v1/chat/completions"
        if not base_url.endswith("/v1")
        else f"{base_url}/chat/completions"
    )
    def _make_llm_request(sys_p: str, usr_p: str) -> urllib.request.Request:
        p_dict: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": sys_p},
                {"role": "user", "content": usr_p},
            ],
            "temperature": 0.4,
            "stream": True,
        }
        if model == "deepseek-chat":
            p_dict["max_tokens"] = 8192
        return urllib.request.Request(
            endpoint,
            data=json.dumps(p_dict).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "Accept": "text/event-stream",
            },
            method="POST",
        )

    def _event_generator():
        yield _sse_event(
            "meta",
            {"title": title, "model": model, "creator_name": gen_req.style.creator_name},
        )
        finish_reason: str | None = None

        def _run_round(sys_p: str, usr_p: str):
            nonlocal finish_reason
            round_chunks: list[str] = []
            req_obj = _make_llm_request(sys_p, usr_p)
            with urllib.request.urlopen(req_obj, timeout=180) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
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
                        round_chunks.append(content)
                        yield _sse_event("delta", {"text": content})
            return "".join(round_chunks)

        try:
            full_text = yield from _run_round(system_prompt, user_prompt)
            try:
                plan, warnings = parse_and_validate_script_plan(full_text, gen_req)

                # Automatically continue generating shots until >= 90% of target_duration_sec
                max_extra_rounds = 6
                for extra_idx in range(max_extra_rounds):
                    cur_sec = sum(s.estimated_duration_sec for s in plan.shots)
                    if cur_sec >= gen_req.target_duration_sec * 0.90:
                        break
                    yield _sse_event(
                        "status",
                        {
                            "message": (
                                f"已生成 {len(plan.shots)} 镜（{cur_sec:.0f}s / 目标 {gen_req.target_duration_sec}s），"
                                f"正在自动接力续写第 {extra_idx + 2} 段…"
                            )
                        },
                    )
                    cont_sys, cont_usr = build_script_continuation_prompt(gen_req, plan)
                    cont_text = yield from _run_round(cont_sys, cont_usr)
                    try:
                        plan, added = merge_script_continuation(plan, cont_text)
                    except Exception:
                        break
                    if added == 0:
                        break

                warnings = plan.validate_against_request(gen_req)
                markdown = render_script_plan_markdown(plan, gen_req, warnings)
                plan_dict = plan.model_dump(mode="json")
                yield _sse_event(
                    "result",
                    {
                        "title": title,
                        "creator_name": gen_req.style.creator_name,
                        "plan": plan_dict,
                        "plan_json": json.dumps(plan_dict, ensure_ascii=False, indent=2),
                        "warnings": warnings,
                        "markdown": markdown,
                    },
                )
            except Exception as parse_exc:
                yield _sse_event(
                    "parse_error",
                    {
                        "detail": f"模型输出未能直接通过严格 JSON 校验（可复制下方原文手动微调后重新渲染）: {parse_exc}",
                        "raw_text": full_text,
                    },
                )

            yield _sse_event(
                "done",
                {"title": title, "model": model, "finish_reason": finish_reason or "unknown"},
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
