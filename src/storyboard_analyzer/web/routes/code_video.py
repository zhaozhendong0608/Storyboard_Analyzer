"""代码视频工坊（Code Video Studio）完整 FastAPI 路由模块。

提供环境探测、全量风格扫描、项目 CRUD、纯文案/脚本/剧情导入、
基础图片上传与图-镜绑定、TTS 配音、AI 初始代码生成与零 API Prompt 导出、
按时间片段 AI 局部微创修复、自动质检 Lint、版本快照回滚、渲染与静态文件安全预览。
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from ...code_video import (
    AspectRatio,
    CodeVideoStore,
    RenderTaskConfig,
    SegmentPatchRequest,
    ShotSegment,
    build_global_fix_prompt,
    build_initial_code_prompt,
    check_code_video_environment,
    ensure_style_head_tags,
    execute_segment_patch_loop,
    export_zero_api_prompt,
    extract_html_from_llm_response,
    init_bb_project,
    list_shot_anchors,
    list_styles,
    load_timeline,
    render_segment_preview,
    run_assets,
    run_check,
    run_render,
    run_tts,
    sync_style_runtime_lib,
    translate_drama_episode_to_code_video,
    translate_raw_copy_to_code_video,
    translate_script_plan_to_code_video,
)

router = APIRouter(prefix="/api/code-video", tags=["code-video"])

_store = CodeVideoStore()


def get_code_video_store() -> CodeVideoStore:
    """获取代码视频项目存储实例。"""
    return _store


# ------------------------------------------------------------------
# 请求模型定义
# ------------------------------------------------------------------


class CreateProjectRequest(BaseModel):
    title: str = Field(default="未命名代码视频", min_length=1)
    style_id: str = Field(default="whiteboard")
    lang: str = Field(default="zh-CN")
    voice: str = Field(default="zh-CN-XiaoxiaoNeural")
    bgm: str | bool = Field(default="bright")


class ImportCopyRequest(BaseModel):
    title: str = Field(default="")
    raw_text: str = Field(min_length=1)
    style_id: str = Field(default="whiteboard")
    lang: str = Field(default="zh-CN")
    voice: str = Field(default="zh-CN-XiaoxiaoNeural")
    bgm: str | bool = Field(default="bright")
    auto_tts: bool = Field(default=False)


class ImportScriptRequest(BaseModel):
    plan: dict[str, Any]
    style_id: str = Field(default="whiteboard")
    style_fingerprint: dict[str, Any] | None = None
    voice: str = Field(default="zh-CN-XiaoxiaoNeural")
    bgm: str | bool = Field(default="bright")


class ImportDramaRequest(BaseModel):
    episode: dict[str, Any]
    characters: list[dict[str, Any]] | None = None
    style_id: str = Field(default="chat")
    bgm: str | bool = Field(default="calm")


class SwitchStyleRequest(BaseModel):
    style_id: str = Field(min_length=1)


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


def _build_shot_segments(store: CodeVideoStore, project_id: str) -> list[dict[str, Any]]:
    """聚合 script.json、timeline.json、assets_meta.json 与 index.html 锚点生成镜头视图列表。"""
    pdir = store.project_dir(project_id)
    sj_raw = store.read_project_file(project_id, "script.json")
    sj_lines = (json.loads(sj_raw).get("lines") or []) if sj_raw.strip() else []
    tl = load_timeline(pdir)
    tl_by_id = {str(l.get("id")): l for l in (tl.get("lines") or [])}
    html_text = store.read_project_file(project_id, "index.html")
    anchors = set(list_shot_anchors(html_text))
    assets = store.list_assets(project_id)

    segments: list[dict[str, Any]] = []
    for idx, line in enumerate(sj_lines, start=1):
        sid = str(line.get("id", f"shot_{idx:02d}"))
        tline = tl_by_id.get(sid, {})
        bound_ids = [a.asset_id for a in assets if sid in a.bound_shot_ids]
        seg = ShotSegment(
            shot_id=sid,
            index=idx,
            start_sec=float(tline.get("start", 0.0)),
            end_sec=float(tline.get("end", 0.0)),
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
    """创建空白代码视频项目并初始化 BB-Video 脚手架。"""
    store = get_code_video_store()
    project = store.create_project(
        title=req.title,
        style_id=req.style_id,
        lang=req.lang,
        source_type="blank",
        voice=req.voice,
        bgm=req.bgm,
    )
    pdir = store.project_dir(project.project_id)
    res = init_bb_project(pdir, style_id=project.style_id, lang=project.lang)
    if not res.ok:
        raise HTTPException(status_code=500, detail=f"初始化 BB-Video 工程失败：{res.stderr or res.stdout}")
    return {"ok": True, "project": project.model_dump()}


@router.get("/projects/{project_id}")
def get_project_detail(project_id: str) -> dict[str, Any]:
    """获取单个代码视频项目的完整状态（元信息、镜头列表、基础图片、快照）。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        "project": project.model_dump(),
        "shots": _build_shot_segments(store, project_id),
        "assets": [a.model_dump() for a in store.list_assets(project_id)],
        "snapshots": [s.model_dump() for s in store.list_snapshots(project_id)],
        "preview_url": f"/api/code-video/projects/{project_id}/files/index.html",
    }


@router.delete("/projects/{project_id}")
def delete_project(project_id: str) -> dict[str, Any]:
    """删除指定代码视频项目。"""
    deleted = get_code_video_store().delete_project(project_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"找不到代码视频项目：{project_id}")
    return {"ok": True, "project_id": project_id}


@router.post("/projects/import-copy")
def import_raw_copy(req: ImportCopyRequest) -> dict[str, Any]:
    """从纯文本 / Markdown 文案一键拆镜创建代码视频项目。"""
    try:
        brief_md, script_json = translate_raw_copy_to_code_video(
            req.raw_text,
            title=req.title,
            voice=req.voice,
            bgm=req.bgm,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    title = req.title.strip() or (brief_md.splitlines()[0].lstrip("# ").strip() if brief_md else "导入文案项目")
    store = get_code_video_store()
    project = store.create_project(
        title=title,
        style_id=req.style_id,
        lang=req.lang,
        source_type="raw_copy",
        voice=req.voice,
        bgm=req.bgm,
    )
    pdir = store.project_dir(project.project_id)
    init_res = init_bb_project(pdir, style_id=project.style_id, lang=project.lang)
    if not init_res.ok:
        raise HTTPException(status_code=500, detail=f"初始化风格脚手架失败：{init_res.stderr or init_res.stdout}")

    store.write_project_file(project.project_id, "brief.md", brief_md)
    store.write_project_file(project.project_id, "script.json", json.dumps(script_json, ensure_ascii=False, indent=2))
    first_id = str((script_json.get("lines") or [{}])[0].get("id") or "")
    _sanitize_starter_l1_placeholder(store, project.project_id, first_id)
    store.create_snapshot(project.project_id, note="导入纯文案并完成自动拆镜")

    if req.auto_tts:
        tts_res, tl = run_tts(pdir)
        if tts_res.ok and tl.get("duration"):
            project = store.update_project(project.project_id, duration_sec=float(tl["duration"]))

    return {"ok": True, "project": project.model_dump(), "shots": _build_shot_segments(store, project.project_id)}


@router.post("/projects/import-script")
def import_from_script_studio(req: ImportScriptRequest) -> dict[str, Any]:
    """从脚本创作工坊（Script Studio）一键导入创建代码视频项目。"""
    brief_md, script_json = translate_script_plan_to_code_video(
        req.plan,
        voice=req.voice,
        bgm=req.bgm,
        style_fingerprint=req.style_fingerprint,
    )
    titles = req.plan.get("title_suggestions") or ["脚本导入视频"]
    store = get_code_video_store()
    project = store.create_project(
        title=str(titles[0]),
        style_id=req.style_id,
        source_type="script_studio",
        voice=req.voice,
        bgm=req.bgm,
    )
    pdir = store.project_dir(project.project_id)
    init_bb_project(pdir, style_id=project.style_id, lang=project.lang)
    store.write_project_file(project.project_id, "brief.md", brief_md)
    store.write_project_file(project.project_id, "script.json", json.dumps(script_json, ensure_ascii=False, indent=2))
    _sanitize_starter_l1_placeholder(store, project.project_id, str((script_json.get("lines") or [{}])[0].get("id") or ""))
    store.create_snapshot(project.project_id, note="从脚本工坊导入")
    return {"ok": True, "project": project.model_dump(), "shots": _build_shot_segments(store, project.project_id)}


@router.post("/projects/import-drama")
def import_from_drama_studio(req: ImportDramaRequest) -> dict[str, Any]:
    """从剧情工坊（Drama Studio）一键导入多角色代码视频项目。"""
    brief_md, script_json = translate_drama_episode_to_code_video(
        req.episode,
        characters=req.characters,
        bgm=req.bgm,
    )
    title = str(req.episode.get("episode_title") or req.episode.get("title") or "剧情导入视频")
    store = get_code_video_store()
    project = store.create_project(
        title=title,
        style_id=req.style_id,
        source_type="drama_studio",
        bgm=req.bgm,
    )
    pdir = store.project_dir(project.project_id)
    init_bb_project(pdir, style_id=project.style_id, lang=project.lang)
    store.write_project_file(project.project_id, "brief.md", brief_md)
    store.write_project_file(project.project_id, "script.json", json.dumps(script_json, ensure_ascii=False, indent=2))
    _sanitize_starter_l1_placeholder(store, project.project_id, str((script_json.get("lines") or [{}])[0].get("id") or ""))
    store.create_snapshot(project.project_id, note="从剧情工坊导入多角色剧本")
    return {"ok": True, "project": project.model_dump(), "shots": _build_shot_segments(store, project.project_id)}


@router.post("/projects/{project_id}/style")
def switch_project_style(project_id: str, req: SwitchStyleRequest) -> dict[str, Any]:
    """切换项目视觉风格并同步刷新 BB-Video 运行时及 index.html <head> 依赖。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    store.create_snapshot(project_id, note=f"切换风格前备份（{project.style_id} -> {req.style_id}）")
    updated = store.update_project(project_id, style_id=req.style_id)
    pdir = store.project_dir(project_id)
    sync_style_runtime_lib(pdir, req.style_id)
    # 同步刷新 index.html 的 <head> 依赖标签，从源头避免旧风格脚本残留导致 ReferenceError
    current_html = store.read_project_file(project_id, "index.html")
    if current_html.strip():
        fixed_html = ensure_style_head_tags(current_html, req.style_id, project_dir=pdir)
        if fixed_html != current_html:
            store.write_project_file(project_id, "index.html", fixed_html)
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

        # 生成后自动跑一次 --check，若存在 JS 报错或明显文字重叠/出画，自动回喂 AI 自愈 1 次
        chk_res, issues = run_check(pdir, offline=True)
        err_text = f"{chk_res.stdout}\n{chk_res.stderr}"
        has_runtime_err = (not chk_res.ok) and any(
            k in err_text for k in ("TypeError", "ReferenceError", "SyntaxError", "页面出错")
        )
        layout_warns = [
            f"{i.time_label} {i.message}"
            for i in issues
            if ("overlaps" in i.message or "outside the frame" in i.message or "重叠" in i.message)
        ]
        if has_runtime_err or layout_warns:
            feedback = err_text[:1500] if has_runtime_err else "\n".join(f"- {w}" for w in layout_warns[:12])
            fix_prompt = (
                f"{usr_p}\n\n## 上一版代码质检发现以下运行时错误或排版重叠/出画问题（请全部修正并输出完整 HTML）：\n"
                f"```text\n{feedback}\n```"
            )
            raw_reply2 = _call_configured_llm(sys_p, fix_prompt)
            html_code = ensure_style_head_tags(
                extract_html_from_llm_response(raw_reply2),
                project.style_id,
                project_dir=pdir,
            )
            store.write_project_file(project_id, "index.html", html_code)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"AI 代码生成失败：{exc}") from exc

    return {"ok": True, "mode": "api", "shots": _build_shot_segments(store, project_id)}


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
    """回填用户在外部 AI 或内置源码编辑器修改的 index.html 代码，并自动校验 <head> 依赖。"""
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
    return {
        "ok": True,
        "shots": _build_shot_segments(store, project_id),
        "snapshots": [s.model_dump() for s in store.list_snapshots(project_id)],
    }


@router.post("/projects/{project_id}/fix-runtime")
def fix_runtime_errors(project_id: str, req: GlobalFixRequest) -> dict[str, Any]:
    """一键 AI 全局修复：自动备份快照 → 结合运行时报错与 --check 问题修复整份 index.html → 自动二次校验。"""
    store = get_code_video_store()
    try:
        project = store.get_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    pdir = store.project_dir(project_id)
    sync_style_runtime_lib(pdir, project.style_id)

    # 先收集最新 --check 质检问题（若开启）
    lint_messages: list[str] = []
    extra_err = req.error_message.strip()
    if req.include_check:
        pre_res, pre_issues = run_check(pdir, aspect=req.aspect, offline=True)
        for item in pre_issues:
            prefix = f"[{item.level}] {item.time_label} " if item.time_label else f"[{item.level}] "
            lint_messages.append(f"{prefix}{item.message}".strip())
        if not pre_res.ok and not extra_err:
            raw_out = (pre_res.stderr or pre_res.stdout or "").strip()
            if raw_out:
                extra_err = raw_out[:2500]

    snap = store.create_snapshot(project_id, note="一键 AI 全局修复前备份")
    current_html = store.read_project_file(project_id, "index.html")
    sys_p, usr_p = build_global_fix_prompt(
        style_id=project.style_id,
        current_html=current_html,
        brief_md=store.read_project_file(project_id, "brief.md"),
        timeline_data=load_timeline(pdir),
        error_message=extra_err,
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
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"AI 全局修复失败：{exc}") from exc

    post_res, post_issues = run_check(pdir, aspect=req.aspect, offline=True)
    remaining_errors = sum(1 for i in post_issues if i.level == "error")
    return {
        "ok": True,
        "check_ok": post_res.ok,
        "snapshot_id": snap.snapshot_id,
        "remaining_errors": remaining_errors,
        "warning_count": sum(1 for i in post_issues if i.level == "warning"),
        "issues": [i.model_dump() for i in post_issues],
        "shots": _build_shot_segments(store, project_id),
        "snapshots": [s.model_dump() for s in store.list_snapshots(project_id)],
    }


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
    """运行 render.mjs --check 自动质检并返回结构化问题列表。"""
    pdir = get_code_video_store().project_dir(project_id)
    res, issues = run_check(pdir, aspect=req.aspect, offline=req.offline)
    return {
        "ok": res.ok,
        "issues": [i.model_dump() for i in issues],
        "error_count": sum(1 for i in issues if i.level == "error"),
        "warning_count": sum(1 for i in issues if i.level == "warning"),
    }


@router.get("/projects/{project_id}/snapshots")
def list_project_snapshots(project_id: str) -> dict[str, Any]:
    """列出项目全部版本快照。"""
    snaps = [s.model_dump() for s in get_code_video_store().list_snapshots(project_id)]
    return {"snapshots": snaps}


@router.post("/projects/{project_id}/snapshots/{snapshot_id}/restore")
def restore_project_snapshot(project_id: str, snapshot_id: str) -> dict[str, Any]:
    """一键无损回滚到指定历史快照。"""
    store = get_code_video_store()
    try:
        snap = store.restore_snapshot(project_id, snapshot_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "ok": True,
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


_PREVIEW_ERROR_PROBE = """<script>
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
})();
</script>"""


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
