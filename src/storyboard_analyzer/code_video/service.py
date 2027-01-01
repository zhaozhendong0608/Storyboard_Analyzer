"""代码视频工坊核心业务编排服务层。

职责边界：
- 承接从 `web/routes/code_video.py` 下沉的项目创建、镜头聚合、质检规范化与大模型调用编排；
- 复用公共底座 `core.llm_client` 与 `core.settings`，严禁反向依赖 `web/`；
- 业务异常统一抛出 `CodeVideoServiceError`，由接口层决定如何映射为 HTTP/SSE 响应。
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from typing import Any, Literal

from ..core.llm_client import LLMClientError, LLMConfig, chat_completion, stream_chat_completion
from .patcher import list_shot_anchors
from .runner import init_bb_project, load_timeline, run_tts
from .schemas import LintIssue, ShotSegment
from .store import CodeVideoStore


class CodeVideoServiceError(RuntimeError):
    """代码视频业务编排层统一异常。"""


def call_configured_llm(system_prompt: str, user_prompt: str, *, temperature: float = 0.2) -> str:
    """复用公共大模型底座发起同步调用，返回模型正文。"""
    cfg = LLMConfig.from_settings(timeout=180.0)
    if not cfg.api_key:
        raise CodeVideoServiceError(
            "尚未配置大模型 API Key，请先在右上角「模型设置」中填写，或改用「零 API 导出 Prompt」模式。"
        )
    try:
        res = chat_completion(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            config=cfg,
            temperature=temperature,
        )
    except LLMClientError as exc:
        raise CodeVideoServiceError(str(exc)) from exc
    content = str(res.get("content") or "")
    if not content:
        raise CodeVideoServiceError("大模型未返回有效内容")
    return content


def stream_configured_llm(
    system_prompt: str,
    user_prompt: str,
    *,
    temperature: float = 0.2,
    max_tokens: int = 8192,
) -> Iterator[tuple[str, str]]:
    """复用公共大模型底座发起流式调用，逐片产出 ('reasoning'|'delta', text)，末尾产出 ('done', full_text)。"""
    cfg = LLMConfig.from_settings(timeout=240.0)
    if not cfg.api_key:
        raise CodeVideoServiceError(
            "尚未配置大模型 API Key，请先在右上角「模型设置」中填写，或改用「零 API 导出 Prompt」模式。"
        )
    chunks: list[str] = []
    try:
        for item in stream_chat_completion(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            config=cfg,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            kind = item.get("type")
            text = item.get("text") or ""
            if not text:
                continue
            if kind == "reasoning":
                yield ("reasoning", text)
            elif kind == "content":
                chunks.append(text)
                yield ("delta", text)
    except LLMClientError as exc:
        raise CodeVideoServiceError(str(exc)) from exc
    yield ("done", "".join(chunks))


def sanitize_starter_l1_placeholder(store: CodeVideoStore, project_id: str, first_id: str) -> None:
    """将 BB-Video 初始模板中写死的占位 ID 'l1' 替换为真实首个镜头 ID，彻底避免 l1 not found 报错。"""
    if not first_id or first_id == "l1":
        return
    starter_html = store.read_project_file(project_id, "index.html")
    if starter_html and "'l1'" in starter_html:
        store.write_project_file(project_id, "index.html", starter_html.replace("'l1'", f"'{first_id}'"))


def create_project_atomically(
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
            raise CodeVideoServiceError(
                f"初始化 BB-Video 工程失败：{init_res.stderr or init_res.stdout or '未知错误'}"
            )
        index_file = staging_dir / "index.html"
        if not index_file.is_file():
            raise CodeVideoServiceError(
                "初始化 BB-Video 工程不完整：缺少核心文件 index.html，已自动清理临时目录"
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
                raise CodeVideoServiceError(
                    f"自动配音失败，已回滚临时工程：{tts_res.stderr or tts_res.stdout or '未知错误'}"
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


def build_shot_segments(store: CodeVideoStore, project_id: str) -> list[dict[str, Any]]:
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


def normalize_check_issues(res: Any, issues: list[LintIssue]) -> tuple[list[LintIssue], str]:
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


def format_lint_messages(issues: list[LintIssue]) -> list[str]:
    """将结构化 LintIssue 列表格式化为喂给大模型的诊断要点。"""
    out: list[str] = []
    for item in issues:
        prefix = f"[{item.level}] {item.time_label} " if item.time_label else f"[{item.level}] "
        out.append(f"{prefix}{item.message}".strip())
    return out
