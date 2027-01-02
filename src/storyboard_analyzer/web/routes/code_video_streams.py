"""代码视频工坊 — 耗时任务 SSE 实时进度流与静态预览子路由。

职责边界：
- 专门承载耗时任务流式接口（TTS / AI 生成代码 / 全局自愈 / 整片渲染 / 片段试看）与安全静态预览；
- 通过 `router.include_router(streams_router)` 挂载至 `web/routes/code_video.py`，保持对外 URL 100% 兼容。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse

from ...code_video import (
    RenderTaskConfig,
    build_global_fix_prompt,
    build_initial_code_prompt,
    build_render_command,
    collect_render_outputs,
    ensure_style_head_tags,
    extract_html_from_llm_response,
    get_bb_video_root,
    load_timeline,
    parse_render_progress_line,
    parse_tts_progress_line,
    resolve_segment_preview_window,
    run_check,
    stream_cmd_lines,
)
from ...code_video.runner import sync_style_runtime_lib
from ...code_video.validator import validate_project_candidate
from ...code_video.service import (
    build_shot_segments as _build_shot_segments,
    format_lint_messages as _format_lint_messages,
    normalize_check_issues as _normalize_check_issues,
    stream_configured_llm as _stream_configured_llm,
)
from ...core.sse import SSE_HEADERS as _SSE_HEADERS, format_sse_event as _sse_pack
from .code_video import (
    GenerateCodeRequest,
    GlobalFixRequest,
    SegmentPreviewRequest,
    _PREVIEW_ERROR_PROBE,
)

router = APIRouter()
_SHOT_START_ANCHOR_RE = re.compile(r"//\s*@shot:start\s+id=([a-zA-Z0-9_\-]+)")


def _deps():
    """延迟获取主路由模块的共享依赖，避免模块初始化期循环导入。"""
    from . import code_video as main_mod
    return main_mod


def get_code_video_store():
    return _deps().get_code_video_store()


def _get_preview_autofit_script() -> str:
    return _deps()._PREVIEW_AUTOFIT_SCRIPT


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
        remaining_warnings = sum(1 for i in post_issues if i.level == "warning")

        # 只有同时满足无错误、无视觉/重叠警告且无用户额外指令时，才允许零 Token 短路返回
        if (
            post_res.ok
            and remaining_errors == 0
            and remaining_warnings == 0
            and not req.extra_instruction.strip()
        ):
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
                    "warning_count": 0,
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

                # 若存在画面重叠/布局警告，自动追加明确的跨镜清场硬要求，防止前后镜头内容叠在一起
                effective_instruction = req.extra_instruction.strip()
                has_overlap_warn = any(
                    "overlap" in (getattr(i, "message", "") or "").lower() or "重叠" in (getattr(i, "message", "") or "")
                    for i in post_issues
                )
                if has_overlap_warn:
                    overlap_rule = (
                        "【关键修复要求：消除跨镜头重叠】当前存在大量画面文字/图形重叠警告。"
                        "请确保每个镜头的内容严格独占自己的时间窗 [start, end]：进入新镜头前必须彻底隐藏/清除上一镜头的所有 DOM/SVG/Canvas 元素，"
                        "严禁多个镜头的板书、卡片或文字同时叠加显示！"
                        "特别注意：whiteboard（白板手绘）风格不支持 opts.until 参数，必须将本镜元素收集后调用 b.erase(items, t1 - 0.3, 0.3) 擦除清场，或用 b.camera(...) 移动画布区域！"
                    )
                    effective_instruction = (
                        f"{effective_instruction}\n\n{overlap_rule}" if effective_instruction else overlap_rule
                    )

                sys_p, usr_p = build_global_fix_prompt(
                    style_id=project.style_id,
                    current_html=current_html,
                    brief_md=brief_md,
                    timeline_data=timeline_data,
                    error_message="\n\n".join(combined_err_parts),
                    lint_issues=lint_messages,
                    extra_instruction=effective_instruction,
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
