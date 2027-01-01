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
    """复用 FrameMind 全局设置中的 OpenAI 兼容大模型配置发起同步调用。"""
    from ..server import _load_settings, _resolve_llm_api_key

    settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(settings)
    if not api_key:
        raise RuntimeError("尚未配置大模型 API Key，请先在右上角「模型设置」中填写，或改用「零 API 导出 Prompt」模式。")

    base_url = str(settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = str(settings.get("llm_model") or "deepseek-chat").strip()
    url = f"{base_url}/v1/chat/completions" if not base_url.endswith("/v1") else f"{base_url}/chat/completions"

    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("大模型未返回有效内容")
    return str(choices[0].get("message", {}).get("content", ""))


def _sanitize_starter_l1_placeholder(store: CodeVideoStore, project_id: str, first_id: str) -> None:
    """将 BB-Video 初始模板中写死的占位 ID 'l1' 替换为真实首个镜头 ID，彻底避免 l1 not found 报错。"""
    if not first_id or first_id == "l1":
        return
    starter_html = store.read_project_file(project_id, "index.html")
    if starter_html and "'l1'" in starter_html:
        store.write_project_file(project_id, "index.html", starter_html.replace("'l1'", f"'{first_id}'"))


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
    """在隔离临时目录完成 BB-Video 初始化、文件校验与可选 TTS，全部通过后再原子发布项目。"""
    staging_dir = store.create_staging_dir()
    try:
        init_res = init_bb_project(
            staging_dir,
            style_id=style_id,
            lang=lang,
            workflow_mode=workflow_mode,
        )
        if not init_res.ok:
            raise HTTPException(
                status_code=500,
                detail=f"初始化 BB-Video 工程失败：{init_res.stderr or init_res.stdout or '未知错误'}",
            )
        index_file = staging_dir / "index.html"
        if not index_file.is_file():
            raise HTTPException(
                status_code=500,
                detail="初始化 BB-Video 工程不完整：缺少核心文件 index.html，已自动清理临时目录",
            )

        if brief_md is not None:
            (staging_dir / "brief.md").write_text(brief_md, encoding="utf-8")
        if script_json is not None:
            (staging_dir / "script.json").write_text(
                json.dumps(script_json, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            first_id = str((script_json.get("lines") or [{}])[0].get("id") or "")
            if first_id and first_id != "l1":
                starter_html = index_file.read_text(encoding="utf-8")
                if "'l1'" in starter_html:
                    index_file.write_text(starter_html.replace("'l1'", f"'{first_id}'"), encoding="utf-8")
        if source_plan is not None:
            sp_dump = source_plan.model_dump() if hasattr(source_plan, "model_dump") else dict(source_plan)
            (staging_dir / "source_plan.json").write_text(
                json.dumps(sp_dump, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        if reference_profile is not None:
            (staging_dir / "reference_profile.json").write_text(
                json.dumps(reference_profile, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        duration_sec = 0.0
        if auto_tts and workflow_mode != "promo":
            tts_res, tl = run_tts(staging_dir)
            if not tts_res.ok:
                raise HTTPException(
                    status_code=500,
                    detail=f"自动配音失败，已回滚临时工程：{tts_res.stderr or tts_res.stdout or '未知错误'}",
                )
            if tl.get("duration"):
                duration_sec = float(tl["duration"])

        project = store.commit_staged_project(
            staging_dir,
            title=title,
            style_id=style_id,
            workflow_mode=workflow_mode,
            lang=lang,
            source_type=source_type,
            voice=voice,
            bgm=bgm,
            duration_sec=duration_sec,
        )
        if snapshot_note:
            store.create_snapshot(project.project_id, note=snapshot_note)
        return project
    except Exception:
        # 删除前严格校验该目录确为本次任务创建的 .staging_ 临时目录
        if (
            staging_dir.exists()
            and staging_dir.parent == store.root_dir
            and staging_dir.name.startswith(".staging_")
        ):
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def _build_shot_segments(store: CodeVideoStore, project_id: str) -> list[dict[str, Any]]:
    """聚合 script.json、source_plan.json、timeline.json、assets_meta.json 与 index.html 锚点生成镜头视图列表。"""
    pdir = store.project_dir(project_id)
    sj_raw = store.read_project_file(project_id, "script.json")
    sj_lines = (json.loads(sj_raw).get("lines") or []) if sj_raw.strip() else []
    sp_raw = store.read_project_file(project_id, "source_plan.json")
    sp_by_line: dict[str, dict[str, Any]] = {}
    if sp_raw.strip():
        try:
            for item in json.loads(sp_raw).get("shots") or []:
                lid = str(item.get("line_id") or "")
                if lid:
                    sp_by_line[lid] = item
        except Exception:
            pass
    tl = load_timeline(pdir)
    tl_by_id = {str(l.get("id")): l for l in (tl.get("lines") or [])}
    html_text = store.read_project_file(project_id, "index.html")
    anchors = set(list_shot_anchors(html_text))
    assets = store.list_assets(project_id)

    segments: list[dict[str, Any]] = []
    for idx, line in enumerate(sj_lines, start=1):
        sid = str(line.get("id", f"shot_{idx:02d}"))
        tline = tl_by_id.get(sid, {})
        sp_item = sp_by_line.get(sid, {})
        bound_ids = [a.asset_id for a in assets if sid in a.bound_shot_ids]
        sil_val = line.get("silence")
        if sil_val is None:
            sil_val = sp_item.get("silence_sec")
        seg = ShotSegment(
            shot_id=sid,
            index=idx,
            source_shot_id=sp_item.get("source_shot_id"),
            start_sec=float(tline.get("start", 0.0)),
            end_sec=float(tline.get("end", 0.0)),
            estimated_duration_sec=sp_item.get("estimated_duration_sec"),
            silence_sec=float(sil_val) if sil_val is not None else None,
            dialogue=str(line.get("text", "")),
            chapter=str(line.get("chapter", "")),
            speaker=str(line.get("speaker", "")),
            bound_asset_ids=bound_ids,
            has_anchor=sid in anchors,
        )
        segments.append(seg.model_dump())
    return segments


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
    """格式化单条 SSE 事件帧。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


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
    """兜底处理 render.mjs --check 硬崩溃但 issues 为空的情况，彻底杜绝假绿灯。"""
    normalized = list(issues)
    raw_detail = ((getattr(res, "stderr", "") or "") + "\n" + (getattr(res, "stdout", "") or "")).strip()
    has_error = any(i.level == "error" for i in normalized)
    if not getattr(res, "ok", False) and not has_error:
        snippet = raw_detail[-1200:] if raw_detail else "render.mjs --check 异常退出（页面运行时崩溃或依赖加载失败）"
        normalized.insert(
            0,
            LintIssue(
                level="error",
                time_sec=0.0,
                time_label="运行时崩溃",
                message=f"页面运行时或质检硬崩溃：{snippet}",
            ),
        )
    return normalized, raw_detail[:2500]


def _format_lint_messages(issues: list[LintIssue]) -> list[str]:
    """将结构化 LintIssue 列表格式化为喂给大模型的诊断要点。"""
    out: list[str] = []
    for item in issues:
        prefix = f"[{item.level}] {item.time_label} " if item.time_label else f"[{item.level}] "
        out.append(f"{prefix}{item.message}".strip())
    return out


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
    """流式调用全局配置大模型，逐片 yield ('reasoning'|'delta', text)，最后 yield ('done', full_text)。"""
    from ..server import _load_settings, _resolve_llm_api_key

    settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(settings)
    if not api_key:
        raise RuntimeError("尚未配置大模型 API Key，请先在右上角「模型设置」中填写，或改用「零 API 导出 Prompt」模式。")

    base_url = str(settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = str(settings.get("llm_model") or "deepseek-chat").strip()
    endpoint = f"{base_url}/v1/chat/completions" if not base_url.endswith("/v1") else f"{base_url}/chat/completions"

    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }).encode("utf-8")

    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "Accept": "text/event-stream",
        },
        method="POST",
    )
    chunks: list[str] = []
    with urllib.request.urlopen(req, timeout=240) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="ignore").strip()
            if not line or line.startswith(":") or not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                obj = json.loads(data_str)
            except json.JSONDecodeError:
                continue
            choices = obj.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            reasoning = delta.get("reasoning_content")
            if reasoning:
                yield ("reasoning", str(reasoning))
            content = delta.get("content")
            if content:
                s = str(content)
                chunks.append(s)
                yield ("delta", s)
    yield ("done", "".join(chunks))


# ------------------------------------------------------------------
# 6. 耗时任务 SSE 实时进度流接口（TTS / AI生成代码 / 全局自愈 / 渲染）
# ------------------------------------------------------------------


@router.post("/projects/{project_id}/tts/stream")
def run_project_tts_stream(project_id: str) -> StreamingResponse:
    """流式合成旁白配音 TTS 并实时推送逐句进度。"""
    store = get_code_video_store()
    try:
        store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    pdir = store.project_dir(project_id)
    bb_root = get_bb_video_root()
    tts_script = bb_root / "explainer" / "scripts" / "tts.py"
    if not tts_script.is_file():
        raise HTTPException(status_code=500, detail=f"找不到 BB-Video 配音脚本：{tts_script}")
    if not (pdir / "script.json").is_file():
        raise HTTPException(status_code=400, detail="项目缺少 script.json，请先导入文案。")

    try:
        sj = json.loads((pdir / "script.json").read_text(encoding="utf-8"))
        total_lines = len([l for l in (sj.get("lines") or []) if not l.get("silence")]) or 1
    except Exception:
        total_lines = 1

    cmd = [sys.executable, str(tts_script), str(pdir)]

    def _gen():
        yield _sse_pack("progress", {"percent": 5, "stage": f"启动 edge-tts 引擎（共 {total_lines} 句旁白）..."})
        pct = 8
        seen = 0
        final_res = None
        for kind, payload in stream_cmd_lines(cmd, cwd=bb_root, timeout=240.0):
            if kind == "line":
                pct, stage, seen = parse_tts_progress_line(
                    payload,
                    total_lines=total_lines,
                    seen_count=seen,
                    current_pct=pct,
                )
                yield _sse_pack("progress", {"percent": pct, "stage": stage, "log": payload})
            elif kind == "result":
                final_res = payload

        if not final_res or not final_res.ok:
            err_msg = (final_res.stderr or final_res.stdout) if final_res else "配音合成异常终止"
            yield _sse_pack("error", {"detail": f"配音合成失败：{err_msg[:500]}"})
            return

        tl = load_timeline(pdir)
        if tl.get("duration"):
            store.update_project(project_id, duration_sec=float(tl["duration"]))
        yield _sse_pack("progress", {"percent": 100, "stage": f"配音合成完成，总时长 {float(tl.get('duration', 0)):.1f}s"})
        yield _sse_pack(
            "done",
            {
                "ok": True,
                "timeline": tl,
                "shots": _build_shot_segments(store, project_id),
            },
        )

    return StreamingResponse(_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@router.post("/projects/{project_id}/generate-code/stream")
def generate_initial_code_stream(project_id: str, req: GenerateCodeRequest) -> StreamingResponse:
    """流式调用 AI 生成初始代码视频 HTML，按已生成的 @shot 锚点数实时上报进度。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    pdir = store.project_dir(project_id)
    sync_style_runtime_lib(pdir, project.style_id)
    timeline = load_timeline(pdir)
    total_shots = max(1, len(timeline.get("lines") or []))

    sys_p, usr_p = build_initial_code_prompt(
        style_id=project.style_id,
        brief_md=store.read_project_file(project_id, "brief.md"),
        timeline_data=timeline,
        starter_html=store.read_project_file(project_id, "index.html"),
        assets=store.list_assets(project_id),
        extra_instruction=req.extra_instruction,
        workflow_mode=project.workflow_mode,
    )

    def _gen():
        yield _sse_pack("progress", {"percent": 5, "stage": f"已组装风格 {project.style_id} 规范与时间轴（共 {total_shots} 镜），正在连接大模型..."})
        buf = ""
        reasoning_chars = 0
        last_emit_chars = 0
        last_shot_count = 0
        pct = 8
        try:
            for item in _stream_configured_llm(sys_p, usr_p, temperature=0.2, max_tokens=16384):
                if isinstance(item, tuple) and len(item) == 2:
                    kind, text = item
                else:
                    kind, text = "delta", str(item)
                if kind == "reasoning":
                    reasoning_chars += len(text)
                    if reasoning_chars % 120 < len(text):
                        yield _sse_pack("progress", {"percent": min(15, 8 + reasoning_chars // 300), "stage": f"大模型深度思考中（已思考 {reasoning_chars} 字）..."})
                elif kind == "delta":
                    buf += text
                    shot_hits = _SHOT_START_ANCHOR_RE.findall(buf)
                    shot_cnt = len(set(shot_hits))
                    if shot_cnt > last_shot_count or len(buf) - last_emit_chars >= 260:
                        last_shot_count = max(last_shot_count, shot_cnt)
                        last_emit_chars = len(buf)
                        shot_pct = int((min(last_shot_count, total_shots) / total_shots) * 76)
                        char_pct = min(72, int(len(buf) / 140))
                        pct = max(pct, min(90, 14 + max(shot_pct, char_pct)))
                        stage = (
                            f"正在编写第 {last_shot_count}/{total_shots} 镜（最新 {shot_hits[-1]} · 已生成 {len(buf)} 字）"
                            if shot_hits
                            else f"正在生成画面基础结构与样式（已生成 {len(buf)} 字）..."
                        )
                        yield _sse_pack("progress", {"percent": pct, "stage": stage})
                elif kind == "done":
                    buf = text

            # 若长视频代码被模型输出上限截断（有开头无 </html>），自动发起 1 次无缝接力续写
            if ("<!doctype html" in buf.lower() or "<html" in buf.lower()) and "</html>" not in buf.lower():
                yield _sse_pack("progress", {"percent": 91, "stage": "检测到长代码输出截断，正在自动接力续写剩余部分..."})
                tail_ctx = buf[-1500:]
                cont_usr = (
                    "你刚才生成的 HTML 代码在以下位置被截断了，请**紧接着最后一个字符无缝继续输出剩余代码**，"
                    "补全剩余镜头与闭合标签直到 `</html>` 为止。严禁重复前面已写的代码，不要输出额外解释：\n\n"
                    f"```html\n{tail_ctx}\n```"
                )
                cont_buf = ""
                for item in _stream_configured_llm(sys_p, cont_usr, temperature=0.15, max_tokens=8192):
                    kind, text = item if (isinstance(item, tuple) and len(item) == 2) else ("delta", str(item))
                    if kind == "delta":
                        cont_buf += text
                    elif kind == "done":
                        cont_buf = text
                # 清理续写可能自带的 ```html 代码块围栏
                cont_clean = re.sub(r"^```(?:html)?\s*", "", cont_buf.strip(), flags=re.IGNORECASE)
                cont_clean = re.sub(r"\s*```$", "", cont_clean)
                buf = buf.rstrip() + "\n" + cont_clean

            yield _sse_pack("progress", {"percent": 94, "stage": "正在校验 HTML、补齐风格依赖与保存快照..."})
            html = ensure_style_head_tags(
                extract_html_from_llm_response(buf),
                project.style_id,
                project_dir=pdir,
            )
            snap = store.create_snapshot(project_id, note="AI 初始代码生成前备份")
            store.write_project_file(project_id, "index.html", html)
            chk = validate_project_candidate(
                pdir,
                aspect=project.aspect_ratio,
                offline=True,
                workflow_mode=project.workflow_mode,
                check_fn=run_check,
            )
            yield _sse_pack(
                "progress",
                {
                    "percent": 100,
                    "stage": "AI 初始代码生成并通过质检！" if chk.ok else f"代码已生成但质检未通过：{chk.summary}",
                },
            )
            yield _sse_pack(
                "done",
                {
                    "ok": chk.ok,
                    "status": chk.status,
                    "mode": "api",
                    "check_result": chk.model_dump(),
                    "snapshot_id": snap.snapshot_id,
                    "shots": _build_shot_segments(store, project_id),
                    "snapshots": [s.model_dump() for s in store.list_snapshots(project_id)],
                },
            )
        except Exception as exc:
            yield _sse_pack("error", {"detail": f"AI 代码生成失败：{exc}"})

    return StreamingResponse(_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@router.post("/projects/{project_id}/fix-runtime/stream")
def fix_runtime_errors_stream(project_id: str, req: GlobalFixRequest) -> StreamingResponse:
    """流式一键 AI 全局修复（第 0 轮确定性预修 + 最多 3 轮真自愈闭环实时播报）。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    pdir = store.project_dir(project_id)

    def _gen():
        snap = store.create_snapshot(project_id, note="一键 AI 全局修复前备份")
        yield _sse_pack("progress", {"percent": 6, "stage": f"已备份快照 {snap.snapshot_id}，第 0 轮：同步运行时与 <head> 依赖..."})

        sync_style_runtime_lib(pdir, project.style_id)
        current_html = store.read_project_file(project_id, "index.html")
        pre_synced_html = ensure_style_head_tags(current_html, project.style_id, project_dir=pdir)
        if pre_synced_html != current_html:
            store.write_project_file(project_id, "index.html", pre_synced_html)
            current_html = pre_synced_html
            yield _sse_pack("progress", {"percent": 12, "stage": "已补齐风格依赖与 importmap，正在执行第 0 轮 --check 预检..."})
        else:
            yield _sse_pack("progress", {"percent": 12, "stage": "依赖完整，正在执行第 0 轮 --check 预检..."})

        post_res, raw_issues = run_check(pdir, aspect=req.aspect, offline=req.offline)
        post_issues, raw_detail = _normalize_check_issues(post_res, raw_issues)
        remaining_errors = sum(1 for i in post_issues if i.level == "error")

        if post_res.ok and remaining_errors == 0 and not req.extra_instruction.strip():
            yield _sse_pack("progress", {"percent": 100, "stage": "确定性预修复已直接通过质检（零 Token）！"})
            yield _sse_pack(
                "done",
                {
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
                },
            )
            return

        brief_md = store.read_project_file(project_id, "brief.md")
        timeline_data = load_timeline(pdir)
        browser_err = req.error_message.strip()
        attempts = 0
        total_rounds = req.max_retries

        try:
            for round_idx in range(1, total_rounds + 1):
                attempts = round_idx
                base_pct = 18 + int(((round_idx - 1) / total_rounds) * 76)
                round_span = int(76 / total_rounds)
                yield _sse_pack(
                    "progress",
                    {
                        "percent": base_pct,
                        "stage": f"第 {round_idx}/{total_rounds} 轮自愈：发现 {remaining_errors} 个错误，正在调用 AI 修复...",
                        "log": f"--- 开始第 {round_idx}/{total_rounds} 轮 AI 全局修复（当前错误数：{remaining_errors}） ---",
                    },
                )

                lint_messages = _format_lint_messages(post_issues) if req.include_check else []
                combined_err_parts: list[str] = []
                if round_idx == 1 and browser_err:
                    combined_err_parts.append(f"【前端预览报错】\n{browser_err}")
                if not post_res.ok and raw_detail:
                    combined_err_parts.append(f"【第 {round_idx - 1} 轮 --check 硬崩溃输出】\n{raw_detail}")

                sys_p, usr_p = build_global_fix_prompt(
                    style_id=project.style_id,
                    current_html=current_html,
                    brief_md=brief_md,
                    timeline_data=timeline_data,
                    error_message="\n\n".join(combined_err_parts),
                    lint_issues=lint_messages,
                    extra_instruction=req.extra_instruction,
                )

                buf = ""
                last_emit = 0
                for kind, text in _stream_configured_llm(sys_p, usr_p, temperature=0.2, max_tokens=16384):
                    if kind == "delta":
                        buf += text
                        if len(buf) - last_emit >= 320:
                            last_emit = len(buf)
                            sub_pct = min(base_pct + int(round_span * 0.72), base_pct + 3 + len(buf) // 260)
                            yield _sse_pack(
                                "progress",
                                {"percent": sub_pct, "stage": f"第 {round_idx}/{total_rounds} 轮自愈：AI 正在输出修复代码（已生成 {len(buf)} 字）..."},
                            )
                    elif kind == "done":
                        buf = text

                fixed_html = ensure_style_head_tags(
                    extract_html_from_llm_response(buf),
                    project.style_id,
                    project_dir=pdir,
                )
                store.write_project_file(project_id, "index.html", fixed_html)
                current_html = fixed_html

                yield _sse_pack(
                    "progress",
                    {"percent": base_pct + int(round_span * 0.85), "stage": f"第 {round_idx}/{total_rounds} 轮自愈：正在运行 --check 复检..."},
                )
                post_res, raw_issues = run_check(pdir, aspect=req.aspect, offline=req.offline)
                post_issues, raw_detail = _normalize_check_issues(post_res, raw_issues)
                remaining_errors = sum(1 for i in post_issues if i.level == "error")
                if post_res.ok and remaining_errors == 0:
                    break

            passed = bool(post_res.ok and remaining_errors == 0)
            yield _sse_pack(
                "progress",
                {
                    "percent": 100,
                    "stage": f"自愈完成（共 {attempts} 轮），质检通过！" if passed else f"已完成 {attempts} 轮修复，仍有 {remaining_errors} 个错误",
                },
            )
            yield _sse_pack(
                "done",
                {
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
                },
            )
        except Exception as exc:
            yield _sse_pack("error", {"detail": f"AI 全局修复失败：{exc}"})

    return StreamingResponse(_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@router.post("/projects/{project_id}/render/stream")
def render_project_video_stream(project_id: str, config: RenderTaskConfig) -> StreamingResponse:
    """流式导出成片 MP4，实时推送无头浏览器逐帧渲染与 FFmpeg 封装进度。"""
    store = get_code_video_store()
    try:
        store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    pdir = store.project_dir(project_id)
    bb_root = get_bb_video_root()
    try:
        cmd = build_render_command(pdir, config)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    def _gen():
        yield _sse_pack("progress", {"percent": 5, "stage": f"启动 {config.aspect} 视频渲染引擎..."})
        pct = 8
        final_res = None
        for kind, payload in stream_cmd_lines(cmd, cwd=bb_root, timeout=600.0):
            if kind == "line":
                pct, stage = parse_render_progress_line(payload, current_pct=pct)
                yield _sse_pack("progress", {"percent": pct, "stage": stage, "log": payload})
            elif kind == "result":
                final_res = payload

        if not final_res or not final_res.ok:
            err_msg = (final_res.stderr or final_res.stdout) if final_res else "渲染进程异常终止"
            yield _sse_pack("error", {"detail": f"视频渲染失败：{err_msg[:600]}"})
            return

        outputs = collect_render_outputs(pdir, config)
        url_outputs = {k: f"/api/code-video/projects/{project_id}/files/{v}" for k, v in outputs.items()}
        yield _sse_pack("progress", {"percent": 100, "stage": "成片 MP4 导出完成！"})
        yield _sse_pack(
            "done",
            {
                "ok": True,
                "outputs": url_outputs,
                "video_url": url_outputs.get("video", ""),
            },
        )

    return StreamingResponse(_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@router.post("/projects/{project_id}/render-segment/stream")
def render_project_segment_stream(project_id: str, req: SegmentPreviewRequest) -> StreamingResponse:
    """流式试看单个片段（半分辨率快速草稿渲染），实时推送渲染进度。"""
    store = get_code_video_store()
    try:
        store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    pdir = store.project_dir(project_id)
    try:
        st, ed = resolve_segment_preview_window(
            pdir,
            shot_id=req.shot_id,
            start_sec=req.start_sec,
            end_sec=req.end_sec,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cfg = RenderTaskConfig(
        aspect=req.aspect,
        draft=True,
        from_sec=st,
        to_sec=ed,
        offline=req.offline,
    )
    bb_root = get_bb_video_root()
    cmd = build_render_command(pdir, cfg)

    def _gen():
        yield _sse_pack("progress", {"percent": 6, "stage": f"启动片段试看渲染（{st:.1f}s – {ed:.1f}s）..."})
        pct = 10
        final_res = None
        for kind, payload in stream_cmd_lines(cmd, cwd=bb_root, timeout=180.0):
            if kind == "line":
                pct, stage = parse_render_progress_line(payload, current_pct=pct)
                yield _sse_pack("progress", {"percent": pct, "stage": stage, "log": payload})
            elif kind == "result":
                final_res = payload

        if not final_res or not final_res.ok:
            err_msg = (final_res.stderr or final_res.stdout) if final_res else "片段渲染异常终止"
            yield _sse_pack("error", {"detail": f"片段试看渲染失败：{err_msg[:600]}"})
            return

        outputs = collect_render_outputs(pdir, cfg)
        url_outputs = {k: f"/api/code-video/projects/{project_id}/files/{v}" for k, v in outputs.items()}
        yield _sse_pack("progress", {"percent": 100, "stage": f"片段试看渲染完成（{st:.1f}s – {ed:.1f}s）"})
        yield _sse_pack(
            "done",
            {
                "ok": True,
                "from_sec": st,
                "to_sec": ed,
                "outputs": url_outputs,
                "video_url": url_outputs.get("video", ""),
            },
        )

    return StreamingResponse(_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@router.get("/projects/{project_id}/files/{filepath:path}")
def serve_project_file(project_id: str, filepath: str, preview: int = 0) -> Any:
    """安全只读返回代码视频项目目录内的静态资源（防路径穿越）。"""
    store = get_code_video_store()
    try:
        pdir = store.project_dir(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not (pdir / "project.json").is_file():
        raise HTTPException(status_code=404, detail=f"找不到代码视频项目：{project_id}")

    rel = filepath.strip().lstrip("/")
    if not rel:
        rel = "index.html"

    target = (pdir / rel).resolve()
    try:
        target.relative_to(pdir)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="禁止访问项目目录之外的路径") from exc

    rel_parts = Path(rel).parts
    if rel_parts and rel_parts[0] == "snapshots":
        raise HTTPException(status_code=403, detail="禁止直接访问内部快照目录")

    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"文件不存在：{rel}")

    # 预览模式下为 index.html 注入极简运行时抓错探针（不修改磁盘原文件）
    if preview == 1 and rel.lower() == "index.html":
        html_text = target.read_text(encoding="utf-8", errors="ignore")
        if "<head" in html_text.lower():
            idx = html_text.lower().find("<head")
            gt = html_text.find(">", idx)
            if gt != -1:
                html_text = html_text[: gt + 1] + "\n" + _PREVIEW_ERROR_PROBE + "\n" + html_text[gt + 1 :]
        else:
            html_text = _PREVIEW_ERROR_PROBE + "\n" + html_text
        return HTMLResponse(content=html_text, headers={"Cache-Control": "no-store"})

    return FileResponse(
        path=target,
        headers={"Cache-Control": "no-store"},
    )
