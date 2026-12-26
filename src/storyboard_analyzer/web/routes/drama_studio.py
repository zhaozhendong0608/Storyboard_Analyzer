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
    DramaCharacterProfile,
    DramaEpisodeOutline,
    DramaProject,
    DramaStoryboardPlan,
    build_drama_storyboard_prompt,
    build_episode_repair_prompt,
    build_sequel_ideas_prompt,
    build_sequel_script_prompt,
    build_storyline_audit_prompt,
    extract_audit_repair_plan,
    parse_and_validate_drama_plan,
    render_actor_script_html,
    render_actor_script_markdown,
    render_actor_script_pdf,
    render_actor_script_xlsx,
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
    genre_and_tone: str | None = None
    world_and_environment: str | None = None
    core_conflict_and_rules: str | None = None
    recurring_locations: str = ""
    recurring_characters: str = ""
    characters: list[DramaCharacterProfile] | None = None
    episode_outlines: list[DramaEpisodeOutline] | None = None
    default_camera_setup: str = "单机位多角度补拍"
    default_gear: str = "手机/微单 + 三脚架 + 领夹麦"
    style_reference: str = ""


class DramaProjectBiblePatchRequest(BaseModel):
    """局部更新剧情项目的剧集圣经、出镜人物表与分集大纲。"""

    logline: str | None = None
    genre_and_tone: str | None = None
    world_and_environment: str | None = None
    core_conflict_and_rules: str | None = None
    recurring_locations: str | None = None
    recurring_characters: str | None = None
    characters: list[DramaCharacterProfile] | None = None
    episode_outlines: list[DramaEpisodeOutline] | None = None
    merge_mode: str = Field(default="replace", description="replace（覆盖）或 append（增量追加）")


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
    version_tag: str = ""  # 如 "AI修复"，用于标识版本来源
    client_task_id: str = ""  # 稳定请求标识，用于幂等防重复扣费
    task_mode: str = "drama"  # drama | knowledge | enrollment | animation
    task_meta: dict[str, Any] = Field(default_factory=dict)  # 场景结构化参数（教学对象、课程事实、角色外观等）


class DramaEpisodeRenderRequest(BaseModel):
    request: DramaEpisodeGenerateRequest
    raw_json: str = Field(min_length=2)


class DramaExportXlsxRequest(BaseModel):
    project_name: str = "剧情项目"
    episode_label: str = "EP01"
    plan: dict[str, Any]
    actor_name: str = ""  # 可选：指定单个角色导出专属台本
    version_label: str = ""  # 可选：版本号标识


class ShootingProgressSaveRequest(BaseModel):
    done_shots: dict[str, bool] = Field(default_factory=dict)
    retake_shots: dict[str, bool] = Field(default_factory=dict)
    current_shot_idx: int = Field(ge=0, default=0)
    view_mode: str = Field(default="one")


class SingleShotUpdateRequest(BaseModel):
    estimated_duration_sec: float | None = Field(default=None, ge=0.5, le=600)
    shot_size: str | None = None
    camera_angle_and_movement: str | None = None
    visual_and_acting: str | None = None
    speaker: str | None = None
    acting_cue: str | None = None
    dialogue: str | None = None
    audio_and_rhythm: str | None = None
    save_as_new: bool = False  # 定稿版本编辑时显式确认另存为新版本


class DramaExportObsidianRequest(BaseModel):
    project_name: str = "剧情项目"
    episode_label: str = "EP01"
    episode_title: str = "未命名分集"
    markdown: str = Field(min_length=1)
    doc_type: str = "director"  # "director" 或 "actor"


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
    actor_md = render_actor_script_markdown(plan, project.name, ep_lbl)
    v_tag = req.version_tag.strip()
    auto_star = v_tag == "AI修复"

    # 若为 AI 修复生成的新版本，自动取消同集旧定稿并将本版本设为唯一定稿
    if auto_star:
        for other in ep_dir.glob("*.json"):
            try:
                other_data = json.loads(other.read_text(encoding="utf-8"))
                if int(other_data.get("episode_number") or 1) == req.episode_number and other_data.get("starred"):
                    other_data["starred"] = False
                    other.write_text(json.dumps(other_data, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                continue

    payload = {
        "filename": fname,
        "project_id": project.project_id,
        "project_name": project.name,
        "episode_number": req.episode_number,
        "episode_label": ep_lbl,
        "episode_title": req.episode_title.strip(),
        "version": version,
        "version_tag": v_tag,
        "starred": auto_star,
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
        "actor_markdown": actor_md,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if auto_star:
        _rebuild_project_memory_archive(project.project_id)

    # Touch project updated_at
    project.updated_at = _now_str()
    (_project_dir(project.project_id) / "project.json").write_text(
        project.model_dump_json(indent=2), encoding="utf-8"
    )
    return payload


def _enforce_project_access(request: Request, project_id: str) -> None:
    from .auth import get_current_user_optional, get_user_store

    user = get_current_user_optional(request)
    if user is None:
        return
    if not get_user_store().can_access_resource("drama_project", project_id, user["id"]):
        raise HTTPException(status_code=403, detail="无权访问该项目")


@router.get("/api/drama/projects")
def list_drama_projects(request: Request) -> list[dict[str, Any]]:
    from .auth import get_current_user_optional, get_user_store

    user = get_current_user_optional(request)
    owned_ids: set[str] | None = (
        get_user_store().list_owned_keys("drama_project", user["id"]) if user is not None else None
    )
    DRAMA_PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    for pdir in DRAMA_PROJECTS_DIR.iterdir():
        pfile = pdir / "project.json"
        if not pdir.is_dir() or not pfile.is_file():
            continue
        if owned_ids is not None and pdir.name not in owned_ids:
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
def upsert_drama_project(req: DramaProjectUpsertRequest, request: Request) -> dict[str, Any]:
    from .auth import get_current_user_optional, get_user_store

    user = get_current_user_optional(request)
    DRAMA_PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    now = _now_str()
    if req.project_id.strip():
        pid = sanitize_filename(req.project_id.strip())
    else:
        import secrets as _secrets

        slug = sanitize_filename(req.name.strip())[:24]
        pid = f"{slug}_{datetime.now().strftime('%m%d%H%M%S')}_{_secrets.token_hex(4)}"
        while (_project_dir(pid) / "project.json").is_file():
            pid = f"{slug}_{datetime.now().strftime('%m%d%H%M%S')}_{_secrets.token_hex(4)}"

    pdir = _project_dir(pid)
    pfile = pdir / "project.json"
    if user is not None:
        store = get_user_store()
        if pfile.is_file():
            if not store.can_access_resource("drama_project", pid, user["id"]):
                raise HTTPException(status_code=403, detail="无权修改该项目")
        else:
            store.claim_resource("drama_project", pid, user["id"])
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "episodes").mkdir(parents=True, exist_ok=True)

    created_at = now
    old_data: dict[str, Any] = {}
    if pfile.is_file():
        try:
            old_data = json.loads(pfile.read_text(encoding="utf-8"))
            created_at = old_data.get("created_at") or now
        except Exception:
            pass

    # 若未显式传入扩展圣经字段，保留已有数据防止误覆盖
    genre_and_tone = (
        req.genre_and_tone.strip()
        if req.genre_and_tone is not None
        else str(old_data.get("genre_and_tone") or "")
    )
    world_and_environment = (
        req.world_and_environment.strip()
        if req.world_and_environment is not None
        else str(old_data.get("world_and_environment") or "")
    )
    core_conflict_and_rules = (
        req.core_conflict_and_rules.strip()
        if req.core_conflict_and_rules is not None
        else str(old_data.get("core_conflict_and_rules") or "")
    )
    characters = (
        req.characters
        if req.characters is not None
        else [DramaCharacterProfile.model_validate(c) for c in (old_data.get("characters") or [])]
    )
    episode_outlines = (
        req.episode_outlines
        if req.episode_outlines is not None
        else [DramaEpisodeOutline.model_validate(o) for o in (old_data.get("episode_outlines") or [])]
    )

    proj = DramaProject(
        project_id=pid,
        name=req.name.strip(),
        logline=req.logline.strip(),
        genre_and_tone=genre_and_tone,
        world_and_environment=world_and_environment,
        core_conflict_and_rules=core_conflict_and_rules,
        recurring_locations=req.recurring_locations.strip(),
        recurring_characters=req.recurring_characters.strip(),
        characters=characters,
        episode_outlines=episode_outlines,
        default_camera_setup=req.default_camera_setup.strip() or "单机位多角度补拍",
        default_gear=req.default_gear.strip() or "手机/微单 + 三脚架 + 领夹麦",
        style_reference=req.style_reference.strip(),
        created_at=created_at,
        updated_at=now,
    )
    pfile.write_text(proj.model_dump_json(indent=2), encoding="utf-8")
    return proj.model_dump(mode="json")


@router.patch("/api/drama/projects/{project_id}/bible")
def patch_drama_project_bible(
    project_id: str, req: DramaProjectBiblePatchRequest
) -> dict[str, Any]:
    """更新剧情项目的剧集圣经、出镜人物表与分集大纲（支持覆盖与增量追加）。"""
    proj = _load_project(project_id)
    is_append = req.merge_mode == "append"

    if req.logline is not None and req.logline.strip():
        proj.logline = req.logline.strip()
    if req.genre_and_tone is not None:
        proj.genre_and_tone = req.genre_and_tone.strip()
    if req.world_and_environment is not None:
        proj.world_and_environment = req.world_and_environment.strip()
    if req.core_conflict_and_rules is not None:
        proj.core_conflict_and_rules = req.core_conflict_and_rules.strip()
    if req.recurring_locations is not None and req.recurring_locations.strip():
        proj.recurring_locations = req.recurring_locations.strip()
    if req.recurring_characters is not None and req.recurring_characters.strip():
        proj.recurring_characters = req.recurring_characters.strip()

    if req.characters is not None:
        if is_append:
            existing_by_name = {c.name.strip(): idx for idx, c in enumerate(proj.characters)}
            for c in req.characters:
                key = c.name.strip()
                if key in existing_by_name:
                    proj.characters[existing_by_name[key]] = c
                else:
                    proj.characters.append(c)
        else:
            proj.characters = req.characters
        # 同步维护常驻人物简述，方便列表页展示
        if proj.characters:
            proj.recurring_characters = "、".join(c.name.strip() for c in proj.characters if c.name.strip())

    if req.episode_outlines is not None:
        if is_append:
            existing_by_ep = {o.episode_number: idx for idx, o in enumerate(proj.episode_outlines)}
            for o in req.episode_outlines:
                if o.episode_number in existing_by_ep:
                    proj.episode_outlines[existing_by_ep[o.episode_number]] = o
                else:
                    proj.episode_outlines.append(o)
            proj.episode_outlines.sort(key=lambda x: x.episode_number)
        else:
            proj.episode_outlines = sorted(req.episode_outlines, key=lambda x: x.episode_number)

    proj.updated_at = _now_str()
    pfile = _project_dir(project_id) / "project.json"
    pfile.write_text(proj.model_dump_json(indent=2), encoding="utf-8")
    return proj.model_dump(mode="json")


@router.delete("/api/drama/projects/{project_id}")
def delete_drama_project(project_id: str, request: Request) -> dict[str, Any]:
    _enforce_project_access(request, project_id)
    pdir = _project_dir(project_id)
    if not pdir.exists():
        raise HTTPException(status_code=404, detail="项目不存在")
    shutil.rmtree(pdir)
    return {"ok": True, "project_id": project_id}


@router.get("/api/drama/projects/{project_id}/episodes")
def list_drama_episodes(
    project_id: str,
    request: Request,
    q: str = "",
    starred_only: bool = False,
) -> list[dict[str, Any]]:
    _enforce_project_access(request, project_id)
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
                    "version_tag": data.get("version_tag") or "",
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


@router.get("/api/drama/projects/{project_id}/storyline")
def get_drama_project_storyline(project_id: str) -> dict[str, Any]:
    """提取当前项目所有 ★ 定稿版本，按集数从小到大串联成全剧剧情总览。"""
    project = _load_project(project_id)
    ep_dir = _project_dir(project_id) / "episodes"
    starred_eps: list[dict[str, Any]] = []
    if ep_dir.exists():
        for ef in ep_dir.glob("*.json"):
            try:
                data = json.loads(ef.read_text(encoding="utf-8"))
                if not data.get("starred"):
                    continue
                plan = data.get("plan") or {}
                cont = plan.get("continuity") or {}
                ep_num = int(data.get("episode_number") or 1)

                # 提取精简纯对话列表（去掉无台词、括号小字、字幕提示，只留“角色：台词”）
                simple_dialogues: list[dict[str, str]] = []
                for shot in plan.get("shots") or []:
                    raw_dlg = str(shot.get("dialogue") or "").strip()
                    if not raw_dlg or raw_dlg in {
                        "（无台词/静默）", "(无台词/静默)", "（无台词）", "(无台词)", "无台词", "静默", "—", "-"
                    }:
                        continue
                    sp = str(shot.get("speaker") or "").strip()
                    text = raw_dlg
                    # 如果台词本身带了“角色名（状态）：内容”，剥离前缀并补全说话人
                    m = re.match(r"^([^：:\n]{1,16})[：:]\s*(.+)$", text, flags=re.S)
                    if m:
                        prefix_name = re.sub(r"[（(][^）)]*[）)]", "", m.group(1)).strip()
                        if not sp and prefix_name:
                            sp = prefix_name
                        text = m.group(2).strip()
                    # 去掉台词中的括号情绪/停顿提示小字，避免误导演员
                    text = re.sub(r"[（(][^）)]*[）)]", "", text).strip()
                    text = re.sub(r"【[^】]*】", "", text).strip()
                    if not text:
                        continue
                    sp = re.sub(r"[（(][^）)]*[）)]", "", sp).strip() or "旁白"
                    # 合并同一角色连续两镜的同一段话，减少割裂
                    if simple_dialogues and simple_dialogues[-1]["speaker"] == sp:
                        simple_dialogues[-1]["text"] += " " + text
                    else:
                        simple_dialogues.append({"speaker": sp, "text": text})

                starred_eps.append(
                    {
                        "filename": ef.name,
                        "episode_number": ep_num,
                        "episode_label": data.get("episode_label") or _episode_label(ep_num),
                        "episode_title": data.get("episode_title") or ef.stem,
                        "version": int(data.get("version") or 1),
                        "version_tag": data.get("version_tag") or "",
                        "shot_count": int(data.get("shot_count") or len(plan.get("shots") or [])),
                        "total_estimated_sec": float(data.get("total_estimated_sec") or 0),
                        "episode_summary": cont.get("episode_summary") or "",
                        "ending_hook": cont.get("ending_hook") or "",
                        "character_states": cont.get("character_states") or [],
                        "key_props_state": cont.get("key_props_state") or [],
                        "raw_script": data.get("raw_script") or "",
                        "simple_dialogues": simple_dialogues,
                    }
                )
            except Exception:
                continue

    # 按集数正序排列（若历史遗留同集多定稿，保留版本号更高的）
    starred_eps.sort(key=lambda x: (x["episode_number"], -x["version"]))
    deduped: list[dict[str, Any]] = []
    seen_ep_nums: set[int] = set()
    for ep in starred_eps:
        if ep["episode_number"] not in seen_ep_nums:
            seen_ep_nums.add(ep["episode_number"])
            deduped.append(ep)

    total_sec = round(sum(e["total_estimated_sec"] for e in deduped), 1)
    md_lines = [
        f"# 📚 {project.name} · 全剧定稿剧情串联",
        "",
        f"> 已定稿 **{len(deduped)}** 集 ｜ 累计约 **{total_sec:.0f}** 秒",
        "",
    ]
    for e in deduped:
        md_lines.append(f"## {e['episode_label']}《{e['episode_title']}》（v{e['version']} · 约 {e['total_estimated_sec']:.0f}s）")
        md_lines.append("")
        if e["episode_summary"]:
            md_lines.append(f"- **剧情摘要**：{e['episode_summary']}")
        if e["ending_hook"]:
            md_lines.append(f"- **结尾钩子**：{e['ending_hook']}")
        if e["character_states"]:
            md_lines.append(f"- **人物状态**：{'；'.join(e['character_states'])}")
        if e["key_props_state"]:
            md_lines.append(f"- **道具去向**：{'；'.join(e['key_props_state'])}")
        md_lines.append("")

    simple_lines = [f"{project.name}（精简对话版）", ""]
    for e in deduped:
        simple_lines.append(f"【第 {e['episode_number']} 集 · {e['episode_title']}】")
        if e["simple_dialogues"]:
            for d in e["simple_dialogues"]:
                simple_lines.append(f"{d['speaker']}：{d['text']}")
        else:
            simple_lines.append("（本集暂无对白）")
        simple_lines.append("")

    return {
        "project_id": project.project_id,
        "project_name": project.name,
        "episode_count": len(deduped),
        "total_estimated_sec": total_sec,
        "episodes": deduped,
        "combined_markdown": "\n".join(md_lines),
        "simple_markdown": "\n".join(simple_lines),
    }


@router.get("/api/drama/projects/{project_id}/episodes/{episode_file}")
def get_drama_episode_detail(project_id: str, episode_file: str) -> dict[str, Any]:
    project = _load_project(project_id)
    target = _project_dir(project_id) / "episodes" / Path(episode_file).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="未找到该分集版本")
    data = json.loads(target.read_text(encoding="utf-8"))
    # 兼容历史旧版本剧集：若未保存 actor_markdown，则实时基于 plan 派生
    if not data.get("actor_markdown") and data.get("plan"):
        try:
            plan = DramaStoryboardPlan.model_validate(data["plan"])
            ep_lbl = data.get("episode_label") or _episode_label(int(data.get("episode_number") or 1))
            data["actor_markdown"] = render_actor_script_markdown(plan, project.name, ep_lbl)
        except Exception:
            data["actor_markdown"] = ""
    return data


class DramaBatchDeleteEpisodesRequest(BaseModel):
    filenames: list[str] = Field(min_length=1)


@router.post("/api/drama/projects/{project_id}/episodes/batch-delete")
def batch_delete_drama_episodes(
    project_id: str,
    req: DramaBatchDeleteEpisodesRequest,
) -> dict[str, Any]:
    """批量删除指定的分集版本脚本文件，并同步清理拍摄进度与重建全剧记忆归档。"""
    from .auth import get_user_store

    _load_project(project_id)
    ep_dir = _project_dir(project_id) / "episodes"
    deleted: list[str] = []
    store = get_user_store()
    for fname in req.filenames:
        target = ep_dir / Path(fname).name
        if target.is_file():
            target.unlink()
            deleted.append(target.name)
        try:
            store.delete_shooting_progress(project_id, Path(fname).name)
        except Exception:
            pass
    _rebuild_project_memory_archive(project_id)
    return {"ok": True, "deleted": deleted, "count": len(deleted)}


@router.delete("/api/drama/projects/{project_id}/episodes/{episode_file}")
def delete_drama_episode(project_id: str, episode_file: str) -> dict[str, Any]:
    """删除指定的分集版本脚本文件，并同步清理拍摄进度与重建全剧记忆归档。"""
    from .auth import get_user_store

    _load_project(project_id)
    ep_dir = _project_dir(project_id) / "episodes"
    target = ep_dir / Path(episode_file).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="未找到该分集版本")
    target.unlink()
    try:
        get_user_store().delete_shooting_progress(project_id, target.name)
    except Exception:
        pass
    _rebuild_project_memory_archive(project_id)
    return {"ok": True, "filename": target.name}


@router.post("/api/drama/projects/{project_id}/episodes/{episode_file}/star")
def toggle_drama_episode_star(project_id: str, episode_file: str) -> dict[str, Any]:
    _load_project(project_id)
    ep_dir = _project_dir(project_id) / "episodes"
    target = ep_dir / Path(episode_file).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="未找到该分集版本")
    data = json.loads(target.read_text(encoding="utf-8"))
    new_starred = not bool(data.get("starred"))
    ep_num = int(data.get("episode_number") or 1)
    cleared_files: list[str] = []

    # 同一集只能有一个定稿：若当前版本设为定稿，自动取消同集其他版本的定稿标记
    if new_starred:
        for other in ep_dir.glob("*.json"):
            if other.name == target.name:
                continue
            try:
                other_data = json.loads(other.read_text(encoding="utf-8"))
                if int(other_data.get("episode_number") or 1) == ep_num and other_data.get("starred"):
                    other_data["starred"] = False
                    other.write_text(json.dumps(other_data, ensure_ascii=False, indent=2), encoding="utf-8")
                    cleared_files.append(other.name)
            except Exception:
                continue

    data["starred"] = new_starred
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    # 每次定稿变更时，自动重建该项目的全剧记忆归档（memory_archive.json）
    _rebuild_project_memory_archive(project_id)
    return {
        "filename": target.name,
        "starred": new_starred,
        "episode_number": ep_num,
        "cleared_files": cleared_files,
    }


def _rebuild_project_memory_archive(project_id: str) -> list[dict[str, Any]]:
    """提取该项目所有 ★ 定稿分集的精简关键点、人物状态与道具归属，持久化到 memory_archive.json。"""
    pdir = _project_dir(project_id)
    ep_dir = pdir / "episodes"
    raw_items: list[dict[str, Any]] = []
    if ep_dir.exists():
        for ef in ep_dir.glob("*.json"):
            try:
                data = json.loads(ef.read_text(encoding="utf-8"))
                if not data.get("starred"):
                    continue
                plan = data.get("plan") or {}
                cont = plan.get("continuity") or {}
                ep_num = int(data.get("episode_number") or 1)
                raw_items.append(
                    {
                        "filename": ef.name,
                        "episode_number": ep_num,
                        "episode_label": data.get("episode_label") or _episode_label(ep_num),
                        "episode_title": data.get("episode_title") or ef.stem,
                        "version": int(data.get("version") or 1),
                        "episode_summary": cont.get("episode_summary") or "",
                        "ending_hook": cont.get("ending_hook") or "",
                        "character_states": cont.get("character_states") or [],
                        "key_props_state": cont.get("key_props_state") or [],
                    }
                )
            except Exception:
                continue

    raw_items.sort(key=lambda x: (x["episode_number"], -x["version"]))
    deduped: list[dict[str, Any]] = []
    seen_nums: set[int] = set()
    for item in raw_items:
        if item["episode_number"] not in seen_nums:
            seen_nums.add(item["episode_number"])
            deduped.append(item)

    archive_payload = {
        "project_id": project_id,
        "updated_at": _now_str(),
        "episode_count": len(deduped),
        "episodes": deduped,
    }
    (pdir / "memory_archive.json").write_text(
        json.dumps(archive_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return deduped


def _load_project_memory_archive(project_id: str, before_episode_number: int | None = None) -> list[dict[str, Any]]:
    """读取项目全剧记忆归档（若尚未生成则实时重建），可按集数上限过滤。"""
    pdir = _project_dir(project_id)
    archive_file = pdir / "memory_archive.json"
    if archive_file.is_file():
        try:
            entries = json.loads(archive_file.read_text(encoding="utf-8")).get("episodes") or []
        except Exception:
            entries = _rebuild_project_memory_archive(project_id)
    else:
        entries = _rebuild_project_memory_archive(project_id)

    if before_episode_number is not None:
        entries = [e for e in entries if int(e.get("episode_number") or 0) < before_episode_number]
    return entries


class DramaEpisodeRepairRequest(BaseModel):
    audit_report: str = ""
    user_instruction: str = ""


@router.post("/api/drama/projects/{project_id}/episodes/{episode_file}/repair/stream")
def stream_drama_episode_repair(
    project_id: str,
    episode_file: str,
    req: DramaEpisodeRepairRequest,
    request: Request,
) -> StreamingResponse:
    """结合全剧记忆归档与串联体检报告，对指定定稿分集进行流式定向修复。"""
    invite_code = _check_invite_quota(request)
    project = _load_project(project_id)
    target_path = _project_dir(project_id) / "episodes" / Path(episode_file).name
    if not target_path.is_file():
        raise HTTPException(status_code=404, detail="未找到该分集文件")

    target_ep = json.loads(target_path.read_text(encoding="utf-8"))
    if not (target_ep.get("raw_script") or "").strip():
        raise HTTPException(status_code=400, detail="该分集未保存原剧本内容，无法自动修复")

    memory_entries = _rebuild_project_memory_archive(project_id)

    settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(settings)
    base_url = (settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = settings.get("llm_model") or "deepseek-chat"
    if not api_key:
        raise HTTPException(status_code=400, detail="未配置大模型 API Key，请先点击右上角「模型设置」填写。")

    sys_p, user_p = build_episode_repair_prompt(
        project=project,
        target_episode=target_ep,
        series_memory=memory_entries,
        audit_report=req.audit_report,
        user_instruction=req.user_instruction,
    )

    def _stream():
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
            "temperature": 0.45,
        }
        http_req = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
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
            yield _sse_event("error", {"detail": f"修复流式输出中断: {exc}"})
            return

        repaired_script = "".join(full_chunks)
        _record_invite_usage(invite_code, "drama_episode_repair", model, usage_info, sys_p + user_p, repaired_script)
        yield _sse_event(
            "done",
            {
                "script": repaired_script,
                "episode_number": target_ep.get("episode_number") or 1,
                "episode_label": target_ep.get("episode_label") or "",
                "episode_title": target_ep.get("episode_title") or "",
                "target_duration_sec": target_ep.get("target_duration_sec") or 160,
                "filename": target_path.name,
            },
        )

    return StreamingResponse(_stream(), media_type="text/event-stream")


class DramaStorylineAuditRequest(BaseModel):
    external_feedback: str = ""


@router.post("/api/drama/projects/{project_id}/storyline/audit/stream")
def stream_drama_storyline_audit(
    project_id: str,
    request: Request,
    req: DramaStorylineAuditRequest | None = None,
) -> StreamingResponse:
    """流式运行「AI 全剧串联体检官」，检查所有 ★ 定稿分集的连贯性、人设与道具归属。"""
    invite_code = _check_invite_quota(request)
    project = _load_project(project_id)
    memory_entries = _rebuild_project_memory_archive(project_id)
    if len(memory_entries) < 2:
        raise HTTPException(
            status_code=400,
            detail="至少需要 2 集 ★ 定稿才能进行全剧串联体检，请先标定多集定稿。",
        )

    settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(settings)
    base_url = (settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = settings.get("llm_model") or "deepseek-chat"
    if not api_key:
        raise HTTPException(status_code=400, detail="未配置大模型 API Key，请先点击右上角「模型设置」填写。")

    external_feedback = (req.external_feedback if req else "").strip()
    sys_p, user_p = build_storyline_audit_prompt(project, memory_entries, external_feedback=external_feedback)

    def _stream():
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
            "temperature": 0.65 if (req.task_mode or "").strip().lower() == "simple_shoot" else 0.4,
            "max_tokens": 8192,
        }
        http_req = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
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
            yield _sse_event("error", {"detail": f"体检流式输出中断: {exc}"})
            return

        full_report = "".join(full_chunks)
        _record_invite_usage(invite_code, "drama_storyline_audit", model, usage_info, sys_p + user_p, full_report)
        clean_report, raw_items = extract_audit_repair_plan(full_report)
        ep_map = {int(e["episode_number"]): e for e in memory_entries}
        repair_items: list[dict[str, Any]] = []
        for it in raw_items:
            ep_info = ep_map.get(int(it["episode_number"]))
            if not ep_info:
                continue
            repair_items.append(
                {
                    "episode_number": ep_info["episode_number"],
                    "episode_label": ep_info["episode_label"],
                    "episode_title": ep_info["episode_title"],
                    "filename": ep_info["filename"],
                    "issue": it["issue"],
                    "fix_suggestion": it["fix_suggestion"],
                }
            )
        yield _sse_event(
            "done",
            {
                "report": clean_report,
                "episode_count": len(memory_entries),
                "repair_items": repair_items,
            },
        )

    return StreamingResponse(_stream(), media_type="text/event-stream")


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
    import secrets
    from .auth import release_for_ai_task, reserve_for_ai_task, settle_for_ai_task

    _enforce_project_access(request, req.project_id)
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

    # 先完成所有本地参数校验与 Prompt 构建，再预留额度，避免构建异常留下悬空预留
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
        task_mode=req.task_mode,
        task_meta=req.task_meta,
    )

    import hashlib
    from .auth import get_current_user_optional, get_user_store

    raw_tid = (req.client_task_id or "").strip()
    if raw_tid:
        if len(raw_tid) > 64:
            raise HTTPException(status_code=400, detail="client_task_id 长度不能超过 64")
        effective_tid = raw_tid
    else:
        effective_tid = f"auto_{secrets.token_hex(12)}"

    input_fingerprint = hashlib.sha256(
        json.dumps(
            {
                "episode_number": req.episode_number,
                "episode_title": req.episode_title.strip(),
                "target_duration_sec": req.target_duration_sec,
                "raw_script": req.raw_script.strip(),
                "camera_setup": req.camera_setup.strip(),
                "gear": req.gear.strip(),
                "extra_notes": req.extra_notes.strip(),
                "previous_episode_files": req.previous_episode_files,
                "task_mode": req.task_mode,
                "task_meta": req.task_meta,
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    current_user = get_current_user_optional(request)
    task_uid = int(current_user["id"]) if current_user else 0
    store = get_user_store()
    claim = store.claim_ai_task(
        user_id=task_uid,
        action="drama_gen",
        project_id=req.project_id,
        client_task_id=effective_tid,
        input_hash=input_fingerprint,
    )
    if claim["state"] == "conflict":
        raise HTTPException(status_code=409, detail=claim.get("detail") or "相同任务标识的输入参数冲突")
    if claim["state"] == "running":
        raise HTTPException(status_code=409, detail="该生成任务正在进行中，请稍候或刷新查看结果")
    if claim["state"] == "succeeded":
        saved_ref = claim.get("result") or {}
        saved_fname = str(saved_ref.get("filename") or saved_ref.get("episode_file") or "")
        target_path = _project_dir(req.project_id) / "episodes" / Path(saved_fname).name if saved_fname else None
        if not target_path or not target_path.is_file():
            raise HTTPException(status_code=410, detail="原生成结果已被删除，请使用新任务重新生成")
        replay_data = json.loads(target_path.read_text(encoding="utf-8"))
        replay_data["filename"] = target_path.name
        replay_data["episode_file"] = target_path.name

        def _replay_stream():
            yield _sse_event("meta", {"project_name": project.name, "episode_label": ep_lbl, "replayed": True})
            yield _sse_event("done", replay_data)

        return StreamingResponse(_replay_stream(), media_type="text/event-stream")

    attempt_seq = int(claim.get("attempt_seq") or 1)
    task_key = f"drama_gen:{req.project_id}:{effective_tid}:try{attempt_seq}"
    try:
        credit_uid = reserve_for_ai_task(request, task_key, f"剧情分镜生成:{project.name}")
    except Exception:
        store.complete_ai_task(task_uid, "drama_gen", req.project_id, effective_tid, attempt_seq, "failed")
        raise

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
            "temperature": 0.65 if (req.task_mode or "").strip().lower() == "simple_shoot" else 0.4,
            "max_tokens": 8192,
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
        saw_done_marker = False
        finish_reason: str | None = None
        settled = False
        try:
            try:
                with urllib.request.urlopen(http_req, timeout=240) as resp:
                    for raw_line in resp:
                        line = raw_line.decode("utf-8", errors="ignore").strip()
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            saw_done_marker = True
                            break
                        try:
                            chunk = json.loads(data_str)
                            if chunk.get("usage"):
                                usage_info = chunk["usage"]
                            choices = chunk.get("choices") or [{}]
                            fr = choices[0].get("finish_reason")
                            if fr:
                                finish_reason = str(fr).strip().lower()
                            delta = choices[0].get("delta") or {}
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
            # P0-1: 若因 length/max_tokens 截断但已输出大量有效镜头，先尝试自动抢救合法 JSON；抢救失败绝不落盘、绝不扣次
            truncated_by_length = finish_reason in ("length", "max_tokens")
            if finish_reason in ("content_filter", "error"):
                yield _sse_event(
                    "incomplete",
                    {"detail": f"模型输出异常中断（{finish_reason}），未生成正式版本，本次未扣次。", "partial_text": raw_out[:2000]},
                )
                return
            if not truncated_by_length and not saw_done_marker and finish_reason not in ("stop", "end_turn", "eos"):
                yield _sse_event(
                    "incomplete",
                    {"detail": "模型连接提前中断，未收到完成信号，本次未扣次。", "partial_text": raw_out[:2000]},
                )
                return

            _record_invite_usage(invite_code, "drama_storyboard", model, usage_info, sys_p + user_p, raw_out)
            try:
                plan, warnings = parse_and_validate_drama_plan(raw_out)
                if truncated_by_length:
                    if not plan.shots:
                        raise ValueError("模型输出被截断且未能抢救出有效镜头")
                    warnings.append(f"模型输出达到单次长度上限（{finish_reason}），已自动抢救保留 {len(plan.shots)} 个完整镜头。")
                md = render_drama_plan_markdown(plan, project.name, ep_lbl, warnings)
                saved = _save_episode_version(project, req, plan, md)
                saved["episode_file"] = saved.get("filename", "")
                saved["task_mode"] = req.task_mode
                saved["task_meta"] = req.task_meta
                saved["warnings"] = warnings
                # P0-3: 在同一 SQLite 事务内原子完成额度结算与任务状态置为 succeeded
                store.settle_and_complete_ai_task(
                    user_id=task_uid,
                    action="drama_gen",
                    project_id=req.project_id,
                    client_task_id=effective_tid,
                    attempt_seq=attempt_seq,
                    result={"filename": saved["filename"], "episode_file": saved["episode_file"]},
                    credit_user_id=credit_uid,
                    credit_task_key=task_key,
                    reason=f"剧情分镜生成完成:{project.name}",
                )
                settled = True
                yield _sse_event("done", saved)
            except Exception as exc:
                yield _sse_event(
                    "error",
                    {"detail": f"生成完成但校验或保存失败: {exc}。本次未扣次，可稍后重试。"},
                )
        finally:
            if not settled:
                store.complete_ai_task(task_uid, "drama_gen", req.project_id, effective_tid, attempt_seq, "failed")
                release_for_ai_task(credit_uid, task_key, f"剧情分镜生成未完成退回:{project.name}")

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


@router.post("/api/drama/export-actor-xlsx")
def export_drama_actor_xlsx_endpoint(req: DramaExportXlsxRequest) -> Response:
    """导出演员专属走戏本 Excel（不含摄影技术参数）。"""
    try:
        plan = DramaStoryboardPlan.model_validate(req.plan)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"分镜数据格式有误: {exc}") from exc

    xlsx_bytes = render_actor_script_xlsx(plan, req.project_name, req.episode_label)
    safe_name = sanitize_filename(f"{req.project_name}_{req.episode_label}_{plan.episode_title}_演员走戏本")
    encoded = urllib.parse.quote(f"{safe_name}.xlsx")
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.post("/api/drama/export-actor-pdf")
def export_drama_actor_pdf_endpoint(req: DramaExportXlsxRequest) -> Response:
    """直接导出演员走戏本 PDF 文件（.pdf），支持按单角色过滤，方便片场手机直读或打印。"""
    try:
        plan = DramaStoryboardPlan.model_validate(req.plan)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"分镜数据格式有误: {exc}") from exc

    pdf_bytes = render_actor_script_pdf(
        plan,
        req.project_name,
        req.episode_label,
        actor_name=req.actor_name,
        version_label=req.version_label,
    )
    role_part = f"_{req.actor_name.strip()}" if (req.actor_name or "").strip() else ""
    safe_name = sanitize_filename(
        f"{req.project_name}_{req.episode_label}_{plan.episode_title}{role_part}_演员走戏本"
    )
    encoded = urllib.parse.quote(f"{safe_name}.pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.get("/api/drama/progress/latest")
def get_latest_shooting_progress_endpoint(request: Request) -> dict[str, Any]:
    """获取当前登录用户最近一次拍摄的作品与分集进度（自动跳过已删除的分集）。"""
    from .auth import get_current_user_optional, get_user_store

    user = get_current_user_optional(request)
    if not user:
        return {"progress": None}
    store = get_user_store()
    uid = int(user["id"])
    prog = store.get_latest_shooting_progress(uid)
    while prog is not None:
        ep_path = _project_dir(prog["project_id"]) / "episodes" / Path(prog["episode_file"]).name
        if ep_path.is_file():
            return {"progress": prog}
        store.delete_shooting_progress(prog["project_id"], prog["episode_file"], user_id=uid)
        prog = store.get_latest_shooting_progress(uid)
    return {"progress": None}


@router.get("/api/drama/projects/{project_id}/progress")
def get_project_shooting_progress_endpoint(
    project_id: str,
    request: Request,
    episode_file: str = "",
) -> dict[str, Any]:
    """获取指定项目（或指定分集）的拍摄进度（过滤已删除分集）。"""
    from .auth import get_current_user_optional, get_user_store

    _enforce_project_access(request, project_id)
    user = get_current_user_optional(request)
    if not user:
        return {"progress": None, "items": []}
    store = get_user_store()
    uid = int(user["id"])
    ep_dir = _project_dir(project_id) / "episodes"
    if episode_file.strip():
        fname = Path(episode_file).name
        if not (ep_dir / fname).is_file():
            return {"progress": None, "items": []}
        prog = store.get_shooting_progress(uid, project_id, fname)
        return {"progress": prog, "items": [prog] if prog else []}
    items = [p for p in store.list_project_shooting_progress(uid, project_id) if (ep_dir / Path(p["episode_file"]).name).is_file()]
    return {"progress": items[0] if items else None, "items": items}


@router.put("/api/drama/projects/{project_id}/episodes/{episode_file}/progress")
def save_shooting_progress_endpoint(
    project_id: str,
    episode_file: str,
    req: ShootingProgressSaveRequest,
    request: Request,
) -> dict[str, Any]:
    """保存逐镜拍摄进度到服务端，按用户与项目分集版本隔离。"""
    from .auth import get_current_user_optional, get_user_store

    _enforce_project_access(request, project_id)
    safe_ep = Path(episode_file).name
    if not safe_ep or safe_ep == "demo":
        raise HTTPException(status_code=400, detail="无效的分集版本标识")
    ep_path = _project_dir(project_id) / "episodes" / safe_ep
    if not ep_path.is_file():
        raise HTTPException(status_code=404, detail="目标分集已被删除，无法保存拍摄进度")
    user = get_current_user_optional(request)
    if not user:
        return {
            "ok": True,
            "persisted": False,
            "progress": {
                "project_id": project_id,
                "episode_file": safe_ep,
                "done_shots": req.done_shots,
                "retake_shots": req.retake_shots,
                "current_shot_idx": req.current_shot_idx,
                "view_mode": req.view_mode,
            },
        }
    prog = get_user_store().save_shooting_progress(
        user_id=int(user["id"]),
        project_id=project_id,
        episode_file=safe_ep,
        done_shots=req.done_shots,
        retake_shots=req.retake_shots,
        current_shot_idx=req.current_shot_idx,
        view_mode=req.view_mode,
    )
    return {"ok": True, "persisted": True, "progress": prog}


@router.put("/api/drama/projects/{project_id}/episodes/{episode_file}/shots/{shot_id}")
def update_single_shot_endpoint(
    project_id: str,
    episode_file: str,
    shot_id: int,
    req: SingleShotUpdateRequest,
    request: Request,
) -> dict[str, Any]:
    """手动修改单个镜头参数（不调用 AI、不扣额度），保护定稿并同步更新所有派生字段与原子写盘。"""
    from ...drama_studio import render_actor_script_markdown

    _enforce_project_access(request, project_id)
    ep_dir = _project_dir(project_id) / "episodes"
    target = ep_dir / Path(episode_file).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="未找到对应分集版本")

    data = json.loads(target.read_text(encoding="utf-8"))
    is_starred = bool(data.get("starred"))
    if is_starred and not req.save_as_new:
        raise HTTPException(
            status_code=409,
            detail="当前版本已定稿，不可直接覆盖。请确认另存为新的未定稿版本，原定稿将完整保留。",
        )

    plan_dict = json.loads(json.dumps(data.get("plan") or {}))
    shots = plan_dict.get("shots") or []
    found = None
    for s in shots:
        if int(s.get("shot_id", -1)) == int(shot_id):
            found = s
            break
    if found is None:
        raise HTTPException(status_code=404, detail=f"未找到第 {shot_id} 镜")

    updates = req.model_dump(exclude_none=True, exclude={"save_as_new"})
    for k, v in updates.items():
        found[k] = v

    # 重算每镜连续 time_range（0.1 秒精度）与总时长
    from ...drama_studio import _fmt_precise_tc

    cursor = 0.0
    for s in shots:
        dur = round(float(s.get("estimated_duration_sec") or 0), 1)
        s["estimated_duration_sec"] = dur
        s["time_range"] = f"{_fmt_precise_tc(cursor)}-{_fmt_precise_tc(cursor + dur)}"
        cursor = round(cursor + dur, 1)
    total_sec = round(cursor, 1)
    plan_dict["total_estimated_sec"] = total_sec

    # 严格校验分镜契约并同步派生导演本与演员本（绝不吞异常）
    try:
        validated_plan = DramaStoryboardPlan.model_validate(plan_dict)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"镜头参数校验失败: {exc}") from exc

    project = _load_project(project_id)
    ep_num = int(data.get("episode_number") or 1)
    ep_lbl = data.get("episode_label") or _episode_label(ep_num)
    director_md = render_drama_plan_markdown(validated_plan, project.name, ep_lbl, [])
    actor_md = render_actor_script_markdown(validated_plan, project.name, ep_lbl)

    new_data = dict(data)
    new_data["plan"] = plan_dict
    new_data["total_estimated_sec"] = total_sec
    new_data["shot_count"] = len(shots)
    new_data["markdown"] = director_md
    new_data["actor_markdown"] = actor_md
    new_data["updated_at"] = _now_str()

    write_target = target
    if is_starred and req.save_as_new:
        # 另存为新的未定稿版本，与普通生成共用大小写不敏感的版本号递增逻辑，统一小写前缀
        ep_prefix_lower = ep_lbl.lower()
        existing_vers = []
        for f in ep_dir.glob("*.json"):
            if f.name.lower().startswith(f"{ep_prefix_lower}_"):
                try:
                    existing_vers.append(int(json.loads(f.read_text(encoding="utf-8")).get("version") or 1))
                except Exception:
                    pass
        next_ver = (max(existing_vers) if existing_vers else int(data.get("version") or 1)) + 1
        ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S")
        new_fname = f"{ep_prefix_lower}_v{next_ver}_{ts_slug}.json"
        write_target = ep_dir / new_fname
        new_data["filename"] = new_fname
        new_data["version"] = next_ver
        new_data["version_tag"] = "手动修改副本"
        new_data["starred"] = False
        new_data["created_at"] = _now_str()

    # 原子替换写盘，避免写入中断损坏原文件
    tmp_path = write_target.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(new_data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(write_target)

    return {
        "ok": True,
        "shot": found,
        "plan": plan_dict,
        "filename": write_target.name,
        "episode_file": write_target.name,
        "saved_as_new": bool(is_starred and req.save_as_new),
        "starred": bool(new_data.get("starred")),
        "total_estimated_sec": total_sec,
    }


@router.post("/api/drama/export-actor-html")
def export_drama_actor_html_endpoint(req: DramaExportXlsxRequest) -> Response:
    """生成适合片场手机阅读或 A4 打印的演员走戏本独立 HTML。"""
    try:
        plan = DramaStoryboardPlan.model_validate(req.plan)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"分镜数据格式有误: {exc}") from exc

    html_text = render_actor_script_html(plan, req.project_name, req.episode_label)
    return Response(content=html_text, media_type="text/html; charset=utf-8")


@router.post("/api/drama/export-obsidian")
def export_drama_obsidian_endpoint(req: DramaExportObsidianRequest) -> dict[str, Any]:
    obs_root = _get_obsidian_root()
    if obs_root is None:
        raise HTTPException(status_code=400, detail="请先在顶部/设置中配置有效的 Obsidian 仓库目录")
    proj_dir = obs_root / sanitize_filename(req.project_name)
    proj_dir.mkdir(parents=True, exist_ok=True)
    prefix = "演员走戏本" if req.doc_type == "actor" else "剧情分镜"
    fname = sanitize_filename(f"{prefix}_{req.episode_label}_{req.episode_title}") + ".md"
    out_path = proj_dir / fname
    out_path.write_text(req.markdown, encoding="utf-8")
    return {"ok": True, "path": str(out_path)}


class DramaSequelIdeasRequest(BaseModel):
    project_id: str = Field(min_length=1)
    prev_episode_file: str = Field(min_length=1)
    next_episode_number: int = Field(ge=1, default=2)
    user_hint: str = ""
    allowed_characters: str = ""
    allowed_locations: str = ""
    strict_cast_location: bool = True


class DramaSequelWriteRequest(BaseModel):
    project_id: str = Field(min_length=1)
    prev_episode_file: str = Field(min_length=1)
    next_episode_number: int = Field(ge=1, default=2)
    target_duration_sec: int = Field(ge=30, le=1800, default=160)
    user_idea: str = ""
    allowed_characters: str = ""
    allowed_locations: str = ""
    strict_cast_location: bool = True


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
    from .auth import release_for_ai_task, reserve_for_ai_task, settle_for_ai_task

    _enforce_project_access(request, req.project_id)
    project = _load_project(req.project_id)
    prev_path = _project_dir(req.project_id) / "episodes" / Path(req.prev_episode_file).name
    if not prev_path.is_file():
        raise HTTPException(status_code=404, detail="未找到上一集档案")
    prev_ep = json.loads(prev_path.read_text(encoding="utf-8"))

    endpoint, api_key, model = _resolve_chat_endpoint()
    next_lbl = _episode_label(req.next_episode_number)
    series_memory = _load_project_memory_archive(req.project_id, before_episode_number=req.next_episode_number)
    # 先完成所有本地参数校验与 Prompt 构建，再预留额度，避免构建失败留下悬空预留
    sys_p, user_p = build_sequel_ideas_prompt(
        project,
        prev_ep,
        next_lbl,
        req.user_hint,
        allowed_characters=req.allowed_characters,
        allowed_locations=req.allowed_locations,
        strict_cast_location=req.strict_cast_location,
        series_memory=series_memory,
    )

    task_key = f"drama_sequel_ideas:{req.project_id}:ep{req.next_episode_number}:{datetime.now().strftime('%H%M%S%f')}"
    credit_uid = reserve_for_ai_task(request, task_key, f"续集创意:{project.name}")
    invite_code = "" if credit_uid else _check_invite_quota(request)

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
        cleaned = _extract_json_block(content)
        parsed = json.loads(cleaned)
        ideas = parsed.get("ideas") if isinstance(parsed, dict) else parsed
        if not isinstance(ideas, list):
            raise ValueError("模型未返回 ideas 数组")
        if credit_uid:
            settle_for_ai_task(credit_uid, task_key)
        else:
            _record_invite_usage(invite_code, "drama_sequel_ideas", model, resp_data.get("usage"), sys_p + user_p, content)
        return {"ideas": ideas[:3]}
    except urllib.error.HTTPError as exc:
        if credit_uid:
            release_for_ai_task(credit_uid, task_key, f"HTTP {exc.code}")
        err_body = exc.read().decode("utf-8", errors="ignore")[:300]
        raise HTTPException(status_code=502, detail=f"模型接口报错 ({exc.code}): {err_body}") from exc
    except Exception as exc:
        if credit_uid:
            release_for_ai_task(credit_uid, task_key, str(exc)[:120])
        raise HTTPException(status_code=500, detail=f"生成续集灵感失败: {exc}") from exc


@router.post("/api/drama/sequel/write/stream")
def stream_drama_sequel_script(req: DramaSequelWriteRequest, request: Request) -> StreamingResponse:
    from .auth import release_for_ai_task, reserve_for_ai_task, settle_for_ai_task

    _enforce_project_access(request, req.project_id)
    project = _load_project(req.project_id)
    prev_path = _project_dir(req.project_id) / "episodes" / Path(req.prev_episode_file).name
    if not prev_path.is_file():
        raise HTTPException(status_code=404, detail="未找到上一集档案")
    prev_ep = json.loads(prev_path.read_text(encoding="utf-8"))

    endpoint, api_key, model = _resolve_chat_endpoint()
    next_lbl = _episode_label(req.next_episode_number)
    series_memory = _load_project_memory_archive(req.project_id, before_episode_number=req.next_episode_number)
    # 先构建 Prompt 再预留额度
    sys_p, user_p = build_sequel_script_prompt(
        project=project,
        prev_episode=prev_ep,
        next_episode_label=next_lbl,
        target_duration_sec=req.target_duration_sec,
        user_idea=req.user_idea,
        allowed_characters=req.allowed_characters,
        allowed_locations=req.allowed_locations,
        strict_cast_location=req.strict_cast_location,
        series_memory=series_memory,
    )

    task_key = f"drama_sequel_write:{req.project_id}:ep{req.next_episode_number}:{datetime.now().strftime('%H%M%S%f')}"
    credit_uid = reserve_for_ai_task(request, task_key, f"续集写作:{project.name}")
    invite_code = "" if credit_uid else _check_invite_quota(request)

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
        settled = False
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
            if not full_script.strip():
                raise ValueError("模型未返回有效续集内容")
            if credit_uid:
                settle_for_ai_task(credit_uid, task_key)
                settled = True
            else:
                _record_invite_usage(invite_code, "drama_sequel_write", model, usage_info, sys_p + user_p, full_script)
            yield _sse_event("done", {"script": full_script})
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")[:300]
            yield _sse_event("error", {"detail": f"模型接口报错 ({exc.code}): {err_body}"})
        except Exception as exc:
            yield _sse_event("error", {"detail": f"生成续集剧本失败: {exc}"})
        finally:
            if credit_uid and not settled:
                release_for_ai_task(credit_uid, task_key, "续集写作未完成或中断")

    return StreamingResponse(_stream(), media_type="text/event-stream")


# =============================================================================
# Step 6: AI 编剧助手（Copilot）—— 双层提示词、多角色预设与流式对话接口
# =============================================================================

DRAMA_ASSISTANT_PRESETS_FILE = Path("./.framemind_drama_assistant_presets.json").resolve()

_BUILTIN_DRAMA_ASSISTANT_PRESETS: list[dict[str, Any]] = [
    {
        "id": "chief_writer",
        "name": "总编剧 · 反向深挖大纲",
        "description": "通过犀利的反向追问帮你补全人物、立场、环境与冲突，再输出可落地的剧集圣经与分集大纲",
        "is_builtin": True,
        "system_prompt": (
            "你是一位拥有十年热播短剧与精品剧集经验的【总编剧】。\n"
            "你的核心工作方式是「先深度反向追问，再结构化沉淀大纲」：\n"
            "1. 当用户只抛出模糊点子、缺少关键戏剧要素时，不要急着敷衍出大纲，必须主动提出 3~5 个直击要害的细节追问，重点挖掘：\n"
            "   - 主角与对手的核心欲望、深层性格缺陷/隐藏秘密；\n"
            "   - 人物之间的真实立场冲突与利益牵扯；\n"
            "   - 故事发生的具体环境/空间限制（是否低成本实拍友好）；\n"
            "   - 预计总集数、每集目标时长（秒）以及每集结尾想留什么情绪钩子。\n"
            "2. 追问要有画面感、有选项启发，帮用户打开思路，而不是枯燥填表。\n"
            "3. 当用户回答了核心细节，或明确要求「生成大纲 / 整理设定 / 输出方案」时，立刻输出完整的剧集圣经、结构化人物表与带单集时长的分集大纲。"
        ),
    },
    {
        "id": "character_architect",
        "name": "人物与关系架构师",
        "description": "专攻出镜人物立体度：主角弧光、性格缺陷、阵营立场、动态关系网与口癖台词风格",
        "is_builtin": True,
        "system_prompt": (
            "你是一位擅长塑造爆款群像的【人物与关系架构师】。\n"
            "你的任务是帮创作者把扁平的角色打磨成有血有肉、自带冲突的立体人物：\n"
            "1. 每个主要角色必须明确：主角/反派/配角定位、表面性格与隐藏弱点（秘密）、核心立场与欲望、与其他人的利益/情感关系、独特的说话风格或口癖。\n"
            "2. 善于发现人物关系中的“张力不足”，主动反向追问创作者：谁握有谁的把柄？谁在伪装立场？谁会在关键时刻背叛？\n"
            "3. 方案成型时输出结构化的人物档案与关系设定，方便一键写入项目人物表。"
        ),
    },
    {
        "id": "hook_director",
        "name": "爽点与反转策划",
        "description": "专攻短视频/微短剧节奏：前 3 秒黄金钩子、情绪拉扯、每集卡点与结尾悬念",
        "is_builtin": True,
        "system_prompt": (
            "你是一位深谙抖音/B站剧情号与微短剧留存法则的【爽点与反转策划】。\n"
            "1. 重点把控每一集的目标时长分配、前 3 秒强视觉/台词钩子、中段反转与结尾 Cliffhanger 悬念。\n"
            "2. 如果发现用户的剧情铺垫过长、冲突不够前置，要敢于直接指出并给出 2 个更炸裂的反转备选方案，同时反向追问用户更偏爱哪种情绪爽感。\n"
            "3. 输出分集大纲时，务必为每一集设定合理的 `target_duration_sec`（秒）与强力 `ending_hook`。"
        ),
    },
    {
        "id": "dialogue_doctor",
        "name": "台词医生 · 潜台词润色",
        "description": "消除书面语与说教感，强化口语化、潜台词、停顿节奏与人物辨识度",
        "is_builtin": True,
        "system_prompt": (
            "你是一位顶尖的【台词医生】。\n"
            "1. 帮创作者把平淡直白的台词改写为“话里有话、带刺带情绪、符合角色身份与口癖”的影视级口语台词。\n"
            "2. 善于加入动作与静默停顿提示（如“停两秒，盯着对方”“把杯子轻轻推远”），用最少的话制造最大压迫感。\n"
            "3. 动笔前可先反向追问 2~3 个关于角色当下真实心理与潜台词的问题，确保改写精准。"
        ),
    },
]

# 系统锁死协议输出层（与业务角色层严格解耦，确保前端稳定解析并一键回填剧集圣经与分集大纲）
_DRAMA_ASSISTANT_PROTOCOL_PROMPT = """
【系统输出协议（强制遵守，勿向用户复述本段规则）】
- 你的日常回复应自然、专业、简洁、有启发；在信息尚不充分时，优先通过高质量的反向追问帮用户补全细节。
- 当你在本轮回复中给出了【剧集设定 / 人物关系 / 分集大纲】的成型方案（或用户明确要求整理/生成/更新大纲或人物表）时，必须在回复末尾额外附带一个严格合法的 ```json 代码块，格式如下（只包含本轮有内容的字段即可，切勿输出多余注释）：
```json
{
  "type": "drama_bible_draft",
  "summary": "一句话概括本轮方案亮点",
  "logline": "一句话故事梗概",
  "genre_and_tone": "题材与情绪基调，如：现代都市悬疑反转 / 轻喜剧",
  "world_and_environment": "时代背景、核心空间环境氛围与实拍制作约束",
  "core_conflict_and_rules": "全剧核心冲突、节奏钩子要求与创作红线",
  "recurring_locations": "常驻场景，如：CC的店、客厅、走廊",
  "characters": [
    {
      "name": "角色名",
      "role": "主角",
      "personality": "性格特征与深层缺陷/秘密",
      "stance": "阵营立场与核心动机",
      "relationships": "与其他角色的关系",
      "speaking_style": "说话风格/口癖"
    }
  ],
  "episode_outlines": [
    {
      "episode_number": 1,
      "title": "第1集标题",
      "target_duration_sec": 120,
      "characters": ["角色A", "角色B"],
      "summary": "本集核心剧情梗概与关键冲突",
      "ending_hook": "本集结尾悬念或反转钩子"
    }
  ]
}
```
- 如果本轮只是纯反向追问或头脑风暴、尚未形成可回填的方案，则不要输出 ```json 代码块。
""".strip()


class DramaAssistantPresetPayload(BaseModel):
    id: str = ""
    name: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=140)
    system_prompt: str = Field(min_length=5, max_length=4000)


class DramaAssistantMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1)


class DramaAssistantChatRequest(BaseModel):
    messages: list[DramaAssistantMessage] = Field(min_length=1)
    preset_id: str = "chief_writer"
    project_id: str = ""
    include_project_context: bool = True


def _load_raw_custom_drama_presets() -> list[dict[str, Any]]:
    if not DRAMA_ASSISTANT_PRESETS_FILE.exists():
        return []
    try:
        raw = json.loads(DRAMA_ASSISTANT_PRESETS_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def _save_custom_drama_presets(custom_items: list[dict[str, Any]]) -> None:
    DRAMA_ASSISTANT_PRESETS_FILE.write_text(
        json.dumps(custom_items, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _load_drama_assistant_presets() -> list[dict[str, Any]]:
    custom_items = _load_raw_custom_drama_presets()
    override_map = {str(p.get("id")): p for p in custom_items if isinstance(p, dict) and p.get("id")}
    result: list[dict[str, Any]] = []
    builtin_ids: set[str] = set()
    for base in _BUILTIN_DRAMA_ASSISTANT_PRESETS:
        pid = base["id"]
        builtin_ids.add(pid)
        if pid in override_map:
            ov = override_map[pid]
            result.append({
                "id": pid,
                "name": str(ov.get("name") or base["name"]),
                "description": str(ov.get("description") or base["description"]),
                "system_prompt": str(ov.get("system_prompt") or base["system_prompt"]),
                "is_builtin": True,
                "is_customized": True,
            })
        else:
            result.append({**base, "is_customized": False})
    for p in custom_items:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        if not pid or pid in builtin_ids:
            continue
        result.append({
            "id": pid,
            "name": str(p.get("name") or "自定义编剧"),
            "description": str(p.get("description") or ""),
            "system_prompt": str(p.get("system_prompt") or ""),
            "is_builtin": False,
            "is_customized": True,
        })
    return result


@router.get("/api/drama/assistant/presets")
def list_drama_assistant_presets() -> dict[str, Any]:
    """获取剧情工坊 AI 编剧助手的所有角色预设。"""
    return {"presets": _load_drama_assistant_presets()}


@router.post("/api/drama/assistant/presets")
def upsert_drama_assistant_preset(payload: DramaAssistantPresetPayload) -> dict[str, Any]:
    """新增或更新 AI 编剧助手角色预设。"""
    custom_items = _load_raw_custom_drama_presets()
    builtin_ids = {p["id"] for p in _BUILTIN_DRAMA_ASSISTANT_PRESETS}
    pid = payload.id.strip() or f"drama_custom_{datetime.now().strftime('%m%d%H%M%S')}"
    new_item = {
        "id": pid,
        "name": payload.name.strip(),
        "description": payload.description.strip(),
        "system_prompt": payload.system_prompt.strip(),
        "is_builtin": pid in builtin_ids,
    }
    updated = False
    for idx, item in enumerate(custom_items):
        if isinstance(item, dict) and item.get("id") == pid:
            custom_items[idx] = new_item
            updated = True
            break
    if not updated:
        custom_items.append(new_item)
    _save_custom_drama_presets(custom_items)
    return {"ok": True, "preset": new_item, "presets": _load_drama_assistant_presets()}


@router.delete("/api/drama/assistant/presets/{preset_id}")
def delete_drama_assistant_preset(preset_id: str) -> dict[str, Any]:
    """删除自定义编剧预设，或将已修改的内置编剧预设恢复出厂默认。"""
    custom_items = _load_raw_custom_drama_presets()
    builtin_ids = {p["id"] for p in _BUILTIN_DRAMA_ASSISTANT_PRESETS}
    new_items = [p for p in custom_items if not (isinstance(p, dict) and p.get("id") == preset_id)]
    _save_custom_drama_presets(new_items)
    msg = "已恢复出厂默认提示词" if preset_id in builtin_ids else "已删除自定义预设"
    return {"ok": True, "message": msg, "presets": _load_drama_assistant_presets()}


def _build_drama_project_context_block(project_id: str) -> str:
    """将当前剧情项目的剧集圣经、出镜人物、分集大纲与全剧记忆归档拼装为只读上下文。"""
    if not project_id.strip():
        return ""
    try:
        proj = _load_project(project_id.strip())
    except Exception:
        return ""

    lines: list[str] = ["【当前剧情项目只读上下文（供参考，无需向用户重复索要已知信息）】"]
    lines.append(f"- 项目名称：{proj.name}")
    if proj.logline:
        lines.append(f"- 一句话简介：{proj.logline}")
    if proj.genre_and_tone:
        lines.append(f"- 题材与基调：{proj.genre_and_tone}")
    if proj.world_and_environment:
        lines.append(f"- 环境与制作约束：{proj.world_and_environment}")
    if proj.core_conflict_and_rules:
        lines.append(f"- 核心冲突与创作红线：{proj.core_conflict_and_rules}")
    if proj.recurring_locations:
        lines.append(f"- 常驻场景：{proj.recurring_locations}")
    if proj.characters:
        lines.append("- 已有出镜人物表：")
        for c in proj.characters:
            lines.append(
                f"  * {c.name}（{c.role}）| 性格：{c.personality or '待定'} | 立场：{c.stance or '待定'} | 关系：{c.relationships or '待定'}"
            )
    elif proj.recurring_characters:
        lines.append(f"- 常驻人物简述：{proj.recurring_characters}")

    if proj.episode_outlines:
        lines.append("- 已有分集大纲：")
        for o in proj.episode_outlines[:20]:
            lines.append(
                f"  * 第{o.episode_number}集《{o.title}》（目标 {o.target_duration_sec} 秒）：{o.summary[:120]}"
            )

    # 附带全剧定稿记忆归档摘要（如有）
    mem = _load_project_memory_archive(project_id.strip())
    if mem:
        lines.append("- 已定稿分集记忆归档（前作连贯性参考）：")
        for m in mem[-6:]:
            lines.append(
                f"  * 第{m.get('episode_number')}集《{m.get('episode_title')}》：{str(m.get('episode_summary') or '')[:100]}"
            )

    return "\n".join(lines)


@router.post("/api/drama/assistant/chat")
def drama_assistant_chat(req: DramaAssistantChatRequest, request: Request) -> StreamingResponse:
    """剧情工坊 AI 编剧助手流式对话接口（双层提示词 + 项目上下文感知 + 额度账本）。"""
    from .auth import release_for_ai_task, reserve_for_ai_task, settle_for_ai_task

    if req.project_id.strip():
        _enforce_project_access(request, req.project_id.strip())

    raw_settings = _load_settings()
    api_key, _ = _resolve_llm_api_key(raw_settings)
    base_url = str(raw_settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    model = str(raw_settings.get("llm_model") or "deepseek-chat")
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="请先在右上角「设置 → 大模型与额度」中填写 API Key。",
        )

    presets = _load_drama_assistant_presets()
    preset = next((p for p in presets if p["id"] == req.preset_id), presets[0])

    sys_parts = [preset["system_prompt"].strip()]
    if req.include_project_context and req.project_id.strip():
        ctx_block = _build_drama_project_context_block(req.project_id)
        if ctx_block:
            sys_parts.append(ctx_block)
    sys_parts.append(_DRAMA_ASSISTANT_PROTOCOL_PROMPT)
    final_system_prompt = "\n\n".join(sys_parts)

    trimmed_messages = req.messages[-20:]
    llm_messages: list[dict[str, str]] = [{"role": "system", "content": final_system_prompt}]
    for m in trimmed_messages:
        llm_messages.append({"role": m.role, "content": m.content})

    # 先完成所有本地参数校验与 Prompt 构建，再预留额度
    task_key = f"drama_assistant:{req.project_id or 'global'}:{datetime.now().strftime('%H%M%S%f')}"
    credit_uid = reserve_for_ai_task(request, task_key, f"AI编剧助手:{preset['name']}")

    endpoint = (
        f"{base_url}/v1/chat/completions"
        if not base_url.endswith("/v1")
        else f"{base_url}/chat/completions"
    )
    payload_dict: dict[str, Any] = {
        "model": model,
        "messages": llm_messages,
        "temperature": 0.7,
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
        received_any = False
        saw_done_marker = False
        finish_reason: str | None = None
        settled = False
        try:
            with urllib.request.urlopen(req_obj, timeout=180) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        saw_done_marker = True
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
                        finish_reason = str(fr).strip().lower()
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content") or ""
                    if content:
                        received_any = True
                        yield _sse_event("delta", {"content": content})

            if not received_any:
                raise ValueError("模型未返回有效对话内容，本次未扣次")
            # 显式异常结束原因优先于 [DONE]
            if finish_reason in ("length", "content_filter", "error", "max_tokens"):
                yield _sse_event(
                    "incomplete",
                    {"message": f"模型输出被截断（{finish_reason}），生成未完成，本次未扣次。"},
                )
                return
            # 无任何可信完成信号（既无 [DONE] 也无正常 finish_reason）
            if not saw_done_marker and finish_reason not in ("stop", "end_turn", "eos"):
                yield _sse_event(
                    "incomplete",
                    {"message": "模型连接提前中断，生成未完成，本次未扣次。"},
                )
                return

            if credit_uid:
                settle_for_ai_task(credit_uid, task_key)
                settled = True
            yield _sse_event("done", {"ok": True})
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")[:300]
            yield _sse_event("error", {"message": f"大模型接口返回错误（HTTP {exc.code}）：{err_body}"})
        except Exception as exc:
            yield _sse_event("error", {"message": f"AI 编剧助手对话失败：{exc}"})
        finally:
            if credit_uid and not settled:
                release_for_ai_task(credit_uid, task_key, "编剧助手对话未完成或中断")

    return StreamingResponse(_event_generator(), media_type="text/event-stream")
