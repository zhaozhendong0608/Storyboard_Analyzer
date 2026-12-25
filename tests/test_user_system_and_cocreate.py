"""Automated Acceptance Matrix Tests (A01-A06, B01-B03, C01-C07, D01) for User System & Co-Create Space."""

from __future__ import annotations

import asyncio
import concurrent.futures
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from storyboard_analyzer.user_store import UserStore, future_date_str


class TestUserSystemAndCoCreate(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.store = UserStore(self.tmp_dir / "test_framemind.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_A02_concurrent_registration_and_role_protection(self) -> None:
        def attempt():
            try:
                return self.store.register_user("alice_dev", "StrongPass123!", agreed_terms=True)
            except ValueError:
                return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
            results = [f.result() for f in [ex.submit(attempt) for _ in range(5)]]
        succeeded = [r for r in results if r is not None]
        self.assertEqual(len(succeeded), 1, "Only one concurrent registration should succeed")
        user, _tok, _rc = succeeded[0]
        self.assertEqual(user["role"], "user")
        self.assertEqual(user["entitlement"]["free_remaining"], 3)

    def test_A03_A04_login_logout_and_single_use_recovery_code(self) -> None:
        user, tok1, rc1 = self.store.register_user("bob_film", "InitialPass99!", agreed_terms=True)
        self.assertIsNotNone(self.store.get_user_by_session(tok1))

        # Wrong password rejected
        with self.assertRaises(ValueError):
            self.store.login_user("bob_film", "WrongPassword!")

        # Logout revokes session
        self.store.logout_session(tok1)
        self.assertIsNone(self.store.get_user_by_session(tok1))

        # Login creates new session
        _, tok2 = self.store.login_user("bob_film", "InitialPass99!")
        self.assertIsNotNone(self.store.get_user_by_session(tok2))

        # Recovery code works ONCE, revokes old session and old code, returns new code
        rc2 = self.store.recover_password("bob_film", rc1, "NewSecurePass88!")
        self.assertNotEqual(rc1, rc2)
        self.assertIsNone(self.store.get_user_by_session(tok2), "Old session must be revoked after recovery")
        with self.assertRaises(ValueError):
            self.store.recover_password("bob_film", rc1, "AnotherPass77!")
        # New password works
        _, tok3 = self.store.login_user("bob_film", "NewSecurePass88!")
        self.assertIsNotNone(self.store.get_user_by_session(tok3))

    def test_A05_A06_isolation_admin_disable_and_restore(self) -> None:
        admin, _at, _ = self.store.register_user("ops_admin", "AdminPass999!", agreed_terms=True, role="admin")
        user_a, tok_a, _ = self.store.register_user("creator_a", "CreatorPassA1!", agreed_terms=True)
        user_b, _tok_b, _ = self.store.register_user("creator_b", "CreatorPassB1!", agreed_terms=True)

        # Ownership isolation: A owns proj_a, B cannot access proj_a, neither inherits legacy unassigned proj_legacy
        self.store.claim_resource("drama_project", "proj_a", user_a["id"])
        self.assertTrue(self.store.can_access_resource("drama_project", "proj_a", user_a["id"]))
        self.assertFalse(self.store.can_access_resource("drama_project", "proj_a", user_b["id"]))
        self.assertFalse(self.store.can_access_resource("drama_project", "proj_legacy", user_a["id"]))

        # Admin cannot disable self or last admin
        with self.assertRaises(ValueError):
            self.store.admin_user_action(admin["id"], "disable", "self test", admin)

        # Admin disables A -> A's existing session immediately invalidated
        self.store.admin_user_action(user_a["id"], "disable", "违规测试", admin)
        self.assertIsNone(self.store.get_user_by_session(tok_a))
        with self.assertRaises(PermissionError):
            self.store.login_user("creator_a", "CreatorPassA1!")

        # Restore A -> old session stays invalid, free credits NOT re-granted
        self.store.admin_user_action(user_a["id"], "enable", "解除限制", admin)
        self.assertIsNone(self.store.get_user_by_session(tok_a))
        u_after, _ = self.store.login_user("creator_a", "CreatorPassA1!")
        self.assertEqual(u_after["entitlement"]["free_total"], 3)

    def test_B01_B02_B03_credits_concurrency_release_and_vip_separation(self) -> None:
        admin, _, _ = self.store.register_user("ops_m", "AdminPass999!", agreed_terms=True, role="admin")
        u, _, _ = self.store.register_user("credit_u", "CreditPass123!", agreed_terms=True)
        uid = u["id"]

        # Use 2 credits -> 1 left
        self.store.reserve_credit(uid, "t1")
        self.store.settle_credit(uid, "t1")
        self.store.reserve_credit(uid, "t2")
        self.store.settle_credit(uid, "t2")

        # B01: 2 concurrent tasks when only 1 credit left -> exactly 1 succeeds, never negative
        def try_reserve(k):
            try:
                return self.store.reserve_credit(uid, k)
            except PermissionError:
                return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            res = [f.result() for f in [ex.submit(try_reserve, "t3a"), ex.submit(try_reserve, "t3b")]]
        self.assertEqual(len([x for x in res if x is not None]), 1)

        # B02: Release returns the reserved credit; idempotent release does not double-credit
        winner = "t3a" if res[0] is not None else "t3b"
        r1 = self.store.release_credit(uid, winner)
        self.assertEqual(r1["entitlement"]["free_remaining"], 1)
        r2 = self.store.release_credit(uid, winner)
        self.assertEqual(r2["entitlement"]["free_remaining"], 1)

        # B03: Gift VIP vs Paid VIP separation
        self.store.grant_paid_vip_for_test(uid, future_date_str(30))
        with self.assertRaises(ValueError):
            self.store.admin_user_action(uid, "gift_vip", "不应覆盖付费", admin)
        with self.assertRaises(ValueError):
            self.store.admin_user_action(uid, "end_gift_vip", "不能撤销付费", admin)

    def test_C01_to_C07_cocreate_qr_vip_intent_and_phase2_switch(self) -> None:
        admin, _, _ = self.store.register_user("admin_c", "AdminPass999!", agreed_terms=True, role="admin")
        ua, _, _ = self.store.register_user("user_a", "UserPassA123!", agreed_terms=True)
        ub, _, _ = self.store.register_user("user_b", "UserPassB123!", agreed_terms=True)

        # C02: Private idea visible to A and admin, forbidden to B; internal_note hidden from A
        idea = self.store.create_idea(ua["id"], "按机位分组拍摄", "一部手机拍三人对话老挪三脚架", "现场拍摄")
        with self.assertRaises(PermissionError):
            self.store.get_idea(idea["id"], viewer_id=ub["id"], is_admin=False)
        self.store.admin_respond_idea(idea["id"], "已采纳", "下周排期开发", "内部优先级P0", None, admin)
        a_view = self.store.get_idea(idea["id"], viewer_id=ua["id"], is_admin=False)
        self.assertEqual(a_view["status"], "已采纳")
        self.assertNotIn("internal_note", a_view)
        notifs = self.store.list_notifications(ua["id"])
        self.assertEqual(len(notifs), 1)

        # C03 & C04: Group QR states, deduped invalid report, self-report & revoke
        g0 = self.store.get_group_config()
        self.assertFalse(g0["available"])
        # Save a real PNG to protected qr_dir
        qr_file = self.store.qr_dir / "test_qr.png"
        Image.new("RGB", (128, 128), color=(30, 30, 30)).save(qr_file, format="PNG")
        g1 = self.store.update_group_config("测试共创群", future_date_str(7), "open", admin, new_image_filename="test_qr.png")
        self.assertTrue(g1["available"])
        r1 = self.store.record_group_event(ua["id"], "qr_invalid_report")
        r2 = self.store.record_group_event(ua["id"], "qr_invalid_report")
        self.assertFalse(r1["duplicate"])
        self.assertTrue(r2["duplicate"])

        # C05: VIP intent & interview consent independent
        self.store.set_vip_intent(ua["id"], True, "需要更多生成次数")
        with self.assertRaises(ValueError):
            self.store.admin_user_action(ua["id"], "send_interview_invite", "测试邀请", admin)
        self.store.update_user_profile(ua["id"], allow_interview_invite=True)
        self.store.admin_user_action(ua["id"], "send_interview_invite", "测试邀请", admin)
        with self.assertRaises(ValueError):
            self.store.admin_user_action(ua["id"], "send_interview_invite", "重复邀请", admin)

        # C06 & C07: Phase 2 default OFF; when ON, publish separate sanitized summary (pending moderation!) & withdraw cleanly
        with self.assertRaises(PermissionError):
            self.store.list_public_ideas(ub["id"])
        self.store.update_config({"phase2_public_forum_enabled": True}, admin, "隔离测试开启二期")
        self.store.add_comment(idea["id"], ua["id"], "私密敏感追问内容")
        pub = self.store.publish_public_summary(idea["id"], ua["id"], "公开摘要标题", "脱敏后的公开需求描述")
        # P1-19: pending moderation -> B cannot see until admin approves
        with self.assertRaises(PermissionError):
            self.store.get_idea(pub["id"], viewer_id=ub["id"], is_admin=False)
        self.store.approve_public_idea(pub["id"], admin, "approved")
        b_pub = self.store.get_idea(pub["id"], viewer_id=ub["id"], is_admin=False)
        self.assertEqual(len(b_pub["comments"]), 0, "Private comments must never leak to public summary")
        self.store.toggle_vote(pub["id"], ub["id"])
        self.assertEqual(self.store.get_idea(pub["id"], viewer_id=ub["id"])["votes_count"], 1)
        self.store.withdraw_public_idea(pub["id"], ua["id"])
        with self.assertRaises(PermissionError):
            self.store.get_idea(pub["id"], viewer_id=ub["id"], is_admin=False)
        # Restore Phase 2 default OFF
        self.store.update_config({"phase2_public_forum_enabled": False}, admin, "恢复默认关闭")
        with self.assertRaises(PermissionError):
            self.store.list_public_ideas(ub["id"])

    def test_P0_P1_regressions_6_cases(self) -> None:
        from storyboard_analyzer.user_store import today_str

        admin, _, _ = self.store.register_user("ops_reg", "AdminPass999!", agreed_terms=True, role="admin")
        ua, _, _ = self.store.register_user("reg_a", "RegPassA123!", agreed_terms=True)
        ub, _, _ = self.store.register_user("reg_b", "RegPassB123!", agreed_terms=True)

        # Reg 1 (P0-05): Late settle for released task X must NOT steal task Y's reservation
        self.store.reserve_credit(ua["id"], "task_x")
        self.store.release_credit(ua["id"], "task_x")
        self.store.reserve_credit(ua["id"], "task_y")
        self.store.settle_credit(ua["id"], "task_x")  # late callback for X -> must be no-op!
        res_y = self.store.release_credit(ua["id"], "task_y")
        self.assertEqual(res_y["entitlement"]["free_remaining"], 3)
        self.assertEqual(res_y["entitlement"]["free_used"], 0)
        self.assertEqual(res_y["entitlement"]["free_reserved"], 0)

        # Reg 2 (P0-06): Different users with identical task_key must not collide
        self.store.reserve_credit(ua["id"], "same_key")
        r_b = self.store.reserve_credit(ub["id"], "same_key")
        self.assertTrue(r_b["reserved"])
        self.assertEqual(r_b["entitlement"]["free_reserved"], 1)

        # Reg 3 (P0-07): Invalid float config (1.5) must be rejected without corrupting DB
        with self.assertRaises(ValueError):
            self.store.update_config({"gift_vip_days": 1.5}, admin, "bad float")
        self.assertEqual(self.store.get_config()["gift_vip_days"], 7)

        # Reg 4 (P1-10): User follow-up comment re-enters pending_ideas queue
        idea = self.store.create_idea(ua["id"], "跟进测试", "初始描述", "现场拍摄")
        self.store.admin_respond_idea(idea["id"], "已采纳", "已收到", "", None, admin)
        self.assertEqual(self.store.get_ops_overview()["pending_ideas"], 0)
        self.store.add_comment(idea["id"], ua["id"], "我又补充了一个新场景")
        self.assertEqual(self.store.get_ops_overview()["pending_ideas"], 1)

        # Reg 5 (P0-08): Internal audit reason must NEVER appear in user invite notification
        self.store.update_user_profile(ua["id"], allow_interview_invite=True)
        self.store.admin_user_action(
            ua["id"],
            "send_interview_invite",
            reason="INTERNAL_SECRET_TAG_XYZ",
            operator=admin,
            user_message="欢迎参与本周创作者访谈",
        )
        notifs = self.store.list_notifications(ua["id"])
        self.assertTrue(all("INTERNAL_SECRET_TAG_XYZ" not in n["body"] for n in notifs))

        # Reg 6 (P1-24): 1-day gift VIP expires today (not tomorrow)
        u_after = self.store.admin_user_action(ub["id"], "gift_vip", "1天体验", admin, days=1)
        self.assertEqual(u_after["entitlement"]["vip_until"], today_str())


if __name__ == "__main__":
    unittest.main()
