"""Authentication, Session, Recovery Code, Profile, VIP Intent & Notifications Router."""

from __future__ import annotations

import os
import time
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from ...user_store import UserStore
from ..server import OUTPUT_ROOT, STATIC_DIR

router = APIRouter()

SESSION_COOKIE_NAME = "framemind_session"
_USER_STORE: UserStore | None = None
_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)


def get_user_store() -> UserStore:
    global _USER_STORE
    if _USER_STORE is None:
        env_db = os.environ.get("FRAMEMIND_USER_DB", "").strip()
        db_path = env_db if env_db else (OUTPUT_ROOT / "_data" / "framemind.db")
        _USER_STORE = UserStore(db_path)
    return _USER_STORE


def reset_user_store_singleton() -> None:
    """Used by isolated tests when switching FRAMEMIND_USER_DB."""
    global _USER_STORE
    _USER_STORE = None


def _check_rate_limit(bucket_key: str, max_calls: int, window_sec: int) -> None:
    now = time.monotonic()
    arr = [t for t in _RATE_BUCKETS[bucket_key] if now - t < window_sec]
    if len(arr) >= max_calls:
        raise HTTPException(status_code=429, detail="操作过于频繁，请稍后再试")
    arr.append(now)
    _RATE_BUCKETS[bucket_key] = arr


def _set_session_cookie(resp: Response, token: str, request: Request) -> None:
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=is_https,
        samesite="lax",
        max_age=60 * 60 * 24 * 14,
        path="/",
    )


def get_current_user_optional(request: Request) -> dict[str, Any] | None:
    token = (request.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    if not token:
        return None
    return get_user_store().get_user_by_session(token)


def require_active_user(request: Request) -> dict[str, Any]:
    user = get_current_user_optional(request)
    if not user:
        raise HTTPException(status_code=401, detail="请先注册或登录 FrameMind 账号")
    if user.get("status") != "active":
        raise HTTPException(status_code=403, detail="该账号已被停用，请联系管理员")
    return user


def require_admin_user(request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def reserve_for_ai_task(request: Request, task_key: str, reason: str) -> int | None:
    """Reserve 1 credit if an authenticated user is making a real AI call. Returns user_id or None."""
    user = get_current_user_optional(request)
    if not user:
        return None
    try:
        get_user_store().reserve_credit(user["id"], task_key, reason=reason)
    except PermissionError as exc:
        raise HTTPException(status_code=402, detail=str(exc))
    return int(user["id"])


def settle_for_ai_task(user_id: int | None, task_key: str, reason: str = "生成完成结算") -> None:
    if user_id is not None:
        get_user_store().settle_credit(user_id, task_key, reason=reason)


def release_for_ai_task(user_id: int | None, task_key: str, reason: str = "任务失败或取消退回") -> None:
    if user_id is not None:
        get_user_store().release_credit(user_id, task_key, reason=reason)


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=24)
    password: str = Field(..., min_length=8, max_length=128)
    nickname: str = Field(default="", max_length=24)
    agreed_terms: bool = False
    source: str = Field(default="首页自助注册", max_length=40)


class LoginRequest(BaseModel):
    username: str
    password: str


class RecoverRequest(BaseModel):
    username: str
    recovery_code: str
    new_password: str = Field(..., min_length=8, max_length=128)


class RotateRecoveryRequest(BaseModel):
    current_password: str


class ProfileUpdateRequest(BaseModel):
    nickname: str | None = None
    hide_workspace_invite: bool | None = None
    allow_interview_invite: bool | None = None


class VipIntentRequest(BaseModel):
    intent: bool
    reason: str = Field(default="", max_length=100)


class MarkReadRequest(BaseModel):
    notification_id: int | None = None


@router.get("/account", response_class=HTMLResponse)
def account_page() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "account.html").read_text(encoding="utf-8"))


@router.get("/api/auth/me")
def auth_me(request: Request) -> dict[str, Any]:
    store = get_user_store()
    user = get_current_user_optional(request)
    cfg = store.get_config()
    return {
        "authenticated": user is not None,
        "user": user,
        "features": {
            "registration_enabled": cfg["registration_enabled"],
            "cocreate_enabled": cfg["cocreate_enabled"],
            "private_feedback_enabled": cfg["private_feedback_enabled"],
            "phase2_public_forum_enabled": cfg["phase2_public_forum_enabled"],
            "free_credits": cfg["free_credits"],
            "gift_vip_days": cfg["gift_vip_days"],
        },
    }


@router.post("/api/auth/register")
def auth_register(req: RegisterRequest, request: Request) -> JSONResponse:
    ip = request.client.host if request.client else "local"
    _check_rate_limit(f"register:{ip}", max_calls=20, window_sec=300)
    store = get_user_store()
    try:
        # Role is ALWAYS forced to 'user' on public registration
        user, token, recovery_code = store.register_user(
            username=req.username,
            password=req.password,
            nickname=req.nickname,
            agreed_terms=req.agreed_terms,
            source=req.source or "首页自助注册",
            role="user",
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    resp = JSONResponse({"ok": True, "user": user, "recovery_code": recovery_code})
    _set_session_cookie(resp, token, request)
    return resp


@router.post("/api/auth/login")
def auth_login(req: LoginRequest, request: Request) -> JSONResponse:
    ip = request.client.host if request.client else "local"
    _check_rate_limit(f"login:{ip}:{(req.username or '').strip().lower()}", max_calls=15, window_sec=300)
    store = get_user_store()
    try:
        user, token = store.login_user(req.username, req.password)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    resp = JSONResponse({"ok": True, "user": user})
    _set_session_cookie(resp, token, request)
    return resp


@router.post("/api/auth/logout")
def auth_logout(request: Request) -> JSONResponse:
    token = (request.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    if token:
        get_user_store().logout_session(token)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return resp


# P1-02: 找回密码后的短时一次性恢复码保存确认令牌（仅绑定当次恢复的用户，10 分钟失效）
_RECOVERY_ACK_TOKENS: dict[str, tuple[int, float]] = {}


class RecoveryAckRequest(BaseModel):
    ack_token: str = ""


def _issue_recovery_ack_token(user_id: int) -> str:
    import secrets

    now_ts = time.time()
    # 顺带清理过期令牌
    expired = [k for k, (_, exp) in _RECOVERY_ACK_TOKENS.items() if exp <= now_ts]
    for k in expired:
        _RECOVERY_ACK_TOKENS.pop(k, None)
    tok = secrets.token_urlsafe(24)
    _RECOVERY_ACK_TOKENS[tok] = (int(user_id), now_ts + 600.0)
    return tok


def _consume_recovery_ack_token(tok: str) -> int | None:
    if not tok:
        return None
    item = _RECOVERY_ACK_TOKENS.pop(tok, None)
    if not item:
        return None
    uid, exp = item
    if time.time() > exp:
        return None
    return uid


@router.post("/api/auth/recover")
def auth_recover(req: RecoverRequest, request: Request) -> JSONResponse:
    ip = request.client.host if request.client else "local"
    _check_rate_limit(f"recover:{ip}:{(req.username or '').strip().lower()}", max_calls=10, window_sec=300)
    store = get_user_store()
    try:
        new_code = store.recover_password(req.username, req.recovery_code, req.new_password)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    # 查找该用户 ID 以签发短时确认令牌（旧会话已作废）
    ack_token = ""
    try:
        conn = store._connect()
        try:
            row = conn.execute(
                "SELECT id FROM users WHERE LOWER(username) = LOWER(?)",
                ((req.username or "").strip(),),
            ).fetchone()
            if row:
                ack_token = _issue_recovery_ack_token(int(row["id"]))
        finally:
            conn.close()
    except Exception:
        pass
    resp = JSONResponse({"ok": True, "new_recovery_code": new_code, "recovery_ack_token": ack_token})
    resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return resp


@router.post("/api/auth/recovery-code/rotate")
def auth_rotate_recovery(req: RotateRecoveryRequest, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    try:
        new_code = get_user_store().rotate_recovery_code(user["id"], req.current_password)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "recovery_code": new_code}


@router.post("/api/auth/recovery-code/ack")
def auth_ack_recovery(request: Request, req: RecoveryAckRequest | None = None) -> dict[str, Any]:
    user = get_current_user_optional(request)
    if user:
        get_user_store().acknowledge_recovery_saved(user["id"])
        return {"ok": True}
    tok = (req.ack_token if req else "").strip()
    uid = _consume_recovery_ack_token(tok)
    if uid is None:
        raise HTTPException(status_code=401, detail="登录状态或恢复确认令牌已失效，请重新登录后确认")
    get_user_store().acknowledge_recovery_saved(uid)
    return {"ok": True}


@router.patch("/api/auth/profile")
def auth_update_profile(req: ProfileUpdateRequest, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    try:
        updated = get_user_store().update_user_profile(
            user_id=user["id"],
            nickname=req.nickname,
            hide_workspace_invite=req.hide_workspace_invite,
            allow_interview_invite=req.allow_interview_invite,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "user": updated}


@router.post("/api/auth/vip-intent")
def auth_vip_intent(req: VipIntentRequest, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    updated = get_user_store().set_vip_intent(user["id"], req.intent, req.reason)
    return {"ok": True, "user": updated}


@router.get("/api/auth/notifications")
def auth_notifications(request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    items = get_user_store().list_notifications(user["id"])
    return {"items": items}


@router.post("/api/auth/notifications/read")
def auth_notifications_read(req: MarkReadRequest, request: Request) -> dict[str, Any]:
    user = require_active_user(request)
    get_user_store().mark_notifications_read(user["id"], req.notification_id)
    return {"ok": True}


class WorkspaceModeRequest(BaseModel):
    mode: str = Field(..., description="目标工作台模式：simple 或 pro")


@router.post("/api/auth/workspace-mode")
def auth_set_workspace_mode(req: WorkspaceModeRequest, request: Request) -> dict[str, Any]:
    """保存用户工作台模式偏好（公网下仅 Admin 允许切换至 pro）。"""
    user = require_active_user(request)
    try:
        updated = get_user_store().set_workspace_mode(user["id"], req.mode)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "user": updated}
