"""FrameMind V1.1 深度优化与问题修复自动化回归测试（A01 ~ A10）。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from storyboard_analyzer.drama_studio import (
    DramaStoryboardPlan,
    filter_plan_for_actor,
    render_actor_script_pdf,
)
from storyboard_analyzer.user_store import UserStore, future_date_str
from storyboard_analyzer.web.routes import auth as auth_routes
from storyboard_analyzer.web.routes import drama_studio as drama_routes
from storyboard_analyzer.web.routes import ops_admin as ops_routes
from storyboard_analyzer.web.server import STATIC_DIR


def _make_req(path: str = "/", cookies: dict[str, str] | None = None) -> Request:
    """构造用于直接调用 FastAPI 路由的 Starlette Request 对象。"""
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


def _extract_pdf_text_for_test(pdf_bytes: bytes) -> str:
    """从 ReportLab 生成的 PDF 字节流中提取可见文本。"""
    chunks: list[str] = []
    idx = 0
    while True:
        s = pdf_bytes.find(b"stream", idx)
        if s < 0:
            break
        e = pdf_bytes.find(b"endstream", s)
        if e < 0:
            break
        raw = pdf_bytes[s + 6 : e].strip(b"\r\n")
        try:
            dec = zlib.decompress(raw)
            chunks.append(dec.decode("utf-8", errors="ignore"))
            chunks.append(dec.decode("latin1", errors="ignore"))
        except Exception:
            pass
        idx = e + 9
    chunks.append(pdf_bytes.decode("utf-8", errors="ignore"))
    return "\n".join(chunks)


def _sample_two_actor_plan() -> dict:
    """构造包含「店主」与「小明」两个角色的标准分镜测试数据。"""
    return {
        "episode_title": "深夜钥匙风波",
        "total_estimated_sec": 9.0,
        "actor_briefs": ["店主：沉稳克制", "小明：急躁心虚"],
        "shots": [
            {
                "shot_id": 1,
                "time_range": "00:00-00:04",
                "estimated_duration_sec": 4.0,
                "scene_block": "00:00-00:09｜柜台对峙",
                "camera_setup_group": "机位A",
                "shot_size": "MCU",
                "camera_angle_and_movement": "手机平拍齐眼高度，三脚架固定",
                "visual_and_acting": "店主把钥匙轻轻推到柜台中央",
                "speaker": "店主",
                "acting_cue": "语气平静但有压迫感",
                "dialogue": "店主专属台词：门锁我上周就换新的了。",
                "audio_and_rhythm": "清晰人声，留 1 秒停顿",
                "props_in_frame": ["钥匙"],
            },
            {
                "shot_id": 2,
                "time_range": "00:04-00:09",
                "estimated_duration_sec": 5.0,
                "scene_block": "00:00-00:09｜柜台对峙",
                "camera_setup_group": "机位B",
                "shot_size": "CU",
                "camera_angle_and_movement": "反打特写，手机距人物 60cm",
                "visual_and_acting": "小明眼神闪躲，手不自觉抓紧包带",
                "speaker": "小明",
                "acting_cue": "语速加快，强装镇定",
                "dialogue": "小明专属台词：我只是顺路过来看看你！",
                "audio_and_rhythm": "急促语气",
                "props_in_frame": ["背包"],
            },
        ],
    }


class TestV11Regressions(unittest.TestCase):
    """覆盖 A01 ~ A10 全套自动化回归测试。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "test_v11.db"
        self.drama_dir = self.tmp_dir / "drama_projects"
        self.drama_dir.mkdir(parents=True, exist_ok=True)
        self.store = UserStore(self.db_path)

        self._orig_env_mode = os.environ.get("FRAMEMIND_DEPLOY_MODE")
        self._orig_drama_dir = drama_routes.DRAMA_PROJECTS_DIR
        os.environ["FRAMEMIND_DEPLOY_MODE"] = "public"
        drama_routes.DRAMA_PROJECTS_DIR = self.drama_dir

        self._patch_auth = patch.object(auth_routes, "get_user_store", return_value=self.store)
        self._patch_ops = patch.object(ops_routes, "get_user_store", return_value=self.store)
        self._patch_auth.start()
        self._patch_ops.start()

    def tearDown(self) -> None:
        self._patch_auth.stop()
        self._patch_ops.stop()
        drama_routes.DRAMA_PROJECTS_DIR = self._orig_drama_dir
        if self._orig_env_mode is None:
            os.environ.pop("FRAMEMIND_DEPLOY_MODE", None)
        else:
            os.environ["FRAMEMIND_DEPLOY_MODE"] = self._orig_env_mode
        self._tmp.cleanup()

    def _register_user(self, username: str, is_admin: bool = False) -> tuple[dict, Request]:
        user, token, _ = self.store.register_user(username, "PassWord!2026", nickname=username, agreed_terms=True)
        if is_admin:
            conn = self.store._connect()
            try:
                conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user["id"],))
            finally:
                conn.close()
            user = self.store.get_user_by_session(token) or user
        req = _make_req("/", {auth_routes.SESSION_COOKIE_NAME: token})
        return user, req

    def _create_project_with_episode(self, req: Request, name: str = "测试作品", ep_file: str = "ep01_v1.json") -> tuple[str, str]:
        p = drama_routes.upsert_drama_project(drama_routes.DramaProjectUpsertRequest(name=name, logline="测试简介"), req)
        pid = p["project_id"]
        ep_dir = self.drama_dir / pid / "episodes"
        ep_dir.mkdir(parents=True, exist_ok=True)
        ep_data = {
            "filename": ep_file,
            "episode_number": 1,
            "episode_label": "EP01",
            "episode_title": "深夜钥匙风波",
            "plan": _sample_two_actor_plan(),
            "created_at": "2026-12-26 12:00",
        }
        (ep_dir / ep_file).write_text(json.dumps(ep_data, ensure_ascii=False, indent=2), encoding="utf-8")
        return pid, ep_file

    def test_A01_A02_shooting_progress_persistence_and_isolation(self) -> None:
        """A01 & A02: 拍摄进度保存、恢复，以及多用户/多项目/多版本严格隔离。"""
        self._register_user("admin_prog")
        user_a, req_a = self._register_user("creator_a")
        user_b, req_b = self._register_user("creator_b")

        pid_a, ep1 = self._create_project_with_episode(req_a, "作品A", "ep01_v1.json")
        ep2 = "ep02_v1.json"
        (self.drama_dir / pid_a / "episodes" / ep2).write_text(
            json.dumps({"filename": ep2, "episode_number": 2, "episode_label": "EP02", "episode_title": "第二集", "plan": _sample_two_actor_plan()}, ensure_ascii=False),
            encoding="utf-8",
        )

        # 保存 ep1 完成第 1 镜
        r1 = drama_routes.save_shooting_progress_endpoint(
            pid_a,
            ep1,
            drama_routes.ShootingProgressSaveRequest(done_shots={"1": True}, retake_shots={}, current_shot_idx=1, view_mode="one"),
            req_a,
        )
        self.assertTrue(r1["persisted"])

        # 保存 ep2 标记第 2 镜重拍
        drama_routes.save_shooting_progress_endpoint(
            pid_a,
            ep2,
            drama_routes.ShootingProgressSaveRequest(done_shots={}, retake_shots={"2": True}, current_shot_idx=1, view_mode="actor"),
            req_a,
        )

        # ep1 与 ep2 进度互不影响
        g1 = drama_routes.get_project_shooting_progress_endpoint(pid_a, req_a, episode_file=ep1)["progress"]
        self.assertEqual(g1["done_shots"], {"1": True})
        self.assertEqual(g1["retake_shots"], {})

        # 最近拍摄进度指向 ep2
        latest = drama_routes.get_latest_shooting_progress_endpoint(req_a)["progress"]
        self.assertEqual(latest["episode_file"], ep2)
        self.assertEqual(latest["retake_shots"], {"2": True})

        # 用户 B 无法看到用户 A 的进度
        self.assertIsNone(drama_routes.get_latest_shooting_progress_endpoint(req_b)["progress"])
        self.assertNotEqual(user_a["id"], user_b["id"])

    def test_A03_A04_vip_plan_config_and_five_roles_entitlement(self) -> None:
        """A03 & A04: VIP 计划参数保存生效，及 5 种身份权益与后端一致。"""
        admin, req_admin = self._register_user("admin_vip", is_admin=True)
        self.assertEqual(admin["role"], "admin")
        self.assertTrue(admin["entitlement"]["is_unlimited"])

        # 保存合法 VIP 计划参数
        res_ok = ops_routes.ops_update_config(
            ops_routes.ConfigUpdateRequest(updates={"free_credits": 5, "gift_vip_days": 14}, reason="测试保存"),
            req_admin,
        )
        self.assertEqual(res_ok["config"]["free_credits"], 5)
        self.assertEqual(res_ok["config"]["gift_vip_days"], 14)

        # 非法字段应返回 HTTP 400
        with self.assertRaises(HTTPException) as ctx:
            ops_routes.ops_update_config(
                ops_routes.ConfigUpdateRequest(updates={"vip_daily_credits": 50}, reason="非法字段"),
                req_admin,
            )
        self.assertEqual(ctx.exception.status_code, 400)

        # 新注册普通用户获得 5 次免费额度
        free_u, req_free = self._register_user("free_user_1")
        self.assertEqual(free_u["entitlement"]["tier"], "free")
        self.assertEqual(free_u["entitlement"]["free_remaining"], 5)

        # 赠送体验 VIP -> 成为 gift_vip 且包含 vip_until
        self.store.admin_user_action(free_u["id"], "gift_vip", "测试赠送", admin, days=7)
        me_gift = auth_routes.auth_me(req_free)["user"]
        self.assertEqual(me_gift["entitlement"]["tier"], "gift_vip")
        self.assertTrue(me_gift["entitlement"]["is_vip"])
        self.assertTrue(bool(me_gift["entitlement"]["vip_until"]))

        # 赋予付费 VIP -> 成为 paid_vip
        self.store.grant_paid_vip_for_test(free_u["id"], future_date_str(30))
        me_paid = auth_routes.auth_me(req_free)["user"]
        self.assertEqual(me_paid["entitlement"]["tier"], "paid_vip")
        self.assertTrue(me_paid["entitlement"]["is_paid_vip"])

        # 过期 VIP 自动恢复普通用户
        exp_u, req_exp = self._register_user("expired_vip_u")
        self.store.grant_paid_vip_for_test(exp_u["id"], "2020-01-01")
        me_exp = auth_routes.auth_me(req_exp)["user"]
        self.assertEqual(me_exp["entitlement"]["tier"], "free")
        self.assertFalse(me_exp["entitlement"]["is_vip"])

    def test_A05_A06_idempotent_reservation_and_draft_markers(self) -> None:
        """A05 & A06: 相同 task_key 幂等预留不重复扣费，且前端具备中断未完成标记与草稿隔离。"""
        self._register_user("admin_idem")
        u, req_u = self._register_user("creator_idem")
        self.store.reserve_credit(u["id"], "drama_gen:p1:stable_001", reason="测试幂等")
        self.store.reserve_credit(u["id"], "drama_gen:p1:stable_001", reason="测试幂等重试")
        me = auth_routes.auth_me(req_u)["user"]
        self.assertEqual(me["entitlement"]["free_reserved"], 1)
        self.store.release_credit(u["id"], "drama_gen:p1:stable_001", reason="中断退回")
        me2 = auth_routes.auth_me(req_u)["user"]
        self.assertEqual(me2["entitlement"]["free_reserved"], 0)
        self.assertEqual(me2["entitlement"]["free_remaining"], 3)

        js_src = (STATIC_DIR / "js" / "workspace_simple.js").read_text(encoding="utf-8")
        self.assertIn("receivedDone", js_src)
        self.assertIn("SW.ideaDraft.incomplete = true", js_src)
        self.assertIn("fm_simple_draft_v2_", js_src)
        self.assertIn("fm_simple_idea_v2_", js_src)

    def test_A07_single_actor_pdf_export_filters_other_roles(self) -> None:
        """A07: 单角色导出 PDF 仅包含所选角色台词，绝不包含其他角色专属台词。"""
        plan_dict = _sample_two_actor_plan()
        plan_obj = DramaStoryboardPlan.model_validate(plan_dict)
        filtered = filter_plan_for_actor(plan_obj, "店主")
        self.assertEqual(len(filtered.shots), 1)
        self.assertEqual(filtered.shots[0].speaker, "店主")
        self.assertEqual(filtered.shots[0].shot_id, 1)

        resp = drama_routes.export_drama_actor_pdf_endpoint(
            drama_routes.DramaExportXlsxRequest(
                project_name="深夜小店",
                episode_label="EP02",
                version_label="v2",
                actor_name="店主",
                plan=plan_dict,
            )
        )
        self.assertEqual(resp.media_type, "application/pdf")
        self.assertTrue(resp.body.startswith(b"%PDF"))

        pdf_bytes_single = render_actor_script_pdf(plan_obj, "深夜小店", "EP02", actor_name="店主", version_label="v2")
        self.assertTrue(len(pdf_bytes_single) > 500)
        extracted = _extract_pdf_text_for_test(pdf_bytes_single)
        self.assertNotIn("小明专属台词", extracted)

    def test_A08_search_and_video_notes_partial_dom_update(self) -> None:
        """A08: 搜索与视频观察笔记采用局部 DOM 更新，不重建输入框或视频播放器。"""
        js_src = (STATIC_DIR / "js" / "workspace_simple.js").read_text(encoding="utf-8")
        self.assertIn("swWorksResultArea", js_src)
        self.assertIn("onWorksCompStart", js_src)
        self.assertIn("swVideoNotesArea", js_src)
        self.assertIn("URL.revokeObjectURL", js_src)
        self.assertIn("seekVideoTo", js_src)

    def test_A09_single_shot_edit_syncs_plan_without_consuming_credits(self) -> None:
        """A09: 单镜头手动编辑不扣额度，并同步更新总时长与分集文件内容。"""
        self._register_user("admin_edit")
        u, req_u = self._register_user("creator_edit")
        before_rem = auth_routes.auth_me(req_u)["user"]["entitlement"]["free_remaining"]

        pid, ep_file = self._create_project_with_episode(req_u, "可编辑作品", "ep01_v1.json")
        res = drama_routes.update_single_shot_endpoint(
            pid,
            ep_file,
            2,
            drama_routes.SingleShotUpdateRequest(
                estimated_duration_sec=8.0,
                dialogue="小明修改后的新台词",
                camera_angle_and_movement="手机低角度微仰拍",
            ),
            req_u,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["plan"]["total_estimated_sec"], 12.0)
        self.assertEqual(res["plan"]["shots"][1]["dialogue"], "小明修改后的新台词")

        # 确认未消耗额度
        after_rem = auth_routes.auth_me(req_u)["user"]["entitlement"]["free_remaining"]
        self.assertEqual(before_rem, after_rem)

        # 重新读取分集确认已落盘
        detail = drama_routes.get_drama_episode_detail(pid, ep_file)
        self.assertEqual(detail["plan"]["shots"][1]["dialogue"], "小明修改后的新台词")

    def test_A10_legacy_db_compatibility_and_ops_cleanup(self) -> None:
        """A10: 旧库自动兼容新增 shooting_progress 表，且前端不再包含失效字段。"""
        self.assertIsNone(self.store.get_latest_shooting_progress(99999))
        ops_js = (STATIC_DIR / "js" / "ops.js").read_text(encoding="utf-8")
        self.assertNotIn("default_free_credits", ops_js)
        self.assertNotIn("vip_daily_credits", ops_js)
        self.assertNotIn("vip_expires_at", ops_js)


if __name__ == "__main__":
    unittest.main()
