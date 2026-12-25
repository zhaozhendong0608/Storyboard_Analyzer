"""Co-Create Space, Group QR Access & Feature-Gated Phase 2 Public Forum Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from ..server import STATIC_DIR
from .auth import get_user_store, require_active_user

router = APIRouter()


class CreateIdeaRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=48)
    body: str = Field(..., min_length=1, max_length=600)
    category: str = Field(default="现场拍摄", max_length=20)
    topic_id: int | None = None
    is_public: bool = False


class AddCommentRequest(BaseModel):
    body: str = Field(..., min_length=1, max_length=300)


class PublishSummaryRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=48)
    body: str = Field(..., min_length=1, max_length=600)


class SelfReportGroupRequest(BaseModel):
    joined: bool


class ReportInvalidQRRequest(BaseModel):
    group_version: int | None = None


def _require_cocreate_enabled() -> None:
    if not get_user_store().get_config()["cocreate_enabled"]:
        raise HTTPException(status_code=403, detail="共创空间当前已暂停开放")


@router.get("/cocreate", response_class=HTMLResponse)
def cocreate_page() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "cocreate.html").read_text(encoding="utf-8"))


@router.get("/api/cocreate/overview")
def cocreate_overview(request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    store = get_user_store()
    cfg = store.get_config()
    if not cfg["cocreate_enabled"]:
        raise HTTPException(status_code=403, detail="共创空间暂未开放")
    topics = store.list_topics(include_archived=False)
    weekly = next((t for t in topics if t["is_weekly_featured"]), topics[0] if topics else None)
    my_ideas = store.list_my_ideas(user["id"])
    g = store.get_group_config()
    return {
        "weekly_topic": weekly,
        "topics": topics,
        "my_ideas": my_ideas,
        "group": {
            "name": g["name"],
            "available": g["available"],
            "status_label": g["status_label"],
            "expires_at": g["expires_at"],
            "version": g["version"],
        },
        "phase2_enabled": cfg["phase2_public_forum_enabled"],
    }


@router.post("/api/cocreate/ideas")
def create_idea(req: CreateIdeaRequest, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    store = get_user_store()
    cfg = store.get_config()
    if not cfg["cocreate_enabled"] or not cfg["private_feedback_enabled"]:
        raise HTTPException(status_code=403, detail="当前暂未开放需求提交")
    try:
        idea = store.create_idea(
            author_id=user["id"],
            title=req.title,
            body=req.body,
            category=req.category,
            topic_id=req.topic_id,
            is_public=req.is_public,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "idea": idea}


@router.get("/api/cocreate/ideas/{idea_id}")
def get_idea_detail(idea_id: int, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    _require_cocreate_enabled()
    try:
        idea = get_user_store().get_idea(idea_id, viewer_id=user["id"], is_admin=(user["role"] == "admin"))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return {"idea": idea}


@router.post("/api/cocreate/ideas/{idea_id}/comments")
def add_idea_comment(idea_id: int, req: AddCommentRequest, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    _require_cocreate_enabled()
    try:
        idea = get_user_store().add_comment(idea_id, author_id=user["id"], body=req.body, is_admin=(user["role"] == "admin"))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "idea": idea}


# ---- Protected Group QR Endpoints ----
@router.get("/api/cocreate/group/status")
def group_status(request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    _require_cocreate_enabled()
    g = get_user_store().get_group_config()
    return {
        "name": g["name"],
        "available": g["available"],
        "status_label": g["status_label"],
        "expires_at": g["expires_at"],
        "version": g["version"],
        "my_group_status": user["group_status"],
    }


@router.get("/api/cocreate/group/qr")
def serve_group_qr(request: Request) -> FileResponse:
    user = require_active_user(request)
    _require_cocreate_enabled()
    store = get_user_store()
    g = store.get_group_config()
    if not g["available"] or not g["image_filename"]:
        raise HTTPException(status_code=404, detail=g["status_label"])
    img_path = (store.qr_dir / g["image_filename"]).resolve()
    if not img_path.is_file() or not img_path.is_relative_to(store.qr_dir):
        raise HTTPException(status_code=404, detail="群码图片暂不可用")
    store.record_group_event(user["id"], "qr_viewed", group_version=g["version"])
    return FileResponse(str(img_path), headers={"Cache-Control": "no-store"})


@router.post("/api/cocreate/group/self-report")
def group_self_report(req: SelfReportGroupRequest, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    _require_cocreate_enabled()
    store = get_user_store()
    store.record_group_event(user["id"], "joined_marked" if req.joined else "joined_revoked")
    return {"ok": True, "group_status": 2 if req.joined else 1}


@router.post("/api/cocreate/group/report-invalid")
def group_report_invalid(request: Request, req: ReportInvalidQRRequest | None = None) -> dict[str, Any]:
    user = require_active_user(request)
    _require_cocreate_enabled()
    ver = req.group_version if req else None
    res = get_user_store().record_group_event(user["id"], "qr_invalid_report", group_version=ver)
    return res


# ---- Phase 2 Public Forum Endpoints (Strictly Feature-Gated, Default OFF) ----
@router.get("/api/cocreate/public/ideas")
def list_public_ideas(request: Request, tab: str = "hot") -> dict[str, Any]:
    user = require_active_user(request)
    try:
        items = get_user_store().list_public_ideas(viewer_id=user["id"], tab=tab)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return {"items": items}


@router.post("/api/cocreate/ideas/{idea_id}/publish-summary")
def publish_idea_summary(idea_id: int, req: PublishSummaryRequest, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    try:
        pub = get_user_store().publish_public_summary(idea_id, user["id"], req.title, req.body)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "idea": pub}


@router.post("/api/cocreate/ideas/{idea_id}/withdraw-public")
def withdraw_public_idea(idea_id: int, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    try:
        get_user_store().withdraw_public_idea(idea_id, user["id"])
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return {"ok": True}


@router.post("/api/cocreate/ideas/{idea_id}/vote")
def toggle_idea_vote(idea_id: int, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    try:
        idea = get_user_store().toggle_vote(idea_id, user["id"])
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"ok": True, "idea": idea}
