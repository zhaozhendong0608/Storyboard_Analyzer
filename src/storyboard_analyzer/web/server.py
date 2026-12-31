from __future__ import annotations

import hashlib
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

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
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
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/favicon.ico", include_in_schema=False)
def serve_favicon():
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


@app.middleware("http")
async def _no_cache_frontend_assets(request, call_next):
    response = await call_next(request)
    if (
        request.url.path in ("/", "/workspace", "/guide", "/cocreate", "/account", "/ops")
        or request.url.path.startswith("/static/js/")
        or request.url.path.startswith("/static/css/")
    ):
        response.headers["Cache-Control"] = "no-cache"
    return response


# ============================================================================
# 部署模式与统一会话准入控制（P0-01）
# FRAMEMIND_DEPLOY_MODE:
#   - "public": 公网模式，私有 API 与工作台严格以服务端有效账号会话授权
#   - "local":  本地单机模式，保留免登录本地工作流与本机目录操作
#   - 未设置时：若存在 RENDER / FRAMEMIND_PUBLIC_MODE=1 / FRAMEMIND_ACCESS_ANSWER，则自动进入 public 模式，否则为 local 模式
# ============================================================================
_ACCESS_COOKIE_NAME = "framemind_access_token"


def get_deploy_mode() -> str:
    """获取当前部署模式：'public' 或 'local'。"""
    explicit = os.environ.get("FRAMEMIND_DEPLOY_MODE", "").strip().lower()
    if explicit in ("public", "local"):
        return explicit
    if (
        os.environ.get("RENDER", "").strip()
        or os.environ.get("FRAMEMIND_PUBLIC_MODE", "").strip().lower() in ("1", "true", "yes")
        or os.environ.get("FRAMEMIND_ACCESS_ANSWER", "").strip()
    ):
        return "public"
    return "local"


def is_public_mode() -> bool:
    """是否为公网部署模式。"""
    return get_deploy_mode() == "public"


def _get_access_gate_config() -> tuple[str, str]:
    question = os.environ.get("FRAMEMIND_ACCESS_QUESTION", "猜猜 hub 主的名字是？？").strip()
    answer = os.environ.get("FRAMEMIND_ACCESS_ANSWER", "").strip()
    return question, answer


def _expected_access_token(answer: str) -> str:
    return hashlib.sha256(f"framemind-gate::{answer}".encode("utf-8")).hexdigest()


# 公网模式下允许匿名访问的公开 API 前缀
_PUBLIC_API_PREFIXES = (
    "/api/auth/",
    "/api/access/",
    "/api/public/",
    "/api/cocreate/public",
    "/api/cocreate/config",
)


@app.middleware("http")
async def _access_gate_middleware(request, call_next):
    path = request.url.path
    if is_public_mode() and path.startswith("/api/"):
        is_public_api = any(path.startswith(p) for p in _PUBLIC_API_PREFIXES)
        if not is_public_api:
            from .routes.auth import get_current_user_optional

            user = get_current_user_optional(request)
            if user is None:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "请先注册或登录后再使用工作台功能"},
                )
    return await call_next(request)


class AccessVerifyRequest(BaseModel):
    answer: str = ""


@app.get("/api/access/status")
def get_access_status(request: Request) -> dict[str, Any]:
    """统一返回部署模式与当前会话状态（公网模式不再触发旧问答二次弹窗）。"""
    mode = get_deploy_mode()
    from .routes.auth import get_current_user_optional

    user = get_current_user_optional(request)
    if mode == "public":
        return {
            "enabled": False,
            "unlocked": user is not None,
            "requires_auth": True,
            "authenticated": user is not None,
            "deploy_mode": "public",
            "question": "",
        }
    return {
        "enabled": False,
        "unlocked": True,
        "requires_auth": False,
        "authenticated": user is not None,
        "deploy_mode": "local",
        "question": "",
    }


@app.post("/api/access/verify")
def verify_access_answer(req: AccessVerifyRequest, request: Request) -> JSONResponse:
    """公网模式下仅保留已登录用户的体验码兑换，不再提供匿名问答解锁。"""
    submitted = req.answer.strip()
    if is_public_mode():
        from .routes.auth import get_current_user_optional

        if get_current_user_optional(request) is None:
            raise HTTPException(status_code=401, detail="请先注册或登录后再兑换体验码")

    from .routes.quota import INVITE_COOKIE_NAME, get_quota_store

    code_info = get_quota_store().get_code(submitted)
    if code_info:
        if not code_info.get("enabled"):
            raise HTTPException(status_code=403, detail="该体验码已被停用，请联系管理员")
        resp = JSONResponse({"ok": True, "unlocked": True, "mode": "invite_code", "code": code_info["code"]})
        resp.set_cookie(
            key=INVITE_COOKIE_NAME,
            value=code_info["code"],
            httponly=True,
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
        )
        return resp

    if is_public_mode():
        raise HTTPException(status_code=403, detail="体验码无效，请核对后重试")
    return JSONResponse({"ok": True, "unlocked": True, "mode": "local"})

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
    vision_base_url: str | None = None
    vision_api_key: str | None = None
    vision_model: str | None = None
    qwen_video_base_url: str | None = None
    qwen_video_api_key: str | None = None
    qwen_video_model: str | None = None
    pexels_api_key: str | None = None
    pixabay_api_key: str | None = None


class VisionAnalyzeStyleRequest(BaseModel):
    image_data_url: str
    video_name: str = ""
    duration_sec: float = 0.0
    scene_count: int = 0
    frame_times: list[float] = Field(default_factory=list)
    user_highlights: str = ""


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
def home() -> HTMLResponse:
    home_path = STATIC_DIR / "home.html"
    if home_path.is_file():
        return HTMLResponse(home_path.read_text(encoding="utf-8"))
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


_PRO_FORBIDDEN_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>暂未开放专业工作台 · FrameMind</title>
<style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#faf9f6;color:#20221f;font:15px/1.6 "PingFang SC","Microsoft YaHei",sans-serif;padding:20px}
.box{max-width:440px;width:100%;background:#fff;border:1px solid #e5e3dc;border-radius:17px;padding:30px 26px;text-align:center;box-shadow:0 10px 30px rgba(48,45,35,.05)}
h2{margin:0 0 10px;font-size:22px}p{margin:0 0 22px;color:#686c65;font-size:14px}
a{display:inline-flex;align-items:center;justify-content:center;padding:10px 22px;border-radius:10px;background:#ef582e;color:#fff;text-decoration:none;font-weight:650}
</style></head><body><div class="box">
<h2>专业工作台暂仅对管理员开放</h2>
<p>当前账号可使用专为创作者设计的简约工作台：写文案、出分镜、看演员台本与导出清单均可一站完成。</p>
<a href="/workspace/simple">返回简约工作台</a>
</div></body></html>"""


@app.get("/workspace", response_class=HTMLResponse)
def workspace(request: Request) -> HTMLResponse:
    """通用工作台分流入口：本地单机保留专业版，公网按服务端角色与偏好分流。"""
    simple_path = STATIC_DIR / "workspace_simple.html"
    pro_path = STATIC_DIR / "index.html"
    if not is_public_mode():
        # 本地单机模式保留旧专业入口，若已登录且显式偏好 simple 则进入简约版
        from .routes.auth import get_current_user_optional

        user = get_current_user_optional(request)
        if user and user.get("workspace_mode") == "simple" and simple_path.is_file():
            return HTMLResponse(simple_path.read_text(encoding="utf-8"))
        return HTMLResponse(pro_path.read_text(encoding="utf-8"))

    # 公网模式：按服务端计算的 workspace_policy 分流
    from .routes.auth import get_current_user_optional

    user = get_current_user_optional(request)
    if user:
        policy = user.get("workspace_policy") or {}
        if policy.get("can_use_pro") and policy.get("default") == "pro":
            return HTMLResponse(pro_path.read_text(encoding="utf-8"))
    if simple_path.is_file():
        return HTMLResponse(simple_path.read_text(encoding="utf-8"))
    return HTMLResponse(pro_path.read_text(encoding="utf-8"))


@app.get("/workspace/simple", response_class=HTMLResponse)
def workspace_simple() -> HTMLResponse:
    """简约创作工作台入口（普通账号、VIP、Admin 及单机模式均可使用）。"""
    simple_path = STATIC_DIR / "workspace_simple.html"
    if not simple_path.is_file():
        raise HTTPException(status_code=404, detail="简约工作台页面尚未就绪")
    return HTMLResponse(simple_path.read_text(encoding="utf-8"))


@app.get("/workspace/pro", response_class=HTMLResponse)
def workspace_pro(request: Request) -> HTMLResponse:
    """完整专业工作台入口：公网模式下仅有效 Admin 可进入，普通账号返回 403 引导页。"""
    if is_public_mode():
        from .routes.auth import get_current_user_optional

        user = get_current_user_optional(request)
        if user is not None and not (user.get("role") == "admin" and user.get("status") == "active"):
            return HTMLResponse(_PRO_FORBIDDEN_HTML, status_code=403)
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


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


@app.post("/api/packs/analyze-qwen/stream")
def analyze_pack_by_qwen_stream(req: PackActionRequest) -> StreamingResponse:
    """读取专业模式协作包中的提示词、3x3 拼图与音频，SSE 流式调用百炼多模态大模型（默认 qwen3.5-omni-flash）直接产出分镜 JSON。"""
    import base64
    import io
    import urllib.error
    import urllib.request

    pack_dir = _resolve_pack_dir(req.pack_name)
    sys_path = pack_dir / "01_system_prompt.md"
    user_path = pack_dir / "02_user_prompt.md"
    if not sys_path.is_file() or not user_path.is_file():
        raise HTTPException(status_code=400, detail="当前素材包缺少 01_system_prompt.md 或 02_user_prompt.md，请先完成打包")

    s = _load_settings()
    api_key, _ = _resolve_qwen_video_api_key(s)
    base_url = str(s.get("qwen_video_base_url") or "https://dashscope.aliyuncs.com/compatible-mode/v1").strip().rstrip("/")
    model = str(s.get("qwen_video_model") or "qwen3.5-omni-flash").strip()
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="尚未配置百炼大模型 API Key。请在右上角「设置中心」或环境变量 DASHSCOPE_API_KEY 中配置阿里云百炼 API Key。",
        )

    def _sse(event: str, payload: dict[str, Any]) -> str:
        return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

    def event_stream():
        try:
            yield _sse("status", {"message": f"正在读取素材包（提示词 + 拼图 + 音频），准备调用 {model}..."})
            system_prompt = sys_path.read_text(encoding="utf-8").strip()
            user_prompt = user_path.read_text(encoding="utf-8").strip()

            grids_dir = pack_dir / "grids"
            grid_files = sorted(grids_dir.glob("*.jpg")) + sorted(grids_dir.glob("*.jpeg")) + sorted(grids_dir.glob("*.png"))
            if not grid_files:
                yield _sse("error", {"detail": "素材包 grids/ 目录中未找到关键帧拼图"})
                return

            # 统计拼图总大小，超过 5.0MB 时自动做轻量压缩以防超出百炼单次请求体限制
            raw_grid_bytes = [p.read_bytes() for p in grid_files]
            total_img_bytes = sum(len(b) for b in raw_grid_bytes)
            need_compress = total_img_bytes > 5_000_000
            if need_compress:
                yield _sse("status", {"message": f"检测到 {len(grid_files)} 张拼图共 {total_img_bytes / 1024 / 1024:.1f}MB，正在自适应轻量压缩..."})

            user_content: list[dict[str, Any]] = []
            for p, raw_b in zip(grid_files, raw_grid_bytes):
                img_b = raw_b
                if need_compress:
                    try:
                        from PIL import Image

                        with Image.open(io.BytesIO(raw_b)) as im:
                            im = im.convert("RGB")
                            max_side = 1280
                            if max(im.size) > max_side:
                                im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                            buf = io.BytesIO()
                            im.save(buf, format="JPEG", quality=72, optimize=True)
                            img_b = buf.getvalue()
                    except Exception:
                        img_b = raw_b
                b64_img = base64.b64encode(img_b).decode("ascii")
                user_content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"},
                    }
                )

            audio_path = pack_dir / "audio.mp3"
            has_audio = audio_path.is_file() and audio_path.stat().st_size > 0
            if has_audio:
                audio_b = audio_path.read_bytes()
                b64_audio = base64.b64encode(audio_b).decode("ascii")
                user_content.append(
                    {
                        "type": "input_audio",
                        "input_audio": {
                            "data": f"data:audio/mpeg;base64,{b64_audio}",
                            "format": "mp3",
                        },
                    }
                )

            strict_tail = "\n\n【重要输出约束】请严格只输出合法的纯 JSON 对象，不要包含任何 Markdown 代码块以外的解释性文字。"
            user_content.append({"type": "text", "text": user_prompt + strict_tail})

            yield _sse(
                "status",
                {
                    "message": f"已装载 {len(grid_files)} 张拼图{' + audio.mp3' if has_audio else ''}，正在流式请求百炼 {model}..."
                },
            )

            endpoint = f"{base_url}/chat/completions"
            payload: dict[str, Any] = {
                "model": model,
                "stream": True,
                "modalities": ["text"],
                "temperature": 0.2,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
            }
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }

            http_req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            full_chunks: list[str] = []
            char_count = 0
            with urllib.request.urlopen(http_req, timeout=300) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except Exception:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta_text = (choices[0].get("delta") or {}).get("content") or ""
                    if delta_text:
                        full_chunks.append(delta_text)
                        char_count += len(delta_text)
                        yield _sse("delta", {"text": delta_text, "chars": char_count})

            full_text = "".join(full_chunks).strip()
            if not full_text:
                yield _sse("error", {"detail": f"百炼模型 {model} 返回内容为空，请稍后重试"})
                return

            # 同步备份 raw_result.json 至素材包目录
            raw_save_path = pack_dir / "raw_result.json"
            try:
                raw_save_path.write_text(full_text, encoding="utf-8")
            except Exception:
                pass

            yield _sse(
                "done",
                {
                    "raw_text": full_text,
                    "model": model,
                    "raw_result_path": str(raw_save_path),
                    "grid_count": len(grid_files),
                    "has_audio": has_audio,
                },
            )
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            yield _sse("error", {"detail": f"百炼接口请求失败（HTTP {e.code}）：{err_body or e.reason}"})
        except Exception as e:
            yield _sse("error", {"detail": f"百炼分析异常：{e}"})

    return StreamingResponse(event_stream(), media_type="text/event-stream")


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


def _resolve_pexels_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    s = settings if settings is not None else _load_settings()
    stored = str(s.get("pexels_api_key") or "").strip()
    if stored:
        return stored, "settings"
    env_val = os.environ.get("PEXELS_API_KEY", "").strip()
    if env_val:
        return env_val, "env:PEXELS_API_KEY"
    return "", "none"


def _resolve_pixabay_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    s = settings if settings is not None else _load_settings()
    stored = str(s.get("pixabay_api_key") or "").strip()
    if stored:
        return stored, "settings"
    env_val = os.environ.get("PIXABAY_API_KEY", "").strip()
    if env_val:
        return env_val, "env:PIXABAY_API_KEY"
    return "", "none"


def _resolve_vision_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    """解析多模态视觉模型 API Key（优先本地设置，其次环境变量）。"""
    s = settings if settings is not None else _load_settings()
    saved = str(s.get("vision_api_key", "") or "").strip()
    if saved and "****" not in saved:
        return saved, "settings"
    for env_name in ("FRAMEMIND_VISION_API_KEY", "ZHIPU_API_KEY", "DASHSCOPE_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, f"env:{env_name}"
    return "", "none"


def _resolve_qwen_video_api_key(settings: dict[str, Any] | None = None) -> tuple[str, str]:
    """解析通义千问原生视频模型 API Key（阿里云百炼 DashScope）。"""
    s = settings if settings is not None else _load_settings()
    saved = str(s.get("qwen_video_api_key", "") or "").strip()
    if saved and "****" not in saved:
        return saved, "settings"
    for env_name in ("FRAMEMIND_QWEN_VIDEO_API_KEY", "DASHSCOPE_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, f"env:{env_name}"
    return "", "none"


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    s = _load_settings()
    raw_key, key_source = _resolve_llm_api_key(s)
    vision_key, vision_source = _resolve_vision_api_key(s)
    qwen_v_key, qwen_v_source = _resolve_qwen_video_api_key(s)
    pexels_key, pexels_source = _resolve_pexels_api_key(s)
    pixabay_key, pixabay_source = _resolve_pixabay_api_key(s)
    return {
        "obsidian_dir": s.get("obsidian_dir", ""),
        "llm_base_url": s.get("llm_base_url", "https://api.deepseek.com"),
        "llm_api_key": "",
        "llm_api_key_masked": _mask_api_key(raw_key),
        "llm_api_key_configured": bool(raw_key),
        "llm_api_key_source": key_source,
        "llm_model": s.get("llm_model", "deepseek-chat"),
        "vision_base_url": s.get("vision_base_url", "https://open.bigmodel.cn/api/paas/v4"),
        "vision_api_key": "",
        "vision_api_key_masked": _mask_api_key(vision_key),
        "vision_api_key_configured": bool(vision_key),
        "vision_api_key_source": vision_source,
        "vision_model": s.get("vision_model", "glm-4v-flash"),
        "qwen_video_base_url": s.get("qwen_video_base_url", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        "qwen_video_api_key": "",
        "qwen_video_api_key_masked": _mask_api_key(qwen_v_key),
        "qwen_video_api_key_configured": bool(qwen_v_key),
        "qwen_video_api_key_source": qwen_v_source,
        "qwen_video_model": s.get("qwen_video_model", "qwen3.5-omni-flash"),
        "pexels_api_key": "",
        "pexels_api_key_masked": _mask_api_key(pexels_key),
        "pexels_api_key_configured": bool(pexels_key),
        "pexels_api_key_source": pexels_source,
        "pixabay_api_key": "",
        "pixabay_api_key_masked": _mask_api_key(pixabay_key),
        "pixabay_api_key_configured": bool(pixabay_key),
        "pixabay_api_key_source": pixabay_source,
    }


def _require_admin_in_public_mode(request: Request, action_desc: str = "执行该操作") -> None:
    """公网模式下限制仅管理员可执行全站共享配置修改或维护操作。"""
    if not is_public_mode():
        return
    from .routes.auth import get_current_user_optional

    user = get_current_user_optional(request)
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail=f"公网模式下仅管理员可{action_desc}")


@app.post("/api/settings")
def update_settings(req: SettingsRequest, request: Request) -> dict[str, Any]:
    _require_admin_in_public_mode(request, "修改全站共享模型与路径设置")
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
    if req.vision_base_url is not None:
        settings["vision_base_url"] = req.vision_base_url.strip().rstrip("/")
    if req.vision_api_key is not None:
        new_vk = req.vision_api_key.strip()
        if new_vk and "****" not in new_vk:
            settings["vision_api_key"] = new_vk
    if req.vision_model is not None:
        settings["vision_model"] = req.vision_model.strip()
    if req.qwen_video_base_url is not None:
        settings["qwen_video_base_url"] = req.qwen_video_base_url.strip().rstrip("/")
    if req.qwen_video_api_key is not None:
        new_qk = req.qwen_video_api_key.strip()
        if new_qk and "****" not in new_qk:
            settings["qwen_video_api_key"] = new_qk
    if req.qwen_video_model is not None:
        settings["qwen_video_model"] = req.qwen_video_model.strip()
    if req.pexels_api_key is not None:
        new_pk = req.pexels_api_key.strip()
        if new_pk and "****" not in new_pk:
            settings["pexels_api_key"] = new_pk
    if req.pixabay_api_key is not None:
        new_px = req.pixabay_api_key.strip()
        if new_px and "****" not in new_px:
            settings["pixabay_api_key"] = new_px
    _save_settings(settings)
    return get_settings()


@app.post("/api/vision/analyze-style")
def analyze_video_style_by_vision(req: VisionAnalyzeStyleRequest) -> dict[str, Any]:
    """调用通用 OpenAI 兼容多模态视觉模型分析 3x3 关键帧拼图，返回经 Schema 校验的结构化视频拆解报告。"""
    import urllib.error
    import urllib.request

    from storyboard_analyzer.prompts.simple_video_analysis import (
        build_simple_video_analysis_prompt,
        parse_simple_video_analysis,
    )

    img_url = (req.image_data_url or "").strip()
    if not img_url.startswith("data:image/"):
        raise HTTPException(status_code=400, detail="请提供有效的关键帧拼图图片数据")

    s = _load_settings()
    api_key, _ = _resolve_vision_api_key(s)
    base_url = str(s.get("vision_base_url") or "https://open.bigmodel.cn/api/paas/v4").strip().rstrip("/")
    model = str(s.get("vision_model") or "glm-4v-flash").strip()

    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="尚未配置多模态视觉模型 API Key。请在设置中心或环境变量 FRAMEMIND_VISION_API_KEY / ZHIPU_API_KEY 中配置（推荐使用免费 glm-4v-flash 或低价 qwen-vl-plus）。",
        )

    prompt = build_simple_video_analysis_prompt(
        video_name=req.video_name,
        duration_sec=req.duration_sec,
        scene_count=req.scene_count,
        frame_times=req.frame_times,
        user_highlights=req.user_highlights,
        has_audio_track=False,
    )

    endpoint = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.3,
        "max_tokens": 1024,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": img_url}},
                ],
            }
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        http_req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(http_req, timeout=60) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw_body)
        content = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not content:
            raise HTTPException(status_code=502, detail="视觉模型返回内容为空，请稍后重试")

        report = parse_simple_video_analysis(
            content,
            model=model,
            duration_sec=req.duration_sec,
            scene_count=req.scene_count,
            frame_times=req.frame_times,
            has_audio_track=False,
        )
        return {
            "report": report.model_dump(),
            "model": model,
            "prompt_version": report.prompt_version,
        }
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:240]
        try:
            err_json = json.loads(err_body)
            err_body = err_json.get("error", {}).get("message") or err_json.get("detail") or err_body
        except Exception:
            pass
        raise HTTPException(status_code=502, detail=f"视觉模型调用失败（HTTP {exc.code}）：{err_body}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"视觉模型请求异常：{exc}")


@app.post("/api/vision/analyze-native-video")
async def analyze_native_video_by_qwen(
    file: UploadFile = File(...),
    video_title: str = Form(""),
    duration_sec: float = Form(0.0),
    scene_count: int = Form(0),
) -> StreamingResponse:
    """对接通义千问原生视频+音频模型（默认 qwen3.5-omni-flash），SSE 流式输出四模块视听风格报告。"""
    import base64
    import subprocess
    import tempfile
    import urllib.error
    import urllib.request

    from storyboard_analyzer.prompts.simple_video_analysis import (
        NATIVE_VIDEO_PROMPT_VERSION,
        NATIVE_VIDEO_SYSTEM_PROMPT,
        build_native_video_style_prompt,
    )

    s = _load_settings()
    api_key, _ = _resolve_qwen_video_api_key(s)
    base_url = str(s.get("qwen_video_base_url") or "https://dashscope.aliyuncs.com/compatible-mode/v1").strip().rstrip("/")
    model = str(s.get("qwen_video_model") or "qwen3.5-omni-flash").strip()

    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="尚未配置通义千问原生视频模型 API Key。请在环境变量 DASHSCOPE_API_KEY 或 .framemind_settings.json（qwen_video_api_key）中配置阿里云百炼 API Key。",
        )

    content_bytes = await file.read()
    if not content_bytes:
        raise HTTPException(status_code=400, detail="上传的视频文件为空")
    orig_filename = file.filename or "video.mp4"
    suffix = Path(orig_filename).suffix or ".mp4"

    def _sse(event: str, payload: dict[str, Any]) -> str:
        return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

    def event_stream():
        try:
            yield _sse("status", {"message": "正在本地轻量压缩视频（保留画面与完整音轨）..."})
            with tempfile.TemporaryDirectory(prefix="fm_qwen_vid_") as tmp_dir:
                src_path = Path(tmp_dir) / f"src{suffix}"
                out_path = Path(tmp_dir) / "compressed.mp4"
                src_path.write_bytes(content_bytes)

                ff_cmd = [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(src_path),
                    "-vf",
                    "scale='min(480,iw)':-2,fps=1",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "34",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "24k",
                    "-ac",
                    "1",
                    "-movflags",
                    "+faststart",
                    str(out_path),
                ]
                try:
                    proc = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=120)
                    if proc.returncode != 0 or not out_path.exists():
                        yield _sse("error", {"detail": f"FFmpeg 视频压缩失败：{proc.stderr[-240:]}"})
                        return
                except FileNotFoundError:
                    yield _sse("error", {"detail": "服务器未安装 ffmpeg，无法压缩原生视频"})
                    return
                except subprocess.TimeoutExpired:
                    yield _sse("error", {"detail": "视频压缩超时，请尝试更短的视频"})
                    return

                comp_bytes = out_path.read_bytes()
                size_mb = round(len(comp_bytes) / (1024 * 1024), 2)
                if len(comp_bytes) > 7.5 * 1024 * 1024:
                    yield _sse(
                        "error",
                        {"detail": f"压缩后视频仍为 {size_mb} MB（超过 7.5 MB Base64 直传限制），请裁剪为 5 分钟以内后再试。"},
                    )
                    return
                video_b64 = base64.b64encode(comp_bytes).decode("ascii")

            yield _sse("status", {"message": f"压缩完成（{size_mb} MB），正在调用 {model} 流式深度拆解..."})

            mins = int(duration_sec // 60)
            secs = int(duration_sec % 60)
            dur_label = f"{mins:02d}:{secs:02d}" if duration_sec > 0 else "未知"
            extra_meta = (
                f"前端算法检测切镜次数：{scene_count} 次（仅供参考，请结合完整视频画面与音轨判断真实节奏）。"
                if scene_count > 0
                else ""
            )
            user_prompt = build_native_video_style_prompt(
                video_title=video_title or orig_filename,
                video_duration=dur_label,
                extra_meta=extra_meta,
            )

            endpoint = f"{base_url}/chat/completions"
            payload: dict[str, Any] = {
                "model": model,
                "stream": True,
                "temperature": 0.4,
                "max_tokens": 1600,
                "messages": [
                    {"role": "system", "content": NATIVE_VIDEO_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": [
                            {"type": "video_url", "video_url": {"url": f"data:video/mp4;base64,{video_b64}"}},
                            {"type": "text", "text": user_prompt},
                        ],
                    },
                ],
            }
            if "omni" in model.lower():
                payload["modalities"] = ["text"]

            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }

            chunks: list[str] = []
            http_req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(http_req, timeout=180) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        obj = json.loads(data_str)
                        delta = (obj.get("choices") or [{}])[0].get("delta") or {}
                        txt = delta.get("content") or ""
                        if txt:
                            chunks.append(txt)
                            yield _sse("delta", {"text": txt})
                    except Exception:
                        continue

            markdown = "".join(chunks).strip()
            if not markdown:
                yield _sse("error", {"detail": "通义千问原生视频模型返回内容为空，请稍后重试"})
                return
            yield _sse(
                "done",
                {
                    "markdown": markdown,
                    "model": model,
                    "prompt_version": NATIVE_VIDEO_PROMPT_VERSION,
                    "compressed_mb": size_mb,
                },
            )
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            try:
                err_json = json.loads(err_body)
                err_body = err_json.get("error", {}).get("message") or err_json.get("detail") or err_body
            except Exception:
                pass
            yield _sse("error", {"detail": f"通义千问原生视频模型调用失败（HTTP {exc.code}）：{err_body}"})
        except Exception as exc:
            yield _sse("error", {"detail": f"通义千问原生视频模型请求异常：{exc}"})

    return StreamingResponse(event_stream(), media_type="text/event-stream")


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
def clear_cache(request: Request) -> dict[str, Any]:
    _require_admin_in_public_mode(request, "清理服务端共享临时缓存")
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
    if is_public_mode():
        raise HTTPException(status_code=403, detail="公网部署模式已禁用服务端本机目录选择功能")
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




# Register modular APIRouters (imported at bottom to avoid circular imports)
from .routes.script_studio import (  # noqa: E402
    get_script_history_content,
    list_script_creators,
    list_script_history,
    router as script_studio_router,
)
from .routes.drama_studio import router as drama_studio_router  # noqa: E402
from .routes.quota import router as quota_router  # noqa: E402
from .routes.auth import router as auth_router  # noqa: E402
from .routes.cocreate import router as cocreate_router  # noqa: E402
from .routes.ops_admin import router as ops_admin_router  # noqa: E402
from .routes.code_video import router as code_video_router  # noqa: E402

app.include_router(script_studio_router)
app.include_router(drama_studio_router)
app.include_router(quota_router)
app.include_router(auth_router)
app.include_router(cocreate_router)
app.include_router(ops_admin_router)
app.include_router(code_video_router)
