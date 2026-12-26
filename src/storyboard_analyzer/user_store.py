"""SQLite persistence layer for FrameMind User System, Entitlements, Co-Create Space & Ops Admin."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Business timezone: Asia/Shanghai (UTC+8)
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
    return (datetime.now(BIZ_TZ) + timedelta(days=days)).strftime("%Y-%m-%d")


def normalize_username(raw: str) -> str:
    return (raw or "").strip().lower()


def validate_username(raw: str) -> str:
    name = normalize_username(raw)
    if not USERNAME_RE.match(name):
        raise ValueError("用户名需为 3~24 位小写字母、数字或下划线")
    return name


def validate_password(password: str) -> None:
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError("密码长度至少需要 8 位")
    if len(password) > 128:
        raise ValueError("密码长度不能超过 128 位")
    if password.lower() in COMMON_WEAK_PASSWORDS:
        raise ValueError("密码过于简单，请换一个更安全的密码")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt_hex, dk_hex = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_recovery_code() -> str:
    """Generate a high-entropy, unpredictable one-time recovery code."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    groups = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4)]
    return "FM-" + "-".join(groups)


class UserStore:
    """Thread-safe SQLite store for users, sessions, entitlements, co-create & ops."""

    def __init__(self, db_path: str | Path, qr_storage_dir: str | Path | None = None) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.qr_dir = (
            Path(qr_storage_dir).resolve()
            if qr_storage_dir
            else (self.db_path.parent / "group_qr").resolve()
        )
        self.qr_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version TEXT PRIMARY KEY,
                        applied_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS system_config (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT NOT NULL UNIQUE,
                        nickname TEXT NOT NULL,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL DEFAULT 'user',
                        status TEXT NOT NULL DEFAULT 'active',
                        source TEXT NOT NULL DEFAULT '首页自助注册',
                        agreed_terms_version TEXT NOT NULL DEFAULT '',
                        agreed_at TEXT NOT NULL DEFAULT '',
                        hide_workspace_invite INTEGER NOT NULL DEFAULT 0,
                        allow_interview_invite INTEGER NOT NULL DEFAULT 0,
                        interview_invited_round TEXT NOT NULL DEFAULT '',
                        vip_intent INTEGER NOT NULL DEFAULT 0,
                        vip_intent_reason TEXT NOT NULL DEFAULT '',
                        vip_intent_updated_at TEXT NOT NULL DEFAULT '',
                        group_status INTEGER NOT NULL DEFAULT 0,
                        group_joined_at TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        last_login_at TEXT NOT NULL DEFAULT ''
                    );

                    CREATE TABLE IF NOT EXISTS user_sessions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        token_hash TEXT NOT NULL UNIQUE,
                        created_at TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        revoked_at TEXT NOT NULL DEFAULT '',
                        last_seen_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_sessions_user ON user_sessions(user_id);

                    CREATE TABLE IF NOT EXISTS recovery_codes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        code_hash TEXT NOT NULL,
                        saved_acknowledged INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        used_at TEXT NOT NULL DEFAULT '',
                        revoked_at TEXT NOT NULL DEFAULT ''
                    );
                    CREATE INDEX IF NOT EXISTS idx_recovery_user ON recovery_codes(user_id);

                    CREATE TABLE IF NOT EXISTS entitlements (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        kind TEXT NOT NULL,
                        total_credits INTEGER NOT NULL DEFAULT 0,
                        used_credits INTEGER NOT NULL DEFAULT 0,
                        reserved_credits INTEGER NOT NULL DEFAULT 0,
                        starts_at TEXT NOT NULL DEFAULT '',
                        expires_at TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'active',
                        note TEXT NOT NULL DEFAULT '',
                        created_by INTEGER,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_entitlements_user ON entitlements(user_id, kind, status);

                    CREATE TABLE IF NOT EXISTS credit_ledger (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        task_key TEXT NOT NULL,
                        action TEXT NOT NULL,
                        delta INTEGER NOT NULL,
                        balance_after INTEGER NOT NULL,
                        reason TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_ledger_user ON credit_ledger(user_id);

                    CREATE TABLE IF NOT EXISTS credit_reservations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        task_key TEXT NOT NULL,
                        entitlement_id INTEGER REFERENCES entitlements(id) ON DELETE SET NULL,
                        tier TEXT NOT NULL DEFAULT 'free',
                        status TEXT NOT NULL DEFAULT 'reserved',
                        reason TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        UNIQUE(user_id, task_key)
                    );
                    CREATE INDEX IF NOT EXISTS idx_resv_user_status ON credit_reservations(user_id, status);

                    CREATE TABLE IF NOT EXISTS resource_ownership (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        resource_type TEXT NOT NULL,
                        resource_key TEXT NOT NULL,
                        owner_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        created_at TEXT NOT NULL,
                        UNIQUE(resource_type, resource_key)
                    );
                    CREATE INDEX IF NOT EXISTS idx_ownership_owner ON resource_ownership(owner_user_id, resource_type);

                    CREATE TABLE IF NOT EXISTS cocreate_topics (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT NOT NULL,
                        category TEXT NOT NULL DEFAULT '现场拍摄',
                        summary TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT '收集中',
                        is_weekly_featured INTEGER NOT NULL DEFAULT 0,
                        archived INTEGER NOT NULL DEFAULT 0,
                        created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS cocreate_ideas (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        code TEXT NOT NULL UNIQUE,
                        author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        topic_id INTEGER REFERENCES cocreate_topics(id) ON DELETE SET NULL,
                        category TEXT NOT NULL DEFAULT '现场拍摄',
                        title TEXT NOT NULL,
                        body TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT '收集中',
                        is_public INTEGER NOT NULL DEFAULT 0,
                        public_summary_of INTEGER REFERENCES cocreate_ideas(id) ON DELETE SET NULL,
                        moderation_status TEXT NOT NULL DEFAULT 'approved',
                        team_reply TEXT NOT NULL DEFAULT '',
                        internal_note TEXT NOT NULL DEFAULT '',
                        related_idea_id INTEGER REFERENCES cocreate_ideas(id) ON DELETE SET NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_ideas_author ON cocreate_ideas(author_id);
                    CREATE INDEX IF NOT EXISTS idx_ideas_public ON cocreate_ideas(is_public, moderation_status);

                    CREATE TABLE IF NOT EXISTS cocreate_comments (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        idea_id INTEGER NOT NULL REFERENCES cocreate_ideas(id) ON DELETE CASCADE,
                        author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        body TEXT NOT NULL,
                        is_private INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_comments_idea ON cocreate_comments(idea_id);

                    CREATE TABLE IF NOT EXISTS cocreate_votes (
                        idea_id INTEGER NOT NULL REFERENCES cocreate_ideas(id) ON DELETE CASCADE,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        created_at TEXT NOT NULL,
                        PRIMARY KEY (idea_id, user_id)
                    );

                    CREATE TABLE IF NOT EXISTS cocreate_status_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        idea_id INTEGER NOT NULL REFERENCES cocreate_ideas(id) ON DELETE CASCADE,
                        operator_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        from_status TEXT NOT NULL,
                        to_status TEXT NOT NULL,
                        note TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS notifications (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        event_key TEXT NOT NULL,
                        kind TEXT NOT NULL DEFAULT 'system',
                        title TEXT NOT NULL,
                        body TEXT NOT NULL,
                        target_url TEXT NOT NULL DEFAULT '',
                        is_read INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        UNIQUE(user_id, event_key)
                    );
                    CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, is_read);

                    CREATE TABLE IF NOT EXISTS group_config (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        version INTEGER NOT NULL DEFAULT 1,
                        name TEXT NOT NULL DEFAULT 'FrameMind 创作者共创群',
                        image_filename TEXT NOT NULL DEFAULT '',
                        expires_at TEXT NOT NULL DEFAULT '',
                        mode TEXT NOT NULL DEFAULT 'open',
                        updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS group_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        group_version INTEGER NOT NULL,
                        event_type TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_group_events ON group_events(group_version, event_type, user_id);

                    CREATE TABLE IF NOT EXISTS audit_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        operator_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        operator_username TEXT NOT NULL DEFAULT '',
                        action TEXT NOT NULL,
                        target_type TEXT NOT NULL DEFAULT '',
                        target_id TEXT NOT NULL DEFAULT '',
                        before_json TEXT NOT NULL DEFAULT '{}',
                        after_json TEXT NOT NULL DEFAULT '{}',
                        reason TEXT NOT NULL DEFAULT '',
                        result TEXT NOT NULL DEFAULT 'ok',
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at DESC);

                    CREATE TABLE IF NOT EXISTS shooting_progress (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        project_id TEXT NOT NULL,
                        episode_file TEXT NOT NULL,
                        done_shots_json TEXT NOT NULL DEFAULT '{}',
                        retake_shots_json TEXT NOT NULL DEFAULT '{}',
                        current_shot_idx INTEGER NOT NULL DEFAULT 0,
                        view_mode TEXT NOT NULL DEFAULT 'one',
                        write_seq INTEGER NOT NULL DEFAULT 0,
                        updated_at TEXT NOT NULL,
                        UNIQUE(user_id, project_id, episode_file)
                    );
                    CREATE INDEX IF NOT EXISTS idx_shooting_progress_user_updated
                        ON shooting_progress(user_id, write_seq DESC, updated_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_shooting_progress_user_proj
                        ON shooting_progress(user_id, project_id, write_seq DESC, updated_at DESC);

                    CREATE TABLE IF NOT EXISTS ai_generation_tasks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL DEFAULT 0,
                        action TEXT NOT NULL,
                        project_id TEXT NOT NULL DEFAULT '',
                        client_task_id TEXT NOT NULL,
                        input_hash TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'running',
                        attempt_seq INTEGER NOT NULL DEFAULT 1,
                        result_json TEXT NOT NULL DEFAULT '{}',
                        updated_at TEXT NOT NULL,
                        UNIQUE(user_id, action, project_id, client_task_id)
                    );
                    """
                )
                # 兼容已存在的 shooting_progress 旧表：补充 write_seq 列
                sp_cols = {r[1] for r in conn.execute("PRAGMA table_info(shooting_progress)").fetchall()}
                if "write_seq" not in sp_cols:
                    conn.execute("ALTER TABLE shooting_progress ADD COLUMN write_seq INTEGER NOT NULL DEFAULT 0")
                ts = now_iso()
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    ("001_initial_user_and_cocreate", ts),
                )
                # 002 migration: add last_handled_comment_id to cocreate_ideas if missing
                cols = {r[1] for r in conn.execute("PRAGMA table_info(cocreate_ideas)").fetchall()}
                if "last_handled_comment_id" not in cols:
                    conn.execute(
                        "ALTER TABLE cocreate_ideas ADD COLUMN last_handled_comment_id INTEGER NOT NULL DEFAULT 0"
                    )
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    ("002_credit_reservations_and_handled_comment", ts),
                )
                # 003 migration: 双工作台模式偏好（'' | 'simple' | 'pro'）
                u_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
                if "workspace_mode" not in u_cols:
                    conn.execute(
                        "ALTER TABLE users ADD COLUMN workspace_mode TEXT NOT NULL DEFAULT ''"
                    )
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    ("003_dual_workspace_mode", ts),
                )
                for k, v in DEFAULT_CONFIG.items():
                    conn.execute(
                        "INSERT OR IGNORE INTO system_config (key, value, updated_at) VALUES (?, ?, ?)",
                        (k, v, ts),
                    )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO group_config (id, version, name, image_filename, expires_at, mode, updated_at)
                    VALUES (1, 1, 'FrameMind 创作者共创群', '', '', 'open', ?)
                    """,
                    (ts,),
                )
                # Seed one official weekly topic ONLY if topics table is completely empty
                topic_cnt = conn.execute("SELECT COUNT(*) FROM cocreate_topics").fetchone()[0]
                if topic_cnt == 0:
                    conn.execute(
                        """
                        INSERT INTO cocreate_topics (title, category, summary, status, is_weekly_featured, archived, created_at, updated_at)
                        VALUES (?, ?, ?, ?, 1, 0, ?, ?)
                        """,
                        (
                            "一部手机拍多人对话，你最想省掉哪一步？",
                            "现场拍摄",
                            "拍摄顺序、机位安排，还是演员对词？两三句话说说上次在哪儿拍、花了多久、最后怎么解决的，不用发完整剧本。",
                            "收集中",
                            ts,
                            ts,
                        ),
                    )
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # System Config
    # ------------------------------------------------------------------
    def get_config(self) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT key, value FROM system_config").fetchall()
                raw = {r["key"]: r["value"] for r in rows}
            finally:
                conn.close()
        return {
            "free_credits": int(os.environ.get("FRAMEMIND_FREE_CREDITS", raw.get("free_credits", "3"))),
            "gift_vip_days": int(os.environ.get("FRAMEMIND_GIFT_VIP_DAYS", raw.get("gift_vip_days", "7"))),
            "registration_enabled": raw.get("registration_enabled", "true").lower() == "true",
            "cocreate_enabled": raw.get("cocreate_enabled", "true").lower() == "true",
            "private_feedback_enabled": raw.get("private_feedback_enabled", "true").lower() == "true",
            "phase2_public_forum_enabled": (
                os.environ.get(
                    "FRAMEMIND_PHASE2_PUBLIC_FORUM",
                    raw.get("phase2_public_forum_enabled", "false"),
                ).lower()
                == "true"
            ),
            "qr_max_bytes": int(raw.get("qr_max_bytes", str(2 * 1024 * 1024))),
        }

    def update_config(self, updates: dict[str, Any], operator: dict[str, Any], reason: str = "") -> dict[str, Any]:
        int_bounds = {
            "free_credits": (0, 100),
            "gift_vip_days": (1, 365),
            "qr_max_bytes": (102400, 10 * 1024 * 1024),
        }
        bool_keys = {
            "registration_enabled",
            "cocreate_enabled",
            "private_feedback_enabled",
            "phase2_public_forum_enabled",
        }
        validated: dict[str, str] = {}
        for k, v in updates.items():
            if k in int_bounds:
                if isinstance(v, bool) or isinstance(v, float):
                    raise ValueError(f"配置项 {k} 必须为整数")
                try:
                    if isinstance(v, str) and not v.strip().lstrip("-").isdigit():
                        raise ValueError()
                    iv = int(v)
                except Exception:
                    raise ValueError(f"配置项 {k} 必须为合法整数")
                lo, hi = int_bounds[k]
                if iv < lo or iv > hi:
                    raise ValueError(f"配置项 {k} 必须在 {lo} 到 {hi} 之间")
                validated[k] = str(iv)
            elif k in bool_keys:
                if isinstance(v, bool):
                    validated[k] = "true" if v else "false"
                elif isinstance(v, str) and v.strip().lower() in ("true", "false"):
                    validated[k] = v.strip().lower()
                else:
                    raise ValueError(f"配置项 {k} 必须为布尔值")
            else:
                raise ValueError(f"不支持的配置项: {k}")

        before = self.get_config()
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                for k, val_str in validated.items():
                    conn.execute(
                        "INSERT INTO system_config (key, value, updated_at) VALUES (?, ?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                        (k, val_str, ts),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
        after = self.get_config()
        self.add_audit_log(
            operator_id=operator.get("id"),
            operator_username=operator.get("username", ""),
            action="update_system_config",
            target_type="system_config",
            target_id="global",
            before=before,
            after=after,
            reason=reason or "更新系统配置",
        )
        return after

    # ------------------------------------------------------------------
    # Users, Auth, Sessions & Recovery Codes
    # ------------------------------------------------------------------
    def _entitlement_summary(self, conn: sqlite3.Connection, user_id: int) -> dict[str, Any]:
        today = today_str()
        u_row = conn.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
        is_admin = bool(u_row and u_row["role"] == "admin")
        rows = conn.execute(
            "SELECT * FROM entitlements WHERE user_id = ? ORDER BY id ASC",
            (user_id,),
        ).fetchall()
        free_total = 0
        free_used = 0
        free_reserved = 0
        paid_vip_until = ""
        gift_vip_until = ""
        for r in rows:
            kind = r["kind"]
            if kind == "free_trial":
                free_total += int(r["total_credits"])
                free_used += int(r["used_credits"])
                free_reserved += int(r["reserved_credits"])
            elif kind == "paid_vip" and r["status"] == "active" and r["expires_at"] >= today:
                if r["expires_at"] > paid_vip_until:
                    paid_vip_until = r["expires_at"]
            elif kind == "gift_vip" and r["status"] == "active" and r["expires_at"] >= today:
                if r["expires_at"] > gift_vip_until:
                    gift_vip_until = r["expires_at"]

        free_remaining = max(0, free_total - free_used - free_reserved)
        is_paid_vip = bool(paid_vip_until)
        is_gift_vip = bool(gift_vip_until) and not is_paid_vip
        is_vip = is_paid_vip or is_gift_vip
        vip_until = paid_vip_until if is_paid_vip else gift_vip_until
        tier = "admin" if is_admin else ("paid_vip" if is_paid_vip else ("gift_vip" if is_gift_vip else "free"))
        return {
            "tier": tier,
            "is_unlimited": is_admin,
            "is_vip": is_vip,
            "is_paid_vip": is_paid_vip,
            "is_gift_vip": is_gift_vip,
            "vip_until": vip_until,
            "free_total": free_total,
            "free_used": free_used,
            "free_reserved": free_reserved,
            "free_remaining": free_remaining,
        }

    def _serialize_user(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        ent = self._entitlement_summary(conn, row["id"])
        rec = conn.execute(
            "SELECT saved_acknowledged FROM recovery_codes WHERE user_id = ? AND used_at = '' AND revoked_at = '' ORDER BY id DESC LIMIT 1",
            (row["id"],),
        ).fetchone()
        unread = conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
            (row["id"],),
        ).fetchone()[0]
        raw_mode = str(row["workspace_mode"] or "").strip().lower() if "workspace_mode" in row.keys() else ""
        is_admin = row["role"] == "admin" and row["status"] == "active"
        allowed_workspaces = ["simple", "pro"] if is_admin else ["simple"]
        if is_admin:
            default_workspace = raw_mode if raw_mode in ("simple", "pro") else "pro"
        else:
            default_workspace = "simple"
        return {
            "id": row["id"],
            "username": row["username"],
            "nickname": row["nickname"],
            "role": row["role"],
            "status": row["status"],
            "source": row["source"],
            "agreed_terms_version": row["agreed_terms_version"],
            "hide_workspace_invite": bool(row["hide_workspace_invite"]),
            "allow_interview_invite": bool(row["allow_interview_invite"]),
            "interview_invited_round": row["interview_invited_round"],
            "vip_intent": bool(row["vip_intent"]),
            "vip_intent_reason": row["vip_intent_reason"],
            "vip_intent_updated_at": row["vip_intent_updated_at"],
            "group_status": int(row["group_status"]),
            "group_joined_at": row["group_joined_at"],
            "recovery_saved": bool(rec["saved_acknowledged"]) if rec else False,
            "unread_notifications": int(unread),
            "entitlement": ent,
            "workspace_mode": raw_mode,
            "workspace_policy": {
                "allowed": allowed_workspaces,
                "preferred": raw_mode,
                "default": default_workspace,
                "can_use_pro": is_admin,
            },
            "created_at": row["created_at"],
            "last_login_at": row["last_login_at"],
        }

    def set_workspace_mode(self, user_id: int, mode: str) -> dict[str, Any]:
        """保存用户的工作台模式偏好（普通账号仅允许 simple，Admin 可切换 simple/pro）。"""
        m = (mode or "").strip().lower()
        if m not in ("simple", "pro"):
            raise ValueError("工作台模式仅支持 simple 或 pro")
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                if not row or row["status"] != "active":
                    raise PermissionError("账号不存在或已停用")
                if m == "pro" and row["role"] != "admin":
                    raise PermissionError("当前账号暂未开放专业工作台，请使用简约工作台")
                conn.execute(
                    "UPDATE users SET workspace_mode = ?, updated_at = ? WHERE id = ?",
                    (m, now_iso(), user_id),
                )
                conn.commit()
                updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                return self._serialize_user(conn, updated)
            finally:
                conn.close()

    def register_user(
        self,
        username: str,
        password: str,
        nickname: str = "",
        agreed_terms: bool = False,
        source: str = "首页自助注册",
        role: str = "user",
    ) -> tuple[dict[str, Any], str, str]:
        """Register a user atomically with initial free credits, session token & one-time recovery code.
        Note: Public registration MUST always pass role='user'. Only trusted CLI passes role='admin'.
        """
        cfg = self.get_config()
        if role == "user" and not cfg["registration_enabled"]:
            raise PermissionError("当前暂未开放新用户注册")
        uname = validate_username(username)
        validate_password(password)
        if role == "user" and not agreed_terms:
            raise ValueError("请先阅读并勾选使用与隐私说明")
        nick = (nickname or "").strip()[:24] or uname
        pw_hash = hash_password(password)
        raw_recovery = generate_recovery_code()
        raw_session = secrets.token_urlsafe(32)
        ts = now_iso()
        exp = (datetime.now(BIZ_TZ) + timedelta(days=14)).isoformat(timespec="seconds")
        free_credits = max(0, int(cfg["free_credits"]))

        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                exists = conn.execute("SELECT id FROM users WHERE username = ?", (uname,)).fetchone()
                if exists:
                    conn.execute("ROLLBACK")
                    raise ValueError("该用户名不可用，请更换一个或直接登录")
                cur = conn.execute(
                    """
                    INSERT INTO users (
                        username, nickname, password_hash, role, status, source,
                        agreed_terms_version, agreed_at, created_at, updated_at, last_login_at
                    ) VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uname,
                        nick,
                        pw_hash,
                        "admin" if role == "admin" else "user",
                        source,
                        CURRENT_TERMS_VERSION,
                        ts,
                        ts,
                        ts,
                        ts,
                    ),
                )
                uid = int(cur.lastrowid)
                # One-time initial free trial entitlement
                conn.execute(
                    """
                    INSERT INTO entitlements (
                        user_id, kind, total_credits, used_credits, reserved_credits,
                        starts_at, expires_at, status, note, created_at, updated_at
                    ) VALUES (?, 'free_trial', ?, 0, 0, ?, '', 'active', '新用户首次注册发放', ?, ?)
                    """,
                    (uid, free_credits, today_str(), ts, ts),
                )
                conn.execute(
                    """
                    INSERT INTO credit_ledger (user_id, task_key, action, delta, balance_after, reason, created_at)
                    VALUES (?, ?, 'grant', ?, ?, '新用户注册初始体验额度', ?)
                    """,
                    (uid, f"signup_grant:{uid}", free_credits, free_credits, ts),
                )
                # One-time recovery code (store hash only)
                conn.execute(
                    """
                    INSERT INTO recovery_codes (user_id, code_hash, saved_acknowledged, created_at)
                    VALUES (?, ?, 0, ?)
                    """,
                    (uid, sha256_hex(raw_recovery), ts),
                )
                # Initial session
                conn.execute(
                    """
                    INSERT INTO user_sessions (user_id, token_hash, created_at, expires_at, last_seen_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (uid, sha256_hex(raw_session), ts, exp, ts),
                )
                conn.execute("COMMIT")
                row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
                user_dict = self._serialize_user(conn, row)
                return user_dict, raw_session, raw_recovery
            except sqlite3.IntegrityError:
                conn.execute("ROLLBACK")
                raise ValueError("该用户名不可用，请更换一个或直接登录")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def login_user(self, username: str, password: str) -> tuple[dict[str, Any], str]:
        uname = normalize_username(username)
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
                if not row or not verify_password(password, row["password_hash"]):
                    raise ValueError("用户名或密码错误")
                if row["status"] != "active":
                    raise PermissionError("该账号已被停用，请联系管理员")
                raw_session = secrets.token_urlsafe(32)
                ts = now_iso()
                exp = (datetime.now(BIZ_TZ) + timedelta(days=14)).isoformat(timespec="seconds")
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "INSERT INTO user_sessions (user_id, token_hash, created_at, expires_at, last_seen_at) VALUES (?, ?, ?, ?, ?)",
                    (row["id"], sha256_hex(raw_session), ts, exp, ts),
                )
                conn.execute("UPDATE users SET last_login_at = ?, updated_at = ? WHERE id = ?", (ts, ts, row["id"]))
                conn.execute("COMMIT")
                row = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
                return self._serialize_user(conn, row), raw_session
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def get_user_by_session(self, raw_token: str) -> dict[str, Any] | None:
        if not raw_token:
            return None
        th = sha256_hex(raw_token)
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                s = conn.execute(
                    "SELECT * FROM user_sessions WHERE token_hash = ? AND revoked_at = '' AND expires_at > ?",
                    (th, ts),
                ).fetchone()
                if not s:
                    return None
                u = conn.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone()
                if not u or u["status"] != "active":
                    return None
                return self._serialize_user(conn, u)
            finally:
                conn.close()

    def logout_session(self, raw_token: str) -> None:
        if not raw_token:
            return
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE user_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at = ''",
                    (now_iso(), sha256_hex(raw_token)),
                )
            finally:
                conn.close()

    def recover_password(self, username: str, recovery_code: str, new_password: str) -> str:
        """Reset password using one-time recovery code. Revokes all sessions & old code, returns new recovery code."""
        uname = normalize_username(username)
        code_clean = (recovery_code or "").strip().upper()
        validate_password(new_password)
        new_pw_hash = hash_password(new_password)
        new_code = generate_recovery_code()
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                u = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
                if not u:
                    conn.execute("ROLLBACK")
                    raise ValueError("验证未通过，请核对用户名和恢复码")
                if u["status"] != "active":
                    conn.execute("ROLLBACK")
                    raise PermissionError("该账号已被停用，无法通过找回密码恢复访问")
                rc = conn.execute(
                    "SELECT id FROM recovery_codes WHERE user_id = ? AND code_hash = ? AND used_at = '' AND revoked_at = ''",
                    (u["id"], sha256_hex(code_clean)),
                ).fetchone()
                if not rc:
                    conn.execute("ROLLBACK")
                    raise ValueError("验证未通过，请核对用户名和恢复码")
                # Mark old code used (single-use)
                conn.execute("UPDATE recovery_codes SET used_at = ? WHERE id = ?", (ts, rc["id"]))
                # Revoke any other active codes
                conn.execute(
                    "UPDATE recovery_codes SET revoked_at = ? WHERE user_id = ? AND used_at = '' AND revoked_at = ''",
                    (ts, u["id"]),
                )
                # Update password & revoke ALL existing sessions
                conn.execute(
                    "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                    (new_pw_hash, ts, u["id"]),
                )
                conn.execute(
                    "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at = ''",
                    (ts, u["id"]),
                )
                # Issue new one-time recovery code
                conn.execute(
                    "INSERT INTO recovery_codes (user_id, code_hash, saved_acknowledged, created_at) VALUES (?, ?, 0, ?)",
                    (u["id"], sha256_hex(new_code), ts),
                )
                conn.execute("COMMIT")
                return new_code
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def rotate_recovery_code(self, user_id: int, current_password: str) -> str:
        new_code = generate_recovery_code()
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                u = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                if not u or u["status"] != "active":
                    conn.execute("ROLLBACK")
                    raise PermissionError("账号不可用")
                if not verify_password(current_password, u["password_hash"]):
                    conn.execute("ROLLBACK")
                    raise ValueError("当前密码验证失败")
                conn.execute(
                    "UPDATE recovery_codes SET revoked_at = ? WHERE user_id = ? AND used_at = '' AND revoked_at = ''",
                    (ts, user_id),
                )
                conn.execute(
                    "INSERT INTO recovery_codes (user_id, code_hash, saved_acknowledged, created_at) VALUES (?, ?, 0, ?)",
                    (user_id, sha256_hex(new_code), ts),
                )
                conn.execute("COMMIT")
                return new_code
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def acknowledge_recovery_saved(self, user_id: int) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE recovery_codes SET saved_acknowledged = 1 WHERE user_id = ? AND used_at = '' AND revoked_at = ''",
                    (user_id,),
                )
            finally:
                conn.close()

    def update_user_profile(
        self,
        user_id: int,
        nickname: str | None = None,
        hide_workspace_invite: bool | None = None,
        allow_interview_invite: bool | None = None,
    ) -> dict[str, Any]:
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                sets = ["updated_at = ?"]
                vals: list[Any] = [ts]
                if nickname is not None:
                    nick = nickname.strip()[:24]
                    if not nick:
                        raise ValueError("昵称不能为空")
                    sets.append("nickname = ?")
                    vals.append(nick)
                if hide_workspace_invite is not None:
                    sets.append("hide_workspace_invite = ?")
                    vals.append(1 if hide_workspace_invite else 0)
                if allow_interview_invite is not None:
                    sets.append("allow_interview_invite = ?")
                    vals.append(1 if allow_interview_invite else 0)
                vals.append(user_id)
                conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", vals)
                row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                return self._serialize_user(conn, row)
            finally:
                conn.close()

    def set_vip_intent(self, user_id: int, intent: bool, reason: str = "") -> dict[str, Any]:
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE users SET vip_intent = ?, vip_intent_reason = ?, vip_intent_updated_at = ?, updated_at = ? WHERE id = ?",
                    (1 if intent else 0, (reason or "").strip()[:100] if intent else "", ts, ts, user_id),
                )
                row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                return self._serialize_user(conn, row)
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Transactional Credit Reservation / Settlement / Release
    # ------------------------------------------------------------------
    def reserve_credit(self, user_id: int, task_key: str, reason: str = "创作生成") -> dict[str, Any]:
        """Atomically reserve 1 credit bound to (user_id, task_key, entitlement_id).
        Active VIP / Admin users record a non-deducting reservation for accurate activation tracking.
        """
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                u = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                if not u or u["status"] != "active":
                    conn.execute("ROLLBACK")
                    raise PermissionError("账号不可用")
                ent = self._entitlement_summary(conn, user_id)
                existing = conn.execute(
                    "SELECT * FROM credit_reservations WHERE user_id = ? AND task_key = ?",
                    (user_id, task_key),
                ).fetchone()
                if existing:
                    conn.execute("COMMIT")
                    return {
                        "reserved": existing["status"] == "reserved",
                        "idempotent": True,
                        "status": existing["status"],
                        "entitlement": ent,
                    }
                if u["role"] == "admin" or ent.get("is_unlimited") or ent["is_vip"]:
                    tier = "admin" if (u["role"] == "admin" or ent.get("is_unlimited")) else ent["tier"]
                    conn.execute(
                        "INSERT INTO credit_reservations (user_id, task_key, entitlement_id, tier, status, reason, created_at, updated_at) "
                        "VALUES (?, ?, NULL, ?, 'reserved', ?, ?, ?)",
                        (user_id, task_key, tier, reason, ts, ts),
                    )
                    conn.execute("COMMIT")
                    return {"reserved": False, "vip": ent["is_vip"], "unlimited": tier == "admin", "entitlement": ent}
                if ent["free_remaining"] < 1:
                    conn.execute("ROLLBACK")
                    raise PermissionError("免费体验次数已用完，仍可查看历史结果或在共创空间反馈需求")
                row = conn.execute(
                    "SELECT * FROM entitlements WHERE user_id = ? AND kind = 'free_trial' AND status = 'active' "
                    "AND (total_credits - used_credits - reserved_credits) >= 1 ORDER BY id ASC LIMIT 1",
                    (user_id,),
                ).fetchone()
                if not row:
                    conn.execute("ROLLBACK")
                    raise PermissionError("免费体验次数不足")
                conn.execute(
                    "UPDATE entitlements SET reserved_credits = reserved_credits + 1, updated_at = ? WHERE id = ?",
                    (ts, row["id"]),
                )
                conn.execute(
                    "INSERT INTO credit_reservations (user_id, task_key, entitlement_id, tier, status, reason, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'free', 'reserved', ?, ?, ?)",
                    (user_id, task_key, row["id"], reason, ts, ts),
                )
                new_ent = self._entitlement_summary(conn, user_id)
                conn.execute(
                    "INSERT INTO credit_ledger (user_id, task_key, action, delta, balance_after, reason, created_at) "
                    "VALUES (?, ?, 'reserve', -1, ?, ?, ?)",
                    (user_id, f"u{user_id}:reserve:{task_key}", new_ent["free_remaining"], reason, ts),
                )
                conn.execute("COMMIT")
                return {"reserved": True, "vip": False, "entitlement": new_ent}
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def settle_credit(self, user_id: int, task_key: str, reason: str = "生成完成结算") -> dict[str, Any]:
        """One-way state transition: reserved -> settled on the exact bound entitlement_id.
        Late settle callbacks for already-released tasks are safely ignored (no-op).
        """
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                resv = conn.execute(
                    "SELECT * FROM credit_reservations WHERE user_id = ? AND task_key = ?",
                    (user_id, task_key),
                ).fetchone()
                if not resv:
                    ent = self._entitlement_summary(conn, user_id)
                    conn.execute("COMMIT")
                    return {"settled": False, "entitlement": ent}
                if resv["status"] != "reserved":
                    ent = self._entitlement_summary(conn, user_id)
                    conn.execute("COMMIT")
                    return {"settled": resv["status"] == "settled", "idempotent": True, "status": resv["status"], "entitlement": ent}
                conn.execute(
                    "UPDATE credit_reservations SET status = 'settled', updated_at = ? WHERE id = ?",
                    (ts, resv["id"]),
                )
                if resv["entitlement_id"] is not None:
                    conn.execute(
                        "UPDATE entitlements SET reserved_credits = MAX(0, reserved_credits - 1), used_credits = used_credits + 1, updated_at = ? "
                        "WHERE id = ? AND reserved_credits >= 1",
                        (ts, resv["entitlement_id"]),
                    )
                ent = self._entitlement_summary(conn, user_id)
                conn.execute(
                    "INSERT INTO credit_ledger (user_id, task_key, action, delta, balance_after, reason, created_at) "
                    "VALUES (?, ?, 'settle', 0, ?, ?, ?)",
                    (user_id, f"u{user_id}:settle:{task_key}", ent["free_remaining"], reason, ts),
                )
                conn.execute("COMMIT")
                return {"settled": True, "entitlement": ent}
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def release_credit(self, user_id: int, task_key: str, reason: str = "任务失败或取消退回") -> dict[str, Any]:
        """One-way state transition: reserved -> released on the exact bound entitlement_id."""
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                resv = conn.execute(
                    "SELECT * FROM credit_reservations WHERE user_id = ? AND task_key = ?",
                    (user_id, task_key),
                ).fetchone()
                if not resv:
                    ent = self._entitlement_summary(conn, user_id)
                    conn.execute("COMMIT")
                    return {"released": False, "entitlement": ent}
                if resv["status"] != "reserved":
                    ent = self._entitlement_summary(conn, user_id)
                    conn.execute("COMMIT")
                    return {
                        "released": resv["status"] == "released",
                        "already_settled": resv["status"] == "settled",
                        "idempotent": True,
                        "entitlement": ent,
                    }
                conn.execute(
                    "UPDATE credit_reservations SET status = 'released', updated_at = ? WHERE id = ?",
                    (ts, resv["id"]),
                )
                if resv["entitlement_id"] is not None:
                    conn.execute(
                        "UPDATE entitlements SET reserved_credits = MAX(0, reserved_credits - 1), updated_at = ? "
                        "WHERE id = ? AND reserved_credits >= 1",
                        (ts, resv["entitlement_id"]),
                    )
                ent = self._entitlement_summary(conn, user_id)
                conn.execute(
                    "INSERT INTO credit_ledger (user_id, task_key, action, delta, balance_after, reason, created_at) "
                    "VALUES (?, ?, 'release', 1, ?, ?, ?)",
                    (user_id, f"u{user_id}:release:{task_key}", ent["free_remaining"], reason, ts),
                )
                conn.execute("COMMIT")
                return {"released": True, "entitlement": ent}
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Resource Ownership & Isolation
    # ------------------------------------------------------------------
    def claim_resource(self, resource_type: str, resource_key: str, owner_user_id: int) -> None:
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                existing = conn.execute(
                    "SELECT owner_user_id FROM resource_ownership WHERE resource_type = ? AND resource_key = ?",
                    (resource_type, resource_key),
                ).fetchone()
                if existing:
                    if existing["owner_user_id"] != owner_user_id:
                        conn.execute("ROLLBACK")
                        raise PermissionError("资源归属冲突：该资源已归属其他用户")
                    conn.execute("COMMIT")
                    return
                conn.execute(
                    "INSERT INTO resource_ownership (resource_type, resource_key, owner_user_id, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (resource_type, resource_key, owner_user_id, ts),
                )
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def get_resource_owner(self, resource_type: str, resource_key: str) -> int | None:
        with self._lock:
            conn = self._connect()
            try:
                r = conn.execute(
                    "SELECT owner_user_id FROM resource_ownership WHERE resource_type = ? AND resource_key = ?",
                    (resource_type, resource_key),
                ).fetchone()
                return int(r["owner_user_id"]) if (r and r["owner_user_id"] is not None) else None
            finally:
                conn.close()

    def list_owned_keys(self, resource_type: str, owner_user_id: int) -> set[str]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT resource_key FROM resource_ownership WHERE resource_type = ? AND owner_user_id = ?",
                    (resource_type, owner_user_id),
                ).fetchall()
                return {r["resource_key"] for r in rows}
            finally:
                conn.close()

    def can_access_resource(self, resource_type: str, resource_key: str, user_id: int) -> bool:
        owner = self.get_resource_owner(resource_type, resource_key)
        return owner is not None and owner == user_id

    # ------------------------------------------------------------------
    # Notifications & Audit Logs
    # ------------------------------------------------------------------
    def add_notification(
        self,
        user_id: int,
        event_key: str,
        title: str,
        body: str,
        kind: str = "system",
        target_url: str = "",
    ) -> bool:
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO notifications (user_id, event_key, kind, title, body, target_url, is_read, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (user_id, event_key, kind, title, body, target_url, ts),
                )
                return cur.rowcount > 0
            finally:
                conn.close()

    def list_notifications(self, user_id: int, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                    (user_id, limit),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def mark_notifications_read(self, user_id: int, notif_id: int | None = None) -> None:
        with self._lock:
            conn = self._connect()
            try:
                if notif_id is not None:
                    conn.execute(
                        "UPDATE notifications SET is_read = 1 WHERE user_id = ? AND id = ?",
                        (user_id, notif_id),
                    )
                else:
                    conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user_id,))
            finally:
                conn.close()

    def add_audit_log(
        self,
        operator_id: int | None,
        operator_username: str,
        action: str,
        target_type: str,
        target_id: str,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        reason: str = "",
        result: str = "ok",
    ) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO audit_logs (
                        operator_id, operator_username, action, target_type, target_id,
                        before_json, after_json, reason, result, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        operator_id,
                        operator_username,
                        action,
                        target_type,
                        str(target_id),
                        json.dumps(before or {}, ensure_ascii=False),
                        json.dumps(after or {}, ensure_ascii=False),
                        reason,
                        result,
                        now_iso(),
                    ),
                )
            finally:
                conn.close()

    def list_audit_logs(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Co-Create: Topics, Ideas, Comments, Votes & Group QR
    # ------------------------------------------------------------------
    def list_topics(self, include_archived: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                q = "SELECT * FROM cocreate_topics"
                if not include_archived:
                    q += " WHERE archived = 0"
                q += " ORDER BY is_weekly_featured DESC, id DESC"
                return [dict(r) for r in conn.execute(q).fetchall()]
            finally:
                conn.close()

    def create_topic(
        self,
        title: str,
        category: str,
        summary: str,
        status: str,
        is_weekly_featured: bool,
        operator: dict[str, Any],
    ) -> dict[str, Any]:
        t = (title or "").strip()[:60]
        if not t:
            raise ValueError("议题标题不能为空")
        if category not in IDEA_CATEGORIES:
            category = "其他"
        if status not in IDEA_STATUSES:
            status = "收集中"
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                if is_weekly_featured:
                    conn.execute("UPDATE cocreate_topics SET is_weekly_featured = 0")
                cur = conn.execute(
                    """
                    INSERT INTO cocreate_topics (title, category, summary, status, is_weekly_featured, archived, created_by, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
                    """,
                    (t, category, (summary or "").strip()[:400], status, 1 if is_weekly_featured else 0, operator["id"], ts, ts),
                )
                tid = int(cur.lastrowid)
                conn.execute("COMMIT")
                row = conn.execute("SELECT * FROM cocreate_topics WHERE id = ?", (tid,)).fetchone()
                out = dict(row)
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
        self.add_audit_log(
            operator["id"], operator["username"], "create_topic", "topic", str(tid), {}, {"title": t, "status": status}, "创建团队议题"
        )
        return out

    def update_topic(self, topic_id: int, updates: dict[str, Any], operator: dict[str, Any]) -> dict[str, Any]:
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                old = conn.execute("SELECT * FROM cocreate_topics WHERE id = ?", (topic_id,)).fetchone()
                if not old:
                    conn.execute("ROLLBACK")
                    raise KeyError("议题不存在")
                if updates.get("is_weekly_featured"):
                    conn.execute("UPDATE cocreate_topics SET is_weekly_featured = 0")
                title = (updates.get("title") if updates.get("title") is not None else old["title"]).strip()[:60]
                category = updates.get("category") or old["category"]
                summary = (updates.get("summary") if updates.get("summary") is not None else old["summary"]).strip()[:400]
                status = updates.get("status") or old["status"]
                featured = 1 if (updates.get("is_weekly_featured") if "is_weekly_featured" in updates else old["is_weekly_featured"]) else 0
                archived = 1 if (updates.get("archived") if "archived" in updates else old["archived"]) else 0
                conn.execute(
                    """
                    UPDATE cocreate_topics SET title=?, category=?, summary=?, status=?, is_weekly_featured=?, archived=?, updated_at=?
                    WHERE id=?
                    """,
                    (title, category, summary, status, featured, archived, ts, topic_id),
                )
                conn.execute("COMMIT")
                row = dict(conn.execute("SELECT * FROM cocreate_topics WHERE id = ?", (topic_id,)).fetchone())
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
        self.add_audit_log(
            operator["id"], operator["username"], "update_topic", "topic", str(topic_id), {"status": old["status"]}, {"status": status, "archived": archived}, "更新团队议题"
        )
        return row

    def create_idea(
        self,
        author_id: int,
        title: str,
        body: str,
        category: str = "现场拍摄",
        topic_id: int | None = None,
        is_public: bool = False,
    ) -> dict[str, Any]:
        t = (title or "").strip()
        b = (body or "").strip()
        if not t or len(t) > 48:
            raise ValueError("标题必填且不超过 48 字")
        if not b or len(b) > 600:
            raise ValueError("内容必填且不超过 600 字")
        if category not in IDEA_CATEGORIES:
            category = "其他"
        cfg = self.get_config()
        if is_public and not cfg["phase2_public_forum_enabled"]:
            is_public = False
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                next_num = (conn.execute("SELECT COALESCE(MAX(id), 0) FROM cocreate_ideas").fetchone()[0] or 0) + 1
                code = f"FM-IDEA-{next_num:04d}"
                # P1-03: 公开内容统一先审后发，直接创建公开建议时进入 pending 待审核状态
                mod_status = "pending" if is_public else "approved"
                cur = conn.execute(
                    """
                    INSERT INTO cocreate_ideas (
                        code, author_id, topic_id, category, title, body, status,
                        is_public, moderation_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, '收集中', ?, ?, ?, ?)
                    """,
                    (code, author_id, topic_id, category, t, b, 1 if is_public else 0, mod_status, ts, ts),
                )
                iid = int(cur.lastrowid)
                conn.execute("COMMIT")
                return self.get_idea(iid, viewer_id=author_id, is_admin=False)
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def _hydrate_idea(self, conn: sqlite3.Connection, row: sqlite3.Row, viewer_id: int, is_admin: bool) -> dict[str, Any]:
        author = conn.execute("SELECT id, username, nickname FROM users WHERE id = ?", (row["author_id"],)).fetchone()
        votes_cnt = conn.execute("SELECT COUNT(*) FROM cocreate_votes WHERE idea_id = ?", (row["id"],)).fetchone()[0]
        voted_by_me = bool(
            conn.execute("SELECT 1 FROM cocreate_votes WHERE idea_id = ? AND user_id = ?", (row["id"], viewer_id)).fetchone()
        )
        comments_q = "SELECT c.*, u.nickname AS author_nickname FROM cocreate_comments c JOIN users u ON u.id = c.author_id WHERE c.idea_id = ?"
        params: list[Any] = [row["id"]]
        if not is_admin and row["author_id"] != viewer_id:
            comments_q += " AND c.is_private = 0"
        comments_q += " ORDER BY c.id ASC"
        comments = [dict(r) for r in conn.execute(comments_q, params).fetchall()]
        history = [
            dict(r)
            for r in conn.execute(
                "SELECT from_status, to_status, note, created_at FROM cocreate_status_history WHERE idea_id = ? ORDER BY id DESC",
                (row["id"],),
            ).fetchall()
        ]
        out: dict[str, Any] = {
            "id": row["id"],
            "code": row["code"],
            "author_id": row["author_id"],
            "author_nickname": author["nickname"] if author else "创作者",
            "topic_id": row["topic_id"],
            "category": row["category"],
            "title": row["title"],
            "body": row["body"],
            "status": row["status"],
            "is_public": bool(row["is_public"]),
            "public_summary_of": row["public_summary_of"],
            "moderation_status": row["moderation_status"],
            "team_reply": row["team_reply"],
            "related_idea_id": row["related_idea_id"],
            "votes_count": int(votes_cnt),
            "voted_by_me": voted_by_me,
            "comments": comments,
            "history": history,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        if is_admin:
            out["internal_note"] = row["internal_note"]
            out["author_username"] = author["username"] if author else ""
        return out

    def get_idea(self, idea_id: int, viewer_id: int, is_admin: bool = False) -> dict[str, Any]:
        cfg = self.get_config()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM cocreate_ideas WHERE id = ?", (idea_id,)).fetchone()
                if not row:
                    raise KeyError("需求不存在")
                if not is_admin:
                    if row["author_id"] != viewer_id:
                        if not (cfg["phase2_public_forum_enabled"] and row["is_public"] and row["moderation_status"] == "approved"):
                            raise PermissionError("无权查看该私密需求")
                return self._hydrate_idea(conn, row, viewer_id, is_admin)
            finally:
                conn.close()

    def list_my_ideas(self, user_id: int) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM cocreate_ideas WHERE author_id = ? AND public_summary_of IS NULL ORDER BY id DESC",
                    (user_id,),
                ).fetchall()
                return [self._hydrate_idea(conn, r, user_id, False) for r in rows]
            finally:
                conn.close()

    def list_public_ideas(self, viewer_id: int, tab: str = "hot") -> list[dict[str, Any]]:
        cfg = self.get_config()
        if not cfg["phase2_public_forum_enabled"]:
            raise PermissionError("公开讨论功能暂未开放")
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM cocreate_ideas WHERE is_public = 1 AND moderation_status = 'approved' ORDER BY id DESC"
                ).fetchall()
                items = [self._hydrate_idea(conn, r, viewer_id, False) for r in rows]
                if tab == "mine":
                    items = [
                        it
                        for it in items
                        if it["author_id"] == viewer_id
                        or it["voted_by_me"]
                        or any(c["author_id"] == viewer_id for c in it["comments"])
                    ]
                elif tab == "progress":
                    items = [it for it in items if it["status"] in ("已采纳", "开发中", "已上线")]
                else:
                    items.sort(key=lambda x: (x["votes_count"], x["id"]), reverse=True)
                return items
            finally:
                conn.close()

    def add_comment(self, idea_id: int, author_id: int, body: str, is_admin: bool = False) -> dict[str, Any]:
        text = (body or "").strip()
        if not text or len(text) > 300:
            raise ValueError("补充内容必填且不超过 300 字")
        idea = self.get_idea(idea_id, viewer_id=author_id, is_admin=is_admin)
        is_private = 0 if idea["is_public"] else 1
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO cocreate_comments (idea_id, author_id, body, is_private, created_at) VALUES (?, ?, ?, ?, ?)",
                    (idea_id, author_id, text, is_private, ts),
                )
            finally:
                conn.close()
        return self.get_idea(idea_id, viewer_id=author_id, is_admin=is_admin)

    def publish_public_summary(self, private_idea_id: int, author_id: int, summary_title: str, summary_body: str) -> dict[str, Any]:
        """Phase 2: Create a separate sanitized public summary copy without leaking private comments/replies."""
        cfg = self.get_config()
        if not cfg["phase2_public_forum_enabled"]:
            raise PermissionError("公开讨论功能暂未开放")
        t = (summary_title or "").strip()
        b = (summary_body or "").strip()
        if not t or len(t) > 48 or not b or len(b) > 600:
            raise ValueError("公开摘要标题不超过 48 字、正文不超过 600 字")
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                orig = conn.execute("SELECT * FROM cocreate_ideas WHERE id = ?", (private_idea_id,)).fetchone()
                if not orig or orig["author_id"] != author_id:
                    raise PermissionError("只能公开自己的建议摘要")
                next_num = (conn.execute("SELECT COALESCE(MAX(id), 0) FROM cocreate_ideas").fetchone()[0] or 0) + 1
                code = f"FM-PUB-{next_num:04d}"
                cur = conn.execute(
                    """
                    INSERT INTO cocreate_ideas (
                        code, author_id, topic_id, category, title, body, status,
                        is_public, public_summary_of, moderation_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 'pending', ?, ?)
                    """,
                    (code, author_id, orig["topic_id"], orig["category"], t, b, orig["status"], orig["id"], ts, ts),
                )
                return self.get_idea(int(cur.lastrowid), viewer_id=author_id, is_admin=False)
            finally:
                conn.close()

    def withdraw_public_idea(self, idea_id: int, author_id: int) -> None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM cocreate_ideas WHERE id = ?", (idea_id,)).fetchone()
                if not row or row["author_id"] != author_id:
                    raise PermissionError("只能撤回自己公开的内容")
                conn.execute(
                    "UPDATE cocreate_ideas SET is_public = 0, moderation_status = 'hidden', updated_at = ? WHERE id = ?",
                    (now_iso(), idea_id),
                )
            finally:
                conn.close()

    def toggle_vote(self, idea_id: int, user_id: int) -> dict[str, Any]:
        cfg = self.get_config()
        if not cfg["phase2_public_forum_enabled"]:
            raise PermissionError("公开讨论功能暂未开放")
        idea = self.get_idea(idea_id, viewer_id=user_id, is_admin=False)
        if not idea["is_public"]:
            raise PermissionError("私密需求不支持公开投票")
        with self._lock:
            conn = self._connect()
            try:
                exists = conn.execute(
                    "SELECT 1 FROM cocreate_votes WHERE idea_id = ? AND user_id = ?", (idea_id, user_id)
                ).fetchone()
                if exists:
                    conn.execute("DELETE FROM cocreate_votes WHERE idea_id = ? AND user_id = ?", (idea_id, user_id))
                else:
                    conn.execute(
                        "INSERT INTO cocreate_votes (idea_id, user_id, created_at) VALUES (?, ?, ?)",
                        (idea_id, user_id, now_iso()),
                    )
            finally:
                conn.close()
        return self.get_idea(idea_id, viewer_id=user_id, is_admin=False)

    # ------------------------------------------------------------------
    # Group QR Management
    # ------------------------------------------------------------------
    def get_group_config(self) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM group_config WHERE id = 1").fetchone()
                g = dict(row)
                updater = None
                if g.get("updated_by"):
                    u = conn.execute("SELECT nickname, username FROM users WHERE id = ?", (g["updated_by"],)).fetchone()
                    if u:
                        updater = u["nickname"] or u["username"]
                img_path = (self.qr_dir / g["image_filename"]).resolve() if g["image_filename"] else None
                has_img = bool(img_path and img_path.is_file() and img_path.is_relative_to(self.qr_dir))
                today = today_str()
                if g["mode"] == "paused":
                    status_label = "邀请已暂停"
                    available = False
                elif g["mode"] == "full":
                    status_label = "群已满员"
                    available = False
                elif not has_img:
                    status_label = "暂未配置"
                    available = False
                elif not g["expires_at"] or g["expires_at"] < today:
                    status_label = "群码已过期"
                    available = False
                else:
                    status_label = "可用"
                    available = True
                reports_cnt = conn.execute(
                    "SELECT COUNT(DISTINCT user_id) FROM group_events WHERE group_version = ? AND event_type = 'qr_invalid_report'",
                    (g["version"],),
                ).fetchone()[0]
                viewed_cnt = conn.execute(
                    "SELECT COUNT(DISTINCT user_id) FROM group_events WHERE event_type = 'qr_viewed'"
                ).fetchone()[0]
                joined_cnt = conn.execute("SELECT COUNT(*) FROM users WHERE group_status = 2").fetchone()[0]
                return {
                    "version": g["version"],
                    "name": g["name"],
                    "expires_at": g["expires_at"],
                    "mode": g["mode"],
                    "available": available,
                    "status_label": status_label,
                    "has_image": has_img,
                    "image_filename": g["image_filename"] if has_img else "",
                    "updated_by_name": updater or "系统",
                    "updated_at": g["updated_at"],
                    "invalid_reports_count": int(reports_cnt),
                    "viewed_users_count": int(viewed_cnt),
                    "self_reported_joined_count": int(joined_cnt),
                }
            finally:
                conn.close()

    def approve_public_idea(self, idea_id: int, operator: dict[str, Any], status: str = "approved") -> dict[str, Any]:
        if status not in ("approved", "pending", "hidden"):
            raise ValueError("无效的审核状态")
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE cocreate_ideas SET moderation_status = ?, updated_at = ? WHERE id = ?",
                    (status, now_iso(), idea_id),
                )
            finally:
                conn.close()
        self.add_audit_log(
            operator["id"], operator["username"], "moderate_idea", "idea", str(idea_id), {}, {"moderation_status": status}, "审核公开摘要"
        )
        return self.get_idea(idea_id, viewer_id=operator["id"], is_admin=True)

    def record_group_event(self, user_id: int, event_type: str, group_version: int | None = None) -> dict[str, Any]:
        g = self.get_group_config()
        target_version = int(group_version) if group_version is not None else int(g["version"])
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                if event_type == "qr_invalid_report":
                    exists = conn.execute(
                        "SELECT 1 FROM group_events WHERE user_id = ? AND group_version = ? AND event_type = 'qr_invalid_report'",
                        (user_id, target_version),
                    ).fetchone()
                    if exists:
                        return {"ok": True, "duplicate": True, "group_version": target_version}
                conn.execute(
                    "INSERT INTO group_events (user_id, group_version, event_type, created_at) VALUES (?, ?, ?, ?)",
                    (user_id, target_version, event_type, ts),
                )
                if event_type == "qr_viewed":
                    conn.execute(
                        "UPDATE users SET group_status = MAX(group_status, 1), updated_at = ? WHERE id = ?",
                        (ts, user_id),
                    )
                elif event_type == "joined_marked":
                    conn.execute(
                        "UPDATE users SET group_status = 2, group_joined_at = ?, updated_at = ? WHERE id = ?",
                        (ts, ts, user_id),
                    )
                elif event_type == "joined_revoked":
                    conn.execute(
                        "UPDATE users SET group_status = 1, group_joined_at = '', updated_at = ? WHERE id = ?",
                        (ts, user_id),
                    )
                return {"ok": True, "duplicate": False, "group_version": target_version}
            finally:
                conn.close()

    def update_group_config(
        self,
        name: str,
        expires_at: str,
        mode: str,
        operator: dict[str, Any],
        new_image_filename: str | None = None,
        clear_image: bool = False,
    ) -> dict[str, Any]:
        before = self.get_group_config()
        if mode not in ("open", "paused", "full"):
            raise ValueError("无效的群状态")
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                old = conn.execute("SELECT * FROM group_config WHERE id = 1").fetchone()
                ver = int(old["version"])
                img_name = old["image_filename"]
                if clear_image:
                    img_name = ""
                    ver += 1
                elif new_image_filename:
                    img_name = new_image_filename
                    ver += 1
                conn.execute(
                    """
                    UPDATE group_config SET version=?, name=?, image_filename=?, expires_at=?, mode=?, updated_by=?, updated_at=?
                    WHERE id = 1
                    """,
                    (ver, (name or old["name"]).strip()[:40], img_name, (expires_at or "").strip()[:16], mode, operator["id"], ts),
                )
            finally:
                conn.close()
        after = self.get_group_config()
        self.add_audit_log(
            operator["id"],
            operator["username"],
            "update_group_config",
            "group_config",
            str(after["version"]),
            {"name": before["name"], "mode": before["mode"], "expires_at": before["expires_at"], "version": before["version"]},
            {"name": after["name"], "mode": after["mode"], "expires_at": after["expires_at"], "version": after["version"]},
            "更新共创群二维码与状态",
        )
        return after

    # ------------------------------------------------------------------
    # Ops Admin: Overview, User Management & Idea Triage
    # ------------------------------------------------------------------
    def get_ops_overview(self) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT * FROM users").fetchall()
                total_users = len(rows)
                activated = 0
                free_vip_intent = 0
                gift_vip_cnt = 0
                paid_vip_cnt = 0
                disabled_cnt = 0
                activated_set = {
                    int(r["user_id"])
                    for r in conn.execute("SELECT DISTINCT user_id FROM credit_reservations WHERE status = 'settled'").fetchall()
                }
                for r in rows:
                    ent = self._entitlement_summary(conn, r["id"])
                    if ent["free_used"] > 0 or r["id"] in activated_set:
                        activated += 1
                    if r["status"] != "active":
                        disabled_cnt += 1
                        continue
                    if ent["is_paid_vip"]:
                        paid_vip_cnt += 1
                    elif ent["is_gift_vip"]:
                        gift_vip_cnt += 1
                    elif r["vip_intent"]:
                        free_vip_intent += 1
                pending_ideas = conn.execute(
                    """
                    SELECT COUNT(*) FROM cocreate_ideas i
                    WHERE i.public_summary_of IS NULL AND (
                        i.team_reply = ''
                        OR COALESCE((
                            SELECT MAX(c.id) FROM cocreate_comments c
                            WHERE c.idea_id = i.id AND c.author_id = i.author_id
                        ), 0) > i.last_handled_comment_id
                    )
                    """
                ).fetchone()[0]
                return {
                    "total_users": total_users,
                    "activated_users": activated,
                    "free_vip_intent_users": free_vip_intent,
                    "gift_vip_users": gift_vip_cnt,
                    "paid_vip_users": paid_vip_cnt,
                    "disabled_users": disabled_cnt,
                    "pending_ideas": int(pending_ideas),
                }
            finally:
                conn.close()

    def list_ops_users(self, q: str = "", filt: str = "all", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        ql = (q or "").strip().lower()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT * FROM users ORDER BY id DESC").fetchall()
                activated_set = {
                    int(x["user_id"])
                    for x in conn.execute("SELECT DISTINCT user_id FROM credit_reservations WHERE status = 'settled'").fetchall()
                }
                items: list[dict[str, Any]] = []
                for r in rows:
                    u = self._serialize_user(conn, r)
                    if ql and ql not in u["username"].lower() and ql not in u["nickname"].lower():
                        continue
                    idea_cnt = conn.execute(
                        "SELECT COUNT(*) FROM cocreate_ideas WHERE author_id = ?", (r["id"],)
                    ).fetchone()[0]
                    u["ideas_count"] = int(idea_cnt)
                    ent = u["entitlement"]
                    is_activated = ent["free_used"] > 0 or int(r["id"]) in activated_set
                    if filt == "disabled" and u["status"] == "active":
                        continue
                    if filt == "not_activated" and (is_activated or u["status"] != "active"):
                        continue
                    if filt == "has_cocreate" and idea_cnt == 0:
                        continue
                    if filt == "self_reported_group" and u["group_status"] != 2:
                        continue
                    if filt == "vip_intent" and not (u["vip_intent"] and not ent["is_vip"] and u["status"] == "active"):
                        continue
                    if filt == "allow_invite" and not (u["allow_interview_invite"] and u["status"] == "active"):
                        continue
                    if filt == "intent_and_invite" and not (
                        u["vip_intent"] and u["allow_interview_invite"] and not ent["is_vip"] and u["status"] == "active"
                    ):
                        continue
                    if filt == "gift_vip" and not (ent["is_gift_vip"] and u["status"] == "active"):
                        continue
                    if filt == "paid_vip" and not (ent["is_paid_vip"] and u["status"] == "active"):
                        continue
                    items.append(u)
                total = len(items)
                return {"total": total, "items": items[offset : offset + limit]}
            finally:
                conn.close()

    def admin_user_action(
        self,
        target_user_id: int,
        action: str,
        reason: str,
        operator: dict[str, Any],
        days: int | None = None,
        user_message: str = "",
    ) -> dict[str, Any]:
        reason_clean = (reason or "").strip()
        if not reason_clean:
            raise ValueError("必须填写变更原因")
        cfg = self.get_config()
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT * FROM users WHERE id = ?", (target_user_id,)).fetchone()
                if not row:
                    conn.execute("ROLLBACK")
                    raise KeyError("用户不存在")
                before = self._serialize_user(conn, row)
                ent = before["entitlement"]

                if action == "disable":
                    if target_user_id == operator["id"]:
                        conn.execute("ROLLBACK")
                        raise ValueError("不能停用当前登录的管理员自己")
                    if row["role"] == "admin":
                        active_admins = conn.execute(
                            "SELECT COUNT(*) FROM users WHERE role = 'admin' AND status = 'active'"
                        ).fetchone()[0]
                        if active_admins <= 1:
                            conn.execute("ROLLBACK")
                            raise ValueError("不能停用最后一个有效管理员")
                    conn.execute("UPDATE users SET status = 'disabled', updated_at = ? WHERE id = ?", (ts, target_user_id))
                    # Immediately invalidate all sessions
                    conn.execute(
                        "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at = ''",
                        (ts, target_user_id),
                    )
                elif action == "enable":
                    # Restore without re-granting free credits and without reviving old sessions
                    conn.execute("UPDATE users SET status = 'active', updated_at = ? WHERE id = ?", (ts, target_user_id))
                elif action == "gift_vip":
                    if row["status"] != "active":
                        conn.execute("ROLLBACK")
                        raise ValueError("无法为已停用账户赠送体验 VIP")
                    if ent["is_paid_vip"]:
                        conn.execute("ROLLBACK")
                        raise ValueError("该用户当前为有效付费 VIP，赠送体验不会覆盖付费权益")
                    gift_days = int(days) if days and days > 0 else int(cfg["gift_vip_days"])
                    exp_date = future_date_str(max(0, gift_days - 1))
                    conn.execute(
                        """
                        INSERT INTO entitlements (
                            user_id, kind, total_credits, used_credits, reserved_credits,
                            starts_at, expires_at, status, note, created_by, created_at, updated_at
                        ) VALUES (?, 'gift_vip', 0, 0, 0, ?, ?, 'active', ?, ?, ?, ?)
                        """,
                        (target_user_id, today_str(), exp_date, reason_clean, operator["id"], ts, ts),
                    )
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO notifications (user_id, event_key, kind, title, body, target_url, is_read, created_at)
                        VALUES (?, ?, 'entitlement', '体验 VIP 已生效', ?, '/account', 0, ?)
                        """,
                        (target_user_id, f"gift_vip:{target_user_id}:{ts}", f"运营团队为你开通了 {gift_days} 天体验 VIP，有效期至 {exp_date}。", ts),
                    )
                elif action == "end_gift_vip":
                    if ent["is_paid_vip"] and not ent["is_gift_vip"]:
                        conn.execute("ROLLBACK")
                        raise ValueError("不能通过结束赠送权益来撤销付费 VIP")
                    cur = conn.execute(
                        "UPDATE entitlements SET status = 'ended', updated_at = ? WHERE user_id = ? AND kind = 'gift_vip' AND status = 'active'",
                        (ts, target_user_id),
                    )
                    if cur.rowcount == 0:
                        conn.execute("ROLLBACK")
                        raise ValueError("该用户当前没有生效中的赠送体验 VIP")
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO notifications (user_id, event_key, kind, title, body, target_url, is_read, created_at)
                        VALUES (?, ?, 'entitlement', '体验 VIP 已结束', '本次体验权益已结束，你的历史项目与剩余免费额度仍可正常使用。', '/account', 0, ?)
                        """,
                        (target_user_id, f"end_gift_vip:{target_user_id}:{ts}", ts),
                    )
                elif action == "send_interview_invite":
                    if row["status"] != "active":
                        conn.execute("ROLLBACK")
                        raise ValueError("无法向已停用账户发送邀请")
                    if not row["allow_interview_invite"]:
                        conn.execute("ROLLBACK")
                        raise ValueError("该用户未授权站内访谈/内测邀请")
                    round_key = datetime.now(BIZ_TZ).strftime("%Y-W%W")
                    if row["interview_invited_round"] == round_key:
                        conn.execute("ROLLBACK")
                        raise ValueError("该用户本轮已收到过一次站内邀请，请勿重复打扰")
                    conn.execute(
                        "UPDATE users SET interview_invited_round = ?, updated_at = ? WHERE id = ?",
                        (round_key, ts, target_user_id),
                    )
                    invite_body = (user_message or "").strip()[:300] or "诚邀你参与 FrameMind 本轮新功能试用与创作者交流。若方便，欢迎前往共创空间留下你的真实使用感受。"
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO notifications (user_id, event_key, kind, title, body, target_url, is_read, created_at)
                        VALUES (?, ?, 'invite', '新功能内测 / 访谈邀请', ?, '/cocreate', 0, ?)
                        """,
                        (target_user_id, f"interview:{target_user_id}:{round_key}", invite_body, ts),
                    )
                else:
                    conn.execute("ROLLBACK")
                    raise ValueError(f"不支持的操作: {action}")

                conn.execute("COMMIT")
                after = self._serialize_user(conn, conn.execute("SELECT * FROM users WHERE id = ?", (target_user_id,)).fetchone())
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

        self.add_audit_log(
            operator["id"],
            operator["username"],
            f"user_{action}",
            "user",
            str(target_user_id),
            {"status": before["status"], "tier": before["entitlement"]["tier"], "vip_until": before["entitlement"]["vip_until"]},
            {"status": after["status"], "tier": after["entitlement"]["tier"], "vip_until": after["entitlement"]["vip_until"]},
            reason_clean,
        )
        return after

    def list_ops_ideas(self, status: str = "", category: str = "", pending_only: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                q = "SELECT * FROM cocreate_ideas WHERE 1=1"
                params: list[Any] = []
                if status:
                    q += " AND status = ?"
                    params.append(status)
                if category:
                    q += " AND category = ?"
                    params.append(category)
                if pending_only:
                    q += (
                        " AND (team_reply = '' OR COALESCE(("
                        "SELECT MAX(c.id) FROM cocreate_comments c WHERE c.idea_id = cocreate_ideas.id AND c.author_id = cocreate_ideas.author_id"
                        "), 0) > last_handled_comment_id)"
                    )
                q += " ORDER BY id DESC"
                rows = conn.execute(q, params).fetchall()
                return [self._hydrate_idea(conn, r, 0, True) for r in rows]
            finally:
                conn.close()

    def admin_respond_idea(
        self,
        idea_id: int,
        status: str,
        team_reply: str,
        internal_note: str | None,
        related_idea_id: int | None,
        operator: dict[str, Any],
    ) -> dict[str, Any]:
        if status not in IDEA_STATUSES:
            raise ValueError("无效的需求状态")
        reply_clean = (team_reply or "").strip()[:500]
        if not reply_clean:
            raise ValueError("请填写给创作者的处理说明")
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                old = conn.execute("SELECT * FROM cocreate_ideas WHERE id = ?", (idea_id,)).fetchone()
                if not old:
                    conn.execute("ROLLBACK")
                    raise KeyError("需求不存在")
                new_internal = old["internal_note"] if internal_note is None else internal_note.strip()[:500]
                max_author_comment_id = conn.execute(
                    "SELECT COALESCE(MAX(id), 0) FROM cocreate_comments WHERE idea_id = ? AND author_id = ?",
                    (idea_id, old["author_id"]),
                ).fetchone()[0]
                if (
                    status == old["status"]
                    and reply_clean == old["team_reply"]
                    and new_internal == old["internal_note"]
                    and max_author_comment_id <= old["last_handled_comment_id"]
                ):
                    conn.execute("ROLLBACK")
                    raise ValueError("进度、回复与备注均未发生变化")
                conn.execute(
                    """
                    UPDATE cocreate_ideas SET status=?, team_reply=?, internal_note=?, related_idea_id=?, last_handled_comment_id=?, updated_at=?
                    WHERE id=?
                    """,
                    (status, reply_clean, new_internal, related_idea_id, max_author_comment_id, ts, idea_id),
                )
                conn.execute(
                    """
                    INSERT INTO cocreate_status_history (idea_id, operator_id, from_status, to_status, note, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (idea_id, operator["id"], old["status"], status, reply_clean, ts),
                )
                # Deduplicated notification to author (and voters if public), deep-linking to #idea-{id}
                event_key = f"idea:{idea_id}:{status}:{max_author_comment_id}:{sha256_hex(reply_clean)[:12]}"
                recipients = {int(old["author_id"])}
                if old["is_public"]:
                    for v in conn.execute("SELECT user_id FROM cocreate_votes WHERE idea_id = ?", (idea_id,)).fetchall():
                        recipients.add(int(v["user_id"]))
                for ruid in recipients:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO notifications (user_id, event_key, kind, title, body, target_url, is_read, created_at)
                        VALUES (?, ?, 'idea_update', ?, ?, ?, 0, ?)
                        """,
                        (ruid, event_key, f"《{old['title']}》· {status}", reply_clean, f"/cocreate#idea-{idea_id}", ts),
                    )
                conn.execute("COMMIT")
                updated = self._hydrate_idea(
                    conn, conn.execute("SELECT * FROM cocreate_ideas WHERE id = ?", (idea_id,)).fetchone(), operator["id"], True
                )
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()
        self.add_audit_log(
            operator["id"],
            operator["username"],
            "respond_idea",
            "idea",
            str(idea_id),
            {"status": old["status"]},
            {"status": status},
            "更新需求状态与回复",
        )
        return updated

    def grant_paid_vip_for_test(self, user_id: int, expires_at: str) -> None:
        """Helper for tests / future billing integration to record a paid_vip entitlement."""
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO entitlements (
                        user_id, kind, total_credits, used_credits, reserved_credits,
                        starts_at, expires_at, status, note, created_at, updated_at
                    ) VALUES (?, 'paid_vip', 0, 0, 0, ?, ?, 'active', 'Paid VIP', ?, ?)
                    """,
                    (user_id, today_str(), expires_at, ts, ts),
                )
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # 逐镜拍摄进度持久化（按用户、项目、分集版本隔离）
    # ------------------------------------------------------------------
    def _serialize_shooting_progress(self, row: sqlite3.Row) -> dict[str, Any]:
        """将数据库中的拍摄进度记录转换为标准字典。"""
        try:
            done_map = json.loads(row["done_shots_json"] or "{}")
            if not isinstance(done_map, dict):
                done_map = {}
        except Exception:
            done_map = {}
        try:
            retake_map = json.loads(row["retake_shots_json"] or "{}")
            if not isinstance(retake_map, dict):
                retake_map = {}
        except Exception:
            retake_map = {}
        return {
            "user_id": int(row["user_id"]),
            "project_id": str(row["project_id"]),
            "episode_file": str(row["episode_file"]),
            "done_shots": {str(k): bool(v) for k, v in done_map.items() if v},
            "retake_shots": {str(k): bool(v) for k, v in retake_map.items() if v},
            "current_shot_idx": max(0, int(row["current_shot_idx"] or 0)),
            "view_mode": str(row["view_mode"] or "one"),
            "updated_at": str(row["updated_at"] or ""),
        }

    def get_shooting_progress(
        self,
        user_id: int,
        project_id: str,
        episode_file: str,
    ) -> dict[str, Any] | None:
        """查询指定用户、项目与分集版本的拍摄进度。"""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    """
                    SELECT * FROM shooting_progress
                    WHERE user_id = ? AND project_id = ? AND episode_file = ?
                    """,
                    (int(user_id), str(project_id), str(episode_file)),
                ).fetchone()
                return self._serialize_shooting_progress(row) if row else None
            finally:
                conn.close()

    def get_latest_shooting_progress(
        self,
        user_id: int,
        project_id: str | None = None,
    ) -> dict[str, Any] | None:
        """查询用户最近一次拍摄的分集进度（按单调递增 write_seq 排序，兼顾同秒写入）。"""
        with self._lock:
            conn = self._connect()
            try:
                if project_id:
                    row = conn.execute(
                        """
                        SELECT * FROM shooting_progress
                        WHERE user_id = ? AND project_id = ?
                        ORDER BY write_seq DESC, updated_at DESC, id DESC
                        LIMIT 1
                        """,
                        (int(user_id), str(project_id)),
                    ).fetchone()
                else:
                    row = conn.execute(
                        """
                        SELECT * FROM shooting_progress
                        WHERE user_id = ?
                        ORDER BY write_seq DESC, updated_at DESC, id DESC
                        LIMIT 1
                        """,
                        (int(user_id),),
                    ).fetchone()
                return self._serialize_shooting_progress(row) if row else None
            finally:
                conn.close()

    def list_project_shooting_progress(
        self,
        user_id: int,
        project_id: str,
    ) -> list[dict[str, Any]]:
        """列出指定项目下所有分集版本的拍摄进度。"""
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT * FROM shooting_progress
                    WHERE user_id = ? AND project_id = ?
                    ORDER BY write_seq DESC, updated_at DESC, id DESC
                    """,
                    (int(user_id), str(project_id)),
                ).fetchall()
                return [self._serialize_shooting_progress(r) for r in rows]
            finally:
                conn.close()

    def save_shooting_progress(
        self,
        user_id: int,
        project_id: str,
        episode_file: str,
        done_shots: dict[str, Any],
        retake_shots: dict[str, Any] | None = None,
        current_shot_idx: int = 0,
        view_mode: str = "one",
    ) -> dict[str, Any]:
        """保存或更新用户的逐镜拍摄进度，强制 done 与 retake 互斥并使用单调递增 write_seq。"""
        clean_retake = {str(k): True for k, v in (retake_shots or {}).items() if v}
        clean_done = {str(k): True for k, v in (done_shots or {}).items() if v and str(k) not in clean_retake}
        safe_mode = view_mode if view_mode in ("one", "list", "actor") else "one"
        safe_idx = max(0, int(current_shot_idx or 0))
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                next_seq = int(
                    conn.execute("SELECT COALESCE(MAX(write_seq), 0) + 1 FROM shooting_progress").fetchone()[0]
                )
                conn.execute(
                    """
                    INSERT INTO shooting_progress (
                        user_id, project_id, episode_file,
                        done_shots_json, retake_shots_json,
                        current_shot_idx, view_mode, write_seq, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id, project_id, episode_file) DO UPDATE SET
                        done_shots_json = excluded.done_shots_json,
                        retake_shots_json = excluded.retake_shots_json,
                        current_shot_idx = excluded.current_shot_idx,
                        view_mode = excluded.view_mode,
                        write_seq = excluded.write_seq,
                        updated_at = excluded.updated_at
                    """,
                    (
                        int(user_id),
                        str(project_id),
                        str(episode_file),
                        json.dumps(clean_done, ensure_ascii=False),
                        json.dumps(clean_retake, ensure_ascii=False),
                        safe_idx,
                        safe_mode,
                        next_seq,
                        ts,
                    ),
                )
                conn.execute("COMMIT")
                row = conn.execute(
                    """
                    SELECT * FROM shooting_progress
                    WHERE user_id = ? AND project_id = ? AND episode_file = ?
                    """,
                    (int(user_id), str(project_id), str(episode_file)),
                ).fetchone()
                return self._serialize_shooting_progress(row)
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def delete_shooting_progress(
        self,
        project_id: str,
        episode_file: str | None = None,
        user_id: int | None = None,
    ) -> None:
        """删除已移除分集或项目的拍摄进度记录，避免已删分集继续出现在最近拍摄中。"""
        with self._lock:
            conn = self._connect()
            try:
                sql = "DELETE FROM shooting_progress WHERE project_id = ?"
                params: list[Any] = [str(project_id)]
                if episode_file:
                    sql += " AND episode_file = ?"
                    params.append(str(episode_file))
                if user_id is not None:
                    sql += " AND user_id = ?"
                    params.append(int(user_id))
                conn.execute(sql, params)
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # AI 生成任务幂等执行权与重放控制（P0-1）
    # ------------------------------------------------------------------
    def claim_ai_task(
        self,
        user_id: int,
        action: str,
        project_id: str,
        client_task_id: str,
        input_hash: str,
    ) -> dict[str, Any]:
        """在 SQLite 事务内原子申请 AI 任务执行权，支持已完成重放、并发拦截与失败后重试。"""
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    """
                    SELECT * FROM ai_generation_tasks
                    WHERE user_id = ? AND action = ? AND project_id = ? AND client_task_id = ?
                    """,
                    (int(user_id), str(action), str(project_id), str(client_task_id)),
                ).fetchone()
                if row is None:
                    conn.execute(
                        """
                        INSERT INTO ai_generation_tasks (
                            user_id, action, project_id, client_task_id,
                            input_hash, status, attempt_seq, result_json, updated_at
                        ) VALUES (?, ?, ?, ?, ?, 'running', 1, '{}', ?)
                        """,
                        (int(user_id), str(action), str(project_id), str(client_task_id), str(input_hash), ts),
                    )
                    conn.execute("COMMIT")
                    return {"state": "claimed", "attempt_seq": 1}

                if row["input_hash"] and input_hash and row["input_hash"] != input_hash:
                    conn.execute("ROLLBACK")
                    return {"state": "conflict", "detail": "相同任务标识对应的输入参数已变化，请使用新任务重新生成"}

                status = str(row["status"])
                if status == "succeeded":
                    conn.execute("COMMIT")
                    try:
                        res_obj = json.loads(row["result_json"] or "{}")
                    except Exception:
                        res_obj = {}
                    return {"state": "succeeded", "result": res_obj, "attempt_seq": int(row["attempt_seq"] or 1)}

                if status == "running":
                    conn.execute("COMMIT")
                    return {"state": "running", "attempt_seq": int(row["attempt_seq"] or 1)}

                # status == 'failed' -> 原子开启新一次尝试
                new_seq = int(row["attempt_seq"] or 1) + 1
                conn.execute(
                    """
                    UPDATE ai_generation_tasks
                    SET status = 'running', attempt_seq = ?, input_hash = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_seq, str(input_hash), ts, int(row["id"])),
                )
                conn.execute("COMMIT")
                return {"state": "claimed", "attempt_seq": new_seq}
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def complete_ai_task(
        self,
        user_id: int,
        action: str,
        project_id: str,
        client_task_id: str,
        attempt_seq: int,
        status: str,
        result: dict[str, Any] | None = None,
    ) -> None:
        """更新指定尝试序号的 AI 任务状态（succeeded / failed），防止迟到回调覆盖新尝试。"""
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE ai_generation_tasks
                    SET status = ?, result_json = ?, updated_at = ?
                    WHERE user_id = ? AND action = ? AND project_id = ?
                      AND client_task_id = ? AND attempt_seq = ?
                    """,
                    (
                        str(status),
                        json.dumps(result or {}, ensure_ascii=False),
                        ts,
                        int(user_id),
                        str(action),
                        str(project_id),
                        str(client_task_id),
                        int(attempt_seq),
                    ),
                )
            finally:
                conn.close()

    def settle_and_complete_ai_task(
        self,
        user_id: int,
        action: str,
        project_id: str,
        client_task_id: str,
        attempt_seq: int,
        result: dict[str, Any],
        credit_user_id: int | None,
        credit_task_key: str,
        reason: str = "生成完成结算",
    ) -> None:
        """在同一 SQLite 事务内原子完成额度结算与任务状态置为 succeeded，防止半成功悬挂 running。"""
        ts = now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                if credit_user_id is not None:
                    res = conn.execute(
                        "SELECT * FROM credit_reservations WHERE user_id = ? AND task_key = ?",
                        (int(credit_user_id), str(credit_task_key)),
                    ).fetchone()
                    if res and res["status"] == "reserved":
                        conn.execute(
                            "UPDATE credit_reservations SET status = 'settled', updated_at = ? WHERE id = ?",
                            (ts, int(res["id"])),
                        )
                        if res["tier"] == "free" and res["entitlement_id"]:
                            ent = conn.execute(
                                "SELECT id, total_credits, used_credits, reserved_credits FROM entitlements WHERE id = ?",
                                (int(res["entitlement_id"]),),
                            ).fetchone()
                            if ent:
                                new_used = int(ent["used_credits"]) + 1
                                new_res = max(0, int(ent["reserved_credits"]) - 1)
                                balance = max(0, int(ent["total_credits"]) - new_used - new_res)
                                conn.execute(
                                    "UPDATE entitlements SET used_credits = ?, reserved_credits = ?, updated_at = ? WHERE id = ?",
                                    (new_used, new_res, ts, int(ent["id"])),
                                )
                                conn.execute(
                                    """
                                    INSERT OR IGNORE INTO credit_ledger (
                                        user_id, task_key, action, delta, balance_after, reason, created_at
                                    ) VALUES (?, ?, 'settle', -1, ?, ?, ?)
                                    """,
                                    (int(credit_user_id), f"settle:{credit_task_key}", balance, reason, ts),
                                )
                        conn.execute(
                            "UPDATE users SET updated_at = ? WHERE id = ?",
                            (ts, int(credit_user_id)),
                        )
                conn.execute(
                    """
                    UPDATE ai_generation_tasks
                    SET status = 'succeeded', result_json = ?, updated_at = ?
                    WHERE user_id = ? AND action = ? AND project_id = ?
                      AND client_task_id = ? AND attempt_seq = ?
                    """,
                    (
                        json.dumps(result or {}, ensure_ascii=False),
                        ts,
                        int(user_id),
                        str(action),
                        str(project_id),
                        str(client_task_id),
                        int(attempt_seq),
                    ),
                )
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()
