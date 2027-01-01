"""代码视频工坊（Code Video Studio）完整 FastAPI 路由模块。

提供环境探测、全量风格扫描、项目 CRUD、纯文案/脚本/剧情导入、
基础图片上传与图-镜绑定、TTS 配音、AI 初始代码生成与零 API Prompt 导出、
按时间片段 AI 局部微创修复、自动质检 Lint、版本快照回滚、渲染与静态文件安全预览。
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from ...code_video import (
    AspectRatio,
    CodeVideoStore,
    LintIssue,
    RenderTaskConfig,
    SegmentPatchRequest,
    ShotSegment,
    build_chat_edit_prompt,
    build_copy_copilot_system_prompt,
    build_global_fix_prompt,
    build_initial_code_prompt,
    build_render_command,
    check_code_video_environment,
    collect_render_outputs,
    ensure_style_head_tags,
    execute_segment_patch_loop,
    export_zero_api_prompt,
    extract_copy_plan_from_reply,
    extract_html_from_llm_response,
    get_bb_video_root,
    init_bb_project,
    list_shot_anchors,
    list_styles,
    load_timeline,
    parse_render_progress_line,
    parse_tts_progress_line,
    render_segment_preview,
    resolve_segment_preview_window,
    run_assets,
    run_check,
    run_render,
    run_tts,
    stream_cmd_lines,
    sync_style_runtime_lib,
    translate_drama_episode_to_code_video,
    translate_raw_copy_to_code_video,
    translate_script_plan_to_code_video,
)
from ...code_video.env_check import PROJECT_ROOT
from ...code_video.reference import resolve_reference_context
from ...code_video.schemas import ReferenceContext
from ...code_video.service import (
    CodeVideoServiceError,
    build_shot_segments as _svc_build_shot_segments,
    call_configured_llm as _svc_call_configured_llm,
    create_project_atomically as _svc_create_project_atomically,
    format_lint_messages as _svc_format_lint_messages,
    normalize_check_issues as _svc_normalize_check_issues,
    sanitize_starter_l1_placeholder as _svc_sanitize_starter_l1_placeholder,
    stream_configured_llm as _svc_stream_configured_llm,
)
from ...core.sse import SSE_HEADERS as _CORE_SSE_HEADERS, format_sse_event
from ...code_video.translator import (
    translate_drama_episode_with_source_plan,
    translate_raw_copy_with_source_plan,
    translate_script_plan_with_source_plan,
)
from ...code_video.validator import validate_project_candidate

router = APIRouter(prefix="/api/code-video", tags=["code-video"])

_store = CodeVideoStore()


def get_code_video_store() -> CodeVideoStore:
    """获取代码视频项目存储实例。"""
    return _store


def _get_reports_root() -> Path:
    """获取授权的分镜报告根目录（默认 PROJECT_ROOT/output）。"""
    return PROJECT_ROOT / "output"


# ------------------------------------------------------------------
# 请求模型定义
# ------------------------------------------------------------------


class CreateProjectRequest(BaseModel):
    title: str = Field(default="未命名代码视频", min_length=1)
    style_id: str = Field(default="whiteboard")
    workflow_mode: Literal["explainer", "promo"] = Field(default="explainer")
    lang: str = Field(default="zh-CN")
    voice: str = Field(default="zh-CN-XiaoxiaoNeural")
    bgm: str | bool = Field(default="bright")


class ImportCopyRequest(BaseModel):
    title: str = Field(default="")
    raw_text: str = Field(min_length=1)
    style_id: str = Field(default="whiteboard")
    workflow_mode: Literal["explainer", "promo"] = Field(default="explainer")
    lang: str = Field(default="zh-CN")
    voice: str = Field(default="zh-CN-XiaoxiaoNeural")
    rate: str = Field(default="+0%")
    bgm: str | bool = Field(default="bright")
    auto_tts: bool = Field(default=False)
    reference_context: ReferenceContext | dict[str, Any] | None = None


class ReferencePreviewRequest(BaseModel):
    """参考来源独立预览请求（仅服务端解析与摘要预估，不调用收费模型）。"""

    reference_context: ReferenceContext | dict[str, Any]


class CopyCopilotMessage(BaseModel):
    """AI 导演多轮策划对话单条消息。"""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class CopyCopilotRequest(BaseModel):
    """代码视频工坊「AI 导演多轮策划」流式对话请求。"""

    messages: list[CopyCopilotMessage] = Field(min_length=1)
    current_title: str = Field(default="")
    current_style_id: str = Field(default="")
    current_copy: str = Field(default="")
    workflow_mode: Literal["explainer", "promo"] = Field(default="explainer")


class ImportScriptRequest(BaseModel):
    plan: dict[str, Any]
    style_id: str = Field(default="whiteboard")
    style_fingerprint: dict[str, Any] | None = None
    voice: str = Field(default="zh-CN-XiaoxiaoNeural")
    bgm: str | bool = Field(default="bright")
    reference_context: ReferenceContext | dict[str, Any] | None = None


class ImportDramaRequest(BaseModel):
    episode: dict[str, Any]
    characters: list[dict[str, Any]] | None = None
    style_id: str = Field(default="chat")
    bgm: str | bool = Field(default="calm")
    reference_context: ReferenceContext | dict[str, Any] | None = None


class SwitchStyleRequest(BaseModel):
    style_id: str = Field(min_length=1)
    expected_revision: int | None = Field(default=None, ge=1)


class RestoreSnapshotRequest(BaseModel):
    expected_revision: int | None = Field(default=None, ge=1)


class UpdateAssetRequest(BaseModel):
    caption: str | None = None
    bound_shot_ids: list[str] | None = None


class GenerateCodeRequest(BaseModel):
    mode: Literal["api", "export_prompt"] = "api"
    extra_instruction: str = ""


class ApplyHtmlRequest(BaseModel):
    html_content: str = Field(min_length=10)
    note: str = Field(default="回填外部 AI 生成的代码")


class GlobalFixRequest(BaseModel):
    """浏览器运行时报错或 --check 质检错误的一键 AI 全局修复请求。"""

    error_message: str = Field(default="")
    extra_instruction: str = Field(default="")
    include_check: bool = Field(default=True)
    aspect: AspectRatio = Field(default="16:9")
    max_retries: int = Field(default=3, ge=1, le=5)
    offline: bool = Field(default=False)


class CheckRequest(BaseModel):
    aspect: AspectRatio = "16:9"
    offline: bool = False


class SegmentPreviewRequest(BaseModel):
    shot_id: str = ""
    start_sec: float | None = None
    end_sec: float | None = None
    aspect: AspectRatio = "16:9"
    offline: bool = False


# ------------------------------------------------------------------
# 内部辅助函数
# ------------------------------------------------------------------


def _call_configured_llm(system_prompt: str, user_prompt: str) -> str:
    """复用公共大模型底座发起同步调用（薄转发至 code_video.service）。"""
    return _svc_call_configured_llm(system_prompt, user_prompt)


def _sanitize_starter_l1_placeholder(store: CodeVideoStore, project_id: str, first_id: str) -> None:
    """薄转发至 code_video.service.sanitize_starter_l1_placeholder。"""
    _svc_sanitize_starter_l1_placeholder(store, project_id, first_id)


def _create_project_atomically(
    store: CodeVideoStore,
    *,
    title: str,
    style_id: str,
    workflow_mode: str = "explainer",
    lang: str = "zh-CN",
    source_type: Literal["blank", "raw_copy", "script_studio", "drama_studio"] = "blank",
    voice: str = "zh-CN-XiaoxiaoNeural",
    bgm: str | bool = "bright",
    brief_md: str | None = None,
    script_json: dict[str, Any] | None = None,
    source_plan: Any | None = None,
    reference_profile: dict[str, Any] | None = None,
    auto_tts: bool = False,
    snapshot_note: str = "",
) -> Any:
    """薄转发至 code_video.service.create_project_atomically，并将业务异常映射为 HTTP 500。"""
    try:
        return _svc_create_project_atomically(
            store,
            title=title,
            style_id=style_id,
            workflow_mode=workflow_mode,
            lang=lang,
            source_type=source_type,
            voice=voice,
            bgm=bgm,
            brief_md=brief_md,
            script_json=script_json,
            source_plan=source_plan,
            reference_profile=reference_profile,
            auto_tts=auto_tts,
            snapshot_note=snapshot_note,
        )
    except CodeVideoServiceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _build_shot_segments(store: CodeVideoStore, project_id: str) -> list[dict[str, Any]]:
    """薄转发至 code_video.service.build_shot_segments。"""
    return _svc_build_shot_segments(store, project_id)


# ------------------------------------------------------------------
# 1. 环境与全量风格
# ------------------------------------------------------------------


@router.get("/env")
def get_environment() -> dict[str, Any]:
    """探测代码视频工坊本地运行环境（Node / Chrome / FFmpeg / edge-tts / 引擎）。"""
    return check_code_video_environment()


@router.get("/styles")
def get_styles(keyword: str = "", category: str = "") -> dict[str, Any]:
    """返回 BB-Video 仓库中动态扫描出的全量风格列表。"""
    items = list_styles(keyword=keyword, category=category)
    return {"total": len(items), "styles": items}


# ------------------------------------------------------------------
# 2. 项目 CRUD 与上游/文案导入
# ------------------------------------------------------------------


@router.get("/projects")
def list_projects() -> dict[str, Any]:
    """列出全部代码视频项目。"""
    items = [p.model_dump() for p in get_code_video_store().list_projects()]
    return {"total": len(items), "projects": items}


@router.post("/projects")
def create_project(req: CreateProjectRequest) -> dict[str, Any]:
    """创建空白代码视频项目并初始化 BB-Video 脚手架（临时目录原子发布）。"""
    store = get_code_video_store()
    project = _create_project_atomically(
        store,
        title=req.title,
        style_id=req.style_id,
        workflow_mode=req.workflow_mode,
        lang=req.lang,
        source_type="blank",
        voice=req.voice,
        bgm=req.bgm,
    )
    return {"ok": True, "project": project.model_dump()}


@router.post("/reference/preview")
def preview_reference_context(req: ReferencePreviewRequest) -> dict[str, Any]:
    """服务端解析参考来源并返回摘要（仅解析与预估，不调用收费模型）。"""
    try:
        profile, summary = resolve_reference_context(
            req.reference_context,
            reports_root=_get_reports_root(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "ok": True,
        "summary": summary.model_dump(),
        "source_revision": profile.get("source_revision", ""),
    }


@router.get("/projects/{project_id}")
def get_project_detail(project_id: str) -> dict[str, Any]:
    """获取单个代码视频项目的完整状态（元信息、镜头列表、基础图片、快照、参考摘要）。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    pdir = store.project_dir(project_id)
    ref_summary = None
    ref_context = None
    ref_path = pdir / "reference_profile.json"
    if ref_path.is_file():
        try:
            ref_data = json.loads(ref_path.read_text(encoding="utf-8"))
            ref_summary = ref_data.get("summary")
            ref_context = ref_data.get("reference_context")
        except Exception:
            pass

    return {
        "project": project.model_dump(),
        "shots": _build_shot_segments(store, project_id),
        "assets": [a.model_dump() for a in store.list_assets(project_id)],
        "snapshots": [s.model_dump() for s in store.list_snapshots(project_id)],
        "reference_summary": ref_summary,
        "reference_context": ref_context,
        "preview_url": f"/api/code-video/projects/{project_id}/files/index.html",
    }


@router.delete("/projects/{project_id}")
def delete_project(project_id: str) -> dict[str, Any]:
    """删除指定代码视频项目。"""
    deleted = get_code_video_store().delete_project(project_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"找不到代码视频项目：{project_id}")
    return {"ok": True, "project_id": project_id}


def _sse_pack(event: str, data: dict[str, Any]) -> str:
    """格式化单条 SSE 事件帧（薄转发至 core.sse.format_sse_event）。"""
    return format_sse_event(event, data)


@router.post("/copy-copilot/stream")
def stream_copy_copilot(req: CopyCopilotRequest) -> StreamingResponse:
    """AI 导演多轮策划助手（SSE 流式输出 + 自动解析拟回填方案卡）。"""
    from ..server import _load_settings, _resolve_llm_api_key

    settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(settings)
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="尚未配置大模型 API Key，请先在右上角「模型设置」中填写（或配置环境变量 FRAMEMIND_LLM_API_KEY / DEEPSEEK_API_KEY）。",
        )

    base_url = str(settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = str(settings.get("llm_model") or "deepseek-chat").strip()
    endpoint = f"{base_url}/v1/chat/completions" if not base_url.endswith("/v1") else f"{base_url}/chat/completions"

    system_prompt = build_copy_copilot_system_prompt(
        current_title=req.current_title,
        current_style_id=req.current_style_id,
        current_copy=req.current_copy,
        workflow_mode=req.workflow_mode,
    )
    # 保留最近 20 轮对话上下文，避免超长对话 token 溢出
    chat_messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for msg in req.messages[-20:]:
        chat_messages.append({"role": msg.role, "content": msg.content})

    payload = json.dumps({
        "model": model,
        "messages": chat_messages,
        "temperature": 0.6,
        "max_tokens": 4096,
        "stream": True,
    }).encode("utf-8")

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
        yield _sse_pack("meta", {"model": model})
        content_chunks: list[str] = []
        finish_reason = "unknown"
        try:
            with urllib.request.urlopen(http_req, timeout=180) as resp:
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
                        yield _sse_pack("reasoning", {"text": reasoning})
                    content = delta.get("content")
                    if content:
                        content_chunks.append(content)
                        yield _sse_pack("delta", {"text": content})

            full_text = "".join(content_chunks).strip()
            display_text, plan = extract_copy_plan_from_reply(full_text)
            yield _sse_pack(
                "done",
                {
                    "model": model,
                    "finish_reason": finish_reason,
                    "raw_text": full_text,
                    "display_text": display_text,
                    "plan": plan,
                },
            )
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            yield _sse_pack("error", {"detail": f"大模型接口报错 ({exc.code}): {err_body[:300]}"})
        except Exception as exc:
            yield _sse_pack("error", {"detail": f"请求大模型失败: {exc}"})

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/projects/import-copy")
def import_raw_copy(req: ImportCopyRequest) -> dict[str, Any]:
    """从纯文本 / Markdown 文案一键拆镜创建代码视频项目（临时目录原子发布）。"""
    normalized_bgm: str | bool = (
        False if (req.bgm is False or str(req.bgm).strip().lower() in ("false", "none", "")) else str(req.bgm).strip()
    )
    try:
        brief_md, script_json, source_plan = translate_raw_copy_with_source_plan(
            req.raw_text,
            title=req.title,
            voice=req.voice,
            rate=req.rate,
            bgm=normalized_bgm,
            style_id=req.style_id,
            workflow_mode=req.workflow_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ref_profile: dict[str, Any] | None = None
    if req.reference_context is not None:
        try:
            ref_profile, _ = resolve_reference_context(req.reference_context, reports_root=_get_reports_root())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    title = req.title.strip() or source_plan.title or "导入文案项目"
    store = get_code_video_store()
    project = _create_project_atomically(
        store,
        title=title,
        style_id=req.style_id,
        workflow_mode=req.workflow_mode,
        lang=req.lang,
        source_type="raw_copy",
        voice=req.voice,
        bgm=normalized_bgm,
        brief_md=brief_md,
        script_json=script_json,
        source_plan=source_plan,
        reference_profile=ref_profile,
        auto_tts=req.auto_tts,
        snapshot_note="导入纯文案并完成自动拆镜",
    )
    return {"ok": True, "project": project.model_dump(), "shots": _build_shot_segments(store, project.project_id)}


@router.post("/projects/import-script")
def import_from_script_studio(req: ImportScriptRequest) -> dict[str, Any]:
    """从脚本创作工坊（Script Studio）一键导入创建代码视频项目（临时目录原子发布）。"""
    try:
        brief_md, script_json, source_plan = translate_script_plan_with_source_plan(
            req.plan,
            voice=req.voice,
            bgm=req.bgm,
            style_fingerprint=req.style_fingerprint,
            style_id=req.style_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ref_profile: dict[str, Any] | None = None
    if req.reference_context is not None:
        try:
            ref_profile, _ = resolve_reference_context(req.reference_context, reports_root=_get_reports_root())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    titles = req.plan.get("title_suggestions") or [source_plan.title or "脚本导入视频"]
    store = get_code_video_store()
    project = _create_project_atomically(
        store,
        title=str(titles[0]),
        style_id=req.style_id,
        source_type="script_studio",
        voice=req.voice,
        bgm=req.bgm,
        brief_md=brief_md,
        script_json=script_json,
        source_plan=source_plan,
        reference_profile=ref_profile,
        snapshot_note="从脚本工坊导入",
    )
    return {"ok": True, "project": project.model_dump(), "shots": _build_shot_segments(store, project.project_id)}


@router.post("/projects/import-drama")
def import_from_drama_studio(req: ImportDramaRequest) -> dict[str, Any]:
    """从剧情工坊（Drama Studio）一键导入多角色代码视频项目（临时目录原子发布）。"""
    try:
        brief_md, script_json, source_plan = translate_drama_episode_with_source_plan(
            req.episode,
            characters=req.characters,
            bgm=req.bgm,
            style_id=req.style_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ref_profile: dict[str, Any] | None = None
    if req.reference_context is not None:
        try:
            ref_profile, _ = resolve_reference_context(req.reference_context, reports_root=_get_reports_root())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    title = str(req.episode.get("episode_title") or req.episode.get("title") or source_plan.title or "剧情导入视频")
    store = get_code_video_store()
    project = _create_project_atomically(
        store,
        title=title,
        style_id=req.style_id,
        source_type="drama_studio",
        bgm=req.bgm,
        brief_md=brief_md,
        script_json=script_json,
        source_plan=source_plan,
        reference_profile=ref_profile,
        snapshot_note="从剧情工坊导入多角色剧本",
    )
    return {"ok": True, "project": project.model_dump(), "shots": _build_shot_segments(store, project.project_id)}


@router.post("/projects/{project_id}/style")
def switch_project_style(project_id: str, req: SwitchStyleRequest) -> dict[str, Any]:
    """切换项目视觉风格并同步刷新 BB-Video 运行时及 index.html <head> 依赖。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if req.expected_revision is not None and project.revision != req.expected_revision:
        raise HTTPException(
            status_code=409,
            detail=f"版本冲突：期望修订号 {req.expected_revision}，当前为 {project.revision}",
        )

    store.create_snapshot(project_id, note=f"切换风格前备份（{project.style_id} -> {req.style_id}）")
    try:
        updated = store.update_project(
            project_id,
            style_id=req.style_id,
            expected_revision=req.expected_revision,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    pdir = store.project_dir(project_id)
    sync_style_runtime_lib(pdir, req.style_id)
    # 同步刷新 index.html 的 <head> 依赖标签，从源头避免旧风格脚本残留导致 ReferenceError
    current_html = store.read_project_file(project_id, "index.html")
    if current_html.strip():
        fixed_html = ensure_style_head_tags(current_html, req.style_id, project_dir=pdir)
        if fixed_html != current_html:
            store.write_project_file(project_id, "index.html", fixed_html)
            updated = store.get_project(project_id)
    return {"ok": True, "project": updated.model_dump()}


# ------------------------------------------------------------------
# 3. 基础图片素材上传、图-镜绑定与预处理
# ------------------------------------------------------------------


@router.post("/projects/{project_id}/assets")
async def upload_project_asset(
    project_id: str,
    file: UploadFile = File(...),
    caption: str = Form(default=""),
    bound_shot_ids: str = Form(default=""),
) -> dict[str, Any]:
    """上传基础图片并自动调用 assets.mjs 生成 assets/manifest.js。"""
    store = get_code_video_store()
    raw = await file.read()
    shot_list = [s.strip() for s in bound_shot_ids.split(",") if s.strip()]
    try:
        asset = store.add_asset(
            project_id,
            filename=file.filename or "image.png",
            raw_bytes=raw,
            caption=caption,
            bound_shot_ids=shot_list,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    res, manifest = run_assets(store.project_dir(project_id))
    return {
        "ok": True,
        "asset": asset.model_dump(),
        "manifest_ready": bool(res.ok and manifest is not None),
    }


@router.patch("/projects/{project_id}/assets/{asset_id}")
def update_project_asset(project_id: str, asset_id: str, req: UpdateAssetRequest) -> dict[str, Any]:
    """更新基础图片的说明文字或绑定的镜头 ID 列表。"""
    try:
        asset = get_code_video_store().update_asset(
            project_id,
            asset_id,
            caption=req.caption,
            bound_shot_ids=req.bound_shot_ids,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True, "asset": asset.model_dump()}


@router.delete("/projects/{project_id}/assets/{asset_id}")
def delete_project_asset(project_id: str, asset_id: str) -> dict[str, Any]:
    """删除基础图片并刷新 assets/manifest.js。"""
    store = get_code_video_store()
    if not store.delete_asset(project_id, asset_id):
        raise HTTPException(status_code=404, detail=f"找不到基础图片：{asset_id}")
    run_assets(store.project_dir(project_id))
    return {"ok": True, "asset_id": asset_id}


# ------------------------------------------------------------------
# 4. TTS 配音、AI 初始代码生成与按时间片段局部微创修复
# ------------------------------------------------------------------


@router.post("/projects/{project_id}/tts")
def synthesize_tts(project_id: str) -> dict[str, Any]:
    """运行 edge-tts 生成旁白音频与词级时间轴 timeline.json。"""
    store = get_code_video_store()
    pdir = store.project_dir(project_id)
    res, tl = run_tts(pdir)
    if not res.ok:
        raise HTTPException(status_code=500, detail=f"语音合成失败：{res.stderr or res.stdout}")
    if tl.get("duration"):
        store.update_project(project_id, duration_sec=float(tl["duration"]))
    first_id = str((tl.get("lines") or [{}])[0].get("id") or "")
    _sanitize_starter_l1_placeholder(store, project_id, first_id)
    return {"ok": True, "timeline": tl, "shots": _build_shot_segments(store, project_id)}


@router.post("/projects/{project_id}/generate-code")
def generate_initial_code(project_id: str, req: GenerateCodeRequest) -> dict[str, Any]:
    """生成初始视频代码（支持直接调用 LLM API 或导出零 API Prompt）。"""
    store = get_code_video_store()
    project = store.get_project(project_id)
    pdir = store.project_dir(project_id)
    sync_style_runtime_lib(pdir, project.style_id)
    sys_p, usr_p = build_initial_code_prompt(
        style_id=project.style_id,
        brief_md=store.read_project_file(project_id, "brief.md"),
        timeline_data=load_timeline(pdir),
        starter_html=store.read_project_file(project_id, "index.html"),
        assets=store.list_assets(project_id),
        extra_instruction=req.extra_instruction,
        workflow_mode=project.workflow_mode,
    )
    if req.mode == "export_prompt":
        return {"ok": True, "mode": "export_prompt", "prompt": export_zero_api_prompt(sys_p, usr_p)}

    store.create_snapshot(project_id, note="AI 初始代码生成前备份")
    try:
        raw_reply = _call_configured_llm(sys_p, usr_p)
        html_code = ensure_style_head_tags(
            extract_html_from_llm_response(raw_reply),
            project.style_id,
            project_dir=pdir,
        )
        store.write_project_file(project_id, "index.html", html_code)

        # 使用统一质检服务校验候选版（含结构锚点 + 进程退出码 + 错误分类）
        chk = validate_project_candidate(
            pdir,
            aspect=project.aspect_ratio,
            offline=True,
            workflow_mode=project.workflow_mode,
            check_fn=run_check,
        )
        if not chk.ok and chk.retry_category in ("code", "structure"):
            feedback = "\n".join(f"- {r}" for r in chk.blocking_reasons[:12])
            fix_prompt = (
                f"{usr_p}\n\n## 上一版代码质检发现以下运行时错误、锚点缺失或排版问题（请全部修正并输出完整 HTML）：\n"
                f"```text\n{feedback}\n```"
            )
            raw_reply2 = _call_configured_llm(sys_p, fix_prompt)
            html_code = ensure_style_head_tags(
                extract_html_from_llm_response(raw_reply2),
                project.style_id,
                project_dir=pdir,
            )
            store.write_project_file(project_id, "index.html", html_code)
            chk = validate_project_candidate(
                pdir,
                aspect=project.aspect_ratio,
                offline=True,
                workflow_mode=project.workflow_mode,
                check_fn=run_check,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"AI 代码生成失败：{exc}") from exc

    return {
        "ok": chk.ok,
        "status": chk.status,
        "mode": "api",
        "check_result": chk.model_dump(),
        "shots": _build_shot_segments(store, project_id),
    }


@router.get("/projects/{project_id}/source")
def get_project_source(project_id: str) -> dict[str, Any]:
    """读取项目当前 index.html 源码，供前端快捷查看与手动编辑。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "ok": True,
        "project_id": project_id,
        "style_id": project.style_id,
        "html_content": store.read_project_file(project_id, "index.html"),
    }


@router.post("/projects/{project_id}/apply-html")
def apply_external_html(project_id: str, req: ApplyHtmlRequest) -> dict[str, Any]:
    """回填用户在外部 AI 或内置源码编辑器修改的 index.html 代码，并执行统一结构与运行时校验。"""
    store = get_code_video_store()
    project = store.get_project(project_id)
    pdir = store.project_dir(project_id)
    store.create_snapshot(project_id, note=req.note)
    try:
        html_code = extract_html_from_llm_response(req.html_content)
    except ValueError:
        html_code = req.html_content
    html_code = ensure_style_head_tags(html_code, project.style_id, project_dir=pdir)
    store.write_project_file(project_id, "index.html", html_code)
    chk = validate_project_candidate(
        pdir,
        aspect=project.aspect_ratio,
        offline=True,
        workflow_mode=project.workflow_mode,
        check_fn=run_check,
        require_timeline=False,
    )
    return {
        "ok": chk.ok,
        "status": chk.status,
        "check_result": chk.model_dump(),
        "shots": _build_shot_segments(store, project_id),
        "snapshots": [s.model_dump() for s in store.list_snapshots(project_id)],
    }


def _normalize_check_issues(res: Any, issues: list[LintIssue]) -> tuple[list[LintIssue], str]:
    """薄转发至 code_video.service.normalize_check_issues。"""
    return _svc_normalize_check_issues(res, issues)


def _format_lint_messages(issues: list[LintIssue]) -> list[str]:
    """薄转发至 code_video.service.format_lint_messages。"""
    return _svc_format_lint_messages(issues)


@router.post("/projects/{project_id}/fix-runtime")
def fix_runtime_errors(project_id: str, req: GlobalFixRequest) -> dict[str, Any]:
    """一键 AI 全局修复（确定性预修 + 最多 3 轮真自愈闭环 + 硬崩溃兜底检测）。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    pdir = store.project_dir(project_id)
    snap = store.create_snapshot(project_id, note="一键 AI 全局修复前备份")

    # 第 0 轮：确定性预修复（同步 lib/* 运行时 + 补齐 <head> 含 importmap/CSS/timeline.js）
    sync_style_runtime_lib(pdir, project.style_id)
    current_html = store.read_project_file(project_id, "index.html")
    pre_synced_html = ensure_style_head_tags(current_html, project.style_id, project_dir=pdir)
    if pre_synced_html != current_html:
        store.write_project_file(project_id, "index.html", pre_synced_html)
        current_html = pre_synced_html

    post_res, raw_issues = run_check(pdir, aspect=req.aspect, offline=req.offline)
    post_issues, raw_detail = _normalize_check_issues(post_res, raw_issues)
    remaining_errors = sum(1 for i in post_issues if i.level == "error")

    # 若确定性预修复后已彻底通过质检，且用户未提出额外改写要求，则零 Token 秒修返回
    if post_res.ok and remaining_errors == 0 and not req.extra_instruction.strip():
        return {
            "ok": True,
            "check_ok": True,
            "attempts": 0,
            "fixed_by": "deterministic",
            "snapshot_id": snap.snapshot_id,
            "remaining_errors": 0,
            "warning_count": sum(1 for i in post_issues if i.level == "warning"),
            "issues": [i.model_dump() for i in post_issues],
            "check_error_detail": "",
            "shots": _build_shot_segments(store, project_id),
            "snapshots": [s.model_dump() for s in store.list_snapshots(project_id)],
        }

    # 第 1~N 轮：真正的 AI 多轮自愈闭环（每轮把最新报错与质检结果回喂给大模型）
    brief_md = store.read_project_file(project_id, "brief.md")
    timeline_data = load_timeline(pdir)
    attempts = 0
    browser_err = req.error_message.strip()

    for round_idx in range(1, req.max_retries + 1):
        attempts = round_idx
        lint_messages = _format_lint_messages(post_issues) if req.include_check else []
        combined_err_parts: list[str] = []
        if round_idx == 1 and browser_err:
            combined_err_parts.append(f"【前端预览报错】\n{browser_err}")
        if not post_res.ok and raw_detail:
            combined_err_parts.append(f"【第 {round_idx - 1} 轮 --check 硬崩溃输出】\n{raw_detail}")
        combined_err = "\n\n".join(combined_err_parts)

        sys_p, usr_p = build_global_fix_prompt(
            style_id=project.style_id,
            current_html=current_html,
            brief_md=brief_md,
            timeline_data=timeline_data,
            error_message=combined_err,
            lint_issues=lint_messages,
            extra_instruction=req.extra_instruction,
        )
        try:
            raw_reply = _call_configured_llm(sys_p, usr_p)
            fixed_html = ensure_style_head_tags(
                extract_html_from_llm_response(raw_reply),
                project.style_id,
                project_dir=pdir,
            )
            store.write_project_file(project_id, "index.html", fixed_html)
            current_html = fixed_html
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"AI 全局修复第 {round_idx} 轮失败：{exc}") from exc

        post_res, raw_issues = run_check(pdir, aspect=req.aspect, offline=req.offline)
        post_issues, raw_detail = _normalize_check_issues(post_res, raw_issues)
        remaining_errors = sum(1 for i in post_issues if i.level == "error")
        if post_res.ok and remaining_errors == 0:
            break

    passed = bool(post_res.ok and remaining_errors == 0)
    return {
        "ok": passed,
        "check_ok": post_res.ok,
        "attempts": attempts,
        "fixed_by": "ai",
        "snapshot_id": snap.snapshot_id,
        "remaining_errors": remaining_errors,
        "warning_count": sum(1 for i in post_issues if i.level == "warning"),
        "issues": [i.model_dump() for i in post_issues],
        "check_error_detail": "" if passed else raw_detail[:1200],
        "shots": _build_shot_segments(store, project_id),
        "snapshots": [s.model_dump() for s in store.list_snapshots(project_id)],
    }


class ChatEditMessage(BaseModel):
    role: Literal["user", "assistant"] = "user"
    content: str = ""


class ChatEditRequest(BaseModel):
    messages: list[ChatEditMessage] = Field(default_factory=list)
    shot_ids: list[str] = Field(default_factory=list)
    aspect: AspectRatio = "16:9"
    auto_check: bool = True
    offline: bool = True


@router.post("/projects/{project_id}/chat-edit/stream")
def chat_edit_video_stream(project_id: str, req: ChatEditRequest) -> StreamingResponse:
    """多镜头 / 全局 AI 对话式修改（流式输出 + 自动快照 + 可选 --check 质检）。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not any(m.role == "user" and m.content.strip() for m in req.messages):
        raise HTTPException(status_code=400, detail="请至少输入一条修改需求")

    pdir = store.project_dir(project_id)
    shot_ids = [s.strip() for s in req.shot_ids if s and s.strip()]
    scope_label = f"{len(shot_ids)} 个镜头" if shot_ids else "全片全局"

    def _gen():
        snap = store.create_snapshot(project_id, note=f"AI 对话改片前备份（{scope_label}）")
        yield _sse_pack(
            "progress",
            {"percent": 8, "stage": f"已备份快照 {snap.snapshot_id}，正在组装上下文（{scope_label}）..."},
        )

        sync_style_runtime_lib(pdir, project.style_id)
        current_html = store.read_project_file(project_id, "index.html")
        brief_md = store.read_project_file(project_id, "brief.md")
        timeline_data = load_timeline(pdir)

        sys_p, usr_p = build_chat_edit_prompt(
            style_id=project.style_id,
            current_html=current_html,
            brief_md=brief_md,
            timeline_data=timeline_data,
            messages=[m.model_dump() for m in req.messages],
            selected_shot_ids=shot_ids,
            assets=store.list_assets(project_id),
        )

        yield _sse_pack("progress", {"percent": 18, "stage": f"正在流式调用 AI 修改（{scope_label}）..."})

        buf = ""
        last_emit = 0
        try:
            for kind, text in _stream_configured_llm(sys_p, usr_p, temperature=0.25, max_tokens=16384):
                if kind == "delta":
                    buf += text
                    if len(buf) - last_emit >= 280:
                        last_emit = len(buf)
                        pct = min(82, 18 + int(min(1.0, len(buf) / 9000.0) * 64))
                        yield _sse_pack(
                            "progress",
                            {"percent": pct, "stage": f"AI 正在重写代码（已生成 {len(buf)} 字符）..."},
                        )
        except Exception as exc:
            yield _sse_pack("error", {"message": f"AI 对话修改失败：{exc}"})
            return

        new_html = extract_html_from_llm_response(buf)
        if not new_html or "<html" not in new_html.lower():
            yield _sse_pack("error", {"message": "AI 返回内容未包含完整 HTML 代码，请重试或换一种表述。"})
            return

        # 提取代码块之前的简短中文说明作为对话回复
        reply_text = buf.split("```")[0].strip()
        if not reply_text:
            reply_text = f"已完成（{scope_label}）画面与代码调整，并自动刷新预览。"

        new_html = ensure_style_head_tags(new_html, project.style_id, project_dir=pdir)
        store.write_project_file(project_id, "index.html", new_html)

        check_ok = True
        post_issues: list[LintIssue] = []
        remaining_errors = 0
        if req.auto_check:
            yield _sse_pack("progress", {"percent": 88, "stage": "代码已写入，正在运行 --check 自动质检..."})
            post_res, raw_issues = run_check(pdir, aspect=req.aspect, offline=req.offline)
            post_issues, _ = _normalize_check_issues(post_res, raw_issues)
            remaining_errors = sum(1 for i in post_issues if i.level == "error")
            check_ok = bool(post_res.ok and remaining_errors == 0)

        yield _sse_pack("progress", {"percent": 100, "stage": "AI 对话修改完成！"})
        yield _sse_pack(
            "done",
            {
                "ok": check_ok,
                "reply": reply_text,
                "scope_label": scope_label,
                "snapshot_id": snap.snapshot_id,
                "remaining_errors": remaining_errors,
                "warning_count": sum(1 for i in post_issues if i.level == "warning"),
                "issues": [i.model_dump() for i in post_issues],
                "shots": _build_shot_segments(store, project_id),
                "snapshots": [s.model_dump() for s in store.list_snapshots(project_id)],
            },
        )

    return StreamingResponse(_gen(), media_type="text/event-stream")


@router.post("/projects/{project_id}/patch-segment")
def patch_video_segment(project_id: str, req: SegmentPatchRequest) -> dict[str, Any]:
    """核心亮点：按时间片段执行 AI 局部微创修复（自动快照 + 增量 TTS + --check 自愈）。"""
    store = get_code_video_store()
    try:
        result = execute_segment_patch_loop(
            store,
            project_id,
            req,
            llm_caller=_call_configured_llm,
        )
    except (ValueError, KeyError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"片段局部修复失败：{exc}") from exc

    result["shots"] = _build_shot_segments(store, project_id)
    result["snapshots"] = [s.model_dump() for s in store.list_snapshots(project_id)]
    return result


# ------------------------------------------------------------------
# 5. 自动质检 Lint、版本回滚与渲染
# ------------------------------------------------------------------


@router.post("/projects/{project_id}/check")
def check_project(project_id: str, req: CheckRequest) -> dict[str, Any]:
    """运行统一质检服务并返回结构化 CheckResult 与问题列表。"""
    store = get_code_video_store()
    project = store.get_project(project_id)
    pdir = store.project_dir(project_id)
    chk = validate_project_candidate(
        pdir,
        aspect=req.aspect,
        offline=req.offline,
        workflow_mode=project.workflow_mode,
        check_fn=run_check,
        require_timeline=False,
    )
    all_issues = chk.errors + chk.warnings
    return {
        "ok": chk.ok,
        "status": chk.status,
        "check_result": chk.model_dump(),
        "issues": [i.model_dump() for i in all_issues],
        "error_count": len(chk.errors),
        "warning_count": len(chk.warnings),
        "check_error_detail": "" if chk.ok else chk.summary[:1200],
    }


@router.get("/projects/{project_id}/snapshots")
def list_project_snapshots(project_id: str) -> dict[str, Any]:
    """列出项目全部版本快照。"""
    snaps = [s.model_dump() for s in get_code_video_store().list_snapshots(project_id)]
    return {"snapshots": snaps}


@router.post("/projects/{project_id}/snapshots/{snapshot_id}/restore")
def restore_project_snapshot(
    project_id: str,
    snapshot_id: str,
    req: RestoreSnapshotRequest | None = None,
) -> dict[str, Any]:
    """一键无损回滚到指定历史快照。"""
    store = get_code_video_store()
    expected_rev = req.expected_revision if req is not None else None
    try:
        snap = store.restore_snapshot(project_id, snapshot_id, expected_revision=expected_rev)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    project = store.get_project(project_id)
    return {
        "ok": True,
        "project": project.model_dump(),
        "restored": snap.model_dump(),
        "shots": _build_shot_segments(store, project_id),
    }


@router.post("/projects/{project_id}/render")
def render_project_video(project_id: str, cfg: RenderTaskConfig) -> dict[str, Any]:
    """渲染代码视频（支持草稿、局部区间、16:9 / 9:16 / 1:1 多画幅）。"""
    pdir = get_code_video_store().project_dir(project_id)
    res, outputs = run_render(pdir, cfg)
    if not res.ok:
        raise HTTPException(status_code=500, detail=f"视频渲染失败：{res.stderr or res.stdout}")
    return {
        "ok": True,
        "outputs": {k: f"/api/code-video/projects/{project_id}/files/{v}" for k, v in outputs.items()},
    }


@router.post("/projects/{project_id}/render-segment")
def render_project_segment_preview(project_id: str, req: SegmentPreviewRequest) -> dict[str, Any]:
    """快速试看渲染单个时间片段（--from/--to --draft）。"""
    pdir = get_code_video_store().project_dir(project_id)
    try:
        res, info = render_segment_preview(
            pdir,
            shot_id=req.shot_id,
            start_sec=req.start_sec,
            end_sec=req.end_sec,
            aspect=req.aspect,
            offline=req.offline,
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not res.ok:
        raise HTTPException(status_code=500, detail=f"片段试看渲染失败：{res.stderr or res.stdout}")
    info["outputs"] = {
        k: f"/api/code-video/projects/{project_id}/files/{v}"
        for k, v in (info.get("outputs") or {}).items()
    }
    return {"ok": True, **info}


# ------------------------------------------------------------------
# 6. 静态文件安全只读预览
# ------------------------------------------------------------------


_PREVIEW_ERROR_PROBE = """<style id="cv-preview-fit-style">
html, body { margin: 0 !important; padding: 0 !important; width: 100% !important; height: 100% !important; overflow: hidden !important; background: #111 !important; }
#stage { transform-origin: top left !important; }
</style>
<script>
(function(){
  if (window.__cvProbeInstalled) return;
  window.__cvProbeInstalled = true;
  function send(msg){
    try { window.parent.postMessage({ type: 'cv_runtime_error', message: String(msg || '') }, window.location.origin); } catch(_) {}
  }
  window.addEventListener('error', function(e){
    var loc = (e.filename ? e.filename.split('/').pop() : 'index.html') + (e.lineno ? ':' + e.lineno : '');
    send((e.error && e.error.stack) || (e.message + ' (' + loc + ')'));
  });
  window.addEventListener('unhandledrejection', function(e){
    var r = e.reason;
    send((r && r.stack) || (r && r.message) || String(r || 'Unhandled Promise Rejection'));
  });
  var origErr = console.error;
  console.error = function(){
    try {
      var text = Array.prototype.slice.call(arguments).map(function(a){
        if (a instanceof Error) return a.stack || a.message;
        return typeof a === 'object' ? JSON.stringify(a) : String(a);
      }).join(' ');
      if (/ReferenceError|TypeError|SyntaxError|RangeError|Error:|Uncaught/i.test(text)) send(text);
    } catch(_) {}
    return origErr.apply(console, arguments);
  };
  function fitStage(){
    var st = document.getElementById('stage');
    if (!st) return;
    var sw = parseFloat(st.style.width) || (window.__composition && window.__composition.width) || st.offsetWidth || 1920;
    var sh = parseFloat(st.style.height) || (window.__composition && window.__composition.height) || st.offsetHeight || 1080;
    if (!sw || !sh) return;
    var vw = window.innerWidth || 1;
    var vh = Math.max(80, (window.innerHeight || 1) - 44);
    var scale = Math.min(vw / sw, vh / sh);
    var left = Math.max(0, (vw - sw * scale) / 2);
    var top = Math.max(0, (vh - sh * scale) / 2);
    st.style.position = 'fixed';
    st.style.left = left + 'px';
    st.style.top = top + 'px';
    st.style.transform = 'scale(' + scale + ')';
  }
  window.addEventListener('message', function(e){
    if (!e || !e.data || e.data.type !== 'cv_seek') return;
    var t = Math.max(0, Number(e.data.time) || 0);
    var slider = document.querySelector('input[type="range"]');
    if (slider) {
      slider.value = String(t);
      slider.dispatchEvent(new Event('input', { bubbles: true }));
    }
    var audio = document.querySelector('audio');
    if (audio && isFinite(t)) {
      try { audio.currentTime = t; } catch(_) {}
    }
    if (typeof window.renderFrame === 'function') {
      try { window.renderFrame(t); } catch(_) {}
    }
  });
  window.addEventListener('resize', fitStage);
  window.addEventListener('DOMContentLoaded', function(){
    fitStage();
    setTimeout(fitStage, 150);
    setTimeout(fitStage, 600);
    if (window.__ready && window.__ready.then) window.__ready.then(fitStage).catch(function(){});
  });
})();
</script>"""


_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}
_SHOT_START_ANCHOR_RE = re.compile(r"//\s*@shot:start\s+id=([a-zA-Z0-9_\-]+)")


def _stream_configured_llm(
    system_prompt: str,
    user_prompt: str,
    *,
    temperature: float = 0.2,
    max_tokens: int = 8192,
) -> Iterator[tuple[str, str]]:
    """薄转发至 code_video.service.stream_configured_llm。"""
    yield from _svc_stream_configured_llm(
        system_prompt,
        user_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
    )


# ------------------------------------------------------------------
# 6. 挂载耗时任务 SSE 实时进度流与静态预览子路由（已拆至 code_video_streams.py）
# ------------------------------------------------------------------
from .code_video_streams import router as _streams_router  # noqa: E402

router.include_router(_streams_router)
