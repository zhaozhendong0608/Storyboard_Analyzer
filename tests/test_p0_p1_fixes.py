from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from storyboard_analyzer.user_store import UserStore
from storyboard_analyzer.web import server as web_server
from storyboard_analyzer.web.routes import auth as auth_routes
from storyboard_analyzer.web.routes import quota as quota_routes


def _make_request(path: str = "/api/drama/projects", cookies: dict[str, str] | None = None) -> Request:
    headers = []
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers.append((b"cookie", cookie_str.encode("utf-8")))
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": headers,
        "query_string": b"",
        "client": ("127.0.0.1", 12345),
    }
    return Request(scope)


class TestP0P1RegressionFixes(unittest.TestCase):
    """P0-01 / P0-02 / P0-04 / P1-01 / P1-04 端到端回归验收测试（零外部依赖 + 临时库）。"""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmpdir.name)
        self.db_path = self.tmp_path / "framemind_test.db"
        self.store = UserStore(self.db_path)
        self._store_patcher = patch.object(auth_routes, "get_user_store", return_value=self.store)
        self._store_patcher.start()

    def tearDown(self) -> None:
        self._store_patcher.stop()
        self._tmpdir.cleanup()

    def _register_and_login(self, username: str, password: str = "Pass@2026!", role: str = "user") -> dict:
        user, token, _ = self.store.register_user(
            username=username,
            password=password,
            nickname=username,
            agreed_terms=True,
            source="unit_test",
            role=role,
        )
        return {"user": user, "token": token}

    def test_p0_01_public_and_local_deploy_modes(self) -> None:
        """P0-01: 公网模式以有效会话为准且不触发旧问答；显式单机模式保留免登录工作流。"""
        with patch.dict(os.environ, {"FRAMEMIND_DEPLOY_MODE": "public", "FRAMEMIND_ACCESS_ANSWER": "old_secret"}, clear=False):
            req_anon = _make_request("/api/drama/projects")
            st = web_server.get_access_status(req_anon)
            self.assertFalse(st["enabled"])
            self.assertTrue(st["requires_auth"])
            self.assertFalse(st["authenticated"])
            self.assertEqual(st["deploy_mode"], "public")

            # 中间件对未登录私有 API 必须返回 401
            async def _dummy_next(_req):
                return {"ok": True}

            resp_unauth = asyncio.run(web_server._access_gate_middleware(req_anon, _dummy_next))
            self.assertEqual(resp_unauth.status_code, 401)

            # 登录后状态解锁且中间件放行
            acc = self._register_and_login("creator_a")
            req_auth = _make_request("/api/drama/projects", {auth_routes.SESSION_COOKIE_NAME: acc["token"]})
            st_auth = web_server.get_access_status(req_auth)
            self.assertTrue(st_auth["authenticated"])
            self.assertTrue(st_auth["unlocked"])
            resp_ok = asyncio.run(web_server._access_gate_middleware(req_auth, _dummy_next))
            self.assertEqual(resp_ok, {"ok": True})

        with patch.dict(os.environ, {"FRAMEMIND_DEPLOY_MODE": "local"}, clear=False):
            st_local = web_server.get_access_status(_make_request("/api/access/status"))
            self.assertEqual(st_local["deploy_mode"], "local")
            self.assertFalse(st_local["requires_auth"])
            self.assertTrue(st_local["unlocked"])

    def test_p0_02_admin_secret_removed_and_public_permissions(self) -> None:
        """P0-02: 旧后台移除默认凭据 dongzi-admin；公网普通用户不能改共享设置或调本机目录。"""
        user_a = self._register_and_login("normal_a", role="user")
        admin_m = self._register_and_login("admin_m", role="admin")

        with patch.dict(os.environ, {"FRAMEMIND_DEPLOY_MODE": "public", "FRAMEMIND_ADMIN_SECRET": ""}, clear=False):
            # 旧默认密钥必须失效
            with self.assertRaises(HTTPException) as ctx1:
                quota_routes._require_admin(_make_request("/api/admin/overview"), "dongzi-admin")
            self.assertEqual(ctx1.exception.status_code, 403)

            # 普通用户无法访问旧后台、无法改全站设置、无法调本机选目录
            req_user = _make_request("/api/settings", {auth_routes.SESSION_COOKIE_NAME: user_a["token"]})
            with self.assertRaises(HTTPException) as ctx2:
                quota_routes._require_admin(req_user, None)
            self.assertEqual(ctx2.exception.status_code, 403)

            with self.assertRaises(HTTPException) as ctx3:
                web_server._require_admin_in_public_mode(req_user, "修改全站设置")
            self.assertEqual(ctx3.exception.status_code, 403)

            with self.assertRaises(HTTPException) as ctx4:
                web_server.pick_local_folder()
            self.assertEqual(ctx4.exception.status_code, 403)

            # 管理员会话可正常通过授权
            req_admin = _make_request("/api/admin/overview", {auth_routes.SESSION_COOKIE_NAME: admin_m["token"]})
            quota_routes._require_admin(req_admin, None)
            web_server._require_admin_in_public_mode(req_admin, "修改全站设置")

    def test_p1_01_and_p1_04_vip_intent_and_activated_metrics(self) -> None:
        """P1-01 & P1-04: VIP 有效期内可撤回意向；VIP 用户首次成功创作后从未激活列表消失。"""
        acc = self._register_and_login("vip_creator")
        uid = acc["user"]["id"]

        # 登记 VIP 意向 -> 授予体验/付费 VIP -> 有效期内撤回意向
        self.store.set_vip_intent(uid, True, "想解锁更多额度")
        self.store.grant_paid_vip_for_test(uid, "2099-12-31 23:59:59")
        self.store.set_vip_intent(uid, False, "")

        # 确认意向已撤回且不在 vip_intent 名单中
        u_now = self.store.get_user_by_session(acc["token"])
        self.assertIsNotNone(u_now)
        self.assertFalse(u_now["vip_intent"])
        intent_list = self.store.list_ops_users(filt="vip_intent")["items"]
        self.assertFalse(any(x["id"] == uid for x in intent_list))

        # VIP 用户未创作前在 not_activated 列表中
        not_act_before = self.store.list_ops_users(filt="not_activated")["items"]
        self.assertTrue(any(x["id"] == uid for x in not_act_before))

        # 模拟 VIP 用户完成一次 AI 创作（预留 + 结算）
        self.store.reserve_credit(uid, "vip_task_001", "测试VIP创作")
        self.store.settle_credit(uid, "vip_task_001")

        # 概览计入已激活，且从 not_activated 列表中消失
        overview = self.store.get_ops_overview()
        self.assertGreaterEqual(overview["activated_users"], 1)
        not_act_after = self.store.list_ops_users(filt="not_activated")["items"]
        self.assertFalse(any(x["id"] == uid for x in not_act_after))

    def test_p0_03_idempotent_db_migration_and_backup(self) -> None:
        """P0-03: 旧库副本一致性备份、悬空预留释放、已结算保留、非法配置修复与幂等重跑。"""
        import sqlite3
        from storyboard_analyzer.db_migration import migrate_and_audit_db

        acc = self._register_and_login("legacy_u")
        uid = acc["user"]["id"]
        # 构造 1 条已结算记录 + 1 条悬空预留
        self.store.reserve_credit(uid, "legacy_settled_1", "历史已完成")
        self.store.settle_credit(uid, "legacy_settled_1")
        self.store.reserve_credit(uid, "legacy_stale_1", "历史中断悬空")

        # 注入旧版非法配置
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            "INSERT OR REPLACE INTO system_config (key, value, updated_at) VALUES ('default_free_credits', 'not_a_number', '2026-01-01 00:00:00')"
        )
        conn.commit()
        conn.close()

        # 第一次迁移
        r1 = migrate_and_audit_db(self.db_path, backup_dir=self.tmp_path / "backups")
        self.assertTrue(Path(r1["backup_path"]).is_file())
        self.assertFalse(r1["already_applied"])
        self.assertEqual(r1["released_stale_reservations"], 1)
        self.assertEqual(r1["stats_after"]["settled_reservations"], 1)
        self.assertEqual(r1["stats_after"]["active_reserved"], 0)
        self.assertTrue(any(c["key"] == "default_free_credits" and c["new_value"] == "3" for c in r1["fixed_configs"]))

        # 第二次重复迁移：完全幂等
        r2 = migrate_and_audit_db(self.db_path, skip_backup=True)
        self.assertTrue(r2["already_applied"])
        self.assertEqual(r2["released_stale_reservations"], 0)
        self.assertEqual(r2["stats_after"]["settled_reservations"], 1)
        self.assertEqual(r2["stats_after"]["active_reserved"], 0)

    def test_p1_02_recover_password_short_lived_ack_token(self) -> None:
        """P1-02: 找回密码后可用短时令牌确认保存新恢复码，错误/重复令牌被拒绝。"""
        user, _token, recovery_code = self.store.register_user(
            username="recover_u",
            password="OldPassword@2026",
            nickname="找回测试",
            agreed_terms=True,
            source="unit_test",
        )
        req_rec = auth_routes.RecoverRequest(
            username="recover_u",
            recovery_code=recovery_code,
            new_password="NewPassword@2026",
        )
        resp = auth_routes.auth_recover(req_rec, _make_request("/api/auth/recover"))
        import json as _json

        body = _json.loads(resp.body.decode("utf-8"))
        self.assertTrue(body["ok"])
        self.assertTrue(body["new_recovery_code"])
        ack_token = body["recovery_ack_token"]
        self.assertTrue(ack_token)

        # 使用短时令牌确认保存成功
        ack_res = auth_routes.auth_ack_recovery(
            _make_request("/api/auth/recovery-code/ack"),
            auth_routes.RecoveryAckRequest(ack_token=ack_token),
        )
        self.assertTrue(ack_res["ok"])

        # 同一令牌不可重复使用，错误令牌被拒绝 401
        with self.assertRaises(HTTPException) as ctx:
            auth_routes.auth_ack_recovery(
                _make_request("/api/auth/recovery-code/ack"),
                auth_routes.RecoveryAckRequest(ack_token=ack_token),
            )
        self.assertEqual(ctx.exception.status_code, 401)

    def test_p1_03_direct_public_idea_requires_moderation(self) -> None:
        """P1-03: 开启二期公开讨论后，直接创建的公开建议进入 pending 待审，批准前他人不可见。"""
        admin = self._register_and_login("idea_admin", role="admin")
        self.store.update_config({"phase2_public_forum_enabled": True}, operator=admin["user"])
        author = self._register_and_login("idea_author")
        viewer = self._register_and_login("idea_viewer")

        idea = self.store.create_idea(
            author_id=author["user"]["id"],
            title="希望支持横竖屏对比",
            body="方便剪辑师直接对比横屏与竖屏构图。",
            is_public=True,
        )
        self.assertEqual(idea["moderation_status"], "pending")

        # 批准前其他账号在公开列表看不到
        pub_list = self.store.list_public_ideas(viewer_id=viewer["user"]["id"])
        self.assertFalse(any(x["id"] == idea["id"] for x in pub_list))


if __name__ == "__main__":
    unittest.main()
