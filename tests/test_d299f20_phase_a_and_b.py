"""FrameMind d299f20 双阶段（提示词 A 可靠性修复 + 提示词 B 三类公式化任务）回归测试。"""

from __future__ import annotations

import asyncio
import io
import json
import os
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from storyboard_analyzer.drama_studio import DramaProject, build_drama_storyboard_prompt, parse_and_validate_drama_plan
from storyboard_analyzer.user_store import UserStore
from storyboard_analyzer.web import server as _web_server  # noqa: F401
from storyboard_analyzer.web.routes import auth as auth_routes
from storyboard_analyzer.web.routes import drama_studio as drama_routes


def _frames(text: str, finish: str | None = "stop", done: bool = True) -> bytes:
    choices = [{"delta": {"content": text}}]
    result = "data: " + json.dumps({"choices": choices}, ensure_ascii=False) + "\n\n"
    if finish:
        last = {"choices": [{"delta": {}, "finish_reason": finish}]}
        result += "data: " + json.dumps(last, ensure_ascii=False) + "\n\n"
    if done:
        result += "data: [DONE]\n\n"
    return result.encode("utf-8")


def _make_req(cookies: dict[str, str] | None = None) -> Request:
    headers = []
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers.append((b"cookie", cookie_str.encode("utf-8")))
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": headers,
            "query_string": b"",
            "client": ("127.0.0.1", 12345),
        }
    )


def _drain(resp) -> str:
    chunks: list[str] = []

    async def _collect():
        async for item in resp.body_iterator:
            chunks.append(item.decode("utf-8") if isinstance(item, (bytes, bytearray)) else str(item))

    asyncio.run(_collect())
    return "".join(chunks)


class TestD299f20PhaseAAndB(unittest.TestCase):
    """覆盖提示词 A（B02~B11）与提示词 B（知识讲解/招生宣传/AI动画专属提示词与生成）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "phase_ab.db"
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

        self.user, token, _ = self.store.register_user("teacher_ab", "Mock-local-1234", nickname="老师", agreed_terms=True)
        self.req = _make_req({auth_routes.SESSION_COOKIE_NAME: token})
        self.project_id = drama_routes.upsert_drama_project(
            drama_routes.DramaProjectUpsertRequest(name="分数课堂"), self.req
        )["project_id"]

    def tearDown(self) -> None:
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

    def _credits(self) -> tuple[int, int]:
        ent = auth_routes.auth_me(self.req)["user"]["entitlement"]
        return (ent["free_remaining"], ent["free_reserved"])

    def test_B02_B04_storyboard_stream_length_and_eof_do_not_charge(self) -> None:
        """P0-1: 分镜流发生 length 截断或提前 EOF 时，不生成正式分集、不扣次。"""
        sample = json.dumps({"episode_title": "分数课", "shots": [{"shot_id": 1, "estimated_duration_sec": 15, "dialogue": "画圆"}]}, ensure_ascii=False)
        for bad_stream, tid in [(_frames(sample, "length", True), "cut_len"), (_frames(sample, None, False), "cut_eof")]:
            with patch.object(urllib.request, "urlopen", return_value=io.BytesIO(bad_stream)):
                resp = drama_routes.generate_drama_stream_endpoint(
                    drama_routes.DramaEpisodeGenerateRequest(
                        project_id=self.project_id,
                        episode_number=1,
                        episode_title="分数课",
                        raw_script="老师画两个一样大的圆，比较三分之一和四分之一。",
                        client_task_id=tid,
                    ),
                    self.req,
                )
                txt = _drain(resp)
            self.assertNotIn("event: done", txt)
            self.assertIn("event: incomplete", txt)
            self.assertEqual(len(drama_routes.list_drama_episodes(self.project_id, self.req)), 0)
            self.assertEqual(self._credits(), (3, 0))

    def test_B05_B06_B11_duration_sum_unique_shot_id_and_tenth_sec_precision(self) -> None:
        """P1-2: 强制按有效镜头累加总时长、重复镜号无损顺延、0.1 秒时间码连续。"""
        raw = json.dumps(
            {
                "episode_title": "精度校验",
                "total_estimated_sec": 60,
                "shots": [
                    {"shot_id": 1, "estimated_duration_sec": 1.5, "dialogue": "第一镜"},
                    {"shot_id": 1, "estimated_duration_sec": 15.0, "dialogue": "第二镜"},
                ],
            },
            ensure_ascii=False,
        )
        plan, warnings = parse_and_validate_drama_plan(raw)
        self.assertEqual(plan.total_estimated_sec, 16.5)
        self.assertEqual([s.shot_id for s in plan.shots], [1, 2])
        self.assertEqual(plan.shots[0].time_range, "00:00-00:01.5")
        self.assertEqual(plan.shots[1].time_range, "00:01.5-00:16.5")
        self.assertTrue(any("重复镜号" in w for w in warnings))

    def test_B08_deleted_episode_rejects_late_progress_write(self) -> None:
        """P0-4: 已删除的分集拒绝迟到的进度写入（返回 404）。"""
        with self.assertRaises(HTTPException) as ctx:
            drama_routes.save_shooting_progress_endpoint(
                self.project_id,
                "ep01_v1_nonexistent.json",
                drama_routes.ShootingProgressSaveRequest(done_shots={"1": True}),
                self.req,
            )
        self.assertEqual(ctx.exception.status_code, 404)

    def test_phase_B_three_task_modes_have_dedicated_system_prompts(self) -> None:
        """提示词 B: 知识讲解、招生宣传、AI 动画分别切换专属系统提示词并注入结构化参数。"""
        proj = DramaProject(project_id="p_demo", name="测试项目")
        sys_k, user_k = build_drama_storyboard_prompt(
            proj, "EP01", "分数课", "讲 1/3 比 1/4 大", 60, task_mode="knowledge", task_meta={"教学对象": "三年级"}
        )
        self.assertIn("课程编导", sys_k)
        self.assertIn("自测题", sys_k)
        self.assertIn("三年级", user_k)

        sys_e, _ = build_drama_storyboard_prompt(
            proj, "EP01", "试听课", "画圆讲分数", 60, task_mode="enrollment", task_meta={"咨询方式": "私信试听"}
        )
        self.assertIn("严禁凭空编造课程价格", sys_e)

        sys_a, _ = build_drama_storyboard_prompt(
            proj, "EP01", "机器人", "蓝色机器人开礼盒", 15, task_mode="animation", task_meta={"主角外观": "蓝色圆头机器人"}
        )
        self.assertIn("AI 动画分镜师", sys_a)
        self.assertIn("严禁写“同上”", sys_a)


if __name__ == "__main__":
    unittest.main()
