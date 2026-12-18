from __future__ import annotations

import os
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class QuotaStore:
    """Lightweight SQLite store for invite codes, token quotas, and usage logs."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            env_path = os.environ.get("FRAMEMIND_QUOTA_DB", "").strip()
            if env_path:
                db_path = Path(env_path)
            else:
                db_path = Path("output") / "_quota" / "quota.db"
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS invite_codes (
                    code TEXT PRIMARY KEY,
                    label TEXT NOT NULL DEFAULT '',
                    quota_tokens INTEGER NOT NULL DEFAULT 50000,
                    used_tokens INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS usage_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL,
                    action TEXT NOT NULL,
                    model TEXT NOT NULL DEFAULT '',
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                """
            )

    def create_codes(
        self,
        count: int = 1,
        prefix: str = "FM",
        label: str = "",
        quota_tokens: int = 50000,
    ) -> list[dict[str, Any]]:
        count = max(1, min(50, int(count)))
        clean_prefix = "".join(ch for ch in prefix.upper() if ch.isalnum())[:10] or "FM"
        now = _now_str()
        created: list[dict[str, Any]] = []
        with self._connect() as conn:
            for _ in range(count):
                for _attempt in range(10):
                    suffix = secrets.token_hex(3).upper()
                    code = f"{clean_prefix}-{suffix}"
                    try:
                        conn.execute(
                            "INSERT INTO invite_codes (code, label, quota_tokens, used_tokens, enabled, created_at) "
                            "VALUES (?, ?, ?, 0, 1, ?)",
                            (code, label.strip(), int(quota_tokens), now),
                        )
                        created.append(
                            {
                                "code": code,
                                "label": label.strip(),
                                "quota_tokens": int(quota_tokens),
                                "used_tokens": 0,
                                "remaining_tokens": int(quota_tokens),
                                "enabled": True,
                                "created_at": now,
                                "last_used_at": "",
                            }
                        )
                        break
                    except sqlite3.IntegrityError:
                        continue
        return created

    def _row_to_code_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        quota = int(row["quota_tokens"])
        used = int(row["used_tokens"])
        return {
            "code": row["code"],
            "label": row["label"],
            "quota_tokens": quota,
            "used_tokens": used,
            "remaining_tokens": max(0, quota - used),
            "enabled": bool(row["enabled"]),
            "created_at": row["created_at"],
            "last_used_at": row["last_used_at"],
        }

    def get_code(self, code: str) -> dict[str, Any] | None:
        clean = code.strip().upper()
        if not clean:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM invite_codes WHERE UPPER(code) = ?", (clean,)
            ).fetchone()
            return self._row_to_code_dict(row) if row else None

    def list_codes(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM invite_codes ORDER BY created_at DESC, code ASC"
            ).fetchall()
            return [self._row_to_code_dict(r) for r in rows]

    def update_code(
        self,
        code: str,
        add_tokens: int = 0,
        quota_tokens: int | None = None,
        enabled: bool | None = None,
        label: str | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_code(code)
        if not existing:
            return None
        new_quota = existing["quota_tokens"] + int(add_tokens)
        if quota_tokens is not None:
            new_quota = max(0, int(quota_tokens))
        new_enabled = existing["enabled"] if enabled is None else bool(enabled)
        new_label = existing["label"] if label is None else label.strip()
        with self._connect() as conn:
            conn.execute(
                "UPDATE invite_codes SET quota_tokens = ?, enabled = ?, label = ? WHERE code = ?",
                (max(0, new_quota), 1 if new_enabled else 0, new_label, existing["code"]),
            )
        return self.get_code(existing["code"])

    def delete_code(self, code: str) -> bool:
        existing = self.get_code(code)
        if not existing:
            return False
        with self._connect() as conn:
            conn.execute("DELETE FROM invite_codes WHERE code = ?", (existing["code"],))
        return True

    def check_quota(self, code: str) -> tuple[bool, str, dict[str, Any] | None]:
        info = self.get_code(code)
        if not info:
            return False, "无效的体验码", None
        if not info["enabled"]:
            return False, "该体验码已被停用", info
        if info["remaining_tokens"] <= 0:
            return False, "体验码额度已用完，请联系 hub 主续费或右上角填入自己的 API Key", info
        return True, "", info

    def record_usage(
        self,
        code: str,
        action: str,
        model: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
    ) -> dict[str, Any] | None:
        info = self.get_code(code)
        if not info:
            return None
        total = max(0, int(total_tokens or (prompt_tokens + completion_tokens)))
        now = _now_str()
        with self._connect() as conn:
            conn.execute(
                "UPDATE invite_codes SET used_tokens = used_tokens + ?, last_used_at = ? WHERE code = ?",
                (total, now, info["code"]),
            )
            conn.execute(
                "INSERT INTO usage_logs (code, action, model, prompt_tokens, completion_tokens, total_tokens, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    info["code"],
                    action,
                    model,
                    max(0, int(prompt_tokens)),
                    max(0, int(completion_tokens)),
                    total,
                    now,
                ),
            )
        return self.get_code(info["code"])

    def list_recent_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM usage_logs ORDER BY id DESC LIMIT ?", (max(1, min(200, limit)),)
            ).fetchall()
            return [dict(r) for r in rows]
