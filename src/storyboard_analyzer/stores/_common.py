"""SQLite 仓储层共享常量与时间/安全工具。"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone

# 业务时区：东八区（Asia/Shanghai）
BIZ_TZ = timezone(timedelta(hours=8))

USERNAME_RE = re.compile(r"^[a-z0-9_]{3,24}$")
COMMON_WEAK_PASSWORDS = frozenset(
    {
        "123456",
        "12345678",
        "123456789",
        "1234567890",
        "password",
        "password123",
        "qwerty123",
        "admin123",
        "framemind",
        "00000000",
        "11111111",
    }
)

IDEA_CATEGORIES = ("现场拍摄", "台词排练", "剧本创作", "视频拆解", "分镜导出", "其他")
IDEA_STATUSES = ("收集中", "已采纳", "开发中", "已上线", "暂缓")
CURRENT_TERMS_VERSION = "2026-01-draft"

DEFAULT_CONFIG: dict[str, str] = {
    "free_credits": "3",
    "gift_vip_days": "7",
    "registration_enabled": "true",
    "cocreate_enabled": "true",
    "private_feedback_enabled": "true",
    "phase2_public_forum_enabled": "false",
    "qr_max_bytes": str(2 * 1024 * 1024),
}


def now_iso() -> str:
    return datetime.now(BIZ_TZ).isoformat(timespec="seconds")


def today_str() -> str:
    return datetime.now(BIZ_TZ).strftime("%Y-%m-%d")


def future_date_str(days: int) -> str:
    return (datetime.now(BIZ_TZ).date() + timedelta(days=days)).isoformat()
