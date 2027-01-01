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


from .stores import CoCreateStoreMixin, OpsStoreMixin, ShootingStoreMixin


class UserStore(CoCreateStoreMixin, OpsStoreMixin, ShootingStoreMixin):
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
