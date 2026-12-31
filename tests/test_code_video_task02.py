"""任务 02 回归测试：统一质检 CheckResult、结构锚点校验、局改环境故障不重试与同步/SSE 一致性。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from storyboard_analyzer.code_video import (
    CodeVideoStore,
    LintIssue,
    SegmentPatchRequest,
    execute_segment_patch_loop,
)
from storyboard_analyzer.code_video.runner import RunnerResult
from storyboard_analyzer.web.routes import code_video as cv_routes


VALID_HTML = (
    "<!DOCTYPE html><html><head><title>t</title></head><body><script>\n"
    "  // @shot:start id=shot_01\n"
    "  b.title('A');\n"
    "  // @shot:end id=shot_01\n"
    "  // @shot:start id=shot_02\n"
    "  b.card('B');\n"
    "  // @shot:end id=shot_02\n"
    "</script></body></html>"
)


def _setup_project(tmp_path: Path, html: str = VALID_HTML) -> tuple[CodeVideoStore, str, Path]:
    store = CodeVideoStore(tmp_path)
    p = store.create_project(title="质检测试", style_id="whiteboard")
    pdir = store.project_dir(p.project_id)
    store.write_project_file(p.project_id, "index.html", html)
    store.write_project_file(p.project_id, "brief.md", "# 测试\n")
    store.write_project_file(
        p.project_id,
        "script.json",
        json.dumps({"lines": [{"id": "shot_01", "text": "A"}, {"id": "shot_02", "text": "B"}]}),
    )
    (pdir / "timeline.json").write_text(
        json.dumps({
            "duration": 10.0,
            "lines": [
                {"id": "shot_01", "start": 0.0, "end": 4.0},
                {"id": "shot_02", "start": 4.0, "end": 9.0},
            ],
        }),
        encoding="utf-8",
    )
    return store, p.project_id, pdir


def test_validator_rejects_process_failure_with_empty_issues(tmp_path: Path) -> None:
    """runner(ok=False, returncode=1, issues=[]) 必须阻断通过，绝不能亮绿灯。"""
    from storyboard_analyzer.code_video.validator import validate_project_candidate

    _, _, pdir = _setup_project(tmp_path)
    res = validate_project_candidate(
        pdir,
        aspect="9:16",
        offline=True,
        check_fn=lambda d, aspect="16:9", offline=False: (
            RunnerResult(ok=False, returncode=1, command=[], stdout="", stderr="chrome crashed"),
            [],
        ),
    )
    assert res.ok is False
    assert res.status == "failed"
    assert res.aspect == "9:16"
    assert res.blocking_reasons
    assert res.retry_category == "environment"


def test_validator_catches_duplicate_missing_anchors_and_truncated_html(tmp_path: Path) -> None:
    """重复锚点、缺失锚点、截断 HTML 即使进程返回 ok=True 也必须阻断。"""
    from storyboard_analyzer.code_video.validator import validate_project_candidate

    # 1. 重复锚点
    dup_html = (
        "<!DOCTYPE html><html><body><script>\n"
        "// @shot:start id=shot_01\nb.a();\n// @shot:end id=shot_01\n"
        "// @shot:start id=shot_01\nb.b();\n// @shot:end id=shot_01\n"
        "// @shot:start id=shot_02\nb.c();\n// @shot:end id=shot_02\n"
        "</script></body></html>"
    )
    _, _, pdir = _setup_project(tmp_path / "dup", html=dup_html)
    ok_runner = lambda d, aspect="16:9", offline=False: (
        RunnerResult(ok=True, returncode=0, command=[], stdout="ok", stderr=""),
        [],
    )
    r_dup = validate_project_candidate(pdir, check_fn=ok_runner)
    assert r_dup.ok is False
    assert any("重复" in msg for msg in r_dup.blocking_reasons)

    # 2. 截断 HTML（缺 </html>）
    trunc_html = "<!DOCTYPE html><html><body><script>// @shot:start id=shot_01\nb.a();\n// @shot:end id=shot_01"
    _, _, pdir2 = _setup_project(tmp_path / "trunc", html=trunc_html)
    r_trunc = validate_project_candidate(pdir2, check_fn=ok_runner)
    assert r_trunc.ok is False
    assert r_trunc.retry_category in ("code", "structure")

    # 3. 仅有 warning 且进程成功 -> 通过；仅有 warning 但进程失败 -> 失败
    _, _, pdir3 = _setup_project(tmp_path / "warn")
    warn_issue = LintIssue(level="warning", time_sec=1.0, time_label="00:01.0", shot_id="shot_01", message="轻微提醒")
    r_warn_ok = validate_project_candidate(
        pdir3,
        check_fn=lambda d, aspect="16:9", offline=False: (
            RunnerResult(ok=True, returncode=0, command=[], stdout="", stderr=""),
            [warn_issue],
        ),
    )
    assert r_warn_ok.ok is True and r_warn_ok.status == "check_passed" and len(r_warn_ok.warnings) == 1

    r_warn_fail = validate_project_candidate(
        pdir3,
        check_fn=lambda d, aspect="16:9", offline=False: (
            RunnerResult(ok=False, returncode=1, command=[], stdout="", stderr="exit 1"),
            [warn_issue],
        ),
    )
    assert r_warn_fail.ok is False and r_warn_fail.status == "failed"


def test_patch_loop_aspect_propagation_env_no_retry_and_rollback_on_failure(tmp_path: Path) -> None:
    """局改透传 9:16、环境错误不重试、最后一轮仍失败时回滚保留可用版并存诊断草稿。"""
    store, pid, pdir = _setup_project(tmp_path)

    # 1. 环境错误（如 Chrome 启动失败）不应调用模型重试
    calls_env = {"n": 0}
    seen_aspects: list[str] = []

    def _llm_env(_sp: str, _up: str) -> str:
        calls_env["n"] += 1
        return "```js\nb.updated();\n```"

    def _env_fail_check(_d: Path, aspect: str = "16:9", offline: bool = False):
        seen_aspects.append(aspect)
        return RunnerResult(ok=False, returncode=1, command=[], stdout="", stderr="CHROME_NOT_FOUND"), []

    res_env = execute_segment_patch_loop(
        store,
        pid,
        SegmentPatchRequest(shot_id="shot_02", instruction="改卡片", aspect="9:16", max_retries=2),
        _llm_env,
        check_fn=_env_fail_check,
        rerun_tts=False,
    )
    assert res_env["ok"] is False
    assert res_env["status"] == "failed"
    assert seen_aspects == ["9:16"]
    assert calls_env["n"] == 1  # 环境故障禁止继续重试模型
    # 失败后主 index.html 已回滚到上个可用版，并保留诊断草稿
    assert "b.card('B');" in store.read_project_file(pid, "index.html")
    assert (pdir / ".diagnostics" / "last_failed_index.html").is_file()

    # 2. auto_check=False 只能存未校验草稿（status="draft"）
    res_draft = execute_segment_patch_loop(
        store,
        pid,
        SegmentPatchRequest(shot_id="shot_02", instruction="草稿修改", auto_check=False),
        lambda _sp, _up: "```js\nb.draftCard();\n```",
        rerun_tts=False,
    )
    assert res_draft["ok"] is True
    assert res_draft["status"] == "draft"


def test_sync_and_sse_generate_produce_same_check_conclusion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """同步生成与 SSE 生成收到相同截断/缺锚点 HTML 时得出相同的失败结论。"""
    store, pid, _ = _setup_project(tmp_path)
    monkeypatch.setattr(cv_routes, "get_code_video_store", lambda: store)

    bad_html = "<!DOCTYPE html><html><body><script>b.noAnchors();</script></body></html>"
    monkeypatch.setattr(cv_routes, "_call_configured_llm", lambda _sp, _up: f"```html\n{bad_html}\n```")
    monkeypatch.setattr(cv_routes, "_stream_configured_llm", lambda _sp, _up, **_kw: iter([f"```html\n{bad_html}\n```"]))
    monkeypatch.setattr(
        cv_routes,
        "run_check",
        lambda d, aspect="16:9", offline=False: (
            RunnerResult(ok=True, returncode=0, command=[], stdout="ok", stderr=""),
            [],
        ),
    )

    sync_res = cv_routes.generate_initial_code(pid, cv_routes.GenerateCodeRequest(mode="api"))
    assert sync_res["ok"] is False
    assert sync_res["status"] == "failed"

    # SSE 流式接口
    import asyncio

    async def _collect_sse(aiter: Any) -> str:
        parts: list[str] = []
        async for c in aiter:
            parts.append(c.decode("utf-8") if isinstance(c, bytes) else str(c))
        return "".join(parts)

    resp = cv_routes.generate_initial_code_stream(pid, cv_routes.GenerateCodeRequest(mode="api"))
    raw_sse = asyncio.run(_collect_sse(resp.body_iterator))
    assert "event: done" in raw_sse
    # 解析 done payload，确认与同步结论一致（ok=False, status=failed）
    done_block = raw_sse.split("event: done\ndata: ")[-1].split("\n\n")[0]
    sse_payload = json.loads(done_block)
    assert sse_payload["ok"] is False
    assert sse_payload["status"] == "failed"
