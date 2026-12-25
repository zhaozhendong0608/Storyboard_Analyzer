from __future__ import annotations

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


def _make_req(path: str = "/workspace", cookies: dict[str, str] | None = None) -> Request:
    headers = []
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers.append((b"cookie", cookie_str.encode("utf-8")))
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "headers": headers,
            "query_string": b"",
            "client": ("127.0.0.1", 12345),
        }
    )


class TestDualWorkspaceRoutingAndPolicy(unittest.TestCase):
    """双工作台路由分流、角色权限与偏好持久化回归验收（A02 / A13）。"""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "dual_ws_test.db"
        self.store = UserStore(self.db_path)
        self._patcher = patch.object(auth_routes, "get_user_store", return_value=self.store)
        self._patcher.start()

    def tearDown(self) -> None:
        self._patcher.stop()
        self._tmpdir.cleanup()

    def _create_user(self, username: str, role: str = "user") -> dict:
        u, tok, _ = self.store.register_user(
            username=username,
            password="Password@2026",
            nickname=username,
            agreed_terms=True,
            source="unit_test",
            role=role,
        )
        return {"user": u, "token": tok}

    def test_a02_role_policy_and_mode_switching(self) -> None:
        """A02: 普通用户与 VIP 仅允许 simple；Admin 默认 pro，切换 simple 后持久化记住。"""
        normal = self._create_user("normal_u", role="user")
        vip = self._create_user("vip_u", role="user")
        self.store.grant_paid_vip_for_test(vip["user"]["id"], "2099-12-31 23:59:59")
        admin = self._create_user("admin_u", role="admin")

        # 1. 普通用户与 VIP 策略校验
        self.assertEqual(normal["user"]["workspace_policy"]["allowed"], ["simple"])
        self.assertFalse(normal["user"]["workspace_policy"]["can_use_pro"])
        vip_loaded = self.store.get_user_by_session(vip["token"])
        self.assertEqual(vip_loaded["workspace_policy"]["allowed"], ["simple"])
        self.assertFalse(vip_loaded["workspace_policy"]["can_use_pro"])

        # 普通用户尝试切换 pro 必须被拒绝 403
        with self.assertRaises(HTTPException) as ctx:
            auth_routes.auth_set_workspace_mode(
                auth_routes.WorkspaceModeRequest(mode="pro"),
                _make_req("/api/auth/workspace-mode", {auth_routes.SESSION_COOKIE_NAME: normal["token"]}),
            )
        self.assertEqual(ctx.exception.status_code, 403)

        # 2. 公网路由分流验证
        with patch.dict(os.environ, {"FRAMEMIND_DEPLOY_MODE": "public"}, clear=False):
            # 普通用户访问 /workspace -> 简约版；访问 /workspace/pro -> 403 引导页
            r_norm_ws = web_server.workspace(_make_req("/workspace", {auth_routes.SESSION_COOKIE_NAME: normal["token"]}))
            self.assertIn("workspace_simple.js", r_norm_ws.body.decode("utf-8"))

            r_norm_pro = web_server.workspace_pro(_make_req("/workspace/pro", {auth_routes.SESSION_COOKIE_NAME: normal["token"]}))
            self.assertEqual(r_norm_pro.status_code, 403)
            self.assertIn("返回简约工作台", r_norm_pro.body.decode("utf-8"))

            # Admin 首次访问 /workspace -> 默认专业版
            r_adm_1 = web_server.workspace(_make_req("/workspace", {auth_routes.SESSION_COOKIE_NAME: admin["token"]}))
            self.assertIn("drama_studio.js", r_adm_1.body.decode("utf-8"))

            # Admin 切换偏好为 simple 后，再次访问 /workspace -> 记住简约版
            auth_routes.auth_set_workspace_mode(
                auth_routes.WorkspaceModeRequest(mode="simple"),
                _make_req("/api/auth/workspace-mode", {auth_routes.SESSION_COOKIE_NAME: admin["token"]}),
            )
            r_adm_2 = web_server.workspace(_make_req("/workspace", {auth_routes.SESSION_COOKIE_NAME: admin["token"]}))
            self.assertIn("workspace_simple.js", r_adm_2.body.decode("utf-8"))

            # Admin 显式访问 /workspace/pro 依然可用
            r_adm_pro = web_server.workspace_pro(_make_req("/workspace/pro", {auth_routes.SESSION_COOKIE_NAME: admin["token"]}))
            self.assertEqual(r_adm_pro.status_code, 200)
            self.assertIn("drama_studio.js", r_adm_pro.body.decode("utf-8"))

    def test_a13_local_mode_keeps_pro_default(self) -> None:
        """A13: 本地单机模式免登录访问 /workspace 保持原专业版入口可用。"""
        with patch.dict(os.environ, {"FRAMEMIND_DEPLOY_MODE": "local"}, clear=False):
            r_local = web_server.workspace(_make_req("/workspace"))
            self.assertEqual(r_local.status_code, 200)
            self.assertIn("drama_studio.js", r_local.body.decode("utf-8"))

            r_simple = web_server.workspace_simple()
            self.assertEqual(r_simple.status_code, 200)
            self.assertIn("workspace_simple.js", r_simple.body.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
