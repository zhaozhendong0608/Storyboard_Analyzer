from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ...quota_store import QuotaStore
from ..server import OUTPUT_ROOT, STATIC_DIR, _load_settings, _resolve_llm_api_key

router = APIRouter()

INVITE_COOKIE_NAME = "framemind_invite_code"
_STORE: QuotaStore | None = None


def get_quota_store() -> QuotaStore:
    global _STORE
    if _STORE is None:
        env_db = os.environ.get("FRAMEMIND_QUOTA_DB", "").strip()
        db_path = env_db if env_db else (OUTPUT_ROOT / "_quota" / "quota.db")
        _STORE = QuotaStore(db_path)
    return _STORE


def _admin_secret() -> str:
    # 严禁使用硬编码默认凭据；仅在显式配置环境变量时启用密钥头校验
    return os.environ.get("FRAMEMIND_ADMIN_SECRET", "").strip()


def _require_admin(request: Request, x_admin_secret: str | None) -> None:
    from .auth import get_current_user_optional

    user = get_current_user_optional(request)
    if user and user.get("role") == "admin":
        return
    expected = _admin_secret()
    if expected and (x_admin_secret or "").strip() == expected:
        return
    raise HTTPException(status_code=403, detail="仅运营管理员可访问此后台接口")


def _fetch_deepseek_balance() -> dict[str, Any]:
    """Query DeepSeek official balance API if an API key is configured."""
    settings = _load_settings()
    api_key, source = _resolve_llm_api_key(settings)
    base_url = (settings.get("llm_base_url") or "https://api.deepseek.com").rstrip("/")
    if not api_key:
        return {"available": False, "message": "未配置服务端 API Key（当前为访客自带 Key 模式）"}
    if "deepseek.com" not in base_url:
        return {"available": False, "message": f"当前模型地址为 {base_url}，非 DeepSeek 官方接口"}

    req = urllib.request.Request(
        "https://api.deepseek.com/user/balance",
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        return {
            "available": True,
            "source": source,
            "is_available": bool(data.get("is_available")),
            "balance_infos": data.get("balance_infos") or [],
        }
    except urllib.error.HTTPError as exc:
        return {"available": False, "message": f"查询余额失败 ({exc.code})"}
    except Exception as exc:
        return {"available": False, "message": f"查询余额失败: {exc}"}


class AdminCreateCodesRequest(BaseModel):
    count: int = Field(default=1, ge=1, le=50)
    prefix: str = Field(default="DONGZI", max_length=12)
    label: str = ""
    quota_tokens: int = Field(default=50000, ge=1000, le=50_000_000)


class AdminUpdateCodeRequest(BaseModel):
    add_tokens: int = 0
    quota_tokens: int | None = None
    enabled: bool | None = None
    label: str | None = None


@router.get("/admin")
def serve_admin_page() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "admin.html"))


@router.get("/api/quota/me")
def get_my_quota(request: Request) -> dict[str, Any]:
    code = (request.cookies.get(INVITE_COOKIE_NAME) or "").strip()
    if not code:
        return {"has_code": False}
    info = get_quota_store().get_code(code)
    if not info:
        return {"has_code": False}
    return {"has_code": True, **info}


@router.get("/api/admin/overview")
def admin_overview(
    request: Request,
    x_admin_secret: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_admin(request, x_admin_secret)
    store = get_quota_store()
    codes = store.list_codes()
    logs = store.list_recent_logs(limit=60)
    total_quota = sum(c["quota_tokens"] for c in codes)
    total_used = sum(c["used_tokens"] for c in codes)
    active_count = sum(1 for c in codes if c["enabled"] and c["remaining_tokens"] > 0)
    return {
        "deepseek_balance": _fetch_deepseek_balance(),
        "stats": {
            "total_codes": len(codes),
            "active_codes": active_count,
            "total_quota_tokens": total_quota,
            "total_used_tokens": total_used,
        },
        "codes": codes,
        "logs": logs,
    }


@router.post("/api/admin/codes")
def admin_create_codes(
    req: AdminCreateCodesRequest,
    request: Request,
    x_admin_secret: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_admin(request, x_admin_secret)
    created = get_quota_store().create_codes(
        count=req.count,
        prefix=req.prefix,
        label=req.label,
        quota_tokens=req.quota_tokens,
    )
    return {"created": created}


@router.patch("/api/admin/codes/{code}")
def admin_update_code(
    code: str,
    req: AdminUpdateCodeRequest,
    request: Request,
    x_admin_secret: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_admin(request, x_admin_secret)
    updated = get_quota_store().update_code(
        code=code,
        add_tokens=req.add_tokens,
        quota_tokens=req.quota_tokens,
        enabled=req.enabled,
        label=req.label,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="体验码不存在")
    return updated


@router.delete("/api/admin/codes/{code}")
def admin_delete_code(
    code: str,
    request: Request,
    x_admin_secret: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_admin(request, x_admin_secret)
    ok = get_quota_store().delete_code(code)
    if not ok:
        raise HTTPException(status_code=404, detail="体验码不存在")
    return {"ok": True, "code": code}
