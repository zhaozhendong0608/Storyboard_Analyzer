from __future__ import annotations

import json
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from ...drama_studio import (
    DramaProject,
    DramaStoryboardPlan,
    build_drama_storyboard_prompt,
    build_sequel_ideas_prompt,
    build_sequel_script_prompt,
    parse_and_validate_drama_plan,
    render_drama_plan_markdown,
    render_drama_plan_xlsx,
)
from ...script_studio import _extract_json_block
from ...ingestor import sanitize_filename
from ..server import (
    OUTPUT_ROOT,
    _estimate_tokens,
    _get_obsidian_root,
    _load_settings,
    _resolve_llm_api_key,
    _sse_event,
)

router = APIRouter()

DRAMA_PROJECTS_DIR = OUTPUT_ROOT / "_drama_projects"


class DramaProjectUpsertRequest(BaseModel):
    project_id: str = ""
    name: str = Field(min_length=1)
    logline: str = ""
    recurring_locations: str = ""
    recurring_characters: str = ""
    default_camera_setup: str = "单机位多角度补拍"
    default_gear: str = "手机/微单 + 三脚架 + 领夹麦"
    style_reference: str = ""


class DramaEpisodeGenerateRequest(BaseModel):
    project_id: str = Field(min_length=1)
    episode_number: int = Field(ge=1, default=1)
    episode_title: str = Field(min_length=1)
    target_duration_sec: int = Field(ge=15, le=1800, default=160)
    raw_script: str = Field(min_length=10)
    camera_setup: str = ""
    gear: str = ""
    extra_notes: str = ""
    previous_episode_files: list[str] = Field(default_factory=list)


class DramaEpisodeRenderRequest(BaseModel):
    request: DramaEpisodeGenerateRequest
    raw_json: str = Field(min_length=2)


class DramaExportXlsxRequest(BaseModel):
    project_name: str = "剧情项目"
    episode_label: str = "EP01"
    plan: dict[str, Any]


class DramaExportObsidianRequest(BaseModel):
    project_name: str = "剧情项目"
    episode_label: str = "EP01"
    episode_title: str = "未命名分集"
    markdown: str = Field(min_length=1)


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _project_dir(project_id: str) -> Path:
    safe_id = sanitize_filename(project_id.strip())
    if not safe_id:
        raise HTTPException(status_code=400, detail="无效的项目 ID")
    return DRAMA_PROJECTS_DIR / safe_id


def _load_project(project_id: str) -> DramaProject:
    pdir = _project_dir(project_id)
    pfile = pdir / "project.json"
    if not pfile.is_file():
        raise HTTPException(status_code=404, detail=f"未找到项目: {project_id}")
    return DramaProject.model_validate_json(pfile.read_text(encoding="utf-8"))


def _episode_label(ep_num: int) -> str:
    return f"EP{ep_num:02d}"


def _load_previous_episodes(project_id: str, filenames: list[str]) -> list[dict[str, Any]]:
    ep_dir = _project_dir(project_id) / "episodes"
    results: list[dict[str, Any]] = []
    for fname in filenames:
        safe_name = Path(fname).name
        target = ep_dir / safe_name
        if not target.is_file():
            continue
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            plan = data.get("plan") or {}
            results.append(
                {
                    "episode_label": data.get("episode_label") or "",
                    "episode_title": data.get("episode_title") or "",
                    "continuity": plan.get("continuity") or {},
                }
            )
        except Exception:
            continue
    return results


def _next_version_number(ep_dir: Path, ep_num: int) -> int:
    prefix = f"ep{ep_num:02d}_v"
    max_v = 0
    if ep_dir.exists():
        for p in ep_dir.glob(f"{prefix}*.json"):
            m = re.match(rf"^ep{ep_num:02d}_v(\d+)", p.stem)
            if m:
                max_v = max(max_v, int(m.group(1)))
    return max_v + 1


def _save_episode_version(
    project: DramaProject,
    req: DramaEpisodeGenerateRequest,
    plan: DramaStoryboardPlan,
    markdown: str,
) -> dict[str, Any]:
    ep_dir = _project_dir(project.project_id) / "episodes"
    ep_dir.mkdir(parents=True, exist_ok=True)
    version = _next_version_number(ep_dir, req.episode_number)
    ep_lbl = _episode_label(req.episode_number)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"ep{req.episode_number:02d}_v{version}_{ts}.json"
    out_path = ep_dir / fname

    plan_dict = plan.model_dump(mode="json")
    payload = {
        "filename": fname,
        "project_id": project.project_id,
        "project_name": project.name,
        "episode_number": req.episode_number,
        "episode_label": ep_lbl,
        "episode_title": req.episode_title.strip(),
        "version": version,
        "starred": False,
        "shot_count": len(plan.shots),
        "target_duration_sec": req.target_duration_sec,
        "total_estimated_sec": plan.total_estimated_sec,
        "created_at": _now_str(),
        "raw_script": req.raw_script,
        "camera_setup": req.camera_setup,
        "gear": req.gear,
        "extra_notes": req.extra_notes,
        "previous_episode_files": req.previous_episode_files,
        "plan": plan_dict,
        "markdown": markdown,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Touch project updated_at
    project.updated_at = _now_str()
    (_project_dir(project.project_id) / "project.json").write_text(
        project.model_dump_json(indent=2), encoding="utf-8"
    )
    return payload


@router.get("/api/drama/projects")
def list_drama_projects() -> list[dict[str, Any]]:
    DRAMA_PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    for pdir in DRAMA_PROJECTS_DIR.iterdir():
        pfile = pdir / "project.json"
        if not pdir.is_dir() or not pfile.is_file():
            continue
        try:
            proj = DramaProject.model_validate_json(pfile.read_text(encoding="utf-8"))
            ep_dir = pdir / "episodes"
            ep_files = list(ep_dir.glob("*.json")) if ep_dir.exists() else []
            ep_nums: set[int] = set()
            starred_count = 0
            for ef in ep_files:
                try:
                    ed = json.loads(ef.read_text(encoding="utf-8"))
                    ep_nums.add(int(ed.get("episode_number") or 1))
                    if ed.get("starred"):
                        starred_count += 1
                except Exception:
                    continue
            d = proj.model_dump(mode="json")
            d["episode_count"] = len(ep_nums)
            d["version_count"] = len(ep_files)
            d["starred_count"] = starred_count
            d["_mtime"] = pfile.stat().st_mtime
            items.append(d)
        except Exception:
            continue
    items.sort(key=lambda x: x.pop("_mtime", 0), reverse=True)
    return items


@router.post("/api/drama/projects")
def upsert_drama_project(req: DramaProjectUpsertRequest) -> dict[str, Any]:
    DRAMA_PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    now = _now_str()
    if req.project_id.strip():
        pid = sanitize_filename(req.project_id.strip())
    else:
        slug = sanitize_filename(req.name.strip())[:32]
        pid = f"{slug}_{datetime.now().strftime('%m%d%H%M%S')}"

    pdir = _project_dir(pid)
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "episodes").mkdir(parents=True, exist_ok=True)

    pfile = pdir / "project.json"
    created_at = now
    if pfile.is_file():
        try:
            old = json.loads(pfile.read_text(encoding="utf-8"))
            created_at = old.get("created_at") or now
        except Exception:
            pass

    proj = DramaProject(
        project_id=pid,
        name=req.name.strip(),
        logline=req.logline.strip(),
        recurring_locations=req.recurring_locations.strip(),
        recurring_characters=req.recurring_characters.strip(),
        default_camera_setup=req.default_camera_setup.strip() or "单机位多角度补拍",
        default_gear=req.default_gear.strip() or "手机/微单 + 三脚架 + 领夹麦",
        style_reference=req.style_reference.strip(),
        created_at=created_at,
        updated_at=now,
    )
    pfile.write_text(proj.model_dump_json(indent=2), encoding="utf-8")
    return proj.model_dump(mode="json")


@router.delete("/api/drama/projects/{project_id}")
def delete_drama_project(project_id: str) -> dict[str, Any]:
    pdir = _project_dir(project_id)
    if not pdir.exists():
        raise HTTPException(status_code=404, detail="项目不存在")
    shutil.rmtree(pdir)
    return {"ok": True, "project_id": project_id}


@router.get("/api/drama/projects/{project_id}/episodes")
def list_drama_episodes(
    project_id: str,
    q: str = "",
    starred_only: bool = False,
) -> list[dict[str, Any]]:
    _load_project(project_id)
    ep_dir = _project_dir(project_id) / "episodes"
    if not ep_dir.exists():
        return []

    needle = q.strip().lower()
    items: list[dict[str, Any]] = []
    for ef in ep_dir.glob("*.json"):
        try:
            data = json.loads(ef.read_text(encoding="utf-8"))
            if starred_only and not data.get("starred"):
                continue
            if needle:
                haystack = " ".join(
                    [
                        str(data.get("episode_label") or ""),
                        str(data.get("episode_title") or ""),
                        str(data.get("raw_script") or ""),
                        str(((data.get("plan") or {}).get("continuity") or {}).get("episode_summary") or ""),
                    ]
                ).lower()
                if needle not in haystack:
                    continue
            cont = (data.get("plan") or {}).get("continuity") or {}
            items.append(
                {
                    "filename": ef.name,
                    "episode_number": int(data.get("episode_number") or 1),
                    "episode_label": data.get("episode_label") or _episode_label(int(data.get("episode_number") or 1)),
                    "episode_title": data.get("episode_title") or ef.stem,
                    "version": int(data.get("version") or 1),
                    "starred": bool(data.get("starred")),
                    "shot_count": int(data.get("shot_count") or 0),
                    "target_duration_sec": data.get("target_duration_sec") or 0,
                    "total_estimated_sec": data.get("total_estimated_sec") or 0,
                    "created_at": data.get("created_at") or "",
                    "episode_summary": cont.get("episode_summary") or "",
                    "ending_hook": cont.get("ending_hook") or "",
                }
            )
        except Exception:
            continue

    items.sort(key=lambda x: (x["episode_number"], -x["version"]))
    return items


@router.get("/api/drama/projects/{project_id}/episodes/{episode_file}")
def get_drama_episode_detail(project_id: str, episode_file: str) -> dict[str, Any]:
    _load_project(project_id)
    target = _project_dir(project_id) / "episodes" / Path(episode_file).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="未找到该分集版本")
    return json.loads(target.read_text(encoding="utf-8"))


@router.post("/api/drama/projects/{project_id}/episodes/{episode_file}/star")
def toggle_drama_episode_star(project_id: str, episode_file: str) -> dict[str, Any]:
    _load_project(project_id)
    target = _project_dir(project_id) / "episodes" / Path(episode_file).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="未找到该分集版本")
    data = json.loads(target.read_text(encoding="utf-8"))
    data["starred"] = not bool(data.get("starred"))
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"filename": target.name, "starred": data["starred"]}


@router.post("/api/drama/prompt")
def build_drama_prompt_endpoint(req: DramaEpisodeGenerateRequest) -> dict[str, Any]:
    project = _load_project(req.project_id)
    prev_eps = _load_previous_episodes(req.project_id, req.previous_episode_files)
    ep_lbl = _episode_label(req.episode_number)
    sys_p, user_p = build_drama_storyboard_prompt(
        project=project,
        episode_label=ep_lbl,
        episode_title=req.episode_title.strip(),
        raw_script=req.raw_script,
        target_duration_sec=req.target_duration_sec,
        camera_setup=req.camera_setup,
        gear=req.gear,
        extra_notes=req.extra_notes,
        previous_episodes=prev_eps,
    )
    combined = f"{sys_p}\n\n---\n\n{user_p}"
    return {
        "title": f"{project.name}_{ep_lbl}_{req.episode_title.strip()}",
        "system_prompt": sys_p,
        "user_prompt": user_p,
        "combined_prompt": combined,
        "estimated_tokens": _estimate_tokens(combined),
    }


@router.post("/api/drama/render")
def render_drama_json_endpoint(req: DramaEpisodeRenderRequest) -> dict[str, Any]:
    project = _load_project(req.request.project_id)
    ep_lbl = _episode_label(req.request.episode_number)
    try:
        plan, warnings = parse_and_validate_drama_plan(req.raw_json)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"分镜 JSON 解析或校验失败: {exc}") from exc

    md = render_drama_plan_markdown(plan, project.name, ep_lbl, warnings)
    saved = _save_episode_version(project, req.request, plan, md)
    saved["warnings"] = warnings
    return saved


def _check_invite_quota(request: Request) -> str:
    """If the user is logged in via an invite code, verify remaining quota > 0."""
    from .quota import INVITE_COOKIE_NAME, get_quota_store

    code = (request.cookies.get(INVITE_COOKIE_NAME) or "").strip()
    if not code:
        return ""
    ok, msg, _ = get_quota_store().check_quota(code)
    if not ok:
        raise HTTPException(status_code=402, detail=msg)
    return code


def _record_invite_usage(
    invite_code: str,
    action: str,
    model: str,
    usage: dict[str, Any] | None,
    fallback_prompt: str = "",
    fallback_completion: str = "",
) -> None:
    if not invite_code:
        return
    from .quota import get_quota_store

    u = usage or {}
    pt = int(u.get("prompt_tokens") or 0)
    ct = int(u.get("completion_tokens") or 0)
    tt = int(u.get("total_tokens") or 0)
    if tt <= 0:
        pt = _estimate_tokens(fallback_prompt)
        ct = _estimate_tokens(fallback_completion)
        tt = pt + ct
    get_quota_store().record_usage(
        code=invite_code,
        action=action,
        model=model,
        prompt_tokens=pt,
        completion_tokens=ct,
        total_tokens=tt,
    )


@router.post("/api/drama/generate/stream")
def generate_drama_stream_endpoint(req: DramaEpisodeGenerateRequest, request: Request) -> StreamingResponse:
    invite_code = _check_invite_quota(request)
    project = _load_project(req.project_id)
    prev_eps = _load_previous_episodes(req.project_id, req.previous_episode_files)
    ep_lbl = _episode_label(req.episode_number)

    settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(settings)
    base_url = (settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = settings.get("llm_model") or "deepseek-chat"
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="未配置大模型 API Key，请先点击右上角「模型设置」填写或使用零 API 复制 Prompt。",
        )

    sys_p, user_p = build_drama_storyboard_prompt(
        project=project,
        episode_label=ep_lbl,
        episode_title=req.episode_title.strip(),
        raw_script=req.raw_script,
        target_duration_sec=req.target_duration_sec,
        camera_setup=req.camera_setup,
        gear=req.gear,
        extra_notes=req.extra_notes,
        previous_episodes=prev_eps,
    )

    def _stream():
        yield _sse_event(
            "meta",
            {
                "project_name": project.name,
                "episode_label": ep_lbl,
                "episode_title": req.episode_title.strip(),
                "model": model,
            },
        )
        endpoint = f"{base_url}/chat/completions"
        if not base_url.endswith("/v1") and "deepseek.com" not in base_url:
            endpoint = f"{base_url}/v1/chat/completions"

        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": sys_p},
                {"role": "user", "content": user_p},
            ],
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": 0.4,
        }
        http_req = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        full_chunks: list[str] = []
        usage_info: dict[str, Any] | None = None
        try:
            with urllib.request.urlopen(http_req, timeout=240) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        if chunk.get("usage"):
                            usage_info = chunk["usage"]
                        delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                        text = delta.get("content") or ""
                        if text:
                            full_chunks.append(text)
                            yield _sse_event("chunk", {"text": text})
                    except Exception:
                        continue
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")[:300]
            yield _sse_event("error", {"detail": f"模型接口报错 ({exc.code}): {err_body}"})
            return
        except Exception as exc:
            yield _sse_event("error", {"detail": f"流式生成中断: {exc}"})
            return

        raw_out = "".join(full_chunks)
        _record_invite_usage(invite_code, "drama_storyboard", model, usage_info, sys_p + user_p, raw_out)
        try:
            plan, warnings = parse_and_validate_drama_plan(raw_out)
            md = render_drama_plan_markdown(plan, project.name, ep_lbl, warnings)
            saved = _save_episode_version(project, req, plan, md)
            saved["warnings"] = warnings
            yield _sse_event("done", saved)
        except Exception as exc:
            yield _sse_event(
                "error",
                {"detail": f"生成完成但 JSON 校验失败: {exc}。可复制原始内容排查。"},
            )

    return StreamingResponse(_stream(), media_type="text/event-stream")


@router.post("/api/drama/export-xlsx")
def export_drama_xlsx_endpoint(req: DramaExportXlsxRequest) -> Response:
    try:
        plan = DramaStoryboardPlan.model_validate(req.plan)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"分镜数据格式有误: {exc}") from exc

    xlsx_bytes = render_drama_plan_xlsx(plan, req.project_name, req.episode_label)
    safe_name = sanitize_filename(f"{req.project_name}_{req.episode_label}_{plan.episode_title}")
    encoded = urllib.parse.quote(f"{safe_name}.xlsx")
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.post("/api/drama/export-obsidian")
def export_drama_obsidian_endpoint(req: DramaExportObsidianRequest) -> dict[str, Any]:
    obs_root = _get_obsidian_root()
    if obs_root is None:
        raise HTTPException(status_code=400, detail="请先在顶部/设置中配置有效的 Obsidian 仓库目录")
    proj_dir = obs_root / sanitize_filename(req.project_name)
    proj_dir.mkdir(parents=True, exist_ok=True)
    fname = sanitize_filename(f"剧情分镜_{req.episode_label}_{req.episode_title}") + ".md"
    out_path = proj_dir / fname
    out_path.write_text(req.markdown, encoding="utf-8")
    return {"ok": True, "path": str(out_path)}


class DramaSequelIdeasRequest(BaseModel):
    project_id: str = Field(min_length=1)
    prev_episode_file: str = Field(min_length=1)
    next_episode_number: int = Field(ge=1, default=2)
    user_hint: str = ""


class DramaSequelWriteRequest(BaseModel):
    project_id: str = Field(min_length=1)
    prev_episode_file: str = Field(min_length=1)
    next_episode_number: int = Field(ge=1, default=2)
    target_duration_sec: int = Field(ge=30, le=1800, default=160)
    user_idea: str = ""


def _resolve_chat_endpoint() -> tuple[str, str, str]:
    settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(settings)
    base_url = (settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = settings.get("llm_model") or "deepseek-chat"
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="未配置大模型 API Key，请先点击右上角「模型设置」填写。",
        )
    endpoint = f"{base_url}/chat/completions"
    if not base_url.endswith("/v1") and "deepseek.com" not in base_url:
        endpoint = f"{base_url}/v1/chat/completions"
    return endpoint, api_key, model


@router.post("/api/drama/sequel/ideas")
def generate_drama_sequel_ideas(req: DramaSequelIdeasRequest, request: Request) -> dict[str, Any]:
    invite_code = _check_invite_quota(request)
    project = _load_project(req.project_id)
    prev_path = _project_dir(req.project_id) / "episodes" / Path(req.prev_episode_file).name
    if not prev_path.is_file():
        raise HTTPException(status_code=404, detail="未找到上一集档案")
    prev_ep = json.loads(prev_path.read_text(encoding="utf-8"))

    endpoint, api_key, model = _resolve_chat_endpoint()
    next_lbl = _episode_label(req.next_episode_number)
    sys_p, user_p = build_sequel_ideas_prompt(project, prev_ep, next_lbl, req.user_hint)

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_p},
            {"role": "user", "content": user_p},
        ],
        "temperature": 0.85,
        "stream": False,
    }
    http_req = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(http_req, timeout=120) as resp:
            resp_data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        content = ((resp_data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        _record_invite_usage(invite_code, "drama_sequel_ideas", model, resp_data.get("usage"), sys_p + user_p, content)
        cleaned = _extract_json_block(content)
        parsed = json.loads(cleaned)
        ideas = parsed.get("ideas") if isinstance(parsed, dict) else parsed
        if not isinstance(ideas, list):
            raise ValueError("模型未返回 ideas 数组")
        return {"ideas": ideas[:3]}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:300]
        raise HTTPException(status_code=502, detail=f"模型接口报错 ({exc.code}): {err_body}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"生成续集灵感失败: {exc}") from exc


@router.post("/api/drama/sequel/write/stream")
def stream_drama_sequel_script(req: DramaSequelWriteRequest, request: Request) -> StreamingResponse:
    invite_code = _check_invite_quota(request)
    project = _load_project(req.project_id)
    prev_path = _project_dir(req.project_id) / "episodes" / Path(req.prev_episode_file).name
    if not prev_path.is_file():
        raise HTTPException(status_code=404, detail="未找到上一集档案")
    prev_ep = json.loads(prev_path.read_text(encoding="utf-8"))

    endpoint, api_key, model = _resolve_chat_endpoint()
    next_lbl = _episode_label(req.next_episode_number)
    sys_p, user_p = build_sequel_script_prompt(
        project=project,
        prev_episode=prev_ep,
        next_episode_label=next_lbl,
        target_duration_sec=req.target_duration_sec,
        user_idea=req.user_idea,
    )

    def _stream():
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": sys_p},
                {"role": "user", "content": user_p},
            ],
            "temperature": 0.75,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        http_req = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        chunks: list[str] = []
        usage_info: dict[str, Any] | None = None
        try:
            with urllib.request.urlopen(http_req, timeout=240) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        if chunk.get("usage"):
                            usage_info = chunk["usage"]
                        delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                        text = delta.get("content") or ""
                        if text:
                            chunks.append(text)
                            yield _sse_event("chunk", {"text": text})
                    except Exception:
                        continue
            full_script = "".join(chunks)
            _record_invite_usage(invite_code, "drama_sequel_write", model, usage_info, sys_p + user_p, full_script)
            yield _sse_event("done", {"script": full_script})
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")[:300]
            yield _sse_event("error", {"detail": f"模型接口报错 ({exc.code}): {err_body}"})
        except Exception as exc:
            yield _sse_event("error", {"detail": f"生成续集剧本失败: {exc}"})

    return StreamingResponse(_stream(), media_type="text/event-stream")
