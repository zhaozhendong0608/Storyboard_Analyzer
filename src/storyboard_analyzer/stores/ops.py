"""通知中心、审计日志与运营后台 SQLite 仓储 Mixin。"""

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

class OpsStoreMixin:
    """通知、审计日志、运营概览与后台用户/创意管理相关持久化方法。"""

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
