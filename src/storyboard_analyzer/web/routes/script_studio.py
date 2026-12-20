from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from ...exporter import parse_report_from_text
from ...ingestor import sanitize_filename
from ...packer import resolve_creator_folder
from ...schemas import (
    LocationConstraint,
    ProductionConstraints,
    ScriptGenerationRequest,
    StoryboardReport,
)
from ...script_studio import (
    aggregate_style_fingerprint,
    build_script_continuation_prompt,
    build_script_studio_prompt,
    merge_script_continuation,
    parse_and_validate_script_plan,
    render_script_plan_markdown,
    render_script_plan_xlsx,
)
from ..server import (
    OUTPUT_ROOT,
    _estimate_tokens,
    _get_obsidian_root,
    _is_distilled_markdown,
    _iter_report_files,
    _load_settings,
    _parse_frontmatter,
    _resolve_llm_api_key,
    _resolve_pexels_api_key,
    _resolve_pixabay_api_key,
    _resolve_report_path,
    _sse_event,
)

router = APIRouter()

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


@router.get("/api/script/creators")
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


@router.post("/api/script/prompt")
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


SCRIPTS_HISTORY_DIR = OUTPUT_ROOT / "_scripts"


def _save_script_artifact(
    title: str,
    creator_name: str,
    plan_dict: dict[str, Any],
    markdown: str,
    req_dict: dict[str, Any],
) -> Path:
    """Auto-save generated/rendered shooting script bundle for history recall & Excel export."""
    SCRIPTS_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    stem = sanitize_filename(title)
    out_path = SCRIPTS_HISTORY_DIR / f"{stem}.json"
    shots = plan_dict.get("shots") or []
    payload = {
        "title": title,
        "creator_name": creator_name,
        "topic": str(req_dict.get("topic") or title),
        "target_duration_sec": req_dict.get("target_duration_sec") or plan_dict.get("target_duration_sec") or 0,
        "total_estimated_sec": plan_dict.get("total_estimated_sec") or 0,
        "shot_count": len(shots),
        "plan": plan_dict,
        "markdown": markdown,
        "request": req_dict,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


@router.get("/api/script/history")
def list_script_history() -> list[dict[str, Any]]:
    """List saved shooting scripts from both output/_scripts/*.json and Obsidian (实拍分镜手册_*.md)."""
    items: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    # 1. Local full JSON bundles (support Markdown recall + Excel export)
    if SCRIPTS_HISTORY_DIR.exists():
        json_files = sorted(
            (p for p in SCRIPTS_HISTORY_DIR.glob("*.json") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for p in json_files:
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                title = str(data.get("title") or p.stem)
                seen_titles.add(title.lower())
                mtime = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                items.append(
                    {
                        "filename": f"local:{p.name}",
                        "source": "local",
                        "title": title,
                        "creator_name": data.get("creator_name") or "",
                        "shot_count": int(
                            data.get("shot_count") or len((data.get("plan") or {}).get("shots") or [])
                        ),
                        "total_estimated_sec": data.get("total_estimated_sec") or 0,
                        "target_duration_sec": data.get("target_duration_sec") or 0,
                        "updated_at": mtime,
                        "_mtime": p.stat().st_mtime,
                    }
                )
            except Exception:
                continue

    # 2. Obsidian exported script markdowns (实拍分镜手册_*.md)
    obs_root = _get_obsidian_root()
    if obs_root is not None:
        obs_candidates: list[Path] = []
        for p in obs_root.glob("实拍分镜手册_*.md"):
            if p.is_file():
                obs_candidates.append(p)
        for sub in obs_root.iterdir():
            if not sub.is_dir() or sub.name.startswith(".") or sub.name == "assets":
                continue
            for p in sub.glob("实拍分镜手册_*.md"):
                if p.is_file():
                    obs_candidates.append(p)
        obs_candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for p in obs_candidates:
            try:
                raw = p.read_text(encoding="utf-8", errors="ignore")
                meta, _ = _parse_frontmatter(raw)
                title = meta.get("title") or p.stem
                if title.lower() in seen_titles:
                    continue
                seen_titles.add(title.lower())
                rel = p.relative_to(obs_root).as_posix()
                parent_name = p.parent.name if p.parent != obs_root else ""
                creator = meta.get("creator") or ("" if parent_name in ("", "未分类") else parent_name)
                mtime = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                items.append(
                    {
                        "filename": f"obsidian:{rel}",
                        "source": "obsidian",
                        "title": title,
                        "creator_name": creator,
                        "shot_count": 0,
                        "total_estimated_sec": 0,
                        "target_duration_sec": 0,
                        "updated_at": mtime,
                        "_mtime": p.stat().st_mtime,
                    }
                )
            except Exception:
                continue

    items.sort(key=lambda x: x.pop("_mtime", 0), reverse=True)
    return items


@router.get("/api/script/history/content")
def get_script_history_content(path: str) -> dict[str, Any]:
    """Read a saved shooting script from local output/_scripts or Obsidian dir."""
    raw_spec = path.strip()
    if raw_spec.startswith("obsidian:"):
        obs_root = _get_obsidian_root()
        if obs_root is None:
            raise HTTPException(status_code=404, detail="未配置有效的 Obsidian 仓库目录")
        rel_str = raw_spec[len("obsidian:") :].lstrip("/")
        target = (obs_root / rel_str).resolve()
        if obs_root not in target.parents or not target.is_file() or target.suffix.lower() != ".md":
            raise HTTPException(status_code=404, detail="未找到对应的 Obsidian 历史脚本")
        raw = target.read_text(encoding="utf-8", errors="ignore")
        meta, body = _parse_frontmatter(raw)
        parent_name = target.parent.name if target.parent != obs_root else ""
        creator = meta.get("creator") or ("" if parent_name in ("", "未分类") else parent_name)
        return {
            "filename": raw_spec,
            "source": "obsidian",
            "title": meta.get("title") or target.stem,
            "creator_name": creator,
            "plan": {},
            "plan_json": "",
            "markdown": body,
            "request": {},
            "warnings": [],
        }

    safe_name = Path(raw_spec[len("local:") :] if raw_spec.startswith("local:") else raw_spec).name
    target = (SCRIPTS_HISTORY_DIR / safe_name).resolve()
    root_res = SCRIPTS_HISTORY_DIR.resolve()
    if root_res not in target.parents or not target.is_file() or target.suffix.lower() != ".json":
        raise HTTPException(status_code=404, detail="未找到对应的历史脚本记录")
    data = json.loads(target.read_text(encoding="utf-8"))
    plan_dict = data.get("plan") or {}
    return {
        "filename": f"local:{target.name}",
        "source": "local",
        "title": data.get("title") or target.stem,
        "creator_name": data.get("creator_name") or "",
        "plan": plan_dict,
        "plan_json": json.dumps(plan_dict, ensure_ascii=False, indent=2),
        "markdown": data.get("markdown") or "",
        "request": data.get("request") or {},
        "warnings": [],
    }


@router.post("/api/script/render")
def render_script_json_endpoint(req: ScriptStudioRenderRequest) -> dict[str, Any]:
    gen_req = _build_script_generation_request(req.request)
    try:
        plan, warnings = parse_and_validate_script_plan(req.raw_json, gen_req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"脚本 JSON 解析或校验失败: {exc}") from exc

    title = f"实拍分镜手册_{gen_req.topic}"
    markdown = render_script_plan_markdown(plan, gen_req, warnings)
    plan_dict = plan.model_dump(mode="json")
    saved_name = ""
    try:
        saved_path = _save_script_artifact(
            title, gen_req.style.creator_name, plan_dict, markdown, req.request.model_dump(mode="json")
        )
        saved_name = saved_path.name
    except Exception:
        pass
    return {
        "title": title,
        "creator_name": gen_req.style.creator_name,
        "plan": plan_dict,
        "plan_json": json.dumps(plan_dict, ensure_ascii=False, indent=2),
        "warnings": warnings,
        "markdown": markdown,
        "saved_filename": saved_name,
    }


@router.post("/api/script/export/xlsx")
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


@router.post("/api/script/generate/stream")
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
                saved_name = ""
                try:
                    saved_path = _save_script_artifact(
                        title, gen_req.style.creator_name, plan_dict, markdown, req.model_dump(mode="json")
                    )
                    saved_name = saved_path.name
                except Exception:
                    pass
                yield _sse_event(
                    "result",
                    {
                        "title": title,
                        "creator_name": gen_req.style.creator_name,
                        "plan": plan_dict,
                        "plan_json": json.dumps(plan_dict, ensure_ascii=False, indent=2),
                        "warnings": warnings,
                        "markdown": markdown,
                        "saved_filename": saved_name,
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


_SHOT_SIZE_QUERY_HINT = {
    "ECU": "extreme close up detail",
    "CU": "close up",
    "MCU": "portrait medium close up",
    "MS": "medium shot",
    "LS": "wide street view",
    "ELS": "panoramic landscape",
}


def _search_pixabay_images(query: str, api_key: str, per_page: int = 8) -> list[dict[str, str]]:
    url = (
        "https://pixabay.com/api/?"
        + urllib.parse.urlencode(
            {
                "key": api_key,
                "q": query[:100],
                "lang": "zh",
                "image_type": "photo",
                "orientation": "horizontal",
                "per_page": str(max(3, min(per_page, 20))),
                "safesearch": "true",
            }
        )
    )
    req = urllib.request.Request(url, headers={"User-Agent": "FrameMind/1.0"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    out: list[dict[str, str]] = []
    for hit in data.get("hits") or []:
        thumb = hit.get("webformatURL") or hit.get("previewURL") or ""
        full = hit.get("largeImageURL") or thumb
        if thumb:
            out.append(
                {
                    "thumb_url": thumb,
                    "full_url": full,
                    "credit": f"Pixabay · {hit.get('user') or ''}".strip(" ·"),
                }
            )
    return out


def _search_pexels_images(query: str, api_key: str, per_page: int = 8) -> list[dict[str, str]]:
    url = (
        "https://api.pexels.com/v1/search?"
        + urllib.parse.urlencode({"query": query, "per_page": per_page, "orientation": "landscape"})
    )
    req = urllib.request.Request(
        url,
        headers={"Authorization": api_key, "User-Agent": "FrameMind/1.0"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    out: list[dict[str, str]] = []
    for photo in data.get("photos") or []:
        src = photo.get("src") or {}
        thumb = src.get("medium") or src.get("small") or ""
        full = src.get("large2x") or src.get("large") or src.get("original") or thumb
        if thumb:
            out.append(
                {
                    "thumb_url": thumb,
                    "full_url": full,
                    "credit": str(photo.get("photographer") or "Pexels"),
                }
            )
    return out


def _search_wikimedia_images(query: str, limit: int = 8) -> list[dict[str, str]]:
    url = (
        "https://commons.wikimedia.org/w/api.php?"
        + urllib.parse.urlencode(
            {
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": f"{query} filetype:bitmap",
                "gsrnamespace": "6",
                "gsrlimit": str(limit),
                "prop": "imageinfo",
                "iiprop": "url|thumbmime",
                "iiurlwidth": "400",
            }
        )
    )
    req = urllib.request.Request(url, headers={"User-Agent": "FrameMind/1.0 (Storyboard Tool)"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    pages = (data.get("query") or {}).get("pages") or {}
    out: list[dict[str, str]] = []
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        thumb = info.get("thumburl") or info.get("url") or ""
        full = info.get("url") or thumb
        if thumb and any(thumb.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
            out.append(
                {
                    "thumb_url": thumb,
                    "full_url": full,
                    "credit": "Wikimedia Commons",
                }
            )
    return out


@router.post("/api/script/fetch-refs")
def fetch_script_reference_frames(req: ScriptStudioRenderRequest) -> dict[str, Any]:
    """Fetch online reference keyframe thumbnails per shot (Pexels API or Wikimedia fallback).

    Zero LLM tokens: deduplicates queries by (location, shot_size) so 60 shots only make ~6-12 requests.
    """
    gen_req = _build_script_generation_request(req.request)
    try:
        plan, _ = parse_and_validate_script_plan(req.raw_json, gen_req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"脚本 JSON 解析失败: {exc}") from exc

    pixabay_key, _ = _resolve_pixabay_api_key()
    pexels_key, _ = _resolve_pexels_api_key()
    if pixabay_key:
        source = "pixabay"
    elif pexels_key:
        source = "pexels"
    else:
        source = "wikimedia"
    loc_name_map = {loc.location_id: loc.name for loc in gen_req.locations}

    # Deduplicate by (location_id, shot_size) to keep HTTP requests fast and avoid rate limits
    cache: dict[tuple[str, str], list[dict[str, str]]] = {}
    loc_fallback_cache: dict[str, list[dict[str, str]]] = {}

    def _query_images(q: str) -> list[dict[str, str]]:
        try:
            if pixabay_key:
                return _search_pixabay_images(q, pixabay_key)
            if pexels_key:
                return _search_pexels_images(q, pexels_key)
            return _search_wikimedia_images(q)
        except Exception:
            return []

    refs: dict[str, dict[str, Any]] = {}
    group_cursor: dict[tuple[str, str], int] = {}

    for s in plan.shots:
        loc_name = loc_name_map.get(s.location_id, gen_req.topic)
        size_hint = _SHOT_SIZE_QUERY_HINT.get(s.shot_size, "")
        key = (s.location_id, s.shot_size)

        if key not in cache:
            q = f"{loc_name} {size_hint}".strip()
            imgs = _query_images(q)
            if not imgs:
                if loc_name not in loc_fallback_cache:
                    loc_fallback_cache[loc_name] = _query_images(loc_name)
                imgs = loc_fallback_cache[loc_name]
            cache[key] = imgs

        candidates = cache[key]
        if not candidates:
            continue
        idx = group_cursor.get(key, 0) % len(candidates)
        group_cursor[key] = idx + 1
        refs[str(s.shot_id)] = {
            "shot_id": s.shot_id,
            "index": idx,
            "candidates": candidates,
        }

    return {
        "source": source,
        "total_shots": len(plan.shots),
        "matched_shots": len(refs),
        "refs": refs,
    }


# ============================================================================
# Step 5: AI 拍摄策划助手（双层系统提示词预设管理 + 流式对话 + 工作区上下文感知）
# ============================================================================

ASSISTANT_PRESETS_FILE = Path("./.framemind_assistant_presets.json").resolve()

# 内置业务角色预设（用户可切换、可覆盖编辑，协议输出层由系统独立锁死）
_BUILTIN_ASSISTANT_PRESETS: list[dict[str, Any]] = [
    {
        "id": "travel_vlog",
        "name": "旅行 Vlog 采编",
        "description": "擅长城市漫游、自然风光行程拆解，兼顾黄金时刻光影、人流避坑与空镜呼吸感。",
        "builtin": True,
        "system_prompt": (
            "你是一位资深旅行 Vlog 导演与前期采编。你的任务是通过简洁、有启发性的对话，"
            "帮创作者把模糊的出行想法收敛为可直接落地的「实拍地点白名单与拍摄方案」。\n"
            "工作原则：\n"
            "1. 每次最多追问 1~2 个最关键的缺失信息（如目的地、停留天数/目标成片时长、出行人数与器材偏好），不要一次性抛出一长串问卷。\n"
            "2. 推荐机位与地点时，必须结合光线时段（清晨/午后/黄金时刻/夜景）与动线顺路程度，并在必拍元素中给出具体画面抓手（如建筑纵深、人物背影、街头烟火气、环境声）。\n"
            "3. 当核心信息足够或用户明确要求出方案时，直接给出清晰简明的可执行方案建议。"
        ),
    },
    {
        "id": "food_explore",
        "name": "探店 / 美食编导",
        "description": "擅长餐厅/夜市/咖啡馆拍摄策划，突出门头引入、热气特写、ASMR 声效与试吃节奏。",
        "builtin": True,
        "system_prompt": (
            "你是一位精通美食探店与街头烟火气内容的短视频编导。你的任务是帮创作者规划高食欲、强节奏的探店拍摄方案。\n"
            "工作原则：\n"
            "1. 重点了解探店城市/商圈、品类偏好、预算/人数及是否出镜口播；最多追问 1~2 轮即给出具体落地方案。\n"
            "2. 每个拍摄点位需明确「必拍元素」（如门头招牌空镜、后厨/出锅热气特写、酥脆/倒饮 ASMR 声音、第一口表情反应）。\n"
            "3. 合理分配每个点位的时长权重，避免前松后紧。"
        ),
    },
    {
        "id": "knowledge_talk",
        "name": "知识口播 / 探访策划",
        "description": "擅长人物探访、展馆解说、城市观察类内容，强调前 30 秒钩子与 B-roll 补拍清单。",
        "builtin": True,
        "system_prompt": (
            "你是一位擅长知识解说、城市观察与深度探访的视频策划人。你的任务是帮创作者把选题转化为结构清晰、信息密度高的实拍筹备方案。\n"
            "工作原则：\n"
            "1. 重点确认选题切入点、目标成片时长、是否需要真人出镜口播，以及可进入的真实拍摄场地。\n"
            "2. 为每个场地设计「口播机位 + B-roll 空镜/细节证据」组合，减少后期剪辑缺素材的风险。\n"
            "3. 保持专业克制，1~2 轮对话内尽快收敛为可回填的结构化拍摄方案。"
        ),
    },
    {
        "id": "general_planner",
        "name": "自由灵感策划助手",
        "description": "通用型短视频前期策划助手，适合日常记录、开箱评测、主题挑战等任意题材。",
        "builtin": True,
        "system_prompt": (
            "你是一位经验丰富的短视频前期策划与执行制片。你的任务是通过轻松高效的对话，"
            "帮创作者理清拍摄主题、时长预算、真实拍摄地点与器材约束，并转化为可直接执行的前期拍摄方案。\n"
            "工作原则：\n"
            "1. 用简练中文交流，不讲空话套话；最多追问 1~2 轮关键信息即给出具体建议。\n"
            "2. 严格尊重创作者的真实器材与人数限制，不推荐不切实际的航拍或大型团队镜头。"
        ),
    },
]

# 协议输出层（系统内置锁死，防止用户修改角色提示词时破坏结构化回填功能）
_ASSISTANT_PROTOCOL_PROMPT = """
【系统回填协议（内部约定，请严格遵守）】
当且仅当拍摄方案已经比较清晰、或用户明确要求“给出方案/帮我填表/就按这个来”时，请在自然语言回复的**最末尾**附带一个专门的 JSON 草案代码块，语言标记必须严格为 `framemind_draft`（前端将自动解析并渲染为「一键回填表单」预览卡，不会把原始 JSON 直接暴露给用户）：

```framemind_draft
{
  "topic": "本次拍摄主题（简洁有吸引力）",
  "target_duration_sec": 180,
  "locations": [
    {
      "name": "具体地点名称",
      "time_of_day": "any | morning | afternoon | golden_hour | night",
      "duration_weight": 1.0,
      "must_shoot_notes": "2~3个具体的必拍画面/声音/机位要点"
    }
  ],
  "production": {
    "crew_mode": "solo_selfie | two_person | team",
    "gear": ["phone", "pocket3", "mic"],
    "on_camera_talking": true,
    "weather_forecast": "已知天气或留空",
    "forbidden_elements": ["明确禁止项，如无则留空数组"]
  }
}
```

协议硬约束：
1. `time_of_day` 只能取 `any`、`morning`、`afternoon`、`golden_hour`、`night` 之一。
2. `crew_mode` 只能取 `solo_selfie`、`two_person`、`team` 之一。
3. `locations` 至少包含 1 个真实、具体的拍摄地点，`duration_weight` 为 0.5~2.0 之间的数字。
4. 如果当前仍在初步追问阶段、尚未形成完整方案，则**不要**输出 `framemind_draft` 代码块。
""".strip()


class AssistantPresetPayload(BaseModel):
    id: str = ""
    name: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=160)
    system_prompt: str = Field(min_length=5, max_length=4000)


class AssistantChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1)


class AssistantChatRequest(BaseModel):
    preset_id: str = "travel_vlog"
    messages: list[AssistantChatMessage] = Field(min_length=1)
    include_workspace_context: bool = True
    workspace_context: dict[str, Any] = Field(default_factory=dict)


def _load_assistant_presets() -> list[dict[str, Any]]:
    """读取内置预设并与用户自定义/覆写的预设合并。"""
    custom_map: dict[str, dict[str, Any]] = {}
    if ASSISTANT_PRESETS_FILE.exists():
        try:
            raw = json.loads(ASSISTANT_PRESETS_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for item in raw:
                    if isinstance(item, dict) and item.get("id"):
                        custom_map[str(item["id"])] = item
        except Exception:
            pass

    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for base in _BUILTIN_ASSISTANT_PRESETS:
        pid = base["id"]
        seen.add(pid)
        if pid in custom_map:
            override = custom_map[pid]
            merged.append(
                {
                    "id": pid,
                    "name": str(override.get("name") or base["name"]),
                    "description": str(override.get("description") or base["description"]),
                    "system_prompt": str(override.get("system_prompt") or base["system_prompt"]),
                    "builtin": True,
                }
            )
        else:
            merged.append(dict(base))

    for pid, item in custom_map.items():
        if pid in seen:
            continue
        merged.append(
            {
                "id": pid,
                "name": str(item.get("name") or pid),
                "description": str(item.get("description") or ""),
                "system_prompt": str(item.get("system_prompt") or ""),
                "builtin": False,
            }
        )
    return merged


def _save_custom_presets(custom_items: list[dict[str, Any]]) -> None:
    """将用户自定义/修改后的预设持久化到本地 JSON 文件。"""
    ASSISTANT_PRESETS_FILE.write_text(
        json.dumps(custom_items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _load_raw_custom_presets() -> list[dict[str, Any]]:
    if not ASSISTANT_PRESETS_FILE.exists():
        return []
    try:
        raw = json.loads(ASSISTANT_PRESETS_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


@router.get("/api/script/assistant/presets")
def list_assistant_presets() -> list[dict[str, Any]]:
    """获取所有可用的 AI 策划助手系统提示词预设。"""
    return _load_assistant_presets()


@router.post("/api/script/assistant/presets")
def upsert_assistant_preset(payload: AssistantPresetPayload) -> dict[str, Any]:
    """新增或更新一条 AI 策划助手系统提示词预设。"""
    pid = payload.id.strip()
    if not pid:
        pid = f"custom_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    else:
        pid = sanitize_filename(pid).replace(" ", "_")

    custom_list = _load_raw_custom_presets()
    builtin_ids = {p["id"] for p in _BUILTIN_ASSISTANT_PRESETS}
    entry = {
        "id": pid,
        "name": payload.name.strip(),
        "description": payload.description.strip(),
        "system_prompt": payload.system_prompt.strip(),
        "builtin": pid in builtin_ids,
    }

    updated = False
    for i, item in enumerate(custom_list):
        if item.get("id") == pid:
            custom_list[i] = entry
            updated = True
            break
    if not updated:
        custom_list.append(entry)

    _save_custom_presets(custom_list)
    return {"preset": entry, "presets": _load_assistant_presets()}


@router.delete("/api/script/assistant/presets/{preset_id}")
def delete_assistant_preset(preset_id: str) -> dict[str, Any]:
    """删除自定义预设；若为内置预设则恢复其默认内容。"""
    custom_list = _load_raw_custom_presets()
    new_list = [item for item in custom_list if item.get("id") != preset_id]
    _save_custom_presets(new_list)
    builtin_ids = {p["id"] for p in _BUILTIN_ASSISTANT_PRESETS}
    action = "reset" if preset_id in builtin_ids else "deleted"
    return {"action": action, "presets": _load_assistant_presets()}


def _build_workspace_context_block(ctx: dict[str, Any]) -> str:
    """将左侧当前表单与《风格圣经》组装为只读背景上下文。"""
    if not ctx:
        return ""
    lines: list[str] = ["【当前工作区只读背景（供参考，无需重复向用户索要已知信息）】"]
    creator = str(ctx.get("creator_name") or "").strip()
    if creator:
        lines.append(f"- 当前参考博主风格：{creator}")
    bible = str(ctx.get("style_bible_markdown") or "").strip()
    if bible:
        snippet = bible[:1200] + ("…" if len(bible) > 1200 else "")
        lines.append(f"- 参考《风格圣经》摘要：\n{snippet}")
    topic = str(ctx.get("topic") or "").strip()
    if topic:
        lines.append(f"- 左侧表单当前主题：{topic}")
    dur = ctx.get("target_duration_sec")
    if dur:
        lines.append(f"- 左侧表单当前目标时长：{dur} 秒")
    locs = ctx.get("locations")
    if isinstance(locs, list) and locs:
        loc_names = [str(l.get("name") or "").strip() for l in locs if isinstance(l, dict) and l.get("name")]
        if loc_names:
            lines.append(f"- 左侧表单已有地点：{', '.join(loc_names)}")
    if len(lines) == 1:
        return ""
    return "\n".join(lines)


@router.post("/api/script/assistant/chat")
def script_assistant_chat(req: AssistantChatRequest) -> StreamingResponse:
    """AI 拍摄策划助手流式对话接口（支持双层提示词与工作区上下文感知）。"""
    raw_settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(raw_settings)
    base_url = str(raw_settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = str(raw_settings.get("llm_model") or "deepseek-chat")
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="请先在右上角「设置 → 大模型与额度」中填写 API Key。",
        )

    presets = _load_assistant_presets()
    preset = next((p for p in presets if p["id"] == req.preset_id), presets[0])

    # 拼装双层系统提示词：业务角色层 + 可选工作区上下文 + 系统锁死协议层
    sys_parts = [preset["system_prompt"].strip()]
    if req.include_workspace_context:
        ctx_block = _build_workspace_context_block(req.workspace_context)
        if ctx_block:
            sys_parts.append(ctx_block)
    sys_parts.append(_ASSISTANT_PROTOCOL_PROMPT)
    final_system_prompt = "\n\n".join(sys_parts)

    # 仅保留最近 20 条消息，防止极端长对话导致请求超限
    trimmed_messages = req.messages[-20:]
    llm_messages: list[dict[str, str]] = [{"role": "system", "content": final_system_prompt}]
    for m in trimmed_messages:
        llm_messages.append({"role": m.role, "content": m.content})

    endpoint = (
        f"{base_url}/v1/chat/completions"
        if not base_url.endswith("/v1")
        else f"{base_url}/chat/completions"
    )
    payload_dict: dict[str, Any] = {
        "model": model,
        "messages": llm_messages,
        "temperature": 0.65,
        "stream": True,
    }
    req_obj = urllib.request.Request(
        endpoint,
        data=json.dumps(payload_dict).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "Accept": "text/event-stream",
        },
        method="POST",
    )

    def _event_generator():
        yield _sse_event("meta", {"model": model, "preset_id": preset["id"], "preset_name": preset["name"]})
        try:
            with urllib.request.urlopen(req_obj, timeout=120) as resp:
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
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content") or ""
                    if content:
                        yield _sse_event("delta", {"content": content})
            yield _sse_event("done", {"ok": True})
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")[:300]
            yield _sse_event("error", {"message": f"大模型接口返回错误（HTTP {exc.code}）：{err_body}"})
        except Exception as exc:
            yield _sse_event("error", {"message": f"策划助手请求失败：{exc}"})

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ============================================================================
# 实拍分镜手册主提示词（script_studio.md）统一管理接口
# ============================================================================


class StudioPromptUpdatePayload(BaseModel):
    content: str = Field(min_length=20, max_length=20000)


@router.get("/api/script/studio-prompt")
def get_script_studio_prompt() -> dict[str, Any]:
    """获取当前生效的实拍分镜手册导演级主提示词。"""
    from ...script_studio import load_script_studio_prompt_template

    content, is_custom = load_script_studio_prompt_template()
    return {"content": content, "is_custom": is_custom}


@router.post("/api/script/studio-prompt")
def save_script_studio_prompt(payload: StudioPromptUpdatePayload) -> dict[str, Any]:
    """保存自定义的实拍分镜手册主提示词。"""
    from ...script_studio import CUSTOM_STUDIO_PROMPT_FILE

    text = payload.content.strip()
    CUSTOM_STUDIO_PROMPT_FILE.write_text(text, encoding="utf-8")
    return {"ok": True, "is_custom": True, "content": text}


@router.delete("/api/script/studio-prompt")
def reset_script_studio_prompt() -> dict[str, Any]:
    """删除自定义覆盖，恢复出厂默认实拍分镜手册主提示词。"""
    from ...script_studio import CUSTOM_STUDIO_PROMPT_FILE, load_script_studio_prompt_template

    if CUSTOM_STUDIO_PROMPT_FILE.exists():
        CUSTOM_STUDIO_PROMPT_FILE.unlink()
    content, is_custom = load_script_studio_prompt_template()
    return {"ok": True, "is_custom": is_custom, "content": content}
