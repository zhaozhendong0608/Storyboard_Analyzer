"""Operations Admin Console Router — Strictly protected by server-side admin role."""

from __future__ import annotations

import io
import secrets
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from PIL import Image
from pydantic import BaseModel, Field

from ..server import STATIC_DIR
from .auth import get_user_store, require_admin_user

router = APIRouter()


class AdminUserActionRequest(BaseModel):
    action: str
    reason: str = Field(..., min_length=1, max_length=120)
    days: int | None = None
    user_message: str = Field(default="", max_length=300)


class ModerateIdeaRequest(BaseModel):
    moderation_status: str = Field(..., pattern="^(approved|pending|hidden)$")


class TopicCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=60)
    category: str = Field(default="现场拍摄", max_length=20)
    summary: str = Field(default="", max_length=400)
    status: str = Field(default="收集中", max_length=20)
    is_weekly_featured: bool = False


class TopicUpdateRequest(BaseModel):
    title: str | None = None
    category: str | None = None
    summary: str | None = None
    status: str | None = None
    is_weekly_featured: bool | None = None
    archived: bool | None = None


class IdeaRespondRequest(BaseModel):
    status: str
    team_reply: str = Field(..., min_length=1, max_length=500)
    internal_note: str | None = None
    related_idea_id: int | None = None


class ConfigUpdateRequest(BaseModel):
    updates: dict[str, Any]
    reason: str = Field(default="运营配置调整", max_length=120)


@router.get("/ops", response_class=HTMLResponse)
def ops_page() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "ops.html").read_text(encoding="utf-8"))


@router.get("/api/ops/overview")
def ops_overview(request: Request) -> dict[str, Any]:
    require_admin_user(request)
    store = get_user_store()
    return {
        "metrics": store.get_ops_overview(),
        "config": store.get_config(),
        "group": store.get_group_config(),
    }


@router.get("/api/ops/users")
def ops_users(
    request: Request,
    q: str = "",
    filt: str = "all",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    require_admin_user(request)
    return get_user_store().list_ops_users(q=q, filt=filt, limit=min(100, max(1, limit)), offset=max(0, offset))


@router.post("/api/ops/users/{user_id}/action")
def ops_user_action(user_id: int, req: AdminUserActionRequest, request: Request) -> dict[str, Any]:
    admin = require_admin_user(request)
    try:
        updated = get_user_store().admin_user_action(
            target_user_id=user_id,
            action=req.action,
            reason=req.reason,
            operator=admin,
            days=req.days,
            user_message=req.user_message,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "user": updated}


@router.get("/api/ops/topics")
def ops_list_topics(request: Request) -> dict[str, Any]:
    require_admin_user(request)
    return {"items": get_user_store().list_topics(include_archived=True)}


@router.post("/api/ops/topics")
def ops_create_topic(req: TopicCreateRequest, request: Request) -> dict[str, Any]:
    admin = require_admin_user(request)
    try:
        topic = get_user_store().create_topic(
            title=req.title,
            category=req.category,
            summary=req.summary,
            status=req.status,
            is_weekly_featured=req.is_weekly_featured,
            operator=admin,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "topic": topic}


@router.patch("/api/ops/topics/{topic_id}")
def ops_update_topic(topic_id: int, req: TopicUpdateRequest, request: Request) -> dict[str, Any]:
    admin = require_admin_user(request)
    try:
        topic = get_user_store().update_topic(topic_id, req.model_dump(exclude_unset=True), operator=admin)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "topic": topic}


@router.get("/api/ops/ideas")
def ops_list_ideas(
    request: Request,
    status: str = "",
    category: str = "",
    pending_only: bool = False,
) -> dict[str, Any]:
    require_admin_user(request)
    items = get_user_store().list_ops_ideas(status=status, category=category, pending_only=pending_only)
    return {"items": items}


@router.post("/api/ops/ideas/{idea_id}/respond")
def ops_respond_idea(idea_id: int, req: IdeaRespondRequest, request: Request) -> dict[str, Any]:
    admin = require_admin_user(request)
    try:
        updated = get_user_store().admin_respond_idea(
            idea_id=idea_id,
            status=req.status,
            team_reply=req.team_reply,
            internal_note=req.internal_note,
            related_idea_id=req.related_idea_id,
            operator=admin,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "idea": updated}


@router.get("/api/ops/group")
def ops_get_group(request: Request) -> dict[str, Any]:
    require_admin_user(request)
    return {"group": get_user_store().get_group_config()}


@router.get("/api/ops/group/qr")
def ops_preview_group_qr(request: Request) -> FileResponse:
    require_admin_user(request)
    store = get_user_store()
    g = store.get_group_config()
    if not g["has_image"]:
        raise HTTPException(status_code=404, detail="暂未配置群二维码")
    img_path = (store.qr_dir / g["image_filename"]).resolve()
    return FileResponse(str(img_path), headers={"Cache-Control": "no-store"})


@router.post("/api/ops/group")
async def ops_update_group(
    request: Request,
    name: str = Form(...),
    expires_at: str = Form(...),
    mode: str = Form("open"),
    clear_image: bool = Form(False),
    file: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    admin = require_admin_user(request)
    store = get_user_store()
    cfg = store.get_config()
    new_filename: str | None = None

    if file is not None and file.filename:
        raw = await file.read()
        max_bytes = cfg["qr_max_bytes"]
        if len(raw) > max_bytes:
            raise HTTPException(status_code=400, detail=f"图片大小不能超过 {max_bytes // (1024 * 1024)} MB")
        try:
            img = Image.open(io.BytesIO(raw))
            img.verify()
            img = Image.open(io.BytesIO(raw))
            fmt = (img.format or "").upper()
            if fmt not in ("PNG", "JPEG", "WEBP"):
                raise HTTPException(status_code=400, detail="仅支持 PNG、JPEG 或 WebP 格式图片")
            w, h = img.size
            if w < 64 or h < 64 or w > 4096 or h > 4096:
                raise HTTPException(status_code=400, detail="二维码图片像素尺寸需在 64×64 至 4096×4096 之间")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=400, detail="图片文件无效或已损坏")

        ext = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}[fmt]
        new_filename = f"qr_{secrets.token_hex(12)}{ext}"
        dest = (store.qr_dir / new_filename).resolve()
        dest.write_bytes(raw)

    try:
        updated = store.update_group_config(
            name=name,
            expires_at=expires_at,
            mode=mode,
            operator=admin,
            new_image_filename=new_filename,
            clear_image=clear_image,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "group": updated}


@router.get("/api/ops/audit-logs")
def ops_audit_logs(request: Request, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    require_admin_user(request)
    return {"items": get_user_store().list_audit_logs(limit=min(200, max(1, limit)), offset=max(0, offset))}


@router.post("/api/ops/ideas/{idea_id}/moderate")
def ops_moderate_idea(idea_id: int, req: ModerateIdeaRequest, request: Request) -> dict[str, Any]:
    admin = require_admin_user(request)
    try:
        idea = get_user_store().approve_public_idea(idea_id, operator=admin, status=req.moderation_status)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "idea": idea}


@router.patch("/api/ops/config")
def ops_update_config(req: ConfigUpdateRequest, request: Request) -> dict[str, Any]:
    admin = require_admin_user(request)
    try:
        updated = get_user_store().update_config(req.updates, operator=admin, reason=req.reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "config": updated}
