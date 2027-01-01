"""实拍进度与 AI 任务幂等结算 SQLite 仓储 Mixin。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any
from ._common import (
    BIZ_TZ,
    IDEA_CATEGORIES,
    IDEA_STATUSES,
    future_date_str,
    now_iso,
    today_str,
)

class ShootingStoreMixin:
    """实拍进度记录与 AI 任务抢占/完成/结算相关持久化方法。"""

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
