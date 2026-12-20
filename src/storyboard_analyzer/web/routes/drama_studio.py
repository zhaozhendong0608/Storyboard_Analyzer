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
    version_tag: str = ""  # 如 "AI修复"，用于标识版本来源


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
    """批量删除指定的分集版本脚本文件，并重建全剧记忆归档。"""
    _load_project(project_id)
    ep_dir = _project_dir(project_id) / "episodes"
    deleted: list[str] = []
    for fname in req.filenames:
        target = ep_dir / Path(fname).name
        if target.is_file():
            target.unlink()
            deleted.append(target.name)
    _rebuild_project_memory_archive(project_id)
    return {"ok": True, "deleted": deleted, "count": len(deleted)}


@router.delete("/api/drama/projects/{project_id}/episodes/{episode_file}")
def delete_drama_episode(project_id: str, episode_file: str) -> dict[str, Any]:
    """删除指定的分集版本脚本文件，并同步重建全剧记忆归档。"""
    _load_project(project_id)
    ep_dir = _project_dir(project_id) / "episodes"
    target = ep_dir / Path(episode_file).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="未找到该分集版本")
    target.unlink()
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
            "temperature": 0.4,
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
    """直接导出演员走戏本 PDF 文件（.pdf），方便片场手机直读或打印。"""
    try:
        plan = DramaStoryboardPlan.model_validate(req.plan)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"分镜数据格式有误: {exc}") from exc

    pdf_bytes = render_actor_script_pdf(plan, req.project_name, req.episode_label)
    safe_name = sanitize_filename(f"{req.project_name}_{req.episode_label}_{plan.episode_title}_演员走戏本")
    encoded = urllib.parse.quote(f"{safe_name}.pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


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
    invite_code = _check_invite_quota(request)
    project = _load_project(req.project_id)
    prev_path = _project_dir(req.project_id) / "episodes" / Path(req.prev_episode_file).name
    if not prev_path.is_file():
        raise HTTPException(status_code=404, detail="未找到上一集档案")
    prev_ep = json.loads(prev_path.read_text(encoding="utf-8"))

    endpoint, api_key, model = _resolve_chat_endpoint()
    next_lbl = _episode_label(req.next_episode_number)
    series_memory = _load_project_memory_archive(req.project_id, before_episode_number=req.next_episode_number)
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
    series_memory = _load_project_memory_archive(req.project_id, before_episode_number=req.next_episode_number)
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
