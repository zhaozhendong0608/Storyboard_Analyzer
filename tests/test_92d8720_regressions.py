"""FrameMind 92d8720 复查与修复全量回归测试（覆盖 01~14 全部 14 项行为检查）。"""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from storyboard_analyzer import user_store as users
from storyboard_analyzer.user_store import UserStore
from storyboard_analyzer.web import server as _web_server  # noqa: F401
from storyboard_analyzer.web.routes import auth as auth_routes
from storyboard_analyzer.web.routes import drama_studio as drama_routes


PLAN = {
    "episode_title": "打烊前",
    "total_estimated_sec": 30,
    "actor_briefs": [],
    "continuity": {"character_states": ["店主：镇定", "小明：小明专属提示", "店主妈妈：慈祥提示"]},
    "shots": [
        {
            "shot_id": 1,
            "time_range": "00:00-00:15",
            "estimated_duration_sec": 15,
            "speaker": "店主",
            "dialogue": "店主原来台词",
            "visual_and_acting": "店主开门",
        },
        {
            "shot_id": 2,
            "time_range": "00:15-00:30",
            "estimated_duration_sec": 15,
            "speaker": "小明",
            "dialogue": "小明原来台词",
            "visual_and_acting": "小明收好伞",
        },
    ],
}


def _frames(text: str, finish: str | None = "stop", done: bool = True) -> bytes:
    choices = [{"delta": {"content": text}}]
    result = "data: " + json.dumps({"choices": choices}, ensure_ascii=False) + "\n\n"
    if finish:
        last = {"choices": [{"delta": {}, "finish_reason": finish}]}
        result += "data: " + json.dumps(last, ensure_ascii=False) + "\n\n"
    if done:
        result += "data: [DONE]\n\n"
    return result.encode("utf-8")


def _pdf_text(content: bytes) -> str:
    """使用系统 pdftotext 真实提取中文 PDF 正文。"""
    if not shutil.which("pdftotext"):
        raise unittest.SkipTest("未安装 pdftotext，跳过 PDF 正文提取")
    text = subprocess.check_output(["pdftotext", "-", "-"], input=content).decode("utf-8")
    return "".join(text.split())


def _make_req(path: str = "/", cookies: dict[str, str] | None = None) -> Request:
    headers = []
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers.append((b"cookie", cookie_str.encode("utf-8")))
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": headers,
            "query_string": b"",
            "client": ("127.0.0.1", 12345),
        }
    )


def _drain_streaming_response(resp) -> str:
    """同步读取 FastAPI StreamingResponse 全部 SSE 文本。"""
    chunks: list[str] = []

    async def _collect():
        async for item in resp.body_iterator:
            chunks.append(item.decode("utf-8") if isinstance(item, (bytes, bytearray)) else str(item))

    asyncio.run(_collect())
    return "".join(chunks)


class _FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 26, 12, 0, 0, tzinfo=tz)


class Test92d8720Regressions(unittest.TestCase):
    """覆盖 92d8720 复查报告 01~14 全部 14 项行为回归测试。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "check_92d8720.db"
        self.drama_dir = self.tmp_dir / "drama_projects"
        self.drama_dir.mkdir(parents=True, exist_ok=True)
        self.store = UserStore(self.db_path)

        self._orig_mode = os.environ.get("FRAMEMIND_DEPLOY_MODE")
        self._orig_key = os.environ.get("FRAMEMIND_LLM_API_KEY")
        self._orig_dir = drama_routes.DRAMA_PROJECTS_DIR
        os.environ["FRAMEMIND_DEPLOY_MODE"] = "public"
        os.environ["FRAMEMIND_LLM_API_KEY"] = "mock-offline-key"
        drama_routes.DRAMA_PROJECTS_DIR = self.drama_dir

        self._patch_auth = patch.object(auth_routes, "get_user_store", return_value=self.store)
        self._patch_auth.start()

        self.user, self.req = self._new_creator("creator_main")
        self.project_id = drama_routes.upsert_drama_project(
            drama_routes.DramaProjectUpsertRequest(name="工作台测试"), self.req
        )["project_id"]
        self.responses: list = []
        self.model_calls = 0

        def _provider(*args, **kwargs):
            self.model_calls += 1
            resp = self.responses.pop(0) if self.responses else _frames(json.dumps(PLAN, ensure_ascii=False))
            if isinstance(resp, Exception):
                raise resp
            return io.BytesIO(resp)

        self._patch_url = patch.object(urllib.request, "urlopen", side_effect=_provider)
        self._patch_url.start()

    def tearDown(self) -> None:
        self._patch_url.stop()
        self._patch_auth.stop()
        drama_routes.DRAMA_PROJECTS_DIR = self._orig_dir
        if self._orig_mode is None:
            os.environ.pop("FRAMEMIND_DEPLOY_MODE", None)
        else:
            os.environ["FRAMEMIND_DEPLOY_MODE"] = self._orig_mode
        if self._orig_key is None:
            os.environ.pop("FRAMEMIND_LLM_API_KEY", None)
        else:
            os.environ["FRAMEMIND_LLM_API_KEY"] = self._orig_key
        self._tmp.cleanup()

    def _new_creator(self, username: str) -> tuple[dict, Request]:
        user, token, _ = self.store.register_user(
            username=username, password="Mock-local-1234", nickname="虚构创作者", agreed_terms=True, role="user"
        )
        return user, _make_req("/", {auth_routes.SESSION_COOKIE_NAME: token})

    def _credits(self) -> tuple[int, int]:
        ent = auth_routes.auth_me(self.req)["user"]["entitlement"]
        return (ent["free_remaining"], ent["free_reserved"])

    def _generate(self, number: int = 1, task: str | None = None, expect_done: bool = True) -> str | None:
        payload = {
            "project_id": self.project_id,
            "episode_number": number,
            "episode_title": f"第{number}集",
            "raw_script": "雨天打烊前店主开门，小明收好雨伞。",
        }
        if task is not None:
            payload["client_task_id"] = task
        resp = drama_routes.generate_drama_stream_endpoint(
            drama_routes.DramaEpisodeGenerateRequest(**payload), self.req
        )
        text = _drain_streaming_response(resp)
        events = [v for v in text.replace("\r", "").split("\n\n") if "event: done" in v]
        if not expect_done:
            self.assertFalse(events)
            self.assertIn("event: error", text)
            return None
        self.assertEqual(len(events), 1, text[-250:])
        obj = json.loads(events[0].split("data:", 1)[1])
        return obj["episode_file"]

    def test_01_explicit_distinct_tasks(self) -> None:
        self._generate(1, "sw_101_first")
        self._generate(2, "sw_102_second")
        self.assertEqual((self.model_calls, self._credits()), (2, (1, 0)))

    def test_02_legacy_distinct_tasks(self) -> None:
        self._generate(1)
        self._generate(2)
        self.assertEqual((self.model_calls, self._credits()), (2, (1, 0)))

    def test_03_replay(self) -> None:
        f = self._generate(1, "sw_103_repeat")
        g = self._generate(1, "sw_103_repeat")
        eps = drama_routes.list_drama_episodes(self.project_id, self.req)
        self.assertEqual((self.model_calls, len(eps), f == g, self._credits()), (1, 1, True, (2, 0)))

    def test_04_retry_after_release(self) -> None:
        self.responses.append(OSError("模拟上游连接失败"))
        self._generate(1, "sw_104_retry", expect_done=False)
        self.assertEqual(self._credits(), (3, 0))
        self._generate(1, "sw_104_retry")
        self.assertEqual((self.model_calls, self._credits()), (2, (2, 0)))

    def _assist(self, chunk: bytes) -> tuple[bool, bool, tuple[int, int]]:
        self.responses.append(chunk)
        resp = drama_routes.drama_assistant_chat(
            drama_routes.DramaAssistantChatRequest(
                preset_id="chief_writer",
                include_project_context=False,
                messages=[{"role": "user", "content": "请写一段打烊前的口播"}],
            ),
            self.req,
        )
        text = _drain_streaming_response(resp)
        return ("event: done" in text, "event: error" in text or "event: incomplete" in text, self._credits())

    def test_05_assistant_eof(self) -> None:
        self.assertEqual(self._assist(_frames("店主推门时，突然", None, False)), (False, True, (3, 0)))

    def test_06_assistant_length(self) -> None:
        self.assertEqual(self._assist(_frames("店主推门时，突然", "length")), (False, True, (3, 0)))

    def test_07_assistant_ok(self) -> None:
        self.assertEqual(self._assist(_frames("打烊前的最后一单，是妈妈来接我。")), (True, False, (2, 0)))

    def test_08_edit_consistency(self) -> None:
        f = self._generate(task="sw_108_edit")
        updated = "刚刚改好的台词"
        r = drama_routes.update_single_shot_endpoint(
            self.project_id,
            f,
            1,
            drama_routes.SingleShotUpdateRequest(estimated_duration_sec=6, dialogue=updated),
            self.req,
        )
        name = r["filename"]
        detail = drama_routes.get_drama_episode_detail(self.project_id, name)
        row = next(x for x in drama_routes.list_drama_episodes(self.project_id, self.req) if x["filename"] == name)
        self.assertEqual(
            (
                detail["plan"]["total_estimated_sec"],
                detail["total_estimated_sec"],
                row["total_estimated_sec"],
                updated in detail["markdown"],
                updated in detail["actor_markdown"],
                "店主原来台词" in detail["actor_markdown"],
                self._credits(),
                self.model_calls,
            ),
            (21, 21, 21, True, True, False, (2, 0), 1),
        )

    def test_09_preserve_final(self) -> None:
        f = self._generate(task="sw_109_final")
        drama_routes.toggle_drama_episode_star(self.project_id, f)
        before = drama_routes.get_drama_episode_detail(self.project_id, f)
        self.assertTrue(before["starred"])
        # 直接编辑定稿返回 409
        with self.assertRaises(HTTPException) as ctx:
            drama_routes.update_single_shot_endpoint(
                self.project_id, f, 1, drama_routes.SingleShotUpdateRequest(dialogue="临时调整的台词"), self.req
            )
        self.assertEqual(ctx.exception.status_code, 409)
        # 确认另存为新版本，原定稿不变
        r = drama_routes.update_single_shot_endpoint(
            self.project_id,
            f,
            1,
            drama_routes.SingleShotUpdateRequest(dialogue="临时调整的台词", save_as_new=True),
            self.req,
        )
        after = drama_routes.get_drama_episode_detail(self.project_id, f)
        self.assertEqual((after["starred"], after["plan"] == before["plan"]), (True, True))
        draft = drama_routes.get_drama_episode_detail(self.project_id, r["filename"])
        self.assertNotEqual(r["filename"], f)
        self.assertFalse(draft["starred"])
        self.assertEqual(draft["plan"]["shots"][0]["dialogue"], "临时调整的台词")

    def test_10_progress_last_save(self) -> None:
        a = self._generate(1, "sw_110_a")
        b = self._generate(2, "sw_110_b")
        with patch.object(users, "now_iso", return_value="2026-12-26T12:00:00+08:00"):
            for fname, idx in [(a, 0), (b, 0), (a, 1)]:
                drama_routes.save_shooting_progress_endpoint(
                    self.project_id,
                    fname,
                    drama_routes.ShootingProgressSaveRequest(
                        done_shots={"1": True} if idx else {}, retake_shots={}, current_shot_idx=idx, view_mode="one"
                    ),
                    self.req,
                )
        p = drama_routes.get_project_shooting_progress_endpoint(self.project_id, self.req)["progress"]
        self.assertEqual((p["episode_file"], p["current_shot_idx"]), (a, 1))

    def test_11_removed_episode(self) -> None:
        f = self._generate(task="sw_111_gone")
        drama_routes.save_shooting_progress_endpoint(
            self.project_id,
            f,
            drama_routes.ShootingProgressSaveRequest(done_shots={"1": True}, retake_shots={}, current_shot_idx=1, view_mode="one"),
            self.req,
        )
        drama_routes.delete_drama_episode(self.project_id, f)
        self.assertIsNone(drama_routes.get_latest_shooting_progress_endpoint(self.req)["progress"])

    def test_12_distinct_projects(self) -> None:
        _, req_other = self._new_creator("other_creator")
        with patch.object(drama_routes, "datetime", _FixedClock):
            pids = [
                drama_routes.upsert_drama_project(drama_routes.DramaProjectUpsertRequest(name="第一期"), r)["project_id"]
                for r in (self.req, self.req, req_other)
            ]
        self.assertEqual(len(set(pids)), 3)

    def _actor_pdf_text(self, actor: str) -> str:
        r = drama_routes.export_drama_actor_pdf_endpoint(
            drama_routes.DramaExportXlsxRequest(
                project_name="打烊前", episode_label="EP02", version_label="v2", actor_name=actor, plan=PLAN
            )
        )
        self.assertTrue(r.body.startswith(b"%PDF"))
        text = _pdf_text(r.body)
        for token in ("EP02", "v2", "店主原来台词"):
            self.assertIn(token, text)
        return text

    def test_13_pdf_dialogue(self) -> None:
        self.assertIn("小明原来台词", self._actor_pdf_text(""))
        self.assertNotIn("小明原来台词", self._actor_pdf_text("店主"))

    def test_14_pdf_actor_notes_and_prefix_isolation(self) -> None:
        self.assertIn("小明专属提示", self._actor_pdf_text(""))
        owner_text = self._actor_pdf_text("店主")
        self.assertNotIn("小明专属提示", owner_text)
        # 校验同名前缀隔离：“店主”不得命中“店主妈妈”
        self.assertNotIn("慈祥提示", owner_text)


if __name__ == "__main__":
    unittest.main()
