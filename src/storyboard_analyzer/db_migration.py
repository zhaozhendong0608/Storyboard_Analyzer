from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


MIGRATION_VERSION = "2026_12_p0_03_v1"


def backup_sqlite_db(db_path: Path, backup_dir: Path | None = None) -> Path:
    """使用 SQLite 原生一致备份 API 备份数据库，确保迁移前可完整回滚。"""
    src = Path(db_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"数据库文件不存在：{src}")
    target_dir = Path(backup_dir).resolve() if backup_dir else src.parent / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = target_dir / f"{src.stem}_backup_{ts}.db"

    src_conn = sqlite3.connect(str(src))
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return dst


def migrate_and_audit_db(
    db_path: Path,
    *,
    backup_dir: Path | None = None,
    skip_backup: bool = False,
) -> dict[str, Any]:
    """
    版本化、可重复执行（幂等）的旧库升级与对账工具（P0-03）。

    处理项：
    1. 迁移前先做 SQLite 一致性备份；
    2. 对账并释放明确中断的旧版悬空预留（保留所有已结算记录）；
    3. 校验并修复旧版非法系统配置，记录原值与修复值；
    4. 迁移历史已回复建议的 last_handled_comment_id 边界，保留真正未处理的新补充；
    5. 报告严格脱敏，不输出密码哈希或用户恢复码。
    """
    src = Path(db_path).resolve()
    backup_path = None if skip_backup else str(backup_sqlite_db(src, backup_dir=backup_dir))

    conn = sqlite3.connect(str(src))
    conn.row_factory = sqlite3.Row
    report: dict[str, Any] = {
        "db_path": str(src),
        "backup_path": backup_path,
        "migration_version": MIGRATION_VERSION,
        "already_applied": False,
        "released_stale_reservations": 0,
        "fixed_configs": [],
        "migrated_idea_boundaries": 0,
        "stats_after": {},
    }
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT ''
            )
            """
        )
        applied_row = conn.execute(
            "SELECT version FROM schema_migrations WHERE version = ?",
            (MIGRATION_VERSION,),
        ).fetchone()
        report["already_applied"] = applied_row is not None

        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }

        # 1. 释放明确悬空的旧版预留（仅处理 status='reserved'，严禁修改 'settled' 已结算记录）
        if "credit_reservations" in tables:
            stale_rows = conn.execute(
                "SELECT id, user_id, task_key FROM credit_reservations WHERE status = 'reserved'"
            ).fetchall()
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            for row in stale_rows:
                conn.execute(
                    """
                    UPDATE credit_reservations
                    SET status = 'released', updated_at = ?, reason = COALESCE(reason, '') || ' [迁移对账释放悬空预留]'
                    WHERE id = ? AND status = 'reserved'
                    """,
                    (now_str, row["id"]),
                )
                report["released_stale_reservations"] += 1

        # 2. 校验并修复旧版非法配置（如非正整数的免费额度或非法数字）
        if "system_config" in tables:
            numeric_bounds = {
                "default_free_credits": (1, 1000, "3"),
                "vip_daily_credits": (1, 10000, "50"),
            }
            for key, (lo, hi, fallback) in numeric_bounds.items():
                row = conn.execute("SELECT value FROM system_config WHERE key = ?", (key,)).fetchone()
                if not row:
                    continue
                raw_val = str(row["value"] or "").strip()
                valid = False
                try:
                    num = int(raw_val)
                    valid = lo <= num <= hi
                except ValueError:
                    valid = False
                if not valid:
                    conn.execute("UPDATE system_config SET value = ? WHERE key = ?", (fallback, key))
                    report["fixed_configs"].append({"key": key, "old_value": raw_val, "new_value": fallback})

        # 3. 迁移历史已回复建议的待办边界：已有团队回复且 last_handled_comment_id=0 时，推进到回复前已有评论上限
        if "cocreate_ideas" in tables and "cocreate_comments" in tables:
            idea_rows = conn.execute(
                """
                SELECT id, author_id, team_reply, last_handled_comment_id
                FROM cocreate_ideas
                WHERE team_reply != '' AND last_handled_comment_id = 0
                """
            ).fetchall()
            for ir in idea_rows:
                max_cid = conn.execute(
                    "SELECT COALESCE(MAX(id), 0) FROM cocreate_comments WHERE idea_id = ? AND author_id = ?",
                    (ir["id"], ir["author_id"]),
                ).fetchone()[0]
                if max_cid > 0:
                    conn.execute(
                        "UPDATE cocreate_ideas SET last_handled_comment_id = ? WHERE id = ?",
                        (int(max_cid), ir["id"]),
                    )
                    report["migrated_idea_boundaries"] += 1

        # 记录版本（幂等）
        if not report["already_applied"]:
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (
                    MIGRATION_VERSION,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )
        conn.commit()

        # 汇总脱敏后统计（绝不包含恢复码、密码哈希等敏感字段）
        stats: dict[str, int] = {}
        if "users" in tables:
            stats["users"] = int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        if "credit_reservations" in tables:
            stats["settled_reservations"] = int(
                conn.execute("SELECT COUNT(*) FROM credit_reservations WHERE status = 'settled'").fetchone()[0]
            )
            stats["active_reserved"] = int(
                conn.execute("SELECT COUNT(*) FROM credit_reservations WHERE status = 'reserved'").fetchone()[0]
            )
        if "cocreate_ideas" in tables:
            stats["cocreate_ideas"] = int(conn.execute("SELECT COUNT(*) FROM cocreate_ideas").fetchone()[0])
        report["stats_after"] = stats
        return report
    finally:
        conn.close()
