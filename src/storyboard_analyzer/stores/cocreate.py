"""共创社区与创作者群 SQLite 仓储 Mixin。"""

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

class CoCreateStoreMixin:
    """共创主题、创意投稿、评论、投票与创作者群配置相关持久化方法。"""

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
